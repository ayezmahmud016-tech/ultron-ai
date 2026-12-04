"""Bounded in-process worker supervisor for the ULTRON core.

This is a single-host runtime. It deliberately does not replay expired/running
tasks after a crash; those require reconciliation before any retry.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event, Lock, Thread
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from .orchestrator import SupremeAgentCore


class WorkerSupervisor:
    """Poll ready tasks and dispatch them with bounded thread concurrency."""

    def __init__(self, core: SupremeAgentCore, *, max_workers: int = 4,
                 poll_interval_seconds: float = 0.5) -> None:
        if not 1 <= max_workers <= 32:
            raise ValueError("max_workers must be between 1 and 32")
        if not 0.1 <= poll_interval_seconds <= 30:
            raise ValueError("poll interval must be between 0.1 and 30 seconds")
        if not core.persistence_enabled:
            raise ValueError("WorkerSupervisor requires a persistent SQLite-backed core")
        self._core = core
        self._max_workers = max_workers
        self._poll_interval = poll_interval_seconds
        self._executor = ThreadPoolExecutor(max_workers=max_workers,
                                            thread_name_prefix="ultron-worker")
        self._stop = Event()
        self._lock = Lock()
        self._thread: Thread | None = None
        self._futures: dict[Future, str] = {}
        self._submitted_task_ids: set[str] = set()
        self._started_at: float | None = None
        self._submitted = 0
        self._completed = 0
        self._dispatch_errors = 0
        self._last_error: str | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._started_at = monotonic()
            self._thread = Thread(target=self._run, name="ultron-supervisor",
                                  daemon=True)
            self._thread.start()

    def stop(self, *, wait: bool = True) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and wait:
            thread.join()
        self._executor.shutdown(wait=wait, cancel_futures=False)

    def health(self) -> dict[str, Any]:
        with self._lock:
            thread = self._thread
            return {
                "running": bool(thread and thread.is_alive() and not self._stop.is_set()),
                "max_workers": self._max_workers,
                "active_workers": sum(not future.done() for future in self._futures),
                "submitted": self._submitted,
                "completed": self._completed,
                "dispatch_errors": self._dispatch_errors,
                "last_error": self._last_error,
                "uptime_seconds": (round(monotonic() - self._started_at, 2)
                                   if self._started_at is not None else 0),
            }

    def _run(self) -> None:
        while not self._stop.is_set():
            self._collect_finished()
            with self._lock:
                capacity = self._max_workers - sum(
                    not future.done() for future in self._futures
                )
            if capacity > 0:
                try:
                    ready = self._core.list_ready_task_ids(limit=capacity)
                    for task_id in ready:
                        if self._stop.is_set():
                            break
                        with self._lock:
                            if task_id in self._submitted_task_ids:
                                continue
                            self._submitted_task_ids.add(task_id)
                        try:
                            future = self._executor.submit(self._dispatch, task_id)
                        except Exception:
                            with self._lock:
                                self._submitted_task_ids.discard(task_id)
                            raise
                        with self._lock:
                            self._futures[future] = task_id
                            self._submitted += 1
                except Exception as exc:
                    with self._lock:
                        self._dispatch_errors += 1
                        self._last_error = type(exc).__name__
            self._stop.wait(self._poll_interval)
        self._collect_finished()

    def _dispatch(self, task_id: str) -> None:
        try:
            self._core.dispatch(task_id)
        except Exception as exc:
            # Do not expose task payloads, credentials, or exception text in health.
            with self._lock:
                self._dispatch_errors += 1
                self._last_error = type(exc).__name__

    def _collect_finished(self) -> None:
        with self._lock:
            finished = [future for future in self._futures if future.done()]
            for future in finished:
                self._futures.pop(future, None)
                self._completed += 1


def build_supervisor(core: SupremeAgentCore, *, max_workers: int = 4,
                     poll_interval_seconds: float = 0.5) -> WorkerSupervisor:
    """Create (but do not start) a supervisor for a configured trusted core."""
    return WorkerSupervisor(core, max_workers=max_workers,
                            poll_interval_seconds=poll_interval_seconds)
