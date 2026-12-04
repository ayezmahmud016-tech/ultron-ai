"""Process-isolated adapter execution for trusted, importable adapter factories.

This is a process boundary with hard timeouts, not a complete OS security sandbox.
Use a container/OS sandbox with restricted identity, mounts, network and secrets for
untrusted code. Only JSON-compatible task data crosses this boundary.
"""
from __future__ import annotations

import importlib
import json
import multiprocessing
from multiprocessing.connection import Connection
from typing import Any, Mapping


class ProcessExecutionError(RuntimeError):
    """A process worker failed without exposing its internal exception text."""


def _resolve_factory(spec: str):
    module_name, separator, qualname = spec.partition(":")
    if not separator or not module_name or not qualname:
        raise ValueError("Adapter factory must use module:qualified_name syntax")
    value: Any = importlib.import_module(module_name)
    for part in qualname.split("."):
        if part.startswith("_"):
            raise ValueError("Private adapter factory paths are not allowed")
        value = getattr(value, part)
    if not callable(value):
        raise TypeError("Configured adapter factory is not callable")
    return value


def _child_entry(send_conn: Connection, factory_spec: str, payload_json: str,
                 max_result_bytes: int) -> None:
    try:
        factory = _resolve_factory(factory_spec)
        adapter = factory()
        result = adapter.run(json.loads(payload_json))
        if not isinstance(result, Mapping):
            raise TypeError("Adapter result must be a mapping")
        encoded = json.dumps(dict(result), ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
        if len(encoded) > max_result_bytes:
            encoded = json.dumps({
                "success": False,
                "output": {},
                "error": "Adapter result exceeded the configured size limit",
            }).encode("utf-8")
        send_conn.send_bytes(encoded)
    except BaseException as exc:
        # Do not forward exception messages: they may contain credentials or payloads.
        safe = json.dumps({
            "success": False,
            "output": {},
            "error": f"Worker failed ({type(exc).__name__})",
        }).encode("utf-8")
        try:
            send_conn.send_bytes(safe)
        except (BrokenPipeError, OSError):
            pass
    finally:
        send_conn.close()


class ProcessIsolatedAdapter:
    """Adapter facade that launches an allow-listed factory in a fresh process.

    The allowlist maps stable adapter keys to importable module:qualified_name
    factory paths. Do not accept factory paths from task payloads or API clients.
    """

    def __init__(self, adapter_key: str, *, allowed_factories: Mapping[str, str],
                 timeout_seconds: float = 30.0, max_payload_bytes: int = 1_000_000,
                 max_result_bytes: int = 1_000_000,
                 start_method: str = "spawn") -> None:
        if adapter_key not in allowed_factories:
            raise ValueError("Adapter key is not in the trusted factory allowlist")
        if not 0.1 <= timeout_seconds <= 300:
            raise ValueError("timeout_seconds must be between 0.1 and 300")
        if not 1 <= max_payload_bytes <= 10_000_000:
            raise ValueError("max_payload_bytes must be between 1 and 10000000")
        if not 1 <= max_result_bytes <= 10_000_000:
            raise ValueError("max_result_bytes must be between 1 and 10000000")
        if start_method not in multiprocessing.get_all_start_methods():
            raise ValueError("Unsupported multiprocessing start method")
        self._factory_spec = allowed_factories[adapter_key]
        self._timeout = timeout_seconds
        self._max_payload = max_payload_bytes
        self._max_result = max_result_bytes
        self._context = multiprocessing.get_context(start_method)

    def run(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        try:
            payload_json = json.dumps(dict(payload), ensure_ascii=False,
                                      separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise ProcessExecutionError("Task payload must be JSON serializable") from exc
        if len(payload_json.encode("utf-8")) > self._max_payload:
            raise ProcessExecutionError("Task payload exceeded the configured size limit")

        recv_conn, send_conn = self._context.Pipe(duplex=False)
        process = self._context.Process(
            target=_child_entry,
            args=(send_conn, self._factory_spec, payload_json, self._max_result),
            name="ultron-isolated-agent",
        )
        try:
            process.start()
            send_conn.close()
            if not recv_conn.poll(self._timeout):
                raise ProcessExecutionError("Agent execution timed out")
            try:
                raw = recv_conn.recv_bytes(self._max_result)
            except (EOFError, OSError) as exc:
                raise ProcessExecutionError("Agent worker returned no valid result") from exc
            try:
                result = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ProcessExecutionError("Agent worker returned invalid JSON") from exc
            if not isinstance(result, dict):
                raise ProcessExecutionError("Agent worker result must be a JSON object")
            return result
        finally:
            recv_conn.close()
            if process.is_alive():
                process.terminate()
                process.join(timeout=1.0)
                if process.is_alive() and hasattr(process, "kill"):
                    process.kill()
                    process.join(timeout=1.0)
            else:
                process.join(timeout=1.0)
            if process.exitcode is None and process.is_alive():
                raise ProcessExecutionError("Agent worker could not be stopped")
