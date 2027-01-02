#!/usr/bin/env python3
"""Higiene e reconciliação de trabalho da automação (Item 4 + S2).

Módulo stdlib puro (sem importar coord_dispatcher/coord_coordinator no
caminho somente leitura; ``expire-unknown`` usa coord_dispatcher apenas
na reconciliação/fechamento explícito com ``--apply``):
- ``status``: fila, propostas, escalações (com idade), missões ativas,
  leases, worktrees sujas, question-waits, auto_answer_counts,
  DEV-WINDOW e orçamento diário;
- ``archive``: move artefatos elegíveis para ``*-arquivo/`` (nunca
  apaga; dry-run por padrão; flock; auditoria ``archive_artifacts``);
- ``reconcile``: somente leitura na worktree, preserva diff 0600 em
  ``<state>/reconciliation/`` e cria branch ``reconcile/<nome>-<sha>``
  com os arquivos sujos sobre a referência (origin/main), sem
  checkout/reset/clean e sem tocar em divergências não invocadas;
- ``expire_unknown_safe``: expiração segura e opt-in de UNKNOWN/
  RESULT_NOT_OBSERVED stale após reconciliação somente leitura, sem
  alterar ACTIVE_STATES/close_unknown/archive.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional, Sequence

sys.dont_write_bytecode = True

DEFAULT_STATE_DIR = os.path.expanduser(
    "~/.local/state/better-talker")
ACTIVE_STATES = frozenset({
    "DISPATCHING", "RUNNING", "UNKNOWN", "RESULT_NOT_OBSERVED"})
TERMINAL_STATES = frozenset({
    "COMPLETED", "CLOSED_UNKNOWN", "DISCARDED", "BLOCKED",
    "BLOCKED_LIMIT"})
ARCHIVE_CATEGORIES = (
    ("queue", "queue", "queue-arquivo"),
    ("proposals", "proposals", "proposals-arquivo"),
    ("escalations", "escalations", "escalations-arquivo"),
)
DEFAULT_OLDER_THAN_HOURS = 24.0
DEFAULT_MAX_MISSIONS_PER_DAY = 12
DEFAULT_MAX_TOKENS_PER_DAY = 500_000
DEFAULT_MAX_PAID_COST_PER_DAY = 0.0
DEFAULT_QUESTION_TIMEOUT_SECONDS = 900
DEFAULT_WORKERS = 1
_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt: Optional[datetime.datetime] = None) -> str:
    dt = dt or _now_utc()
    return dt.astimezone(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def resolve_state_root(value: Any = None) -> Path:
    """Aceita raiz do estado, diretório dispatcher/ ou state.json."""
    raw = str(value or os.environ.get("BETTER_TALKER_STATE_DIR")
              or DEFAULT_STATE_DIR).strip()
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


def _parse_iso(value: Any) -> Optional[datetime.datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.datetime.fromisoformat(
            value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def _age_seconds_from_mtime(path: Path, now: float) -> float:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return 0.0
    return max(0.0, float(now) - float(mtime))


def _mtime_iso(path: Path) -> Optional[str]:
    try:
        return datetime.datetime.fromtimestamp(
            path.stat().st_mtime,
            tz=datetime.timezone.utc).isoformat(timespec="seconds")
    except OSError:
        return None


def _load_state(root: Path) -> dict[str, Any]:
    data = _read_json(root / "dispatcher" / "state.json", {})
    return data if isinstance(data, dict) else {}


def _seat_key(worktree: Any) -> Optional[str]:
    try:
        name = Path(str(worktree or "")).name
    except Exception:
        return None
    return name if re.fullmatch(r"worker-[1-9][0-9]*", name) else None


def _active_missions(state: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for mission_id, record in (state.get("missions") or {}).items():
        if not isinstance(record, dict):
            continue
        if record.get("state") not in ACTIVE_STATES:
            continue
        rows.append({
            "mission_id": str(record.get("mission_id") or mission_id),
            "agent": record.get("agent"),
            "state": record.get("state"),
            "attempt": record.get("attempt"),
            "worktree": record.get("worktree"),
            "dispatched_at": record.get("dispatched_at"),
            "session_id": record.get("session_id"),
        })
    rows.sort(key=lambda item: item["mission_id"])
    return rows


def _artifact_files(directory: Path, category: str, now: float) -> list[dict]:
    rows = []
    if not directory.is_dir():
        return rows
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return rows
    for name in names:
        path = directory / name
        if not name.endswith(".json") or not path.is_file():
            continue
        data = _read_json(path)
        mission_id = _artifact_mission_id(category, data)
        item_id = None
        if isinstance(data, dict):
            mission = data.get("mission")
            coord = data.get("coordinator")
            if category == "proposals" and isinstance(mission, dict):
                coord = mission.get("coordinator") or coord
            if isinstance(coord, dict):
                item_id = coord.get("item_id")
            if item_id is None:
                item_id = data.get("item_id")
        row = {
            "file": name,
            "category": category,
            "age_seconds": round(_age_seconds_from_mtime(path, now), 1),
            "mtime": _mtime_iso(path),
            "mission_id": mission_id,
            "item_id": item_id,
        }
        if isinstance(data, dict):
            if category == "proposals":
                row["action"] = data.get("action")
            elif category == "escalations":
                row["pr_url"] = data.get("pr_url")
                row["reason"] = str(data.get("reason") or "")[:200]
        rows.append(row)
    return rows


def _artifact_mission_id(category: str, data: Any) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    if category == "queue":
        value = data.get("mission_id")
    elif category == "proposals":
        mission = data.get("mission")
        value = mission.get("mission_id") if isinstance(mission, dict) \
            else data.get("mission_id")
    else:  # escalations
        value = data.get("mission_id") or data.get("source_mission_id")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _run_git(path: Path, *args: str, timeout: float = 20.0,
             env: Optional[dict[str, str]] = None,
             binary: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(path), *args],
        capture_output=True, text=not binary, timeout=timeout, env=env)


def worktree_git_status(path: Path) -> dict[str, Any]:
    """Status de uma worktree (somente leitura)."""
    path = Path(path)
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_dir(),
        "is_git": False,
        "dirty": False,
        "dirty_files": [],
        "dirty_count": 0,
        "error": None,
    }
    if not path.is_dir():
        result["error"] = "worktree inexistente"
        return result
    try:
        inside = _run_git(path, "rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            result["error"] = "não é worktree git"
            return result
        result["is_git"] = True
        status = _run_git(
            path, "status", "--porcelain=v1", "-uall", "-z",
            binary=True)
        if status.returncode != 0:
            result["error"] = (
                status.stderr or "").strip()[:200] or "git status falhou"
            return result
        files = []
        for token in (status.stdout or b"").split(b"\x00"):
            if not token:
                continue
            text = token.decode("utf-8", "replace")
            if len(text) > 3 and text[2] == " ":
                files.append(text[3:])
            else:
                files.append(text)
        result["dirty_files"] = files
        result["dirty_count"] = len(files)
        result["dirty"] = bool(files)
    except Exception as exc:
        result["error"] = str(exc)[:200]
    return result


def _seat_active_map(state: dict[str, Any]) -> dict[str, str]:
    active: dict[str, str] = {}
    for record in (state.get("missions") or {}).values():
        if not isinstance(record, dict):
            continue
        if record.get("state") not in ACTIVE_STATES:
            continue
        seat = _seat_key(record.get("worktree"))
        if seat and seat not in active:
            active[seat] = str(record.get("mission_id") or "")
    return active


def dirty_worktrees(state_root: Any = None,
                    state: Optional[dict[str, Any]] = None
                    ) -> list[dict[str, Any]]:
    """Worktrees worker-N existentes e sujas, com flag de assento ativo."""
    root = resolve_state_root(state_root)
    state = state if isinstance(state, dict) else _load_state(root)
    worktrees = root / "worktrees"
    if not worktrees.is_dir():
        return []
    active = _seat_active_map(state)
    rows = []
    try:
        entries = sorted(worktrees.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    for entry in entries:
        if not meta_is_worker(entry.name) or not entry.is_dir():
            continue
        info = worktree_git_status(entry)
        if not info["dirty"]:
            continue
        active_mission = active.get(entry.name)
        rows.append({
            "seat": entry.name,
            "path": str(entry),
            "dirty_files": info["dirty_files"],
            "dirty_count": info["dirty_count"],
            "active": bool(active_mission),
            "active_mission_id": active_mission or "",
        })
    return rows


def meta_is_worker(name: str) -> bool:
    return bool(re.fullmatch(r"worker-[1-9][0-9]*", str(name or "")))


def _question_waits(root: Path, state: dict[str, Any],
                    now: datetime.datetime) -> dict[str, Any]:
    data = _read_json(root / "question-waits.json", {})
    if not isinstance(data, dict):
        data = {}
    items = []
    for key in sorted(data):
        row = data.get(key)
        if not isinstance(row, dict):
            continue
        first_seen = _parse_iso(row.get("first_seen"))
        age = max(0.0, (now - first_seen).total_seconds()) \
            if first_seen else None
        items.append({
            "key": key,
            "mission_id": row.get("mission_id"),
            "agent": row.get("agent"),
            "worktree": row.get("worktree"),
            "title": row.get("title"),
            "first_seen": row.get("first_seen"),
            "age_seconds": round(age, 1) if age is not None else None,
        })
    return {"count": len(items), "items": items,
            "state_file": str(root / "question-waits.json")}


def _dev_window(root: Path, now: datetime.datetime) -> dict[str, Any]:
    marker = root / "DEV-WINDOW"
    active = marker.exists()
    payload = _read_json(marker, None) if active else None
    info: dict[str, Any] = {
        "active": active,
        "marker": str(marker),
        "until": None,
        "activated_at": None,
        "reason": None,
        "expired": False,
        "payload_error": False,
    }
    if active:
        if isinstance(payload, dict):
            info["until"] = payload.get("until")
            info["activated_at"] = payload.get("activated_at")
            info["reason"] = payload.get("reason")
        else:
            try:
                raw = marker.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                raw = ""
            parsed = _parse_iso(raw)
            if parsed is not None:
                info["until"] = raw
            elif raw and raw != "{}":
                info["payload_error"] = True
        until = _parse_iso(info.get("until"))
        if until is not None and until <= now:
            info["expired"] = True
    return info


def _local_date(value: Any) -> Optional[datetime.date]:
    parsed = _parse_iso(value)
    if parsed is None:
        return None
    return parsed.astimezone().date()


def _tokens_counted(tokens: Any) -> float:
    if not isinstance(tokens, dict):
        return 0.0
    total = 0.0
    for field in ("input", "output", "reasoning"):
        value = tokens.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += float(value)
    return total


def daily_usage(state: dict[str, Any],
                today: Optional[datetime.date] = None) -> dict[str, Any]:
    today = today or datetime.datetime.now().astimezone().date()
    missions: set[str] = set()
    tokens = 0.0
    paid_cost = 0.0
    for evaluation in state.get("evaluations") or []:
        if not isinstance(evaluation, dict):
            continue
        if _local_date(evaluation.get("dispatched_at")
                       or evaluation.get("finished_at")) != today:
            continue
        if evaluation.get("mission_id"):
            missions.add(str(evaluation["mission_id"]))
        tokens += _tokens_counted(evaluation.get("tokens"))
        cost = evaluation.get("cost")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            paid_cost += float(cost)
    for record in (state.get("missions") or {}).values():
        if not isinstance(record, dict):
            continue
        if record.get("state") in ACTIVE_STATES and \
                _local_date(record.get("dispatched_at")) == today and \
                record.get("mission_id"):
            missions.add(str(record["mission_id"]))
    return {"date": today.isoformat(), "missions": len(missions),
            "tokens": round(tokens, 2), "paid_cost": round(paid_cost, 4)}


def _budget(root: Path, state: dict[str, Any]) -> dict[str, Any]:
    raw = _read_json(root / "dispatcher" / "auto.json", None)
    config_error = None
    config_present = isinstance(raw, dict)
    if raw is not None and not isinstance(raw, dict):
        config_error = "auto.json inválido (esperado objeto)"
    config = raw if isinstance(raw, dict) else {}
    limits = {
        "max_missions_per_day": DEFAULT_MAX_MISSIONS_PER_DAY,
        "max_tokens_per_day": DEFAULT_MAX_TOKENS_PER_DAY,
        "max_paid_cost_per_day": DEFAULT_MAX_PAID_COST_PER_DAY,
    }
    if config_present:
        for field, default in (
                ("max_missions_per_day", DEFAULT_MAX_MISSIONS_PER_DAY),
                ("max_tokens_per_day", DEFAULT_MAX_TOKENS_PER_DAY)):
            value = config.get(field, default)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                config_error = f"auto.json: '{field}' inválido"
            else:
                limits[field] = value
        paid = config.get("max_paid_cost_per_day",
                          DEFAULT_MAX_PAID_COST_PER_DAY)
        if isinstance(paid, bool) or not isinstance(paid, (int, float)) \
                or paid < 0:
            config_error = "auto.json: 'max_paid_cost_per_day' inválido"
        else:
            limits["max_paid_cost_per_day"] = float(paid)
    usage = daily_usage(state)
    remaining = {
        "missions": max(0, limits["max_missions_per_day"]
                        - int(usage["missions"])),
        "tokens": max(0.0, float(limits["max_tokens_per_day"])
                      - float(usage["tokens"])),
        "paid_cost": max(
            0.0, float(limits["max_paid_cost_per_day"])
            - float(usage.get("paid_cost") or 0.0)),
    }
    enabled = bool(config.get("enabled")) if config_present else False
    coordinator_auto_answer = bool(
        config.get("coordinator_auto_answer", False)) if config_present else False
    question_timeout = config.get(
        "question_timeout_seconds", DEFAULT_QUESTION_TIMEOUT_SECONDS) \
        if config_present else DEFAULT_QUESTION_TIMEOUT_SECONDS
    if isinstance(question_timeout, bool) or \
            not isinstance(question_timeout, int):
        question_timeout = DEFAULT_QUESTION_TIMEOUT_SECONDS
    return {
        "usage": usage,
        "limits": limits,
        "remaining": remaining,
        "config_present": config_present,
        "config_error": config_error,
        "enabled": enabled,
        "workers": config.get(
            "workers", DEFAULT_WORKERS) if config_present else DEFAULT_WORKERS,
        "default_model_ref": config.get("default_model_ref")
        if config_present else None,
        "coordinator_auto_answer": coordinator_auto_answer,
        "question_timeout_seconds": question_timeout,
        "watcher_auto_approve": bool(
            config.get("watcher_auto_approve", False))
        if config_present else False,
        "watcher_cleanup_backlog": bool(
            config.get("watcher_cleanup_backlog", False))
        if config_present else False,
    }


def status(state_dir: Any = None) -> dict[str, Any]:
    """Resumo somente leitura do estado operacional."""
    root = resolve_state_root(state_dir)
    now = _now_utc()
    now_ts = time.time()
    state = _load_state(root)
    queue = _artifact_files(root / "queue", "queue", now_ts)
    proposals = _artifact_files(root / "proposals", "proposals", now_ts)
    escalations = _artifact_files(
        root / "escalations", "escalations", now_ts)
    leases = _read_json(
        root / "worktrees" / "seat-leases.json", {})
    if not isinstance(leases, dict):
        leases = {}
    counts = state.get("auto_answer_counts")
    if not isinstance(counts, dict):
        counts = {}
    paused = ((root / "PAUSED").exists()
              or (root / "dispatcher" / "PAUSED").exists())
    budget = _budget(root, state)
    dev_window = _dev_window(root, now)
    return {
        "ok": True,
        "state_dir": str(root),
        "generated_at": _iso(now),
        "paused": paused,
        "queue": {"count": len(queue), "items": queue},
        "proposals": {"count": len(proposals), "items": proposals},
        "escalations": {"count": len(escalations), "items": escalations},
        "active_missions": {
            "count": len(_active_missions(state)),
            "items": _active_missions(state),
        },
        "leases": leases,
        "dirty_worktrees": dirty_worktrees(root, state),
        "question_waits": _question_waits(root, state, now),
        "auto_answer_counts": counts,
        "dev_window": dev_window,
        "budget": budget,
    }


@contextlib.contextmanager
def _archive_lock(root: Path):
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock_path = root / ".queue-enqueue.lock"
    fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _unique_destination(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for index in range(1, 10000):
        candidate = path.with_name(f"{stem}-{index}{suffix}")
        if not candidate.exists():
            return candidate
    raise OSError(f"sem destino livre para {path}")


def _audit_append(root: Path, record: dict[str, Any]) -> Optional[str]:
    try:
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        with (root / "approvals.jsonl").open(
                "a", encoding="utf-8") as handle:
            handle.write(json.dumps(
                record, ensure_ascii=False, sort_keys=True) + "\n")
        return None
    except OSError as exc:
        return str(exc)


def _classify_archive_candidate(root: Path, category: str, src_dir: str,
                                dst_dir: str, path: Path,
                                state: dict[str, Any],
                                older_than_hours: float,
                                now_ts: float) -> tuple[
                                    Optional[dict[str, Any]],
                                    Optional[dict[str, Any]]]:
    age = _age_seconds_from_mtime(path, now_ts)
    data = _read_json(path)
    mission_id = _artifact_mission_id(category, data)
    base = {
        "category": category,
        "file": path.name,
        "source": str(path),
        "age_seconds": round(age, 1),
        "mission_id": mission_id,
    }
    if mission_id:
        record = (state.get("missions") or {}).get(mission_id)
        if isinstance(record, dict):
            mission_state = record.get("state")
            if mission_state == "UNKNOWN" and record.get("session_id"):
                return None, {**base, "reason": (
                    f"missão {mission_id} UNKNOWN com sessão; "
                    "reconciliar antes")}
            if mission_state in ACTIVE_STATES:
                return None, {**base, "reason": (
                    f"missão {mission_id} ativa ({mission_state})")}
            if mission_state not in TERMINAL_STATES:
                return None, {**base, "reason": (
                    f"missão {mission_id} em estado {mission_state}; "
                    "não terminal")}
            destination = Path(dst_dir) / path.name
            return {**base, "state": mission_state,
                    "destination": str(destination)}, None
    threshold = max(0.0, float(older_than_hours)) * 3600.0
    if age < threshold:
        return None, {**base, "reason": (
            f"idade {age:.0f}s < {threshold:.0f}s")}
    destination = Path(dst_dir) / path.name
    return {**base, "state": None,
            "destination": str(destination)}, None


def archive_artifacts(state_dir: Any = None, *,
                      older_than_hours: float = DEFAULT_OLDER_THAN_HOURS,
                      dry_run: bool = True,
                      authorized_by: str = "cli") -> dict[str, Any]:
    """Arquiva artefatos concluídos/órfãos antigos; nunca apaga.

    Missões em estado terminal (COMPLETED, CLOSED_UNKNOWN, DISCARDED,
    BLOCKED, BLOCKED_LIMIT) são elegíveis; artefatos sem missão ativa
    no estado (órfãos/sem mission_id) exigem idade >= older_than_hours.
    Missão ativa ou UNKNOWN com sessão nunca é arquivada.
    """
    try:
        hours = float(older_than_hours)
    except (TypeError, ValueError):
        return {"ok": False, "error": "older_than_hours inválido"}
    if isinstance(older_than_hours, bool) or hours < 0:
        return {"ok": False, "error": "older_than_hours deve ser >= 0"}
    root = resolve_state_root(state_dir)
    now_ts = time.time()
    now_dt = _now_utc()

    def scan() -> tuple[list[dict], list[dict]]:
        state = _load_state(root)
        candidates: list[dict] = []
        skipped: list[dict] = []
        for category, src_name, dst_name in ARCHIVE_CATEGORIES:
            src_dir = root / src_name
            dst_dir = root / dst_name
            if not src_dir.is_dir():
                continue
            try:
                names = sorted(os.listdir(src_dir))
            except OSError as exc:
                skipped.append({
                    "category": category, "file": src_name,
                    "reason": f"não foi possível listar: {exc}"})
                continue
            for name in names:
                if not name.endswith(".json"):
                    continue
                path = src_dir / name
                if path.is_symlink() or not path.is_file():
                    continue
                candidate, skip = _classify_archive_candidate(
                    root, category, src_name, str(root / dst_name), path,
                    state, hours, now_ts)
                if candidate is not None:
                    candidates.append(candidate)
                elif skip is not None:
                    skipped.append(skip)
        return candidates, skipped

    candidates, skipped = scan()
    moved: list[dict] = []
    moved_missions: list[str] = []
    if not dry_run and candidates:
        with _archive_lock(root):
            candidates, skipped = scan()
            for candidate in candidates:
                source = Path(candidate["source"])
                if not source.is_file():
                    skipped.append({**candidate, "reason":
                                    "arquivo sumiu antes de mover"})
                    continue
                category = candidate["category"]
                dst_dir_name = next(
                    dst for cat, _src, dst in ARCHIVE_CATEGORIES
                    if cat == category)
                dst_dir = root / dst_dir_name
                try:
                    dst_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
                    destination = _unique_destination(
                        dst_dir / source.name)
                    shutil.move(str(source), str(destination))
                except OSError as exc:
                    skipped.append({**candidate, "reason":
                                    f"falha ao mover: {exc}"})
                    continue
                moved_entry = {
                    **candidate,
                    "destination": str(destination),
                }
                moved.append(moved_entry)
                if candidate.get("mission_id"):
                    moved_missions.append(candidate["mission_id"])
        if moved:
            audit_warning = _audit_append(root, {
                "action": "archive_artifacts",
                "authorized_by": authorized_by,
                "at": _iso(now_dt),
                "older_than_hours": hours,
                "dry_run": False,
                "mission_ids": sorted(set(moved_missions)),
                "moved": [
                    {"category": item["category"],
                     "source": item["source"],
                     "destination": item["destination"],
                     "mission_id": item.get("mission_id"),
                     "state": item.get("state")}
                    for item in moved],
                "skipped_count": len(skipped),
            })
        else:
            audit_warning = None
    else:
        audit_warning = None
    result: dict[str, Any] = {
        "ok": True,
        "dry_run": bool(dry_run),
        "state_dir": str(root),
        "older_than_hours": hours,
        "planned_count": len(candidates),
        "candidates": candidates,
        "moved": moved,
        "skipped": skipped,
        "count": len(moved),
    }
    if audit_warning:
        result["warning"] = f"falha ao auditar em approvals.jsonl: {audit_warning}"
    return result


# --------------------------------------------------------- reconciliação

def _dirty_entries(worktree: Path) -> list[dict[str, Any]]:
    status = _run_git(
        worktree, "status", "--porcelain=v1", "-uall", "-z",
        binary=True)
    if status.returncode != 0:
        raise RuntimeError(
            f"git status falhou em {worktree}: "
            f"{(status.stderr or b'').decode('utf-8', 'replace')[:200]}")
    tokens = (status.stdout or b"").split(b"\x00")
    entries: list[dict[str, Any]] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if not token:
            continue
        text = token.decode("utf-8", "replace")
        if len(text) < 4:
            continue
        status_code = text[:2]
        path = text[3:]
        old_path = None
        if "R" in status_code or "C" in status_code:
            if index < len(tokens):
                old_path = tokens[index].decode("utf-8", "replace")
                index += 1
        entries.append({
            "status": status_code,
            "path": path,
            "old_path": old_path,
        })
    return entries


def _safe_reconcile_name(worktree: Path) -> str:
    raw = _SAFE_SEGMENT_RE.sub("-", worktree.name).strip("-._")
    return raw or "worktree"


def reconcile_worktree(state_dir: Any = None, worktree: Any = None, *,
                       against: str = "origin/main",
                       authorized_by: str = "cli") -> dict[str, Any]:
    """Preserva worktree suja em branch sobre ``against`` sem modificá-la.

    A worktree e o índice reais não são alterados: o índice temporário
    em diretório próprio recebe ``read-tree`` da referência e ``add``
    dos arquivos sujos; o commit é criado por plumbing (commit-tree) e
    a branch por update-ref. O diff fica em
    ``<state>/reconciliation/<nome>-<sha>.diff`` com modo 0600.
    """
    root = resolve_state_root(state_dir)
    now_dt = _now_utc()
    if not worktree:
        return {"ok": False, "error": "worktree não informada"}
    wt = Path(str(worktree)).expanduser()
    try:
        wt = wt.resolve()
    except OSError:
        pass
    if not wt.is_dir():
        return {"ok": False, "error": f"worktree inexistente: {wt}"}
    if not str(against or "").strip():
        return {"ok": False, "error": "referência against vazia"}
    try:
        inside = _run_git(wt, "rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return {"ok": False,
                    "error": f"diretório não é worktree git: {wt}"}
        resolved = _run_git(
            wt, "rev-parse", "--verify", "--quiet",
            f"{against}^{{commit}}")
        if resolved.returncode != 0 or not resolved.stdout.strip():
            return {"ok": False,
                    "error": f"referência {against!r} não resolvida em {wt}"}
        against_commit = resolved.stdout.strip()
        entries = _dirty_entries(wt)
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}
    options = [
        {"id": "adopt_main", "label": "Adotar main",
         "description": (
             f"Após revisar o diff, descartar as mudanças locais e "
             f"recolocar {wt} em {against} (ação manual; este comando "
             "não faz checkout/reset/clean).")},
        {"id": "preserve_and_release",
         "label": "Preservar em branch e liberar assento",
         "description": (
             "A branch preservada guarda os arquivos sujos; após "
             "conferir, restaurar a worktree para a referência e "
             "liberar o assento (ação manual).")},
        {"id": "manual_merge", "label": "Mesclar manualmente",
         "description": (
             "Revisar o diff preservado e integrar manualmente a "
             "branch, sem merge automático.")},
    ]
    if not entries:
        return {
            "ok": True,
            "worktree": str(wt),
            "against": against,
            "against_commit": against_commit,
            "dirty": False,
            "files": [],
            "branch": None,
            "diff_file": None,
            "sha": None,
            "commit": None,
            "branch_existed": False,
            "worktree_touched": False,
            "options": options,
            "message": "worktree limpa; nada a preservar",
        }
    try:
        with tempfile.TemporaryDirectory(
                prefix="coord-ops-reconcile-") as tmpdir:
            index_file = os.path.join(tmpdir, "index")
            env = dict(os.environ)
            env["GIT_INDEX_FILE"] = index_file
            env.setdefault("GIT_AUTHOR_NAME", "P51 Candidate")
            env.setdefault("GIT_AUTHOR_EMAIL", "p51-candidate@local")
            env.setdefault("GIT_COMMITTER_NAME", "P51 Candidate")
            env.setdefault("GIT_COMMITTER_EMAIL", "p51-candidate@local")
            read = _run_git(wt, "read-tree", against_commit, env=env)
            if read.returncode != 0:
                return {"ok": False, "error": (
                    "git read-tree falhou: "
                    f"{(read.stderr or '').strip()[:200]}")}
            dirty_paths: list[str] = []
            for entry in entries:
                if entry["path"] not in dirty_paths:
                    dirty_paths.append(entry["path"])
                old_path = entry.get("old_path")
                if old_path and old_path not in dirty_paths:
                    dirty_paths.append(old_path)
            add = _run_git(
                wt, "add", "-A", "--", *dirty_paths, env=env)
            if add.returncode != 0:
                return {"ok": False, "error": (
                    "git add (índice temporário) falhou: "
                    f"{(add.stderr or '').strip()[:200]}")}
            tree_out = _run_git(wt, "write-tree", env=env)
            if tree_out.returncode != 0 or not tree_out.stdout.strip():
                return {"ok": False, "error": (
                    "git write-tree falhou: "
                    f"{(tree_out.stderr or '').strip()[:200]}")}
            tree_sha = tree_out.stdout.strip()
            diff_out = _run_git(
                wt, "diff", "--no-color", "--no-ext-diff", "--binary",
                against_commit, tree_sha, binary=True)
            if diff_out.returncode != 0:
                return {"ok": False, "error": (
                    "git diff falhou: "
                    f"{(diff_out.stderr or b'').decode('utf-8', 'replace')[:200]}")}
            diff_bytes = diff_out.stdout or b""
        name = _safe_reconcile_name(wt)
        sha = hashlib.sha256(diff_bytes).hexdigest()[:12]
        branch = f"reconcile/{name}-{sha}"
        recon_dir = root / "reconciliation"
        recon_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        try:
            os.chmod(recon_dir, 0o700)
        except OSError:
            pass
        diff_path = recon_dir / f"{name}-{sha}.diff"
        existing_ref = _run_git(
            wt, "rev-parse", "--verify", "--quiet",
            f"refs/heads/{branch}")
        branch_existed = (existing_ref.returncode == 0
                          and bool(existing_ref.stdout.strip()))
        if branch_existed:
            commit_sha = existing_ref.stdout.strip()
        else:
            commit_msg = (
                f"docs/wip: preserva worktree {name} para reconciliacao\n")
            env_commit = dict(os.environ)
            env_commit.setdefault("GIT_AUTHOR_NAME", "P51 Candidate")
            env_commit.setdefault(
                "GIT_AUTHOR_EMAIL", "p51-candidate@local")
            env_commit.setdefault("GIT_COMMITTER_NAME", "P51 Candidate")
            env_commit.setdefault(
                "GIT_COMMITTER_EMAIL", "p51-candidate@local")
            commit_out = _run_git(
                wt, "commit-tree", tree_sha, "-p", against_commit,
                "-m", commit_msg, env=env_commit)
            if commit_out.returncode != 0 or not commit_out.stdout.strip():
                return {"ok": False, "error": (
                    "git commit-tree falhou: "
                    f"{(commit_out.stderr or '').strip()[:200]}")}
            commit_sha = commit_out.stdout.strip()
            ref_out = _run_git(
                wt, "update-ref", f"refs/heads/{branch}", commit_sha)
            if ref_out.returncode != 0:
                return {"ok": False, "error": (
                    "git update-ref falhou: "
                    f"{(ref_out.stderr or '').strip()[:200]}")}
        if not diff_path.exists():
            tmp_diff = diff_path.with_name(diff_path.name + ".tmp")
            fd = os.open(str(tmp_diff),
                         os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(diff_bytes)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(tmp_diff, 0o600)
                os.replace(tmp_diff, diff_path)
            finally:
                try:
                    if tmp_diff.exists():
                        tmp_diff.unlink()
                except OSError:
                    pass
        try:
            os.chmod(diff_path, 0o600)
        except OSError:
            pass
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}
    audit_warning = _audit_append(root, {
        "action": "reconcile_worktree",
        "authorized_by": authorized_by,
        "at": _iso(now_dt),
        "worktree": str(wt),
        "against": against,
        "against_commit": against_commit,
        "branch": branch,
        "commit": commit_sha,
        "diff_file": str(diff_path),
        "files": [entry["path"] for entry in entries],
        "worktree_touched": False,
    })
    result: dict[str, Any] = {
        "ok": True,
        "worktree": str(wt),
        "against": against,
        "against_commit": against_commit,
        "dirty": True,
        "files": entries,
        "branch": branch,
        "branch_existed": branch_existed,
        "commit": commit_sha,
        "sha": sha,
        "diff_file": str(diff_path),
        "worktree_touched": False,
        "options": options,
        "message": (
            "arquivos sujos preservados em branch e diff, sem tocar na "
            "worktree; decisão humana permanece pendente"),
    }
    if audit_warning:
        result["warning"] = (
            f"falha ao auditar em approvals.jsonl: {audit_warning}")
    return result


# ------------------------------------------------------------------- CLI

def _add_state_arg(parser: argparse.ArgumentParser, *,
                   suppress_default: bool = False) -> None:
    kwargs = {"default": argparse.SUPPRESS} if suppress_default \
        else {"default": None}
    parser.add_argument(
        "--state-dir", "--state", dest="state_dir",
        help="raiz do estado (default: BETTER_TALKER_STATE_DIR ou "
             "~/.local/state/better-talker)", **kwargs)


UNKNOWN_STALE_STATES = frozenset({"UNKNOWN", "RESULT_NOT_OBSERVED"})
DEFAULT_STALE_AFTER_SECONDS = 10800.0


def _parse_iso_utc(value: Any) -> Optional[float]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.datetime.fromisoformat(
            value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.timestamp()


def stale_seconds_for_record(
        record: dict[str, Any], *, now: Optional[float] = None,
        stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS
        ) -> Optional[int]:
    """Idade do último timestamp confiável, só quando atinge o limiar.

    Sem timestamp confiável ou limiar <= 0, devolve None (não classifica).
    """
    if not isinstance(record, dict) or \
            record.get("state") not in UNKNOWN_STALE_STATES or \
            stale_after_seconds <= 0:
        return None
    evidence = record.get("evidence_final")
    ev_time = evidence.get("time") if isinstance(evidence, dict) else {}
    updated = ev_time.get("updated") if isinstance(ev_time, dict) else None
    candidates = (
        updated,
        record.get("last_progress_at"),
        record.get("updated_at"),
        record.get("finished_at"),
        record.get("dispatched_at"),
    )
    stamps = [t for t in (_parse_iso_utc(v) for v in candidates)
              if t is not None]
    if not stamps:
        return None
    age = max(0.0, (time.time() if now is None else now) - max(stamps))
    return int(age) if age >= stale_after_seconds else None


class _LocalClient:
    """Cliente GET somente leitura da instância OpenCode local (S2)."""

    def __init__(self, endpoint: str, password: str):
        self.endpoint = endpoint.rstrip("/")
        self.password = password

    def request(self, method: str, path: str, body: Any = None
                ) -> tuple[int, Any]:
        import urllib.error
        import urllib.request
        if method != "GET":
            return 403, {"error": "cliente S2 somente leitura"}
        req = urllib.request.Request(
            self.endpoint + path,
            headers={"Authorization": "Basic " + base64.b64encode(
                f":{self.password}".encode()).decode()},
            method="GET")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode("utf-8"))
            except Exception:
                return exc.code, {}
        except Exception as exc:
            return 0, {"error": str(exc)}


def _local_client(root: Path) -> Optional[_LocalClient]:
    endpoint_data = _read_json(root / "endpoint.json") or {}
    endpoint = (endpoint_data.get("url") or endpoint_data.get("endpoint")
                if isinstance(endpoint_data, dict) else None)
    if not endpoint:
        endpoint = os.environ.get("OPENCODE_ENDPOINT",
                                  "http://127.0.0.1:42623")
    password = os.environ.get("PW") or os.environ.get(
        "OPENCODE_SERVER_PASSWORD") or ""
    if not password:
        cred = Path(os.environ.get(
            "BT_OPENCODE_CREDENTIAL",
            "/run/credentials/bt-painel.service/opencode-password"))
        try:
            password = cred.read_text(encoding="utf-8").strip()
        except OSError:
            return None
    return _LocalClient(str(endpoint), password) if password else None


def expire_unknown_safe(
        state_dir: Any = None, mission_id: str = "", *,
        stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS,
        dry_run: bool = True, authorized_by: str = "cli",
        client: Any = None, now: Optional[float] = None) -> dict[str, Any]:
    """Expiração segura e opt-in de UNKNOWN/RESULT_NOT_OBSERVED (S2).

    Etapa 1: reconciliação somente leitura (GET sessão/mensagens) → se
    aparecer resultado integral, fecha COMPLETED com result_file/sha256,
    posts: 0. Etapa 2: sem resultado + idade >= limiar + worktree
    conhecida/limpa + sem permissões pendentes → CLOSED_UNKNOWN com
    ``closure.reason``, posts: 0, auditoria e ``release_cycle_seat``.
    Etapa 3: worktree suja/desconhecida ou reconciliação ambígua →
    mantém UNKNOWN e escala. Nunca DISCARDED, nunca retry. Execução
    automática: nenhuma (dry-run por padrão).
    """
    root = resolve_state_root(state_dir)
    mid = str(mission_id or "").strip()
    state = _load_state(root)
    record = (state.get("missions") or {}).get(mid)
    if not isinstance(record, dict):
        return {"ok": False, "error": f"missão {mid!r} sem registro",
                "posts": 0}
    current = record.get("state")
    if current in ("CLOSED_UNKNOWN", "COMPLETED") \
            and isinstance(record.get("closure"), dict):
        return {"ok": True, "idempotent": True, "dry_run": dry_run,
                "state": current, "mission_id": mid, "posts": 0,
                "reason": "já encerrada; nada a fazer"}
    if current not in UNKNOWN_STALE_STATES:
        return {"ok": False, "error": f"missão {mid!r} está em {current}; "
                "expiração segura só vale para UNKNOWN/"
                "RESULT_NOT_OBSERVED", "posts": 0}
    if stale_after_seconds <= 0:
        return {"ok": False, "reason": "limiar desligado (0)",
                "stale_unknown": False, "posts": 0}
    age = stale_seconds_for_record(
        record, now=now, stale_after_seconds=stale_after_seconds)
    if age is None:
        return {"ok": False, "reason": "sem timestamp confiável ou idade "
                "abaixo do limiar", "stale_unknown": False, "posts": 0,
                "stale_after_seconds": stale_after_seconds}
    if not dry_run and not str(authorized_by or "").strip():
        return {"ok": False, "reason": "--apply exige --authorized-by",
                "stale_unknown": True, "stale_seconds": age, "posts": 0}

    session_id = record.get("session_id")
    result = None
    evidence = None
    reconciliation = "sem sessão ativa"
    if session_id:
        if client is None:
            if not dry_run:
                return {"ok": False, "reason": "sessão presente sem cliente "
                        "de reconciliação somente leitura; UNKNOWN "
                        "preservado", "stale_unknown": True,
                        "stale_seconds": age, "posts": 0}
            reconciliation = "dry-run sem cliente: não executada"
        else:
            import coord_dispatcher as disp  # tardio: só na reconciliação
            try:
                evidence = disp._session_evidence(client, str(session_id))
                result = disp._assistant_result(client, str(session_id), mid)
                reconciliation = "somente leitura executada"
            except Exception as exc:
                return {"ok": False, "reason": f"reconciliação ambígua: {exc}",
                        "stale_unknown": True, "stale_seconds": age,
                        "posts": 0}

    if result is not None:
        action = "complete"
        reason = "reconciliação encontrou resultado"
        checks: dict[str, Any] = {}
    else:
        checks = {
            "worktree_status_known": record.get(
                "worktree_status_known") is True,
            "changed_files_empty": record.get("changed_files") == [],
            "pending_permissions_zero": record.get(
                "pending_permissions") == 0,
        }
        if not all(checks.values()):
            return {"ok": False, "reason": "worktree suja/desconhecida ou "
                    "permissões pendentes; UNKNOWN mantido e escalado",
                    "stale_unknown": True, "stale_seconds": age,
                    "checks": checks, "keep_unknown": True, "posts": 0}
        action = "close"
        reason = "expiração segura: sem resultado após reconciliação"

    if dry_run:
        return {"ok": True, "dry_run": True, "action": action,
                "mission_id": mid, "stale_unknown": True,
                "stale_seconds": age, "checks": checks, "posts": 0,
                "reconciliation": reconciliation,
                "reason": "dry-run: " + reason}

    import coord_dispatcher as disp  # tardio: escrita só com --apply
    state_path = root / "dispatcher" / "state.json"
    closed = disp.close_unknown(
        client, state_path=str(state_path), mission_id=mid, reason=reason)
    audit = {
        "action": "expire_unknown_safe",
        "authorized_by": str(authorized_by),
        "mission_id": mid,
        "at": _iso(),
        "dry_run": False,
        "action_taken": action,
        "stale_seconds": age,
        "state": closed.get("state"),
        "posts": 0,
        "reason": reason,
    }
    warning = _audit_append(root, audit)
    return {"ok": True, "dry_run": False, "posts": 0, "mission_id": mid,
            "state": closed.get("state"),
            "stale_unknown": True, "stale_seconds": age, "action": action,
            "checks": checks, "reason": reason, "closed": closed,
            "evidence": evidence, "audit_warning": warning}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Higiene e reconciliação da automação (Item 4)")
    _add_state_arg(parser)
    subparsers = parser.add_subparsers(dest="command", required=True)

    status_parser = subparsers.add_parser(
        "status", help="resumo somente leitura do estado")
    _add_state_arg(status_parser, suppress_default=True)

    archive_parser = subparsers.add_parser(
        "archive", help="arquiva artefatos concluídos/órfãos antigos")
    _add_state_arg(archive_parser, suppress_default=True)
    archive_parser.add_argument(
        "--older-than-hours", type=float,
        default=DEFAULT_OLDER_THAN_HOURS,
        help="idade mínima para artefatos sem missão terminal "
             "(default 24)")
    archive_parser.add_argument(
        "--apply", action="store_true",
        help="executa as movimentações (default: dry-run)")
    archive_parser.add_argument(
        "--authorized-by", default="cli",
        help="autor da ação para auditoria (default cli)")

    reconcile_parser = subparsers.add_parser(
        "reconcile", help="preserva worktree suja sem modificá-la")
    _add_state_arg(reconcile_parser, suppress_default=True)
    reconcile_parser.add_argument(
        "--worktree", required=True,
        help="worktree git a preservar (somente leitura)")
    reconcile_parser.add_argument(
        "--against", default="origin/main",
        help="referência base (default origin/main)")
    reconcile_parser.add_argument(
        "--authorized-by", default="cli",
        help="autor da ação para auditoria (default cli)")

    expire_parser = subparsers.add_parser(
        "expire-unknown",
        help="expiração segura e opt-in de UNKNOWN stale (S2)")
    _add_state_arg(expire_parser, suppress_default=True)
    expire_parser.add_argument(
        "--mission", required=True, help="ID da missão UNKNOWN")
    expire_parser.add_argument(
        "--stale-after-seconds", type=float,
        default=DEFAULT_STALE_AFTER_SECONDS,
        help="idade mínima sem sinal (default 10800; 0 desliga)")
    expire_parser.add_argument(
        "--apply", action="store_true",
        help="executa o fechamento (default: dry-run)")
    expire_parser.add_argument(
        "--authorized-by", default="cli",
        help="autor da ação para auditoria (default cli)")

    args = parser.parse_args(argv)
    state_dir = getattr(args, "state_dir", None)
    if args.command == "status":
        result = status(state_dir)
    elif args.command == "archive":
        result = archive_artifacts(
            state_dir,
            older_than_hours=args.older_than_hours,
            dry_run=not args.apply,
            authorized_by=args.authorized_by)
    elif args.command == "expire-unknown":
        client = _local_client(resolve_state_root(state_dir)) \
            if args.apply else None
        result = expire_unknown_safe(
            state_dir, args.mission,
            stale_after_seconds=args.stale_after_seconds,
            dry_run=not args.apply,
            authorized_by=args.authorized_by, client=client)
    else:
        result = reconcile_worktree(
            state_dir, args.worktree, against=args.against,
            authorized_by=args.authorized_by)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 2


# Aliases curtos para uso como biblioteca (CLI usa os mesmos nomes).
archive = archive_artifacts
reconcile = reconcile_worktree


if __name__ == "__main__":
    raise SystemExit(main())
