#!/usr/bin/env python3
"""Camada de ingest segura do painel local (S4).

Biblioteca stdlib, pura e sem efeitos colaterais: nenhum endpoint é ligado
nesta fatia, nenhum arquivo de estado é lido ou escrito. A aplicação imediata
é apenas a parte de Host/Origin/CSP/limite de clientes em ``GET /api/events``
na fatia S1.

Contrato: funções ``check_*`` devolvem ``GuardResult`` com status HTTP
apropriado (400/403/413/429), em vez de lançar exceções para rejeições
comuns. ``check_token`` é fail-closed quando ``expected_token`` está ausente.
"""
from __future__ import annotations

import hmac
import math
import re
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

DEFAULT_PORT = 8765
DEFAULT_MAX_BODY_BYTES = 64 * 1024
DEFAULT_MAX_STRING_LEN = 1024
DEFAULT_MAX_DEPTH = 4
DEFAULT_MAX_ITEMS = 64
FORBIDDEN_KEY_PARTS = ("password", "token", "secret", "credential")

_WEB_ROOTS = frozenset({
    "api", "static", "central", "projetos", "atencao", "historico",
    "sw.js", "offline", "manifest.webmanifest", "icon.svg", "",
})
_FS_PREFIX_RE = re.compile(
    r"(?:^|[\s=:\"'(])(?:/(?:home|tmp|etc|var|usr|root|opt|dev|proc|"
    r"sys|run|mnt|media|srv|Users|Documents|Documentos)(?:/|$)|"
    r"[A-Za-z]:[\\/]|\\\\|file://|~)",
    re.IGNORECASE,
)
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    status: int = 200
    reason: str = "ok"

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "status": self.status,
                "reason": self.reason}


def _header(headers: Any | None, name: str) -> str:
    """Lê cabeçalho de dict ou ``email.message.Message`` (BaseHTTPRequestHandler)."""
    if headers is None or not hasattr(headers, "items"):
        return ""
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value or "").strip()
    return ""


def _expected_hosts(port: int) -> set[str]:
    if isinstance(port, bool) or not isinstance(port, int) \
            or not 1 <= port <= 65535:
        raise ValueError("port deve ser inteiro em 1..65535")
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}


def check_loopback_request(
        headers: Mapping[str, Any] | None, *,
        port: int = DEFAULT_PORT,
        allowed_origins: Sequence[str] | set[str] | None = None
        ) -> GuardResult:
    """Valida Host e Origin estritamente em loopback.

    Host ausente/malformado => 400; Host ou Origin fora da allow-list =>
    403. Por padrão a allow-list de Origin é derivada dos três hosts
    loopback no ``port`` informado (apenas ``http://``).
    """
    hosts = _expected_hosts(port)
    host = _header(headers, "Host")
    if not host:
        return GuardResult(False, 400, "Host ausente")
    if host.lower() not in hosts:
        return GuardResult(False, 403, "Host não é loopback autorizado")
    origin = _header(headers, "Origin")
    if origin:
        allowed = ({f"http://{h}" for h in hosts}
                   if allowed_origins is None
                   else {str(item).strip() for item in allowed_origins})
        if origin not in allowed or origin == "null":
            return GuardResult(False, 403, "Origin não autorizado")
    fetch_site = _header(headers, "Sec-Fetch-Site")
    if fetch_site.lower() == "cross-site":
        return GuardResult(False, 403, "requisição cross-site recusada")
    return GuardResult(True, 200, "ok")


def check_token(headers: Mapping[str, Any] | None,
                expected_token: str | None) -> GuardResult:
    """Compara ``x-bt-panel-token`` com comparação de tempo constante.

    Sem ``expected_token`` configurado, nega (fail-closed) com 403.
    """
    if not isinstance(expected_token, str) or not expected_token:
        return GuardResult(False, 403,
                           "token de ingest não configurado (fail-closed)")
    provided = _header(headers, "x-bt-panel-token")
    if not provided or not hmac.compare_digest(provided, expected_token):
        return GuardResult(False, 403, "token de ingest inválido")
    return GuardResult(True, 200, "ok")


