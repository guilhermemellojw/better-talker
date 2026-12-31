#!/usr/bin/env python3
"""Mentor LLM do painel (AUTO-6 / P57) — somente leitura, opt-in.

Módulo stdlib puro: NÃO importa coord_dispatcher nem coord_panel (nem
coord_checkpoint/signal). Conversa com a instância OpenCode local via
``endpoint.json`` + credencial PW/OPENCODE_SERVER_PASSWORD/CREDENTIALS_DIRECTORY,
em sessão ``location=<worktree>`` com política read_only (deny-all + read/
glob/grep + question; sem edit/write/bash/shell/subagent).

O mentor explica fatos verificáveis (contexto construído pelo painel a
partir de result_summary/pending_decisions/config_status/ops_status), nunca
decide nem executa ação. Tetos diários de mensagens/tokens e flag
``mentor_enabled`` (default false) são validados em auto.json; uso diário
fica em ``<state>/mentor/usage.json`` (não toca state.json de missões) sob
o mesmo lock ``dispatcher/state.json.lock`` para reserva/rollback.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime
import fcntl
import hashlib
import http.client
import json
import os
import re
import socket
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

sys.dont_write_bytecode = True

DEFAULT_ENDPOINT = "http://127.0.0.1:42623"
DEFAULT_MODEL_REF = "opencode/muse-ember-1.1-free#high"
AGENT_ID = "build"
CREDENTIAL_NAME = "opencode-password"
DEFAULT_MENTOR_ENABLED = False
DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY = 20
DEFAULT_MENTOR_MAX_TOKENS_PER_DAY = 200_000
DEFAULT_MENTOR_TIMEOUT_SECONDS = 120
MIN_MENTOR_TIMEOUT_SECONDS = 1
PAID_CRITERIA = ("pool_esgotado", "avaliacao", "qualidade")
QUESTION_LIMIT = 4000
HISTORY_LIMIT = 30
DEFAULT_POLL_SECONDS = 0.5
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,200}$")
_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_INTENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,120}$")
_INTENT_ITEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
_SECRET_KEY_RE = re.compile(
    r"^(?:pw|passwd|password|token|credentials?|secret|api[_-]?key|"
    r"authorization|auth|session_password|access_token|refresh_token)$",
    re.IGNORECASE)
_ABS_PATH_RE = re.compile(
    r"/(?:home|Users|root|tmp|var|etc|opt|usr|srv|mnt|media|proc|sys|dev)/"
    r"[^\s,;)\]}\"'`]+")
_SECRET_TEXT_RE = re.compile(
    r"(?i)\b(password|passwd|pw|token|credential|secret|api[_-]?key)"
    r"\s*[:=]\s*\S+")
_BEARER_RE = re.compile(r"(?i)Bearer\s+\S+")

# Política read_only: deny-all primeiro; só leitura/glob/grep e question.
MENTOR_PERMISSION_POLICY = [
    {"action": "*", "resource": "*", "effect": "deny"},
    {"action": "question", "resource": "*", "effect": "allow"},
    {"action": "read", "resource": "*", "effect": "allow"},
    {"action": "glob", "resource": "*", "effect": "allow"},
    {"action": "grep", "resource": "*", "effect": "allow"},
]
_FORBIDDEN_ACTIONS = ("edit", "write", "bash", "shell", "subagent")


class MentorError(RuntimeError):
    """Bloqueio controlado do mentor (fail-closed)."""


class MentorHttpError(MentorError):
    def __init__(self, status: int, detail: str = ""):
        self.status = status
        super().__init__(f"HTTP {status}: {detail[:300]}")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt: Optional[datetime.datetime] = None) -> str:
    dt = dt or _now()
    return dt.astimezone(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _today(now: Optional[datetime.datetime] = None) -> str:
    return (now or _now()).astimezone().date().isoformat()


def resolve_state_root(value: Any = None) -> Path:
    raw = str(value or os.environ.get("BETTER_TALKER_STATE_DIR")
              or Path.home() / ".local" / "state" / "better-talker").strip()
    path = Path(raw).expanduser()
    try:
        path = path.resolve()
    except OSError:
        pass
    if path.suffix == ".json":
        path = path.parent
    if path.name == "dispatcher":
        path = path.parent
    return path


def _read_json(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _write_json_atomic(path: Path, data: Any, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2,
                      sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _project_id(project_id: Any) -> str:
    text = str(project_id or "").strip()
    if not _PROJECT_ID_RE.fullmatch(text):
        raise MentorError(f"project_id inválido: {project_id!r}")
    return text


def mentor_dir(root: Path) -> Path:
    return root / "mentor"


def _ensure_mentor_dir(root: Path) -> Path:
    directory = mentor_dir(root)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    return directory


def session_path(state_dir: Any, project_id: Any) -> Path:
    root = resolve_state_root(state_dir)
    return mentor_dir(root) / f"{_project_id(project_id)}.json"


def history_path(state_dir: Any, project_id: Any) -> Path:
    root = resolve_state_root(state_dir)
    return mentor_dir(root) / f"{_project_id(project_id)}.history.json"


def request_path(state_dir: Any, project_id: Any) -> Path:
    root = resolve_state_root(state_dir)
    return mentor_dir(root) / f"{_project_id(project_id)}.request.json"


def last_error_path(state_dir: Any, project_id: Any) -> Path:
    root = resolve_state_root(state_dir)
    return mentor_dir(root) / f"{_project_id(project_id)}.last_error.json"


def intents_dir(state_dir: Any) -> Path:
    root = resolve_state_root(state_dir)
    return mentor_dir(root) / "intents"


def _intent_id(value: Any) -> str:
    text = str(value or "").strip()
    if not _INTENT_ID_RE.fullmatch(text):
        raise MentorError(f"intent_id inválido: {value!r}")
    return text


def intent_path(state_dir: Any, project_id: Any, intent_id: Any) -> Path:
    pid = _project_id(project_id)
    iid = _intent_id(intent_id)
    return intents_dir(state_dir) / f"{pid}-{iid}.json"


def _ensure_intents_dir(root: Path) -> Path:
    directory = mentor_dir(root) / "intents"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    return directory


def usage_path(state_dir: Any) -> Path:
    root = resolve_state_root(state_dir)
    return mentor_dir(root) / "usage.json"


@contextlib.contextmanager
def project_lock(root: Path, project_id: str):
    directory = _ensure_mentor_dir(root)
    lock_path = directory / f"{_project_id(project_id)}.lock"
    fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@contextlib.contextmanager
def state_lock(root: Path):
    """Mesmo lock do despachante (dispatcher/state.json.lock)."""
    directory = root / "dispatcher"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock_path = directory / "state.json.lock"
    fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _paused(root: Path) -> bool:
    return (root / "PAUSED").exists() or \
        (root / "dispatcher" / "PAUSED").exists()


# ------------------------------------------------------ config/sanitização

def _parse_model_ref(ref: str) -> tuple[str, str, str]:
    base, _, variant = str(ref or "").partition("#")
    provider, _, model = base.partition("/")
    if not provider or not model:
        raise MentorError(f"model_ref inválido: {ref!r}")
    return provider, model, variant or "none"


def validate_mentor_model_ref(value: Any, *,
                              criterion: Any = None,
                              justification: Any = None) -> str:
    if value is None or value == "":
        return DEFAULT_MODEL_REF
    if not isinstance(value, str):
        raise MentorError(
            "auto.json: 'mentor_model_ref' deve ser texto "
            "provider/modelo[#variante] ou null")
    ref = value
    if (not ref or ref != ref.strip()
            or any(ch.isspace() for ch in ref)
            or ref.count("#") > 1 or ref.endswith("#")):
        raise MentorError(
            "auto.json: 'mentor_model_ref' inválido; esperado "
            "provider/modelo[#variante]")
    provider, model, _variant = _parse_model_ref(ref)
    if not provider or not model:
        raise MentorError("auto.json: 'mentor_model_ref' inválido")
    if provider == "opencode-go":
        crit = str(criterion or "").strip()
        just = str(justification or "").strip()
        if crit not in PAID_CRITERIA or not just:
            raise MentorError(
                "auto.json: 'mentor_model_ref' opencode-go exige D-014 "
                "(mentor_paid_criterion válido + mentor_paid_justification); "
                "use o pool gratuito ou registre o critério/justificativa")
    return ref


def load_config(state_dir: Any = None, *,
                config_file: Optional[str] = None) -> dict[str, Any]:
    root = resolve_state_root(state_dir)
    path = Path(config_file) if config_file else \
        root / "dispatcher" / "auto.json"
    if not path.exists():
        return {
            "config_present": False,
            "mentor_enabled": DEFAULT_MENTOR_ENABLED,
            "mentor_max_messages_per_day":
                DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY,
            "mentor_max_tokens_per_day":
                DEFAULT_MENTOR_MAX_TOKENS_PER_DAY,
            "mentor_timeout_seconds": DEFAULT_MENTOR_TIMEOUT_SECONDS,
            "mentor_model_ref": DEFAULT_MODEL_REF,
        }
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MentorError(f"auto.json ilegível ({path}): {exc}")
    if not isinstance(raw, dict):
        raise MentorError("auto.json inválido: esperado objeto JSON")
    enabled = raw.get("mentor_enabled", DEFAULT_MENTOR_ENABLED)
    if not isinstance(enabled, bool):
        raise MentorError(
            "auto.json: 'mentor_enabled' deve ser true/false")
    max_messages = raw.get("mentor_max_messages_per_day",
                           DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY)
    if isinstance(max_messages, bool) or not isinstance(max_messages, int) \
            or max_messages < 0:
        raise MentorError(
            "auto.json: 'mentor_max_messages_per_day' deve ser inteiro >= 0")
    max_tokens = raw.get("mentor_max_tokens_per_day",
                         DEFAULT_MENTOR_MAX_TOKENS_PER_DAY)
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) \
            or max_tokens < 0:
        raise MentorError(
            "auto.json: 'mentor_max_tokens_per_day' deve ser inteiro >= 0")
    timeout = raw.get("mentor_timeout_seconds",
                      DEFAULT_MENTOR_TIMEOUT_SECONDS)
    if isinstance(timeout, bool) or not isinstance(timeout, int) \
            or timeout < MIN_MENTOR_TIMEOUT_SECONDS:
        raise MentorError(
            "auto.json: 'mentor_timeout_seconds' deve ser inteiro >= "
            f"{MIN_MENTOR_TIMEOUT_SECONDS}")
    criterion = raw.get("mentor_paid_criterion",
                        raw.get("paid_criterion"))
    justification = raw.get("mentor_paid_justification",
                            raw.get("paid_justification"))
    model_ref = validate_mentor_model_ref(
        raw.get("mentor_model_ref"), criterion=criterion,
        justification=justification)
    return {
        "config_present": True,
        "mentor_enabled": enabled,
        "mentor_max_messages_per_day": max_messages,
        "mentor_max_tokens_per_day": max_tokens,
        "mentor_timeout_seconds": timeout,
        "mentor_model_ref": model_ref,
    }


def _sensitive_key(key: Any) -> bool:
    text = str(key or "")
    lower = text.lower()
    if _SECRET_KEY_RE.fullmatch(lower):
        return True
    if any(part in lower for part in ("password", "passwd", "credential",
                                      "secret", "api_key", "apikey")):
        return True
    if lower.endswith("_token") and lower not in ("max_tokens",):
        return True
    return False


def _sanitize_string(value: Any, limit: int = 4000) -> str:
    text = str(value if value is not None else "")
    text = _ABS_PATH_RE.sub("<caminho-absoluto>", text)
    text = _SECRET_TEXT_RE.sub("<redigido>", text)
    text = _BEARER_RE.sub("<redigido>", text)
    if len(text) > limit:
        text = text[:limit] + "…"
    return text


def sanitize_context(value: Any, *, depth: int = 0) -> Any:
    """Remove segredos/chaves sensíveis e paths absolutos do host."""
    if depth > 10:
        return "<limite>"
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if _sensitive_key(key):
                continue
            result[str(key)] = sanitize_context(item, depth=depth + 1)
        return result
    if isinstance(value, list):
        return [sanitize_context(item, depth=depth + 1)
                for item in value[:100]]
    if isinstance(value, tuple):
        return [sanitize_context(item, depth=depth + 1)
                for item in value[:100]]
    if isinstance(value, (str, bytes)):
        return _sanitize_string(
            value.decode("utf-8", "replace") if isinstance(value, bytes)
            else value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _sanitize_string(value)


def context_sha256(context: Any) -> str:
    payload = context
    if isinstance(context, dict):
        payload = {k: v for k, v in context.items()
                   if k != "context_sha256"}
    sanitized = sanitize_context(payload)
    canonical = json.dumps(sanitized, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ------------------------------------------------------------ HTTP OpenCode

def _endpoint(root: Path) -> str:
    data = _read_json(root / "endpoint.json")
    if isinstance(data, dict):
        value = str(data.get("endpoint") or "").strip()
    elif isinstance(data, str):
        value = data.strip()
    else:
        value = ""
    return value or DEFAULT_ENDPOINT


def _credential(environ: Optional[Mapping[str, str]] = None) -> str:
    environ = os.environ if environ is None else environ
    for key in ("PW", "OPENCODE_SERVER_PASSWORD"):
        value = str(environ.get(key) or "")
        if value:
            return value
    cred_dir = str(environ.get("CREDENTIALS_DIRECTORY") or "")
    if cred_dir:
        path = Path(cred_dir) / CREDENTIAL_NAME
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def _auth_headers(password: str) -> dict[str, str]:
    if not password:
        return {}
    token = base64.b64encode(
        f"opencode:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 10.0):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


def _request(root: Path, method: str, path: str,
             payload: Any = None, *, timeout: float = 10.0) -> Any:
    if not path.startswith("/api/"):
        raise MentorError(f"caminho de API inválido: {path!r}")
    endpoint = _endpoint(root)
    password = _credential()
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    headers.update(_auth_headers(password))
    if endpoint.startswith("unix://"):
        socket_path = endpoint[len("unix://"):]
        if not socket_path:
            raise MentorError("endpoint unix sem socket")
        conn = _UnixHTTPConnection(socket_path, timeout=timeout)
        try:
            conn.request(method, path, body=body,
                         headers={"Host": "localhost", **headers})
            response = conn.getresponse()
            raw = response.read().decode("utf-8", "replace")
            status = response.status
        except OSError as exc:
            raise MentorError(f"falha na instância: {exc}") from exc
        finally:
            conn.close()
    else:
        request = urllib.request.Request(
            endpoint.rstrip("/") + path, data=body, headers=headers,
            method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = response.status
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read().decode("utf-8", "replace")
        except Exception as exc:
            raise MentorError(f"falha na instância: {exc}") from exc
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except ValueError:
        parsed = raw
    if status < 200 or status >= 300:
        detail = parsed if isinstance(parsed, str) else json.dumps(
            parsed, ensure_ascii=False)
        raise MentorHttpError(status, detail)
    return parsed


def _data(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict):
            return data
        return payload
    return {}


def _segment(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not _SESSION_ID_RE.fullmatch(text):
        raise MentorError(f"{label} inválido: {value!r}")
    return text


def _session_path(session_id: str, suffix: str = "") -> str:
    sid = _segment(session_id, "session_id")
    return f"/api/session/{urllib.parse.quote(sid, safe='')}{suffix}"


def _tokens_total(tokens: Any) -> float:
    if not isinstance(tokens, dict):
        return 0.0
    total = 0.0
    for value in tokens.values():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += float(value)
        elif isinstance(value, dict):
            total += sum(float(v) for v in value.values()
                         if isinstance(v, (int, float))
                         and not isinstance(v, bool))
    return total


def _session_evidence(root: Path, session_id: str) -> dict[str, Any]:
    payload = _request(root, "GET", _session_path(session_id),
                       timeout=10.0)
    session = _data(payload)
    permission = _request(
        root, "GET", _session_path(session_id, "/permission"), timeout=10.0)
    pending = permission.get("data") if isinstance(permission, dict) else None
    model = session.get("model") or {}
    return {
        "session_id": session.get("id"),
        "agent_id": session.get("agent"),
        "model_observed": _canonical_model_ref(
            model.get("providerID"), model.get("id"),
            model.get("variant")),
        "location": (session.get("location") or {}).get("directory"),
        "permissions": session.get("permissions"),
        "pending_permissions": len(pending) if isinstance(pending, list)
        else None,
        "tokens": session.get("tokens"),
        "cost": session.get("cost"),
        "time": session.get("time"),
    }


def _canonical_model_ref(provider: Any, model: Any,
                         variant: Any = None) -> str:
    if not provider or not model:
        return ""
    base = f"{provider}/{model}"
    if variant and variant != "none":
        return f"{base}#{variant}"
    return base


def _policy_is_read_only(policy: Any) -> bool:
    if not isinstance(policy, list):
        return True
    for rule in policy:
        if not isinstance(rule, dict):
            continue
        if rule.get("effect") == "allow" and \
                str(rule.get("action") or "").lower() in _FORBIDDEN_ACTIONS:
            return False
    return True


def _validate_session_evidence(evidence: dict[str, Any],
                               expected_model_ref: str,
                               expected_worktree: str) -> None:
    if evidence.get("model_observed") != expected_model_ref:
        raise MentorError(
            "sessão do mentor diverge no modelo: "
            f"observado={evidence.get('model_observed')!r}, "
            f"esperado={expected_model_ref!r}; prompt NÃO enviado")
    if evidence.get("agent_id") != AGENT_ID:
        raise MentorError(
            "sessão do mentor diverge no agente: "
            f"observado={evidence.get('agent_id')!r}, "
            f"esperado={AGENT_ID!r}; prompt NÃO enviado")
    location = evidence.get("location")
    expected = os.path.abspath(str(expected_worktree))
    observed = os.path.abspath(str(location)) if location else ""
    if observed != expected:
        raise MentorError(
            "sessão do mentor diverge no location: "
            f"observado={location!r}, esperado={expected_worktree!r}; "
            "prompt NÃO enviado")
    if not _policy_is_read_only(evidence.get("permissions")):
        raise MentorError(
            "sessão do mentor tem permissão de escrita/execução; "
            "prompt NÃO enviado")


def ensure_session(state_dir: Any, project_id: Any, *,
                   worktree: str,
                   model_ref: Optional[str] = None,
                   config: Optional[dict[str, Any]] = None
                   ) -> dict[str, Any]:
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    cfg = config if isinstance(config, dict) else load_config(root)
    expected_ref = model_ref or cfg.get("mentor_model_ref") or \
        DEFAULT_MODEL_REF
    expected_worktree = os.path.abspath(str(worktree or ""))
    if not worktree or not os.path.isdir(expected_worktree):
        raise MentorError(f"worktree do mentor ausente: {worktree!r}")
    with project_lock(root, pid):
        stored = _read_json(session_path(root, pid))
        if isinstance(stored, dict) and stored.get("session_id"):
            session_id = str(stored["session_id"])
            try:
                evidence = _session_evidence(root, session_id)
            except MentorHttpError as exc:
                if exc.status == 404:
                    evidence = None
                else:
                    raise
            if evidence is not None:
                _validate_session_evidence(
                    evidence, expected_ref, expected_worktree)
                stored["model_ref"] = expected_ref
                stored["worktree"] = expected_worktree
                _write_json_atomic(session_path(root, pid), stored)
                return {
                    "session_id": session_id,
                    "model_ref": expected_ref,
                    "worktree": expected_worktree,
                    "agent_id": AGENT_ID,
                    "created": False,
                }
        provider, model, variant = _parse_model_ref(expected_ref)
        payload = {
            "title": f"Mentor ({pid})",
            "agent": AGENT_ID,
            "model": {
                "id": model,
                "providerID": provider,
                "variant": variant or "none",
            },
            "location": {"directory": expected_worktree},
            "permissions": MENTOR_PERMISSION_POLICY,
        }
        response = _request(root, "POST", "/api/session", payload,
                            timeout=20.0)
        session_id = _data(response).get("id")
        if not isinstance(session_id, str) or not session_id:
            raise MentorError("criação da sessão do mentor sem id")
        evidence = _session_evidence(root, session_id)
        _validate_session_evidence(evidence, expected_ref, expected_worktree)
        record = {
            "project_id": pid,
            "session_id": session_id,
            "worktree": expected_worktree,
            "model_ref": expected_ref,
            "agent_id": AGENT_ID,
            "created_at": _iso(),
        }
        _write_json_atomic(session_path(root, pid), record)
        return {
            "session_id": session_id,
            "model_ref": expected_ref,
            "worktree": expected_worktree,
            "agent_id": AGENT_ID,
            "created": True,
        }


# ------------------------------------------------------- uso/histórico/auditoria

def _read_usage(root: Path, today: str) -> dict[str, Any]:
    data = _read_json(usage_path(root))
    if not isinstance(data, dict) or data.get("date") != today:
        return {"date": today, "messages": 0, "tokens": 0}
    messages = data.get("messages")
    tokens = data.get("tokens")
    return {
        "date": today,
        "messages": messages if isinstance(messages, int)
        and not isinstance(messages, bool) and messages >= 0 else 0,
        "tokens": tokens if isinstance(tokens, (int, float))
        and not isinstance(tokens, bool) and tokens >= 0 else 0,
    }


def _reserve_usage(root: Path, cfg: dict[str, Any], today: str
                   ) -> dict[str, Any]:
    limit_messages = cfg.get("mentor_max_messages_per_day",
                             DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY)
    limit_tokens = cfg.get("mentor_max_tokens_per_day",
                           DEFAULT_MENTOR_MAX_TOKENS_PER_DAY)
    with state_lock(root):
        usage = _read_usage(root, today)
        if usage["messages"] >= limit_messages:
            raise MentorError(
                "teto diário de mensagens do mentor atingido "
                f"({usage['messages']}/{limit_messages}); nada enviado")
        if usage["tokens"] >= limit_tokens:
            raise MentorError(
                "teto diário de tokens do mentor atingido "
                f"({usage['tokens']:.0f}/{limit_tokens}); nada enviado")
        snapshot = dict(usage)
        usage["messages"] += 1
        _write_json_atomic(usage_path(root), usage)
        return snapshot


def _rollback_usage(root: Path, today: str,
                    snapshot: Optional[dict[str, Any]] = None) -> None:
    with state_lock(root):
        usage = _read_usage(root, today)
        if snapshot is not None:
            # Preserva consumo de outras conversas concorrentes: desfaz
            # somente a reserva unitária desta tentativa.
            decrement = max(0, usage["messages"] - int(
                snapshot.get("messages") or 0))
            if decrement:
                usage["messages"] = max(0, usage["messages"] - 1)
        else:
            usage["messages"] = max(0, usage["messages"] - 1)
        _write_json_atomic(usage_path(root), usage)


def _commit_usage_tokens(root: Path, today: str, delta: float
                         ) -> dict[str, Any]:
    with state_lock(root):
        usage = _read_usage(root, today)
        if delta > 0:
            usage["tokens"] = round(float(usage["tokens"]) + float(delta), 2)
            if isinstance(usage["tokens"], float) and \
                    usage["tokens"].is_integer():
                usage["tokens"] = int(usage["tokens"])
        _write_json_atomic(usage_path(root), usage)
        return usage


def _append_history(root: Path, pid: str, entry: dict[str, Any]) -> None:
    with project_lock(root, pid):
        path = history_path(root, pid)
        data = _read_json(path)
        history = data if isinstance(data, list) else []
        history.append(entry)
        history = history[-HISTORY_LIMIT:]
        _write_json_atomic(path, history)


def read_history(state_dir: Any, project_id: Any, *,
                 limit: Optional[int] = None) -> list[dict[str, Any]]:
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    data = _read_json(history_path(root, pid))
    history = data if isinstance(data, list) else []
    entries = [item for item in history if isinstance(item, dict)]
    if limit is not None:
        entries = entries[-int(limit):]
    return entries


def _intent_view(record: dict[str, Any], file_name: str = "") -> dict[str, Any]:
    view = dict(record)
    if file_name and "file" not in view:
        view["file"] = file_name
    view.setdefault("status", "pending")
    return view


def read_intents(state_dir: Any, project_id: Any = None, *,
                 status: Optional[str] = None,
                 limit: Optional[int] = None) -> list[dict[str, Any]]:
    """Lista intenções do mentor sem criar diretório nem mutar estado."""
    root = resolve_state_root(state_dir)
    directory = mentor_dir(root) / "intents"
    if not directory.is_dir():
        return []
    pid = _project_id(project_id) if project_id not in (None, "") else None
    entries: list[dict[str, Any]] = []
    try:
        paths = sorted(directory.glob("*.json"))
    except OSError:
        return []
    for path in paths:
        record = _read_json(path)
        if not isinstance(record, dict):
            continue
        record_pid = str(record.get("project_id") or "").strip()
        if pid is not None and record_pid and record_pid != pid:
            continue
        status_value = str(record.get("status") or "pending")
        if status is not None and status_value != str(status):
            continue
        entries.append(_intent_view(record, path.name))
    entries.sort(key=lambda item: (
        str(item.get("created_at") or ""), str(item.get("file") or "")))
    if limit is not None:
        entries = entries[-int(limit):]
    return entries


def load_intent(state_dir: Any, project_id: Any,
                intent_id: Any) -> Optional[dict[str, Any]]:
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    raw = str(intent_id or "").strip()
    if not raw:
        return None
    candidates = {raw}
    if raw.endswith(".json"):
        candidates.add(raw[:-5])
    for item in read_intents(root, pid):
        file_name = str(item.get("file") or "")
        stem = file_name[:-5] if file_name.endswith(".json") else file_name
        if (str(item.get("intent_id") or "") in candidates
                or str(item.get("id") or "") in candidates
                or file_name in candidates or stem in candidates
                or stem == f"{pid}-{raw}"):
            return item
    return None


def create_intent(state_dir: Any, project_id: Any, text: Any = "", *,
                  mission: Optional[dict[str, Any]] = None,
                  proposal_file: Optional[str] = None,
                  item_id: Optional[str] = None,
                  paths: Optional[Sequence[str] | str] = None,
                  worktree: Optional[str] = None,
                  source: Optional[dict[str, Any]] = None,
                  authorized_by: str = "painel",
                  now: Optional[datetime.datetime] = None
                  ) -> dict[str, Any]:
    """Registra uma intenção do mentor em <state>/mentor/intents/.

    A intenção fica pendente para aparecer como decisão humana
    (kind=mentor_intent); criar não enfileira nem chama o coordenador.
    Conteúdo de exibição/fonte é sanitizado; segredos e paths absolutos
    do host não entram na intenção. Dedup por impressão digital evita
    cartões duplicados para a mesma intenção pendente.
    """
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    clean_text = _sanitize_string(str(text or "").strip(), QUESTION_LIMIT)
    clean_mission = None
    if mission is not None:
        if not isinstance(mission, dict):
            raise MentorError("mission da intenção deve ser objeto")
        try:
            clean_mission = json.loads(json.dumps(
                mission, ensure_ascii=False, sort_keys=True))
        except (TypeError, ValueError) as exc:
            raise MentorError(f"mission da intenção inválida: {exc}") from exc
    clean_proposal = None
    if proposal_file not in (None, ""):
        clean_proposal = Path(str(proposal_file)).name.strip()
        if not clean_proposal or clean_proposal in (".", ".."):
            raise MentorError("proposal_file da intenção inválido")
    clean_item = None
    if item_id not in (None, ""):
        clean_item = str(item_id).strip()
        if not _INTENT_ITEM_RE.fullmatch(clean_item):
            raise MentorError(f"item_id da intenção inválido: {item_id!r}")
    clean_paths: list[str] = []
    if isinstance(paths, str):
        raw_paths = [part for part in re.split(r"[\s,;]+", paths) if part]
    elif isinstance(paths, (list, tuple)):
        raw_paths = [str(part).strip() for part in paths if str(part).strip()]
    else:
        raw_paths = []
    for raw in raw_paths[:100]:
        if len(raw) > 200:
            raise MentorError("path da intenção excessivamente longo")
        clean_paths.append(_sanitize_string(raw, 200))
    clean_worktree = str(worktree).strip() if worktree not in (None, "") \
        else None
    clean_source = sanitize_context(source) if isinstance(source, dict) \
        else None
    if clean_source is not None:
        # Fonte é só rastro resumido da conversa; não duplica o texto
        # integral da resposta dentro do arquivo de intenção.
        clean_source = {
            "question": _sanitize_string(
                str(clean_source.get("question") or ""), 500),
            "answer_excerpt": _sanitize_string(
                str(clean_source.get("answer")
                    or clean_source.get("answer_excerpt") or ""), 1000),
            "asked_at": clean_source.get("asked_at"),
            "model_ref": clean_source.get("model_ref"),
            "context_sha256": clean_source.get("context_sha256"),
        }
    if not (clean_text or clean_mission or clean_proposal or clean_item):
        raise MentorError("intenção do mentor vazia")
    fingerprint_material = {
        "project_id": pid,
        "text": clean_text,
        "mission_id": (clean_mission or {}).get("mission_id")
        if isinstance(clean_mission, dict) else None,
        "proposal_file": clean_proposal,
        "item_id": clean_item,
        "paths": clean_paths,
    }
    fingerprint = hashlib.sha256(json.dumps(
        fingerprint_material, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    intent_id = "mi-" + fingerprint[:16]
    with project_lock(root, pid):
        directory = _ensure_intents_dir(root)
        for existing in read_intents(root, pid):
            if str(existing.get("fingerprint") or "") == fingerprint:
                existing["dedup"] = True
                return existing
        record = {
            "intent_id": intent_id,
            "project_id": pid,
            "kind": "mentor_intent",
            "status": "pending",
            "text": clean_text,
            "mission": clean_mission,
            "proposal_file": clean_proposal,
            "item_id": clean_item,
            "paths": clean_paths,
            "worktree": clean_worktree,
            "source": clean_source,
            "fingerprint": fingerprint,
            "created_at": _iso(now),
            "created_by": authorized_by,
        }
        record = {key: value for key, value in record.items()
                  if value is not None}
        path = directory / f"{pid}-{intent_id}.json"
        _write_json_atomic(path, record)
        view = _intent_view(record, path.name)
        view["dedup"] = False
        return view


def mark_intent(state_dir: Any, project_id: Any, intent_id: Any,
                **updates: Any) -> dict[str, Any]:
    """Atualiza uma intenção existente preservando o arquivo como evidência."""
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    for protected in ("intent_id", "project_id", "kind", "fingerprint"):
        updates.pop(protected, None)
    with project_lock(root, pid):
        view = load_intent(root, pid, intent_id)
        if view is None:
            raise MentorError("intenção do mentor não encontrada")
        file_name = Path(str(view.get("file") or "")).name
        if not file_name:
            raise MentorError("arquivo da intenção inválido")
        path = intents_dir(root) / file_name
        record = _read_json(path)
        if not isinstance(record, dict):
            raise MentorError("arquivo da intenção inválido")
        record.update(updates)
        record["updated_at"] = _iso()
        _write_json_atomic(path, record)
        return _intent_view(record, file_name)


def _append_audit(root: Path, record: dict[str, Any]) -> Optional[str]:
    path = root / "approvals.jsonl"
    try:
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False,
                                    sort_keys=True) + "\n")
        return None
    except OSError as exc:
        return str(exc)


def _status_payload(root: Path, pid: str, cfg: dict[str, Any],
                    now: Optional[datetime.datetime] = None) -> dict[str, Any]:
    now = now or _now()
    today = _today(now)
    usage = _read_usage(root, today)
    limit_messages = cfg.get("mentor_max_messages_per_day",
                             DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY)
    limit_tokens = cfg.get("mentor_max_tokens_per_day",
                           DEFAULT_MENTOR_MAX_TOKENS_PER_DAY)
    pending = _read_json(request_path(root, pid))
    if isinstance(pending, dict):
        pending_view = {
            "request_id": pending.get("request_id"),
            "question": pending.get("question"),
            "started_at": pending.get("started_at"),
            "context_sha256": pending.get("context_sha256"),
        }
    else:
        pending_view = None
    last_error = _read_json(last_error_path(root, pid))
    if not isinstance(last_error, dict):
        last_error = None
    session = _read_json(session_path(root, pid))
    session_id = session.get("session_id") if isinstance(
        session, dict) else None
    paused = _paused(root)
    enabled = bool(cfg.get("mentor_enabled"))
    blocked_reason = None
    if not enabled:
        blocked_reason = "Mentor LLM desligado (mentor_enabled=false)"
    elif paused:
        blocked_reason = "fila pausada (PAUSED); retome a fila para perguntar"
    elif usage["messages"] >= limit_messages:
        blocked_reason = (
            f"teto diário de mensagens do mentor atingido "
            f"({usage['messages']}/{limit_messages})")
    elif usage["tokens"] >= limit_tokens:
        blocked_reason = (
            f"teto diário de tokens do mentor atingido "
            f"({usage['tokens']:.0f}/{limit_tokens})")
    history = read_history(root, pid)
    return {
        "ok": True,
        "project_id": pid,
        "enabled": enabled,
        "paused": paused,
        "model_ref": cfg.get("mentor_model_ref") or DEFAULT_MODEL_REF,
        "limits": {
            "messages": limit_messages,
            "tokens": limit_tokens,
            "timeout_seconds": cfg.get(
                "mentor_timeout_seconds", DEFAULT_MENTOR_TIMEOUT_SECONDS),
        },
        "usage": usage,
        "remaining": {
            "messages": max(0, limit_messages - usage["messages"]),
            "tokens": max(0, round(float(limit_tokens)
                                   - float(usage["tokens"]), 2)),
        },
        "blocked_reason": blocked_reason,
        "pending": pending_view,
        "last_error": last_error,
        "session_id": session_id,
        "history_count": len(history),
    }


def status(state_dir: Any = None, project_id: Any = None, *,
           config: Optional[dict[str, Any]] = None,
           config_file: Optional[str] = None,
           now: Optional[datetime.datetime] = None) -> dict[str, Any]:
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    cfg = config if isinstance(config, dict) else load_config(
        root, config_file=config_file)
    return _status_payload(root, pid, cfg, now=now)


def submit_request(state_dir: Any, project_id: Any, question: str,
                   context: dict[str, Any], *, worktree: str,
                   model_ref: Optional[str] = None,
                   config: Optional[dict[str, Any]] = None,
                   config_file: Optional[str] = None,
                   now: Optional[datetime.datetime] = None
                   ) -> dict[str, Any]:
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    cfg = config if isinstance(config, dict) else load_config(
        root, config_file=config_file)
    current = _status_payload(root, pid, cfg, now=now)
    if current.get("blocked_reason"):
        raise MentorError(str(current["blocked_reason"]))
    if current.get("pending"):
        raise MentorError(
            "já existe uma pergunta do mentor em andamento para este projeto")
    question_text = str(question or "").strip()
    if not question_text:
        raise MentorError("pergunta do mentor vazia")
    if len(question_text) > QUESTION_LIMIT:
        raise MentorError(
            f"pergunta do mentor excede {QUESTION_LIMIT} caracteres")
    sanitized = sanitize_context(context)
    digest = context_sha256(sanitized)
    request_id = "msg_" + hashlib.sha256(json.dumps(
        {"project": pid, "question": question_text,
         "context": digest, "at": _iso(now)},
        sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:32]
    record = {
        "request_id": request_id,
        "project_id": pid,
        "question": question_text,
        "worktree": os.path.abspath(str(worktree or "")),
        "model_ref": model_ref or cfg.get("mentor_model_ref")
        or DEFAULT_MODEL_REF,
        "context": sanitized,
        "context_sha256": digest,
        "started_at": _iso(now),
        "requested_by": "painel",
    }
    with project_lock(root, pid):
        if request_path(root, pid).exists():
            raise MentorError(
                "já existe uma pergunta do mentor em andamento para este projeto")
        _write_json_atomic(request_path(root, pid), record)
        try:
            last_error_path(root, pid).unlink()
        except OSError:
            pass
    return {"ok": True, "request_id": request_id,
            "context_sha256": digest, "status": "thinking"}


def clear_session(state_dir: Any, project_id: Any
                  ) -> dict[str, Any]:
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    directory = _ensure_mentor_dir(root)
    with project_lock(root, pid):
        stamp = _now().strftime("%Y%m%dT%H%M%SZ")
        history = history_path(root, pid)
        archived = None
        if history.exists():
            target = directory / f"{pid}-{stamp}.json"
            counter = 1
            while target.exists():
                target = directory / f"{pid}-{stamp}-{counter}.json"
                counter += 1
            os.chmod(history, 0o600)
            os.replace(history, target)
            archived = str(target)
        _write_json_atomic(history, [])
        session_file = session_path(root, pid)
        old_session = _read_json(session_file)
        if isinstance(old_session, dict):
            # Evidência do session_id fica no arquivo arquivado de histórico?
            # garante registro sem apagar rastro no diretório mentor/.
            if archived:
                try:
                    data = _read_json(Path(archived))
                    if isinstance(data, list):
                        data.append({"cleared_session": old_session,
                                     "cleared_at": _iso()})
                        _write_json_atomic(Path(archived), data)
                except OSError:
                    pass
            try:
                session_file.unlink()
            except OSError:
                pass
    return {"ok": True, "project_id": pid, "archived": archived,
            "history_count": 0}


def _assistant_messages(root: Path, session_id: str
                        ) -> tuple[list[dict[str, Any]], set[str]]:
    payload = _request(
        root, "GET",
        _session_path(session_id, "/message?limit=50&order=desc"),
        timeout=15.0)
    messages = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(messages, list):
        return [], set()
    rows = [item for item in messages if isinstance(item, dict)]
    ids = {str(item.get("id") or "") for item in rows}
    return rows, ids


def _extract_assistant(rows: list[dict[str, Any]],
                       before_ids: set[str]) -> Optional[dict[str, str]]:
    for item in rows:
        if item.get("type") != "assistant":
            continue
        message_id = str(item.get("id") or "")
        if not message_id or message_id in before_ids:
            continue
        text = "\n".join(
            str(part.get("text") or "")
            for part in item.get("content") or []
            if isinstance(part, dict) and part.get("type") == "text")
        text = text.strip()
        if text:
            return {"message_id": message_id, "text": text}
    return None


def _mentor_system_prompt() -> str:
    return (
        "Você é o Mentor do Better Talker, em modo SOMENTE LEITURA.\n"
        "Explique em português do Brasil, de forma acessível, o que "
        "aconteceu, por que e quais opções reais existem para a decisão "
        "humana. Contraste as opções, aponte riscos e cite mission_id, "
        "arquivo:linha ou pr_url quando estiverem nos fatos. Quando não "
        "houver evidência nos fatos, diga explicitamente 'sem evidência' "
        "e não invente. NUNCA decida pelo mantenedor e NUNCA aprove, "
        "enfileire, mergeie, execute ação ou altere configuração/estado. "
        "Não peça senhas, tokens ou credenciais. Responda apenas com a "
        "explicação e as opções humanas.")


def _build_prompt(question: str, context: dict[str, Any],
                  digest: str) -> str:
    context_json = json.dumps(context, ensure_ascii=False, sort_keys=True,
                              separators=(",", ":"))
    return (
        f"{_mentor_system_prompt()}\n\n"
        f"[FATOS VERIFICÁVEIS — contexto sanitizado, context_sha256={digest}]\n"
        f"{context_json}\n\n"
        f"[PERGUNTA DO MANTENEDOR]\n{question}\n")


def _session_tokens(root: Path, session_id: str) -> float:
    payload = _request(root, "GET", _session_path(session_id), timeout=10.0)
    session = _data(payload)
    return _tokens_total(session.get("tokens"))


def ask(state_dir: Any, project_id: Any, question: str,
        context: dict[str, Any], *, worktree: str,
        model_ref: Optional[str] = None,
        config: Optional[dict[str, Any]] = None,
        config_file: Optional[str] = None,
        authorized_by: str = "painel",
        timeout_seconds: Optional[float] = None,
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        now: Optional[datetime.datetime] = None,
        request_id: Optional[str] = None,
        question_limit: int = QUESTION_LIMIT
        ) -> dict[str, Any]:
    root = resolve_state_root(state_dir)
    pid = _project_id(project_id)
    cfg = config if isinstance(config, dict) else load_config(
        root, config_file=config_file)
    if not cfg.get("mentor_enabled", DEFAULT_MENTOR_ENABLED):
        raise MentorError("Mentor LLM desligado (mentor_enabled=false)")
    if _paused(root):
        raise MentorError(
            "fila pausada (PAUSED); retome a fila para perguntar ao mentor")
    question_text = str(question or "").strip()
    if not question_text:
        raise MentorError("pergunta do mentor vazia")
    if len(question_text) > question_limit:
        raise MentorError(
            f"pergunta do mentor excede {question_limit} caracteres")
    sanitized = sanitize_context(context)
    digest = context_sha256(sanitized)
    today = _today(now)
    snapshot = _reserve_usage(root, cfg, today)
    try:
        session = ensure_session(
            root, pid, worktree=worktree,
            model_ref=model_ref or cfg.get("mentor_model_ref")
            or DEFAULT_MODEL_REF, config=cfg)
        session_id = str(session["session_id"])
        expected_ref = str(session["model_ref"])
        before_tokens = _session_tokens(root, session_id)
        rows_before, before_ids = _assistant_messages(root, session_id)
        request_id = request_id or ("msg_" + hashlib.sha256(json.dumps(
            {"project": pid, "question": question_text,
             "context": digest, "at": _iso(now),
             "nonce": time.time_ns()}, sort_keys=True,
            ensure_ascii=False).encode("utf-8")).hexdigest()[:32])
        # OpenCode exige id de mensagem iniciado por "msg_"; request_id
        # legado (mentor-...) é normalizado sem perder a correlação.
        raw_request_id = str(request_id)
        prompt_id = raw_request_id if raw_request_id.startswith("msg_") else \
            "msg_" + hashlib.sha256(raw_request_id.encode("utf-8")
                                    ).hexdigest()[:32]
        prompt = _build_prompt(question_text, sanitized, digest)
        response = _request(
            root, "POST", _session_path(session_id, "/prompt"),
            {"id": prompt_id, "text": prompt,
             "metadata": {"mentor": True, "project_id": pid,
                          "context_sha256": digest}},
            timeout=20.0)
        observed_id = _data(response).get("id")
        if observed_id != prompt_id:
            raise MentorError(
                "prompt do mentor sem confirmação exata "
                f"(id={observed_id!r}, esperado={prompt_id!r})")
        timeout = float(timeout_seconds or cfg.get(
            "mentor_timeout_seconds", DEFAULT_MENTOR_TIMEOUT_SECONDS))
        deadline = clock() + timeout
        previous = None
        stable = 0
        final: Optional[dict[str, str]] = None
        last_evidence: dict[str, Any] = {}
        last_error: Optional[str] = None
        while True:
            try:
                rows, _ids = _assistant_messages(root, session_id)
                current = _extract_assistant(rows, before_ids)
                last_evidence = _session_evidence(root, session_id)
                idle = bool((last_evidence.get("time") or {}).get("idle"))
                tokens_total = _tokens_total(last_evidence.get("tokens"))
                if current is not None:
                    if previous is not None and \
                            current["text"] == previous["text"] and \
                            current["message_id"] == previous["message_id"]:
                        stable += 1
                    else:
                        stable = 0
                    previous = current
                    if stable >= 2 and idle and tokens_total > 0:
                        final = current
                        break
            except Exception as exc:
                last_error = str(exc)
            remaining = deadline - clock()
            if remaining <= 0:
                break
            if poll_seconds > 0:
                sleep(min(float(poll_seconds), remaining))
            else:
                sleep(0)
        if final is None:
            detail = f" ({last_error})" if last_error else ""
            raise MentorError(
                f"timeout aguardando resposta estável do mentor{detail}")
        final_tokens = _tokens_total(last_evidence.get("tokens"))
        raw_delta = max(0.0, final_tokens - before_tokens)
        delta: int | float = int(raw_delta) if \
            float(raw_delta).is_integer() else round(raw_delta, 2)
        usage = _commit_usage_tokens(root, today, delta)
        entry = {
            "project_id": pid,
            "question": question_text,
            "answer": final["text"],
            "message_id": final["message_id"],
            "session_id": session_id,
            "model_ref": expected_ref,
            "tokens": delta,
            "context_sha256": digest,
            "asked_at": _iso(now),
        }
        _append_history(root, pid, entry)
        audit_warning = _append_audit(root, {
            "action": "mentor_ask",
            "authorized_by": authorized_by,
            "at": _iso(now),
            "project_id": pid,
            "session_id": session_id,
            "model_ref": expected_ref,
            "context_sha256": digest,
            "tokens": delta,
            "message_id": final["message_id"],
            "usage": {"date": today, "messages": usage["messages"],
                      "tokens": usage["tokens"]},
        })
        result = {
            "ok": True,
            "project_id": pid,
            "answer": final["text"],
            "message_id": final["message_id"],
            "session_id": session_id,
            "request_id": prompt_id,
            "model_ref": expected_ref,
            "tokens": delta,
            "context_sha256": digest,
            "usage": usage,
            "limits": {
                "messages": cfg.get("mentor_max_messages_per_day",
                                    DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY),
                "tokens": cfg.get("mentor_max_tokens_per_day",
                                  DEFAULT_MENTOR_MAX_TOKENS_PER_DAY),
            },
        }
        if audit_warning:
            result["warning"] = f"falha ao auditar: {audit_warning}"
        return result
    except Exception:
        _rollback_usage(root, today, snapshot)
        raise


# ------------------------------------------------------------------- CLI

def _write_last_error(root: Path, pid: str, error: str) -> None:
    try:
        _write_json_atomic(last_error_path(root, pid), {
            "error": error, "at": _iso()})
    except OSError:
        pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mentor LLM read_only do painel (AUTO-6)")
    parser.add_argument("--state", default=os.environ.get(
        "BETTER_TALKER_STATE_DIR",
        str(Path.home() / ".local" / "state" / "better-talker")))
    parser.add_argument("--state-file", default=None)
    parser.add_argument("--project", required=True)
    parser.add_argument("--request-file")
    parser.add_argument("--question")
    parser.add_argument("--worktree")
    parser.add_argument("--model-ref")
    parser.add_argument("--authorized-by", default="cli")
    parser.add_argument("--poll-seconds", type=float,
                        default=DEFAULT_POLL_SECONDS)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--clear", action="store_true")
    parser.add_argument("--ask", action="store_true")
    args = parser.parse_args(argv)
    state_arg = args.state_file or args.state
    root = resolve_state_root(state_arg)
    try:
        pid = _project_id(args.project)
        if args.status:
            print(json.dumps(status(root, pid), ensure_ascii=False,
                             indent=2, sort_keys=True))
            return 0
        if args.clear:
            print(json.dumps(clear_session(root, pid), ensure_ascii=False,
                             indent=2, sort_keys=True))
            return 0
        request_file = Path(args.request_file) if args.request_file \
            else request_path(root, pid)
        request = _read_json(request_file)
        if not isinstance(request, dict):
            raise MentorError(
                f"request do mentor inválido/ausente: {request_file}")
        question = str(request.get("question") or args.question or "")
        context = request.get("context")
        if not isinstance(context, dict):
            context = {}
        worktree = str(request.get("worktree") or args.worktree or "")
        model_ref = request.get("model_ref") or args.model_ref
        try:
            result = ask(
                root, pid, question, context, worktree=worktree,
                model_ref=model_ref, authorized_by=args.authorized_by,
                request_id=request.get("request_id"),
                poll_seconds=args.poll_seconds)
            try:
                request_file.unlink()
            except OSError:
                pass
            try:
                last_error_path(root, pid).unlink()
            except OSError:
                pass
            print(json.dumps(result, ensure_ascii=False, indent=2,
                             sort_keys=True))
            return 0
        except Exception as exc:
            _write_last_error(root, pid, str(exc))
            try:
                request_file.unlink()
            except OSError:
                pass
            print(json.dumps({"ok": False, "error": str(exc)},
                             ensure_ascii=False))
            return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)},
                         ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
