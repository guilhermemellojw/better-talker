#!/usr/bin/env python3
"""Watcher de estado e stream SSE do painel local (S1).

Thread daemon amostra assinaturas determinísticas de arquivos do estado e
distribui eventos `hello`, `state` e `ping` para assinantes via
``queue.Queue``. Nenhuma escrita em disco, nenhuma chamada de API externa,
nenhum POST; falha de leitura transitória não derruba a thread.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import queue
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_INTERVAL_SECONDS = 0.5
DEFAULT_PING_SECONDS = 15.0
DEFAULT_SUBSCRIBER_MAXSIZE = 2

STATE_FILES = (
    "dispatcher/state.json",
    "dispatcher/auto.json",
    "PAUSED",
    "DEV-WINDOW",
    "approvals.jsonl",
    "endpoint.json",
)
GLOB_FILES = (
    ("queue", "*.json"),
    ("results", "*.md"),
    ("proposals", "*.json"),
)


def _iso_utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def format_event(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


class StateWatcher:
    """Amostra assinaturas mtime_ns/size e faz broadcast para assinantes."""

    def __init__(self, state_dir: str | Path,
                 interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
                 *, ping_seconds: float = DEFAULT_PING_SECONDS,
                 subscriber_maxsize: int = DEFAULT_SUBSCRIBER_MAXSIZE):
        if interval_seconds <= 0 or ping_seconds <= 0 \
                or subscriber_maxsize <= 0:
            raise ValueError("intervalos e maxsize devem ser positivos")
        self.state_dir = Path(state_dir)
        self.interval_seconds = float(interval_seconds)
        self.ping_seconds = float(ping_seconds)
        self.subscriber_maxsize = int(subscriber_maxsize)
        self._lock = threading.RLock()
        self._subscribers: list[queue.Queue] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_signature: dict[str, tuple[int, int]] = {}
        self._digest = ""
        self._last_ping = time.monotonic()

    def _paths(self) -> list[str]:
        paths = list(STATE_FILES)
        for folder, pattern in GLOB_FILES:
            directory = self.state_dir / folder
            try:
                if directory.is_dir():
                    for entry in sorted(directory.glob(pattern)):
                        if entry.is_file():
                            paths.append(f"{folder}/{entry.name}")
            except OSError:
                continue
        return sorted(set(paths))

    def sample(self) -> tuple[dict[str, tuple[int, int]], list[str]]:
        """Devolve (assinatura, caminhos com leitura falha)."""
        signature: dict[str, tuple[int, int]] = {}
        failures: list[str] = []
        for rel in self._paths():
            path = self.state_dir / rel
            try:
                st = path.stat()
                signature[rel] = (int(st.st_mtime_ns), int(st.st_size))
            except (FileNotFoundError, NotADirectoryError):
                # Arquivo opcional ausente não é falha de leitura.
                continue
            except OSError:
                failures.append(rel)
        return signature, failures

    @staticmethod
    def _digest_of(signature: dict[str, tuple[int, int]]) -> str:
        blob = json.dumps(signature, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    def hello_payload(self) -> dict[str, Any]:
        with self._lock:
            return {"digest": self._digest, "changed": [], "at": _iso_utc()}

    @property
    def digest(self) -> str:
        with self._lock:
            return self._digest

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=self.subscriber_maxsize)
        with self._lock:
            if self._thread is None:
                self.start()
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass

    def broadcast(self, event: str, data: dict[str, Any]) -> None:
        """Envia frame formatado; assinante lento é desconectado (None)."""
        frame = format_event(event, data)
        with self._lock:
            targets = list(self._subscribers)
            slow: list[queue.Queue] = []
            for q in targets:
                try:
                    q.put_nowait(frame)
                except queue.Full:
                    slow.append(q)
            for q in slow:
                try:
                    self._subscribers.remove(q)
                except ValueError:
                    pass
                while True:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        with self._lock:
            signature, failures = self.sample()
            self._last_signature = signature
            self._digest = self._digest_of(signature)
            self._last_ping = time.monotonic()
            if failures:
                self._digest = ""
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, name="bt-panel-state-watcher",
                daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            self._subscribers.clear()
        self._thread = None

    def tick(self) -> None:
        """Uma amostra; chamável diretamente em testes sem esperar o loop."""
        try:
            signature, failures = self.sample()
        except Exception:
            failures = ["*"]
            signature = {}
        digest = self._digest_of(signature) if not failures else ""
        with self._lock:
            previous = self._last_signature
            changed = sorted(
                key for key in set(previous) | set(signature)
                if previous.get(key) != signature.get(key))
            if failures:
                changed = sorted(set(changed) | {
                    f"{rel}:leitura-falhou" for rel in failures})
            self._last_signature = signature
            self._digest = digest
        if changed or digest != self._digest_of(previous):
            self.broadcast("state", {
                "digest": digest, "changed": changed, "at": _iso_utc()})

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            try:
                self.tick()
            except Exception:
                # Falha transitória nunca mata a thread do watcher.
                continue
            now = time.monotonic()
            with self._lock:
                due = now - self._last_ping >= self.ping_seconds
                if due:
                    self._last_ping = now
            if due:
                self.broadcast("ping", {"at": _iso_utc()})
