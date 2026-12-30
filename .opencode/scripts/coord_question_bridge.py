#!/usr/bin/env python3
"""Ponte de perguntas dos agentes (AUTO-10).

Lê os formulários pendentes das sessões ativas (``GET /api/session/{id}/form``)
e permite responder (``POST .../form/{formID}/reply``) ou interromper a sessão
(``POST .../interrupt``) + encerrar a missão sem reenvio via
``coord_dispatcher.py --close-unknown``.

Módulo de biblioteca puro (somente stdlib): NÃO importa coord_dispatcher nem
coord_coordinator, para poder ser usado no painel em threads de background sem
disparar ``signal.signal`` no import de coord_checkpoint. Toda a credencial é
lida de PW/OPENCODE_SERVER_PASSWORD ou da credencial do systemd e nunca é
incluída em logs, arquivos ou linhas de comando.
"""
from __future__ import annotations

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
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

DEFAULT_ENDPOINT = "http://127.0.0.1:42623"
WAITS_NAME = "question-waits.json"
DEFAULT_QUESTION_TIMEOUT_SECONDS = 900
ACTIVE_STATES = ("RUNNING", "DISPATCHING")
CREDENTIAL_NAME = "opencode-password"
_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,200}$")


class QuestionBridgeError(RuntimeError):
    """Falha controlada da ponte de perguntas."""


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt: datetime.datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _parse_time(value: Any) -> Optional[datetime.datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(
        tzinfo=datetime.timezone.utc)


def _resolve_root(state_dir: str | os.PathLike) -> Path:
    """Aceita raiz do estado, diretório dispatcher/ ou arquivo state.json."""
    path = Path(state_dir).expanduser()
    try:
        path = path.resolve()
    except OSError:
        pass
    if path.suffix == ".json":
        path = path.parent
    if path.name == "dispatcher":
        return path.parent
    return path


def _state_file(root: Path) -> Path:
    return root / "dispatcher" / "state.json"


def _read_json(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _read_state(root: Path) -> dict:
    data = _read_json(_state_file(root))
    return data if isinstance(data, dict) else {}


def _endpoint(root: Path) -> str:
    data = _read_json(root / "endpoint.json") or {}
    if isinstance(data, dict):
        value = str(data.get("endpoint") or "").strip()
    else:
        value = str(data).strip()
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


def _request_json(state_dir: str | os.PathLike, method: str, path: str,
                  payload: Any = None, *, timeout: float = 10.0) -> Any:
    """GET/POST JSON na instância; aceita endpoint http:// ou unix:// (testes)."""
    if not path.startswith("/api/"):
        raise QuestionBridgeError(f"caminho de API inválido: {path!r}")
    root = _resolve_root(state_dir)
    endpoint = _endpoint(root)
    password = _credential()
    headers = {"Accept": "application/json"}
    body: Optional[bytes] = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    headers.update(_auth_headers(password))
    if endpoint.startswith("unix://"):
        socket_path = endpoint[len("unix://"):]
        if not socket_path:
            raise QuestionBridgeError("endpoint unix sem socket")
        conn = _UnixHTTPConnection(socket_path, timeout=timeout)
        try:
            conn.request(method, path, body=body,
                         headers={"Host": "localhost", **headers})
            response = conn.getresponse()
            raw = response.read().decode("utf-8", "replace")
            status = response.status
        except OSError as exc:
            raise QuestionBridgeError(f"falha na instância: {exc}") from exc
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
            raise QuestionBridgeError(f"falha na instância: {exc}") from exc
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except ValueError:
        parsed = raw
    if status < 200 or status >= 300:
        detail = parsed if isinstance(parsed, str) else json.dumps(
            parsed, ensure_ascii=False)[:300]
        raise QuestionBridgeError(f"HTTP {status}: {detail[:300]}")
    return parsed


def _segment(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not _SAFE_SEGMENT.match(text):
        raise QuestionBridgeError(f"{label} inválido: {value!r}")
    return text


def _session_path(session_id: str, suffix: str = "") -> str:
    sid = _segment(session_id, "session_id")
    return f"/api/session/{urllib.parse.quote(sid, safe='')}{suffix}"


def _form_path(session_id: str, form_id: str, suffix: str) -> str:
    sid = _segment(session_id, "session_id")
    fid = _segment(form_id, "form_id")
    return (f"/api/session/{urllib.parse.quote(sid, safe='')}/form/"
            f"{urllib.parse.quote(fid, safe='')}{suffix}")


def session_forms(state_dir: str | os.PathLike,
                  session_id: str) -> list[dict[str, Any]]:
    payload = _request_json(state_dir, "GET",
                            _session_path(session_id, "/form"))
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def session_form_detail(state_dir: str | os.PathLike, session_id: str,
                        form_id: str) -> dict[str, Any]:
    payload = _request_json(state_dir, "GET",
                            _form_path(session_id, form_id, ""))
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        return payload["data"]
    if isinstance(payload, dict):
        return payload
    raise QuestionBridgeError("resposta de form inválida")


def form_status(form: Mapping[str, Any]) -> Optional[str]:
    state = form.get("state")
    if isinstance(state, dict) and isinstance(state.get("status"), str):
        return state["status"]
    if isinstance(form.get("status"), str):
        return form["status"]
    return None


def reply_form(state_dir: str | os.PathLike, session_id: str, form_id: str,
               answer: Mapping[str, Any]) -> Any:
    if not isinstance(answer, Mapping):
        raise QuestionBridgeError("answer deve ser objeto")
    return _request_json(state_dir, "POST",
                         _form_path(session_id, form_id, "/reply"),
                         {"answer": dict(answer)})


def interrupt_session(state_dir: str | os.PathLike, session_id: str) -> Any:
    return _request_json(state_dir, "POST",
                         _session_path(session_id, "/interrupt"), {})


def _normalize_option(raw: Any) -> dict[str, str]:
    if isinstance(raw, dict):
        value = raw.get("value")
        if value is None:
            value = raw.get("id")
        if value is None:
            value = raw.get("label")
        if value is None:
            value = raw.get("text")
        if value is None:
            value = raw.get("title")
        if value is None:
            value = ""
        value_text = str(value)
        label = raw.get("label")
        if label is None:
            label = raw.get("text")
        if label is None:
            label = raw.get("title")
        if label is None:
            label = value_text
        return {"value": value_text, "label": str(label)}
    text = str(raw)
    return {"value": text, "label": text}


def field_type(raw: Mapping[str, Any]) -> str:
    value = str(raw.get("type") or "string").strip().lower()
    if "multi" in value and "select" in value:
        return "multiselect"
    if value in ("text", "string", "textarea"):
        return "string"
    if value in ("number", "numeric", "integer", "float"):
        return "number"
    if value in ("boolean", "bool"):
        return "boolean"
    return value


def normalized_fields(fields: Any) -> list[dict[str, Any]]:
    if not isinstance(fields, list):
        return []
    result: list[dict[str, Any]] = []
    for index, raw in enumerate(fields):
        if not isinstance(raw, dict):
            continue
        key = raw.get("id")
        if key is None:
            key = raw.get("name")
        if key is None:
            key = raw.get("key")
        if key is None:
            key = f"q{index}"
        label = raw.get("label")
        if label is None:
            label = raw.get("title")
        if label is None:
            label = raw.get("question")
        if label is None:
            label = raw.get("prompt")
        if label is None:
            label = raw.get("description")
        if label is None:
            label = str(key)
        description = raw.get("description")
        if description is None:
            description = raw.get("hint") or ""
        metadata = raw.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        custom = raw.get("custom")
        if custom is None:
            custom = metadata.get("custom")
        raw_options = raw.get("options")
        options = [_normalize_option(item) for item in raw_options] \
            if isinstance(raw_options, list) else []
        result.append({
            "id": str(key),
            "type": field_type(raw),
            "label": str(label),
            "description": str(description or ""),
            "options": options,
            "custom": bool(custom),
            "required": raw.get("required", True) is not False,
            "metadata": metadata,
        })
    return result


_MISSING = object()


def validate_answer(form_detail: Mapping[str, Any],
                    answer: Any) -> dict[str, Any]:
    """Confere chaves qN e tipos (string, string[], number, boolean)."""
    if not isinstance(form_detail, Mapping):
        return {"ok": False, "error": "form inválido"}
    if not isinstance(answer, Mapping):
        return {"ok": False, "error": "answer deve ser objeto"}
    fields = normalized_fields(form_detail.get("fields"))
    if not fields:
        return {"ok": False, "error": "form sem campos"}
    by_id = {field["id"]: field for field in fields}
    unknown = [str(key) for key in answer if key not in by_id]
    if unknown:
        return {"ok": False,
                "error": f"chave(s) desconhecida(s) no formulário: {unknown}"}
    normalized: dict[str, Any] = {}
    for field in fields:
        key = field["id"]
        kind = field["type"]
        value = answer.get(key, _MISSING)
        required = bool(field.get("required", True))
        if value is _MISSING:
            if required:
                return {"ok": False,
                        "error": f"resposta ausente para {key!r}"}
            continue
        if kind == "string":
            if not isinstance(value, str):
                return {"ok": False,
                        "error": f"{key!r} deve ser texto (string)"}
            cleaned = value.strip()
            if required and not cleaned:
                return {"ok": False,
                        "error": f"{key!r} não pode ficar vazio"}
            normalized[key] = cleaned
        elif kind == "multiselect":
            if not isinstance(value, list):
                return {"ok": False,
                        "error": f"{key!r} deve ser lista de opções (string[])"}
            allowed = {option["value"] for option in field.get("options") or []}
            cleaned_list: list[str] = []
            for item in value:
                if not isinstance(item, str):
                    return {"ok": False,
                            "error": f"{key!r} contém item não textual"}
                text = item.strip()
                if not text:
                    continue
                if allowed and text not in allowed and not field.get("custom"):
                    return {"ok": False,
                            "error": f"opção inválida para {key!r}: {text!r}"}
                cleaned_list.append(text)
            if required and not cleaned_list:
                return {"ok": False,
                        "error": f"{key!r} exige ao menos uma opção"}
            normalized[key] = cleaned_list
        elif kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return {"ok": False,
                        "error": f"{key!r} deve ser número"}
            normalized[key] = value
        elif kind == "boolean":
            if not isinstance(value, bool):
                return {"ok": False,
                        "error": f"{key!r} deve ser booleano"}
            normalized[key] = value
        else:
            if not isinstance(value, (str, int, float, bool, list)):
                return {"ok": False,
                        "error": f"{key!r} tem tipo não suportado: {kind!r}"}
            normalized[key] = value
    return {"ok": True, "answer": normalized}


@contextlib.contextmanager
def _waits_lock(root: Path):
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock_path = root / (WAITS_NAME + ".lock")
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(lock_path), flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _read_waits(root: Path) -> dict[str, dict[str, Any]]:
    path = root / WAITS_NAME
    if not path.exists():
        return {}
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path), flags)
    with os.fdopen(fd, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        return {}
    return {str(key): value for key, value in data.items()
            if isinstance(value, dict)}


def _write_waits(root: Path, waits: Mapping[str, Any]) -> None:
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = root / WAITS_NAME
    tmp = root / (WAITS_NAME + ".tmp")
    flags = (os.O_WRONLY | os.O_CREAT | os.O_TRUNC
             | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(str(tmp), flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(waits, handle, ensure_ascii=False, indent=2,
                      sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def collect_pending_questions(state_dir: str | os.PathLike,
                              *, active_states: tuple[str, ...] = ACTIVE_STATES,
                              now: Optional[datetime.datetime] = None
                              ) -> list[dict[str, Any]]:
    """Cruza missões ativas com formulários pending; persiste first_seen."""
    root = _resolve_root(state_dir)
    state = _read_state(root)
    by_session: dict[str, tuple[str, dict[str, Any]]] = {}
    for mission_id, record in (state.get("missions") or {}).items():
        if not isinstance(record, dict):
            continue
        if record.get("state") not in active_states:
            continue
        session_id = record.get("session_id")
        if not isinstance(session_id, str) or not session_id.strip():
            continue
        if session_id not in by_session:
            by_session[session_id] = (str(mission_id), record)
    active_sessions = set(by_session)
    waits_path = root / WAITS_NAME
    if not active_sessions and not waits_path.exists():
        return []
    pending_raw: dict[str, dict[str, Any]] = {}
    queried_ok: set[str] = set()
    for session_id, (mission_id, record) in sorted(by_session.items()):
        try:
            forms = session_forms(root, session_id)
        except Exception:
            continue
        queried_ok.add(session_id)
        for info in forms:
            form_id = str(info.get("id") or info.get("formID") or "").strip()
            if not form_id:
                continue
            detail: dict[str, Any]
            try:
                detail = session_form_detail(root, session_id, form_id)
            except Exception:
                # Form ausente/ilegível na instância: remove a pendência.
                continue
            status = form_status(detail) or form_status(info)
            if status is not None and status != "pending":
                continue
            key = f"{session_id}:{form_id}"
            if key in pending_raw:
                continue
            worktree = str(record.get("worktree") or "")
            metadata = detail.get("metadata")
            if not isinstance(metadata, dict):
                metadata = info.get("metadata")
            if not isinstance(metadata, dict):
                metadata = {}
            title = detail.get("title") or info.get("title") or \
                "Pergunta do agente"
            description = detail.get("description")
            if description is None and isinstance(metadata, dict):
                description = metadata.get("description")
            pending_raw[key] = {
                "session_id": session_id,
                "form_id": form_id,
                "mission_id": mission_id,
                "agent": record.get("agent"),
                "worktree": worktree,
                "seat": Path(worktree).name if worktree else "",
                "title": str(title),
                "description": str(description or ""),
                "metadata": metadata,
                "fields": normalized_fields(detail.get("fields")
                                            or info.get("fields")),
                "status": "pending",
            }
    now_dt = now or _now()
    now_text = _iso(now_dt)
    with _waits_lock(root):
        try:
            waits = _read_waits(root)
        except (OSError, ValueError) as exc:
            raise QuestionBridgeError(
                f"question-waits.json inválido: {exc}") from exc
        original = json.dumps(waits, sort_keys=True, default=str)
        for key, question in pending_raw.items():
            existing = waits.get(key) or {}
            first_seen = existing.get("first_seen") \
                if isinstance(existing, dict) else None
            if _parse_time(first_seen) is None:
                first_seen = now_text
            waits[key] = {
                "first_seen": first_seen,
                "mission_id": question["mission_id"],
                "agent": question.get("agent"),
                "worktree": question.get("worktree"),
                "title": question.get("title"),
            }
        for key in list(waits):
            session_id = key.split(":", 1)[0]
            if session_id not in active_sessions or \
                    (session_id in queried_ok and key not in pending_raw):
                waits.pop(key, None)
        if json.dumps(waits, sort_keys=True, default=str) != original:
            _write_waits(root, waits)
    results: list[dict[str, Any]] = []
    for key, question in pending_raw.items():
        first_seen = (waits.get(key) or {}).get("first_seen") or now_text
        parsed = _parse_time(first_seen)
        age = max(0.0, (now_dt - parsed).total_seconds()) if parsed else 0.0
        results.append({
            **question,
            "first_seen": first_seen,
            "age_seconds": round(age, 1),
        })
    results.sort(key=lambda item: (item.get("first_seen") or "",
                                   item.get("mission_id") or "",
                                   item.get("form_id") or ""))
    return results


def forget_question_wait(state_dir: str | os.PathLike, session_id: str,
                         form_id: str) -> bool:
    root = _resolve_root(state_dir)
    key = f"{session_id}:{form_id}"
    try:
        with _waits_lock(root):
            waits = _read_waits(root)
            if key not in waits:
                return False
            waits.pop(key, None)
            _write_waits(root, waits)
            return True
    except (OSError, ValueError):
        return False


def _write_escalation(root: Path, prefix: str,
                      record: dict[str, Any]) -> str:
    directory = root / "escalations"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    digest = hashlib.sha256(json.dumps(
        record, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]
    path = directory / f"{prefix}-{digest}.json"
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_NOFOLLOW", 0))
    try:
        fd = os.open(str(path), flags, 0o600)
    except FileExistsError:
        return str(path)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2,
                  sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    return str(path)


def _close_unknown_subprocess(state_dir: Path, mission_id: str,
                              reason: str) -> dict[str, Any]:
    """Encerra via CLI do despachante em subprocesso (sem signal no processo)."""
    root = _resolve_root(state_dir)
    state_file = _state_file(root)
    endpoint = _endpoint(root)
    password = _credential()
    script = Path(__file__).resolve().parent / "coord_dispatcher.py"
    command = [
        sys.executable, str(script),
        "--state", str(state_file),
        "--endpoint", endpoint,
        "--close-unknown", mission_id,
        "--close-reason", reason,
    ]
    env = dict(os.environ)
    if password:
        env["PW"] = password
        command += ["--auth-env", "PW"]
    try:
        done = subprocess.run(command, capture_output=True, text=True,
                              timeout=120, env=env)
    except Exception as exc:
        raise QuestionBridgeError(f"close-unknown falhou: {exc}") from exc
    raw = (done.stdout or "").strip()
    try:
        payload = json.loads(raw) if raw else {}
    except ValueError:
        payload = {}
    if done.returncode != 0 or payload.get("blocked") or \
            not payload.get("state"):
        detail = payload.get("reason") or done.stderr or raw or \
            "falha ao encerrar missão"
        raise QuestionBridgeError(str(detail).strip()[:300])
    return payload


def interrupt_and_close_question(
        state_dir: str | os.PathLike, question: Mapping[str, Any], *,
        reason: str, action: str = "question-timeout",
        interrupt: Optional[Callable[[Path, str], Any]] = None,
        close_mission: Optional[Callable[[Path, str, str], dict[str, Any]]]
        = None,
        timeout_seconds: Optional[float] = None) -> dict[str, Any]:
    """Grava escalação, interrompe a sessão e encerra a missão sem reenvio."""
    root = _resolve_root(state_dir)
    mission_id = str(question.get("mission_id") or "")
    session_id = str(question.get("session_id") or "")
    form_id = str(question.get("form_id") or "")
    record: dict[str, Any] = {
        "action": action.replace("-", "_"),
        "kind": action,
        "source": "coord_question_bridge",
        "reason": reason,
        "mission_id": mission_id,
        "session_id": session_id,
        "form_id": form_id,
        "agent": question.get("agent"),
        "worktree": question.get("worktree"),
        "seat": question.get("seat"),
        "title": question.get("title"),
        "first_seen": question.get("first_seen"),
        "detected_at": _iso(_now()),
    }
    if timeout_seconds is not None:
        record["timeout_seconds"] = timeout_seconds
    escalation_file = _write_escalation(root, action, record)
    errors: list[str] = []
    interrupted = False
    interrupt_fn = interrupt or interrupt_session
    try:
        interrupt_fn(root, session_id)
        interrupted = True
    except Exception as exc:
        errors.append(f"interrupt: {type(exc).__name__}: {exc}")
    close_fn = close_mission or _close_unknown_subprocess
    close_result: Optional[dict[str, Any]] = None
    close_ok = False
    try:
        close_result = close_fn(root, mission_id, reason)
        close_ok = isinstance(close_result, dict) and \
            close_result.get("state") in ("CLOSED_UNKNOWN", "COMPLETED")
        if not close_ok:
            errors.append("close_unknown: resposta sem estado final")
    except Exception as exc:
        errors.append(f"close_unknown: {type(exc).__name__}: {exc}")
    # Em falha de interrupt/close NÃO apaga o first_seen: o próximo ciclo
    # precisa retentar o timeout, não reiniciar o cronômetro do zero.
    if close_ok:
        forget_question_wait(root, session_id, form_id)
    return {
        "ok": close_ok,
        "mission_id": mission_id,
        "session_id": session_id,
        "form_id": form_id,
        "interrupted": interrupted,
        "escalation_file": escalation_file,
        "close_result": close_result,
        "errors": errors,
    }


def expire_questions(state_dir: str | os.PathLike, timeout_seconds: float,
                     *, now: Optional[datetime.datetime] = None,
                     close_mission: Optional[
                         Callable[[Path, str, str], dict[str, Any]]] = None,
                     interrupt: Optional[Callable[[Path, str], Any]] = None
                     ) -> list[dict[str, Any]]:
    """Expira perguntas pendentes acima da janela; libera só o assento da missão."""
    root = _resolve_root(state_dir)
    pending = collect_pending_questions(root, now=now)
    if not pending:
        return []
    now_dt = now or _now()
    expired: list[dict[str, Any]] = []
    threshold = float(timeout_seconds)
    for question in pending:
        parsed = _parse_time(question.get("first_seen"))
        age = (now_dt - parsed).total_seconds() if parsed else 0.0
        if age < threshold:
            continue
        reason = (
            f"pergunta sem resposta há {int(age)}s (form "
            f"{question.get('form_id')}, sessão {question.get('session_id')}, "
            f"missão {question.get('mission_id')}) — timeout "
            f"question_timeout_seconds={timeout_seconds}s; sessão "
            "interrompida e missão encerrada sem reenvio")
        expired.append(interrupt_and_close_question(
            root, question, reason=reason, action="question-timeout",
            timeout_seconds=timeout_seconds, interrupt=interrupt,
            close_mission=close_mission))
    return expired