def check_body_size(content_length: Any, max_bytes: int) -> GuardResult:
    """Valida ``Content-Length`` antes de ler qualquer corpo."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) \
            or max_bytes <= 0:
        raise ValueError("max_bytes deve ser inteiro positivo")
    if content_length is None or str(content_length).strip() == "":
        return GuardResult(False, 400, "Content-Length ausente")
    try:
        length = int(str(content_length).strip())
    except (TypeError, ValueError):
        return GuardResult(False, 400, "Content-Length inválido")
    if length < 0:
        return GuardResult(False, 400, "Content-Length negativo")
    if length > max_bytes:
        return GuardResult(False, 413, "corpo excede o limite permitido")
    return GuardResult(True, 200, "ok")


class RateLimiter:
    """Fixed-window por cliente, thread-safe e determinístico por clock."""

    def __init__(self, max_events: int, window_seconds: float, *,
                 clock: Any = time.monotonic):
        if isinstance(max_events, bool) or not isinstance(max_events, int) \
                or max_events <= 0:
            raise ValueError("max_events deve ser inteiro positivo")
        if window_seconds <= 0:
            raise ValueError("window_seconds deve ser positivo")
        self.max_events = max_events
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._events: dict[str, list[float]] = {}

    def check(self, client: str, *, now: float | None = None
              ) -> GuardResult:
        key = str(client or "")
        ts = float(self._clock() if now is None else now)
        cutoff = ts - self.window_seconds
        with self._lock:
            hits = [t for t in self._events.get(key, []) if t >= cutoff]
            if len(hits) >= self.max_events:
                self._events[key] = hits
                return GuardResult(False, 429, "limite de eventos excedido")
            hits.append(ts)
            self._events[key] = hits
            if len(self._events) > 1024:
                self._prune(cutoff)
            return GuardResult(True, 200, "ok")

    def _prune(self, cutoff: float) -> None:
        for key in list(self._events):
            hits = [t for t in self._events[key] if t >= cutoff]
            if hits:
                self._events[key] = hits
            else:
                self._events.pop(key, None)

    def reset(self, client: str | None = None) -> None:
        with self._lock:
            if client is None:
                self._events.clear()
            else:
                self._events.pop(str(client), None)


def _looks_like_absolute_path(value: str) -> bool:
    text = value.strip()
    if not text:
        return False
    if _FS_PREFIX_RE.search(text):
        return True
    if text.startswith("/"):
        parts = text.split("/")
        first = parts[1] if len(parts) > 1 else ""
        # "/api/..." é rota web relativa à origem; caminho absoluto de
        # sistema de arquivos nunca é aceito.
        if first not in _WEB_ROOTS:
            return True
        if len([p for p in parts[2:] if p]) > 2:
            return True
    return bool(_WINDOWS_DRIVE_RE.match(text))


_DROP = object()


def sanitize_payload(
        payload: Any,
        whitelist: Sequence[str] | set[str],
        *,
        max_depth: int = DEFAULT_MAX_DEPTH,
        max_string_len: int = DEFAULT_MAX_STRING_LEN,
        max_items: int = DEFAULT_MAX_ITEMS,
        ) -> tuple[Any, list[str]]:
    """Mantém só chaves whitelisted e descarta segredos/paths absolutos.

    Devolve ``(clean, dropped_keys)``. A lista ``dropped_keys`` registra os
    caminhos dos campos descartados (teste de não-vazamento).
    """
    if max_depth < 1 or max_string_len < 1 or max_items < 1:
        raise ValueError("limites devem ser positivos")
    allowed = {str(k) for k in whitelist}
    dropped: list[str] = []

    def record(path: str) -> None:
        if path:
            dropped.append(path)

    def walk(value: Any, path: str, depth: int) -> Any:
        if depth > max_depth:
            record(path)
            return _DROP
        if isinstance(value, str):
            if len(value) > max_string_len or _looks_like_absolute_path(value):
                record(path)
                return _DROP
            return value
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                record(path)
                return _DROP
            return value
        if isinstance(value, Mapping):
            if len(value) > max_items:
                record(path)
                return _DROP
            clean: dict[str, Any] = {}
            for raw_key, child in value.items():
                key = str(raw_key)
                child_path = f"{path}.{key}" if path else key
                lowered = key.lower()
                if key not in allowed or any(
                        part in lowered for part in FORBIDDEN_KEY_PARTS):
                    record(child_path)
                    continue
                result = walk(child, child_path, depth + 1)
                if result is not _DROP:
                    clean[key] = result
            return clean
        if isinstance(value, (list, tuple)):
            if len(value) > max_items:
                record(path)
                return _DROP
            items: list[Any] = []
            for index, child in enumerate(value):
                result = walk(child, f"{path}[{index}]", depth + 1)
                if result is not _DROP:
                    items.append(result)
            return items
        record(path)
        return _DROP

    cleaned = walk(payload, "", 1)
    if cleaned is _DROP:
        cleaned = None
    return cleaned, list(dict.fromkeys(dropped))


class IngestGuard:
    """Composição dos checks para ingest futuro; não ligada a endpoints."""

    def __init__(self, *, port: int = DEFAULT_PORT,
                 allowed_origins: Sequence[str] | set[str] | None = None,
                 expected_token: str | None = None,
                 max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
                 max_events: int = 60, window_seconds: float = 60.0,
                 clock: Any = time.monotonic):
        _expected_hosts(port)
        self.port = port
        self.allowed_origins = allowed_origins
        self.expected_token = expected_token
        self.max_body_bytes = max_body_bytes
        self.rate = RateLimiter(max_events, window_seconds, clock=clock)

    def check_request(
            self, headers: Mapping[str, Any] | None, *,
            content_length: Any = None,
            client: str | None = None,
            require_token: bool = True,
            now: float | None = None) -> GuardResult:
        result = check_loopback_request(
            headers, port=self.port, allowed_origins=self.allowed_origins)
        if not result.ok:
            return result
        if content_length is not None:
            result = check_body_size(content_length, self.max_body_bytes)
            if not result.ok:
                return result
        if require_token:
            result = check_token(headers, self.expected_token)
            if not result.ok:
                return result
        if client is not None:
            return self.rate.check(client, now=now)
        return GuardResult(True, 200, "ok")
