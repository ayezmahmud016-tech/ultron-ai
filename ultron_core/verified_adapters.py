"""Deployment-controlled adapter integrity checks.

This is a pre-launch integrity check, not a substitute for immutable images or
OS/container isolation. Deployments must keep adapter code and dependencies read-only.
"""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
from typing import Mapping

from .process_isolation import ProcessIsolatedAdapter


class AdapterIntegrityError(RuntimeError):
    """A trusted adapter failed deployment-manifest verification."""


class VerifiedAdapterCatalog:
    """Verify allow-listed adapter module files before constructing process wrappers.

    Entries map adapter keys to dictionaries containing a factory import path
    (module:QualifiedFactory) and expected SHA-256 of the module source file.

    Only deployment code should construct this catalog. Never accept entries from
    owner task payloads or public API requests.
    """

    def __init__(self, entries: Mapping[str, Mapping[str, str]], *,
                 trusted_roots: tuple[str | Path, ...]) -> None:
        if not trusted_roots:
            raise ValueError("At least one trusted adapter root is required")
        self._roots = tuple(Path(root).resolve(strict=True) for root in trusted_roots)
        self._entries: dict[str, tuple[str, str]] = {}
        for key, entry in entries.items():
            if not key or not isinstance(entry, Mapping):
                raise ValueError("Invalid adapter manifest entry")
            factory = entry.get("factory", "")
            digest = entry.get("sha256", "").lower()
            if not isinstance(factory, str) or ":" not in factory:
                raise ValueError(f"Invalid factory path for adapter {key!r}")
            if (len(digest) != 64 or
                    any(ch not in "0123456789abcdef" for ch in digest)):
                raise ValueError(f"Invalid SHA-256 for adapter {key!r}")
            self._entries[key] = (factory, digest)

    def verify(self, adapter_key: str) -> str:
        try:
            factory, expected = self._entries[adapter_key]
        except KeyError as exc:
            raise AdapterIntegrityError("Adapter is not in the deployment manifest") from exc
        module_name = factory.partition(":")[0]
        try:
            spec = importlib.util.find_spec(module_name)
        except (ImportError, ModuleNotFoundError, ValueError) as exc:
            raise AdapterIntegrityError("Adapter module cannot be resolved") from exc
        if spec is None or not spec.origin:
            raise AdapterIntegrityError("Adapter module has no verifiable source file")
        try:
            resolved = Path(spec.origin).resolve(strict=True)
        except OSError as exc:
            raise AdapterIntegrityError("Adapter source file is unavailable") from exc
        if not resolved.is_file() or not any(
            resolved == root or root in resolved.parents for root in self._roots
        ):
            raise AdapterIntegrityError("Adapter source is outside trusted roots")
        actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
        if actual != expected:
            raise AdapterIntegrityError("Adapter source hash does not match deployment manifest")
        return factory

    def create_process_adapter(self, adapter_key: str, *,
                               timeout_seconds: float = 30.0,
                               max_payload_bytes: int = 1_000_000,
                               max_result_bytes: int = 1_000_000) -> ProcessIsolatedAdapter:
        factory = self.verify(adapter_key)
        return ProcessIsolatedAdapter(
            adapter_key,
            allowed_factories={adapter_key: factory},
            timeout_seconds=timeout_seconds,
            max_payload_bytes=max_payload_bytes,
            max_result_bytes=max_result_bytes,
        )
