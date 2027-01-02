#!/usr/bin/env python3
"""Painel local de aprovação — Fase 5, corte 1 (somente leitura).

Lê o estado existente em ~/.local/state/better-talker/ e serve uma
página única em 127.0.0.1. Nenhuma escrita, nenhuma fonte de verdade
nova. Controles (aprovar/pausar/retomar/merge) são cortes seguintes,
cada um com autorização expressa do mantenedor (D-016).

Uso:
    python3 .opencode/scripts/coord_panel.py [--port 8765]
    python3 .opencode/scripts/coord_panel.py --once   # imprime JSON
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import fcntl
import hashlib
import html
import json
import os
import tempfile
import base64
import queue
import re
import select
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import coord_panel_ingest
import coord_panel_stream

STATE_DIR = Path(os.environ.get(
    "BETTER_TALKER_STATE_DIR",
    str(Path.home() / ".local" / "state" / "better-talker")))
DEMO_MODE = False
DEMO_NOW = None
SSE_MAX_CLIENTS = 4
SSE_CSP = (
    "default-src 'self'; connect-src 'self'; script-src 'self'; "
    "style-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
_SSE_LOCK = threading.RLock()
_SSE_ACTIVE = 0
_STATE_WATCHER: coord_panel_stream.StateWatcher | None = None


def _get_state_watcher() -> coord_panel_stream.StateWatcher:
    global _STATE_WATCHER
    with _SSE_LOCK:
        if _STATE_WATCHER is None or _STATE_WATCHER.state_dir != STATE_DIR:
            if _STATE_WATCHER is not None:
                _STATE_WATCHER.stop()
            _STATE_WATCHER = coord_panel_stream.StateWatcher(STATE_DIR)
            _STATE_WATCHER.start()
        return _STATE_WATCHER


def _reset_state_watcher() -> None:
    """Para e limpa o watcher global (uso em testes host-only)."""
    global _STATE_WATCHER
    with _SSE_LOCK:
        if _STATE_WATCHER is not None:
            _STATE_WATCHER.stop()
        _STATE_WATCHER = None
DEFAULT_MENTOR_MODEL_REF = "opencode/muse-ember-1.1-free#high"
DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY = 20
DEFAULT_MENTOR_MAX_TOKENS_PER_DAY = 200_000
DEFAULT_MENTOR_TIMEOUT_SECONDS = 120


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _list_json(directory: Path, limit: int = 30) -> list[dict]:
    items = []
    if not directory.is_dir():
        return items
    for path in sorted(directory.glob("*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        data = _read_json(path)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        items.append({"file": path.name, "data": data, "mtime": mtime})
    return items


def _token_count(evaluation: dict) -> float:
    tokens = evaluation.get("tokens")
    if isinstance(tokens, dict):
        for key in ("total", "total_tokens", "count"):
            if isinstance(tokens.get(key), (int, float)):
                return float(tokens[key])
        return sum(float(v) for v in tokens.values()
                   if isinstance(v, (int, float)))
    if isinstance(tokens, (int, float)):
        return float(tokens)
    total = evaluation.get("total_tokens")
    return float(total) if isinstance(total, (int, float)) else 0.0



def _bg_cached(cache: dict, key, ttl: float, loader):
    """Cache com atualização em segundo plano: nunca bloqueia o painel."""
    import threading, time
    now = time.time()
    entry = cache.get(key)
    if entry is not None:
        ts, value, refreshing = entry
        if now - ts < ttl:
            return value
        if not refreshing:
            cache[key] = (ts, value, True)
            def refresh():
                try:
                    new_value = loader()
                except Exception:
                    new_value = value
                cache[key] = (time.time(), new_value, False)
            threading.Thread(target=refresh, daemon=True).start()
        return value
    cache[key] = (now, None, True)
    def first():
        try:
            new_value = loader()
        except Exception:
            new_value = None
        cache[key] = (time.time(), new_value, False)
    threading.Thread(target=first, daemon=True).start()
    return None


_MODEL_CATALOG_CACHE = {}
MODEL_CATALOG_TTL_SECONDS = 120.0


def _instance_endpoint(state_dir: Path) -> str:
    data = _read_json(Path(state_dir) / "endpoint.json") or {}
    return str(data.get("endpoint") or "http://127.0.0.1:42623")


def _instance_auth_headers() -> dict:
    password = os.environ.get("PW") or os.environ.get(
        "OPENCODE_SERVER_PASSWORD") or ""
    if not password:
        return {}
    token = base64.b64encode(f"opencode:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def _fetch_model_catalog(state_dir: Path):
    """GET /api/model na instância local (endpoint.json + PW), somente leitura."""
    import coord_model_pool as pool_mod
    endpoint = pool_mod._endpoint(_instance_endpoint(state_dir))
    headers = {"Accept": "application/json", **_instance_auth_headers()}
    request = urllib.request.Request(
        endpoint + "/api/model", headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


_PANEL_PAID_CRITERIA = ("avaliacao", "pool_esgotado", "qualidade")


def _catalog_rows(catalog) -> list[dict]:
    rows = catalog.get("data") if isinstance(catalog, dict) else catalog
    if not isinstance(rows, list):
        raise ValueError("catálogo inválido: esperado envelope 'data'")
    return [row for row in rows if isinstance(row, dict)]


def _paid_catalog_candidates(catalog) -> list[dict]:
    """Pagos da franquia Go elegíveis (mesma régua do despachante)."""
    import coord_model_pool as pool_mod
    candidates = []
    for row in _catalog_rows(catalog):
        if str(row.get("providerID")) != "opencode-go":
            continue
        model = str(row.get("modelID") or row.get("id") or "")
        if not model:
            continue
        free, _ = pool_mod._zero_cost(row)
        if free or pool_mod._availability(row) is not None or \
                pool_mod._tools(row) is not True:
            continue
        for variant in pool_mod._variants(row):
            ref = f"opencode-go/{model}" + (
                "" if variant == "none" else f"#{variant}")
            candidates.append({
                "ref": ref, "provider_id": "opencode-go",
                "model_id": model, "variant": variant,
                "context_window_tokens": pool_mod._context(row),
                "tools": True, "cost_category": "included",
            })
    candidates.sort(key=lambda entry: (
        0 if entry["model_id"] == "deepseek-v4.1-flash" else 1,
        -(entry["context_window_tokens"] or 0), entry["ref"]))
    return candidates


def _curate_model_catalog(catalog) -> dict:
    """Separa pool gratuito e pagos da franquia Go para o picker e a validação."""
    import coord_model_pool as pool_mod
    observed = datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")
    live = pool_mod.build_pool(catalog, observed_at=observed)
    free = [{
        "ref": entry["ref"],
        "cost_category": "free",
        "context_window_tokens": entry.get("context_window_tokens"),
    } for entry in live["pool"]]
    paid = [{
        "ref": entry["ref"],
        "cost_category": "included",
        "paid": True,
        "context_window_tokens": entry.get("context_window_tokens"),
    } for entry in _paid_catalog_candidates(catalog)]
    return {"observed_at": observed, "free": free, "paid": paid}


def _load_curated_catalog(state_dir: Path) -> dict:
    try:
        return _curate_model_catalog(_fetch_model_catalog(state_dir))
    except Exception as exc:
        return {"error": f"não consegui ler o catálogo vivo: {exc}",
                "free": [], "paid": []}


def _model_catalog_sync(state_dir: Path) -> dict:
    """Catálogo curado para validação; usa cache ou lê a instância uma vez."""
    state_dir = Path(state_dir)
    key = str(state_dir)
    entry = _MODEL_CATALOG_CACHE.get(key)
    if entry is not None and isinstance(entry[1], dict) \
            and not entry[1].get("error"):
        return entry[1]
    value = _load_curated_catalog(state_dir)
    _MODEL_CATALOG_CACHE[key] = (time.time(), value, False)
    if value.get("error"):
        raise ValueError(value["error"])
    return value


def model_catalog(state_dir: Path = STATE_DIR) -> dict:
    """Catálogo do picker: cache em segundo plano, nunca bloqueia o painel."""
    state_dir = Path(state_dir)
    key = str(state_dir)
    value = _bg_cached(
        _MODEL_CATALOG_CACHE, key, MODEL_CATALOG_TTL_SECONDS,
        lambda: _load_curated_catalog(state_dir))
    if value is None:
        return {"ok": True, "loading": True, "free": [], "paid": []}
    payload = {"ok": not bool(value.get("error")), "loading": False,
               "observed_at": value.get("observed_at"),
               "free": value.get("free") or [],
               "paid": value.get("paid") or []}
    if value.get("error"):
        payload["error"] = value["error"]
    return payload


_QUESTIONS_CACHE = {}
QUESTIONS_TTL_SECONDS = 8.0


def _load_pending_questions(state_dir: Path) -> list[dict]:
    try:
        import coord_question_bridge as bridge
        return bridge.collect_pending_questions(Path(state_dir))
    except Exception:
        return []


def pending_questions(state_dir: Path = STATE_DIR) -> list[dict]:
    """Perguntas pendentes dos agentes (cache curto em segundo plano)."""
    state_dir = Path(state_dir)
    key = str(state_dir)
    value = _bg_cached(
        _QUESTIONS_CACHE, key, QUESTIONS_TTL_SECONDS,
        lambda: _load_pending_questions(state_dir))
    return value if isinstance(value, list) else []


def _drop_question_from_cache(state_dir: Path, session_id: str,
                              form_id: str) -> None:
    key = str(Path(state_dir))
    entry = _QUESTIONS_CACHE.get(key)
    if entry is None:
        return
    _ts, value, _refreshing = entry
    if isinstance(value, list):
        filtered = [
            item for item in value
            if not (isinstance(item, dict)
                    and item.get("session_id") == session_id
                    and item.get("form_id") == form_id)]
        _QUESTIONS_CACHE[key] = (time.time(), filtered, False)


def _state_paused(state_dir: Path) -> bool:
    state_dir = Path(state_dir)
    return ((state_dir / "PAUSED").exists()
            or (state_dir / "dispatcher" / "PAUSED").exists())


def _audit_append(state_dir: Path, record: dict) -> str | None:
    try:
        state_dir = Path(state_dir)
        state_dir.mkdir(parents=True, exist_ok=True)
        with (state_dir / "approvals.jsonl").open(
                "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return None
    except OSError as exc:
        return str(exc)


DEFAULT_GITHUB_REPO = "guilhermemellojw/better-talker"
_PR_STATE_CACHE = {}
_PR_STATE_TTL_SECONDS = 60.0


def _normalize_pr_state(value) -> str:
    """Tri-estado: open / closed / unknown (nunca None ambíguo)."""
    text = str(value or "").strip().lower()
    if text in ("open", "opened"):
        return "open"
    if text in ("closed", "merged", "closing"):
        return "closed"
    return "unknown"


def _pr_number(pr_url) -> str:
    m = re.search(r"/pull/(\d+)", str(pr_url or ""))
    return m.group(1) if m else ""


def _load_pr_state(pr_url, repo_slug=DEFAULT_GITHUB_REPO) -> str:
    """Consulta gh pr view e devolve open/closed/unknown (sem exceção)."""
    if not repo_slug:
        return "unknown"
    number = _pr_number(pr_url)
    if not number:
        return "unknown"
    try:
        out = subprocess.run(
            ["gh", "pr", "view", number, "--repo", repo_slug,
             "--json", "state"],
            capture_output=True, text=True, timeout=15)
    except Exception:
        return "unknown"
    if getattr(out, "returncode", 0) not in (0, None):
        return "unknown"
    try:
        data = json.loads(getattr(out, "stdout", "") or "")
    except Exception:
        return "unknown"
    if not isinstance(data, dict):
        return "unknown"
    return _normalize_pr_state(data.get("state"))


def _refresh_pr_state(key, pr_url, repo_slug) -> None:
    try:
        state = _load_pr_state(pr_url, repo_slug)
    except Exception:
        state = "unknown"
    _PR_STATE_CACHE[key] = (time.time(), _normalize_pr_state(state), False)


def _pr_state(pr_url, repo_slug=DEFAULT_GITHUB_REPO):
    """Cache tri-estado com validade; falha/timeout/JSON inválido -> unknown.

    A atualização é em segundo plano para não bloquear o painel; cache
    expirado devolve unknown (fail-closed) até a nova consulta terminar.
    """
    import threading
    if not repo_slug:
        return "unknown"
    number = _pr_number(pr_url)
    if not number:
        return "unknown"
    key = (repo_slug, number)
    now = time.time()
    entry = _PR_STATE_CACHE.get(key)
    if isinstance(entry, tuple) and len(entry) >= 3:
        ts, raw_state, refreshing = entry[0], entry[1], bool(entry[2])
        cached = _normalize_pr_state(raw_state)
        if now - float(ts or 0.0) < _PR_STATE_TTL_SECONDS:
            return cached
        if not refreshing:
            _PR_STATE_CACHE[key] = (ts, cached, True)
            try:
                threading.Thread(
                    target=_refresh_pr_state,
                    args=(key, pr_url, repo_slug), daemon=True).start()
            except Exception:
                _PR_STATE_CACHE[key] = (ts, "unknown", False)
        return "unknown"
    _PR_STATE_CACHE[key] = (now, "unknown", True)
    try:
        threading.Thread(
            target=_refresh_pr_state,
            args=(key, pr_url, repo_slug), daemon=True).start()
    except Exception:
        _PR_STATE_CACHE[key] = (now, "unknown", False)
    return "unknown"


def _pending_escalations(escalations, repo_slug=DEFAULT_GITHUB_REPO):
    """Só o que precisa de você: última escalação por PR, PR open.

    closed descarta; unknown (gh falhou/timeout/JSON inválido/cache expirado)
    não vira decisão pendente (fail-closed).
    """
    seen_pr = set()
    pending = []
    for e in escalations:  # já vem da mais nova pra mais antiga
        data = e.get("data") or {}
        pr_url = data.get("pr_url")
        if pr_url:
            if pr_url in seen_pr:
                continue
            seen_pr.add(pr_url)
            if "CI vermelho" in str(data.get("reason") or ""):
                continue
            if _normalize_pr_state(_pr_state(pr_url, repo_slug)) != "open":
                continue
        pending.append(e)
    return pending



def _local_time(value):
    """ISO (UTC ou com fuso) -> dd/mm HH:MM em America/Sao_Paulo."""
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.datetime.fromisoformat(
            str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(
            ZoneInfo("America/Sao_Paulo")).strftime("%d/%m %H:%M")
    except Exception:
        return str(value or "")[:16].replace("T", " ")



_PR_LIST_CACHE = {}


def _open_prs(repo_slug=DEFAULT_GITHUB_REPO):
    """PRs abertos com CI; cache de 60s atualizado em segundo plano."""
    if not repo_slug:
        return []
    def load():
        prs = []
        try:
            out = subprocess.run(
                ["gh", "pr", "list", "--repo", repo_slug, "--state", "open",
                 "--json", "number,title,url,statusCheckRollup",
                 "--limit", "20"],
                capture_output=True, text=True, timeout=20)
            for pr in json.loads(out.stdout or "[]"):
                checks = pr.get("statusCheckRollup") or []
                if not checks:
                    ci = "sem CI"
                elif any(c.get("status") not in ("COMPLETED", None)
                         for c in checks):
                    ci = "⏳ rodando"
                elif any(c.get("conclusion") not in
                         ("SUCCESS", "SKIPPED", None) for c in checks):
                    ci = "🔴 vermelho"
                else:
                    ci = "🟢 verde"
                prs.append({"number": pr["number"], "title": pr["title"],
                            "url": pr["url"], "ci": ci})
        except Exception:
            pass
        return prs
    value = _bg_cached(_PR_LIST_CACHE, repo_slug, 60.0, load)
    return value if value is not None else []


_ROLE_LABELS = {
    "diagnostico": "Diagnóstico",
    "implementacao": "Implementação",
    "revisao": "Revisão",
    "correcao": "Correção",
    "publicacao": "Publicação",
    "coordenacao": "Coordenação",
    "execucao": "Execução",
    "sem_missao": "Sem missão",
}


def _role_norm(value) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in decomposed
                   if not unicodedata.combining(ch)).lower()


def _mission_role(mission: dict | None) -> dict:
    """Papel da missão derivado de coordinator.stage/task_type/agent."""
    mission = mission if isinstance(mission, dict) else {}
    role = "sem_missao"
    source = "sem_missao"
    coordinator = mission.get("coordinator")
    if isinstance(coordinator, dict) and coordinator.get("stage"):
        stage = _role_norm(coordinator.get("stage"))
        mapping = {
            "diagnostico": "diagnostico",
            "implementacao": "implementacao",
            "revisao": "revisao",
            "correcao": "correcao",
            "publicacao": "publicacao",
            "pronto_para_pr": "publicacao",
            "coordenacao": "coordenacao",
        }
        if stage in mapping:
            role = mapping[stage]
            source = "coordinator.stage"
    task_type = _role_norm(mission.get("task_type"))
    if role == "sem_missao" and task_type:
        for needle, key in (("diagnost", "diagnostico"),
                            ("implement", "implementacao"),
                            ("revis", "revisao"),
                            ("correc", "correcao"),
                            ("correcao", "correcao"),
                            ("public", "publicacao"),
                            ("pronto_para_pr", "publicacao"),
                            ("coordena", "coordenacao")):
            if needle in task_type:
                role = key
                source = "task_type"
                break
    if role == "sem_missao":
        agent = _role_norm(mission.get("agent"))
        if agent in ("coordenador", "coordenacao", "coord"):
            role = "coordenacao"
            source = "agent"
        elif mission.get("mission_id"):
            role = "execucao"
            source = "agent"
    return {"role": role, "role_label": _ROLE_LABELS.get(role, "Execução"),
            "role_source": source}


def _doll_prop(state) -> str:
    value = str(state or "idle")
    return {"working": "⌨", "dispatching": "⌨", "limited": "⚠",
            "dirty": "🧹", "idle": "☕", "asking": "?",
            "blocked": "⛔", "error": "⛔", "paused": "⏸"
            }.get(value, "☕")


# Corte E2: arte gamificada sobre a grade (papéis, comandos, trilhos, recarga)
_ROLE_GEARS = {
    "diagnostico": "🔎",
    "implementacao": "🛠",
    "revisao": "👓",
    "correcao": "🩹",
    "publicacao": "📤",
    "coordenacao": "◆",
    "execucao": "▶",
    "sem_missao": "☕",
}
_ROLE_ACCENTS = {
    "diagnostico": "#38bdf8",
    "implementacao": "#a78bfa",
    "revisao": "#fbbf24",
    "correcao": "#fb7185",
    "publicacao": "#34d399",
    "coordenacao": "#fde68a",
    "execucao": "#60a5fa",
    "sem_missao": "#94a3b8",
}


def _fmt_remaining(seconds: float) -> str:
    total = max(0, int(round(seconds or 0)))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{total}s"


def _build_slot_runtime(project: dict | None, snap: dict) -> dict:
    """Lê o semáforo real do build gate (flock não-bloqueante, sem escrita)."""
    auto = snap.get("auto_config")
    auto = auto if isinstance(auto, dict) else {}
    max_parallel = auto.get("max_parallel_builds", 1)
    if isinstance(max_parallel, bool) or not isinstance(max_parallel, int) \
            or not 1 <= max_parallel <= 2:
        max_parallel = 1
    used = 0
    free = 0
    known = False
    state_dir = (project or {}).get("state_dir")
    if state_dir:
        known = True
        lock_dir = Path(str(state_dir)) / "build-locks"
        for index in range(1, max_parallel + 1):
            path = lock_dir / f"build-slot-{index}.lock"
            if path.is_symlink():
                used += 1
                continue
            if not path.exists():
                free += 1
                continue
            try:
                fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            except OSError:
                used += 1
                continue
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                    free += 1
                except BlockingIOError:
                    used += 1
            finally:
                os.close(fd)
    if not known:
        free = max_parallel
        status = "sem estado local"
    elif used == 0:
        status = "livre"
    elif free == 0:
        status = "ocupado"
    else:
        status = "parcial"
    return {
        "max": max_parallel,
        "used": used,
        "free": free,
        "known": known,
        "state": status,
        "capacity": f"{max_parallel}/{max_parallel}",
    }


def _hrm_cooldown_summary(snap: dict) -> dict:
    limits = snap.get("model_limits")
    limits = limits if isinstance(limits, dict) else {}
    now = datetime.datetime.now(datetime.timezone.utc)
    active = []
    for ref, info in limits.items():
        if not isinstance(info, dict):
            continue
        raw = str(info.get("cooldown_until") or "").replace("Z", "+00:00")
        try:
            until = datetime.datetime.fromisoformat(raw)
            if until.tzinfo is None:
                until = until.replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            continue
        if until <= now:
            continue
        remaining = (until - now).total_seconds()
        total = info.get("cooldown_seconds")
        if isinstance(total, bool) or not isinstance(total, (int, float)) \
                or total <= 0:
            total = remaining
        percent = max(0.0, min(100.0, remaining / float(total) * 100.0))
        active.append({
            "ref": str(ref),
            "remaining": remaining,
            "percent": percent,
            "until": until,
        })
    active.sort(key=lambda item: item["remaining"])
    if not active:
        return {"count": 0, "percent": 0.0,
                "label": "sem cooldown",
                "title": "Nenhum modelo em cooldown/recarga agora"}
    percent = round(max(item["percent"] for item in active), 1)
    soonest = active[0]
    label = (f"{len(active)} em recarga · "
             f"{_fmt_remaining(soonest['remaining'])}")
    refs = ", ".join(item["ref"] for item in active[:4])
    return {
        "count": len(active),
        "percent": percent,
        "label": label,
        "title": f"Cooldown real: {refs}",
        "next_ref": soonest["ref"],
    }


def _hrm_energy_summary(snap: dict, cfg: dict | None) -> dict:
    usage = snap.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    auto = snap.get("auto_config")
    auto = auto if isinstance(auto, dict) else {}
    limits = {
        "missions": auto.get("max_missions_per_day"),
        "tokens": auto.get("max_tokens_per_day"),
        "paid_cost": auto.get("max_paid_cost_per_day"),
    }
    has_limits = any(limits.get(key) is not None
                     for key in ("missions", "tokens", "paid_cost"))
    summary = _daily_usage_summary(usage, limits)
    used = float(summary.get("percent") or 0.0) if has_limits else 0.0
    remaining = round(max(0.0, 100.0 - used), 1) if has_limits else 0.0
    level = summary.get("level") or "normal"
    if not has_limits:
        level = "unknown"
    else:
        # energia baixa espelha o nível de consumo real
        if used >= 100.0:
            level = "over"
        elif used >= 80.0:
            level = "warn"
        else:
            level = "normal"
    return {
        "percent": remaining,
        "used_percent": round(used, 1),
        "level": level,
        "has_limits": has_limits,
        "label": (f"{remaining:.0f}% restante" if has_limits
                  else "sem limite"),
        "title": (
            f"Energia do dia: {remaining:.0f}% restante "
            f"({used:.0f}% consumido do maior teto real)"
            if has_limits else "Energia do dia: sem tetos configurados"),
    }


def _hrm_command_tiles_html(snap: dict, project: dict | None,
                            seats: list[dict], slot: dict) -> str:
    missions = [m for m in (snap.get("missions") or [])
                if isinstance(m, dict)]
    pending_queue = [q for q in (snap.get("pending_queue") or [])
                     if isinstance(q, dict)]

    def role_counts(roles: tuple[str, ...]) -> tuple[int, int]:
        active = sum(1 for m in missions
                     if m.get("state") in ("DISPATCHING", "RUNNING")
                     and m.get("role") in roles)
        queued = 0
        for entry in pending_queue:
            data = entry.get("data") if isinstance(entry, dict) else None
            data = data if isinstance(data, dict) else entry
            role = _mission_role(data).get("role")
            if role in roles:
                queued += 1
        return active, queued

    read_a, read_q = role_counts(("diagnostico",))
    review_a, review_q = role_counts(("revisao",))
    patch_a, patch_q = role_counts(("implementacao", "correcao"))
    pub_a, pub_q = role_counts(("publicacao",))
    open_prs = len(snap.get("open_prs") or [])
    proposals = len(snap.get("pending_proposals") or [])
    slot_detail = f"slot {slot['capacity']} · {slot['state']}"
    definitions = [
        ("READ", read_a, read_q, "ativo" if read_a == 1 else "ativos",
         f"{'ativo' if read_a == 1 else 'ativos'} · {read_q} na fila",
         f"READ · {read_a:02d} {'ativo' if read_a == 1 else 'ativos'} · {read_q} na fila",
         read_a > 0, read_q > 0, {"role": "diagnostico"}),
        ("COMPILE", slot["used"] if slot["used"] else 0,
         slot["used"], "slot", "slot · " + str(slot["state"]),
         f"COMPILE · {slot['capacity']} slot · {slot['state']}",
         slot["used"] > 0, False,
         {"slot_used": slot["used"], "slot_max": slot["max"],
          "slot_detail": slot_detail}),
        ("REVIEW", review_a, review_q,
         "ativos" if review_a != 1 else "ativo", f"{'ativo' if review_a == 1 else 'ativos'} · {review_q} na fila",
         f"REVIEW · {review_a:02d} {'ativo' if review_a == 1 else 'ativos'} · {review_q} na fila",
         review_a > 0, review_q > 0, {"role": "revisao"}),
        ("PATCH", patch_a, patch_q,
         "ativos" if patch_a != 1 else "ativo", f"{'ativo' if patch_a == 1 else 'ativos'} · {patch_q} na fila",
         f"PATCH · {patch_a:02d} {'ativo' if patch_a == 1 else 'ativos'} · {patch_q} na fila",
         patch_a > 0, patch_q > 0,
         {"roles": "implementacao,correcao"}),
        ("PUBLISH", pub_a, pub_q,
         "ativo(s)", f"{_pt_plural(open_prs,'PR','PRs')} · {_pt_plural(proposals,'proposta','propostas')}",
         f"PUBLISH · {pub_a:02d} ativo(s) · {_pt_plural(open_prs,'PR','PRs')} · {_pt_plural(proposals,'proposta','propostas')}",
         (pub_a > 0 or open_prs > 0), (pub_q > 0 or proposals > 0),
         {"open_prs": open_prs, "proposals": proposals}),
    ]
    tiles = []
    for name, count, queued, unit, detail, aria, active, waiting, extra in definitions:
        if name == "COMPILE":
            state = ("busy" if slot["used"] > 0 else "idle")
            display_count = slot["capacity"]
            visual_detail = f"slot · {slot['state']}"
            title = slot_detail
        else:
            state = ("active" if active else ("queued" if waiting else "idle"))
            display_count = f"{int(count):02d}"
            visual_detail = detail
            title = aria
        attrs = "".join(
            f' data-command-{key.replace("_", "-")}="{_esc(val)}"'
            for key, val in extra.items())
        tiles.append(
            f'<article class="hrm-command-tile cmd-{name.lower()} '
            f'state-{_esc(state)}" data-command="{name}" '
            f'data-command-state="{_esc(state)}" '
            f'data-command-count="{_esc(count if name != "COMPILE" else display_count)}"'
            f' data-command-total="{_esc(count)}"'
            f'{attrs} title="{_esc(title)}" aria-label="{_esc(aria)}">'
            f'<span class="cmd-code">{name}</span>'
            f'<span class="cmd-body"><span class="cmd-sep" aria-hidden="true">·</span>'
            f'<b class="cmd-count">{_esc(display_count)}</b>'
            f'<span class="cmd-detail" title="{_esc(title)}">'
            f'{_esc(visual_detail)}</span></span></article>')
    return "".join(tiles)


def _hrm_meters_html(energy: dict, cooldown: dict) -> str:
    energy_percent = float(energy.get("percent") or 0.0)
    cooldown_percent = float(cooldown.get("percent") or 0.0)
    return (
        '<div class="hrm-meters" data-hrm-meters>'
        f'<div class="hrm-meter hrm-energy level-{_esc(energy.get("level"))}" '
        f'data-day-energy data-energy-percent="{energy_percent:.1f}" '
        f'data-energy-used-percent="{energy.get("used_percent")}" '
        f'data-energy-level="{_esc(energy.get("level"))}" '
        f'title="{_esc(energy.get("title"))}">'
        '<span class="hrm-meter-label">Energia do dia</span>'
        '<span class="hrm-meter-sep" aria-hidden="true"> · </span>'
        f'<span class="hrm-meter-value">{_esc(energy.get("label"))}</span>'
        f'<span class="hrm-meter-track" role="progressbar" '
        'aria-label="Energia do dia" aria-valuemin="0" aria-valuemax="100" '
        f'aria-valuenow="{int(round(energy_percent))}">'
        f'<span class="hrm-meter-fill" style="width:{energy_percent:.1f}%">'
        '</span></span>'
        '</div>'
        '<span class="hrm-meter-divider" aria-hidden="true">, </span>'
        f'<div class="hrm-meter hrm-cooldown" data-cooldown-meter '
        f'data-cooldown-count="{int(cooldown.get("count") or 0)}" '
        f'data-cooldown-percent="{cooldown_percent:.1f}" '
        f'title="{_esc(cooldown.get("title"))}">'
        '<span class="hrm-meter-label">Recarga</span>'
        '<span class="hrm-meter-sep" aria-hidden="true"> · </span>'
        f'<span class="hrm-meter-value">{_esc(cooldown.get("label"))}</span>'
        f'<span class="hrm-meter-track" role="progressbar" '
        'aria-label="Recarga / cooldown de modelos" aria-valuemin="0" '
        f'aria-valuemax="100" aria-valuenow="{int(round(cooldown_percent))}">'
        f'<span class="hrm-meter-fill" style="width:{cooldown_percent:.1f}%">'
        '</span></span>'
        '</div></div>')


# Corte E3: motor numerado 01..07, IN/OUT e ponteiro derivado do coordenador
_E3_PROGRAM_STEPS = (
    ("01", "DIAG", "diagnostico", "Diagnóstico"),
    ("02", "IMPL", "implementacao", "Implementação"),
    ("03", "REV", "revisao", "Revisão"),
    ("04", "CORR", "correcao", "Correção"),
    ("05", "PR", "publicacao", "Publicação/PR"),
    ("06", "CI", "ci", "CI"),
    ("07", "MERGE", "merge", "Merge"),
)


def _program_step_key(stage) -> str | None:
    norm = _role_norm(stage)
    if not norm:
        return None
    if "diagnost" in norm or norm in ("diag", "diagnostico"):
        return "diagnostico"
    if "implement" in norm or norm in ("impl", "implementacao"):
        return "implementacao"
    if "revis" in norm or norm in ("rev", "revisao"):
        return "revisao"
    if "correc" in norm or norm in ("corr", "correcao"):
        return "correcao"
    if ("public" in norm or "pronto" in norm
            or norm in ("pr", "publicacao", "pronto_para_pr")):
        return "publicacao"
    if norm == "ci" or norm.endswith("_ci") or norm.startswith("ci_"):
        return "ci"
    if "merge" in norm or norm == "merge":
        return "merge"
    return None


def _hrm_program_summary(snap: dict, project: dict | None,
                         coord_state: dict | None = None) -> dict:
    """Ponteiro 01..07 derivado de coordinator.explain_state/state.json."""
    snap = snap if isinstance(snap, dict) else {}
    coord_state = coord_state if isinstance(coord_state, dict) else {}
    stages: list[str] = []
    for raw in coord_state.get("active_stages") or []:
        text = str(raw or "").strip()
        if text:
            stages.append(text)
    if not stages:
        for mission in snap.get("missions") or []:
            if not isinstance(mission, dict):
                continue
            if mission.get("state") not in ("DISPATCHING", "RUNNING",
                                            "UNKNOWN", "RESULT_NOT_OBSERVED"):
                continue
            coord = mission.get("coordinator")
            coord = coord if isinstance(coord, dict) else {}
            raw = coord.get("stage") or mission.get("task_type") or ""
            text = str(raw or "").strip()
            if text:
                stages.append(text)
    current_key = None
    current_stage = ""
    for raw in stages:
        key = _program_step_key(raw)
        if key:
            current_key = key
            current_stage = _role_norm(raw)
            break
    if not current_key:
        return {
            "steps": [
                {"num": num, "label": label, "key": key,
                 "full": full, "current": False}
                for num, label, key, full in _E3_PROGRAM_STEPS
            ],
            "current_key": "",
            "current_step": "",
            "stage": "",
            "waiting": True,
            "label": "aguardando",
        }
    current_step = ""
    for num, label, key, full in _E3_PROGRAM_STEPS:
        if key == current_key:
            current_step = num
            break
    return {
        "steps": [
            {"num": num, "label": label, "key": key, "full": full,
             "current": key == current_key}
            for num, label, key, full in _E3_PROGRAM_STEPS
        ],
        "current_key": current_key,
        "current_step": current_step,
        "stage": current_stage,
        "waiting": False,
        "label": current_step,
    }


def _hrm_io_summary(project: dict | None, snap: dict) -> dict:
    """Bandejas IN (proposals/ + queue/) e OUT (results/ hoje + PRs)."""
    snap = snap if isinstance(snap, dict) else {}
    state_dir = (project or {}).get("state_dir")
    today = datetime.datetime.now().astimezone().date()
    in_proposals = in_queue = out_results = None
    if state_dir and Path(str(state_dir)).is_dir():
        root = Path(str(state_dir))
        in_proposals = _file_count(root / "proposals")
        in_queue = _file_count(root / "queue")
        results_dir = root / "results"
        out_results = 0
        if results_dir.is_dir():
            try:
                for entry in results_dir.iterdir():
                    if not entry.is_file() or not entry.name.endswith(".md"):
                        continue
                    try:
                        when = datetime.datetime.fromtimestamp(
                            entry.stat().st_mtime).astimezone().date()
                    except OSError:
                        continue
                    if when == today:
                        out_results += 1
            except OSError:
                out_results = 0
    if in_proposals is None:
        in_proposals = len([p for p in (snap.get("proposals") or [])
                            if isinstance(p, dict)])
    if in_queue is None:
        in_queue = len([q for q in (snap.get("queue") or
                                    snap.get("pending_queue") or [])
                        if isinstance(q, dict)])
    if out_results is None:
        out_results = len([r for r in (snap.get("results") or [])
                           if isinstance(r, dict)])
    open_prs = len([p for p in (snap.get("open_prs") or [])
                    if isinstance(p, dict)])
    return {
        "in": {"proposals": in_proposals, "queue": in_queue},
        "out": {"results_today": out_results, "prs": open_prs},
        "today": today.isoformat(),
    }


def _hrm_program_html(program: dict) -> str:
    program = program if isinstance(program, dict) else {}
    waiting = bool(program.get("waiting"))
    steps = []
    program_steps = list(program.get("steps") or [])
    for index, step in enumerate(program_steps):
        current = bool(step.get("current"))
        cls = "hrm-program-step" + (" is-current" if current else "")
        pointer = ('<span class="hrm-program-pointer" '
                   'data-program-pointer-measure aria-hidden="true">▶</span>'
                   if current else "")
        aria_current = ' aria-current="step"' if current else ""
        arrow = ('<span class="step-arrow" aria-hidden="true"> → </span>'
                 if index > 0 else "")
        steps.append(
            f'<li class="{cls}" data-program-step="{_esc(step.get("num"))}" '
            f'data-program-key="{_esc(step.get("key"))}" '
            f'data-program-label="{_esc(step.get("label"))}"{aria_current} '
            f'title="{_esc(step.get("num"))} {_esc(step.get("label"))} — '
            f'{_esc(step.get("full"))}">'
            f'{arrow}{pointer}<span class="step-num">{_esc(step.get("num"))}</span> '
            f'<span class="step-label">{_esc(step.get("label"))}</span></li>')
    waiting_html = (
        '<span class="hrm-program-waiting" data-program-waiting'
        + ('' if waiting else ' hidden') + '>aguardando</span>')
    pointer_attr = program.get("current_step") or "waiting"
    return (
        '<div class="hrm-program-machine" data-hrm-program-machine '
        f'data-program-stage="{_esc(program.get("stage") or "")}" '
        f'data-program-current="{_esc(program.get("current_key") or "")}" '
        f'data-program-current-step="{_esc(program.get("current_step") or "")}" '
        f'data-program-pointer="{_esc(pointer_attr)}" '
        f'data-program-waiting="{"true" if waiting else "false"}">'
        f'{waiting_html}'
        f'<ol class="hrm-program-steps" data-program-steps '
        f'aria-label="Programa do coordenador">{"".join(steps)}</ol>'
        '</div>')


def _hrm_io_html(io: dict) -> str:
    io = io if isinstance(io, dict) else {}
    incoming = io.get("in") if isinstance(io.get("in"), dict) else {}
    outgoing = io.get("out") if isinstance(io.get("out"), dict) else {}
    proposals = int(incoming.get("proposals") or 0)
    queue = int(incoming.get("queue") or 0)
    results = int(outgoing.get("results_today") or 0)
    prs = int(outgoing.get("prs") or 0)
    in_title = (f"IN — {proposals} proposta(s) em proposals/, "
                f"{queue} na fila em queue/ · abrir Decisões")
    out_title = (f"OUT — {results} resultado(s) de hoje em results/, "
                 f"{_pt_plural(prs,'PR aberto','PRs abertos')} · abrir Arquivo")
    return (
        '<div class="hrm-io" data-hrm-io>'
        f'<button type="button" class="hrm-io-block hrm-in" data-hrm-in '
        f'data-in-proposals="{proposals}" data-in-queue="{queue}" '
        'data-drawer-open="decisions" aria-controls="zone-decisions" '
        f'aria-expanded="false" aria-label="{_esc(in_title)}" '
        f'title="{_esc(in_title)}">'
        '<span class="io-label">IN</span> '
        '<span class="io-meta"><span data-in-proposals-text>'
        f'{proposals} prop</span><span class="io-dot" aria-hidden="true"> · '
        f'</span><span data-in-queue-text>{queue} fila</span></span></button> '
        f'<button type="button" class="hrm-io-block hrm-out" data-hrm-out '
        f'data-out-results="{results}" data-out-prs="{prs}" '
        'data-drawer-open="archive" aria-controls="zone-archive" '
        f'aria-expanded="false" aria-label="{_esc(out_title)}" '
        f'title="{_esc(out_title)}">'
        '<span class="io-label">OUT</span> '
        '<span class="io-meta"><span data-out-results-text>'
        f'{results} res</span><span class="io-dot" aria-hidden="true"> · '
        f'</span><span data-out-prs-text>{prs} PR</span></span></button>'
        '</div>')


STALE_UNKNOWN_DEFAULT_SECONDS = 10800.0


def _stale_unknown_fields(record: dict, *,
                          stale_after_seconds: float =
                          STALE_UNKNOWN_DEFAULT_SECONDS) -> dict:
    """Classificação somente leitura de UNKNOWN/RESULT_NOT_OBSERVED stale."""
    try:
        import coord_ops
        now = DEMO_NOW if DEMO_MODE else None
        age = coord_ops.stale_seconds_for_record(
            record, now=now, stale_after_seconds=stale_after_seconds)
    except Exception:
        age = None
    return {"stale_unknown": age is not None, "stale_seconds": age or 0}


def _stale_age_text(seconds: int) -> str:
    return _format_age(seconds).replace("há ", "", 1) if seconds else "pouco"


def _collect_missions(state: dict) -> list[dict]:
    missions = []
    for mission_id, mission in (state.get("missions") or {}).items():
        if not isinstance(mission, dict):
            continue
        coord_raw = mission.get("coordinator")
        coord = {}
        if isinstance(coord_raw, dict):
            coord = {key: coord_raw.get(key) for key in
                     ("stage", "item_id", "cycle_id", "source_mission_id",
                      "step", "author_agent")
                     if coord_raw.get(key) is not None}
        model = mission.get("model")
        model_ref = (model.get("ref") if isinstance(model, dict)
                     else model) or mission.get("model_ref")
        record = {
            "mission_id": mission_id,
            "state": mission.get("state"),
            "agent": mission.get("agent"),
            "attempt": mission.get("attempt"),
            "model": model_ref,
            "block_reason": mission.get("block_reason"),
            "result_file": mission.get("result_file"),
            "when": (mission.get("finished_at")
                     or mission.get("dispatched_at")
                     or mission.get("updated_at") or ""),
            "worktree": mission.get("worktree"),
            "dispatched_at": mission.get("dispatched_at"),
            "updated_at": mission.get("updated_at"),
            "finished_at": mission.get("finished_at"),
            "session_id": mission.get("session_id"),
            "question_policy": mission.get("question_policy", "forbid"),
            "question_auto_answer": mission.get(
                "question_auto_answer", "off"),
            "interaction_mode": mission.get("interaction_mode", "standard"),
            "task_type": mission.get("task_type"),
            "execution_profile": mission.get("execution_profile"),
            "paths": list(mission.get("paths") or [])
            if isinstance(mission.get("paths"), list) else [],
            "coordinator": coord,
        }
        record.update(_mission_role(record))
        record.update(_stale_unknown_fields(mission))
        missions.append(record)
    missions.sort(key=lambda m: str(m.get("when") or ""), reverse=True)
    return missions


def _dev_window_marker(state_dir: Path) -> dict:
    root = Path(state_dir)
    marker = root / "DEV-WINDOW"
    active = marker.exists()
    info = {"active": active, "marker": str(marker), "until": None,
            "activated_at": None, "expired": False}
    if active:
        payload = _read_json(marker)
        if isinstance(payload, dict):
            info["until"] = payload.get("until")
            info["activated_at"] = payload.get("activated_at")
        else:
            try:
                raw = marker.read_text(encoding="utf-8",
                                       errors="replace").strip()
            except OSError:
                raw = ""
            info["until"] = raw or None
        until = _parse_iso(info.get("until"))
        if until is not None:
            now = datetime.datetime.now(datetime.timezone.utc)
            info["expired"] = until <= now
    return info


def _remaining(limit, used):
    if isinstance(limit, bool) or not isinstance(limit, (int, float)):
        return None
    if isinstance(used, bool) or not isinstance(used, (int, float)):
        used = 0
    return max(0, limit - used)


def _usage_ratio(used, limit) -> float | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, (int, float)):
        return None
    if isinstance(used, bool) or not isinstance(used, (int, float)):
        used = 0
    if limit <= 0:
        return 100.0 if used > 0 else 0.0
    return max(0.0, min(100.0, float(used) / float(limit) * 100.0))


def _daily_usage_summary(usage: dict | None,
                         limits: dict | None) -> dict:
    usage = usage if isinstance(usage, dict) else {}
    limits = limits if isinstance(limits, dict) else {}
    ratios = []
    for key in ("missions", "tokens", "paid_cost"):
        ratio = _usage_ratio(usage.get(key), limits.get(key))
        if ratio is not None:
            ratios.append(ratio)
    percent = max(ratios) if ratios else 0.0
    if percent >= 100.0:
        level = "over"
    elif percent >= 80.0:
        level = "warn"
    else:
        level = "normal"
    return {
        "percent": round(percent, 1),
        "level": level,
        "usage": {
            "missions": usage.get("missions") or 0,
            "tokens": usage.get("tokens") or 0,
            "paid_cost": usage.get("paid_cost") or 0,
        },
        "limits": {
            "missions": limits.get("missions"),
            "tokens": limits.get("tokens"),
            "paid_cost": limits.get("paid_cost"),
        },
    }


def _usage_from_state(state: dict, *, today: str | None = None) -> dict:
    today = today or datetime.datetime.now(
        datetime.timezone.utc).date().isoformat()
    todays = [e for e in (state.get("evaluations") or [])
              if isinstance(e, dict)
              and str(e.get("finished_at") or e.get("dispatched_at") or "")
              .startswith(today)]
    return {
        "date": today,
        "missions": len({e.get("mission_id") for e in todays}),
        "tokens": sum(_token_count(e) for e in todays),
        "paid_cost": sum(float(e.get("cost") or 0) for e in todays
                         if e.get("cost_category") not in (None, "free")),
    }


def config_status(state_dir: Path | None = None, *,
                  snap: dict | None = None) -> dict:
    """Estado efetivo de configuração para badges e avisos do painel."""
    if snap is not None and isinstance(snap.get("config_status"), dict) \
            and state_dir is None:
        return snap["config_status"]
    root = Path(state_dir) if state_dir is not None else None
    auto = snap.get("auto_config") if isinstance(snap, dict) else None
    coord = snap.get("coordinator_config") if isinstance(snap, dict) else None
    usage = snap.get("usage") if isinstance(snap, dict) else None
    paused = snap.get("paused") if isinstance(snap, dict) else None
    config_error = None
    if root is not None:
        if usage is None:
            state_data = _read_json(
                root / "dispatcher" / "state.json") or {}
            if isinstance(state_data, dict):
                usage = _usage_from_state(state_data)
        auto_path = root / "dispatcher" / "auto.json"
        if auto_path.exists():
            loaded = _read_json(auto_path)
            if isinstance(loaded, dict):
                auto = loaded
            else:
                auto = {}
                config_error = "auto.json inválido; nada despachado"
        elif auto is None:
            auto = {}
        if coord is None:
            loaded_coord = _read_json(
                root / "dispatcher" / "coordinator.json")
            coord = loaded_coord if isinstance(loaded_coord, dict) else {}
        if paused is None:
            paused = ((root / "PAUSED").exists()
                      or (root / "dispatcher" / "PAUSED").exists())
        dev_window = _dev_window_marker(root)
    else:
        if auto is None:
            auto = {}
        if coord is None:
            coord = {}
        if paused is None:
            paused = False
        dev_window = (snap.get("dev_window")
                      if isinstance(snap, dict)
                      and isinstance(snap.get("dev_window"), dict)
                      else {"active": False, "marker": None,
                            "until": None, "expired": False})
    auto = auto if isinstance(auto, dict) else {}
    coord = coord if isinstance(coord, dict) else {}
    usage = usage if isinstance(usage, dict) else {}
    mentor_enabled = auto.get("mentor_enabled", False) is True
    mentor_messages = auto.get("mentor_max_messages_per_day",
                               DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY)
    if isinstance(mentor_messages, bool) or \
            not isinstance(mentor_messages, int) or mentor_messages < 0:
        mentor_messages = DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY
    mentor_tokens = auto.get("mentor_max_tokens_per_day",
                             DEFAULT_MENTOR_MAX_TOKENS_PER_DAY)
    if isinstance(mentor_tokens, bool) or \
            not isinstance(mentor_tokens, int) or mentor_tokens < 0:
        mentor_tokens = DEFAULT_MENTOR_MAX_TOKENS_PER_DAY
    mentor_timeout = auto.get("mentor_timeout_seconds",
                              DEFAULT_MENTOR_TIMEOUT_SECONDS)
    if isinstance(mentor_timeout, bool) or \
            not isinstance(mentor_timeout, int) or mentor_timeout < 1:
        mentor_timeout = DEFAULT_MENTOR_TIMEOUT_SECONDS
    mentor_model_ref = auto.get("mentor_model_ref")
    if not isinstance(mentor_model_ref, str) or \
            not mentor_model_ref.strip():
        mentor_model_ref = DEFAULT_MENTOR_MODEL_REF
    default_model_ref = auto.get("default_model_ref")
    if not isinstance(default_model_ref, str) or not default_model_ref.strip():
        default_model_ref = None
    rotation_active = not bool(default_model_ref)
    rotation_warning = None
    if default_model_ref:
        rotation_warning = (
            f"default_model_ref={default_model_ref} ativo: a rotação "
            "ponderada AUTO-9 fica desligada; use o automático para "
            "voltar à rotação")
    auto_answer = auto.get("coordinator_auto_answer", False) is True
    max_auto = auto.get("max_auto_answers_per_cycle", 1)
    if isinstance(max_auto, bool) or not isinstance(max_auto, int):
        max_auto = 1
    timeout = auto.get("question_timeout_seconds", 900)
    if isinstance(timeout, bool) or not isinstance(timeout, int):
        timeout = 900
    limits = {
        "missions": auto.get("max_missions_per_day"),
        "tokens": auto.get("max_tokens_per_day"),
        "paid_cost": auto.get("max_paid_cost_per_day"),
    }
    usage_clean = {
        "missions": usage.get("missions") or 0,
        "tokens": usage.get("tokens") or 0,
        "paid_cost": usage.get("paid_cost") or 0,
    }
    remaining = {
        "missions": _remaining(limits["missions"],
                               usage_clean["missions"]),
        "tokens": _remaining(limits["tokens"], usage_clean["tokens"]),
        "paid_cost": _remaining(limits["paid_cost"],
                                usage_clean["paid_cost"]),
    }
    warnings = []
    if rotation_warning:
        warnings.append(rotation_warning)
    if dev_window.get("active"):
        until = dev_window.get("until") or "?"
        warnings.append(f"DEV-WINDOW ativa até {until}")
    if auto_answer:
        warnings.append("coordinator_auto_answer=true (AUTO-12 ligado)")
    if paused:
        warnings.append("PAUSED presente: fila pausada")
    if config_error:
        warnings.append(config_error)
    return {
        "rotation_active": rotation_active,
        "default_model_ref": default_model_ref,
        "rotation_warning": rotation_warning,
        "dev_window": dev_window,
        "coordinator_auto_answer": auto_answer,
        "max_auto_answers_per_cycle": max_auto,
        "question_timeout_seconds": timeout,
        "paused": bool(paused),
        "budget": {
            "usage": usage_clean,
            "limits": limits,
            "remaining": remaining,
        },
        "daily_usage": _daily_usage_summary(usage_clean, limits),
        "mentor": {
            "enabled": mentor_enabled,
            "max_messages_per_day": mentor_messages,
            "max_tokens_per_day": mentor_tokens,
            "timeout_seconds": mentor_timeout,
            "model_ref": mentor_model_ref,
        },
        "config_error": config_error,
        "warnings": warnings,
    }


def _norm_text(value) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in decomposed
                   if not unicodedata.combining(ch)).lower()


def _dirty_worktrees_for_decisions(state_dir: Path | None,
                                   snap: dict | None) -> list[dict]:
    if state_dir is None:
        return []
    try:
        import coord_ops
        return coord_ops.dirty_worktrees(Path(state_dir))
    except Exception:
        return []


def _mentor_intents_for_project(state_dir: Path | str | None,
                                project_id: str = "") -> list[dict]:
    """Intenções pendentes do mentor em <state>/mentor/intents (só leitura)."""
    if not state_dir:
        return []
    try:
        import coord_mentor
        rows = coord_mentor.read_intents(Path(state_dir),
                                         project_id or None,
                                         status="pending")
    except Exception:
        return []
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if project_id and row.get("project_id") and \
                str(row.get("project_id")) != str(project_id):
            continue
        out.append(row)
    return out


def _decision_is_attention(decision: dict) -> bool:
    if not isinstance(decision, dict):
        return False
    severity = str(decision.get("severity") or "warn").lower()
    if severity == "info":
        return False
    return True


def _decision_attention_count(decisions: list[dict] | None) -> int:
    return sum(1 for item in (decisions or [])
               if _decision_is_attention(item))


def _severity_badge_class(severity: object) -> str:
    value = str(severity or "warn").lower()
    if value == "info":
        return "info"
    if value == "danger":
        return "danger"
    return "warn"


def _decisions_from_snap(snap: dict, *, allowed: bool = True,
                         config: dict | None = None,
                         dirty: list[dict] | None = None,
                         project_id: str = "",
                         intents: list[dict] | None = None) -> list[dict]:
    base = {"project_id": project_id} if project_id else {}
    decisions: list[dict] = []
    # 1) propostas aguardando aprovação
    for proposal in snap.get("pending_proposals") or []:
        data = proposal.get("data") or {}
        mission = data.get("mission") or {}
        coordinator = data.get("coordinator") or {}
        filename = str(proposal.get("file") or "")
        mission_id = str(mission.get("mission_id")
                         or coordinator.get("source_mission_id")
                         or filename)
        item_id = str(coordinator.get("item_id")
                      or mission.get("item_id") or "")
        stage = str(coordinator.get("stage")
                    or mission.get("task_type") or "")
        title_bits = [part for part in (item_id, stage) if part]
        title = " · ".join(title_bits) or "Proposta aguardando aprovação"
        summary = _shorten(
            mission.get("instructions") or mission.get("scope") or "", 160)
        decisions.append({
            **base,
            "id": f"proposal:{filename}",
            "kind": "proposal",
            "kind_label": "Proposta",
            "severity": "warn",
            "title": title,
            "summary": summary,
            "mission_id": mission_id,
            "age_seconds": _age_seconds(proposal.get("mtime")),
            "actions": ["approve"] if allowed else [],
            "action": "approve" if allowed else None,
            "target": {"file": filename, "mission_id": mission_id,
                       "item_id": item_id, "stage": stage},
        })
    # 1b) intenções do mentor aguardando encaminhamento explícito
    intent_rows = intents if intents is not None else \
        (snap.get("mentor_intents") or [])
    for intent in intent_rows:
        if not isinstance(intent, dict):
            continue
        if str(intent.get("status") or "pending") != "pending":
            continue
        intent_id = str(intent.get("intent_id") or intent.get("id") or "")
        filename = str(intent.get("file") or "")
        if not intent_id and filename:
            intent_id = Path(filename).stem
        if not intent_id:
            continue
        text = _shorten(
            intent.get("text") or intent.get("intent") or
            intent.get("summary") or intent.get("question") or "", 200)
        mission = intent.get("mission") if isinstance(
            intent.get("mission"), dict) else {}
        proposal_file = str(intent.get("proposal_file") or
                            intent.get("proposal") or "")
        item_id = str(intent.get("item_id") or intent.get("item") or "")
        mission_id = str(mission.get("mission_id")
                         or intent.get("mission_id") or "")
        target_bits = []
        if mission_id:
            target_bits.append(f"missão {mission_id}")
        if item_id:
            target_bits.append(f"item {item_id}")
        if proposal_file:
            target_bits.append(f"proposta {Path(proposal_file).name}")
        target_text = "; ".join(target_bits)
        summary = text or "Intenção do mentor sem texto."
        if target_text:
            summary += f" · alvo: {target_text}"
        summary += " · aguarda encaminhamento explícito; nada foi enviado."
        decisions.append({
            **base,
            "id": f"mentor_intent:{intent_id}",
            "kind": "mentor_intent",
            "kind_label": "Intenção do mentor",
            "severity": "warn",
            "title": _shorten(f"Encaminhar ao coordenador? {text}", 120),
            "summary": _shorten(summary, 220),
            "mission_id": mission_id,
            "age_seconds": _age_seconds(intent.get("created_at")),
            "actions": ["forward"] if allowed else [],
            "action": "forward" if allowed else None,
            "target": {
                "intent_id": intent_id,
                "file": filename,
                "mission_id": mission_id,
                "item_id": item_id,
                "proposal_file": proposal_file,
            },
        })
    # 2) perguntas pendentes (question_policy != forbid)
    forbid_ids = {
        str(m.get("mission_id")) for m in (snap.get("missions") or [])
        if isinstance(m, dict) and m.get("question_policy") == "forbid"}
    for question in snap.get("pending_questions") or []:
        if not isinstance(question, dict):
            continue
        mid = str(question.get("mission_id") or "")
        if mid in forbid_ids:
            continue
        session_id = str(question.get("session_id") or "")
        form_id = str(question.get("form_id") or "")
        title = str(question.get("title") or "Pergunta do agente")
        summary = str(question.get("description") or title)
        decisions.append({
            **base,
            "id": f"question:{session_id}:{form_id}",
            "kind": "question",
            "kind_label": "Pergunta do agente",
            "severity": "warn",
            "title": _shorten(title, 100),
            "summary": _shorten(summary, 180),
            "mission_id": mid,
            "age_seconds": question.get("age_seconds"),
            "actions": (["reply_question", "interrupt_question"]
                        if allowed else []),
            "action": "reply_question" if allowed else None,
            "target": {
                "mission_id": mid,
                "session_id": session_id,
                "form_id": form_id,
                "fields": question.get("fields") or [],
            },
            "question": question,
        })
    # 3) merges pendentes (escalação com PR aberta/CI verde filtrada)
    for escalation in snap.get("escalations") or []:
        data = escalation.get("data") or {}
        pr_url = str(data.get("pr_url") or "")
        if not pr_url:
            continue
        reason = str(data.get("reason") or "")
        filename = str(escalation.get("file") or "")
        decisions.append({
            **base,
            "id": f"merge_pr:{pr_url}",
            "kind": "merge_pr",
            "kind_label": "PR pronto para merge",
            "severity": "warn",
            "title": _shorten(reason, 80) or "PR aguardando merge",
            "summary": _shorten(reason, 180),
            "mission_id": "",
            "age_seconds": _age_seconds(escalation.get("mtime")),
            "actions": ["merge"] if allowed else [],
            "action": "merge" if allowed else None,
            "target": {"pr_url": pr_url, "file": filename,
                       "reason": reason},
        })
    # 3b) UNKNOWN/RESULT_NOT_OBSERVED sem sinal há mais do limiar
    for mission in snap.get("missions") or []:
        if not isinstance(mission, dict) or not mission.get("stale_unknown"):
            continue
        mid = str(mission.get("mission_id") or "")
        secs = int(mission.get("stale_seconds") or 0)
        age_txt = _stale_age_text(secs)
        decisions.append({
            **base,
            "id": f"stale_unknown:{mid}",
            "kind": "stale_unknown",
            "kind_label": "UNKNOWN sem sinal",
            "severity": "warn",
            "title": f"sem sinal há {age_txt} — requer reconciliação",
            "summary": (
                f"Missão {mid} em {mission.get('state')} segue em "
                f"ACTIVE_STATES (WIP ocupado). Expiração segura só após "
                "reconciliação somente leitura e worktree limpa; sem "
                "reenvio e sem descarte."),
            "mission_id": mid,
            "agent": mission.get("agent"),
            "age_seconds": secs,
            "stale_unknown": True,
            "stale_seconds": secs,
            "actions": ["expire_unknown"] if allowed else [],
            "action": "expire_unknown" if allowed else None,
            "target": {
                "mission_id": mid,
                "agent": mission.get("agent"),
                "stale_seconds": secs,
                "reconcile_command": (
                    "python3 .opencode/scripts/coord_ops.py "
                    "expire-unknown --mission " + mid +
                    " --apply --authorized-by painel"),
            },
        })
    # 4) worktrees sujas sem missão ativa
    for item in dirty or []:
        if not isinstance(item, dict):
            continue
        if item.get("active"):
            continue
        seat = str(item.get("seat") or Path(
            str(item.get("path") or "")).name)
        dirty_files = item.get("dirty_files") or []
        decisions.append({
            **base,
            "id": f"dirty_worktree:{seat}",
            "kind": "dirty_worktree",
            "kind_label": "Worktree suja",
            "severity": "warn",
            "title": f"Worktree suja · {seat}",
            "summary": _shorten(
                f"{_pt_plural(len(dirty_files), 'arquivo', 'arquivos')}: " + ", ".join(
                    str(name) for name in dirty_files[:5])
                + ("…" if len(dirty_files) > 5 else ""), 180),
            "mission_id": "",
            "age_seconds": None,
            "actions": ["reconcile"] if allowed else [],
            "action": "reconcile" if allowed else None,
            "target": {
                "seat": seat,
                "path": item.get("path"),
                "dirty_files": dirty_files,
                "dirty_count": item.get("dirty_count",
                                        len(dirty_files)),
                "reconcile_command": (
                    f"python3 .opencode/scripts/coord_ops.py reconcile "
                    f"--worktree {item.get('path')} --against origin/main"),
            },
        })
    # 5) avisos de configuração efetiva
    cfg = config if isinstance(config, dict) else {}
    dev_window = cfg.get("dev_window") if isinstance(
        cfg.get("dev_window"), dict) else {}
    if dev_window.get("active"):
        until = str(dev_window.get("until") or "?")
        decisions.append({
            **base,
            "id": "config:dev_window",
            "kind": "config_alert",
            "config_key": "dev_window",
            "kind_label": "Configuração",
            "severity": "warn",
            "title": "DEV-WINDOW ativa",
            "summary": f"Limites ampliados até {until}; restaurar ao "
                       "encerrar a janela.",
            "mission_id": "",
            "age_seconds": None,
            "actions": [],
            "action": None,
            "target": dev_window,
        })
    if cfg.get("default_model_ref"):
        ref = str(cfg["default_model_ref"])
        decisions.append({
            **base,
            "id": "config:default_model_ref",
            "kind": "config_alert",
            "config_key": "default_model_ref",
            "kind_label": "Aviso informativo",
            "severity": "info",
            "title": "Modelo padrão fixo (informativo)",
            "summary": f"default_model_ref={ref}; rotação AUTO-9 "
                       "desligada — aviso informativo, não bloqueia.",
            "mission_id": "",
            "age_seconds": None,
            "actions": [],
            "action": None,
            "target": {"default_model_ref": ref},
        })
    if cfg.get("paused"):
        decisions.append({
            **base,
            "id": "config:paused",
            "kind": "config_alert",
            "config_key": "paused",
            "kind_label": "Configuração",
            "severity": "danger",
            "title": "Fila pausada",
            "summary": "PAUSED presente — nenhuma missão nova inicia "
                       "até retomar.",
            "mission_id": "",
            "age_seconds": None,
            "actions": ["resume"] if allowed else [],
            "action": "resume" if allowed else None,
            "target": {},
        })
    if cfg.get("coordinator_auto_answer"):
        max_auto = cfg.get("max_auto_answers_per_cycle", 1)
        decisions.append({
            **base,
            "id": "config:coordinator_auto_answer",
            "kind": "config_alert",
            "config_key": "coordinator_auto_answer",
            "kind_label": "Configuração",
            "severity": "warn",
            "title": "AUTO-12 ligado",
            "summary": f"coordinator_auto_answer=true "
                       f"(max_auto_answers_per_cycle={max_auto}); "
                       "monitore approvals.jsonl.",
            "mission_id": "",
            "age_seconds": None,
            "actions": [],
            "action": None,
            "target": {"max_auto_answers_per_cycle": max_auto},
        })
    if cfg.get("config_error"):
        decisions.append({
            **base,
            "id": "config:auto_config_error",
            "kind": "config_alert",
            "config_key": "config_error",
            "kind_label": "Configuração",
            "severity": "danger",
            "title": "Configuração inválida",
            "summary": str(cfg["config_error"]),
            "mission_id": "",
            "age_seconds": None,
            "actions": [],
            "action": None,
            "target": {},
        })
    return decisions


def pending_decisions(state_dir: Path = STATE_DIR, *,
                      snap: dict | None = None, allowed: bool = True,
                      repo_slug: str = "",
                      project_id: str = "") -> list[dict]:
    """Decisões pendentes agregadas com chave estável e ação por cartão."""
    root = Path(state_dir)
    if snap is None:
        snap = snapshot(root, repo_slug=repo_slug,
                        allowed_actions=allowed,
                        project_id=project_id)
        if isinstance(snap.get("pending_decisions"), list):
            return snap["pending_decisions"]
    cfg = snap.get("config_status")
    if not isinstance(cfg, dict):
        cfg = config_status(root, snap=snap)
    dirty = _dirty_worktrees_for_decisions(root, snap)
    intents = snap.get("mentor_intents")
    if not isinstance(intents, list):
        intents = _mentor_intents_for_project(root, project_id)
    return _decisions_from_snap(
        snap, allowed=allowed, config=cfg, dirty=dirty,
        project_id=project_id, intents=intents)




def _collect_results(results_dir: Path, *, limit: int = 20) -> list[dict]:
    rows = []
    if not results_dir.is_dir():
        return rows
    paths = sorted(results_dir.glob("*.md"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths[:max(0, limit)]:
        head = ""
        mission_id = path.stem
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("RESULTADO"):
                    head = line.strip()
                    m = re.search(r"RESULTADO\s+([A-Za-z0-9._:-]+)", head)
                    if m:
                        mission_id = m.group(1)
                    break
        except Exception:
            pass
        try:
            mtime = datetime.datetime.fromtimestamp(path.stat().st_mtime, tz=datetime.timezone.utc).isoformat(timespec='seconds')
        except Exception:
            mtime = None
        rows.append({"file": path.name, "mission_id": mission_id,
                     "verdict_line": head, "when": mtime})
    return rows
def snapshot(state_dir: Path = STATE_DIR,
             repo_slug: str = DEFAULT_GITHUB_REPO, *,
             allowed_actions: bool = True,
             project_id: str = "") -> dict:
    state_dir = Path(state_dir)
    dispatcher = state_dir / "dispatcher"
    state = _read_json(dispatcher / "state.json") or {}
    missions = _collect_missions(state)
    queue = _list_json(state_dir / "queue")
    proposals = _list_json(state_dir / "proposals")
    escalations = _pending_escalations(
        _list_json(state_dir / "escalations"), repo_slug=repo_slug)
    results = _collect_results(state_dir / "results", limit=20)
    usage = _usage_from_state(state)
    known = {m["mission_id"] for m in missions}
    queued_ids = {((q["data"] or {}).get("mission_id")) for q in queue}
    pending_queue = [q for q in queue
                     if (q["data"] or {}).get("mission_id") not in known]
    pending_proposals = []
    seen_missions = set()
    for proposal in sorted(proposals, key=lambda p: p.get("mtime", 0),
                           reverse=True):
        data = proposal["data"] or {}
        mission = data.get("mission") or {}
        mission_id = mission.get("mission_id")
        if data.get("action") == "propose" and mission_id \
                and mission_id not in known and mission_id not in queued_ids \
                and mission_id not in seen_missions:
            seen_missions.add(mission_id)
            pending_proposals.append(proposal)
    questions = pending_questions(state_dir)
    forbid_ids = {
        str(mid) for mid, record in (state.get("missions") or {}).items()
        if isinstance(record, dict)
        and record.get("question_policy") == "forbid"}
    if forbid_ids:
        questions = [item for item in questions
                     if isinstance(item, dict)
                     and item.get("mission_id") not in forbid_ids]
    base = {
        "paused": (state_dir / "PAUSED").exists()
        or (dispatcher / "PAUSED").exists(),
        "usage": usage,
        "model_limits": state.get("model_limits") or {},
        "pending_queue": pending_queue,
        "pending_proposals": pending_proposals,
        "auto_config": _read_json(dispatcher / "auto.json"),
        "coordinator_config": _read_json(dispatcher / "coordinator.json"),
        "pr_config": _read_json(dispatcher / "pr.json"),
        "queue": queue,
        "missions": missions,
        "proposals": proposals,
        "escalations": escalations,
        "pending_questions": questions,
        "mentor_intents": _mentor_intents_for_project(state_dir,
                                                      project_id),
        "open_prs": _open_prs(repo_slug),
        "results": results,
    }
    base["config_status"] = config_status(state_dir, snap=base)
    base["pending_decisions"] = pending_decisions(
        state_dir, snap=base, allowed=allowed_actions,
        repo_slug=repo_slug, project_id=project_id)
    return base


def _pt_plural(n: int, one: str, many: str) -> str:
    n = int(n or 0)
    return f"{n} {one if n == 1 else many}"


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


_STATE_LABELS = {
    "DISPATCHING": "Iniciando",
    "RUNNING": "Executando",
    "COMPLETED": "Concluída",
    "MODEL_LIMITED": "Limite do modelo",
    "BLOCKED_LIMIT": "Limite do modelo (bloqueada)",
    "CLOSED_UNKNOWN": "Fechada sem resultado",
    "DISCARDED": "Descartada",
    "FAILED": "Falhou",
    "QUEUED": "Na fila",
    "UNKNOWN": "Indeterminada",
    "RESULT_NOT_OBSERVED": "Resultado não observado",
}

_ACTIVE_STATES = ("DISPATCHING", "RUNNING", "UNKNOWN", "RESULT_NOT_OBSERVED")
_LIMITED_STATES = ("MODEL_LIMITED", "BLOCKED_LIMIT")
_DISCARDABLE_STATES = ("MODEL_LIMITED", "BLOCKED_LIMIT", "BLOCKED", "FAILED")


def _state_label(state) -> str:
    raw = str(state or "")
    return _STATE_LABELS.get(raw, raw.replace("_", " ").title() if raw else "—")


def _fmt_int_br(value) -> str:
    try:
        number = int(round(float(value or 0)))
    except (TypeError, ValueError):
        number = 0
    return f"{number:,}".replace(",", ".")


def _compact_tokens(value) -> str:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        number = 0.0
    if number >= 1_000_000:
        text = f"{number / 1_000_000:.2f}".replace(".", ",").rstrip("0").rstrip(",")
        return f"{text} mi"
    if number >= 1_000:
        text = f"{number / 1_000:.1f}".replace(".", ",").rstrip("0").rstrip(",")
        return f"{text} mil"
    return _fmt_int_br(number)


def _fmt_brl(value) -> str:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        number = 0.0
    return ("US$ " + f"{number:,.2f}").replace(",", "X").replace(
        ".", ",").replace("X", ".")


def _meter(label, value, limit, display, full_title=None):
    try:
        current = float(value or 0)
    except (TypeError, ValueError):
        current = 0.0
    try:
        maximum = float(limit or 0)
    except (TypeError, ValueError):
        maximum = 0.0
    percent = (current / maximum * 100.0) if maximum > 0 else 0.0
    percent_clamped = max(0.0, min(100.0, percent))
    state_class = "" if percent < 80 else ("warn" if percent < 100 else "over")
    title = f' title="{_esc(full_title)}"' if full_title else ""
    return (
        f'<div class="meter {state_class}" role="meter" '
        f'aria-label="{_esc(label)}" aria-valuemin="0" '
        f'aria-valuemax="{_esc(int(maximum))}" aria-valuenow="{_esc(int(current))}" '
        f'aria-valuetext="{_esc(display)}"{title}>'
        f'<div class="meter-head"><span>{_esc(label)}</span>'
        f'<b>{_esc(display)}</b></div>'
        f'<div class="meter-track" aria-hidden="true">'
        f'<span class="meter-fill" style="width:{percent_clamped:.1f}%"></span>'
        f'</div></div>'
    )


def _shorten(text, limit=120) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(0, limit - 1)].rstrip() + "…"


def _state_badge(state) -> str:
    raw = str(state or "")
    label = _state_label(raw)
    return (f'<span class="badge {_esc(raw.lower())}" title="{_esc(raw)}">'
            f'{_esc(label)}</span>')


def _verdict_badge(line) -> str:
    upper = str(line or "").upper()
    if "APROVADO COM RESSALVAS" in upper:
        return '<span class="badge model_limited">RESSALVAS</span>'
    if "REPROVADO" in upper:
        return '<span class="badge failed">REPROVADO</span>'
    if "APROVADO" in upper:
        return '<span class="badge completed">APROVADO</span>'
    if "BLOQUEADO" in upper:
        return '<span class="badge model_limited">BLOQUEADO</span>'
    return ""


def _agent_primary(missions, agent):
    return next((m for m in missions
                 if m.get("agent") == agent
                 and m.get("state") in _ACTIVE_STATES), None)


_LIGHTING_LEVELS = ("on", "dim", "warn", "locked", "off")
_AREA_LABELS = {
    "stations": "Estações worker",
    "decisions": "Mesa de Decisões",
    "infra": "Sala de Build/Infra",
    "archive": "Arquivo",
}
_LEGACY_AGENT_SEATS = {"A": "worker-1", "B": "worker-2", "C": "worker-3",
                       "D": "worker-4", "E": "worker-5"}


def _mission_seat_id(mission: dict) -> str:
    seat = _seat_key(mission.get("worktree"))
    if seat:
        return seat
    agent = str(mission.get("agent") or "").upper()
    return _LEGACY_AGENT_SEATS.get(agent, "worker-1")


def _derive_workers(snap: dict, project: dict | None = None) -> int:
    auto = snap.get("auto_config")
    if isinstance(auto, dict):
        value = auto.get("workers")
        if isinstance(value, int) and not isinstance(value, bool) \
                and 1 <= value <= 8:
            return value
    highest = 0
    for mission in snap.get("missions") or []:
        if not isinstance(mission, dict):
            continue
        seat = _seat_key(mission.get("worktree"))
        if seat and seat.startswith("worker-"):
            try:
                highest = max(highest, int(seat.split("-", 1)[1]))
            except ValueError:
                pass
    return max(1, min(highest, 8)) if highest else 1


def _seat_status_from_missions(seat_id: str,
                               missions: list[dict]) -> dict:
    own = [m for m in missions
           if isinstance(m, dict) and _mission_seat_id(m) == seat_id]
    active = next((m for m in own
                   if m.get("state") in _ACTIVE_STATES), None)
    if active:
        mission_id = str(active.get("mission_id") or "")
        state = str(active.get("state") or "RUNNING")
        verb = "Iniciando" if state == "DISPATCHING" else "Executando"
        if state in ("UNKNOWN", "RESULT_NOT_OBSERVED"):
            if active.get("stale_unknown"):
                secs = int(active.get("stale_seconds") or 0)
                return {
                    "state": "stale",
                    "text": (f"sem sinal há {_stale_age_text(secs)} — "
                             "requer reconciliação"),
                    "mission_id": mission_id, "mission": active,
                    "stale_unknown": True, "stale_seconds": secs,
                }
            verb = "Em andamento"
        return {"state": "dispatching" if state == "DISPATCHING" else "working",
                "text": f"{verb} {mission_id} · agente {active.get('agent') or '?'}",
                "mission_id": mission_id, "mission": active,
                "stale_unknown": False, "stale_seconds": 0}
    latest = own[0] if own else None
    if latest and latest.get("state") in _LIMITED_STATES:
        mission_id = str(latest.get("mission_id") or "")
        return {"state": "limited",
                "text": f"Limite do modelo · {mission_id}",
                "mission_id": mission_id, "mission": latest}
    return {"state": "idle", "text": "Ocioso",
            "mission_id": "", "mission": latest}


def _seat_model_label(seat: dict) -> str:
    model = seat.get("model")
    if isinstance(model, dict):
        model = model.get("ref") or model.get("model_id") or ""
    return str(model or "—")


def _timeline_entries(missions: list[dict], limit: int = 8) -> list[dict]:
    entries = []
    for mission in missions or []:
        if not isinstance(mission, dict):
            continue
        model = mission.get("model")
        if isinstance(model, dict):
            model = model.get("ref") or model.get("model_id") or ""
        result_file = mission.get("result_file")
        if result_file:
            result_file = Path(str(result_file)).name
        when = (mission.get("finished_at") or mission.get("dispatched_at")
                or mission.get("updated_at") or mission.get("when") or "")
        role = _mission_role(mission)
        entries.append({
            "mission_id": str(mission.get("mission_id") or ""),
            "state": str(mission.get("state") or ""),
            "agent": mission.get("agent"),
            "role": role["role"],
            "role_label": role["role_label"],
            "attempt": mission.get("attempt"),
            "model": str(model or ""),
            "when": str(when),
            "result_file": result_file,
        })
        if len(entries) >= limit:
            break
    return entries


def _scene_seats_from_snap(snap: dict,
                           project: dict | None = None) -> list[dict]:
    missions = snap.get("missions") or []
    workers = _derive_workers(snap, project)
    pid = (project or {}).get("id") or ""
    project_name = (project or {}).get("name") or ""
    project_monogram = (project or {}).get("monogram") or ""
    project_color = (project or {}).get("color") or "#3b82f6"
    seats = []
    for index in range(1, workers + 1):
        seat_id = f"worker-{index}"
        status = _seat_status_from_missions(seat_id, missions)
        mission = status.get("mission") or {}
        own = [m for m in missions
               if isinstance(m, dict) and _mission_seat_id(m) == seat_id]
        timeline = _timeline_entries(own)
        role = _mission_role(mission) if mission else _mission_role({})
        seats.append({
            "id": seat_id,
            "label": f"Assento {index}",
            "project_id": pid,
            "project_name": project_name,
            "project_monogram": project_monogram,
            "project_color": project_color,
            "state": status["state"],
            "text": status["text"],
            "mission_id": status.get("mission_id") or "",
            "mission_state": mission.get("state"),
            "agent": mission.get("agent"),
            "model": mission.get("model") or mission.get("model_ref"),
            "attempt": mission.get("attempt"),
            "role": role["role"],
            "role_label": role["role_label"],
            "role_source": role["role_source"],
            "elapsed_seconds": (_elapsed_seconds(mission)
                                if status["state"] in ("working", "dispatching")
                                else None),
            "live_available": bool(mission.get("session_id")),
            "result_available": bool(mission.get("result_file")),
            "dirty": False,
            "dirty_files": [],
            "inactive": False,
            "timeline": _timeline_entries(own),
            "dossier": _seat_dossier_safe(project, seat_id),
        })
    return seats


def _ops_counts_from_snap(snap: dict) -> dict:
    dirty = sum(1 for item in (snap.get("pending_decisions") or [])
                if isinstance(item, dict) and item.get("kind") == "dirty_worktree")
    return {
        "queue": len(snap.get("queue") or snap.get("pending_queue") or []),
        "proposals": len(snap.get("proposals")
                          or snap.get("pending_proposals") or []),
        "escalations": len(snap.get("escalations") or []),
        "dirty": dirty,
    }


def _lighting_levels(*, seats: list[dict], decisions_count: int,
                     config: dict | None, ops_counts: dict | None,
                     paused: bool) -> dict:
    """Luzes das quatro zonas (on|dim|warn|locked|off) e geral."""
    areas = {key: "off" for key in _AREA_LABELS}
    if paused:
        return {"overall": "off", "areas": areas}
    seat_states = {str(seat.get("state") or "idle") for seat in seats or []}
    if seat_states & {"dirty", "blocked", "error"}:
        areas["stations"] = "locked"
    elif "limited" in seat_states:
        areas["stations"] = "warn"
    elif seat_states & {"working", "dispatching"}:
        areas["stations"] = "on"
    else:
        areas["stations"] = "dim"
    areas["decisions"] = "warn" if int(decisions_count or 0) > 0 else "dim"
    cfg = config if isinstance(config, dict) else {}
    budget = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
    remaining = budget.get("remaining") if isinstance(
        budget.get("remaining"), dict) else {}
    exhausted = False
    for key in ("missions", "tokens"):
        value = remaining.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool)                 and value <= 0:
            exhausted = True
    dev_window = cfg.get("dev_window") if isinstance(
        cfg.get("dev_window"), dict) else {}
    if cfg.get("config_error") or exhausted:
        areas["infra"] = "locked"
    elif dev_window.get("active") or cfg.get("coordinator_auto_answer") \
            or cfg.get("paused"):
        areas["infra"] = "warn"
    elif cfg:
        areas["infra"] = "on"
    else:
        areas["infra"] = "dim"
    counts = ops_counts if isinstance(ops_counts, dict) else {}
    if counts.get("dirty"):
        areas["archive"] = "warn"
    elif any(isinstance(counts.get(key), (int, float))
             and counts.get(key) > 0
             for key in ("queue", "proposals", "escalations")):
        areas["archive"] = "on"
    else:
        areas["archive"] = "dim"
    values = set(areas.values())
    if "locked" in values:
        overall = "locked"
    elif "warn" in values:
        overall = "warn"
    elif "on" in values:
        overall = "on"
    else:
        overall = "dim"
    return {"overall": overall, "areas": areas}


def _scene_areas(levels: dict) -> list[dict]:
    return [{"id": key, "label": _AREA_LABELS[key],
             "lighting": levels["areas"][key]}
            for key in _AREA_LABELS]


def _build_slot_info(config: dict | None, lighting: str) -> dict:
    cfg = config if isinstance(config, dict) else {}
    budget = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
    remaining = budget.get("remaining") if isinstance(
        budget.get("remaining"), dict) else {}
    exhausted = any(
        isinstance(remaining.get(key), (int, float))
        and not isinstance(remaining.get(key), bool)
        and remaining.get(key) <= 0
        for key in ("missions", "tokens"))
    if lighting == "off" or cfg.get("paused"):
        return {"state": "off", "lighting": "off",
                "label": "luzes apagadas — fila pausada"}
    if cfg.get("config_error") or exhausted:
        return {"state": "locked", "lighting": "locked",
                "label": "bloqueado — configuração/orçamento impede build"}
    return {"state": "ready", "lighting": "on",
            "label": "disponível para missões code; docs/review sem BUILD"}


def _scene_state(state_dir: Path = STATE_DIR) -> dict:
    """Estado leve da sala do projeto para animação e luzes."""
    root = Path(state_dir)
    project = {"id": "", "name": "", "monogram": "", "color": "#3b82f6",
               "state_dir": str(root),
               "capabilities": {"automation": True, "actions": False}}
    payload = _project_scene_state(project)
    return payload


def _scene_legend_html() -> str:
    labels = {
        "on": "on · normal",
        "dim": "dim · ocioso",
        "warn": "warn · atenção",
        "locked": "locked · bloqueio",
        "off": "off · pausado",
    }
    items = "".join(
        f'<li data-lighting="{level}"><span class="light-dot" '
        f'aria-hidden="true"></span>{_esc(labels[level])}</li>'
        for level in _LIGHTING_LEVELS)
    return (f'<ul class="scene-legend" aria-label="Legenda das luzes">'
            f'{items}</ul>')


def _infra_zone_html(snap: dict, cfg: dict, lighting: str) -> str:
    budget = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
    remaining = budget.get("remaining") if isinstance(
        budget.get("remaining"), dict) else {}
    limits = budget.get("limits") if isinstance(
        budget.get("limits"), dict) else {}
    dev = cfg.get("dev_window") if isinstance(
        cfg.get("dev_window"), dict) else {}
    rotation = ("Rotação AUTO-9 ativa" if cfg.get("rotation_active")
                else f"Modelo fixo: {cfg.get('default_model_ref') or '?'} "
                     "(rotação AUTO-9 desligada · informativo)")
    dev_text = (f"DEV-WINDOW ativa até {dev.get('until') or '?'}"
                if dev.get("active") else "DEV-WINDOW inativa")
    auto12 = ("AUTO-12 ligado" if cfg.get("coordinator_auto_answer")
              else "AUTO-12 desligado")
    paused = "Fila pausada" if cfg.get("paused") else "Fila ativa"
    rem_m = remaining.get("missions")
    rem_t = remaining.get("tokens")
    budget_text = (
        f"Restam {_fmt_int_br(rem_m) if rem_m is not None else '—'} / "
        f"{_fmt_int_br(limits.get('missions')) if limits.get('missions') is not None else '—'} "
        "missões hoje · "
        f"{_compact_tokens(rem_t) if rem_t is not None else '—'} tokens")
    slot = _build_slot_info(cfg, lighting)
    return (
        '<div class="infra-zone" data-config-status>'
        f'<p class="meta" data-config-rotation>{_esc(rotation)}</p>'
        f'<p class="meta">{_esc(dev_text)} · {_esc(auto12)}</p>'
        f'<p class="meta">Timeout pergunta: '
        f'{_esc(cfg.get("question_timeout_seconds", 900))}s · '
        f'{_esc(paused)}</p>'
        f'<p class="meta">{_esc(budget_text)}</p>'
        f'<div class="build-slot" data-build-slot '
        f'data-build-gate="coord_build_gate.py" '
        f'data-state="{_esc(slot["state"])}" data-lighting="{_esc(slot["lighting"])}">'
        '<b>Espaço do build gate</b> · <span class="mono">'
        'coord_build_gate.py</span>'
        f'<p class="meta">{_esc(slot["label"])}</p></div>'
        '</div>')


def _archive_zone_html(snap: dict, ops: dict, project: dict | None) -> str:
    pid = (project or {}).get("id") or ""
    link = (f'/api/ops-status?project={pid}' if pid else '/api/ops-status')
    counts = " · ".join(
        f'{key}: {int(ops.get(key) or 0)}'
        for key in ("queue", "proposals", "escalations"))
    return (
        '<div class="archive-zone" data-ops-status>'
        f'<p class="meta">{_esc(counts)}</p>'
        f'<p class="meta">Worktrees sujas: '
        f'{_esc(int(ops.get("dirty") or 0))}</p>'
        f'<p class="meta">Higiene por <code class="mono">coord_ops.py '
        'status | archive --dry-run</code></p>'
        f'<a class="btn btn-sm btn-secondary" href="{_esc(link)}" '
        'target="_blank" rel="noopener">Ver status de operações</a></div>')


def _seat_dossier_html(seat: dict, project: dict | None = None) -> str:
    seat_id = str(seat.get("id") or "")
    label = str(seat.get("label") or seat_id)
    role_label = str(seat.get("role_label") or "Sem missão")
    dossier = seat.get("dossier")
    if not isinstance(dossier, dict):
        dossier = _seat_dossier_safe(project, seat_id)
    counts = dossier.get("counts") if isinstance(
        dossier.get("counts"), dict) else {}
    items = dossier.get("items") if isinstance(
        dossier.get("items"), list) else []
    verdicts = counts.get("verdicts") if isinstance(
        counts.get("verdicts"), dict) else {}
    verdict_text = " · ".join(
        f"{_esc(key)}: {_esc(value)}" for key, value in sorted(verdicts.items()))
    count_bits = [
        f'{_pt_plural(int(counts.get("missions") or 0), "missão", "missões")}',
        f'{_pt_plural(int(counts.get("results") or 0), "resultado", "resultados")}',
        f'{_pt_plural(int(counts.get("proposals") or 0), "proposta", "propostas")}',
        f'{_pt_plural(int(counts.get("approvals") or 0), "auditoria", "auditorias")}',
    ]
    item_html: list[str] = []
    for item in items[:8]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        role = str(item.get("role_label") or "")
        kind_label = {"mission": "Missão", "result": "Resultado",
                      "proposal": "Proposta", "approval": "Auditoria"
                      }.get(kind, kind or "Evento")
        bits = []
        if item.get("mission_id"):
            bits.append(f'<span class="mono">{_esc(item.get("mission_id"))}</span>')
        if kind == "mission":
            if item.get("state"):
                bits.append(_esc(item.get("state")))
            if item.get("verdict"):
                bits.append(f'veredito {_esc(item.get("verdict"))}')
        elif kind == "result":
            if item.get("verdict"):
                bits.append(f'veredito {_esc(item.get("verdict"))}')
            if item.get("file"):
                bits.append(f'<span class="mono">{_esc(item.get("file"))}</span>')
        elif kind == "proposal":
            if item.get("status"):
                bits.append(_esc(item.get("status")))
            if item.get("item_id"):
                bits.append(f'item {_esc(item.get("item_id"))}')
        elif kind == "approval":
            if item.get("action"):
                bits.append(_esc(item.get("action")))
            if item.get("enqueued") is False:
                bits.append("sem enfileirar")
        if item.get("date"):
            bits.append(f'<time>{_esc(_local_time(item.get("date")))}</time>')
        item_html.append(
            f'<li class="dossier-item" data-dossier-item-kind="{_esc(kind)}">'
            f'<span class="badge info">{_esc(kind_label)}</span> '
            + (f'<span class="dossier-role">{_esc(role)}</span> · '
               if role else "")
            + " · ".join(bits) + '</li>')
    if item_html:
        body = ('<ul class="dossier-items" aria-label="Memória derivada">'
                + "".join(item_html) + '</ul>')
    else:
        body = ('<p class="empty" data-dossier-empty>Sem memória derivada '
                'para este assento ainda.</p>')
    note_bits = []
    if verdict_text:
        note_bits.append(f'Vereditos: {verdict_text}')
    if dossier.get("truncated"):
        note_bits.append("limitado a 12 itens / 12 mil caracteres")
    note_html = (f'<p class="meta" data-dossier-truncated>'
                 f'{_esc(" · ".join(note_bits))}</p>'
                 if note_bits else "")
    pid = str((project or {}).get("id") or "")
    api_href = (f'/api/seat-dossier?project={urllib.parse.quote(pid)}'
                f'&seat={urllib.parse.quote(seat_id)}') if pid else ""
    link_html = (f'<a class="link-btn" href="{_esc(api_href)}" '
                 'target="_blank" rel="noopener">Abrir JSON somente leitura'
                 '</a>' if api_href else "")
    digest = str(dossier.get("digest") or "")
    return (
        f'<details class="seat-dossier" data-seat-dossier="{_esc(seat_id)}" '
        f'data-dossier-digest="{_esc(digest)}">'
        f'<summary>Dossiê de memória · {_esc(label)} · {_esc(role_label)}'
        '</summary>'
        '<p class="meta">Somente leitura e determinístico; derivado de '
        'state.json, results/ (+vereditos), proposals/ e approvals.jsonl. '
        'Não persistido, sem LLM e sem escrita.</p>'
        f'<p class="meta" data-dossier-counts>{" · ".join(count_bits)}</p>'
        f'{note_html}{body}<p class="meta">{link_html}</p></details>')


def _seat_cooldown_label(snap: dict, model_label: str) -> str:
    """Recarga/cooldown real do modelo do assento, se ativo agora."""
    limits = (snap or {}).get("model_limits")
    limits = limits if isinstance(limits, dict) else {}
    model_label = str(model_label or "")
    if not model_label:
        return ""
    info = limits.get(model_label)
    if not isinstance(info, dict):
        base = model_label.split("#", 1)[0]
        info = limits.get(base)
        if not isinstance(info, dict):
            for key, candidate in limits.items():
                if not isinstance(candidate, dict):
                    continue
                if str(key).split("#", 1)[0] == base:
                    info = candidate
                    break
    if not isinstance(info, dict):
        return ""
    raw = str(info.get("cooldown_until") or "").replace("Z", "+00:00")
    try:
        until = datetime.datetime.fromisoformat(raw)
        if until.tzinfo is None:
            until = until.replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return ""
    now = datetime.datetime.now(datetime.timezone.utc)
    if until <= now:
        return ""
    return _fmt_remaining((until - now).total_seconds())


def _coordination_explain_html(coord: dict) -> str:
    coord = coord if isinstance(coord, dict) else {}
    counts = []
    if coord.get("pending_decisions"):
        counts.append(_pt_plural(int(coord.get("pending_decisions") or 0), "decisão", "decisões"))
    if coord.get("pending_proposals"):
        counts.append(_pt_plural(int(coord.get("pending_proposals") or 0), "proposta", "propostas"))
    if coord.get("active_missions"):
        n=_pt_plural(int(coord.get("active_missions") or 0), "missão", "missões"); counts.append(f'{n} {"ativa" if int(coord.get("active_missions") or 0)==1 else "ativas"}')
    if coord.get("queued"):
        counts.append(f'{coord.get("queued")} na fila')
    lines = "".join(f'<li>{_esc(line)}</li>'
                    for line in (coord.get("explanation") or [])[:4]
                    if isinstance(line, str))
    body = f'<ul class="coord-explain-list">{lines}</ul>' if lines else ""
    return (
        '<section class="coordination-explain" data-coordination-explain '
        f'data-coordination-state="{_esc(coord.get("state") or "")}">'
        '<p class="meta"><b>Coordenação:</b> '
        f'{_esc(coord.get("state_label") or "Coordenação")} · '
        f'{_esc(" · ".join(counts) or "sem pendências")}</p>'
        f'{body}</section>')


def _agent_scene(snap: dict, project: dict | None = None, *,
                 seats: list[dict] | None = None,
                 decisions: list[dict] | None = None) -> str:
    """Sala do projeto em 4 zonas iluminadas e N bonecos worker-1..N."""
    if seats is None:
        seats = _scene_seats_from_snap(snap, project)
    allowed = True if project is None else bool(
        (project.get("capabilities") or {}).get("actions"))
    cfg = snap.get("config_status")
    if not isinstance(cfg, dict):
        cfg = config_status(None, snap=snap)
    if decisions is None:
        stored = snap.get("pending_decisions")
        if isinstance(stored, list):
            decisions = stored
        else:
            decisions = _decisions_from_snap(
                snap, allowed=allowed, config=cfg, dirty=[],
                project_id=(project or {}).get("id") or "")
    ops = _ops_counts_from_snap(snap)
    paused = bool(snap.get("paused"))
    levels = _lighting_levels(
        seats=seats, decisions_count=_decision_attention_count(decisions),
        config=cfg, ops_counts=ops, paused=paused)
    area_lighting = levels["areas"]
    overall = levels["overall"]
    coord_state = _coordination_state(
        project, snap=snap, decisions=decisions, config=cfg,
        attention_count=_decision_attention_count(decisions))
    avatars = []
    worker_tiles = []
    desks = []
    seat_positions = {}
    active_delegations = []
    for index, seat in enumerate(seats):
        state = str(seat.get("state") or "idle")
        working = state in ("working", "dispatching")
        if working:
            cls = "avatar worker-doll desk working"
        elif state == "limited":
            cls = "avatar worker-doll desk sleeping limited"
        elif state == "dirty":
            cls = "avatar worker-doll sleeping dirty"
        else:
            cls = "avatar worker-doll idle"
        if len(seats) <= 1:
            seat_x = 50.0
        else:
            seat_x = 22.0 + 56.0 * index / (len(seats) - 1)
        seat_y = 88.0
        left = f"{seat_x:.2f}%"
        top = f"{seat_y:.2f}%"
        desk_cx = seat_x / 100.0 * 760.0
        desks.append(
            f'<g data-svg-desk="{index + 1}">'
            f'<polygon points="{desk_cx - 38:.0f},266 {desk_cx - 16:.0f},254 '
            f'{desk_cx + 36:.0f},266 {desk_cx + 14:.0f},279" '
            'fill="#a9743f" stroke="#6b4527" stroke-width="1"/>'
            f'<rect x="{desk_cx - 24:.0f}" y="278" width="5" height="24" '
            'fill="#6b4527"/>'
            f'<rect x="{desk_cx + 19:.0f}" y="278" width="5" height="24" '
            'fill="#6b4527"/></g>')
        seat_id = str(seat.get("id") or f"worker-{index + 1}")
        mission_id = str(seat.get("mission_id") or "")
        model_label = _seat_model_label(seat)
        seat_cooldown = _seat_cooldown_label(snap, model_label)
        if seat.get("role") and seat.get("role_label"):
            role_key = str(seat.get("role"))
            role_label = str(seat.get("role_label"))
        else:
            role = _mission_role(seat)
            role_key = role["role"]
            role_label = role["role_label"]
        detail = f" · {mission_id}" if mission_id else ""
        bubble = (f'<span class="bubble">{_esc(mission_id)}</span>'
                  if working and mission_id else "")
        body_label = str(index + 1)
        seat_positions[seat_id] = (left, top)
        if working and mission_id:
            active_delegations.append({
                "seat_id": seat_id, "mission_id": mission_id,
                "role_label": role_label, "left": left, "top": top,
            })
        avatar_html = (
            f'<button type="button" class="{cls} hrm-doll" '
            f'data-seat="{_esc(seat_id)}" '
            f'data-model="{_esc(model_label)}" '
            f'data-state="{_esc(state)}" '
            f'data-doll="rich" data-doll-state="{_esc(state)}" '
            f'data-role="{_esc(role_key)}" '
            f'data-role-label="{_esc(role_label)}" '
            f'data-model-action="seat" '
            f'data-seat-open="{_esc(seat_id)}" '
            f'data-mission="{_esc(mission_id)}" '
            f'data-project-id="{_esc((project or {}).get("id") or "")}" '
            f'aria-label="Modelo do assento {_esc(seat_id)}" '
            f'aria-describedby="seat-role-{_esc(seat_id)}" '
            f'title="Modelo do assento {_esc(seat_id)} · papel '
            f'{_esc(role_label)}{_esc(detail)}">{bubble}'
            '<span class="head" aria-hidden="true"><span class="hair"></span>'
            '<span class="face"><span class="eyes"></span>'
            '<span class="mouth"></span></span></span>'
            f'<span class="body" style="background:'
            f'{_esc((project or {}).get("color") or "#5b7fa6")}" '
            'aria-hidden="true"><span class="collar"></span>'
            f'<span class="body-label">{_esc(body_label)}</span></span>'
            '<span class="arms" aria-hidden="true">'
            '<span class="arm left"></span><span class="arm right"></span>'
            '</span>'
            '<span class="legs" aria-hidden="true"></span>'
            f'<span class="doll-gear" data-doll-role-gear aria-hidden="true">'
            f'{_esc(_ROLE_GEARS.get(role_key, "☕"))}</span>'
            f'<span class="doll-prop" data-doll-prop aria-hidden="true">'
            f'{_esc(_doll_prop(state))}</span>'
            f'<span class="doll-role" id="seat-role-{_esc(seat_id)}" '
            f'data-role-label>{_esc(role_label)}</span></button>'
        )
        cooldown_html = ""
        if seat_cooldown:
            cooldown_html = (
                '<span class="hrm-tile-cooldown" '
                f'data-seat-cooldown="{_esc(seat_cooldown)}" '
                f'title="Recarga do modelo {_esc(model_label)} · '
                f'{_esc(seat_cooldown)}">⏳ {_esc(seat_cooldown)}</span>')
        worker_tiles.append(
            f'<article class="hrm-worker-tile hrm-iso-seat state-{_esc(state)}" '
            f'data-hrm-worker="{_esc(seat_id)}" '
            f'data-hrm-state="{_esc(state)}" '
            f'data-role="{_esc(role_key)}" '
            f'data-seat-x="{seat_x:.2f}%" data-seat-y="{seat_y:.2f}%" '
            f'data-seat-cooldown="{_esc(seat_cooldown)}" '
            f'style="--seat-x:{seat_x:.2f}%;--seat-y:{seat_y:.2f}%">'
            '<div class="hrm-tile-top">'
            f'<span class="hrm-tile-name" title="{_esc(seat.get("label") or seat_id)}">'
            f'{_esc(seat.get("label") or seat_id)}</span>'
            f'<span class="badge" title="{_esc(_SEAT_STATE_LABELS.get(state, state))}">'
            f'{_esc(_SEAT_STATE_LABELS.get(state, state))}'
            '</span></div>'
            f'<div class="hrm-tile-stage">{avatar_html}</div>'
            '<div class="hrm-tile-bottom">'
            f'<span class="seat-role" title="{_esc(role_label)}">'
            f'{_esc(role_label)}</span>'
            f'<span class="mono hrm-tile-model" title="{_esc(model_label)}">'
            f'{_esc(model_label)}</span>'
            f'{cooldown_html}'
            '</div></article>')
    status_items = []
    timeline_blocks = []
    dossier_blocks = []
    seat_detail_blocks = []
    seat_mobile_cards = []
    ops_seat_items = []
    project_id = str((project or {}).get("id") or "")
    today_data = _tasks_today_from_snap(snap, project)
    tv_data = _tasks_tv_data(seats, today_data, coord_state)
    tv_html = _tasks_tv_html(tv_data)
    timeline_data = _timeline_events_for_page(snap, project)
    timeline_count = len(timeline_data.get("events") or [])
    for seat_index, seat in enumerate(seats):
        seat_id = str(seat.get("id") or "")
        role_label = str(seat.get("role_label") or "Sem missão")
        seat_state = str(seat.get("state") or "idle")
        seat_mission = str(seat.get("mission_id") or "")
        seat_model = _seat_model_label(seat)
        seat_role_key = str(seat.get("role") or "sem_missao")
        seat_role_label = str(seat.get("role_label") or "Sem missão")
        seat_text = str(seat.get("text") or _SEAT_STATE_LABELS.get(
            seat_state, "Ocioso"))
        seat_live = (
            f'<button type="button" class="btn btn-sm btn-secondary" '
            f'data-live-mission="{_esc(seat_mission)}" '
            f'data-project-id="{_esc(project_id)}">Sessão</button>'
            if seat_mission else
            '<button type="button" class="btn btn-sm btn-secondary" disabled>'
            'Sessão</button>')
        seat_mobile_cards.append(
            f'<li class="seat-mobile-card" data-mobile-seat="{_esc(seat_id)}" '
            f'data-mobile-state="{_esc(seat_state)}" '
            f'data-mobile-role-key="{_esc(seat_role_key)}">'
            f'<span class="seat-mobile-doll" data-mobile-doll="{_esc(seat_state)}" '
            'aria-hidden="true">'
            '<span class="sm-head"><span class="sm-face"></span></span>'
            f'<span class="sm-body"><span class="sm-label">{seat_index + 1}</span></span>'
            f'<span class="sm-gear">{_esc(_ROLE_GEARS.get(seat_role_key, "☕"))}</span>'
            f'<span class="sm-prop">{_esc(_doll_prop(seat_state))}</span></span>'
            '<div class="seat-mobile-main">'
            f'<h4 class="seat-mobile-title">{_esc(seat.get("label") or seat_id)} '
            f'<span class="mono">{_esc(seat_id)}</span></h4>'
            f'<p class="seat-mobile-meta"><span class="seat-role" '
            f'data-mobile-role="{_esc(seat_id)}">{_esc(role_label)}</span> '
            f'<span class="badge">{_esc(seat_text)}</span></p>'
            f'<p class="seat-mobile-meta">Modelo: <span class="mono" '
            f'data-mobile-model="{_esc(seat_id)}">{_esc(seat_model)}</span></p>'
            '<div class="seat-mobile-actions">'
            f'<button type="button" class="btn btn-sm btn-secondary" '
            f'data-model-action="seat" data-seat="{_esc(seat_id)}" '
            f'data-mission="{_esc(seat_mission)}" '
            f'data-project-id="{_esc(project_id)}">Modelo</button>'
            f'{seat_live}'
            f'<button type="button" class="btn btn-sm btn-secondary" '
            f'data-seat-open="{_esc(seat_id)}">Dossiê</button>'
            '</div></div></li>')
        ops_seat_items.append(
            f'<li><button type="button" class="seat-row-btn" '
            f'data-seat-open="{_esc(seat_id)}">'
            f'<span class="status-dot {_esc(seat_state)}" aria-hidden="true">'
            '</span>'
            f'<b>{_esc(seat.get("label") or seat_id)}</b>'
            f'<span class="mono">{_esc(seat_id)}</span>'
            f'<span class="seat-role">{_esc(seat_role_label)}</span>'
            f'<span>{_esc(seat_text)}</span></button></li>')
        status_items.append(
            f'<li data-seat-row="{_esc(seat_id)}">'
            f'<button type="button" class="seat-row-btn" '
            f'data-seat-select="{_esc(seat_id)}" aria-pressed="false" '
            f'aria-label="Ver assento {_esc(seat_id)}">'
            f'<span class="status-dot {_esc(seat.get("state"))}" '
            f'data-seat-dot="{_esc(seat_id)}" aria-hidden="true"></span>'
            f'<b>{_esc(seat.get("label") or seat_id)}</b>'
            f'<span class="mono">{_esc(seat_id)}</span>'
            f'<span class="seat-role" data-seat-role="{_esc(seat_id)}">'
            f'{_esc(role_label)}</span>'
            f'<span data-seat-status="{_esc(seat_id)}">'
            f'{_esc(seat.get("text") or _SEAT_STATE_LABELS.get(str(seat.get("state")), "Ocioso"))}'
            '</span></button></li>')
        dossier_blocks.append(_seat_dossier_html(seat, project))
        entries = seat.get("timeline")
        if not isinstance(entries, list):
            entries = _timeline_entries(
                [m for m in (snap.get("missions") or [])
                 if isinstance(m, dict) and _mission_seat_id(m) == seat_id])
        if entries:
            rows_html = []
            for entry in entries:
                result_btn = ""
                if entry.get("result_file"):
                    result_btn = (
                        ' <button type="button" class="link-btn" '
                        f'data-result-file="{_esc(entry["result_file"])}"'
                        + (f' data-result-project="{_esc(project_id)}"'
                           if project_id else '')
                        + '>resultado</button>')
                meta = []
                if entry.get("agent"):
                    meta.append(f'agente {_esc(entry["agent"])}')
                if entry.get("role_label"):
                    meta.append(f'papel {_esc(entry["role_label"])}')
                if entry.get("attempt") is not None:
                    meta.append(f'tentativa {_esc(entry["attempt"])}')
                if entry.get("model"):
                    meta.append(f'<span class="mono">{_esc(entry["model"])}</span>')
                rows_html.append(
                    '<li data-timeline-event>'
                    f'<time datetime="{_esc(entry.get("when"))}">'
                    f'{_esc(_local_time(entry.get("when")))}</time>'
                    f' <span class="badge">{_esc(_state_label(entry.get("state")))}</span>'
                    f' <span class="mono">{_esc(entry.get("mission_id"))}</span>'
                    + (" · " + " · ".join(meta) if meta else "")
                    + result_btn + '</li>')
            timeline_body = (
                f'<ol class="timeline-list">{"".join(rows_html)}</ol>')
        else:
            timeline_body = '<p class="empty">Sem eventos recentes.</p>'
        timeline_blocks.append(
            f'<details class="seat-timeline" '
            f'data-seat-timeline="{_esc(seat_id)}">'
            f'<summary>Linha do tempo · {_esc(seat.get("label") or seat_id)}'
            '</summary>' + timeline_body + '</details>')
        mission_id = str(seat.get("mission_id") or "")
        live_button = (
            f'<button type="button" class="btn btn-sm btn-secondary" '
            f'data-live-mission="{_esc(mission_id)}" '
            f'data-project-id="{_esc(project_id)}">Sessão ao vivo</button>'
            if mission_id else "")
        seat_detail_blocks.append(
            f'<section class="seat-detail" '
            f'data-seat-detail="{_esc(seat_id)}" hidden>'
            f'<h4 class="seat-detail-title">'
            f'{_esc(seat.get("label") or seat_id)} · '
            f'<span class="mono">{_esc(seat_id)}</span> · '
            f'{_esc(role_label)}</h4>'
            '<div class="seat-detail-actions">'
            f'<button type="button" class="btn btn-sm btn-secondary" '
            f'data-model-action="seat" data-seat="{_esc(seat_id)}" '
            f'data-mission="{_esc(mission_id)}" '
            f'data-project-id="{_esc(project_id)}">Modelo do assento</button>'
            f'{live_button}</div>'
            f'{timeline_blocks[-1]}{dossier_blocks[-1]}'
            '</section>')
    usage = snap.get("usage") or {}
    tokens = usage.get("tokens") or 0
    palco_tags_html = (
        f'<span class="hrm-palco-tag palco-board" title="Propostas aguardando">'
        f'📌 {len(snap.get("pending_proposals") or [])} prop</span>'
        f'<span class="hrm-palco-tag palco-door" title="Escalações pendentes">'
        f'🚪 {len(snap.get("escalations") or [])} escal</span>'
        f'<span class="hrm-palco-tag palco-jar" '
        f'title="Uso de hoje: {_fmt_int_br(tokens)} tokens">'
        f'🫙 {_fmt_int_br(usage.get("missions") or 0)} miss · '
        f'{_compact_tokens(tokens)} tok</span>')
    project_name = (project or {}).get("name") or (snap.get("project_name") or "")
    subtitle = f' · {_esc(project_name)}' if project_name else ""
    decisions_html = _decisions_block(snap, decisions, allowed=allowed)
    attention_count = _decision_attention_count(decisions)
    info_count = len(decisions) - attention_count
    mentor_result = _mentor_result_summary(snap, project)
    mentor_html = _mentor_html(
        snap, project, result=mentor_result, decisions=decisions,
        config=cfg, ops_counts=ops)
    if attention_count:
        decision_pill = (
            f'<span class="pill warn">{attention_count}</span>')
    elif info_count:
        decision_pill = f'<span class="pill info">{info_count}</span>'
    else:
        decision_pill = '<span class="pill ok">0</span>'
    zone_pill = ("Fila pausada" if paused else "Fila ativa")
    archive_count = (int(ops.get("queue") or 0)
                     + int(ops.get("proposals") or 0)
                     + int(ops.get("escalations") or 0)
                     + int(ops.get("dirty") or 0))
    coord_short = str(coord_state.get("state_short")
                      or coord_state.get("state_label")
                      or "ociosa").replace("Coordenação ", "")
    coord_phrase = str(coord_state["state_label"])
    if not coord_phrase.startswith("Coordenação"):
        coord_phrase = "Coordenação — " + coord_phrase
    coord_button = (
        '<button type="button" class="coordination-doll" '
        'data-coordination-character="center" '
        'data-drawer-open="decisions" aria-controls="zone-decisions" '
        'aria-expanded="false" '
        f'data-coord-state="{_esc(coord_state["state"])}" '
        f'data-coordination-state="{_esc(coord_state["state"])}" '
        f'aria-label="{_esc(coord_phrase)}. '
        'Abrir Mesa de Decisões e explain_state" '
        f'title="{_esc(coord_phrase)} · '
        'clique abre a Mesa de Decisões e explain_state" '
        'aria-haspopup="dialog">'
        '<span class="coord-crown" aria-hidden="true">◆</span>'
        '<span class="coord-head" aria-hidden="true"></span>'
        '<span class="coord-body" aria-hidden="true">C</span>'
        '<span class="coord-plate" data-coordination-plate>'
        '<span class="coord-label">Coordenação</span>'
        '<span class="coord-sep" aria-hidden="true">·</span>'
        f'<span class="coord-state-label" data-coordination-label>'
        f'{_esc(coord_short)}</span>'
        '</span></button>')
    if active_delegations:
        defs = []
        for item in active_delegations:
            x = str(item["left"]).replace("%", "")
            y = str(item["top"]).replace("%", "")
            defs.append(
                f'<g data-delegation-arrow data-from="coordination" '
                f'data-to-seat="{_esc(item["seat_id"])}" '
                f'data-mission-id="{_esc(item["mission_id"])}">'
                f'<title>Delegação da coordenação para '
                f'{_esc(item["seat_id"])}: {_esc(item["mission_id"])} '
                f'({_esc(item["role_label"])})</title>'
                f'<line x1="50" y1="34" x2="{_esc(x)}" y2="{_esc(y)}" '
                'marker-end="url(#delegation-arrowhead)"/></g>')
        deleg_label = (
            'Delegação da coordenação para '
            + ", ".join(f'{item["seat_id"]} ({item["mission_id"]})'
                        for item in active_delegations))
        deleg_desc = (
            'Setas somente visuais, atualizadas pelo /api/scene; '
            'não clicáveis e sem ação automática.')
    else:
        defs = []
        deleg_label = "Delegação da coordenação: nenhum assento ativo"
        deleg_desc = ("Sem missão ativa para delegar; setas somente "
                      "visuais e não clicáveis.")
    delegation_svg = (
        '<svg class="delegation-arrows" id="delegation-arrows" '
        'data-delegation-arrows role="img" viewBox="0 0 100 100" '
        'preserveAspectRatio="none" '
        f'aria-label="{_esc(deleg_label)}">'
        '<title>Delegação da coordenação</title>'
        f'<desc>{_esc(deleg_desc)}</desc>'
        '<defs><marker id="delegation-arrowhead" viewBox="0 0 10 10" '
        'refX="8" refY="5" markerWidth="6" markerHeight="6" '
        'orient="auto-start-reverse">'
        '<path d="M 0 0 L 10 5 L 0 10 z"/></marker></defs>'
        + "".join(defs) + '</svg>')
    coord_explain_html = _coordination_explain_html(coord_state)
    ops_header_btn = (
        '<button type="button" class="btn btn-sm btn-secondary hud-ops-btn" '
        'data-drawer-open="ops" aria-controls="zone-ops" '
        'aria-expanded="false" aria-label="Abrir Operação">Operação</button>')
    attention_strip = _attention_strip_html(snap, project, extra_action=ops_header_btn)
    usage_bar = _daily_usage_bar_html(snap)
    tasks_board = _tasks_board_html(today_data, project)
    budget = _budget_html(snap)
    queue_block = _queue_block(snap)
    repo_path = (project or {}).get("repo_path")
    backlog = _backlog_html(Path(repo_path)) if repo_path else ""
    attention = _attention_html(snap, project, include_decisions=False)
    prs = _prs_html(snap)
    # missões/resultados pesados: lazy-load via /api/panel-fragment?name=ops
    mission_count = len(snap.get("missions") or [])
    results_count = len(snap.get("results") or [])
    today_counts = today_data.get("counts") if isinstance(
        today_data.get("counts"), dict) else {}
    today_total = int(today_counts.get("total") or 0)
    slot_runtime = _build_slot_runtime(project, snap)
    cooldown = _hrm_cooldown_summary(snap)
    energy = _hrm_energy_summary(snap, cfg)
    commands_html = _hrm_command_tiles_html(
        snap, project, seats, slot_runtime)
    meters_html = _hrm_meters_html(energy, cooldown)
    program = _hrm_program_summary(snap, project, coord_state)
    program_html = _hrm_program_html(program)
    io_html = _hrm_io_html(_hrm_io_summary(project, snap))
    working_seats = [
        seat for seat in seats
        if str(seat.get("state") or "") in ("working", "dispatching")
        and str(seat.get("mission_id") or "")]
    active_flow = len(working_seats)
    rail_active = "true" if active_flow else "false"
    if working_seats:
        active_seat = working_seats[0]
        mobile_active_id = str(active_seat.get("mission_id") or "")
        mobile_active_meta = (
            f'{active_seat.get("role_label") or "Execução"} · '
            f'{_SEAT_STATE_LABELS.get(str(active_seat.get("state")), "Executando")}'
            f' · {active_seat.get("id") or ""}')
        mobile_active_cls = "working"
    else:
        mobile_active_id = "—"
        mobile_active_meta = "Nenhuma missão ativa"
        mobile_active_cls = "idle"
    pulses_html = ("<span class=\"hrm-rail-pulse\"></span>"
                   * max(1, min(active_flow, 4)))
    return f"""
<section class="panel scene-panel project-room hrm-floor lighting-{overall}" id="house"
 data-lighting="{_esc(overall)}" data-region-inner="room"
 data-office-first="1" data-hrm-floor="1"
 data-zone-drawers="decisions,mentor,infra,archive,timeline,ops"
 aria-labelledby="scene-title">
 <div class="hrm-hud project-hud" data-hrm-hud data-project-hud
  aria-label="HUD da sala">
  <div id="attention-strip-region" data-region="attention-strip">{attention_strip}</div>
 </div>
 <section class="room-zone hrm-rails lighting-{area_lighting['stations']}"
  data-area="stations" data-hrm-rails data-lighting="{area_lighting['stations']}"
  aria-labelledby="hrm-rails-title">
  <div class="hrm-region-head"><h3 id="hrm-rails-title" title="Trilhos: assentos/operários e fluxo de missões">TRILHOS · OPERÁRIOS</h3></div>
  <div class="hrm-mobile-actions" data-mobile-actions>
   <button type="button" class="btn btn-sm btn-secondary mobile-room-toggle"
    data-mobile-room-toggle aria-expanded="false"
    aria-controls="hrm-grid-floor">Ver sala</button>
   <button type="button" class="btn btn-sm btn-secondary"
    data-drawer-open="ops" aria-controls="zone-ops"
    aria-label="Abrir Operação">Operação</button>
  </div>
  <ul class="seat-mobile-list" data-seat-mobile-list
   aria-label="Estações worker em cartões">{"".join(seat_mobile_cards)}</ul>

  <div class="hrm-floor-grid station-floor hrm-stage" id="hrm-grid-floor"
   data-hrm-grid data-hrm-palco data-rail-active="{rail_active}"
   data-rail-pulses="{active_flow}" aria-label="Palco isométrico da sala com trilhos e operários">
   <svg class="room-svg station-svg hrm-room-svg" viewBox="0 0 760 380"
    preserveAspectRatio="xMidYMid meet" role="img"
    aria-label="Sala do projeto em perspectiva isométrica">
    <title>Sala do projeto em perspectiva isométrica</title>
    <desc>Palco somente visual; estados, ações e contadores reais ficam nos bonecos e na moldura HRM.</desc>
    <polygon points="380,30 720,190 380,350 40,190" fill="#b98a5a"/>
    <polygon points="380,60 660,190 380,330 100,190" fill="#cfa06e"/>
    <polygon points="40,190 380,30 380,110 40,270" fill="#7d94ad"/>
    <polygon points="720,190 380,30 380,110 720,270" fill="#93a9c0"/>
    <g stroke="#ffffff24" stroke-width="1" opacity=".55">
     <line x1="380" y1="60" x2="100" y2="190"/>
     <line x1="380" y1="60" x2="660" y2="190"/>
     <line x1="380" y1="330" x2="100" y2="190"/>
     <line x1="380" y1="330" x2="660" y2="190"/>
     <line x1="240" y1="125" x2="520" y2="125"/>
     <line x1="240" y1="255" x2="520" y2="255"/>
     <line x1="190" y1="160" x2="570" y2="160"/>
     <line x1="190" y1="220" x2="570" y2="220"/>
    </g>
    <polygon points="380,130 444,162 380,194 316,162" fill="#1f2937" stroke="#fbbf2488" stroke-width="1"/>
    <polygon points="60,238 130,204 130,244 60,278" fill="#6b7f95" opacity=".8"/>
    <polygon points="700,238 630,204 630,244 700,278" fill="#7f94aa" opacity=".8"/>
    {''.join(desks)}
   </svg>
   <div class="hrm-palco-overlay scene-overlay">
    <div class="hrm-rail-flow" data-hrm-rail-flow
     data-rail-active="{rail_active}" aria-hidden="true">{pulses_html}</div>
    {delegation_svg}
    <div class="hrm-coordination-tile" data-hrm-coordination>
     {coord_button}
    </div>
    {''.join(worker_tiles)}
   </div>
  </div>
 </section>
 <section class="hrm-program hrm-program-bar" data-hrm-program
  aria-labelledby="hrm-program-title">
  <div class="hrm-program-bar-inner">
   <span class="hrm-program-label" id="hrm-program-title" title="Programa: etapa atual do coordenador (01..07)">PROGRAMA</span>
   {program_html}
  </div>
 </section>
 <section class="room-zone zone-drawer seat-drawer"
  id="zone-seat" data-zone-drawer="seat" role="dialog"
  aria-modal="true" aria-labelledby="area-seat-title" hidden>
  <div class="zone-head"><h3 id="area-seat-title">Assento</h3>
   <div class="zone-head-actions">
    <button type="button" class="btn-icon zone-drawer-close"
     data-drawer-close aria-label="Fechar assento">✕</button></div></div>
  <ul class="seat-status seat-switcher" id="seat-status"
   aria-label="Estado dos assentos">{"".join(status_items)}</ul>
  <div class="seat-detail-list">{"".join(seat_detail_blocks)}</div>
 </section>
 <section class="room-zone zone-drawer area-decisions lighting-{area_lighting['decisions']}"
  id="zone-decisions" data-area="decisions" data-zone-drawer="decisions"
  data-lighting="{area_lighting['decisions']}" role="dialog"
  aria-modal="true" aria-labelledby="area-decisions-title" hidden>
  <div class="zone-head"><h3 id="area-decisions-title">Mesa de Decisões</h3>
   <div class="zone-head-actions">{decision_pill}
    <button type="button" class="btn-icon zone-drawer-close"
     data-drawer-close aria-label="Fechar Mesa de Decisões">✕</button></div></div>
  {coord_explain_html}
  <details class="drawer-section" data-drawer-section="decisions" open>
   <summary class="drawer-section-summary">O que precisa de você</summary>
   <div class="drawer-section-body">{decisions_html}</div>
  </details>
 </section>
 <section class="room-zone zone-drawer area-infra lighting-{area_lighting['infra']}"
  id="zone-infra" data-area="infra" data-zone-drawer="infra"
  data-lighting="{area_lighting['infra']}" role="dialog"
  aria-modal="true" aria-labelledby="area-infra-title" hidden>
  <div class="zone-head"><h3 id="area-infra-title">Sala de Build/Infra</h3>
   <div class="zone-head-actions"><span class="pill">{_esc(area_lighting['infra'])}</span>
    <button type="button" class="btn-icon zone-drawer-close"
     data-drawer-close aria-label="Fechar Build/Infra">✕</button></div></div>
  {_infra_zone_html(snap, cfg, area_lighting['infra'])}
  <div id="config-region" data-region="config" class="infra-config"
   data-config-panel aria-label="Configuração e limites">
   <h4>Configuração</h4>
   {_config_badges_html(snap)}
  </div>
 </section>
 <section class="room-zone zone-drawer area-archive lighting-{area_lighting['archive']}"
  id="zone-archive" data-area="archive" data-zone-drawer="archive"
  data-lighting="{area_lighting['archive']}" role="dialog"
  aria-modal="true" aria-labelledby="area-archive-title" hidden>
  <div class="zone-head"><h3 id="area-archive-title">Arquivo</h3>
   <div class="zone-head-actions"><span class="pill">{_esc(area_lighting['archive'])}</span>
    <button type="button" class="btn-icon zone-drawer-close"
     data-drawer-close aria-label="Fechar Arquivo">✕</button></div></div>
  {_archive_zone_html(snap, ops, project)}
 </section>
 <section class="room-zone zone-drawer area-timeline lighting-{area_lighting['archive']}"
  id="zone-timeline" data-area="timeline" data-zone-drawer="timeline"
  data-lighting="{area_lighting['archive']}" role="dialog"
  aria-modal="true" aria-labelledby="area-timeline-title" hidden>
  <div class="zone-head"><h3 id="area-timeline-title">Linha do tempo / Replay leve</h3>
   <div class="zone-head-actions"><span class="pill" id="timeline-count-pill">{timeline_count} {"evento" if timeline_count == 1 else "eventos"}</span>
    <button type="button" class="btn-icon zone-drawer-close"
     data-drawer-close aria-label="Fechar Linha do tempo">✕</button></div></div>
  <div id="timeline-lazy-body" data-lazy-fragment="timeline" data-project-id="{_esc(project_id)}">
   <p class="empty">Carregando linha do tempo…</p>
  </div>
 </section>
 <section class="room-zone zone-drawer area-ops" id="zone-ops"
  data-zone-drawer="ops" role="dialog" aria-modal="true"
  aria-labelledby="area-ops-title" hidden>
  <div class="zone-head"><h3 id="area-ops-title">Operação</h3>
   <div class="zone-head-actions"><span class="pill {'warn' if paused else 'ok'}">{zone_pill}</span>
    <button type="button" class="btn-icon zone-drawer-close"
     data-drawer-close aria-label="Fechar Operação">✕</button></div></div>

  <details class="drawer-section" open>
   <summary class="drawer-section-summary">Resumo</summary>
   <div class="drawer-section-body">
    <div id="usage-region" data-region="usage" class="hud-usage ops-usage">{usage_bar}</div>
    <div class="ops-meters">{meters_html}</div>
   </div>
  </details>

  <details class="drawer-section">
   <summary class="drawer-section-summary">Comandos e fluxo</summary>
   <div class="drawer-section-body">
    <div class="hrm-commands" data-hrm-commands aria-label="Tiles de comando">
     {commands_html}
    </div>
    {io_html}
   </div>
  </details>

  <details class="drawer-section">
   <summary class="drawer-section-summary">Tarefas de hoje</summary>
   <div class="drawer-section-body">
    <div id="tasks-board-region" data-region="tasks-board">{tasks_board}</div>
   </div>
  </details>

  <details class="drawer-section">
   <summary class="drawer-section-summary">Atenção, fila e backlog</summary>
   <div class="drawer-section-body">
    <div id="attention-region" data-region="attention">{attention}</div>
    <div id="budget-region" data-region="budget">{budget}</div>
    <div id="queue-region" data-region="queue">{queue_block}</div>
    {backlog}
    <div id="prs-region" data-region="prs">{prs}</div>
   </div>
  </details>

  <details class="drawer-section">
   <summary class="drawer-section-summary">Assentos</summary>
   <div class="drawer-section-body">
    <div class="ops-seats" data-ops-seats>
     <ul class="ops-seat-list">{"".join(ops_seat_items)}</ul>
    </div>
   </div>
  </details>

  <details class="drawer-section">
   <summary class="drawer-section-summary">Ferramentas</summary>
   <div class="drawer-section-body ops-tools">
    <button type="button" class="btn btn-sm btn-secondary" data-drawer-open="infra" aria-controls="zone-infra" aria-expanded="false">Build / Infra</button>
    <button type="button" class="btn btn-sm btn-secondary" data-drawer-open="archive" aria-controls="zone-archive" aria-expanded="false">Arquivo</button>
    <button type="button" class="btn btn-sm btn-secondary" data-drawer-open="timeline" aria-controls="zone-timeline" aria-expanded="false">Linha do tempo</button>
    <a class="btn btn-sm btn-secondary" href="/atencao">Página Atenção</a>
    <a class="btn btn-sm btn-secondary" href="/projetos">Projetos</a>
   </div>
  </details>

  <details class="drawer-section">
   <summary class="drawer-section-summary">Missões e resultados</summary>
   <div class="drawer-section-body">
    <div id="ops-lazy-body" data-lazy-fragment="ops" data-project-id="{_esc(project_id)}">
     <p class="empty">Carregando missões e resultados…</p>
    </div>
   </div>
  </details>
  <div id="panel-announcer" class="sr-only" role="status" aria-live="polite" aria-atomic="true"></div>
 </section>
 <section class="room-zone zone-drawer area-mentor"
  id="zone-mentor" data-area="mentor" data-zone-drawer="mentor"
  role="dialog" aria-modal="true" aria-labelledby="mentor-title" hidden>
  <div class="zone-head"><h3 id="mentor-title">Mentor / Supervisor</h3>
   <div class="zone-head-actions"><span class="badge info">somente leitura · sem autonomia</span>
    <button type="button" class="btn-icon zone-drawer-close"
     data-drawer-close aria-label="Fechar Mentor">✕</button></div></div>
  <div class="drawer-section-body mentor-drawer-body">{mentor_html}</div>
 </section>
 <button type="button" class="mentor-fab" data-mentor-fab data-drawer-open="mentor"
  aria-controls="zone-mentor" aria-haspopup="dialog" aria-expanded="false"
  aria-label="Abrir Mentor / Supervisor" title="Mentor / Supervisor">
  <span class="mentor-fab-icon" aria-hidden="true">✦</span>
  <span class="mentor-fab-label">Mentor</span>
  <span class="mentor-fab-badge" data-mentor-fab-badge hidden aria-hidden="true"></span>
 </button>
</section>"""

def _proposal_block(snap: dict) -> str:
    cards = []
    for proposal in snap.get("pending_proposals") or []:
        data = proposal.get("data") or {}
        mission = data.get("mission") or {}
        coordinator = data.get("coordinator") or {}
        filename = proposal.get("file") or ""
        mission_id = (mission.get("mission_id") or
                      coordinator.get("source_mission_id") or filename)
        item_id = coordinator.get("item_id") or mission.get("item_id") or ""
        stage = coordinator.get("stage") or mission.get("task_type") or ""
        agent = mission.get("agent") or ""
        title_bits = [part for part in (item_id, stage) if part]
        title = " · ".join(title_bits) or "Proposta aguardando aprovação"
        instructions = str(mission.get("instructions") or "")
        paths = mission.get("paths") or []
        scope = str(mission.get("scope") or "")
        auth = str(data.get("authorization_reference") or "")
        meta_bits = []
        if auth:
            meta_bits.append(f"ref. {auth}")
        if paths:
            meta_bits.append(_pt_plural(len(paths), 'arquivo', 'arquivos'))
        if mission.get("permission_profile"):
            meta_bits.append(str(mission["permission_profile"]))
        meta = " · ".join(meta_bits)
        preview_bits = []
        if scope:
            preview_bits.append(f"<p><b>Escopo:</b> {_esc(scope)}</p>")
        if paths:
            preview_bits.append(
                "<p><b>Arquivos:</b> <span class=\"mono\">" +
                _esc(", ".join(str(p) for p in paths)) + "</span></p>")
        if instructions:
            preview_bits.append(
                f"<pre class=\"pre\">{_esc(instructions[:1200])}"
                f"{'…' if len(instructions) > 1200 else ''}</pre>")
        preview = (
            f'<details data-local-key="proposal-{_esc(mission_id)}">'
            f'<summary>Ver instruções e escopo</summary>{"".join(preview_bits)}</details>'
            if preview_bits else "")
        agent_badge = (f'<span class="badge">agente {_esc(agent)}</span>'
                       if agent else "")
        confirm = (f"Aprovar a proposta {mission_id}"
                   + (f" ({title})" if title else "") +
                   " e enfileirar a missão?")
        cards.append(
            f'<li class="attention-card">'
            f'<div class="card-top"><span class="mono">{_esc(mission_id)}</span>'
            f'{agent_badge}</div>'
            f'<p class="card-title">{_esc(title)}</p>'
            f'<p class="meta">{_esc(filename)}'
            f'{" · " + _esc(meta) if meta else ""}</p>'
            f'{preview}'
            f'{_model_control_html(mission, mission_id)}'
            f'<form method="post" action="/approve" '
            f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
            f'<input type="hidden" name="file" value="{_esc(filename)}">'
            f'<div class="card-actions"><button type="submit" class="btn btn-sm">'
            f'Aprovar</button></div></form></li>')
    if not cards:
        body = '<p class="empty">Nada aguardando aprovação.</p>'
    else:
        body = f'<ul class="attention-list">{"".join(cards)}</ul>'
    count = len(snap.get("pending_proposals") or [])
    return (f'<div class="attention-block"><h3><span>Propostas aguardando</span>'
            f'<span class="pill">{count}</span></h3>{body}</div>')


def _paid_criteria() -> list[str]:
    return sorted(_PANEL_PAID_CRITERIA)


def _model_control_html(mission: dict, mission_id: str,
                        id_prefix: str = "model") -> str:
    """Controle manual de modelo (Nível 1): picker, D-014 e voltar ao automático."""
    current = str(mission.get("model_ref") or "")
    manual = bool(mission.get("model_override"))
    badge = (' <span class="badge manual" '
             'title="Modelo definido manualmente no painel">manual</span>'
             if manual else "")
    current_label = (_esc(current) if current
                     else "automático (padrão / rotação)")
    chosen_criterion = str(mission.get("paid_criterion") or "")
    criterion_options = ['<option value="">Selecione…</option>']
    criterion_options.extend(
        f'<option value="{_esc(item)}"'
        f'{" selected" if item == chosen_criterion else ""}>'
        f'{_esc(item)}</option>'
        for item in _paid_criteria())
    initial_options = ['<option value="">Automático (padrão / rotação)</option>']
    if current:
        initial_options.append(
            f'<option value="{_esc(current)}" selected>{_esc(current)}</option>')
    paid_hidden = ("" if (mission.get("paid_criterion")
                          or mission.get("paid_justification")) else " hidden")
    safe_id = id_prefix + "-" + "".join(
        ch if ch.isalnum() or ch in "-_" else "-" for ch in mission_id)
    confirm_set = f"Definir o modelo da missão {mission_id}?"
    confirm_reset = f"Voltar a missão {mission_id} ao modelo automático?"
    reset_html = ""
    if manual:
        reset_html = (
            f'<form method="post" action="/set-mission-model" '
            f'data-confirm="{_esc(confirm_reset)}" data-confirm-kind="">'
            f'<input type="hidden" name="mission_id" value="{_esc(mission_id)}">'
            f'<input type="hidden" name="model_ref" value="">'
            f'<div class="card-actions"><button type="submit" '
            f'class="btn btn-sm btn-secondary">Voltar ao automático</button>'
            f'</div></form>')
    return (
        f'<div class="model-control" data-model-control>'
        f'<p class="meta"><b>Modelo:</b> '
        f'<span class="mono" data-model-current>{current_label}</span>{badge}</p>'
        f'<form method="post" action="/set-mission-model" class="model-form" '
        f'data-confirm="{_esc(confirm_set)}" data-confirm-kind="">'
        f'<input type="hidden" name="mission_id" value="{_esc(mission_id)}">'
        f'<div class="field"><label for="{_esc(safe_id)}">Trocar modelo</label>'
        f'<select id="{_esc(safe_id)}" name="model_ref" data-model-picker '
        f'data-current="{_esc(current)}">{"".join(initial_options)}</select></div>'
        f'<div class="field paid-fields" data-paid-fields{paid_hidden}>'
        f'<label for="{_esc(safe_id)}-criterion">Critério D-014 (pago)</label>'
        f'<select id="{_esc(safe_id)}-criterion" name="criterion">'
        f'{"".join(criterion_options)}</select>'
        f'<input type="text" name="justification" aria-label="Justificativa D-014" '
        f'placeholder="Justificativa D-014 (obrigatória para pago)" '
        f'value="{_esc(mission.get("paid_justification") or "")}" '
        f'autocomplete="off"></div>'
        f'<div class="card-actions"><button type="submit" '
        f'class="btn btn-sm">Salvar modelo</button></div></form>'
        f'{reset_html}</div>')


def _queue_block(snap: dict) -> str:
    entries = snap.get("pending_queue") or []
    cards = []
    for entry in entries:
        data = entry.get("data") or {}
        if not isinstance(data, dict):
            continue
        mission_id = str(data.get("mission_id") or "")
        if not mission_id:
            continue
        meta_bits = [f"arquivo {entry.get('file') or '—'}"]
        if data.get("agent"):
            meta_bits.append(f"agente {data['agent']}")
        if data.get("worktree"):
            meta_bits.append(Path(str(data["worktree"])).name)
        cards.append(
            f'<li class="attention-card">'
            f'<div class="card-top"><span class="mono">{_esc(mission_id)}</span>'
            f'<span class="meta">{_esc(" · ".join(meta_bits))}</span></div>'
            f'{_model_control_html(data, mission_id)}</li>')
    if not cards:
        return ""
    return (
        f'<section class="panel queue-panel" aria-labelledby="queue-title">'
        f'<div class="section-head"><h2 id="queue-title">Fila aguardando</h2>'
        f'<span class="pill">{len(cards)}</span></div>'
        f'<ul class="attention-list">{"".join(cards)}</ul></section>')


def _dialog_pending_missions(snap: dict,
                             seat_id: str) -> list[tuple[str, dict]]:
    seen: set[str] = set()
    found: list[tuple[str, dict]] = []
    for proposal in snap.get("pending_proposals") or []:
        mission = (proposal.get("data") or {}).get("mission")
        if not isinstance(mission, dict):
            continue
        mission_id = str(mission.get("mission_id") or "")
        if _mission_seat_id(mission) == seat_id and mission_id and \
                mission_id not in seen:
            seen.add(mission_id)
            found.append((mission_id, mission))
    for entry in snap.get("pending_queue") or []:
        mission = entry.get("data")
        if not isinstance(mission, dict):
            continue
        mission_id = str(mission.get("mission_id") or "")
        if _mission_seat_id(mission) == seat_id and mission_id and \
                mission_id not in seen:
            seen.add(mission_id)
            found.append((mission_id, mission))
    return found


def _dialog_running_mission(snap: dict, seat_id: str) -> dict | None:
    for mission in snap.get("missions") or []:
        if not isinstance(mission, dict):
            continue
        if _mission_seat_id(mission) == seat_id and \
                mission.get("state") in _ACTIVE_STATES:
            return mission
    return None


def _dialog_model_label(mission: dict) -> str:
    model = mission.get("model")
    if isinstance(model, dict):
        model = model.get("ref") or model.get("model_id") or ""
    return str(model or "—")


def _model_dialog_html(snap: dict, *,
                      seats: list[dict] | None = None) -> str:
    auto = snap.get("auto_config") or {}
    default_ref = str((auto.get("default_model_ref")
                       if isinstance(auto, dict) else "") or "")
    current_default = (_esc(default_ref) if default_ref
                       else "automático (rotação)")
    default_options = ['<option value="">Automático (rotação)</option>']
    if default_ref:
        default_options.append(
            f'<option value="{_esc(default_ref)}" selected>'
            f'{_esc(default_ref)}</option>')
    if seats is None:
        seats = _scene_seats_from_snap(snap)
    seat_sections = []
    for seat in seats:
        seat_id = str(seat.get("id") or "")
        label = str(seat.get("label") or seat_id)
        pending = _dialog_pending_missions(snap, seat_id)
        if pending:
            cards = []
            for mission_id, mission in pending:
                cards.append(
                    f'<li class="attention-card">'
                    f'<div class="card-top"><span class="mono">'
                    f'{_esc(mission_id)}</span>'
                    f'<span class="meta">pendente/proposta</span></div>'
                    f'{_model_control_html(mission, mission_id, id_prefix="dialog-model")}'
                    f'</li>')
            pending_html = (
                '<div class="model-dialog-pending">'
                '<p class="meta"><b>Missão pendente/proposta</b></p>'
                f'<ul class="attention-list">{"".join(cards)}</ul></div>')
        else:
            pending_html = (
                f'<p class="empty" data-seat-no-pending>Nenhuma missão '
                f'pendente ou proposta para o assento {_esc(seat_id)}.</p>')
        running = _dialog_running_mission(snap, seat_id)
        running_html = ""
        if running:
            mission_id = str(running.get("mission_id") or "")
            state = str(running.get("state") or "")
            model = _dialog_model_label(running)
            state_text = f" ({_esc(state)})" if state else ""
            running_html = (
                '<div class="model-dialog-running" data-seat-running>'
                f'<p class="meta"><b>Em andamento:</b> '
                f'<span class="mono">{_esc(mission_id)}</span>'
                f'{state_text} usa <span class="mono">{_esc(model)}</span>.</p>'
                '<p class="hint">Missão em voo não é alterada; a troca de '
                'modelo vale para o padrão global ou para a próxima missão.</p>'
                '</div>')
        seat_sections.append(
            f'<div class="model-dialog-agent model-dialog-seat" '
            f'data-model-seat="{_esc(seat_id)}" data-seat-label="{_esc(label)}" '
            f'hidden>{pending_html}{running_html}</div>')
    return (
        f'<dialog id="model-dialog" aria-modal="true" '
        f'aria-labelledby="model-dialog-title" '
        f'data-default-model="{_esc(default_ref)}">'
        '<div class="dialog-card model-dialog-card">'
        '<div class="section-head"><h2 id="model-dialog-title">Modelo do '
        'assento</h2><button type="button" id="model-dialog-close" '
        'class="btn-icon" aria-label="Fechar modelo">✕</button></div>'
        '<div class="model-dialog-section">'
        '<h3>Padrão global</h3>'
        f'<p class="meta">Atual: <span class="mono" data-default-current>'
        f'{current_default}</span></p>'
        '<form method="post" action="/set-default-model" '
        'id="default-model-form" '
        'data-confirm="Definir o modelo padrão global?" '
        'data-confirm-kind="">'
        '<div class="field"><label for="default-model-picker">Modelo padrão '
        'para novas propostas</label>'
        f'<select id="default-model-picker" name="model_ref" '
        f'data-default-picker data-current="{_esc(default_ref)}">'
        f'{"".join(default_options)}</select>'
        '<p class="hint">Restrito ao pool gratuito. Pago da franquia Go só '
        'por missão com critério e justificativa D-014.</p></div>'
        '<div class="dialog-actions"><button type="submit" class="btn">'
        'Salvar padrão</button></div></form></div>'
        '<div class="model-dialog-section">'
        '<h3>Missão do assento</h3>'
        f'{"".join(seat_sections)}</div>'
        '<div class="dialog-actions">'
        '<button type="button" id="model-dialog-live" '
        'class="btn btn-secondary" data-model-open-live hidden>'
        'Abrir sessão ao vivo</button>'
        '</div></div></dialog>')


def _escalation_block(snap: dict) -> str:
    cards = []
    for escalation in snap.get("escalations") or []:
        data = escalation.get("data") or {}
        filename = escalation.get("file") or ""
        reason = str(data.get("reason") or "")
        pr_url = str(data.get("pr_url") or "")
        reason_html = _esc(reason) if len(reason) <= 180 else (
            f'<span title="{_esc(reason)}">{_esc(_shorten(reason, 180))}</span>')
        action = ""
        if pr_url:
            confirm = f"Fazer merge do PR {pr_url}?"
            action = (
                f'<div class="card-actions">'
                f'<a class="btn btn-sm btn-secondary" href="{_esc(pr_url)}" '
                f'target="_blank" rel="noopener">Abrir PR</a>'
                f'<form method="post" action="/merge" '
                f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
                f'<input type="hidden" name="pr_url" value="{_esc(pr_url)}">'
                f'<button type="submit" class="btn btn-sm btn-success">Fazer merge</button>'
                f'</form></div>')
        cards.append(
            f'<li class="attention-card">'
            f'<div class="card-top"><span class="mono">{_esc(filename)}</span></div>'
            f'<p class="card-title">{reason_html or "Escalação pendente"}</p>'
            f'<p class="meta mono">{_esc(pr_url)}</p>'
            f'{action}</li>')
    count = len(cards)
    body = (f'<ul class="attention-list">{"".join(cards)}</ul>' if cards
            else '<p class="empty">Nada aqui.</p>')
    return (f'<div class="attention-block"><h3><span>Escalações pendentes</span>'
            f'<span class="pill">{count}</span></h3>{body}</div>')


def _question_option_pair(raw) -> tuple[str, str]:
    if isinstance(raw, dict):
        value = raw.get("value")
        if value is None:
            value = raw.get("id")
        if value is None:
            value = raw.get("label")
        label = raw.get("label")
        if label is None:
            label = raw.get("text")
        if label is None:
            label = value
        return str(value if value is not None else ""), str(
            label if label is not None else "")
    return str(raw), str(raw)


def _question_fields_html(fields, prefix: str) -> str:
    blocks = []
    for index, field in enumerate(fields or []):
        if not isinstance(field, dict):
            continue
        key = str(field.get("id") or field.get("name") or f"q{index}")
        kind = str(field.get("type") or "string")
        if "multi" in kind and "select" in kind:
            kind = "multiselect"
        label = str(field.get("label") or field.get("title")
                    or field.get("question") or key)
        description = str(field.get("description") or "")
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-"
                       for ch in f"{prefix}-{index}-{key}")
        options = field.get("options") or []
        if kind == "multiselect" and options:
            option_rows = []
            for opt_index, raw in enumerate(options):
                value, text = _question_option_pair(raw)
                option_id = f"{safe}-opt-{opt_index}"
                option_rows.append(
                    f'<label class="question-option" for="{_esc(option_id)}">'
                    f'<input id="{_esc(option_id)}" type="checkbox" '
                    f'name="{_esc(key)}" value="{_esc(value)}"> '
                    f'{_esc(text or value)}</label>')
            control = (
                f'<fieldset class="question-options">'
                f'<legend>{_esc(label)}</legend>'
                f'{"".join(option_rows)}</fieldset>')
            if field.get("custom"):
                control += (
                    f'<input type="text" name="{_esc(key)}__custom" '
                    f'aria-label="Outra resposta para {_esc(key)}" '
                    f'placeholder="Outra resposta (opcional)" '
                    f'autocomplete="off">')
        elif kind == "multiselect":
            control = (
                f'<label for="{_esc(safe)}">{_esc(label)}</label>'
                f'<input id="{_esc(safe)}" type="text" '
                f'name="{_esc(key)}" autocomplete="off">')
        elif kind == "boolean":
            control = (
                f'<label for="{_esc(safe)}">{_esc(label)}</label>'
                f'<select id="{_esc(safe)}" name="{_esc(key)}">'
                f'<option value="">Selecione…</option>'
                f'<option value="true">Sim</option>'
                f'<option value="false">Não</option></select>')
        elif kind == "number":
            control = (
                f'<label for="{_esc(safe)}">{_esc(label)}</label>'
                f'<input id="{_esc(safe)}" type="number" step="any" '
                f'name="{_esc(key)}">')
        else:
            control = (
                f'<label for="{_esc(safe)}">{_esc(label)}</label>'
                f'<input id="{_esc(safe)}" type="text" '
                f'name="{_esc(key)}" autocomplete="off">')
        desc_html = (f'<p class="hint">{_esc(description)}</p>'
                     if description and description != label else "")
        blocks.append(f'<div class="field question-field">{control}{desc_html}</div>')
    return "".join(blocks)


def _question_card(question: dict, index: int, *,
                   allowed: bool = True) -> str:
    mission_id = str(question.get("mission_id") or "")
    session_id = str(question.get("session_id") or "")
    form_id = str(question.get("form_id") or "")
    title = str(question.get("title") or "Pergunta do agente")
    description = str(question.get("description") or "")
    fields = question.get("fields") or []
    age = question.get("age_seconds")
    meta_bits = []
    if question.get("agent"):
        meta_bits.append(f"agente {question['agent']}")
    if question.get("seat"):
        meta_bits.append(str(question["seat"]))
    if age is not None:
        try:
            meta_bits.append(_format_duration(float(age)))
        except Exception:
            pass
    meta = " · ".join(meta_bits)
    safe_prefix = "".join(ch if ch.isalnum() or ch in "-_" else "-"
                          for ch in f"q{index}-{form_id}")
    confirm_reply = (f"Enviar resposta para a pergunta {form_id} "
                     f"da missão {mission_id}?")
    confirm_interrupt = (
        f"Interromper a sessão {session_id} e escalar? A missão "
        f"{mission_id} será encerrada sem reenvio.")
    desc_html = (f'<p class="meta">{_esc(description)}</p>'
                 if description else "")
    meta_html = (f'<span class="meta">{_esc(meta)}</span>'
                 if meta else "")
    actions = ""
    if allowed:
        actions = (
            f'<form method="post" action="/reply-question" '
            f'data-confirm="{_esc(confirm_reply)}" data-confirm-kind="">'
            f'<input type="hidden" name="mission_id" value="{_esc(mission_id)}">'
            f'<input type="hidden" name="session_id" value="{_esc(session_id)}">'
            f'<input type="hidden" name="form_id" value="{_esc(form_id)}">'
            f'{_question_fields_html(fields, safe_prefix)}'
            f'<div class="card-actions"><button type="submit" '
            f'class="btn btn-sm">Responder</button></div></form>'
            f'<form method="post" action="/interrupt-question" '
            f'data-confirm="{_esc(confirm_interrupt)}" data-confirm-kind="danger">'
            f'<input type="hidden" name="mission_id" value="{_esc(mission_id)}">'
            f'<input type="hidden" name="session_id" value="{_esc(session_id)}">'
            f'<input type="hidden" name="form_id" value="{_esc(form_id)}">'
            f'<div class="card-actions"><button type="submit" '
            f'class="btn btn-sm btn-danger">Interromper e escalar</button>'
            f'</div></form>')
    else:
        actions = ('<p class="meta">Projeto somente leitura: resposta '
                   'desabilitada.</p>')
    return (
        f'<li class="attention-card question-card">'
        f'<div class="card-top"><span class="mono">{_esc(mission_id)}</span>'
        f'<span class="badge warn" title="Pergunta do agente">Pergunta</span>'
        f'{meta_html}</div>'
        f'<p class="card-title">{_esc(title)}</p>'
        f'{desc_html}'
        f'{actions}</li>')


def _resume_confirm(mission_id: str) -> str:
    return (f"Retomar a missão {mission_id}? O despachante terá que "
            "reconciliar a sessão (somente leitura), reaproveitar o "
            "checkpoint e renovar o teto de tentativas antes de enviar "
            "em outro modelo; escrita ambígua bloqueia sem reenvio.")


def _limited_card(mission: dict) -> str:
    mission_id = str(mission.get("mission_id") or "")
    agent = str(mission.get("agent") or "—")
    attempt = mission.get("attempt")
    raw_state = str(mission.get("state") or "MODEL_LIMITED")
    reason = str(mission.get("block_reason") or "")
    meta = f"agente {agent}" + (f" · tent. {attempt}" if attempt is not None else "")
    reason_text = (f'<p class="meta limited-reason" title="{_esc(reason)}">'
                   f'{_esc(_shorten(reason, 150))}</p>') if reason else ""
    confirm = _resume_confirm(mission_id)
    discard_confirm = (f"Descartar a missão {mission_id}? Ela será "
                       "encerrada sem resultado e não será reexecutada.")
    return (
        f'<li class="attention-card limited-card"><div class="limited-row">'
        f'<div class="limited-main">'
        f'<div class="card-top"><span class="mono">{_esc(mission_id)}</span>'
        f'<span class="badge model_limited" title="{_esc(raw_state)}">'
        f'{_esc(_state_label(raw_state))}</span>'
        f'<span class="meta">{_esc(meta)}</span></div>'
        f'{reason_text}</div>'
        f'<div class="limited-actions">'
        f'<form method="post" action="/resume-mission" '
        f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
        f'<input type="hidden" name="mission_id" value="{_esc(mission_id)}">'
        f'<button type="submit" class="btn btn-sm btn-warn">Retomar</button>'
        f'</form>'
        f'<form method="post" action="/discard-mission" '
        f'data-confirm="{_esc(discard_confirm)}" data-confirm-kind="danger">'
        f'<input type="hidden" name="mission_id" value="{_esc(mission_id)}">'
        f'<button type="submit" class="btn btn-sm btn-danger fechar">Descartar</button>'
        f'</form></div></div></li>')


def _limited_block(snap: dict) -> str:
    limited = [m for m in (snap.get("missions") or [])
               if m.get("state") in _LIMITED_STATES]
    count = len(limited)
    shown = 2
    first = "".join(_limited_card(m) for m in limited[:shown])
    if count > shown:
        rest = "".join(_limited_card(m) for m in limited[shown:])
        more = (
            '<details class="more-limited" data-local-key="limited-more">'
            f'<summary>Ver outras {count - shown} missões limitadas</summary>'
            f'<ul class="attention-list">{rest}</ul></details>')
    elif first:
        more = ""
    else:
        more = '<p class="empty">Nenhuma missão limitada.</p>'
    body = (f'<ul class="attention-list">{first}</ul>{more}'
            if first else more)
    return (f'<div class="attention-block"><h3><span>Missões com limite do modelo</span>'
            f'<span class="pill">{count}</span></h3>{body}</div>')


def _daily_usage_bar_html(snap: dict) -> str:
    usage = snap.get("usage") or {}
    auto = snap.get("auto_config") or {}
    if not isinstance(usage, dict):
        usage = {}
    if not isinstance(auto, dict):
        auto = {}
    limits = {
        "missions": auto.get("max_missions_per_day"),
        "tokens": auto.get("max_tokens_per_day"),
        "paid_cost": auto.get("max_paid_cost_per_day"),
    }
    summary = _daily_usage_summary(usage, limits)
    percent = float(summary["percent"])
    level = summary["level"]
    used = summary["usage"]
    lim = summary["limits"]
    missions_text = (
        f"{_fmt_int_br(used['missions'])} / "
        f"{_fmt_int_br(lim['missions']) if lim['missions'] is not None else '—'} missões")
    tokens_text = (
        f"{_compact_tokens(used['tokens'])} / "
        f"{_compact_tokens(lim['tokens']) if lim['tokens'] is not None else '—'} tokens")
    paid_text = (
        f"{_fmt_brl(used['paid_cost'])} / "
        f"{_fmt_brl(lim['paid_cost']) if lim['paid_cost'] is not None else '—'} pago")
    return (
        f'<div class="daily-usage-bar level-{_esc(level)}" '
        f'data-daily-usage-bar data-usage-percent="{percent:.1f}" '
        f'data-usage-level="{_esc(level)}">'
        '<div class="daily-usage-head"><b>Uso do dia</b>'
        f'<span title="{percent:.0f}% do maior limite · {_esc(missions_text)} · '
        f'{_esc(tokens_text)} · {_esc(paid_text)}">'
        f'{percent:.0f}% do maior limite · {_esc(missions_text)} · '
        f'{_esc(tokens_text)} · {_esc(paid_text)}</span></div>'
        f'<div class="usage-track" role="progressbar" '
        'aria-label="Uso do dia" aria-valuemin="0" aria-valuemax="100" '
        f'aria-valuenow="{int(round(percent))}" '
        f'aria-valuetext="{percent:.0f}% do maior limite diário">'
        f'<span class="usage-fill" style="width:{percent:.1f}%"></span>'
        '</div></div>')


def _config_badges_html(snap: dict) -> str:
    cfg = snap.get("config_status")
    if not isinstance(cfg, dict):
        cfg = config_status(None, snap=snap)
    badges = []
    paused = bool(cfg.get("paused"))
    badges.append(
        f'<span class="badge {"danger" if paused else "completed"}" '
        f'title="{"PAUSED presente" if paused else "Sem PAUSED"}">'
        f'{"Fila pausada" if paused else "Fila ativa"}</span>')
    if cfg.get("rotation_active"):
        badges.append(
            '<span class="badge completed" title="Sem default_model_ref: '
            'rotação ponderada AUTO-9 ativa">Rotação AUTO-9 ativa</span>')
    else:
        ref = str(cfg.get("default_model_ref") or "?")
        badges.append(
            f'<span class="badge info" title="Aviso informativo: o padrão '
            f'global desliga a rotação AUTO-9; use automático para '
            f'rotacionar">Modelo fixo: '
            f'{_esc(ref)} · rotação AUTO-9 desligada (informativo)</span>')
    dev = cfg.get("dev_window") if isinstance(
        cfg.get("dev_window"), dict) else {}
    if dev.get("active"):
        until = str(dev.get("until") or "?")
        badges.append(
            f'<span class="badge warn" title="Marcador DEV-WINDOW '
            f'presente">DEV-WINDOW ativa até {_esc(until)}</span>')
    else:
        badges.append('<span class="badge">DEV-WINDOW inativa</span>')
    if cfg.get("coordinator_auto_answer"):
        max_auto = cfg.get("max_auto_answers_per_cycle", 1)
        badges.append(
            f'<span class="badge warn" title="AUTO-12 limitado a '
            f'{_esc(max_auto)}/ciclo">AUTO-12 ligado</span>')
    else:
        badges.append('<span class="badge">AUTO-12 desligado</span>')
    mentor = cfg.get("mentor") if isinstance(cfg.get("mentor"), dict) \
        else {}
    if mentor.get("enabled"):
        badges.append(
            '<span class="badge">Mentor LLM ligado</span>')
    else:
        badges.append(
            '<span class="badge info" title="Mentor LLM é opt-in '
            '(mentor_enabled=false); não é pendência nem bloqueia a fila">'
            'Mentor LLM desligado (opt-in)</span>')
    badges.append(
        f'<span class="badge">Timeout pergunta: '
        f'{_esc(cfg.get("question_timeout_seconds", 900))}s</span>')
    budget = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
    usage = budget.get("usage") if isinstance(
        budget.get("usage"), dict) else {}
    limits = budget.get("limits") if isinstance(
        budget.get("limits"), dict) else {}
    remaining = budget.get("remaining") if isinstance(
        budget.get("remaining"), dict) else {}
    if remaining.get("missions") is not None:
        badges.append(
            f'<span class="badge" title="Orçamento restante hoje">Restam '
            f'{_esc(_fmt_int_br(remaining.get("missions")))} / '
            f'{_esc(_fmt_int_br(limits.get("missions")))} missões hoje'
            f'</span>')
    if remaining.get("tokens") is not None:
        badges.append(
            f'<span class="badge" title="Tokens restantes hoje">Restam '
            f'{_esc(_compact_tokens(remaining.get("tokens")))} tokens'
            f'</span>')
    if cfg.get("config_error"):
        badges.append(
            f'<span class="badge danger" title="{_esc(cfg["config_error"])}">'
            'Configuração inválida</span>')
    return '<div class="config-badges">' + "".join(badges) + '</div>'


def _decisions_block(snap: dict, decisions: list[dict],
                     allowed: bool = True) -> str:
    attention_cards = []
    info_cards = []
    for index, decision in enumerate(decisions):
        kind = str(decision.get("kind") or "")
        severity = str(decision.get("severity") or "warn")
        badge_class = _severity_badge_class(severity)
        actions = decision.get("actions") or []
        meta_bits = []
        age = decision.get("age_seconds")
        if age is not None:
            try:
                meta_bits.append(_format_duration(float(age)))
            except Exception:
                pass
        meta = " · ".join(bit for bit in meta_bits if bit)
        meta_html = (f'<span class="meta">{_esc(meta)}</span>'
                     if meta else "")
        title = str(decision.get("title") or "")
        summary = str(decision.get("summary") or "")
        if kind == "question" and isinstance(
                decision.get("question"), dict):
            attention_cards.append(_question_card(
                decision["question"], index, allowed=allowed))
            continue
        actions_html = ""
        if kind == "proposal":
            file = str((decision.get("target") or {}).get("file") or "")
            if allowed and "approve" in actions:
                confirm = (f"Aprovar a proposta "
                           f"{decision.get('mission_id') or file} e "
                           "enfileirar a missão?")
                actions_html = (
                    f'<form method="post" action="/approve" '
                    f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
                    f'<input type="hidden" name="file" value="{_esc(file)}">'
                    '<div class="card-actions"><button type="submit" '
                    'class="btn btn-sm">Aprovar</button></div></form>')
        elif kind == "mentor_intent":
            target = decision.get("target") or {}
            intent_id = str(target.get("intent_id") or "")
            mission_id = str(decision.get("mission_id") or "")
            if allowed and "forward" in actions and intent_id:
                target_label = (f" (missão {mission_id})" if mission_id
                                else "")
                confirm = (
                    f"Encaminhar a intenção {intent_id} ao coordenador"
                    f"{target_label}? O coordenador gerará uma proposta na "
                    "Mesa de Decisões; nada será enfileirado sem aprovação "
                    "humana separada.")
                actions_html = (
                    f'<form method="post" action="/mentor-forward" '
                    f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
                    f'<input type="hidden" name="intent_id" '
                    f'value="{_esc(intent_id)}">'
                    f'<div class="card-actions"><button type="submit" '
                    'class="btn btn-sm">Encaminhar ao coordenador</button>'
                    '</div></form>')
        elif kind == "merge_pr":
            target = decision.get("target") or {}
            pr_url = str(target.get("pr_url") or "")
            if allowed and "merge" in actions and pr_url:
                confirm = f"Fazer merge do PR {pr_url}?"
                actions_html = (
                    f'<div class="card-actions">'
                    f'<a class="btn btn-sm btn-secondary" '
                    f'href="{_esc(pr_url)}" target="_blank" '
                    f'rel="noopener">Abrir PR</a>'
                    f'<form method="post" action="/merge" '
                    f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
                    f'<input type="hidden" name="pr_url" value="{_esc(pr_url)}">'
                    '<button type="submit" class="btn btn-sm btn-success">'
                    'Fazer merge</button></form></div>')
        elif kind == "dirty_worktree":
            target = decision.get("target") or {}
            command = str(target.get("reconcile_command") or "")
            actions_html = (
                '<details class="decision-reconcile">'
                '<summary class="btn btn-sm btn-secondary">Reconciliar'
                '</summary>'
                '<p class="meta">Reconciliação manual (não aloca assento '
                'sujo; não executa checkout/reset/clean):</p>'
                f'<pre class="pre">{_esc(command)}</pre></details>')
        elif kind == "config_alert":
            if allowed and "resume" in actions:
                actions_html = (
                    '<form method="post" action="/resume" '
                    'data-confirm="Retomar a fila?" data-confirm-kind="">'
                    '<div class="card-actions"><button type="submit" '
                    'class="btn btn-sm btn-success">Retomar fila</button>'
                    '</div></form>')
        card_html = (
            f'<li class="attention-card decision-card decision-{_esc(kind)} '
            f'severity-{_esc(severity)}">'
            f'<div class="card-top"><span class="badge {_esc(badge_class)}">'
            f'{_esc(decision.get("kind_label") or kind)}</span>'
            f'{meta_html}</div>'
            f'<p class="card-title">{_esc(title)}</p>'
            f'<p class="meta">{_esc(summary)}</p>'
            f'{actions_html}</li>')
        if _decision_is_attention(decision):
            attention_cards.append(card_html)
        else:
            info_cards.append(card_html)
    archive = ""
    if allowed:
        archive = (
            '<details class="drawer-section decisions-maintenance">'
            '<summary class="drawer-section-summary">Manutenção</summary>'
            '<div class="drawer-section-body maintenance-actions">'
            '<form method="post" action="/approve-batch" '
            'class="batch-form" data-confirm="Aprovar em lote até o limite '
            'de propostas de baixo risco elegíveis? Aprovação individual '
            'continua para risco, termos de escalação ou fora da política." '
            'data-confirm-kind="">'
            '<label class="batch-label" for="batch-max-items">Aprovar em lote</label>'
            '<span class="batch-meta">máx. 5</span>'
            '<input id="batch-max-items" class="batch-input" type="number" name="max_items" '
            'min="1" max="5" value="3" inputmode="numeric" aria-label="Quantidade máxima do lote">'
            '<button type="submit" class="btn btn-sm">Aprovar lote</button></form>'
            '<form method="post" action="/archive-artifacts" class="archive-form" '
            'data-confirm="Arquivar artefatos concluídos/órfãos antigos? '
            'Nada será apagado; os arquivos vão para *-arquivo/." '
            'data-confirm-kind="">'
            '<button type="submit" class="btn btn-sm btn-secondary">Arquivar concluídos</button>'
            '</form></div></details>')
    count = len(decisions)
    attention_count = _decision_attention_count(decisions)
    info_count = count - attention_count
    pill_parts = []
    if attention_count:
        n = attention_count
        pill_parts.append(
            f'<span class="pill warn">{n} {"decisão" if n == 1 else "decisões"}</span>')
    if info_count:
        n = info_count
        pill_parts.append(
            f'<span class="pill info">{n} {"aviso" if n == 1 else "avisos"}</span>')
    if not pill_parts:
        pill_parts.append('<span class="pill ok">0</span>')
    pills = "".join(pill_parts)
    if attention_cards:
        body = f'<ul class="attention-list">{"".join(attention_cards)}</ul>'
    else:
        body = '<p class="empty">Nada precisa de você agora.</p>'
    info_block = ""
    if info_cards:
        info_block = (
            '<details class="drawer-section decisions-info">'
            f'<summary class="drawer-section-summary">Avisos ({len(info_cards)})</summary>'
            '<div class="drawer-section-body">'
            f'<ul class="attention-list">{"".join(info_cards)}</ul></div></details>')
    return (
        '<div class="attention-block decisions-block" id="decisions-block" '
        'aria-labelledby="decisions-title">'
        '<h3 id="decisions-title"><span>O que precisa de mim agora</span>'
        f'<span class="decision-pills">{pills}</span></h3>'
        f'{body}{info_block}{archive}</div>')


# ------------------------------------------------- AUTO-6 mentor determinístico

def _mentor_result_options(verdict: str | None) -> list[str]:
    if verdict == "aprovado":
        return [
            "Revisar o diff/CI e, se concordar, autorizar o merge "
            "expressamente no painel (o mentor não mergeia).",
            "Se houver dúvida, abrir o resultado integral antes de decidir.",
        ]
    if verdict == "aprovado_com_ressalvas":
        return [
            "Ler as ressalvas no resultado integral e decidir se elas "
            "precisam de correção antes do merge.",
            "Autorizar o merge expressamente só depois de aceitar as "
            "ressalvas; o mentor não decide nem mergeia.",
        ]
    if verdict == "reprovado":
        return [
            "Corrigir os defeitos apontados e pedir nova revisão.",
            "Não mergear enquanto o veredito for REPROVADO.",
        ]
    if verdict == "defeito_confirmado":
        return [
            "Avaliar a proposta de implementação do delta mínimo.",
            "Pedir novo diagnóstico se o escopo ainda estiver ambíguo.",
        ]
    if verdict == "defeito_nao_confirmado":
        return [
            "Repriorizar ou fechar o item se o defeito não se confirmou.",
            "Pedir mais evidência antes de abrir implementação.",
        ]
    return [
        "Abrir o resultado integral e revisar manualmente antes de decidir.",
        "Nenhuma ação automática será tomada sem autorização humana.",
    ]


def _mentor_decision_explanation(decision: dict) -> dict:
    kind = str(decision.get("kind") or "")
    title = str(decision.get("title") or "")
    summary = str(decision.get("summary") or "")
    target = decision.get("target") if isinstance(
        decision.get("target"), dict) else {}
    mission_id = str(decision.get("mission_id") or "")
    if kind == "proposal":
        file_name = str(target.get("file") or "")
        what = (f"Há uma proposta aguardando aprovação humana "
                f"({mission_id or file_name or title}).")
        why = ("O coordenador gerou uma proposta de missão; nada é "
               "enfileirado sem aprovação explícita do mantenedor.")
        options = [
            "Revisar escopo, paths, risco e modelo no cartão da proposta.",
            "Aprovar no cartão se concordar (ato humano) ou ajustar/"
            "rejeitar mantendo a fila sob controle.",
        ]
    elif kind == "mentor_intent":
        what = ("Há uma intenção nascida da conversa com o mentor "
                "aguardando encaminhamento explícito ao coordenador "
                f"({title or summary or mission_id or 'sem título'}).")
        why = ("A conversa só registra a intenção na Mesa de Decisões; "
               "nada é enfileirado nem encaminhado ao coordenador sem "
               "clique humano com confirmação.")
        options = [
            "Revisar a intenção e o alvo (proposta, missão ou item) no "
            "cartão antes de encaminhar.",
            "Encaminhar ao coordenador pelo cartão com confirmação "
            "(askConfirm); depois a proposta ainda exige aprovação "
            "humana separada.",
        ]
    elif kind == "question":
        what = (f"O agente pausou a missão {mission_id or '—'} para "
                f"uma pergunta: {title or summary or 'sem título'}.")
        why = ("A pergunta está pendente e o fluxo humano/timeout do "
               "AUTO-10 aguarda uma decisão.")
        options = [
            "Responder à pergunta no cartão correspondente ou interromper "
            "a sessão e escalar.",
            "Manter a política da missão; o mentor não responde perguntas.",
        ]
    elif kind == "merge_pr":
        pr_url = str(target.get("pr_url") or "")
        what = f"Há PR pronto para decisão humana de merge ({pr_url or title})."
        why = summary or ("Escalação de PR com CI verde aguarda autorização "
                          "expressa do mantenedor.")
        options = [
            "Revisar o PR e o CI; usar 'Fazer merge' no painel somente com "
            "autorização expressa (o mentor não mergeia).",
            "Fechar o PR sem merge se não for seguir.",
        ]
    elif kind == "dirty_worktree":
        seat = str(target.get("seat") or "")
        what = f"Há worktree suja no assento {seat or '—'}: {summary}."
        why = ("Edições locais não reconciliadas impedem o assento de "
               "iniciar novos ciclos com segurança.")
        options = [
            "Reconciliar manualmente com coord_ops.py reconcile "
            "(preserva diff/branch sem checkout/reset/clean).",
            "Não alocar o assento enquanto a worktree estiver suja.",
        ]
    elif kind == "config_alert":
        key = str(decision.get("config_key") or "")
        if key == "paused":
            what = "A fila está pausada (PAUSED presente)."
            why = "O kill switch impede novas missões até uma decisão humana."
            options = [
                "Retomar a fila no painel se a pausa não for mais necessária.",
                "Manter pausada até o problema operacional ser resolvido.",
            ]
        elif key == "dev_window":
            what = f"DEV-WINDOW ativa: {summary}"
            why = ("A janela amplia limites temporariamente e precisa ser "
                   "encerrada/restaurada pela decisão humana.")
            options = ["Restaurar os limites ao encerrar a janela de desenvolvimento."]
        elif key == "coordinator_auto_answer":
            what = f"AUTO-12 ligado: {summary}"
            why = ("A resposta automática limitada exige opt-in supervisionado "
                   "e monitoramento de approvals.jsonl.")
            options = [
                "Manter AUTO-12 desligado ou revisar o opt-in supervisionado.",
                "Monitorar approvals.jsonl durante qualquer missão de prova.",
            ]
        elif key == "config_error":
            what = f"Configuração inválida: {summary}"
            why = "A configuração atual não permite operar com segurança."
            options = ["Corrigir auto.json/coordinator.json antes de operar."]
        else:
            what = title or summary or "Há um alerta de configuração."
            why = summary or "A configuração efetiva precisa de revisão humana."
            options = ["Revisar a configuração no painel antes de operar."]
    else:
        what = title or summary or "Há uma pendência aguardando decisão humana."
        why = summary or "A pendência não pode ser decidida automaticamente."
        options = ["Revisar a pendência no painel e decidir manualmente."]
    return {"what": what, "why": why, "options": options}


def _mentor_info_notes(decisions: list[dict]) -> list[dict]:
    notes = []
    for decision in decisions:
        if _decision_is_attention(decision):
            continue
        kind = str(decision.get("kind") or "")
        key = str(decision.get("config_key") or "")
        title = str(decision.get("title") or "")
        summary = str(decision.get("summary") or "")
        if key == "default_model_ref":
            ref = str((decision.get("target") or {}).get(
                "default_model_ref") or "?")
            explanation = (
                f"Modelo padrão global fixo ({ref}): a rotação ponderada "
                "AUTO-9 fica desligada. É um aviso informativo, não uma "
                "pendência e não bloqueia a fila.")
            options = [
                "Opcional: voltar ao modo automático no diálogo de modelo "
                "para reativar a rotação AUTO-9.",
            ]
        else:
            explanation = summary or title or "Aviso informativo."
            options = []
        notes.append({
            "id": str(decision.get("id") or ""),
            "kind": kind,
            "config_key": key or None,
            "title": title,
            "severity": "info",
            "explanation": explanation,
            "options": options,
        })
    return notes


def _project_backlog_file(project: dict | None,
                          repo: Path | str | None = None) -> str | None:
    repo_path = (project or {}).get("repo_path") or (str(repo) if repo else "")
    if not repo_path:
        return None
    root = Path(str(repo_path))
    raw = (project or {}).get("backlog_path")
    candidate = None
    if isinstance(raw, str) and raw.strip():
        normalized = raw.strip().replace("\\", "/")
        if not normalized.startswith("/") and ".." not in Path(normalized).parts:
            candidate = root / normalized
    if candidate is None:
        candidate = root / "docs" / "operations" / "BACKLOG.md"
    try:
        return str(candidate) if candidate.is_file() else None
    except OSError:
        return None


def _mentor_coordinator_explain(project: dict | None,
                                repo: Path | str | None = None) -> dict:
    fallback = {
        "ok": False,
        "mode": "coordinator_explain_state",
        "read_only": True,
        "autonomy": False,
        "paused": False,
        "config": {},
        "counts": {"missions": 0, "active_missions": 0, "queued": 0,
                   "proposals": 0, "pending_proposals": 0,
                   "ready_for_pr": 0},
        "active_missions": [],
        "proposals": [],
        "cycles": [],
        "explanation": [
            "Sem estado do coordenador no contexto do mentor; nenhuma "
            "proposta a explicar."],
    }
    state_dir = (project or {}).get("state_dir")
    if not state_dir or not Path(str(state_dir)).is_dir():
        return fallback
    try:
        import coord_coordinator as coordinator
        data = coordinator.explain_state(
            state_path=str(Path(str(state_dir)) / "dispatcher" /
                           "state.json"),
            backlog_path=_project_backlog_file(project, repo))
    except Exception as exc:
        fallback["error"] = str(exc)
        fallback["explanation"] = [
            f"Explicação do coordenador indisponível: {exc}"]
        return fallback
    return data if isinstance(data, dict) else fallback


def mentor_brief(snap: dict, *, project: dict | None = None,
                 result: dict | None = None,
                 decisions: list[dict] | None = None,
                 config: dict | None = None,
                 ops_counts: dict | None = None,
                 coordinator_explain: dict | None = None) -> dict:
    """Construtor de fatos/contexto verificado para o mentor LLM.

    Consome result_summary, pending_decisions, config_status e ops_status,
    sanitiza segredos/paths absolutos do host e devolve context_sha256.
    Não chama LLM/rede, não altera estado/config e não executa ação.
    """
    if decisions is None:
        stored = snap.get("pending_decisions")
        if isinstance(stored, list):
            decisions = stored
        else:
            cfg_for_decisions = config if isinstance(config, dict) else None
            if cfg_for_decisions is None:
                cfg_for_decisions = snap.get("config_status")
            if not isinstance(cfg_for_decisions, dict):
                cfg_for_decisions = config_status(None, snap=snap)
            decisions = _decisions_from_snap(
                snap, allowed=True, config=cfg_for_decisions, dirty=[],
                project_id=(project or {}).get("id") or "")
    cfg = config if isinstance(config, dict) else snap.get("config_status")
    if not isinstance(cfg, dict):
        cfg = config_status(None, snap=snap)
    ops = ops_counts if isinstance(ops_counts, dict) else _ops_counts_from_snap(snap)
    attention = [d for d in decisions if _decision_is_attention(d)]
    info = [d for d in decisions if not _decision_is_attention(d)]
    info_notes = _mentor_info_notes(info)
    decision_details = []
    decision_options = []
    decision_what = []
    decision_why = []
    for decision in attention:
        explanation = _mentor_decision_explanation(decision)
        decision_details.append({
            "id": str(decision.get("id") or ""),
            "kind": str(decision.get("kind") or ""),
            "severity": str(decision.get("severity") or "warn"),
            "title": str(decision.get("title") or ""),
            "explanation": explanation["what"],
            "why": explanation["why"],
            "options": explanation["options"],
        })
        decision_what.append(explanation["what"])
        decision_why.append(explanation["why"])
        decision_options.extend(explanation["options"])
    result_data = result if isinstance(result, dict) else None
    result_what = ""
    result_why = ""
    result_options = []
    if result_data:
        verdict = result_data.get("verdict") or "sem veredito explícito"
        mission = result_data.get("mission_id") or "missão sem id"
        state_name = result_data.get("state") or "estado desconhecido"
        risk = result_data.get("risk") or "risco não registrado"
        profile = result_data.get("execution_profile") or "perfil não registrado"
        paths = ", ".join(str(p) for p in (result_data.get("paths") or []))
        diff_text = str(result_data.get("diff_stat") or "").strip()
        result_what = (
            f"Último resultado de {mission}: veredito {verdict} "
            f"(estado {state_name}, perfil {profile}, risco {risk}); "
            f"arquivos: {paths or '—'}.")
        if diff_text:
            result_what += f" Diff compacto: {diff_text}."
        result_why = (
            f"Decisão indicada pelo contrato: "
            f"{result_data.get('decision_hint') or 'revisar manualmente'}.")
        result_options = _mentor_result_options(result_data.get("verdict"))
    what_parts = []
    if result_what:
        what_parts.append(result_what)
    if decision_what:
        what_parts.append(" ".join(decision_what))
    elif not result_what:
        what_parts.append(
            "Não há decisões humanas pendentes nem resultado novo para "
            "explicar na Mesa de Decisões.")
    if info_notes:
        what_parts.append(
            f"Há {_pt_plural(len(info_notes),'aviso informativo não bloqueante','avisos informativos não bloqueantes')}.")
    why_parts = []
    if result_why:
        why_parts.append(result_why)
    why_parts.extend(decision_why)
    for note in info_notes:
        why_parts.append(note["explanation"])
    if not why_parts:
        why_parts.append(
            "Nada pendente: a fila e a configuração atual não exigem "
            "decisão humana agora.")
    options = []
    for option in [*result_options, *decision_options]:
        if option and option not in options:
            options.append(option)
    for note in info_notes:
        for option in note["options"]:
            if option not in options:
                options.append(option)
    if not options:
        options.append(
            "Inspecionar propostas/resultados no painel e decidir "
            "manualmente; nenhuma ação automática foi tomada.")
    if attention:
        headline = (
            f"{_pt_plural(len(attention),'decisão precisa','decisões precisam')} de decisão humana"
            + (f"; {_pt_plural(len(info_notes),'aviso informativo','avisos informativos')}." if info_notes else "."))
    elif info_notes:
        headline = (
            f"Nenhuma decisão pendente; {len(info_notes)} aviso(s) "
            "informativos — nada bloqueia a fila.")
    else:
        headline = "Nenhuma decisão pendente na Mesa de Decisões."
    dev = cfg.get("dev_window") if isinstance(cfg.get("dev_window"), dict) else {}
    mentor_cfg = cfg.get("mentor") if isinstance(cfg.get("mentor"), dict) \
        else {}
    cfg_summary = {
        "rotation_active": bool(cfg.get("rotation_active")),
        "default_model_ref": cfg.get("default_model_ref"),
        "dev_window_active": bool(dev.get("active")),
        "dev_window_until": dev.get("until"),
        "coordinator_auto_answer": bool(cfg.get("coordinator_auto_answer")),
        "question_timeout_seconds": cfg.get(
            "question_timeout_seconds", 900),
        "paused": bool(cfg.get("paused")),
        "daily_usage": cfg.get("daily_usage"),
        "mentor_enabled": bool(mentor_cfg.get("enabled")),
        "mentor_model_ref": mentor_cfg.get("model_ref")
        or DEFAULT_MENTOR_MODEL_REF,
        "mentor_max_messages_per_day": mentor_cfg.get(
            "max_messages_per_day", DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY),
        "mentor_max_tokens_per_day": mentor_cfg.get(
            "max_tokens_per_day", DEFAULT_MENTOR_MAX_TOKENS_PER_DAY),
    }
    ops_summary = {
        "queue": int(ops.get("queue") or 0),
        "proposals": int(ops.get("proposals") or 0),
        "escalations": int(ops.get("escalations") or 0),
        "dirty": int(ops.get("dirty") or 0),
    }
    coordinator_data = coordinator_explain if isinstance(
        coordinator_explain, dict) else _mentor_coordinator_explain(project)
    for proposal_item in (coordinator_data.get("proposals") or []):
        if not isinstance(proposal_item, dict):
            continue
        why_text = str(proposal_item.get("why") or "").strip()
        if why_text and why_text not in why_parts:
            why_parts.append(why_text)
    brief = {
        "headline": headline,
        "what_happened": " ".join(what_parts),
        "why": " ".join(why_parts),
        "options": options,
        "decisions": decision_details,
        "info_notes": info_notes,
        "result": result_data,
        "config": cfg_summary,
        "ops_status": ops_summary,
        "coordinator": coordinator_data,
    }
    try:
        import coord_mentor
        sanitized = coord_mentor.sanitize_context(brief)
        digest = coord_mentor.context_sha256(sanitized)
    except Exception:
        import hashlib
        sanitized = brief
        canonical = json.dumps(sanitized, ensure_ascii=False,
                               sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    sanitized["context_sha256"] = digest
    return sanitized


def _mentor_result_summary(snap: dict,
                           project: dict | None = None) -> dict | None:
    results = snap.get("results") or []
    if not results or not isinstance(results[0], dict):
        return None
    name = str(results[0].get("file") or "")
    state_dir = (project or {}).get("state_dir")
    if not name or not state_dir:
        return None
    safe_path, safe_name, error = _safe_result_path(name, Path(state_dir))
    if error or safe_path is None or not safe_path.is_file():
        return None
    return result_summary(safe_name, state_dir=Path(state_dir))


def _mentor_runtime(project: dict | None = None
                    ) -> tuple[dict, list[dict]]:
    fallback = {
        "ok": False, "enabled": False, "paused": False,
        "model_ref": DEFAULT_MENTOR_MODEL_REF,
        "limits": {
            "messages": DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY,
            "tokens": DEFAULT_MENTOR_MAX_TOKENS_PER_DAY,
            "timeout_seconds": DEFAULT_MENTOR_TIMEOUT_SECONDS,
        },
        "usage": {"date": "", "messages": 0, "tokens": 0},
        "remaining": {
            "messages": DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY,
            "tokens": DEFAULT_MENTOR_MAX_TOKENS_PER_DAY,
        },
        "blocked_reason": "Mentor LLM desligado (mentor_enabled=false)",
        "pending": None, "last_error": None,
        "session_id": None, "history_count": 0,
    }
    if not project or not project.get("state_dir") or not project.get("id"):
        return fallback, []
    root = Path(project["state_dir"])
    if not root.is_dir():
        return fallback, []
    try:
        import coord_mentor
        status = coord_mentor.status(root, project["id"])
        history = coord_mentor.read_history(root, project["id"])
        if not isinstance(status, dict):
            return fallback, []
        if not isinstance(history, list):
            history = []
        return status, history
    except Exception as exc:
        fallback["blocked_reason"] = f"mentor indisponível: {exc}"
        return fallback, []


def _mentor_status_meta_html(status: dict) -> str:
    limits = status.get("limits") if isinstance(
        status.get("limits"), dict) else {}
    usage = status.get("usage") if isinstance(
        status.get("usage"), dict) else {}
    enabled = bool(status.get("enabled"))
    paused = bool(status.get("paused"))
    blocked = status.get("blocked_reason") or ""
    if not enabled:
        badge = ('<span class="badge info" data-mentor-badge>'
                 'LLM desligado (opt-in)</span>')
    elif paused:
        badge = '<span class="badge warn" data-mentor-badge>LLM pausado</span>'
    else:
        badge = ('<span class="badge completed" data-mentor-badge>'
                 'LLM ligado</span>')
    model_ref = str(status.get("model_ref") or DEFAULT_MENTOR_MODEL_REF)
    messages_used = usage.get("messages") or 0
    tokens_used = usage.get("tokens") or 0
    messages_limit = limits.get("messages",
                                DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY)
    tokens_limit = limits.get("tokens",
                              DEFAULT_MENTOR_MAX_TOKENS_PER_DAY)
    timeout = limits.get("timeout_seconds",
                         DEFAULT_MENTOR_TIMEOUT_SECONDS)
    bits = [
        f'modelo <span class="mono">{_esc(model_ref)}</span>',
        f'mensagens hoje {_esc(_fmt_int_br(messages_used))}/'
        f'{_esc(_fmt_int_br(messages_limit))}',
        f'tokens {_esc(_compact_tokens(tokens_used))}/'
        f'{_esc(_compact_tokens(tokens_limit))}',
        f'timeout {_esc(timeout)}s',
    ]
    blocked_html = (f'<p class="mentor-blocked" data-mentor-blocked '
                    f'role="status">{_esc(blocked)}</p>'
                    if blocked else "")
    return (
        '<div class="mentor-status" data-mentor-status>'
        f'{badge}<p class="meta" data-mentor-usage>{" · ".join(bits)}</p>'
        f'{blocked_html}</div>')


def _mentor_history_html(history: list[dict]) -> str:
    if not history:
        return ('<p class="empty" data-mentor-empty>Nenhuma conversa ainda. '
                'Pergunte algo sobre os fatos consultados; o mentor só '
                'explica e sugere opções humanas.</p>')
    items = []
    for entry in history[-20:]:
        if not isinstance(entry, dict):
            continue
        question = _esc(entry.get("question") or "")
        answer = _esc(entry.get("answer") or "")
        meta_bits = []
        if entry.get("asked_at"):
            meta_bits.append(_esc(_local_time(entry.get("asked_at"))))
        if entry.get("model_ref"):
            meta_bits.append(
                f'<span class="mono">{_esc(entry.get("model_ref"))}</span>')
        if entry.get("tokens") is not None:
            meta_bits.append(f'{_esc(entry.get("tokens"))} tokens')
        if entry.get("context_sha256"):
            meta_bits.append(
                f'contexto <span class="mono">'
                f'{_esc(str(entry.get("context_sha256"))[:12])}</span>')
        meta = " · ".join(meta_bits)
        items.append(
            '<li class="mentor-entry" data-mentor-entry>'
            f'<p class="mentor-question"><b>Você:</b> {question}</p>'
            f'<p class="mentor-answer"><b>Mentor:</b> {answer}</p>'
            f'<p class="meta">{meta}</p></li>')
    return (f'<ol class="mentor-history" id="mentor-history" '
            f'data-mentor-history aria-live="polite">{"".join(items)}</ol>')


def _mentor_facts_html(brief: dict) -> str:
    digest = str(brief.get("context_sha256") or "")
    options = "".join(
        f'<li>{_esc(option)}</li>' for option in brief.get("options") or [])
    info_notes = "".join(
        f'<li>{_esc(note.get("explanation") or "")}</li>'
        for note in brief.get("info_notes") or []
        if isinstance(note, dict))
    ops = brief.get("ops_status") if isinstance(
        brief.get("ops_status"), dict) else {}
    coord = brief.get("coordinator") if isinstance(
        brief.get("coordinator"), dict) else {}
    coord_lines = "".join(
        f'<li>{_esc(line)}</li>'
        for line in (coord.get("explanation") or [])[:20]
        if isinstance(line, str))
    coord_block = ""
    if coord_lines:
        coord_block = (
            '<div class="mentor-block" data-mentor-coordinator-facts>'
            '<h5>Coordenador — explain_state (somente leitura)</h5>'
            f'<ul class="mentor-options">{coord_lines}</ul></div>')
    return (
        '<details class="mentor-facts" data-mentor-facts>'
        '<summary>Fatos consultados (contexto)</summary>'
        f'<p class="meta">context_sha256: <span class="mono" '
        f'data-mentor-context-sha>{_esc(digest)}</span></p>'
        f'<p><b>{_esc(brief.get("headline") or "")}</b></p>'
        f'<p><b>O que aconteceu:</b> {_esc(brief.get("what_happened") or "")}</p>'
        f'<p><b>Por quê:</b> {_esc(brief.get("why") or "")}</p>'
        f'{coord_block}'
        f'<div class="mentor-block"><h5>Opções humanas</h5>'
        f'<ul class="mentor-options">{options}</ul></div>'
        + (f'<div class="mentor-info-notes" data-mentor-info-notes>'
           f'<ul class="mentor-options">{info_notes}</ul></div>'
           if info_notes else "")
        + f'<p class="meta">Fila: {_esc(ops.get("queue") or 0)} · '
          f'Propostas: {_esc(ops.get("proposals") or 0)} · '
          f'Escalações: {_esc(ops.get("escalations") or 0)} · '
          f'Worktrees sujas: {_esc(ops.get("dirty") or 0)}</p>'
        '</details>')


def _mentor_intent_form_html(project: dict | None, snap: dict,
                             intents_count: int, *, allowed: bool) -> str:
    if not allowed:
        return ('<p class="hint" data-mentor-bridge-note>Projeto em modo '
                'somente leitura: a ponte com o coordenador está '
                'desabilitada.</p>')
    proposal_rows = [p for p in (snap.get("pending_proposals") or [])
                     if isinstance(p, dict)]
    proposal_options = ['<option value="">Nenhuma</option>']
    for proposal in proposal_rows:
        name = str(proposal.get("file") or "")
        if not name:
            continue
        data = proposal.get("data") if isinstance(
            proposal.get("data"), dict) else {}
        mission = data.get("mission") if isinstance(
            data.get("mission"), dict) else {}
        label = name
        if mission.get("mission_id"):
            label += f" · {mission.get('mission_id')}"
        proposal_options.append(
            f'<option value="{_esc(name)}">{_esc(label)}</option>')
    item_options = ['<option value="">Nenhum — usar proposta/missão</option>']
    repo_path = (project or {}).get("repo_path")
    if repo_path:
        try:
            for item_id, title in backlog_items(Path(repo_path)):
                item_options.append(
                    f'<option value="{_esc(item_id)}">'
                    f'{_esc(item_id)} — {_esc(title)}</option>')
        except Exception:
            pass
    count_html = ""
    if intents_count:
        count_html = (
            f'<p class="meta" data-mentor-intents-count>'
            f'{intents_count} {"intenção" if intents_count == 1 else "intenções"} aguardando encaminhamento na '
            'Mesa de Decisões.</p>')
    return (
        '<details class="mentor-bridge drawer-section" data-mentor-bridge="coordinator">'
        '<summary class="drawer-section-summary">Registrar intenção no coordenador</summary>'
        '<div class="drawer-section-body">'
        '<p class="hint">Cria um cartão na Mesa de Decisões. Nada é '
        'enfileirado sem clique humano de encaminhamento + aprovação.</p>'
        f'{count_html}'
        '<form method="post" action="/mentor-intent" class="mentor-form" '
        'data-mentor-intent-form>'
        '<div class="field"><label for="mentor-intent-text">Tema / ideia '
        'da conversa</label>'
        '<textarea id="mentor-intent-text" name="text" rows="2" '
        'maxlength="4000" required placeholder="Ex.: registrar a ideia '
        'discutida para o coordenador avaliar"></textarea></div>'
        '<div class="field"><label for="mentor-intent-proposal">Proposta '
        'existente (opcional)</label>'
        f'<select id="mentor-intent-proposal" name="proposal_file">'
        f'{"".join(proposal_options)}</select></div>'
        '<div class="field"><label for="mentor-intent-item">Item do backlog '
        '(opcional)</label>'
        f'<select id="mentor-intent-item" name="item_id">'
        f'{"".join(item_options)}</select></div>'
        '<div class="field"><label for="mentor-intent-paths">Escopo opcional '
        '— arquivos ou diretórios</label>'
        '<input id="mentor-intent-paths" name="paths" type="text" '
        'placeholder="ex.: docs/operations/X.md" autocomplete="off"></div>'
        '<p class="hint">Escolha proposta ou item do backlog (e escopo, se '
        'precisar). Sem alvo válido, o encaminhamento é recusado.</p>'
        '<div class="card-actions"><button type="submit" '
        'class="btn btn-sm btn-secondary">Salvar intenção na Mesa de '
        'Decisões</button></div></form></div></details>')


def _mentor_html(snap: dict, project: dict | None = None, *,
                 result: dict | None = None,
                 decisions: list[dict] | None = None,
                 config: dict | None = None,
                 ops_counts: dict | None = None,
                 brief: dict | None = None,
                 status: dict | None = None,
                 history: list[dict] | None = None) -> str:
    brief = brief or mentor_brief(
        snap, project=project, result=result, decisions=decisions,
        config=config, ops_counts=ops_counts)
    if status is None or history is None:
        status, history = _mentor_runtime(project)
    allowed = True if project is None else bool(
        (project.get("capabilities") or {}).get("actions"))
    intents = _mentor_intents_for_project(
        (project or {}).get("state_dir"),
        str((project or {}).get("id") or ""))
    blocked = str(status.get("blocked_reason") or "")
    disabled_attr = " disabled" if (blocked or not allowed) else ""
    placeholder = ("Ative mentor_enabled=true (opt-in) para conversar"
                   if not status.get("enabled")
                   else (blocked or "Ex.: explique a última decisão e as opções"))
    form_html = ""
    if allowed:
        clear_html = ""
        if status.get("session_id") or history or status.get("history_count"):
            clear_html = (
                '<form method="post" action="/mentor-clear" '
                'class="mentor-clear-form" data-mentor-clear '
                'data-confirm="Limpar a conversa do mentor? O histórico '
                'será arquivado sem apagar evidências." '
                'data-confirm-kind="">'
                '<button type="submit" class="btn btn-sm btn-secondary">'
                'Limpar conversa</button></form>')
        form_html = (
            '<form method="post" action="/mentor-ask" class="mentor-form" '
            'data-mentor-form>'
            '<div class="field"><label for="mentor-question">Pergunte ao '
            'mentor</label>'
            f'<textarea id="mentor-question" name="question" rows="2" '
            f'maxlength="4000" required{" disabled" if blocked or not allowed else ""} '
            f'placeholder="{_esc(placeholder)}" '
            'aria-describedby="mentor-hint"></textarea></div>'
            '<p class="hint" id="mentor-hint">Somente leitura: o mentor '
            'explica os fatos e sugere opções humanas; não aprova, não '
            'enfileira, não mergeia e não altera estado/config.</p>'
            + (f'<p class="mentor-blocked" data-mentor-blocked-note>'
               f'{_esc(blocked)}</p>' if blocked else "")
            + '<div class="card-actions"><button type="submit" '
              f'class="btn btn-sm"{disabled_attr}>Perguntar ao mentor</button>'
              '</div></form>' + clear_html)
    pending = status.get("pending")
    pending_html = ""
    if isinstance(pending, dict):
        pending_html = (
            '<p class="mentor-pending" data-mentor-pending '
            'aria-live="polite"><b>Mentor está pensando…</b> '
            f'{_esc(str(pending.get("question") or "")[:160])}</p>')
    last_error = status.get("last_error")
    error_html = ""
    if isinstance(last_error, dict) and last_error.get("error"):
        error_html = (
            '<p class="mentor-error" data-mentor-error role="status">'
            f'Último erro do mentor: {_esc(last_error.get("error"))}</p>')
    return (
        '<section class="mentor-panel" data-mentor-panel tabindex="-1" '
        'data-mentor-mode="llm_read_only" aria-labelledby="mentor-title">'
        '<p class="hint">Somente leitura: explica fatos verificáveis e sugere opções; '
        'não aprova, não enfileira, não mergeia e não altera estado/config.</p>'
        f'{_mentor_status_meta_html(status)}'
        f'{pending_html}{error_html}'
        f'{_mentor_history_html(history)}'
        f'{form_html}'
        f'{_mentor_intent_form_html(project, snap, len(intents), allowed=allowed)}'
        f'{_mentor_facts_html(brief)}'
        '</section>')




def _ops_drawer_body_html(snap: dict, project: dict | None = None) -> str:
    """Parte pesada do drawer Operação (lazy-load): missões e resultados."""
    project = project if isinstance(project, dict) else {}
    project_id = str(project.get("id") or "")
    missions = _missions_html(snap)
    missions_tools = _missions_tools(snap)
    results = _results_html(snap, project_id)
    mission_count = len(snap.get("missions") or [])
    results_count = len(snap.get("results") or [])
    return f"""
  <section class="panel history-panel">
   <details data-persist-key="missions">
    <summary>Missões <span class="pill" id="missions-count">{mission_count}</span></summary>
    {missions_tools}
    <div id="missions-region" data-region="missions">{missions}</div>
   </details>
  </section>
  <section class="panel history-panel">
   <details data-persist-key="results">
    <summary>Resultados recentes <span class="pill" id="results-count">{results_count}</span></summary>
    <div id="results-region" data-region="results">{results}</div>
   </details>
  </section>"""


def _timeline_drawer_body_html(snap: dict, project: dict | None = None) -> str:
    timeline_data = _timeline_events_for_page(snap, project)
    return _timeline_drawer_html(timeline_data)

def _attention_html(snap: dict, project: dict | None = None, *,
                    include_decisions: bool = True) -> str:
    allowed = True if project is None else bool(
        (project.get("capabilities") or {}).get("actions"))
    decisions = snap.get("pending_decisions")
    if not isinstance(decisions, list):
        cfg = snap.get("config_status")
        if not isinstance(cfg, dict):
            cfg = config_status(None, snap=snap)
        decisions = _decisions_from_snap(
            snap, allowed=allowed, config=cfg, dirty=[],
            project_id=(project or {}).get("id") or "")
    blocks = []
    if include_decisions:
        blocks.append(_decisions_block(snap, decisions, allowed=allowed))
    # Perguntas foram dobradas em "O que precisa de mim agora" (sem
    # duplicidade com a caixa antiga); na página do projeto a Mesa de
    # Decisões vive na zona própria da sala (include_decisions=False).
    if snap.get("pending_proposals"):
        blocks.append(_proposal_block(snap))
    if snap.get("escalations"):
        blocks.append(_escalation_block(snap))
    limited = [m for m in (snap.get("missions") or [])
               if m.get("state") in _LIMITED_STATES]
    if limited:
        blocks.append(_limited_block(snap))
    if not blocks:
        return ""
    total = (len(decisions) if include_decisions else 0) + len(limited)
    if not include_decisions:
        total += (len(snap.get("pending_proposals") or [])
                  + len(snap.get("escalations") or []))
    pill = (f'<span class="pill {"warn" if total else "ok"}">'
            f'{_pt_plural(total,'pendente','pendentes')}</span>')
    return (
        '<section class="panel attention" aria-labelledby="attention-title">'
        '<div class="section-head"><h2 id="attention-title">Precisa de atenção</h2>'
        f'{pill}</div><div class="attention-grid">{"".join(blocks)}</div>'
        '</section>')


def _budget_html(snap: dict) -> str:
    usage = snap.get("usage") or {}
    auto = snap.get("auto_config") or {}
    coord = snap.get("coordinator_config") or {}
    paused = bool(snap.get("paused"))
    queue_len = len(snap.get("pending_queue") or [])
    missions_value = usage.get("missions") or 0
    missions_limit = auto.get("max_missions_per_day") or 0
    tokens_value = usage.get("tokens") or 0
    tokens_limit = auto.get("max_tokens_per_day") or 0
    paid_value = usage.get("paid_cost") or 0
    paid_limit = auto.get("max_paid_cost_per_day") or 0
    meters = [
        _meter("Missões hoje", missions_value, missions_limit,
               f"{_fmt_int_br(missions_value)} / {_fmt_int_br(missions_limit) if missions_limit else '—'}",
               f"{_fmt_int_br(missions_value)} de {_fmt_int_br(missions_limit)} missões hoje"),
        _meter("Tokens", tokens_value, tokens_limit,
               f"{_compact_tokens(tokens_value)} / {_compact_tokens(tokens_limit) if tokens_limit else '—'}",
               f"{_fmt_int_br(tokens_value)} de {_fmt_int_br(tokens_limit)} tokens"),
        _meter("Pago", paid_value, paid_limit,
               f"{_fmt_brl(paid_value)} / {_fmt_brl(paid_limit) if paid_limit else '—'}",
               f"{_fmt_brl(paid_value)} de {_fmt_brl(paid_limit)} pagos"),
    ]
    cycle_limit = coord.get("max_missions_per_cycle")
    cycle_tokens = coord.get("max_tokens_per_cycle")
    cycle_title_bits = []
    if cycle_limit:
        cycle_title_bits.append(f"{cycle_limit} missões")
    if cycle_tokens:
        cycle_title_bits.append(f"{_fmt_int_br(cycle_tokens)} tokens")
    cycle_title = ("Limites do ciclo: " + " · ".join(cycle_title_bits)
                   if cycle_title_bits else "")
    cycle_chip = (f'<span class="chip" title="{_esc(cycle_title)}">ciclo '
                  f'<b>{_esc(cycle_limit or "—")} missões</b></span>')
    queue_chip = (f'<span class="chip">fila <b>{queue_len} aguardando</b></span>')
    paused_note = ('<div class="paused-note" role="status">Fila pausada — '
                   'nenhuma nova missão será iniciada até você retomar.</div>'
                   if paused else "")
    action = (
        '<form method="post" action="/resume">'
        '<button type="submit" class="btn btn-sm btn-success">Retomar fila</button>'
        '</form>' if paused else
        '<form method="post" action="/pause">'
        '<button type="submit" class="btn btn-sm btn-warn">Pausar fila</button>'
        '</form>')
    return (
        '<section class="panel" aria-labelledby="budget-title">'
        '<div class="section-head"><h2 id="budget-title">Orçamento e fila</h2>'
        f'<span class="pill {"warn" if paused else "ok"}">'
        f'{"Fila pausada" if paused else "Fila ativa"}</span></div>'
        f'<div class="budget-grid">{"".join(meters)}</div>'
        f'<div class="budget-foot">{cycle_chip}{queue_chip}</div>'
        f'{paused_note}'
        f'<div class="budget-actions">{action}</div></section>')


def _backlog_html(repo: Path | None = None) -> str:
    items = backlog_items(repo or REPO)
    if items:
        options = "".join(
            f'<option value="{_esc(item)}">{_esc(item)} — {_esc(title)}</option>'
            for item, title in items)
        selector = (f'<select id="start-item" name="item" required>{options}</select>')
        summary = (f'<p class="hint" id="start-item-summary">'
                   f'{_esc(items[0][0])} — {_esc(items[0][1])}</p>')
        button_attrs = 'type="submit" class="btn"'
    else:
        selector = ('<select id="start-item" name="item" required disabled>'
                    '<option value="">Nenhum item pronto no backlog</option>'
                    '</select>')
        summary = ('<p class="hint" id="start-item-summary" data-backlog-empty>'
                   'Nenhum item pronto no backlog</p>')
        button_attrs = 'type="submit" class="btn" disabled'
    return (
        '<section class="panel backlog-panel" aria-labelledby="backlog-title">'
        '<h2 id="backlog-title">Começar item do backlog</h2>'
        '<form method="post" action="/start-item" id="start-form">'
        '<div class="field"><label for="start-item">Item do backlog</label>'
        f'{selector}{summary}</div>'
        '<div class="field"><label for="start-paths">Escopo opcional — '
        'arquivos ou diretórios</label>'
        '<input id="start-paths" name="paths" type="text" '
        'placeholder="ex.: app/src/Foo.kt lib/Bar.kt" autocomplete="off">'
        '<p class="hint">Separe por espaço. Deixe vazio para usar o escopo '
        'padrão do item.</p></div>'
        '<div class="field"><label for="start-guided">'
        '<input type="checkbox" id="start-guided" name="guided" value="1"> '
        'Teste guiado em aparelho real (perguntas ao vivo)</label>'
        '<p class="hint">Missão guiada (A34): não edita arquivos; usa '
        'device gate e pergunta pelo cartão do painel.</p></div>'
        f'<div class="form-actions"><button {button_attrs}>'
        'Começar missão</button></div></form></section>')


def _missions_tools(snap: dict) -> str:
    missions = snap.get("missions") or []
    if not missions:
        return ""
    states = []
    for mission in missions:
        state = str(mission.get("state") or "")
        if state and state not in states:
            states.append(state)
    options = ['<option value="">Todos os estados</option>']
    options.extend(
        f'<option value="{_esc(state)}">{_esc(_state_label(state))}</option>'
        for state in states)
    return (
        '<div class="table-tools">'
        '<div class="field"><label for="missions-filter">Buscar</label>'
        '<input id="missions-filter" type="search" autocomplete="off" '
        'placeholder="Missão, agente, modelo ou motivo…"></div>'
        '<div class="field state"><label for="missions-state">Estado</label>'
        f'<select id="missions-state">{"".join(options)}</select></div>'
        f'<span class="filter-count" id="missions-shown" aria-live="polite">'
        f'Mostrando {len(missions)} de {len(missions)}</span></div>')


def _missions_html(snap: dict) -> str:
    missions = snap.get("missions") or []
    rows = []
    for mission in missions:
        mid = str(mission.get("mission_id") or "")
        raw_state = str(mission.get("state") or "")
        state_label = _state_label(raw_state)
        when = str(mission.get("when") or "")
        when_html = (f'<time datetime="{_esc(when)}" title="{_esc(when)}">'
                     f'{_esc(_local_time(when))}</time>')
        if mission.get("session_id"):
            mid_html = (f'<button type="button" class="link-btn mono" '
                        f'data-live-mission="{_esc(mid)}" '
                        f'title="Abrir sessão ao vivo">{_esc(mid)}</button>')
        else:
            mid_html = f'<span class="mono">{_esc(mid)}</span>'
        agent = mission.get("agent") or "—"
        attempt = mission.get("attempt")
        agent_text = f"{agent} · {attempt if attempt is not None else '—'}"
        model = str(mission.get("model") or "—")
        reason = str(mission.get("block_reason") or "")
        if len(reason) > 90:
            reason_html = (
                f'<span class="reason-short" title="{_esc(reason)}">'
                f'{_esc(_shorten(reason, 90))}</span>'
                f'<details class="reason-details"><summary>Ver motivo completo</summary>'
                f'<div class="reason-full">{_esc(reason)}</div></details>')
        else:
            reason_html = _esc(reason)
        actions = []
        if raw_state in _LIMITED_STATES:
            confirm = _resume_confirm(mid)
            actions.append(
                f'<form method="post" action="/resume-mission" '
                f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
                f'<input type="hidden" name="mission_id" value="{_esc(mid)}">'
                f'<button type="submit" class="btn btn-sm btn-warn">Retomar</button>'
                f'</form>')
        if raw_state in _DISCARDABLE_STATES:
            discard_confirm = (f"Descartar a missão {mid}? Ela será "
                               "encerrada sem resultado e não será reexecutada.")
            actions.append(
                f'<form method="post" action="/discard-mission" '
                f'data-confirm="{_esc(discard_confirm)}" data-confirm-kind="danger">'
                f'<input type="hidden" name="mission_id" value="{_esc(mid)}">'
                f'<button type="submit" class="btn btn-sm btn-danger fechar">Descartar</button>'
                f'</form>')
        result_path = str(mission.get("result_file") or "")
        result_name = Path(result_path).name if result_path else ""
        if result_name and result_name.endswith(".md"):
            actions.append(
                f'<button type="button" class="btn btn-sm btn-secondary" '
                f'data-result-file="{_esc(result_name)}">Resultado</button>')
        action = (f'<div class="row-actions">{"".join(actions)}</div>'
                  if actions else "")
        search = " ".join(str(x) for x in (
            mid, agent, model, raw_state, state_label, reason) if x)
        search = " ".join(search.split()).lower()
        rows.append(
            f'<tr data-mission-row data-state="{_esc(raw_state)}" '
            f'data-search="{_esc(search)}">'
            f'<td class="nowrap">{when_html}</td><td>{mid_html}</td>'
            f'<td>{_state_badge(raw_state)}</td>'
            f'<td class="nowrap">{_esc(agent_text)}</td>'
            f'<td class="mono">{_esc(model)}</td>'
            f'<td class="motivo">{reason_html}</td>'
            f'<td class="nowrap">{action}</td></tr>')
    if rows:
        body = ("".join(rows) +
                '<tr id="missions-empty" hidden><td colspan="7" class="empty">'
                'Nenhuma missão corresponde ao filtro.</td></tr>')
    else:
        body = ('<tr><td colspan="7" class="empty">'
                'Nenhuma missão registrada ainda.</td></tr>')
    return (
        '<div class="table-wrap"><table class="missions-table">'
        '<caption class="sr-only">Missões registradas</caption>'
        '<thead><tr><th scope="col">Quando</th><th scope="col">Missão</th>'
        '<th scope="col">Estado</th><th scope="col">Agente · tent.</th>'
        '<th scope="col">Modelo</th><th scope="col">Motivo</th>'
        '<th scope="col">Ação</th></tr></thead>'
        f'<tbody>{body}</tbody></table></div>')


def _results_html(snap: dict, project_id: str = "") -> str:
    results = snap.get("results") or []
    if not results:
        return '<p class="empty">Nenhum resultado ainda.</p>'
    project_attr = (f' data-result-project="{_esc(project_id)}"'
                    if project_id else "")
    rows = "".join(
        f'<tr><td><button type="button" class="link-btn mono" '
        f'data-result-file="{_esc(result.get("file") or "")}"{project_attr} '
        f'title="Abrir resultado">{_esc(result.get("file") or "")}</button></td>'
        f'<td>{_verdict_badge(result.get("verdict_line"))} '
        f'<span>{_esc(result.get("verdict_line") or "—")}</span></td></tr>'
        for result in results)
    return (
        '<div class="table-wrap"><table class="results-table">'
        '<caption class="sr-only">Resultados recentes</caption>'
        '<thead><tr><th scope="col">Resultado</th>'
        '<th scope="col">Veredito</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></div>')


def _ci_badge(ci) -> tuple[str, bool]:
    text = str(ci or "")
    lower = text.lower()
    if "verde" in lower:
        return ('<span class="ci green"><span class="dot" aria-hidden="true"></span>verde</span>',
                True)
    if "vermelho" in lower:
        return ('<span class="ci red"><span class="dot" aria-hidden="true"></span>vermelho</span>',
                False)
    if "rodando" in lower:
        return ('<span class="ci running"><span class="dot" aria-hidden="true"></span>rodando</span>',
                False)
    if "sem ci" in lower:
        return ('<span class="ci none"><span class="dot" aria-hidden="true"></span>sem CI</span>',
                True)
    return (f'<span class="ci none"><span class="dot" aria-hidden="true"></span>'
            f'{_esc(text or "desconhecido")}</span>', False)


def _prs_html(snap: dict) -> str:
    prs = snap.get("open_prs") or []
    if not prs:
        return ""
    else:
        cards = []
        for pr in prs:
            number = pr.get("number")
            title = str(pr.get("title") or "")
            url = str(pr.get("url") or "")
            ci_html, can_merge = _ci_badge(pr.get("ci"))
            merge_action = (
                f'<form method="post" action="/merge" '
                f'data-confirm="{_esc(f"Fazer merge do PR #{number} — {title}?")}" '
                f'data-confirm-kind="">'
                f'<input type="hidden" name="pr_url" value="{_esc(url)}">'
                f'<button type="submit" class="btn btn-sm btn-success">Fazer merge</button>'
                f'</form>' if can_merge else
                '<span class="hint">Merge aguarda CI</span>')
            close_confirm = (f"Fechar o PR #{number} sem fazer merge? "
                             "Isso encerra o PR no GitHub, sem apagar a branch.")
            close_action = (
                f'<form method="post" action="/close-pr" '
                f'data-confirm="{_esc(close_confirm)}" data-confirm-kind="danger">'
                f'<input type="hidden" name="pr_url" value="{_esc(url)}">'
                f'<button type="submit" class="btn btn-sm btn-danger fechar">'
                f'Fechar PR</button></form>')
            cards.append(
                f'<li class="item-card"><div class="item-main">'
                f'<div class="item-title"><a href="{_esc(url)}" target="_blank" '
                f'rel="noopener">#{_esc(number)}</a> <span>{_esc(title)}</span></div>'
                f'<div class="item-meta">{ci_html}'
                f'<span>PR aberto</span></div></div>'
                f'<div class="item-actions">{merge_action}{close_action}</div></li>')
        body = f'<ul class="card-list">{"".join(cards)}</ul>'
    return (
        '<section class="panel" aria-labelledby="prs-title">'
        f'<div class="section-head"><h2 id="prs-title">PRs abertos '
        f'<span class="pill">{len(prs)}</span></h2></div>{body}</section>')


# ---------------------------------------------------------------------------
# Registro de projetos e agregação multi-projeto (Passo 1/2/3)
# ---------------------------------------------------------------------------

_PROJECT_COLORS = (
    "#3b82f6", "#10b981", "#a855f7", "#f59e0b", "#ec4899", "#06b6d4",
)
_GITHUB_COUNT_CACHE = {}


def _panel_config_path() -> Path:
    raw = os.environ.get(
        "BETTER_TALKER_PANEL_CONFIG",
        str(Path.home() / ".config" / "better-talker" / "panel-projects.json"))
    return Path(raw).expanduser()


def _fallback_registry(error: str | None = None) -> dict:
    project = {
        "id": "better-talker",
        "name": "Better Talker",
        "monogram": "BT",
        "color": "#3b82f6",
        "repo_path": str(REPO),
        "github": DEFAULT_GITHUB_REPO,
        "state_dir": str(STATE_DIR),
        "backlog_path": "docs/operations/BACKLOG.md",
        "capabilities": {"automation": True, "actions": True, "budget": True},
        "unavailable_reason": "",
    }
    registry = {
        "version": 1,
        "default_project": "better-talker",
        "projects": [project],
        "source": "fallback",
    }
    if error:
        registry["config_error"] = error
    return registry


def _validate_registry(data) -> dict:
    import re
    if not isinstance(data, dict):
        raise ValueError("configuração de projetos inválida")
    raw_projects = data.get("projects")
    if not isinstance(raw_projects, list) or not raw_projects:
        raise ValueError("configuração sem projetos")
    default_id = str(data.get("default_project") or "")
    projects = []
    seen = set()
    for index, raw in enumerate(raw_projects):
        if not isinstance(raw, dict):
            raise ValueError("projeto inválido na configuração")
        project_id = str(raw.get("id") or "").strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", project_id):
            raise ValueError(f"id de projeto inválido: {project_id!r}")
        if project_id in seen:
            raise ValueError(f"id de projeto duplicado: {project_id}")
        seen.add(project_id)
        name = str(raw.get("name") or "").strip()
        if not name:
            raise ValueError(f"projeto sem nome: {project_id}")
        repo_raw = raw.get("repo_path")
        if not isinstance(repo_raw, str) or not repo_raw.strip():
            raise ValueError(f"projeto sem repo_path: {project_id}")
        repo_path = str(Path(repo_raw).expanduser())
        state_raw = raw.get("state_dir")
        state_dir = None
        if state_raw not in (None, ""):
            if not isinstance(state_raw, str):
                raise ValueError(f"state_dir inválido: {project_id}")
            state_dir = str(Path(state_raw).expanduser())
        backlog = raw.get("backlog_path")
        if backlog not in (None, ""):
            backlog = str(backlog)
            if ".." in Path(backlog).parts:
                raise ValueError(f"backlog_path inválido: {project_id}")
        else:
            backlog = None
        color = str(raw.get("color") or _PROJECT_COLORS[index % len(_PROJECT_COLORS)])
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = _PROJECT_COLORS[index % len(_PROJECT_COLORS)]
        monogram = str(raw.get("monogram") or "").strip().upper()
        if not monogram:
            monogram = "".join(part[0] for part in name.split()[:2]).upper() or "P"
        monogram = monogram[:3]
        caps_raw = raw.get("capabilities") if isinstance(raw.get("capabilities"), dict) else {}
        capabilities = {
            "automation": bool(caps_raw.get("automation")),
            "actions": bool(caps_raw.get("actions")),
            "budget": bool(caps_raw.get("budget")),
        }
        if not capabilities["automation"]:
            capabilities["actions"] = False
            capabilities["budget"] = False
        projects.append({
            "id": project_id,
            "name": name,
            "monogram": monogram,
            "color": color,
            "repo_path": repo_path,
            "github": str(raw.get("github") or ""),
            "state_dir": state_dir,
            "backlog_path": backlog,
            "capabilities": capabilities,
            "unavailable_reason": str(raw.get("unavailable_reason") or ""),
        })
    if not default_id or default_id not in seen:
        raise ValueError("default_project não existe na configuração")
    return {
        "version": int(data.get("version") or 1),
        "default_project": default_id,
        "projects": projects,
        "source": "file",
    }


def load_projects(config_path: Path | str | None = None) -> dict:
    path = Path(config_path).expanduser() if config_path else _panel_config_path()
    if not path.is_file():
        return _fallback_registry()
    data = _read_json(path)
    if data is None:
        raise ValueError("não foi possível ler a configuração de projetos")
    return _validate_registry(data)


def safe_load_projects(config_path: Path | str | None = None) -> dict:
    try:
        return load_projects(config_path)
    except ValueError as exc:
        return _fallback_registry(str(exc))


def get_project(registry: dict, project_id: str | None) -> dict | None:
    wanted = project_id or registry.get("default_project")
    for project in registry.get("projects") or []:
        if project.get("id") == wanted:
            return project
    return None


def _run_git(repo: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=5)
        if out.returncode != 0:
            return None
        return out.stdout
    except Exception:
        return None


def _repo_summary(project: dict) -> dict:
    repo = Path(project["repo_path"])
    result = {
        "branch": None, "dirty": None, "ahead": None, "behind": None,
        "last_commit": None, "open_prs": None, "open_issues": None,
        "exists": repo.is_dir(), "error": None,
    }
    if not repo.is_dir():
        result["error"] = "repositório não encontrado"
        return result
    status = _run_git(repo, "status", "--porcelain=v1", "-b")
    if status is not None:
        lines = status.splitlines()
        if lines:
            header = lines[0]
            if header.startswith("## "):
                header = header[3:]
            branch_part = header.split("...")[0].split(" ")[0]
            result["branch"] = branch_part or None
            if "[ahead " in header:
                try:
                    piece = header.split("[ahead ", 1)[1].split("]", 1)[0]
                    if "behind " in piece:
                        ahead, behind = piece.split(", behind ", 1)
                    else:
                        ahead, behind = piece, "0"
                    result["ahead"] = int(ahead.split()[0])
                    result["behind"] = int(behind.split()[0])
                except Exception:
                    pass
            result["dirty"] = max(0, len(lines) - 1)
    log = _run_git(repo, "log", "-1", "--format=%h|%cI|%s")
    if log and log.strip():
        parts = log.strip().split("|", 2)
        result["last_commit"] = {
            "sha": parts[0] if len(parts) > 0 else "",
            "date": parts[1] if len(parts) > 1 else "",
            "subject": parts[2] if len(parts) > 2 else "",
        }
    return result


def _github_counts(project: dict) -> tuple[int | None, int | None]:
    slug = project.get("github") or ""
    if not slug:
        return None, None
    def load():
        prs = None
        issues = None
        try:
            out = subprocess.run(
                ["gh", "pr", "list", "--repo", slug, "--state", "open",
                 "--json", "number", "--limit", "100"],
                capture_output=True, text=True, timeout=10)
            if out.returncode == 0:
                prs = len(json.loads(out.stdout or "[]"))
        except Exception:
            pass
        try:
            out = subprocess.run(
                ["gh", "issue", "list", "--repo", slug, "--state", "open",
                 "--json", "number", "--limit", "100"],
                capture_output=True, text=True, timeout=10)
            if out.returncode == 0:
                issues = len(json.loads(out.stdout or "[]"))
        except Exception:
            pass
        return (prs, issues)
    value = _bg_cached(_GITHUB_COUNT_CACHE, slug, 300.0, load)
    if isinstance(value, tuple) and len(value) == 2:
        return value
    return None, None


def _project_snapshot(project: dict) -> dict | None:
    caps = project.get("capabilities") or {}
    state_dir = project.get("state_dir")
    if not caps.get("automation") or not state_dir:
        return None
    path = Path(state_dir)
    if not path.is_dir():
        return None
    return snapshot(
        path, repo_slug=project.get("github") or "",
        allowed_actions=bool((project.get("capabilities") or {}).get(
            "actions")),
        project_id=project["id"])


def _parse_iso(value):
    try:
        dt = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except Exception:
        return None


def _age_seconds(value) -> int | None:
    if isinstance(value, (int, float)) and value > 0:
        return max(0, int(datetime.datetime.now(datetime.timezone.utc).timestamp() - value))
    dt = _parse_iso(value)
    if not dt:
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    return max(0, int((now - dt).total_seconds()))


def _elapsed_seconds(mission: dict | None) -> int | None:
    if not mission:
        return None
    started = mission.get("dispatched_at") or mission.get("updated_at")
    dt = _parse_iso(started)
    if not dt:
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    return max(0, int((now - dt).total_seconds()))


def _panel_configured_workers(state_dir: Path) -> int:
    for path in (state_dir / "dispatcher" / "auto.json",
                 state_dir / "auto.json"):
        data = _read_json(path)
        if isinstance(data, dict):
            value = data.get("workers", 1)
            if isinstance(value, int) and not isinstance(value, bool) \
                    and 1 <= value <= 8:
                return value
            return 1
    return 1


def _seat_key(worktree) -> str | None:
    try:
        path = Path(str(worktree or ""))
        base = path.name
    except Exception:
        return None
    if path.parent.name != "worktrees":
        return None
    return base if base.startswith("worker-") else None


def _panel_leases(state_dir: Path) -> dict:
    data = _read_json(state_dir / "worktrees" / "seat-leases.json")
    return data if isinstance(data, dict) else {}


def _seat_worktree_status(state_dir: Path, seat_id: str) -> dict:
    try:
        import coord_ops
        return coord_ops.worktree_git_status(
            Path(state_dir) / "worktrees" / seat_id)
    except Exception:
        return {"dirty": False, "dirty_files": [], "dirty_count": 0}


SEAT_DOSSIER_MAX_ITEMS = 12
SEAT_DOSSIER_MAX_CHARS = 12_000
SEAT_DOSSIER_SOURCES = ["state.json", "results/", "proposals/",
                        "approvals.jsonl"]


def _dossier_fallback_clean(value, depth: int = 0):
    if depth > 10:
        return "<limite>"
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            low = str(key or "").lower()
            if any(part in low for part in
                   ("password", "passwd", "credential", "secret",
                    "api_key", "apikey", "authorization")) or \
                    low in ("pw", "token", "auth"):
                continue
            out[str(key)] = _dossier_fallback_clean(item, depth + 1)
        return out
    if isinstance(value, list):
        return [_dossier_fallback_clean(item, depth + 1)
                for item in value[:100]]
    if isinstance(value, tuple):
        return [_dossier_fallback_clean(item, depth + 1)
                for item in value[:100]]
    if isinstance(value, str):
        text = re.sub(
            r"/(?:home|Users|root|tmp|var|etc|opt|usr|srv|mnt|media|proc|sys|dev)/"
            r"[^\s,;)\]}\"'`]+", "<caminho-absoluto>", value)
        text = re.sub(r"(?i)\b(password|passwd|pw|token|credential|secret|"
                      r"api[_-]?key)\s*[:=]\s*\S+", "<redigido>", text)
        return text[:4000]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _dossier_fallback_clean(str(value), depth + 1)


def _dossier_sanitize(value):
    try:
        import coord_mentor
        return coord_mentor.sanitize_context(value)
    except Exception:
        return _dossier_fallback_clean(value)


def _dossier_model_ref(mission: dict) -> str | None:
    model = mission.get("model")
    if isinstance(model, dict):
        model = model.get("ref") or model.get("model_id")
    model = model or mission.get("model_ref")
    return str(model) if model else None


def seat_dossier(state_dir: Path = STATE_DIR, seat_id: str = "", *,
                 project_id: str = "") -> dict:
    """Dossiê de memória do assento: somente leitura e determinístico.

    Deriva de state.json, results/ (+vereditos), proposals/ e
    approvals.jsonl; não cria <state>/memory/, não grava nada, não chama
    LLM. Itens e tamanho são limitados; segredos e paths absolutos do
    host são sanitizados. O digest identifica o conteúdo derivado.
    """
    root = Path(state_dir)
    seat = str(seat_id or "").strip()
    if not re.fullmatch(r"worker-[1-9][0-9]*", seat):
        return {"ok": False, "error": "assento inválido"}
    state = _read_json(root / "dispatcher" / "state.json")
    state = state if isinstance(state, dict) else {}
    raw_missions = state.get("missions")
    raw_missions = raw_missions if isinstance(raw_missions, dict) else {}
    seat_missions = []
    for mid, record in raw_missions.items():
        if not isinstance(record, dict):
            continue
        if _seat_key(record.get("worktree")) != seat:
            continue
        when = (record.get("finished_at") or record.get("dispatched_at")
                or record.get("updated_at") or "")
        seat_missions.append((str(mid), when, record))
    seat_missions.sort(key=lambda item: (str(item[1]), item[0]), reverse=True)
    seat_mission_ids = {mid for mid, _when, _record in seat_missions}

    mission_rows: list[dict] = []
    result_rows: list[dict] = []
    verdicts: dict[str, int] = {}
    results_total = 0
    seen_results: set[tuple[str, str]] = set()
    for mid, when, record in seat_missions:
        role = _mission_role(record)
        result_name = ""
        raw_result = record.get("result_file")
        if raw_result:
            result_name = Path(str(raw_result)).name
        verdict = None
        if result_name:
            results_total += 1
            safe_path, safe_name, error = _safe_result_path(result_name, root)
            if not error and safe_path is not None and safe_path.is_file():
                try:
                    text = safe_path.read_text(encoding="utf-8",
                                               errors="replace")[:50000]
                except OSError:
                    text = ""
                verdict = _result_verdict(text)
                if verdict:
                    verdicts[verdict] = verdicts.get(verdict, 0) + 1
        if len(mission_rows) < 6:
            mission_rows.append({
                "kind": "mission",
                "date": str(when or ""),
                "mission_id": mid,
                "state": record.get("state"),
                "agent": record.get("agent"),
                "role": role["role"],
                "role_label": role["role_label"],
                "task_type": record.get("task_type"),
                "model_ref": _dossier_model_ref(record),
                "paths": list(record.get("paths") or [])
                if isinstance(record.get("paths"), list) else [],
                "result_file": result_name or None,
                "verdict": verdict,
            })
            if result_name:
                key = (mid, result_name)
                if key not in seen_results:
                    seen_results.add(key)
                    result_rows.append({
                        "kind": "result",
                        "date": str(when or ""),
                        "mission_id": mid,
                        "role": role["role"],
                        "role_label": role["role_label"],
                        "file": result_name,
                        "verdict": verdict,
                    })
    # propostas relevantes (pendentes em proposals/)
    proposals_rows: list[dict] = []
    proposals_total = 0
    proposals_dir = root / "proposals"
    queue_ids: set[str] = set()
    queue_dir = root / "queue"
    if queue_dir.is_dir():
        try:
            for path in sorted(queue_dir.glob("*.json")):
                data = _read_json(path)
                if isinstance(data, dict) and data.get("mission_id"):
                    queue_ids.add(str(data["mission_id"]))
        except OSError:
            pass
    if proposals_dir.is_dir():
        try:
            proposal_files = sorted(proposals_dir.glob("*.json"))
        except OSError:
            proposal_files = []
        for path in proposal_files:
            data = _read_json(path)
            if not isinstance(data, dict):
                continue
            mission = data.get("mission") if isinstance(
                data.get("mission"), dict) else {}
            mid = str(mission.get("mission_id") or "")
            if mid not in seat_mission_ids and \
                    _seat_key(mission.get("worktree")) != seat:
                continue
            proposals_total += 1
            if len(proposals_rows) >= 5:
                continue
            coord = mission.get("coordinator") if isinstance(
                mission.get("coordinator"), dict) else {}
            role = _mission_role(mission)
            try:
                date = datetime.datetime.fromtimestamp(
                    path.stat().st_mtime,
                    tz=datetime.timezone.utc).isoformat(timespec="seconds")
            except OSError:
                date = ""
            status = "pending"
            if mid in raw_missions:
                status = "already_registered"
            elif mid in queue_ids:
                status = "queued"
            proposals_rows.append({
                "kind": "proposal",
                "date": date,
                "file": path.name,
                "action": data.get("action"),
                "status": status,
                "mission_id": mid,
                "item_id": str(coord.get("item_id")
                               or mission.get("item_id") or ""),
                "stage": str(coord.get("stage")
                             or mission.get("task_type") or ""),
                "role": role["role"],
                "role_label": role["role_label"],
                "risk": mission.get("risk"),
            })
    # auditoria recente relevante ao assento
    approvals_rows: list[dict] = []
    approvals_total = 0
    audit_path = root / "approvals.jsonl"
    if audit_path.is_file():
        try:
            lines = audit_path.read_text(encoding="utf-8",
                                         errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            row_mid = str(row.get("mission_id") or "")
            row_mids = row.get("mission_ids") if isinstance(
                row.get("mission_ids"), list) else []
            relevant = row_mid in seat_mission_ids or any(
                str(mid) in seat_mission_ids for mid in row_mids)
            if not relevant:
                continue
            approvals_total += 1
            if len(approvals_rows) >= 6:
                continue
            entry = {
                "kind": "approval",
                "date": str(row.get("at") or ""),
                "action": row.get("action"),
                "mission_id": row_mid or None,
                "mission_ids": [str(mid) for mid in row_mids
                                if str(mid) in seat_mission_ids],
                "authorized_by": row.get("authorized_by"),
                "intent_id": row.get("intent_id"),
                "proposal_name": row.get("proposal_name"),
                "model_ref": row.get("model_ref"),
                "tokens": row.get("tokens"),
                "risk": row.get("risk"),
                "state": row.get("state"),
                "enqueued": row.get("enqueued"),
            }
            approvals_rows.append(
                {key: value for key, value in entry.items()
                 if value is not None})
    combined = mission_rows + result_rows + proposals_rows + approvals_rows
    combined.sort(key=lambda item: (
        str(item.get("date") or ""), str(item.get("kind") or ""),
        str(item.get("mission_id") or item.get("file") or "")),
        reverse=True)
    truncated = len(combined) > SEAT_DOSSIER_MAX_ITEMS
    items = combined[:SEAT_DOSSIER_MAX_ITEMS]
    counts = {
        "missions": len(seat_missions),
        "results": results_total,
        "proposals": proposals_total,
        "approvals": approvals_total,
        "verdicts": dict(sorted(verdicts.items())),
    }
    payload = {
        "ok": True,
        "mode": "seat_dossier_read_only",
        "read_only": True,
        "persisted": False,
        "project_id": str(project_id or ""),
        "seat": seat,
        "sources": list(SEAT_DOSSIER_SOURCES),
        "limits": {"max_items": SEAT_DOSSIER_MAX_ITEMS,
                   "max_chars": SEAT_DOSSIER_MAX_CHARS},
        "counts": counts,
        "items": items,
        "truncated": truncated,
    }
    clean = _dossier_sanitize(payload)
    if not isinstance(clean, dict):
        clean = _dossier_fallback_clean(payload)
    clean["truncated"] = bool(clean.get("truncated"))
    def encoded(obj) -> str:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    while len(clean.get("items") or []) > 0 and \
            len(encoded(clean)) > SEAT_DOSSIER_MAX_CHARS - 200:
        clean["items"].pop()
        clean["truncated"] = True
    clean["digest"] = hashlib.sha256(
        encoded(clean).encode("utf-8")).hexdigest()
    return clean


def _seat_dossier_safe(project: dict | None, seat_id: str) -> dict:
    pid = str((project or {}).get("id") or "")
    state_dir = (project or {}).get("state_dir")
    if state_dir and Path(str(state_dir)).is_dir():
        try:
            return seat_dossier(Path(str(state_dir)), seat_id,
                                project_id=pid)
        except Exception as exc:
            fallback = _dossier_fallback_clean({"ok": False, "seat": seat_id,
                                                "error": str(exc)})
            return {
                "ok": False, "mode": "seat_dossier_read_only",
                "read_only": True, "persisted": False,
                "project_id": pid, "seat": seat_id,
                "sources": list(SEAT_DOSSIER_SOURCES),
                "limits": {"max_items": SEAT_DOSSIER_MAX_ITEMS,
                           "max_chars": SEAT_DOSSIER_MAX_CHARS},
                "counts": {"missions": 0, "results": 0, "proposals": 0,
                           "approvals": 0, "verdicts": {}},
                "items": [], "truncated": False,
                "error": fallback.get("error") or "dossiê indisponível",
            }
    return {
        "ok": True, "mode": "seat_dossier_read_only", "read_only": True,
        "persisted": False, "project_id": pid, "seat": seat_id,
        "sources": list(SEAT_DOSSIER_SOURCES),
        "limits": {"max_items": SEAT_DOSSIER_MAX_ITEMS,
                   "max_chars": SEAT_DOSSIER_MAX_CHARS},
        "counts": {"missions": 0, "results": 0, "proposals": 0,
                   "approvals": 0, "verdicts": {}},
        "items": [], "truncated": False,
    }


def seat_dossier_api(project_id: str | None = None, seat_id: str = "",
                     registry: dict | None = None) -> dict:
    registry = registry or safe_load_projects()
    project = get_project(registry, project_id)
    if project is None:
        return {"ok": False, "error": "projeto não encontrado"}
    if not (project.get("capabilities") or {}).get("automation") or \
            not project.get("state_dir"):
        return {"ok": False, "project_id": project["id"],
                "error": "projeto sem automação configurada"}
    payload = seat_dossier(Path(project["state_dir"]), seat_id,
                           project_id=project["id"])
    payload["project_id"] = project["id"]
    return payload


def _coordination_state(project: dict | None = None,
                        snap: dict | None = None,
                        decisions: list[dict] | None = None,
                        config: dict | None = None,
                        attention_count: int | None = None) -> dict:
    """Estado real da Coordenação para o personagem central/summary."""
    snap = snap if isinstance(snap, dict) else {}
    cfg = config if isinstance(config, dict) else snap.get("config_status")
    if not isinstance(cfg, dict):
        cfg = {}
    explain = _mentor_coordinator_explain(project) if project else {
        "ok": False, "read_only": True, "paused": False,
        "config": {}, "counts": {}, "explanation": [],
        "active_missions": [],
    }
    counts = explain.get("counts") if isinstance(
        explain.get("counts"), dict) else {}
    active_missions = explain.get("active_missions") if isinstance(
        explain.get("active_missions"), list) else []
    pending_props = int(counts.get("pending_proposals") or 0)
    ready = int(counts.get("ready_for_pr") or 0)
    active = int(counts.get("active_missions") or 0)
    queued = int(counts.get("queued_pending",
                            counts.get("queued") or 0) or 0)
    if not counts:
        pending_props = len(snap.get("pending_proposals") or [])
        ready = 0
        active = sum(1 for seat in (snap.get("missions") or [])
                     if isinstance(seat, dict)
                     and seat.get("state") in _ACTIVE_STATES)
        queued = len(snap.get("pending_queue") or [])
    if attention_count is None:
        if isinstance(decisions, list):
            attention_count = _decision_attention_count(decisions)
        else:
            attention_count = int(counts.get("attention_count") or 0)
    attention_count = int(attention_count or 0)
    paused = bool(snap.get("paused")) or bool(cfg.get("paused")) or \
        bool(explain.get("paused"))
    config_error = cfg.get("config_error") or (
        (explain.get("config") or {}).get("error")
        if isinstance(explain.get("config"), dict) else None)
    if paused:
        state_key = "paused"
        state_label = "Coordenação pausada"
        state_short = "pausada"
    elif config_error:
        state_key = "blocked"
        state_label = "Coordenação bloqueada"
        state_short = "bloqueada"
    elif pending_props or ready or attention_count:
        state_key = "waiting"
        state_label = "Aguardando decisão humana"
        state_short = "aguardando decisão"
    elif active or queued:
        state_key = "monitoring"
        state_label = "Acompanhando missões"
        state_short = "acompanhando"
    else:
        state_key = "idle"
        state_label = "Coordenação ociosa"
        state_short = "ociosa"
    explanation = explain.get("explanation") if isinstance(
        explain.get("explanation"), list) else []
    clean_explain = _dossier_sanitize([
        str(line) for line in explanation[:4] if isinstance(line, str)])
    if not isinstance(clean_explain, list):
        clean_explain = []
    return {
        "id": "coordination",
        "role": "coordenacao",
        "role_label": "Coordenação",
        "state": state_key,
        "state_label": state_label,
        "state_short": state_short,
        "active_stages": [
            str(item.get("stage") or "")
            for item in active_missions[:8]
            if isinstance(item, dict) and item.get("stage")
        ],
        "paused": paused,
        "pending_decisions": attention_count,
        "pending_proposals": pending_props,
        "ready_for_pr": ready,
        "active_missions": active,
        "queued": queued,
        "mission_ids": [str(item.get("mission_id") or "")
                        for item in active_missions[:8]
                        if isinstance(item, dict)],
        "not_a_seat": True,
        "read_only": True,
        "explain_ok": bool(explain.get("ok")),
        "drawer": "decisions",
        "explanation": clean_explain,
    }


def _task_row(mission: dict, *, state_override: str | None = None,
              when: str | None = None,
              state_dir: Path | str | None = None) -> dict:
    mission = mission if isinstance(mission, dict) else {}
    state = str(state_override or mission.get("state") or "")
    role = _mission_role(mission)
    result_name = ""
    if mission.get("result_file"):
        result_name = Path(str(mission.get("result_file"))).name
    verdict = None
    if result_name and state_dir:
        safe_path, safe_name, error = _safe_result_path(
            result_name, Path(state_dir))
        if not error and safe_path is not None and safe_path.is_file():
            try:
                text = safe_path.read_text(encoding="utf-8",
                                           errors="replace")[:50000]
            except OSError:
                text = ""
            verdict = _result_verdict(text)
    return {
        "mission_id": str(mission.get("mission_id") or ""),
        "state": state,
        "state_label": _state_label(state) if state != "QUEUED"
        else "Na fila",
        "role": role["role"],
        "role_label": role["role_label"],
        "agent": mission.get("agent"),
        "seat": _seat_key(mission.get("worktree")) or "",
        "model": _dossier_model_ref(mission),
        "when": str(when if when is not None else
                    (mission.get("finished_at")
                     or mission.get("dispatched_at")
                     or mission.get("updated_at") or "")),
        "result_file": result_name or None,
        "verdict": verdict,
    }


def _today_tasks(missions: list[dict] | None, *,
                 today: str | None = None,
                 queued: list[dict] | None = None,
                 state_dir: Path | str | None = None) -> dict:
    """Tarefas de hoje derivadas de state/fila; somente leitura."""
    today_text = str(today) if today else \
        datetime.datetime.now().astimezone().date().isoformat()
    rows: list[dict] = []
    for mission in missions or []:
        if not isinstance(mission, dict):
            continue
        when = (mission.get("finished_at")
                or mission.get("dispatched_at")
                or mission.get("updated_at") or mission.get("when") or "")
        dt = _parse_iso(when)
        if dt is None:
            continue
        if dt.astimezone().date().isoformat() != today_text:
            continue
        rows.append(_task_row(mission, when=when, state_dir=state_dir))
    rows.sort(key=lambda item: (item["when"], item["mission_id"]),
              reverse=True)
    queue_rows: list[dict] = []
    seen_queue: set[str] = set()
    for entry in queued or []:
        if not isinstance(entry, dict):
            continue
        mission = entry.get("data") if isinstance(
            entry.get("data"), dict) else entry
        mid = str(mission.get("mission_id") or "")
        if not mid or mid in seen_queue:
            continue
        seen_queue.add(mid)
        queue_rows.append(_task_row(mission, state_override="QUEUED",
                                    when="", state_dir=state_dir))
    queue_rows.sort(key=lambda item: item["mission_id"])
    running = sum(1 for row in rows
                  if row["state"] in _ACTIVE_STATES)
    done = sum(1 for row in rows if row["state"] == "COMPLETED")
    attention = len(rows) - running - done
    return {
        "today": today_text,
        "items": rows,
        "queued": queue_rows,
        "all": rows + queue_rows,
        "counts": {
            "total": len(rows),
            "running": running,
            "done": done,
            "attention": attention,
            "queued": len(queue_rows),
        },
    }


def _tasks_today_from_snap(snap: dict, project: dict | None = None, *,
                           today: str | None = None) -> dict:
    queued = []
    for entry in snap.get("pending_queue") or []:
        if isinstance(entry, dict):
            queued.append(entry.get("data")
                          if isinstance(entry.get("data"), dict) else entry)
    return _today_tasks(snap.get("missions") or [], queued=queued,
                        state_dir=(project or {}).get("state_dir"),
                        today=today)


def _tasks_today_from_state(state: dict, state_dir: Path | str,
                            project: dict | None = None, *,
                            today: str | None = None) -> dict:
    missions = _collect_missions(state)
    known = set((state.get("missions") or {}).keys())
    queued = []
    queue_dir = Path(state_dir) / "queue"
    if queue_dir.is_dir():
        try:
            paths = sorted(queue_dir.glob("*.json"))
        except OSError:
            paths = []
        for path in paths:
            data = _read_json(path)
            if isinstance(data, dict) and data.get("mission_id") and \
                    str(data.get("mission_id")) not in known:
                queued.append(data)
    return _today_tasks(missions, queued=queued, state_dir=state_dir,
                        today=today)


def _tasks_tv_data(seats: list[dict] | None,
                   today_data: dict | None,
                   coordination: dict | None = None) -> dict:
    today_data = today_data if isinstance(today_data, dict) else {}
    active = []
    for seat in seats or []:
        if not isinstance(seat, dict):
            continue
        state = str(seat.get("state") or "")
        if state not in ("working", "dispatching"):
            continue
        mission_id = str(seat.get("mission_id") or "")
        if not mission_id:
            continue
        active.append({
            "mission_id": mission_id,
            "seat": str(seat.get("id") or ""),
            "agent": seat.get("agent"),
            "role": seat.get("role"),
            "role_label": seat.get("role_label") or "Execução",
            "state": state,
            "state_label": "Executando" if state == "working"
            else "Iniciando",
            "model": _seat_model_label(seat),
        })
    counts = today_data.get("counts") if isinstance(
        today_data.get("counts"), dict) else {}
    return {
        "active": active,
        "queued": len(today_data.get("queued") or []),
        "today": {
            "date": today_data.get("today") or "",
            "total": int(counts.get("total") or 0),
            "running": int(counts.get("running") or 0),
            "done": int(counts.get("done") or 0),
            "attention": int(counts.get("attention") or 0),
            "queued": int(counts.get("queued") or 0),
        },
        "coordination_state": (coordination or {}).get("state"),
        "read_only": True,
    }


def _tasks_tv_html(tv: dict | None) -> str:
    tv = tv if isinstance(tv, dict) else _tasks_tv_data([], {}, {})
    active = [item for item in (tv.get("active") or [])
              if isinstance(item, dict)]
    rows = []
    for item in active[:3]:
        rows.append(
            '<p class="tv-task-row" data-tasks-tv-row '
            f'data-task-mission-id="{_esc(item.get("mission_id"))}">'
            f'<b class="mono">{_esc(item.get("mission_id"))}</b>'
            f' <span class="badge info">{_esc(item.get("role_label"))}</span>'
            f' · {_esc(item.get("seat"))}'
            f' · {_esc(item.get("state_label"))}</p>')
    feed = "".join(rows) or (
        '<p class="empty" data-tasks-tv-idle>Sem tarefa em execução</p>')
    today = tv.get("today") if isinstance(tv.get("today"), dict) else {}
    summary = (
        f'Na fila: {int(tv.get("queued") or 0)} · Hoje: '
        f'{_pt_plural(int(today.get("total") or 0), "tarefa", "tarefas")} · '
        f'{_pt_plural(int(today.get("done") or 0), "concluída", "concluídas")} · '
        f'{int(today.get("running") or 0)} em execução')
    aria = ("Tasks TV — " +
            (_pt_plural(len(active), 'tarefa ativa', 'tarefas ativas') + ': ' +
             ", ".join(str(item.get("mission_id") or "")
                       for item in active[:3]) if active
             else "sem tarefa em execução"))
    return (
        '<aside class="tasks-tv" data-tasks-tv role="region" '
        f'aria-label="{_esc(aria)}" data-task-count="{len(active)}">'
        '<div class="tv-frame"><div class="tv-head">'
        '<span title="Tasks TV (monitor ao vivo)">📺 Tarefas de hoje</span><span class="tv-live" title="Atualização ao vivo">● AO VIVO</span>'
        '</div>'
        f'<div class="tv-feed" data-tasks-tv-feed>{feed}</div>'
        f'<div class="tv-foot" data-tasks-tv-summary>{_esc(summary)}</div>'
        '</div></aside>')


def _tasks_board_html(today_data: dict | None,
                      project: dict | None = None) -> str:
    today_data = today_data if isinstance(today_data, dict) else {
        "today": "", "items": [], "queued": [], "all": [],
        "counts": {"total": 0, "running": 0, "done": 0,
                   "attention": 0, "queued": 0},
    }
    counts = today_data.get("counts") if isinstance(
        today_data.get("counts"), dict) else {}
    project_id = str((project or {}).get("id") or "")

    def column_of(row: dict) -> str:
        state = str(row.get("state") or "")
        if state == "QUEUED":
            return "queued"
        if state in _ACTIVE_STATES:
            return "running"
        if state == "COMPLETED":
            return "done"
        return "attention"

    columns_def = [
        ("running", "Em execução"),
        ("queued", "Na fila"),
        ("done", "Concluídas"),
        ("attention", "Atenção"),
    ]
    grouped: dict[str, list[dict]] = {key: [] for key, _ in columns_def}
    for row in today_data.get("all") or []:
        if isinstance(row, dict):
            grouped[column_of(row)].append(row)
    columns_html = []
    for key, label in columns_def:
        rows = grouped.get(key) or []
        cards = []
        for row in rows[:12]:
            role_label = str(row.get("role_label") or "Execução")
            verdict = row.get("verdict")
            result_btn = ""
            if row.get("result_file") and project_id:
                result_btn = (
                    ' <button type="button" class="link-btn task-result-link" '
                    f'data-result-file="{_esc(row.get("result_file"))}" '
                    f'data-result-project="{_esc(project_id)}">resultado'
                    '</button>')
            when = _local_time(row.get("when")) if row.get("when") else ""
            bits = []
            if when:
                bits.append(f'<time class="task-time">{_esc(when)}</time>')
            bits.append(f'<span class="task-role">{_esc(role_label)}</span>')
            bits.append(f'<span class="mono task-id">{_esc(row.get("mission_id"))}</span>')
            if verdict:
                bits.append(f'<span class="badge task-verdict">{_esc(verdict)}</span>')
            cards.append(
                '<li class="task-card task-card-compact" data-task-card '
                f'data-task-mission-id="{_esc(row.get("mission_id"))}" '
                f'data-task-state="{_esc(row.get("state"))}" '
                f'data-task-role="{_esc(row.get("role"))}">'
                f'<span class="task-line">{" <span class=\"task-sep\" aria-hidden=\"true\">·</span> ".join(bits)}'
                f'{(" " + result_btn) if result_btn else ""}</span></li>')
        if not cards:
            continue
        body = f'<ul class="task-card-list">{"".join(cards)}</ul>'
        columns_html.append(
            f'<section class="task-column" data-task-column="{key}" '
            f'aria-label="{_esc(label)}">'
            f'<h3>{_esc(label)} <span class="pill">{len(rows)}</span></h3>'
            f'{body}</section>')
    total = int(counts.get("total") or 0)
    queued = int(counts.get("queued") or 0)
    if not columns_html:
        return ""
    return (
        '<section class="panel tasks-board" data-tasks-board '
        'aria-label="Tarefas de hoje">'
        '<div class="section-head"><p class="tasks-board-summary-meta">'
        f'{total} {"missão" if total == 1 else "missões"} · {queued} na fila</p></div>'
        f'<div class="tasks-board-grid">{"".join(columns_html)}</div>'
        '</section>')


TIMELINE_EVENT_LIMIT = 80


def _timeline_events(state_dir: Path | str = STATE_DIR, *,
                     project_id: str = "",
                     limit: int = TIMELINE_EVENT_LIMIT) -> dict:
    """Timeline/replay leve: eventos cronológicos somente leitura.

    Deriva de state.json (despacho/estado das missões), results/ (veredito
    embutido no evento terminal), proposals/ e approvals.jsonl. Não grava
    nada, não chama LLM/rede e sanitiza segredos/paths absolutos. Eventos
    são ordenados do mais antigo ao mais recente e limitados aos últimos
    `limit` (digest determinístico do conteúdo).
    """
    root = Path(state_dir)
    state = _read_json(root / "dispatcher" / "state.json")
    state = state if isinstance(state, dict) else {}
    raw_missions = state.get("missions")
    raw_missions = raw_missions if isinstance(raw_missions, dict) else {}
    events: list[dict] = []

    def verdict_for(result_file) -> tuple[str | None, str | None]:
        if not result_file:
            return None, None
        name = Path(str(result_file)).name
        safe_path, safe_name, error = _safe_result_path(name, root)
        if error or safe_path is None or not safe_path.is_file():
            return name, None
        try:
            text = safe_path.read_text(encoding="utf-8",
                                       errors="replace")[:50000]
        except OSError:
            text = ""
        return safe_name, _result_verdict(text)

    for mid, record in raw_missions.items():
        if not isinstance(record, dict):
            continue
        mission_id = str(mid)
        role = _mission_role(record)
        agent = record.get("agent")
        model = _dossier_model_ref(record)
        result_name, verdict = verdict_for(record.get("result_file"))
        state_value = str(record.get("state") or "")
        detail_bits = [f"{role['role_label']} · agente {agent or '?'}"]
        if model:
            detail_bits.append(model)
        if result_name:
            detail_bits.append(result_name)
        if verdict:
            detail_bits.append(f"veredito {verdict}")
        detail = " · ".join(detail_bits)
        dispatched = record.get("dispatched_at")
        if dispatched:
            events.append({
                "kind": "mission_dispatched",
                "kind_label": "Despacho",
                "title": f"Missão {mission_id} despachada",
                "detail": f"{role['role_label']} · agente {agent or '?'}"
                          + (f" · {model}" if model else ""),
                "when": str(dispatched),
                "mission_id": mission_id,
                "state": "DISPATCHING",
                "state_label": "Despachada",
                "role": role["role"],
                "role_label": role["role_label"],
                "agent": agent,
                "verdict": None,
                "source": "state.json",
            })
        final = record.get("finished_at") or record.get("updated_at") or ""
        if final and state_value:
            label = _state_label(state_value)
            events.append({
                "kind": f"mission_{state_value.lower()}",
                "kind_label": label,
                "title": f"Missão {mission_id}: {label}",
                "detail": detail,
                "when": str(final),
                "mission_id": mission_id,
                "state": state_value,
                "state_label": label,
                "role": role["role"],
                "role_label": role["role_label"],
                "agent": agent,
                "verdict": verdict,
                "source": "results/" if result_name else "state.json",
            })
        elif not dispatched and state_value:
            events.append({
                "kind": f"mission_{state_value.lower()}",
                "kind_label": _state_label(state_value),
                "title": f"Missão {mission_id}: {_state_label(state_value)}",
                "detail": detail,
                "when": "",
                "mission_id": mission_id,
                "state": state_value,
                "state_label": _state_label(state_value),
                "role": role["role"],
                "role_label": role["role_label"],
                "agent": agent,
                "verdict": verdict,
                "source": "results/" if result_name else "state.json",
            })
    proposals_dir = root / "proposals"
    if proposals_dir.is_dir():
        try:
            proposal_files = sorted(proposals_dir.glob("*.json"))
        except OSError:
            proposal_files = []
        for path in proposal_files:
            data = _read_json(path)
            if not isinstance(data, dict):
                continue
            mission = data.get("mission") if isinstance(
                data.get("mission"), dict) else {}
            mid = str(mission.get("mission_id") or "")
            role = _mission_role(mission)
            coord = mission.get("coordinator") if isinstance(
                mission.get("coordinator"), dict) else {}
            try:
                when = datetime.datetime.fromtimestamp(
                    path.stat().st_mtime,
                    tz=datetime.timezone.utc).isoformat(timespec="seconds")
            except OSError:
                when = ""
            bits = [str(data.get("action") or "propose"),
                    role["role_label"]]
            if coord.get("item_id"):
                bits.append(f"item {coord.get('item_id')}")
            events.append({
                "kind": "proposal",
                "kind_label": "Proposta",
                "title": f"Proposta {mid or path.name}",
                "detail": " · ".join(bits),
                "when": when,
                "mission_id": mid or None,
                "state": "PROPOSAL",
                "state_label": "Proposta",
                "role": role["role"],
                "role_label": role["role_label"],
                "agent": mission.get("agent"),
                "verdict": None,
                "source": "proposals/",
            })
    audit_path = root / "approvals.jsonl"
    if audit_path.is_file():
        try:
            lines = audit_path.read_text(encoding="utf-8",
                                         errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            action = str(row.get("action") or "auditoria")
            bits = []
            if row.get("authorized_by"):
                bits.append(str(row.get("authorized_by")))
            if row.get("mission_id"):
                bits.append(str(row.get("mission_id")))
            if row.get("intent_id"):
                bits.append(f"intenção {row.get('intent_id')}")
            if row.get("proposal_name"):
                bits.append(Path(str(row.get("proposal_name"))).name)
            if row.get("enqueued") is False:
                bits.append("enqueued=false")
            events.append({
                "kind": f"audit_{action}",
                "kind_label": "Auditoria",
                "title": f"Auditoria: {action}",
                "detail": " · ".join(bits),
                "when": str(row.get("at") or ""),
                "mission_id": row.get("mission_id"),
                "state": "AUDIT",
                "state_label": "Auditoria",
                "role": None,
                "role_label": None,
                "agent": None,
                "verdict": None,
                "source": "approvals.jsonl",
            })
    events.sort(key=lambda item: (
        str(item.get("when") or ""), str(item.get("kind") or ""),
        str(item.get("mission_id") or ""),
        str(item.get("title") or "")))
    total = len(events)
    truncated = total > max(1, int(limit))
    selected = events[-max(1, int(limit)):] if limit > 0 else []
    for index, item in enumerate(selected):
        item["index"] = index
    payload = {
        "ok": True,
        "mode": "timeline_read_only",
        "read_only": True,
        "persisted": False,
        "project_id": str(project_id or ""),
        "sources": ["state.json", "results/", "proposals/",
                    "approvals.jsonl"],
        "limit": int(limit),
        "total": total,
        "count": len(selected),
        "truncated": truncated,
        "events": selected,
    }
    clean = _dossier_sanitize(payload)
    if not isinstance(clean, dict):
        clean = _dossier_fallback_clean(payload)
    clean["digest"] = hashlib.sha256(json.dumps(
        clean, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    return clean


def timeline_events_api(project_id: str | None = None,
                        registry: dict | None = None) -> dict:
    registry = registry or safe_load_projects()
    project = get_project(registry, project_id)
    if project is None:
        return {"ok": False, "error": "projeto não encontrado"}
    if not (project.get("capabilities") or {}).get("automation") or \
            not project.get("state_dir"):
        return {"ok": False, "project_id": project["id"],
                "error": "projeto sem automação configurada"}
    return _timeline_events(Path(project["state_dir"]),
                            project_id=project["id"])


def _timeline_events_for_page(snap: dict,
                              project: dict | None = None) -> dict:
    state_dir = (project or {}).get("state_dir")
    if state_dir and Path(str(state_dir)).is_dir():
        try:
            return _timeline_events(Path(str(state_dir)),
                                    project_id=str((project or {}).get(
                                        "id") or ""))
        except Exception as exc:
            fallback = _dossier_fallback_clean({"ok": False,
                                                "error": str(exc)})
            return {
                "ok": False, "mode": "timeline_read_only",
                "read_only": True, "persisted": False,
                "project_id": str((project or {}).get("id") or ""),
                "sources": ["state.json", "results/", "proposals/",
                            "approvals.jsonl"],
                "limit": TIMELINE_EVENT_LIMIT, "total": 0, "count": 0,
                "truncated": False, "events": [],
                "error": fallback.get("error") or "timeline indisponível",
            }
    # fallback sem state_dir: eventos básicos das missões do snapshot
    events = []
    for mission in snap.get("missions") or []:
        if not isinstance(mission, dict):
            continue
        mid = str(mission.get("mission_id") or "")
        role = _mission_role(mission)
        when = (mission.get("finished_at")
                or mission.get("dispatched_at")
                or mission.get("updated_at") or mission.get("when") or "")
        if not mid or not when:
            continue
        events.append({
            "kind": "mission_state",
            "kind_label": _state_label(mission.get("state")),
            "title": f"Missão {mid}: {_state_label(mission.get('state'))}",
            "detail": f"{role['role_label']} · agente "
                      f"{mission.get('agent') or '?'}",
            "when": str(when), "mission_id": mid,
            "state": mission.get("state"),
            "state_label": _state_label(mission.get("state")),
            "role": role["role"], "role_label": role["role_label"],
            "agent": mission.get("agent"), "verdict": None,
            "source": "state.json",
        })
    events.sort(key=lambda item: (item["when"], item["mission_id"]))
    selected = events[-TIMELINE_EVENT_LIMIT:]
    for index, item in enumerate(selected):
        item["index"] = index
    return {
        "ok": True, "mode": "timeline_read_only", "read_only": True,
        "persisted": False,
        "project_id": str((project or {}).get("id") or ""),
        "sources": ["state.json"], "limit": TIMELINE_EVENT_LIMIT,
        "total": len(events), "count": len(selected),
        "truncated": len(events) > TIMELINE_EVENT_LIMIT,
        "events": selected,
    }


def _timeline_drawer_html(timeline: dict | None) -> str:
    timeline = timeline if isinstance(timeline, dict) else {
        "ok": False, "events": [], "count": 0, "total": 0,
        "truncated": False,
    }
    events = [event for event in (timeline.get("events") or [])
              if isinstance(event, dict)]
    rows = []
    for index, event in enumerate(events):
        title = str(event.get("title") or "")
        detail = str(event.get("detail") or "")
        when = str(event.get("when") or "")
        rows.append(
            f'<li class="timeline-replay-event kind-{_esc(event.get("kind"))}" '
            f'data-timeline-event-index="{index}" '
            f'data-event-title="{_esc(title)}" '
            f'data-event-detail="{_esc(detail)}" '
            f'data-event-kind="{_esc(event.get("kind"))}">'
            '<div class="timeline-event-head">'
            f'<time datetime="{_esc(when)}">{_esc(_local_time(when))}</time>'
            f' <span class="badge info">{_esc(event.get("kind_label") or "Evento")}</span>'
            + (f' <span class="mono">{_esc(event.get("mission_id"))}</span>'
               if event.get("mission_id") else "")
            + '</div>'
            f'<p class="timeline-event-title">{_esc(title)}</p>'
            f'<p class="meta">{_esc(detail)}</p></li>')
    if rows:
        list_html = (
            '<ol class="timeline-replay-list" data-timeline-list '
            f'aria-label="Linha do tempo ({len(rows)} {"evento" if len(rows) == 1 else "eventos"})">'
            f'{"".join(rows)}</ol>')
    else:
        list_html = ('<p class="empty" data-timeline-empty>Sem eventos '
                     'registrados ainda.</p>')
    disabled = "" if events else " disabled"
    truncated = ""
    if timeline.get("truncated"):
        truncated = (
            f'<p class="meta" data-timeline-truncated>Mostrando os últimos '
            f'{len(rows)} de {int(timeline.get("total") or 0)} eventos '
            '(limite seguro do replay leve).</p>')
    return (
        '<div class="timeline-replay" data-timeline-replay '
        f'data-timeline-count="{len(rows)}" '
        f'data-timeline-digest="{_esc(timeline.get("digest") or "")}">'
        '<div class="timeline-replay-controls" data-replay-controls '
        'role="group" aria-label="Controles do replay leve">'
        f'<button type="button" class="btn btn-sm btn-secondary" '
        f'data-replay-prev aria-label="Evento anterior" disabled>'
        '◀ Anterior</button>'
        f'<button type="button" class="btn btn-sm" data-replay-play '
        f'aria-pressed="false"{disabled}>▶ Reproduzir</button>'
        f'<button type="button" class="btn btn-sm btn-secondary" '
        f'data-replay-next aria-label="Próximo evento"{disabled}>'
        'Próximo ▶</button>'
        f'<span class="replay-counter" data-replay-counter '
        f'aria-live="polite">0/{len(rows)}</span></div>'
        '<p class="timeline-replay-detail" data-replay-detail '
        'aria-live="polite">Use Anterior/Próximo ou Reproduzir para '
        'percorrer os eventos (replay somente visual; nenhuma ação é '
        'executada).</p>'
        f'{truncated}{list_html}</div>')


def _project_seats(project: dict, snap: dict | None = None,
                   missions: list[dict] | None = None) -> list[dict]:
    caps = project.get("capabilities") or {}
    if not caps.get("automation") or not project.get("state_dir"):
        return []
    state_dir = Path(project["state_dir"])
    if missions is None:
        if snap is not None:
            missions = snap.get("missions") or []
        else:
            state = _read_json(state_dir / "dispatcher" / "state.json") or {}
            missions = _collect_missions(state)
    workers = _panel_configured_workers(state_dir)
    leases = _panel_leases(state_dir)
    seats = []
    for index in range(1, workers + 1):
        seat_id = f"worker-{index}"
        own = [m for m in missions if _seat_key(m.get("worktree")) == seat_id]
        active = next((m for m in own if m.get("state") in _ACTIVE_STATES),
                      None)
        latest = own[0] if own else None
        mission = active or latest
        wt_status = _seat_worktree_status(state_dir, seat_id)
        dirty = bool(wt_status.get("dirty"))
        dirty_files = list(wt_status.get("dirty_files") or [])
        stale = False
        stale_secs = 0
        if active is not None:
            if active.get("state") in ("UNKNOWN", "RESULT_NOT_OBSERVED") \
                    and active.get("stale_unknown"):
                state_name = "stale"
                stale = True
                stale_secs = int(active.get("stale_seconds") or 0)
                text = (f"sem sinal há {_stale_age_text(stale_secs)} — "
                        "requer reconciliação")
            else:
                state_name = ("dispatching" if active.get("state")
                              == "DISPATCHING" else "working")
                agent = active.get("agent") or "?"
                verb = "Iniciando" if state_name == "dispatching" \
                    else "Executando"
                text = f"{verb} {active.get('mission_id')} · agente {agent}"
        elif dirty:
            state_name = "dirty"
            text = ("Worktree suja — reconciliar antes do próximo ciclo "
                    f"({_pt_plural(len(dirty_files), 'arquivo', 'arquivos')})")
        elif latest is not None and latest.get("state") in _LIMITED_STATES:
            state_name = "limited"
            text = f"Limite do modelo · {latest.get('mission_id')}"
        else:
            state_name = "idle"
            lease = leases.get(seat_id) if isinstance(leases, dict) else None
            if isinstance(lease, dict) and lease.get("cycle_id"):
                text = f"Aguardando próximo passo · {lease['cycle_id']}"
            else:
                text = "Ocioso"
        timeline = _timeline_entries(own)
        role = _mission_role(mission) if mission else _mission_role({})
        seats.append({
            "id": seat_id,
            "label": f"Assento {index}",
            "project_id": project["id"],
            "project_name": project["name"],
            "project_monogram": project["monogram"],
            "project_color": project["color"],
            "state": state_name,
            "text": text,
            "stale_unknown": stale,
            "stale_seconds": stale_secs,
            "mission_id": (mission or {}).get("mission_id") or "",
            "mission_state": (mission or {}).get("state"),
            "agent": (mission or {}).get("agent"),
            "model": (mission or {}).get("model"),
            "attempt": (mission or {}).get("attempt"),
            "role": role["role"],
            "role_label": role["role_label"],
            "role_source": role["role_source"],
            "elapsed_seconds": (_elapsed_seconds(mission)
                                if state_name in ("working", "dispatching")
                                else None),
            "live_available": bool(mission and mission.get("session_id")),
            "result_available": bool(mission and mission.get("result_file")),
            "dirty": dirty,
            "dirty_files": dirty_files,
            "inactive": bool(dirty and active is None),
            "timeline": timeline,
            "dossier": _seat_dossier_safe(project, seat_id),
        })
    return seats


def _file_count(directory: Path, suffix: str = ".json") -> int:
    try:
        return sum(1 for entry in directory.iterdir()
                   if entry.is_file() and entry.name.endswith(suffix)) \
            if directory.is_dir() else 0
    except OSError:
        return 0


def _scene_decisions_count(root: Path, state: dict,
                           seats: list[dict], config: dict | None = None,
                           repo_slug: str = "") -> int:
    """Contagem alinhada a pending_decisions: info/arquivos terminais não contam."""
    known = set((state.get("missions") or {}).keys())
    queued_ids = set()
    queue_dir = root / "queue"
    try:
        if queue_dir.is_dir():
            for path in queue_dir.glob("*.json"):
                data = _read_json(path)
                if isinstance(data, dict) and data.get("mission_id"):
                    queued_ids.add(str(data["mission_id"]))
    except OSError:
        pass
    pending = max(0, len(queued_ids - known))
    proposals_dir = root / "proposals"
    seen_proposals = set()
    try:
        if proposals_dir.is_dir():
            for path in sorted(proposals_dir.glob("*.json")):
                data = _read_json(path)
                if not isinstance(data, dict) or \
                        data.get("action") != "propose":
                    continue
                mission = data.get("mission") or {}
                mission_id = mission.get("mission_id") if \
                    isinstance(mission, dict) else None
                if mission_id and (mission_id in known
                                   or mission_id in queued_ids
                                   or mission_id in seen_proposals):
                    continue
                if mission_id:
                    seen_proposals.add(str(mission_id))
                pending += 1
    except OSError:
        pass
    waits = _read_json(root / "question-waits.json")
    if isinstance(waits, dict):
        pending += len(waits)
    try:
        pending_escalations = _pending_escalations(
            _list_json(root / "escalations"), repo_slug=repo_slug)
        pending += sum(
            1 for escalation in pending_escalations
            if isinstance(escalation, dict)
            and (escalation.get("data") or {}).get("pr_url"))
    except Exception:
        pass
    pending += len(_mentor_intents_for_project(root))
    cfg = config if isinstance(config, dict) else {}
    if cfg.get("config_error"):
        pending += 1
    dev_window = cfg.get("dev_window") if isinstance(
        cfg.get("dev_window"), dict) else {}
    if dev_window.get("active"):
        pending += 1
    if cfg.get("coordinator_auto_answer"):
        pending += 1
    return pending


def _project_scene_state(project: dict) -> dict:
    caps = project.get("capabilities") or {}
    if not caps.get("automation") or not project.get("state_dir"):
        levels = _lighting_levels(
            seats=[], decisions_count=0, config={}, ops_counts={},
            paused=False)
        empty_today = _today_tasks([])
        empty_coord = _coordination_state(
            None, snap={"paused": False, "config_status": {}},
            config={}, attention_count=0)
        return {"paused": False, "seats": [], "stale_unknown": [],
                "coordination": empty_coord,
                "program": _hrm_program_summary(
                    {}, None, empty_coord),
                "tasks_tv": _tasks_tv_data([], empty_today, empty_coord),
                "tasks_today": empty_today,
                "areas": _scene_areas(levels),
                "lighting": levels["overall"]}
    root = Path(project["state_dir"])
    dispatcher = root / "dispatcher"
    state = _read_json(dispatcher / "state.json") or {}
    missions = _collect_missions(state)
    paused = ((root / "PAUSED").exists()
              or (dispatcher / "PAUSED").exists())
    seats = _project_seats(project, missions=missions)
    stale_unknown = [
        {"mission_id": m.get("mission_id"), "state": m.get("state"),
         "agent": m.get("agent"), "stale_seconds": m.get("stale_seconds")}
        for m in missions if m.get("stale_unknown")]
    cfg = config_status(root)
    ops = {
        "queue": _file_count(root / "queue"),
        "proposals": _file_count(root / "proposals"),
        "escalations": _file_count(root / "escalations"),
        "dirty": sum(1 for seat in seats
                     if seat.get("dirty") or seat.get("state") == "dirty"),
    }
    decision_count = _scene_decisions_count(
        root, state, seats, config=cfg,
        repo_slug=project.get("github") or "")
    levels = _lighting_levels(
        seats=seats, decisions_count=decision_count,
        config=cfg, ops_counts=ops, paused=paused)
    coordination = _coordination_state(
        project, snap={"paused": paused, "config_status": cfg},
        config=cfg, attention_count=decision_count)
    tasks_today = _tasks_today_from_state(state, root, project)
    tasks_tv = _tasks_tv_data(seats, tasks_today, coordination)
    program = _hrm_program_summary(
        {"missions": missions}, project, coordination)
    return {"paused": paused, "seats": seats,
            "stale_unknown": stale_unknown,
            "coordination": coordination, "program": program,
            "tasks_tv": tasks_tv, "tasks_today": tasks_today,
            "areas": _scene_areas(levels),
            "lighting": levels["overall"]}


def scene_api(project_id: str | None = None,
              registry: dict | None = None) -> dict:
    registry = registry or safe_load_projects()
    project = get_project(registry, project_id)
    if project is None:
        return {"ok": False, "error": "projeto não encontrado"}
    scene = _project_scene_state(project)
    return {"ok": True, "project_id": project["id"], **scene}


def _building_data(registry: dict | None = None,
                   overview: dict | None = None) -> dict:
    registry = registry or safe_load_projects()
    if overview is None:
        overview = collect_overview(registry, include_github=False)
    lobby = {
        "projects": 0, "configured": 0, "seats": 0,
        "active_seats": 0, "pending": 0, "paused": 0,
    }
    projects = []
    for entry in overview.get("entries") or []:
        project = entry.get("project") or {}
        snap = entry.get("snapshot")
        seats = entry.get("seats") or []
        configured = snap is not None
        paused = bool((snap or {}).get("paused"))
        pending = _decision_attention_count(
            (snap or {}).get("pending_decisions") or []) \
            if configured else len(entry.get("attention") or [])
        if configured:
            cfg = (snap or {}).get("config_status")
            if not isinstance(cfg, dict):
                cfg = config_status(None, snap=snap)
            ops = _ops_counts_from_snap(snap or {})
            levels = _lighting_levels(
                seats=seats, decisions_count=pending, config=cfg,
                ops_counts=ops, paused=paused)
            lighting = levels["overall"]
        else:
            lighting = "off" if paused else "dim"
        active_seats = sum(
            1 for seat in seats
            if seat.get("state") in ("working", "dispatching"))
        pid = str(project.get("id") or "")
        row = {
            "id": pid,
            "name": project.get("name") or pid,
            "monogram": project.get("monogram") or (pid[:2].upper()),
            "color": project.get("color") or "#3b82f6",
            "configured": configured,
            "paused": paused,
            "lighting": lighting,
            "pending": pending,
            "seats": len(seats),
            "active_seats": active_seats,
            "href": f"/?project={urllib.parse.quote(pid)}",
        }
        projects.append(row)
        lobby["projects"] += 1
        lobby["configured"] += 1 if configured else 0
        lobby["seats"] += len(seats)
        lobby["active_seats"] += active_seats
        lobby["pending"] += pending
        lobby["paused"] += 1 if paused else 0
    return {"ok": True, "lobby": lobby, "projects": projects,
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds")}


def mentor_api(project_id: str | None = None,
               registry: dict | None = None) -> dict:
    """Mentor LLM read_only: contexto + histórico + status/tetos."""
    registry = registry or safe_load_projects()
    project = get_project(registry, project_id)
    if project is None:
        return {"ok": False, "error": "projeto não encontrado"}
    snap = _project_snapshot(project)
    if snap is None:
        return {"ok": False,
                "error": "projeto sem automação configurada"}
    result = _mentor_result_summary(snap, project)
    context = mentor_brief(
        snap, project=project, result=result,
        decisions=snap.get("pending_decisions"),
        config=snap.get("config_status"),
        ops_counts=_ops_counts_from_snap(snap))
    status, history = _mentor_runtime(project)
    intents = _mentor_intents_for_project(project.get("state_dir"),
                                          project["id"])
    mentor = {
        "mode": "llm_read_only",
        "read_only": True,
        "autonomy": False,
        **status,
        "history": history[-20:],
        "intents": intents,
        "context": context,
        "context_sha256": context.get("context_sha256"),
    }
    return {"ok": True, "project_id": project["id"], "mentor": mentor}


def mentor_ask_async(*, state_dir: Path = STATE_DIR,
                     project_id: str = "", question: str = "",
                     project: dict | None = None,
                     repo: Path | None = None,
                     worktree: str | None = None) -> dict:
    """Envia pergunta ao mentor em subprocesso assíncrono (Popen)."""
    state_dir = Path(state_dir)
    repo = Path(repo) if repo is not None else \
        Path(__file__).resolve().parent.parent.parent
    project_id = str(project_id or "").strip()
    if not project_id:
        return {"ok": False, "error": "projeto inválido"}
    project = project or {
        "id": project_id, "name": project_id, "monogram": "P",
        "color": "#3b82f6", "repo_path": str(repo),
        "state_dir": str(state_dir), "github": "",
        "capabilities": {"automation": True, "actions": True,
                         "budget": True},
    }
    try:
        snap = _project_snapshot(project)
    except Exception as exc:
        return {"ok": False, "error": f"falha ao ler o projeto: {exc}"}
    if snap is None:
        return {"ok": False, "error": "projeto sem automação configurada"}
    result = _mentor_result_summary(snap, project)
    context = mentor_brief(
        snap, project=project, result=result,
        decisions=snap.get("pending_decisions"),
        config=snap.get("config_status"),
        ops_counts=_ops_counts_from_snap(snap))
    try:
        import coord_mentor
    except Exception as exc:
        return {"ok": False,
                "error": f"módulo do mentor indisponível: {exc}"}
    wt = worktree or project.get("repo_path") or project.get("worktree") \
        or str(repo)
    try:
        submitted = coord_mentor.submit_request(
            state_dir, project_id, question, context, worktree=wt)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    script = Path(__file__).with_name("coord_mentor.py")
    request_file = coord_mentor.request_path(state_dir, project_id)
    cmd = [
        sys.executable, str(script),
        "--state", str(state_dir),
        "--project", project_id,
        "--request-file", str(request_file),
        "--authorized-by", "painel",
    ]
    try:
        proc = subprocess.Popen(cmd, close_fds=True, start_new_session=True)
    except Exception as exc:
        try:
            request_file.unlink()
        except OSError:
            pass
        return {"ok": False,
                "error": f"falha ao chamar o mentor: {exc}"}
    try:
        import threading
        threading.Thread(target=proc.wait, daemon=True).start()
    except Exception:
        pass
    return {
        "ok": True,
        "state": "THINKING",
        "request_id": submitted.get("request_id"),
        "context_sha256": submitted.get("context_sha256"),
        "pid": getattr(proc, "pid", None),
        "queued": True,
    }


def mentor_clear(state_dir: Path = STATE_DIR,
                 project_id: str = "") -> dict:
    try:
        import coord_mentor
        result = coord_mentor.clear_session(Path(state_dir), project_id)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if result.get("ok"):
        record = {
            "action": "mentor_clear",
            "authorized_by": "painel",
            "project_id": project_id,
            "archived": result.get("archived"),
            "at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        warning = _audit_append(Path(state_dir), record)
        if warning:
            result["warning"] = f"falha ao auditar em approvals.jsonl: {warning}"
    return result


def _panel_repo_default(repo: Path | str | None = None) -> Path:
    if repo is not None:
        return Path(repo)
    return Path(__file__).resolve().parent.parent.parent


def mentor_intent_create(*, state_dir: Path = STATE_DIR,
                         project_id: str = "",
                         text: str = "",
                         proposal_file: str = "",
                         item_id: str = "",
                         paths: str = "",
                         mission: dict | None = None,
                         project: dict | None = None,
                         repo: Path | str | None = None) -> dict:
    """Registra intenção do mentor na Mesa de Decisões (não enfileira)."""
    state_dir = Path(state_dir)
    project_id = str(project_id or "").strip()
    if not project_id:
        return {"ok": False, "error": "projeto inválido"}
    try:
        import coord_mentor
    except Exception as exc:
        return {"ok": False,
                "error": f"módulo do mentor indisponível: {exc}"}
    proposal_name = Path(str(proposal_file or "").strip()).name \
        if str(proposal_file or "").strip() else ""
    item_value = str(item_id or "").strip()
    if proposal_name and item_value:
        return {"ok": False,
                "error": "escolha uma proposta existente ou um item do "
                         "backlog, não ambos"}
    if proposal_name:
        proposal_path = state_dir / "proposals" / proposal_name
        if not proposal_path.is_file():
            return {"ok": False,
                    "error": f"proposta {proposal_name} não encontrada"}
        data = _read_json(proposal_path)
        if not isinstance(data, dict) or data.get("action") != "propose" \
                or not isinstance(data.get("mission"), dict):
            return {"ok": False,
                    "error": f"proposta {proposal_name} não é uma proposta "
                             "enfileirável do coordenador"}
    source = None
    try:
        history = coord_mentor.read_history(state_dir, project_id, limit=1)
        if history and isinstance(history[-1], dict):
            entry = history[-1]
            source = {
                "question": entry.get("question"),
                "answer": entry.get("answer"),
                "asked_at": entry.get("asked_at"),
                "model_ref": entry.get("model_ref"),
                "context_sha256": entry.get("context_sha256"),
            }
    except Exception:
        source = None
    repo_path = (project or {}).get("repo_path") or \
        str(_panel_repo_default(repo))
    try:
        view = coord_mentor.create_intent(
            state_dir, project_id, text,
            mission=mission,
            proposal_file=proposal_name or None,
            item_id=item_value or None,
            paths=paths or None,
            worktree=repo_path,
            source=source,
            authorized_by="painel")
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    result = dict(view)
    result["ok"] = True
    result["message"] = (
        "Intenção já estava registrada na Mesa de Decisões."
        if result.get("dedup") else
        "Intenção registrada na Mesa de Decisões; nada foi enfileirado "
        "nem enviado ao coordenador ainda.")
    return result


def _resolve_mentor_intent_proposal(intent: dict, *, state_dir: Path,
                                    state_path: Path, repo: Path,
                                    backlog_path: str | None
                                    ) -> tuple[dict, Path | None]:
    import coord_coordinator as coordinator
    proposal_name = str(intent.get("proposal_file") or "").strip()
    proposal_path: Path | None = None
    if proposal_name:
        safe_name = Path(proposal_name).name
        proposal_path = state_dir / "proposals" / safe_name
        if not proposal_path.is_file():
            raise ValueError(
                f"proposta referenciada não encontrada: {safe_name}")
        data = _read_json(proposal_path)
        if not isinstance(data, dict) or data.get("action") != "propose" \
                or not isinstance(data.get("mission"), dict):
            raise ValueError(
                f"proposta {safe_name} não é proposta enfileirável do "
                "coordenador")
        return data, proposal_path
    mission = intent.get("mission")
    if isinstance(mission, dict) and mission:
        mission_id = str(mission.get("mission_id") or "")
        proposal_id = hashlib.sha256(json.dumps({
            "intent_id": intent.get("intent_id"),
            "mission_id": mission_id,
            "text": intent.get("text") or "",
        }, ensure_ascii=False, sort_keys=True).encode(
            "utf-8")).hexdigest()[:16]
        return {
            "action": "propose",
            "proposal_id": proposal_id,
            "mission": mission,
            "reason": (
                f"intenção do mentor {intent.get('intent_id')}: "
                f"{intent.get('text') or 'sem texto'}"),
        }, None
    item_id = str(intent.get("item_id") or "").strip()
    if item_id:
        if not backlog_path or not Path(str(backlog_path)).is_file():
            raise ValueError(
                "backlog não encontrado para resolver o item da intenção")
        worktree = str(intent.get("worktree") or repo)
        paths = intent.get("paths")
        if not isinstance(paths, list) or not paths:
            paths = None
        try:
            result = coordinator.propose_next(
                backlog_path=str(backlog_path),
                state_path=str(state_path),
                item_id=item_id,
                worktree=worktree,
                paths=paths)
        except Exception as exc:
            raise ValueError(f"coordenador não propôs para o item "
                             f"{item_id}: {exc}") from exc
        if not isinstance(result, dict) or result.get("action") != "propose" \
                or not isinstance(result.get("mission"), dict):
            reason = (result.get("reason") if isinstance(result, dict)
                      else None) or "ação não gerou proposta"
            raise ValueError(
                f"coordenador não gerou proposta para o item {item_id}: "
                f"{reason}")
        return result, None
    raise ValueError(
        "intenção sem alvo estruturado (proposta, missão ou item do "
        "backlog); nada encaminhado")


def _panel_queued_mission_ids(queue_dir: Path) -> set[str]:
    ids: set[str] = set()
    if not queue_dir.is_dir():
        return ids
    try:
        names = sorted(queue_dir.glob("*.json"))
    except OSError:
        return ids
    for path in names:
        data = _read_json(path)
        if isinstance(data, dict) and data.get("mission_id"):
            ids.add(str(data["mission_id"]))
    return ids


def _panel_proposal_mission_ids(proposals_dir: Path) -> set[str]:
    ids: set[str] = set()
    if not proposals_dir.is_dir():
        return ids
    try:
        names = sorted(proposals_dir.glob("*.json"))
    except OSError:
        return ids
    for path in names:
        data = _read_json(path)
        if not isinstance(data, dict) or data.get("action") != "propose":
            continue
        mission = data.get("mission")
        if isinstance(mission, dict) and mission.get("mission_id"):
            ids.add(str(mission["mission_id"]))
    return ids


def mentor_forward(state_dir: Path = STATE_DIR, project_id: str = "",
                   intent_id: str = "", *, repo: Path | str | None = None,
                   backlog_path: str | None = None) -> dict:
    """Encaminha uma intenção ao coordenador: valida e gera proposta.

    Clique humano explícito (askConfirm no painel). Somente leitura até
    aqui: não enfileira nem executa; o coordenador registra uma proposta
    em proposals/ que ainda exige aprovação humana separada. Valida
    validate_mission, classify_risk=low, ESCALATION_KEYWORDS, budget_block,
    PAUSED (raiz e dispatcher), path-lock/WIP, D-014 e dedup; audita
    mentor_forward em approvals.jsonl e mantém a intenção arquivada.
    """
    state_dir = Path(state_dir)
    project_id = str(project_id or "").strip()
    intent_id = str(intent_id or "").strip()
    repo = _panel_repo_default(repo)
    if not project_id or not intent_id:
        return {"ok": False,
                "error": "intenção do mentor inválida (projeto/id ausente)"}
    state_file = state_dir / "dispatcher" / "state.json"
    queue_dir = state_dir / "queue"
    proposals_dir = state_dir / "proposals"
    if _state_paused(state_dir):
        return {"ok": False,
                "error": "fila pausada (PAUSED); retome a fila para "
                         "encaminhar a intenção ao coordenador"}
    try:
        import coord_mentor
        import coord_dispatcher as disp
        import coord_coordinator as coordinator
        import coord_dispatcher_auto as auto
    except Exception as exc:
        return {"ok": False,
                "error": f"módulos da automação indisponíveis: {exc}"}
    try:
        current = coord_mentor.load_intent(state_dir, project_id, intent_id)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if current is None:
        return {"ok": False, "error": "intenção do mentor não encontrada"}
    if str(current.get("status") or "pending") != "pending":
        return {"ok": False,
                "error": "intenção já encaminhada ao coordenador (dedup); "
                         "nada duplicado"}
    try:
        with _panel_queue_lock(queue_dir):
            with _panel_state_lock(state_file):
                fresh = coord_mentor.load_intent(state_dir, project_id,
                                                 intent_id)
                if fresh is None:
                    return {"ok": False,
                            "error": "intenção do mentor não encontrada"}
                if str(fresh.get("status") or "pending") != "pending":
                    return {"ok": False,
                            "error": "intenção já encaminhada ao "
                                     "coordenador (dedup); nada duplicado"}
                if _state_paused(state_dir):
                    return {"ok": False,
                            "error": "fila pausada (PAUSED); retome a fila "
                                     "para encaminhar a intenção ao "
                                     "coordenador"}
                try:
                    config = auto.load_config(str(state_file))
                except Exception as exc:
                    return {"ok": False, "error": str(exc)}
                if not config.get("enabled"):
                    return {"ok": False,
                            "error": "Fase 2 desligada (auto.json ausente "
                                     "ou enabled=false); nada encaminhado"}
                try:
                    state = disp.load_state(str(state_file))
                except Exception as exc:
                    return {"ok": False,
                            "error": f"estado ilegível: {exc}"}
                usage = auto.daily_usage(state)
                blocked = auto.budget_block(config, usage)
                if blocked:
                    return {"ok": False,
                            "error": f"orçamento diário da Fase 2: "
                                     f"{blocked}; nada encaminhado"}
                try:
                    proposal_data, existing_path = \
                        _resolve_mentor_intent_proposal(
                            fresh, state_dir=state_dir,
                            state_path=state_file, repo=repo,
                            backlog_path=backlog_path)
                except Exception as exc:
                    return {"ok": False, "error": str(exc)}
                safe_intent_text = coord_mentor.sanitize_context(
                    str(fresh.get("text") or ""))
                mission_raw = proposal_data.get("mission")
                try:
                    validated = disp.validate_mission(dict(mission_raw))
                except Exception as exc:
                    return {"ok": False,
                            "error": f"validate_mission: {exc}"}
                paths = validated.get("paths")
                worktree = validated.get("worktree")
                if not isinstance(paths, list) or not paths:
                    return {"ok": False,
                            "error": "validate_mission: paths vazios"}
                if not all(_path_inside_worktree(worktree, p)
                           for p in paths):
                    return {"ok": False,
                            "error": "validate_mission: path fora da "
                                     "worktree"}
                risk = disp.classify_risk(paths)
                if validated.get("risk") != "low" or \
                        risk.get("risk") != "low":
                    detail = (validated.get("risk_reason")
                              or risk.get("risk_reason") or "risco alto")
                    return {"ok": False,
                            "error": f"classify_risk não é low: {detail}; "
                                     "exige decisão individual fora da "
                                     "ponte do mentor"}
                terms = _batch_escalation_terms(coordinator)
                blob_proposal = dict(proposal_data)
                prior_summary = str(blob_proposal.get("summary") or "")
                extra_text = str(safe_intent_text or "")
                blob_proposal["summary"] = " ".join(
                    part for part in (prior_summary, extra_text) if part)
                blob = _batch_text_blob(blob_proposal,
                                        mission_raw if isinstance(
                                            mission_raw, dict) else validated)
                for term in terms:
                    if term in blob:
                        return {"ok": False,
                                "error": "termo de escalação no texto "
                                         f"({term}); esta decisão é do "
                                         "mantenedor e não passa pela "
                                         "ponte do mentor"}
                if _batch_is_paid_override(
                        validated,
                        mission_raw if isinstance(mission_raw, dict)
                        else {}):
                    return {"ok": False,
                            "error": "modelo pago/override D-014 exige "
                                     "aprovação individual no painel"}
                mission_id = validated["mission_id"]
                if mission_id in (state.get("missions") or {}):
                    return {"ok": False,
                            "error": f"missão {mission_id} já registrada no "
                                     "estado (dedup); nada duplicado"}
                queued_ids = _panel_queued_mission_ids(queue_dir)
                if mission_id in queued_ids:
                    return {"ok": False,
                            "error": f"missão {mission_id} já está na fila "
                                     "(dedup); nada duplicado"}
                if existing_path is None:
                    existing_ids = _panel_proposal_mission_ids(proposals_dir)
                    if mission_id in existing_ids:
                        return {"ok": False,
                                "error": f"missão {mission_id} já tem "
                                         "proposta registrada (dedup); "
                                         "nada duplicado"}
                conflict = disp.path_lock_conflict(state, validated)
                if conflict:
                    return {"ok": False, "error": conflict}
                wip = disp.wip_conflict(state, validated)
                if wip:
                    return {"ok": False, "error": wip}
                if existing_path is None:
                    proposal = dict(proposal_data)
                    proposal["action"] = "propose"
                    proposal["mission"] = validated
                    if not proposal.get("proposal_id"):
                        proposal["proposal_id"] = hashlib.sha256(
                            json.dumps({
                                "intent_id": fresh.get("intent_id"),
                                "mission_id": mission_id,
                                "text": fresh.get("text") or "",
                            }, ensure_ascii=False,
                                sort_keys=True).encode("utf-8")
                        ).hexdigest()[:16]
                    if not proposal.get("reason"):
                        proposal["reason"] = (
                            f"intenção do mentor {fresh.get('intent_id')}: "
                            f"{safe_intent_text or ''}")
                    try:
                        written = coordinator.write_proposal(
                            str(state_file), proposal)
                    except Exception as exc:
                        return {"ok": False,
                                "error": f"falha ao registrar proposta no "
                                         f"coordenador: {exc}"}
                    if not written:
                        return {"ok": False,
                                "error": "coordenador não registrou proposta "
                                         "para a intenção"}
                    proposal_path = Path(written)
                else:
                    proposal_path = Path(existing_path)
                forwarded_at = datetime.datetime.now(
                    datetime.timezone.utc).isoformat(timespec="seconds")
                try:
                    updated = coord_mentor.mark_intent(
                        state_dir, project_id, fresh["intent_id"],
                        status="forwarded",
                        forwarded_at=forwarded_at,
                        forwarded_by="painel",
                        mission_id=mission_id,
                        proposal_file=str(proposal_path),
                        proposal_name=proposal_path.name,
                        risk="low")
                except Exception as exc:
                    return {"ok": False,
                            "error": f"proposta registrada em "
                                     f"{proposal_path.name}, mas falhou "
                                     f"marcar a intenção: {exc}"}
                record = {
                    "action": "mentor_forward",
                    "authorized_by": "painel",
                    "at": forwarded_at,
                    "project_id": project_id,
                    "intent_id": fresh.get("intent_id"),
                    "intent_text": safe_intent_text,
                    "mission_id": mission_id,
                    "item_id": validated.get("coordinator", {}).get(
                        "item_id") if isinstance(
                        validated.get("coordinator"), dict) else None,
                    "proposal_file": str(proposal_path),
                    "proposal_name": proposal_path.name,
                    "risk": "low",
                    "paths": paths,
                    "enqueued": False,
                    "state": "PROPOSAL_CREATED",
                    "source_context_sha256": (
                        fresh.get("source") or {}).get("context_sha256")
                    if isinstance(fresh.get("source"), dict) else None,
                }
                warning = _audit_append(state_dir, record)
                result = {
                    "ok": True,
                    "intent_id": fresh.get("intent_id"),
                    "mission_id": mission_id,
                    "proposal_file": str(proposal_path),
                    "proposal_name": proposal_path.name,
                    "risk": "low",
                    "state": "PROPOSAL_CREATED",
                    "status": "forwarded",
                    "proposal_created": True,
                    "enqueued": False,
                }
                if warning:
                    result["warning"] = (
                        f"falha ao auditar em approvals.jsonl: {warning}")
                return result
    except Exception as exc:
        return {"ok": False,
                "error": f"falha ao encaminhar intenção: {exc}"}


def building_api(registry: dict | None = None,
                 overview: dict | None = None) -> dict:
    return _building_data(registry, overview)


def _building_html(registry: dict | None = None,
                   overview: dict | None = None, *,
                   data: dict | None = None) -> str:
    data = data or _building_data(registry, overview)
    lobby = data.get("lobby") or {}
    rooms = []
    for room in data.get("projects") or []:
        color = room.get("color") or "#3b82f6"
        lighting = room.get("lighting") or "dim"
        pid = room.get("id") or ""
        status_bits = []
        if room.get("paused"):
            status_bits.append("Luzes apagadas — fila pausada")
        elif not room.get("configured"):
            status_bits.append("Sem automação configurada")
        else:
            status_bits.append(
                f"{room.get('active_seats', 0)} ativo(s) / "
                f"{room.get('seats', 0)} {'assento' if int(room.get('seats', 0) or 0) == 1 else 'assentos'}")
            if room.get("pending"):
                status_bits.append(f"{room['pending']} pendência(s)")
        rooms.append(
            f'<a class="building-room lighting-{_esc(lighting)}" '
            f'data-project-id="{_esc(pid)}" '
            f'data-lighting="{_esc(lighting)}" '
            f'data-paused="{1 if room.get("paused") else 0}" '
            f'href="{_esc(room.get("href") or "/?project=" + pid)}" '
            f'style="--project-color:{_esc(color)}" '
            f'aria-label="Abrir sala do projeto {_esc(room.get("name"))}">'
            f'<span class="building-room-top">'
            f'<span class="project-monogram">{_esc(room.get("monogram") or "?")}</span>'
            f'<span class="building-room-name">{_esc(room.get("name"))}</span>'
            f'<span class="room-light" aria-hidden="true"></span></span>'
            f'<span class="building-room-meta">{_esc(" · ".join(status_bits))}</span>'
            '</a>')
    rooms_html = "".join(rooms) if rooms else (
        '<p class="empty">Nenhum projeto registrado no prédio.</p>')
    return (
        '<section class="panel building-panel" aria-labelledby="building-title">'
        '<div class="section-head"><h2 id="building-title">Prédio</h2>'
        f'<span class="pill {"warn" if lobby.get("paused") else "ok"}">'
        f'{lobby.get("projects", 0)} sala(s)</span></div>'
        '<div class="building-lobby" data-lobby aria-label="Contadores do prédio">'
        f'<span class="chip" data-lobby-projects>Projetos <b>{_esc(lobby.get("projects", 0))}</b></span>'
        f'<span class="chip" data-lobby-seats>Assentos <b>{_esc(lobby.get("seats", 0))}</b></span>'
        f'<span class="chip" data-lobby-active>Ativos <b>{_esc(lobby.get("active_seats", 0))}</b></span>'
        f'<span class="chip" data-lobby-pending>Pendências <b>{_esc(lobby.get("pending", 0))}</b></span>'
        f'<span class="chip" data-lobby-paused>Pausados <b>{_esc(lobby.get("paused", 0))}</b></span>'
        '</div>'
        f'<div class="building-grid">{rooms_html}</div>'
        '</section>')


def _project_attention_items(project: dict, snap: dict | None) -> list[dict]:
    if snap is None:
        return []
    allowed = bool((project.get("capabilities") or {}).get("actions"))
    base = {
        "project_id": project.get("id") or "",
        "project_name": project.get("name") or project.get("id") or "",
        "project_monogram": project.get("monogram") or "",
        "project_color": project.get("color") or "#3b82f6",
    }
    items = []
    for proposal in snap.get("pending_proposals") or []:
        data = proposal.get("data") or {}
        mission = data.get("mission") or {}
        coordinator = data.get("coordinator") or {}
        mission_id = (mission.get("mission_id")
                      or coordinator.get("source_mission_id")
                      or proposal.get("file") or "")
        item_id = coordinator.get("item_id") or mission.get("item_id") or ""
        stage = coordinator.get("stage") or mission.get("task_type") or ""
        title_bits = [part for part in (item_id, stage) if part]
        title = " · ".join(title_bits) or "Proposta aguardando aprovação"
        summary = _shorten(mission.get("instructions") or mission.get("scope") or "", 160)
        items.append({
            **base,
            "id": f"{project['id']}:proposal:{proposal.get('file')}",
            "kind": "proposal",
            "kind_label": "Proposta",
            "severity": "warn",
            "title": title,
            "summary": summary,
            "mission_id": mission_id,
            "age_seconds": _age_seconds(proposal.get("mtime")),
            "target": {"file": proposal.get("file")},
            "actions": ["approve"] if allowed else [],
            "read_only": not allowed,
        })
    for question in snap.get("pending_questions") or []:
        if not isinstance(question, dict):
            continue
        mid = str(question.get("mission_id") or "")
        session_id = str(question.get("session_id") or "")
        form_id = str(question.get("form_id") or "")
        title = str(question.get("title") or "Pergunta do agente")
        summary = str(question.get("description") or title)
        items.append({
            **base,
            "id": f"{project['id']}:question:{session_id}:{form_id}",
            "kind": "question",
            "kind_label": "Pergunta do agente",
            "severity": "warn",
            "title": _shorten(title, 100),
            "summary": _shorten(summary, 180),
            "mission_id": mid,
            "age_seconds": question.get("age_seconds"),
            "target": {
                "mission_id": mid,
                "session_id": session_id,
                "form_id": form_id,
                "fields": question.get("fields") or [],
            },
            "actions": (["reply_question", "interrupt_question"]
                        if allowed else []),
            "read_only": not allowed,
        })
    for escalation in snap.get("escalations") or []:
        data = escalation.get("data") or {}
        pr_url = str(data.get("pr_url") or "")
        reason = str(data.get("reason") or "")
        items.append({
            **base,
            "id": f"{project['id']}:escalation:{escalation.get('file')}",
            "kind": "escalation",
            "kind_label": "Escalação",
            "severity": "warn",
            "title": _shorten(reason, 80) or "Escalação pendente",
            "summary": _shorten(reason, 180),
            "mission_id": "",
            "age_seconds": _age_seconds(escalation.get("mtime")),
            "target": {"pr_url": pr_url, "file": escalation.get("file")},
            "actions": ["merge"] if (allowed and pr_url) else [],
            "read_only": not allowed,
        })
    mentor_decisions = [decision for decision in
                        (snap.get("pending_decisions") or [])
                        if isinstance(decision, dict)
                        and decision.get("kind") == "mentor_intent"]
    if not mentor_decisions:
        for intent in snap.get("mentor_intents") or []:
            if not isinstance(intent, dict):
                continue
            text = _shorten(intent.get("text") or "", 200)
            mentor_decisions.append({
                "kind": "mentor_intent", "severity": "warn",
                "title": _shorten(f"Encaminhar ao coordenador? {text}", 120),
                "summary": text,
                "mission_id": (intent.get("mission") or {}).get(
                    "mission_id") if isinstance(intent.get("mission"),
                                                dict) else "",
                "age_seconds": _age_seconds(intent.get("created_at")),
                "target": {"intent_id": intent.get("intent_id") or "",
                           "file": intent.get("file") or ""},
            })
    for decision in mentor_decisions:
        target = decision.get("target") if isinstance(
            decision.get("target"), dict) else {}
        intent_id = str(target.get("intent_id") or "")
        if not intent_id:
            continue
        items.append({
            **base,
            "id": f"{project['id']}:mentor_intent:{intent_id}",
            "kind": "mentor_intent",
            "kind_label": "Intenção do mentor",
            "severity": str(decision.get("severity") or "warn"),
            "title": _shorten(decision.get("title")
                              or "Intenção do mentor", 100),
            "summary": _shorten(decision.get("summary") or "", 180),
            "mission_id": str(decision.get("mission_id") or ""),
            "age_seconds": decision.get("age_seconds"),
            "target": {
                "intent_id": intent_id,
                "file": str(target.get("file") or ""),
                "mission_id": str(decision.get("mission_id") or ""),
            },
            "actions": ["forward"] if allowed else [],
            "read_only": not allowed,
        })
    for mission in snap.get("missions") or []:
        if mission.get("state") not in _LIMITED_STATES:
            continue
        mid = str(mission.get("mission_id") or "")
        reason = str(mission.get("block_reason") or "")
        items.append({
            **base,
            "id": f"{project['id']}:model_limited:{mid}",
            "kind": "model_limited",
            "kind_label": "Limite do modelo",
            "severity": "warn",
            "title": f"Missão limitada · {mid}",
            "summary": _shorten(reason, 160),
            "mission_id": mid,
            "age_seconds": _age_seconds(mission.get("when")),
            "target": {"mission_id": mid},
            "actions": ["resume", "discard"] if allowed else [],
            "read_only": not allowed,
        })
    for mission in snap.get("missions") or []:
        if not isinstance(mission, dict) or not mission.get("stale_unknown"):
            continue
        mid = str(mission.get("mission_id") or "")
        secs = int(mission.get("stale_seconds") or 0)
        items.append({
            **base,
            "id": f"{project['id']}:stale_unknown:{mid}",
            "kind": "stale_unknown",
            "kind_label": "UNKNOWN sem sinal",
            "severity": "warn",
            "title": (f"sem sinal há {_stale_age_text(secs)} — "
                      "requer reconciliação"),
            "summary": (f"Missão {mid} em {mission.get('state')} segue em "
                        "ACTIVE_STATES (WIP ocupado); expire só após "
                        "reconciliação e worktree limpa."),
            "mission_id": mid,
            "agent": mission.get("agent"),
            "age_seconds": secs,
            "stale_unknown": True,
            "stale_seconds": secs,
            "target": {
                "mission_id": mid,
                "agent": mission.get("agent"),
                "stale_seconds": secs,
                "reconcile_command": (
                    "python3 .opencode/scripts/coord_ops.py "
                    "expire-unknown --mission " + mid +
                    " --apply --authorized-by painel"),
            },
            "actions": ["expire_unknown"] if allowed else [],
            "read_only": not allowed,
        })
    return items


def _attention_strip_html(snap: dict, project: dict | None = None, *,
                          attention_items: list[dict] | None = None,
                          extra_action: str = "") -> str:
    """HUD compacto de atenção real (sem info) + ação opcional (ex.: Operação)."""
    items = attention_items if isinstance(attention_items, list) else \
        _project_attention_items(project, snap or {}) if project else []
    items = [item for item in items if isinstance(item, dict)
             and item.get("kind") != "config_alert"
             and item.get("severity") != "info"]
    mentor_count = sum(1 for item in items
                       if item.get("kind") == "mentor_intent")
    paused = bool((snap or {}).get("paused"))
    count = len(items)
    count_cls = "warn" if count else "calm"
    count_noun = "decisão precisa" if count == 1 else "decisões precisam"
    count_label = f"{count} {count_noun} de você" if count else "Nada precisa de você"
    count_button = (
        f'<button type="button" class="hud-attention-btn {count_cls}" '
        f'data-attention-count="{count}" data-drawer-open="decisions" '
        f'aria-label="{_esc(count_label)}. Abrir Decisões" '
        f'title="{_esc(count_label)} — abrir Decisões">'
        f'<span class="hud-attention-number">{"" if count == 0 else count}</span> '
        f'<span class="hud-attention-text">{"Nada precisa de você" if count == 0 else ("decisão precisa de você" if count == 1 else "decisões precisam de você")}</span></button>')
    mentor_pill = ""
    if mentor_count:
        mentor_pill = (
            f'<span class="pill info hud-mentor" data-attention-mentor-count>'
            f'🤝 {mentor_count}</span>')
    paused_pill = (
        '<span class="pill warn hud-paused" data-attention-paused>PAUSED</span>'
        if paused else
        '<span class="hud-paused" data-attention-paused hidden>PAUSED</span>')
    rows: list[str] = []
    for item in items[:4]:
        kind = str(item.get("kind") or "")
        title = str(item.get("title") or "")
        summary = str(item.get("summary") or "")
        if kind == "dirty_worktree":
            target_area = "archive"
        elif kind == "model_limited":
            target_area = "ops"
        else:
            target_area = "decisions"
        label = str(item.get("kind_label") or kind or "Atenção")
        target_label = {"archive": "Arquivo", "ops": "Operação"}.get(target_area, "Mesa de Decisões")
        aria = f"Abrir {label}: {title} (em {target_label})"
        focus_target = '#attention-region' if kind == 'model_limited' else ''
        focus_attr = (f' data-focus-target="{focus_target}"' if focus_target else '')
        rows.append(
            f'<li class="attention-strip-item kind-{_esc(kind)}" '
            f'data-attention-kind="{_esc(kind)}">'
            f'<button type="button" class="attention-strip-open" '
            f'data-drawer-open="{_esc(target_area)}"{focus_attr} '
            f'aria-label="{_esc(aria)}" title="{_esc(summary or title)}">'
            f'<span class="badge warn">{_esc(label)}</span>'
            f'<span class="attention-strip-title">{_esc(title)}</span>'
            '</button></li>')
    if rows:
        items_html = (
            '<ul class="attention-strip-list hud-attention-items">'
            + "".join(rows) + '</ul>')
        if len(items) > len(rows):
            items_html += (f'<a class="attention-strip-more" href="/atencao">'
                           f'+{len(items) - len(rows)}</a>')
    else:
        items_html = ''
    action_html = extra_action or ''
    return (
        f'<section class="attention-strip project-hud-attention '
        f'{"has-attention" if count else "is-calm"}" data-attention-strip '
        f'data-mentor-intents="{mentor_count}" aria-label="Atenção agora">'
        '<div class="attention-strip-head">'
        '<span class="attention-strip-label sr-only">Atenção agora</span>'
        f'{count_button}{mentor_pill}{paused_pill}{action_html}</div>'
        f'{items_html}</section>')


def _building_minimap_html(building: dict | None = None,
                           current_id: str = "",
                           registry: dict | None = None) -> str:
    """Mini-mapa compacto do prédio no header do landing da sala."""
    rooms = (building or {}).get("projects") if isinstance(
        building, dict) else None
    if not isinstance(rooms, list):
        rooms = []
        for project in (registry or {}).get("projects") or []:
            if not isinstance(project, dict):
                continue
            pid = str(project.get("id") or "")
            rooms.append({
                "id": pid, "name": project.get("name") or pid,
                "monogram": project.get("monogram") or pid[:2].upper(),
                "color": project.get("color") or "#3b82f6",
                "lighting": "dim", "paused": False, "pending": 0,
                "href": "/?project=" + urllib.parse.quote(pid),
            })
    if not rooms:
        return ""
    entries = []
    for room in rooms:
        if not isinstance(room, dict):
            continue
        pid = str(room.get("id") or "")
        if not pid:
            continue
        lighting = str(room.get("lighting") or "dim")
        current = pid == str(current_id or "")
        color = str(room.get("color") or "#3b82f6")
        href = str(room.get("href") or
                   ("/?project=" + urllib.parse.quote(pid)))
        pending = int(room.get("pending") or 0)
        bits = []
        if room.get("paused"):
            bits.append("pausada")
        elif room.get("configured") is False:
            bits.append("sem automação")
        else:
            bits.append(_pt_plural(int(room.get("active_seats") or 0) or 0,'ativo','ativos'))
        if pending:
            bits.append(_pt_plural(int(pending),'pendência','pendências'))
        pending_html = (
            f'<span class="minimap-badge" data-minimap-pending>'
            f'{_esc(pending)}</span>' if pending else "")
        entries.append(
            f'<li><a class="building-minimap-room lighting-{_esc(lighting)}'
            f'{" current" if current else ""}" '
            f'href="{_esc(href)}" data-project-id="{_esc(pid)}" '
            f'data-minimap-project="{_esc(pid)}" '
            f'data-lighting="{_esc(lighting)}" '
            f'style="--project-color:{_esc(color)}" '
            + ('aria-current="page" ' if current else "")
            + f'title="{_esc(room.get("name") or pid)} — '
            f'{_esc(" · ".join(bits))}" '
            f'aria-label="{_esc(room.get("name") or pid)} no prédio: '
            f'{_esc(" · ".join(bits))}">'
            '<span class="minimap-light" aria-hidden="true"></span>'
            f'<span class="minimap-monogram">{_esc(room.get("monogram") or "?")}</span>'
            f'<span class="minimap-name">{_esc(room.get("name") or pid)}</span>'
            f'{pending_html}</a></li>')
    if not entries:
        return ""
    return (
        '<nav class="building-minimap" data-building-minimap '
        'aria-label="Prédio — mini-mapa dos projetos" title="Mapa do prédio: salas/projetos">'
        '<span class="building-minimap-label" title="Mapa do prédio (projetos)">Prédio</span>'
        f'<ul class="building-minimap-rooms">{"".join(entries)}</ul>'
        '<a class="building-minimap-overview" href="/hoje">'
        'Visão geral</a></nav>')


def _project_summary(project: dict, snap: dict | None,
                     seats: list[dict], attention: list[dict],
                     include_github: bool = True) -> dict:
    repo = _repo_summary(project)
    if include_github:
        repo["open_prs"], repo["open_issues"] = _github_counts(project)
    caps = project.get("capabilities") or {}
    configured = snap is not None
    budget = None
    if configured:
        usage = snap.get("usage") or {}
        auto = snap.get("auto_config") or {}
        coord = snap.get("coordinator_config") or {}
        budget = {
            "usage": usage,
            "limits": {
                "missions": auto.get("max_missions_per_day"),
                "tokens": auto.get("max_tokens_per_day"),
                "paid_cost": auto.get("max_paid_cost_per_day"),
            },
            "cycle": {
                "missions": coord.get("max_missions_per_cycle"),
                "tokens": coord.get("max_tokens_per_cycle"),
            },
        }
    automation = {
        "configured": configured,
        "paused": bool(snap.get("paused")) if configured else False,
        "active_seats": sum(1 for seat in seats
                            if seat.get("state") in ("working", "dispatching")),
        "pending_attention": len(attention),
        "budget": budget,
    }
    if not repo.get("exists"):
        availability = {"ok": False, "reason": "repositório não encontrado"}
    elif not configured:
        availability = {
            "ok": True,
            "reason": project.get("unavailable_reason")
            or "automação não configurada neste projeto",
        }
    else:
        availability = {"ok": True, "reason": ""}
    return {
        "id": project["id"],
        "name": project["name"],
        "monogram": project["monogram"],
        "color": project["color"],
        "capabilities": caps,
        "repo": repo,
        "automation": automation,
        "availability": availability,
        "unavailable_reason": project.get("unavailable_reason") or "",
    }


def _global_budget(entries: list[dict]) -> dict:
    default_entry = next(
        (e for e in entries if e["project"]["id"] == "better-talker"
         and e["snapshot"] is not None), None)
    if default_entry is None:
        default_entry = next(
            (e for e in entries if e["snapshot"] is not None), None)
    projects = []
    for entry in entries:
        summary = entry["summary"]
        budget = summary["automation"]["budget"]
        projects.append({
            "id": summary["id"],
            "name": summary["name"],
            "color": summary["color"],
            "configured": summary["automation"]["configured"],
            "usage": budget["usage"] if budget else None,
            "limits": budget["limits"] if budget else None,
        })
    if default_entry is None:
        return {"shared": True, "source": None, "usage": None,
                "limits": None, "cycle": None, "projects": projects}
    snap = default_entry["snapshot"]
    auto = snap.get("auto_config") or {}
    coord = snap.get("coordinator_config") or {}
    return {
        "shared": True,
        "source": default_entry["project"]["name"],
        "usage": snap.get("usage") or {},
        "limits": {
            "missions": auto.get("max_missions_per_day"),
            "tokens": auto.get("max_tokens_per_day"),
            "paid_cost": auto.get("max_paid_cost_per_day"),
        },
        "cycle": {
            "missions": coord.get("max_missions_per_cycle"),
            "tokens": coord.get("max_tokens_per_cycle"),
        },
        "projects": projects,
    }


def collect_overview(registry: dict | None = None,
                     include_github: bool = True) -> dict:
    registry = registry or safe_load_projects()
    entries = []
    summaries = []
    attention = []
    seats = []
    for project in registry.get("projects") or []:
        snap = _project_snapshot(project)
        project_seats = _project_seats(project, snap) if snap is not None else []
        project_attention = _project_attention_items(project, snap)
        summary = _project_summary(
            project, snap, project_seats, project_attention,
            include_github=include_github)
        entries.append({
            "project": project,
            "snapshot": snap,
            "summary": summary,
            "seats": project_seats,
            "attention": project_attention,
        })
        summaries.append(summary)
        attention.extend(project_attention)
        seats.extend(project_seats)
    return {
        "registry": registry,
        "entries": entries,
        "projects": summaries,
        "attention": attention,
        "seats": seats,
        "budget": _global_budget(entries),
    }


def projects_api(registry: dict | None = None) -> dict:
    overview = collect_overview(registry)
    return {
        "default_project": overview["registry"]["default_project"],
        "projects": overview["projects"],
        "attention_count": len(overview["attention"]),
    }


def agents_api(project_id: str | None = None,
               registry: dict | None = None) -> dict:
    registry = registry or safe_load_projects()
    project = get_project(registry, project_id) or get_project(registry, None)
    if project is None:
        return {"project_id": None, "paused": False,
                "seats": [], "all_seats": [],
                "coordination": None, "tasks_tv": None,
                "tasks_today": None,
                "areas": [], "lighting": "dim"}
    scene = _project_scene_state(project)
    all_seats = list(scene["seats"])
    for other in registry.get("projects") or []:
        if other["id"] == project["id"]:
            continue
        all_seats.extend(_project_seats(other))
    return {
        "project_id": project["id"],
        "paused": scene["paused"],
        "seats": scene["seats"],
        "stale_unknown": scene.get("stale_unknown", []),
        "all_seats": all_seats,
        "coordination": scene.get("coordination"),
        "tasks_tv": scene.get("tasks_tv"),
        "tasks_today": scene.get("tasks_today"),
        "areas": scene["areas"],
        "lighting": scene["lighting"],
    }


def attention_api(registry: dict | None = None) -> dict:
    overview = collect_overview(registry)
    return {"items": overview["attention"], "count": len(overview["attention"])}


PAGE_CSS = r"""
:root{
 color-scheme:dark;
 --bg:#0f1722;--bg-elev:#172433;--bg-elev-2:#111c2a;--bg-hover:#1d2e42;
 --line:#ffffff1a;--line-strong:#ffffff2b;--text:#e8eef5;--muted:#b8c6d6;
 --accent:#2563eb;--accent-hover:#2f74f5;--accent-soft:#93c5fd;
 --success:#166534;--success-hover:#1f7a4d;--success-text:#8fe3b1;
 --warn:#92400e;--warn-bg:#3b2a12;--warn-text:#fcd38d;
 --danger:#e5534b;--danger-text:#ffaaa5;
 --radius:14px;--radius-sm:10px;--shadow:0 2px 10px #0004;
 --font:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
 --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0 auto;padding:1rem;max-width:110rem;background:var(--bg);
 color:var(--text);font-family:var(--font);line-height:1.45}
body.live-open{overflow:hidden}
h1{font-size:clamp(1.25rem,2vw,1.5rem);margin:0;letter-spacing:-.01em}
h2{font-size:1.05rem;margin:0}
a{color:var(--accent-soft)}
:where(a,button,summary,input,select,textarea,[tabindex]):focus-visible{
 outline:2px solid var(--accent-soft);outline-offset:2px}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;
 overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.skip-link{position:absolute;left:.75rem;top:-5rem;background:#fff;color:#111;
 padding:.6rem .8rem;border-radius:8px;z-index:300;font-weight:700}
.skip-link:focus{top:.75rem}
.topbar{display:flex;flex-wrap:wrap;gap:.75rem 1rem;align-items:flex-start;
 justify-content:space-between;margin:.25rem 0 1rem}
.title-muted{color:var(--muted);font-weight:600}
.sub{color:var(--muted);font-size:.92rem;margin:.3rem 0 0;max-width:60rem}
.header-actions{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.conn{display:inline-flex;align-items:center;gap:.4rem;font-size:.82rem;
 color:var(--muted);border:1px solid var(--line);border-radius:999px;
 padding:.35rem .7rem;background:var(--bg-elev)}
.conn .dot{width:.55rem;height:.55rem;border-radius:50%;
 background:var(--success-text);display:inline-block;flex:none}
.conn.offline{color:var(--danger-text)}
.conn.offline .dot{background:var(--danger-text)}
.conn-time{font-variant-numeric:tabular-nums;opacity:.85}
button,.btn{display:inline-flex;align-items:center;justify-content:center;
 gap:.35rem;white-space:nowrap;background:var(--accent);color:#fff;
 border:1px solid transparent;border-radius:999px;padding:.5rem .95rem;
 font:inherit;font-weight:700;font-size:.9rem;line-height:1.15;
 cursor:pointer;min-height:2.5rem;text-decoration:none}
button:hover,.btn:hover{background:var(--accent-hover)}
button:disabled{opacity:.55;cursor:not-allowed}
.btn-ghost{background:transparent;border-color:var(--line-strong);color:var(--text)}
.btn-ghost:hover{background:var(--bg-hover)}
.btn-secondary{background:var(--bg-hover);color:var(--text);border-color:var(--line)}
.btn-secondary:hover{background:#273a50}
.btn-success{background:var(--success)}
.btn-success:hover{background:var(--success-hover)}
.btn-warn{background:transparent;color:var(--warn-text);border-color:#d97706}
.btn-warn:hover{background:var(--warn-bg)}
.btn-danger,.fechar{background:transparent;border-color:var(--danger);
 color:var(--danger-text)}
.btn-danger:hover,.fechar:hover{background:#3a1d1c}
.btn-sm{min-height:2.25rem;padding:.35rem .8rem;font-size:.85rem}
.btn-icon{width:2.5rem;height:2.5rem;padding:0;border-radius:50%;
 background:var(--bg-hover);border-color:var(--line);color:var(--text)}
.btn-icon:hover{background:#273a50}
.btn.busy,button.busy{opacity:.65;cursor:wait}
:focus-visible{outline:3px solid #93c5fd;outline-offset:2px}
button:focus-visible,.btn:focus-visible,a:focus-visible,input:focus-visible,
select:focus-visible,textarea:focus-visible,summary:focus-visible,
[tabindex]:focus-visible{outline:3px solid #93c5fd;outline-offset:2px}
.link-btn:focus-visible{outline:2px solid #93c5fd;outline-offset:2px}
.panel,.attention{background:var(--bg-elev);border:1px solid var(--line);
 border-radius:var(--radius);padding:.95rem 1rem;box-shadow:var(--shadow);
 min-width:0;margin:0}
.attention{margin-bottom:.85rem}
.section-head{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;
 justify-content:space-between;margin:0 0 .75rem}
.section-head h2{margin:0}
.pill{display:inline-flex;align-items:center;justify-content:center;gap:.35rem;
 border-radius:999px;padding:.2rem .6rem;font-size:.78rem;font-weight:700;
 background:#33475e;color:#fff;white-space:nowrap}
.pill.ok{background:var(--success)}
.pill.warn{background:var(--warn)}
.pill.danger{background:#991b1b}
.badge{display:inline-flex;align-items:center;border-radius:999px;
 padding:.15rem .55rem;font-size:.76rem;font-weight:700;
 background:#33475e;color:#e8eef5;white-space:nowrap}
.badge.completed{background:var(--success)}
.badge.running{background:var(--accent)}
.badge.model_limited{background:var(--warn)}
.badge.closed_unknown,.badge.failed,.badge.discarded{background:#475569}
.mono{font-family:var(--mono);font-size:.86em}
.link-btn{background:none;border:0;padding:0;min-height:0;color:var(--accent-soft);
 font:inherit;font-size:.86em;font-family:var(--mono);text-align:left;
 cursor:pointer;text-decoration:underline;text-underline-offset:2px;
 white-space:normal;border-radius:3px}
.link-btn:hover{background:none;color:#cfe6ff}
.grid{display:grid;grid-template-columns:minmax(0,1fr);gap:.85rem;
 align-items:start}
.side-col{display:flex;flex-direction:column;gap:.85rem;min-width:0}
#attention-region,#prs-region{min-width:0}
#prs-region{margin-top:.85rem}
.history-panel{margin-top:.85rem}
#budget-region{min-width:0}
/* atenção */
.attention-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,20rem),1fr));
 gap:.75rem;align-items:start}
.attention-block{background:var(--bg-elev-2);border:1px solid var(--line);
 border-radius:var(--radius-sm);padding:.75rem;min-width:0}
.attention-block h3{font-size:.92rem;margin:0 0 .55rem;display:flex;
 justify-content:space-between;gap:.5rem;align-items:center}
.attention-list{display:flex;flex-direction:column;gap:.55rem;margin:0;
 padding:0;list-style:none}
.attention-list.scroll{max-height:19rem;overflow:auto;padding-right:.2rem}
.attention-card{background:var(--bg-elev);border:1px solid var(--line);
 border-radius:var(--radius-sm);padding:.65rem .7rem;min-width:0}
.attention-card .card-top{display:flex;flex-wrap:wrap;gap:.4rem;
 align-items:center;justify-content:space-between;margin-bottom:.25rem}
.attention-card .card-title{margin:.15rem 0;font-weight:700;font-size:.92rem;
 overflow-wrap:anywhere}
.attention-card .meta{margin:.15rem 0;color:var(--muted);font-size:.82rem;
 overflow-wrap:anywhere}
.attention-card .card-actions{display:flex;flex-wrap:wrap;gap:.4rem;
 margin-top:.55rem;align-items:center}
.decisions-maintenance{margin-top:.75rem}
.batch-form,.archive-form{display:flex;flex-wrap:wrap;gap:.45rem;
 align-items:flex-end}
.batch-label{font-size:.8rem;font-weight:700;color:var(--muted)}
.batch-meta{font-size:.75rem;color:var(--muted);padding-bottom:.55rem}
.batch-input{width:4.5rem;min-width:4.5rem;min-height:2.75rem;
 padding:.45rem .5rem;border-radius:8px;border:1px solid var(--line);
 background:#0c1420;color:var(--text);font:inherit}
.decisions-maintenance .btn{min-height:2.75rem}
.decisions-footer{margin-top:0}
.drawer-section{border:1px solid var(--line);border-radius:10px;background:var(--bg-elev);margin:.6rem 0}
.drawer-section-summary{cursor:pointer;padding:.6rem .75rem;font-size:.82rem;font-weight:700;color:var(--text);list-style:none;display:flex;align-items:center;gap:.4rem;min-height:2.75rem}
.drawer-section-summary::-webkit-details-marker{display:none}
.drawer-section-summary::before{content:"▸";color:var(--muted);font-size:.75rem;flex:none}
.drawer-section[open]>.drawer-section-summary::before{content:"▾"}
.drawer-section-body{padding:0 .75rem .75rem}
.ops-tools{display:flex;flex-wrap:wrap;gap:.45rem}
.ops-tools .btn{min-height:2.75rem}
.ops-meters{margin-top:.45rem}
.ops-meters .hrm-meters{display:grid;gap:.65rem;min-width:0}
.ops-meters .hrm-meter{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.2rem .6rem;align-items:baseline;min-width:0;white-space:normal;font-size:.86rem}
.ops-meters .hrm-meter-sep,.ops-meters .hrm-meter-divider{display:none}
.ops-meters .hrm-meter-label{white-space:normal;overflow:visible;text-overflow:clip}
.ops-meters .hrm-meter-value{white-space:normal;overflow:visible;text-overflow:clip;max-width:none;text-align:right;min-width:0}
.ops-meters .hrm-meter-track{grid-column:1/-1;width:100%;height:.5rem}
.hud-ops-btn{margin-left:auto;min-height:2.75rem;white-space:nowrap}
@media(max-width:720px){.hud-ops-btn{display:none}}
.mentor-fab{position:fixed;right:16px;bottom:calc(16px + env(safe-area-inset-bottom,0px));z-index:55;display:inline-flex;align-items:center;gap:.45rem;min-height:48px;padding:.65rem 1rem;border-radius:999px;border:1px solid #f59e0b66;background:#1a2433;color:var(--text);box-shadow:0 10px 28px #0008;font:inherit;font-weight:800;cursor:pointer}
.mentor-fab:hover{background:#223149;border-color:#f59e0baa}
.mentor-fab-icon{color:#fbbf24;font-size:1rem;line-height:1}
.mentor-fab-label{font-size:.88rem}
.mentor-fab-badge{position:absolute;top:-2px;right:-2px;width:.72rem;height:.72rem;border-radius:50%;background:#f59e0b;box-shadow:0 0 0 2px #0f1722}
body.zone-drawer-open .mentor-fab,body.live-open .mentor-fab,.mentor-fab[hidden]{display:none!important}
.mentor-drawer-body{padding:0}
.mentor-drawer-body .mentor-panel{border:0;background:transparent;padding:0;box-shadow:none}
.mentor-drawer-body .btn,.mentor-drawer-body button{min-height:2.75rem}
@media(max-width:720px){
 .mentor-fab{width:56px;height:56px;min-height:56px;padding:0;justify-content:center;bottom:calc(4.6rem + env(safe-area-inset-bottom,0px) + 12px);right:16px}
 .mentor-fab-label{display:none}
 .project-room[data-office-first="1"]{padding-bottom:calc(5.5rem + env(safe-area-inset-bottom,0px))!important}
 .hrm-program-bar{padding-right:4.5rem}
}
@media(prefers-reduced-motion:no-preference){
 .mentor-fab{transition:background .15s ease,border-color .15s ease,transform .15s ease}
 .mentor-fab:hover{transform:translateY(-1px)}
}
.decisions-maintenance .drawer-section-body,.maintenance-actions{display:flex;flex-wrap:wrap;gap:.5rem .75rem;align-items:flex-end}
.attention-card details{margin-top:.35rem}
.attention-card details summary{font-size:.82rem;font-weight:600;
 color:var(--accent-soft);cursor:pointer}
.attention-card details p{margin:.35rem 0;font-size:.82rem;color:var(--muted)}
.more-limited{margin-top:.55rem}
.more-limited>summary{font-size:.85rem;font-weight:600;color:var(--accent-soft);cursor:pointer}
.more-limited .attention-list{margin-top:.55rem}
.limited-row{display:flex;flex-wrap:wrap;gap:.5rem .75rem;align-items:center;
 justify-content:space-between}
.limited-main{min-width:0;flex:1 1 18rem}
.limited-card>.limited-row .card-top{justify-content:flex-start;margin-bottom:.15rem}
.limited-card .card-top .meta{margin:0;font-size:.78rem}
.limited-reason{margin:0;display:-webkit-box;-webkit-line-clamp:2;
 -webkit-box-orient:vertical;overflow:hidden}
.limited-card form{margin:0;flex:none}
.limited-actions{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;flex:none}
.pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.8rem;
 background:var(--bg);border:1px solid var(--line);border-radius:8px;
 padding:.55rem;max-height:14rem;overflow:auto;margin:.4rem 0 0}
/* cena */
.house{position:relative;border-radius:12px;overflow:hidden;background:#243447}
.house.off .scene-wrap{filter:brightness(.55) saturate(.8)}
.scene-wrap{position:relative;aspect-ratio:760/400;width:100%}
.room-svg{display:block;width:100%;height:100%}
.scene-overlay{position:absolute;inset:0}
.tag{position:absolute;background:#2e4055e6;border:1px solid #ffffff1f;
 border-radius:999px;padding:.25rem .55rem;
 font-size:clamp(.62rem,1.7vw,.78rem);z-index:2;white-space:nowrap}
.board-tag{left:4%;top:5%}
.door-tag{right:3%;top:10%}
.jar-tag{left:50%;bottom:3%;transform:translateX(-50%)}
.avatar{position:absolute;transform:translate(-50%,-100%);width:44px;
 height:auto;padding:0;margin:0;background:none;border:0;border-radius:0;
 min-height:0;color:#eef;font:inherit;font-weight:400;line-height:normal;
 text-align:center;cursor:pointer;transition:left 1.2s ease,top 1.2s ease;
 z-index:3;display:block}
.avatar:disabled{cursor:default;opacity:1}
.avatar:hover{background:none}
.avatar .head{display:block;width:24px;height:24px;border-radius:6px;
 background:#f2c79b;margin:0 auto;box-shadow:inset 0 6px 0 #4a3220}
.avatar .body{display:block;width:32px;height:30px;border-radius:6px;
 margin:1px auto 0;color:#fff;font-weight:700;line-height:30px;font-size:.9rem}
.avatar .legs{display:block;width:26px;height:14px;margin:0 auto;
 background:linear-gradient(90deg,#33475e 42%,transparent 42% 58%,#33475e 58%)}
.avatar.working .body{animation:bob .45s infinite alternate;
 box-shadow:0 0 18px #8fd3a899}
.avatar.working .head{animation:bob .9s infinite alternate}
.avatar.working::after{content:'•••';display:block;color:#8fd3a8;
 animation:float .6s infinite alternate;font-size:.8rem;line-height:1}
.avatar.sleeping{opacity:.85}
.avatar.limited .body{box-shadow:0 0 18px #f59e0b99;filter:grayscale(.15);
 animation:pulse 1.8s ease-in-out infinite alternate}
.avatar.limited::after{content:'⚠';display:block;color:#fbbf24;
 font-size:.8rem;line-height:1;animation:float 1.8s ease-in-out infinite alternate}
.avatar.idle::after{content:'☕';display:block;font-size:.72rem;line-height:1;
 opacity:.75}
@keyframes pulse{from{box-shadow:0 0 10px #f59e0b55}
 to{box-shadow:0 0 22px #f59e0bbb}}
@keyframes bob{from{transform:translateY(0)}to{transform:translateY(-4px)}}
@keyframes float{from{transform:translateY(0);opacity:.6}
 to{transform:translateY(-6px);opacity:1}}
.bubble{position:absolute;left:50%;bottom:calc(100% + .2rem);
 transform:translateX(-50%);background:#fff;color:#223;border-radius:10px;
 padding:.25rem .5rem;font-size:.68rem;width:max-content;
 max-width:min(46vw,12rem);white-space:normal;word-break:break-word;
 box-shadow:0 2px 6px #0005;line-height:1.3;z-index:4}
.agent-status{list-style:none;margin:.7rem 0 0;padding:0;display:grid;gap:.35rem}
.agent-status li{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;
 font-size:.86rem;color:var(--muted)}
.agent-status b{color:var(--text)}
.status-dot{width:.55rem;height:.55rem;border-radius:50%;background:#64748b;
 display:inline-block;flex:none}
.status-dot.working{background:#4ade80}
.status-dot.limited{background:#fbbf24}
.status-dot.dirty,.status-dot.blocked,.status-dot.error,.status-dot.stale{background:#f59e0b}
.status-dot.dispatching{background:#38bdf8}
/* sala do projeto (nível 2) e prédio (nível 1) */
.header-building{display:flex;flex-wrap:wrap;gap:.45rem;align-items:center;
 justify-content:flex-end;max-width:100%}
.building-minimap{display:flex;flex-wrap:wrap;gap:.3rem;align-items:center;
 background:var(--bg-elev);border:1px solid var(--line);border-radius:999px;
 padding:.22rem .45rem;max-width:100%}
.building-minimap-label{font-size:.66rem;text-transform:uppercase;
 letter-spacing:.06em;color:var(--muted);font-weight:800;padding-left:.25rem}
.building-minimap-rooms{display:flex;flex-wrap:wrap;gap:.25rem;list-style:none;
 margin:0;padding:0}
.building-minimap-room{display:inline-flex;align-items:center;gap:.25rem;
 padding:.22rem .5rem;border-radius:999px;border:1px solid var(--line);
 background:var(--bg-elev-2);color:var(--text);text-decoration:none;
 font-size:.76rem;min-height:2rem;line-height:1.1}
.building-minimap-room:hover{background:var(--bg-hover)}
.building-minimap-room.current{border-color:var(--project-color,var(--accent));
 background:#1b2d42;font-weight:700}
.minimap-light{width:.5rem;height:.5rem;border-radius:50%;background:#64748b;
 flex:none;display:inline-block}
.building-minimap-room[data-lighting="on"] .minimap-light{background:#4ade80}
.building-minimap-room[data-lighting="dim"] .minimap-light{background:#64748b}
.building-minimap-room[data-lighting="warn"] .minimap-light{background:#fbbf24}
.building-minimap-room[data-lighting="locked"] .minimap-light{background:#f87171}
.building-minimap-room[data-lighting="off"] .minimap-light{background:#334155}
.minimap-monogram{font-weight:800;font-size:.68rem;
 color:var(--project-color,var(--accent))}
.minimap-name{max-width:7.5rem;overflow:hidden;text-overflow:ellipsis;
 white-space:nowrap}
.minimap-badge{font-size:.66rem;font-weight:800;border-radius:999px;
 padding:.02rem .32rem;background:var(--warn);color:#fff}
.building-minimap-overview{font-size:.72rem;color:var(--accent-soft);
 padding:0 .3rem;white-space:nowrap}
/* Corte A: HUD de atenção horizontal (inclui intenções do mentor) */
.attention-strip{background:var(--bg-elev);border:1px solid var(--line);
 border-radius:var(--radius);padding:.55rem .7rem;margin:0 0 .75rem;
 box-shadow:var(--shadow);min-width:0}
.attention-strip-head{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center;
 margin-bottom:.35rem}
.attention-strip-label{font-size:.76rem;font-weight:800;text-transform:uppercase;
 letter-spacing:.06em;color:var(--muted)}
.attention-strip-list{display:flex;gap:.4rem;overflow-x:auto;list-style:none;
 margin:0;padding:0 0 .15rem;-webkit-overflow-scrolling:touch}
.attention-strip-item{flex:0 0 auto;max-width:min(78vw,22rem)}
.attention-strip-open{display:flex;align-items:center;gap:.4rem;width:100%;
 background:var(--bg-elev-2);border:1px solid var(--line);
 border-left:3px solid #d97706;border-radius:999px;padding:.28rem .6rem;
 color:var(--text);font:inherit;font-size:.8rem;min-height:2.75rem;
 text-align:left;white-space:normal}
.attention-strip-item.kind-mentor_intent .attention-strip-open{
 border-left-color:#3b82f6}
.attention-strip-open:hover{background:var(--bg-hover)}
.attention-strip-title{overflow:hidden;text-overflow:ellipsis;
 white-space:nowrap;max-width:16rem}
.attention-strip-more{font-size:.76rem;color:var(--accent-soft);
 margin-left:.35rem;white-space:nowrap}
.attention-strip-empty{margin:.15rem 0 0;color:var(--muted);font-size:.84rem}
/* Corte A: zonas da sala em drawer */
.project-room .room-zones{grid-template-columns:minmax(0,1fr);
 grid-template-areas:"stations"}
.zone-drawer-nav{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;
 margin:0 0 .65rem}
.zone-drawer-nav .pill{font-size:.7rem;padding:.1rem .4rem}
.zone-head-actions{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center}
.zone-drawer{position:fixed;top:0;right:0;bottom:0;width:min(40rem,100vw);
 z-index:70;background:#0d1622;border-left:1px solid var(--line-strong);
 box-shadow:-14px 0 40px #0008;padding:1rem;overflow:auto;border-radius:0}
.zone-drawer.open{display:block}
#zone-drawer-backdrop{position:fixed;inset:0;background:rgba(4,8,14,.66);
 z-index:60}
body.zone-drawer-open{overflow:hidden}
.zone-drawer-close{flex:none}
.zone-drawer .zone-head{position:sticky;top:0;z-index:5;background:#0d1622;padding:.75rem 0 .65rem;margin:0 0 .65rem;border-bottom:1px solid var(--line)}
.zone-drawer .zone-head h3{margin:0}
.zone-drawer [id]{scroll-margin-top:5rem}
#scene-region{margin-bottom:.85rem}
@media(max-width:720px){
 .zone-drawer{width:100vw}
 .header-building{width:100%;justify-content:flex-start}
 .building-minimap{border-radius:12px}
}
.project-room{position:relative;overflow:hidden}
.project-room .room-zones{display:grid;gap:.75rem;align-items:start;
 grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);
 grid-template-areas:"stations decisions" "stations infra" "archive archive"}
.room-zone{border:1px solid var(--line);border-radius:var(--radius-sm);
 background:var(--bg-elev-2);padding:.65rem;min-width:0;
 transition:border-color .25s ease,box-shadow .25s ease,filter .25s ease,opacity .25s ease}
.room-zone[data-area="stations"]{grid-area:stations}
.room-zone[data-area="decisions"]{grid-area:decisions}
.room-zone[data-area="infra"]{grid-area:infra}
.room-zone[data-area="archive"]{grid-area:archive}
.zone-head{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;
 justify-content:space-between;margin-bottom:.45rem}
.zone-head h3{font-size:.9rem;margin:0}
.room-zone.lighting-on,.project-room.lighting-on{border-color:#3b82f666}
.room-zone.lighting-dim,.project-room.lighting-dim{opacity:.84}
.zone-drawer.room-zone.lighting-on,.zone-drawer.room-zone.lighting-dim,.zone-drawer.room-zone.lighting-warn,
.zone-drawer.room-zone.lighting-locked,.zone-drawer.room-zone.lighting-off{opacity:1;filter:none}
.room-zone.lighting-warn{border-color:#d97706;
 box-shadow:0 0 0 1px #d9770655,0 0 22px #f59e0b22}
.room-zone.lighting-locked{border-color:#b91c1c;
 box-shadow:0 0 0 1px #b91c1c55,0 0 18px #ef444422}
.room-zone.lighting-off,.project-room.lighting-off{filter:saturate(.35) brightness(.62)}
.room-zone .station-floor{aspect-ratio:760/380;border-radius:10px;
 overflow:hidden;background:#243447}
.room-zone .station-floor .scene-wrap{aspect-ratio:760/380}
.seat-status{list-style:none;margin:.55rem 0 0;padding:0;display:grid;gap:.3rem}
.seat-status li{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;
 font-size:.84rem;color:var(--muted)}
.seat-status b{color:var(--text)}
.seat-timelines{display:grid;gap:.4rem;margin-top:.55rem}
.seat-timeline{border:1px solid var(--line);border-radius:8px;
 background:var(--bg);padding:.35rem .5rem}
.seat-timeline summary{font-size:.82rem;font-weight:700;
 color:var(--accent-soft);cursor:pointer}
.timeline-list{list-style:none;margin:.4rem 0 0;padding:0;display:grid;
 gap:.3rem;max-height:12rem;overflow:auto}
.timeline-list li{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center;
 font-size:.78rem;color:var(--muted);border-top:1px dashed var(--line);
 padding-top:.25rem}
.timeline-list time{color:var(--text);font-variant-numeric:tabular-nums}
/* Corte B: boneco rico, Tasks TV e quadro Tarefas de hoje */
.avatar .head{position:relative;overflow:hidden}
.avatar .hair{position:absolute;left:1px;right:1px;top:0;height:7px;
 background:#4a3220;border-radius:6px 6px 2px 2px}
.avatar .face{position:absolute;left:4px;right:4px;top:8px;bottom:2px;
 background:#f2c79b;border-radius:4px}
.avatar .eyes{position:absolute;left:2px;right:2px;top:3px;height:4px}
.avatar .eyes::before,.avatar .eyes::after{content:'';position:absolute;
 top:0;width:4px;height:4px;border-radius:50%;background:#1f2937}
.avatar .eyes::before{left:1px}
.avatar .eyes::after{right:1px}
.avatar .mouth{position:absolute;left:50%;bottom:1px;width:7px;height:3px;
 margin-left:-3.5px;border-radius:0 0 6px 6px;background:#9f4a3f}
.avatar.sleeping .eyes::before,.avatar.sleeping .eyes::after{
 height:1px;top:2px;border-radius:2px}
.avatar.limited .mouth{border-radius:50%;width:4px;height:4px}
.avatar .body{position:relative}
.avatar .collar{position:absolute;left:50%;top:-2px;width:12px;height:6px;
 margin-left:-6px;background:#e2e8f0;border-radius:0 0 5px 5px;opacity:.9}
.avatar .body-label{position:relative}
.avatar .arms{position:absolute;left:50%;top:34px;width:42px;height:14px;
 margin-left:-21px;pointer-events:none}
.avatar .arm{position:absolute;top:0;width:6px;height:13px;border-radius:3px;
 background:#e8b98b}
.avatar .arm.left{left:2px;transform:rotate(18deg);transform-origin:top center}
.avatar .arm.right{right:2px;transform:rotate(-18deg);transform-origin:top center}
.avatar.working .arm.left{animation:type .32s infinite alternate}
.avatar.working .arm.right{animation:type .32s infinite alternate-reverse}
.avatar .doll-prop{position:absolute;right:-.3rem;top:.1rem;left:auto;
 bottom:auto;transform:none;font-size:.76rem;line-height:1;z-index:4;
 filter:drop-shadow(0 1px 2px #000)}
@keyframes type{from{transform:rotate(14deg)}to{transform:rotate(30deg)}}
.door-tag{right:3%;top:44%}
.tasks-tv{position:absolute;right:2%;top:4%;width:min(35%,13rem);z-index:4}
.tv-frame{background:#0b1220;border:2px solid #334155;border-radius:10px;
 padding:.35rem .45rem;box-shadow:0 4px 14px #0008,inset 0 0 20px #0ea5e922;
 background-image:linear-gradient(#ffffff08 1px,transparent 1px);
 background-size:100% 3px}
.tv-head{display:flex;justify-content:space-between;gap:.35rem;
 align-items:center;font-size:.66rem;font-weight:800;color:#e2e8f0;
 margin-bottom:.25rem}
.tv-live{color:#4ade80;font-size:.58rem;font-weight:700;letter-spacing:.04em}
.tasks-tv .tv-feed{max-height:6.5rem;overflow:auto;display:grid;gap:.2rem;
 font-size:.66rem;color:#cbd5e1}
.tv-task-row{margin:0;overflow-wrap:anywhere}
.tv-task-row .badge{font-size:.58rem;padding:.05rem .3rem}
.tv-foot{border-top:1px dashed #334155;margin-top:.25rem;padding-top:.2rem;
 font-size:.58rem;color:#94a3b8;overflow-wrap:anywhere}
.tasks-board{margin:.85rem 0}
.tasks-board-grid{display:grid;gap:.65rem;
 grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));
 align-items:start}
.task-column{background:var(--bg-elev-2);border:1px solid var(--line);
 border-radius:var(--radius-sm);padding:.55rem;min-width:0}
.task-column h3{font-size:.85rem;margin:0 0 .4rem;display:flex;
 justify-content:space-between;gap:.35rem;align-items:center}
.task-column h3 .pill{font-size:.68rem}
.task-card-list{list-style:none;margin:0;padding:0;display:grid;gap:.4rem}
.task-card{background:var(--bg-elev);border:1px solid var(--line);
 border-radius:8px;padding:.45rem .55rem;min-width:0}
.task-card-top{display:flex;flex-wrap:wrap;gap:.3rem;align-items:center;
 margin-bottom:.2rem}
.task-card .meta{margin:.15rem 0;color:var(--muted);font-size:.74rem;
 overflow-wrap:anywhere}
.task-card .card-actions{display:flex;flex-wrap:wrap;gap:.3rem}
.task-card-compact{padding:.35rem .5rem}
.task-card-compact .task-line{display:flex;flex-wrap:wrap;gap:.2rem .35rem;align-items:center;font-size:.78rem;color:var(--muted);line-height:1.35}
.task-card-compact .task-id{color:var(--text)}
.task-card-compact .task-role{color:var(--text);font-weight:600}
.task-card-compact .task-sep{color:var(--muted);opacity:.7}
.task-card-compact .task-result-link{margin-left:auto}
.tasks-board-summary-meta{margin:0;color:var(--muted);font-size:.8rem}
/* Corte C: drawers sobre a sala (decisões/mentor), timeline/replay leve */
.project-room{overflow:visible}
.project-room.lighting-off{filter:none}
.project-room.lighting-off .room-zones{filter:saturate(.35) brightness(.62)}
.zone-drawer.lighting-off,.zone-drawer.lighting-on,
.zone-drawer.lighting-warn,.zone-drawer.lighting-locked{filter:none}
.drawer-section-tabs{display:flex;flex-wrap:wrap;gap:.35rem;margin:0 0 .55rem;
 border-bottom:1px solid var(--line);padding-bottom:.45rem}
.drawer-tab{background:transparent;border:1px solid var(--line);
 color:var(--muted);border-radius:999px;padding:.3rem .7rem;
 min-height:2.75rem;font:inherit;font-weight:700;font-size:.8rem}
.drawer-tab:hover{background:var(--bg-hover);color:var(--text)}
.drawer-tab.active{background:#1b2d42;color:#fff;border-color:var(--accent);
 box-shadow:0 0 0 1px #3b82f655}
.timeline-replay{display:flex;flex-direction:column;gap:.45rem}
.timeline-replay-controls{display:flex;flex-wrap:wrap;gap:.4rem;
 align-items:center}
.replay-counter{font-size:.78rem;color:var(--muted);
 font-variant-numeric:tabular-nums}
.timeline-replay-detail{background:var(--bg);border:1px solid var(--line);
 border-radius:8px;padding:.45rem .55rem;font-size:.82rem;
 color:var(--text);margin:0;overflow-wrap:anywhere}
.timeline-replay-list{list-style:none;margin:0;padding:0;display:grid;
 gap:.4rem;max-height:55vh;overflow:auto}
.timeline-replay-event{border:1px solid var(--line);
 border-left:3px solid #475569;border-radius:8px;
 background:var(--bg-elev-2);padding:.45rem .55rem;min-width:0}
.timeline-replay-event.current{border-color:#fbbf24;
 border-left-color:#fbbf24;box-shadow:0 0 0 1px #fbbf2455}
.timeline-event-head{display:flex;flex-wrap:wrap;gap:.35rem;
 align-items:center;font-size:.74rem;color:var(--muted)}
.timeline-event-title{margin:.2rem 0;font-weight:700;font-size:.84rem;
 overflow-wrap:anywhere}
.timeline-replay-event .meta{margin:.15rem 0;font-size:.76rem;
 color:var(--muted);overflow-wrap:anywhere}
[data-drawer-open].active-drawer{border-color:var(--accent);
 background:#1b2d42;color:#fff}
/* Corte D: coordenação, papéis, dossiê e delegação */
.delegation-arrows{position:absolute;inset:0;width:100%;height:100%;
 pointer-events:none;z-index:2;overflow:visible}
.delegation-arrows line{stroke:#fbbf24;stroke-width:1.4;
 stroke-dasharray:2.2 1.6;vector-effect:non-scaling-stroke}
#delegation-arrowhead path{fill:#fbbf24}
.coordination-doll{position:absolute;left:50%;top:32%;
 transform:translate(-50%,-100%);width:58px;height:auto;padding:0;
 margin:0;background:none;border:0;border-radius:0;min-height:0;
 color:#fff7ed;font:inherit;font-weight:700;line-height:1.1;
 text-align:center;cursor:pointer;z-index:4;display:block}
.coordination-doll:hover{background:none}
.coordination-doll .coord-crown{display:block;font-size:.72rem;line-height:1;
 color:#fbbf24;text-shadow:0 0 6px #f59e0b88}
.coordination-doll .coord-head{display:block;width:26px;height:26px;
 border-radius:50%;background:#fde7c5;margin:0 auto;
 box-shadow:inset 0 5px 0 #7c3aed,0 0 0 2px #fbbf24}
.coordination-doll .coord-body{display:block;width:38px;height:32px;
 border-radius:8px;margin:1px auto 0;line-height:32px;
 background:linear-gradient(135deg,#6d28d9,#2563eb);
 box-shadow:0 0 16px #8b5cf688}
.coordination-doll .coord-label{display:block;font-size:.62rem;
 margin-top:.1rem;color:#ede9fe;text-shadow:0 1px 2px #000}
.coordination-doll .coord-state-label{display:block;font-size:.56rem;
 font-weight:600;color:#fbbf24;white-space:normal;max-width:7.5rem;
 margin:0 auto}
.coordination-doll[data-coord-state="paused"]{filter:grayscale(.75) brightness(.7)}
.coordination-doll[data-coord-state="waiting"] .coord-body{
 box-shadow:0 0 18px #f59e0bcc}
.coordination-doll[data-coord-state="blocked"] .coord-body{
 background:linear-gradient(135deg,#991b1b,#7f1d1d)}
.coord-explain{background:var(--bg);border:1px solid #6d28d955;
 border-radius:8px;padding:.45rem .55rem;margin:0 0 .55rem;font-size:.8rem;
 color:var(--muted)}
.coord-explain p{margin:0 0 .2rem;color:var(--text)}
.coord-explain-list{margin:.2rem 0 0;padding-left:1rem}
.coord-explain-list li{margin:.15rem 0;overflow-wrap:anywhere}
.avatar .doll-role{position:absolute;left:50%;bottom:-1.2rem;
 transform:translateX(-50%);font-size:.58rem;line-height:1.1;
 background:#1e293bf0;border:1px solid #ffffff33;border-radius:999px;
 padding:.08rem .35rem;color:#e2e8f0;white-space:nowrap;max-width:6rem;
 overflow:hidden;text-overflow:ellipsis}
.seat-status .seat-role{font-size:.72rem;font-weight:700;border-radius:999px;
 padding:.07rem .4rem;background:#1e3a5f;color:#bfdbfe;white-space:nowrap}
.seat-dossiers{display:grid;gap:.4rem;margin-top:.55rem}
.seat-dossier{border:1px solid var(--line);border-radius:8px;
 background:var(--bg);padding:.35rem .5rem}
.seat-dossier summary{font-size:.82rem;font-weight:700;
 color:var(--accent-soft);cursor:pointer}
.seat-dossier .meta{margin:.3rem 0}
.dossier-items{list-style:none;margin:.4rem 0 0;padding:0;display:grid;
 gap:.3rem;max-height:14rem;overflow:auto}
.dossier-item{font-size:.76rem;color:var(--muted);border-top:1px dashed var(--line);
 padding-top:.25rem;overflow-wrap:anywhere}
.dossier-role{font-weight:700;color:var(--text)}
.scene-legend{list-style:none;display:flex;flex-wrap:wrap;gap:.4rem;
 margin:.65rem 0 0;padding:0;font-size:.76rem;color:var(--muted)}
.scene-legend li{display:inline-flex;align-items:center;gap:.3rem;
 background:var(--bg);border:1px solid var(--line);border-radius:999px;
 padding:.12rem .5rem}
.light-dot{width:.55rem;height:.55rem;border-radius:50%;display:inline-block;
 background:#64748b}
.scene-legend [data-lighting="on"] .light-dot{background:#4ade80}
.scene-legend [data-lighting="dim"] .light-dot{background:#94a3b8}
.scene-legend [data-lighting="warn"] .light-dot{background:#fbbf24}
.scene-legend [data-lighting="locked"] .light-dot{background:#f87171}
.scene-legend [data-lighting="off"] .light-dot{background:#334155}
.infra-zone p{margin:.25rem 0}
.build-slot{margin-top:.5rem;border:1px dashed var(--line-strong);
 border-radius:8px;padding:.5rem .6rem;background:var(--bg)}
.build-slot[data-lighting="locked"]{border-color:#b91c1c;color:var(--danger-text)}
.build-slot[data-lighting="off"]{opacity:.65}
.archive-zone p{margin:.25rem 0}
.building-panel{margin-bottom:.85rem}
.building-lobby{display:flex;flex-wrap:wrap;gap:.4rem;margin-bottom:.65rem}
.building-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr));
 gap:.7rem}
.building-room{display:flex;flex-direction:column;gap:.4rem;text-decoration:none;
 color:inherit;background:var(--bg-elev-2);border:1px solid var(--line);
 border-left:4px solid var(--project-color,var(--accent));
 border-radius:var(--radius-sm);padding:.75rem;min-width:0;
 transition:background .15s ease,border-color .15s ease,filter .25s ease}
.building-room:hover{background:var(--bg-hover);border-color:var(--line-strong)}
.building-room.lighting-off{filter:saturate(.3) brightness(.62)}
.building-room.lighting-warn{border-left-color:#fbbf24}
.building-room.lighting-locked{border-left-color:#ef4444}
.building-room-top{display:flex;gap:.55rem;align-items:center;min-width:0}
.building-room-name{font-weight:700;font-size:.95rem;overflow-wrap:anywhere}
.room-light{width:.6rem;height:.6rem;border-radius:50%;margin-left:auto;
 background:#94a3b8;flex:none}
[data-lighting="on"] > .building-room-top .room-light{background:#4ade80}
[data-lighting="dim"] > .building-room-top .room-light{background:#64748b}
[data-lighting="warn"] > .building-room-top .room-light{background:#fbbf24}
[data-lighting="locked"] > .building-room-top .room-light{background:#f87171}
[data-lighting="off"] > .building-room-top .room-light{background:#334155}
.building-room-meta{font-size:.8rem;color:var(--muted);overflow-wrap:anywhere}
.project-lower{margin-top:.85rem}
.project-lower .side-col{display:flex;flex-direction:column;gap:.85rem;min-width:0}
/* orçamento */
.daily-usage-bar{background:var(--bg-elev);border:1px solid var(--line);
 border-radius:var(--radius-sm);padding:.55rem .7rem;margin-bottom:.7rem}
.daily-usage-head{display:flex;flex-wrap:wrap;gap:.35rem .65rem;
 align-items:baseline;font-size:.8rem;color:var(--muted);margin-bottom:.35rem}
.daily-usage-head b{color:var(--text)}
.usage-track{height:.6rem;border-radius:999px;background:#0c1420;
 border:1px solid var(--line);overflow:hidden}
.usage-fill{display:block;height:100%;background:var(--accent);
 border-radius:inherit}
.daily-usage-bar.level-warn .usage-fill{background:#d97706}
.daily-usage-bar.level-over .usage-fill{background:var(--danger)}
.budget-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10.5rem),1fr));
 gap:.65rem .9rem;margin-bottom:.7rem}
.meter{min-width:0}
.meter-head{display:flex;justify-content:space-between;gap:.5rem;font-size:.8rem;
 color:var(--muted);margin-bottom:.25rem}
.meter-head b{color:var(--text);font-weight:700;font-variant-numeric:tabular-nums;
 text-align:right}
.meter-track{height:.55rem;border-radius:999px;background:#0c1420;
 border:1px solid var(--line);overflow:hidden}
.meter-fill{display:block;height:100%;background:var(--accent);border-radius:inherit}
.meter.warn .meter-fill{background:#d97706}
.meter.over .meter-fill{background:var(--danger)}
.budget-foot{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;
 margin:.55rem 0 .65rem}
.chip{display:inline-flex;align-items:center;gap:.25rem;background:var(--bg);
 border:1px solid var(--line);border-radius:999px;padding:.3rem .7rem;
 font-size:.82rem;color:var(--muted)}
.chip b{color:var(--text);font-weight:700;font-variant-numeric:tabular-nums}
.paused-note{background:var(--warn-bg);border:1px solid #d9770655;
 color:var(--warn-text);border-radius:var(--radius-sm);padding:.5rem .65rem;
 font-size:.85rem;margin:.4rem 0 .65rem}
.budget-actions{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
/* formulário */
.field{display:flex;flex-direction:column;gap:.3rem;margin:.5rem 0}
.field label{font-size:.82rem;color:var(--muted);font-weight:600}
select,input[type=text],input[type=search],input:not([type]){
 width:100%;background:#0c1420;color:var(--text);border:1px solid var(--line-strong);
 border-radius:10px;padding:.55rem .7rem;font:inherit;font-size:.9rem;
 min-height:2.5rem}
select option{background:#0c1420;color:var(--text)}
.hint{color:var(--muted);font-size:.8rem;margin:.1rem 0 0}
.form-actions{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.6rem}
/* PRs e cartões */
.card-list{display:flex;flex-direction:column;gap:.6rem;list-style:none;
 margin:0;padding:0}
.item-card{display:flex;flex-wrap:wrap;gap:.6rem .9rem;align-items:center;
 justify-content:space-between;background:var(--bg-elev-2);
 border:1px solid var(--line);border-radius:var(--radius-sm);
 padding:.7rem .8rem}
.item-main{min-width:0;flex:1 1 18rem}
.item-title{font-weight:600;font-size:.92rem;overflow-wrap:anywhere;display:flex;
 flex-wrap:wrap;gap:.35rem;align-items:baseline}
.item-title a{font-family:var(--mono);font-weight:700}
.item-meta{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;
 color:var(--muted);font-size:.82rem;margin-top:.25rem}
.item-actions{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center}
.ci{display:inline-flex;align-items:center;gap:.35rem;font-weight:600}
.ci .dot{width:.55rem;height:.55rem;border-radius:50%;background:#94a3b8}
.ci.green .dot{background:#4ade80}
.ci.red .dot{background:#f87171}
.ci.running .dot{background:#fbbf24}
/* tabelas */
details summary{cursor:pointer;font-weight:700;font-size:1.05rem}
.table-tools{display:flex;flex-wrap:wrap;gap:.55rem;align-items:flex-end;
 margin:.75rem 0 .5rem}
.table-tools .field{margin:0;flex:1 1 14rem;min-width:0}
.table-tools .field.state{flex:0 1 13rem}
.table-tools .filter-count{font-size:.8rem;color:var(--muted);
 white-space:nowrap;padding-bottom:.45rem;margin-left:auto}
.table-wrap{overflow-x:auto;border:1px solid var(--line);
 border-radius:var(--radius-sm);margin-top:.4rem;
 -webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;margin:0}
th,td{border-bottom:1px solid var(--line);padding:.5rem .55rem;text-align:left;
 font-size:.86rem;vertical-align:top;overflow-wrap:anywhere}
tbody tr:last-child td{border-bottom:0}
thead th{background:var(--bg-elev-2);color:var(--muted);font-weight:700;
 font-size:.78rem;text-transform:uppercase;letter-spacing:.02em;
 white-space:nowrap;position:sticky;top:0;z-index:1}
tbody tr:hover{background:#ffffff06}
.nowrap{white-space:nowrap}
.missions-table{min-width:56rem}
.results-table{min-width:36rem}
.motivo{min-width:14rem;max-width:26rem}
.reason-details{margin-top:.2rem}
.reason-details summary{font-size:.78rem;font-weight:600;
 color:var(--accent-soft)}
.reason-full{white-space:pre-wrap;margin-top:.25rem;color:var(--muted);
 font-size:.82rem}
.empty{color:var(--muted);margin:.4rem 0;font-size:.9rem}
/* drawer ao vivo */
#live-backdrop,#result-backdrop{position:fixed;inset:0;background:rgba(4,8,14,.66);z-index:60}
#live,#result-panel{position:fixed;top:0;right:0;bottom:0;width:min(36rem,100vw);z-index:70;
 display:flex;flex-direction:column;background:#0d1622;
 border-left:1px solid var(--line-strong);box-shadow:-14px 0 40px #0008;
 padding:1rem}
.live-head{display:flex;gap:.75rem;align-items:flex-start;
 justify-content:space-between;padding-bottom:.65rem;
 border-bottom:1px solid var(--line)}
.live-head h2{margin:0;font-size:1rem;overflow-wrap:anywhere}
.live-sub{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;
 margin:.35rem 0 0}
.live-conn{font-size:.76rem;color:var(--muted);display:inline-flex;
 align-items:center;gap:.3rem}
.live-conn .dot{width:.5rem;height:.5rem;border-radius:50%;
 background:#4ade80;display:inline-block}
.live-conn.offline{color:var(--danger-text)}
.live-conn.offline .dot{background:#f87171}
#live-stats{display:flex;flex-wrap:wrap;gap:.35rem;margin-top:.45rem}
#live-stats .chip{font-size:.76rem;padding:.2rem .55rem;background:var(--bg-elev);
 border:1px solid var(--line);border-radius:999px}
#live-stats .chip-label{color:var(--muted)}
#live-body{min-height:0;flex:1;overflow:auto;display:flex;flex-direction:column;
 gap:.6rem;padding:.75rem .15rem .5rem;font-size:.9rem;line-height:1.55}
.live-msg{background:var(--bg-elev);border:1px solid var(--line);
 border-radius:10px;padding:.6rem .7rem;white-space:pre-wrap;
 overflow-wrap:anywhere}
.live-msg[data-type=text]{background:#122033;border-color:#2a4a6b}
.live-msg code{font-family:var(--mono);font-size:.85em;background:#0b1420;border:1px solid var(--line);border-radius:4px;padding:.05rem .25rem}
.live-msg strong{color:#fff}
.live-empty,.live-error{color:var(--muted);background:var(--bg-elev);
 border:1px dashed var(--line-strong);border-radius:10px;padding:1rem;
 text-align:center}
.live-error{color:var(--danger-text);border-color:#e5534b66}
.thinking,.tool-card{background:var(--bg-elev-2);border:1px solid var(--line);
 border-radius:10px;font-size:.84rem}
.thinking summary,.tool-card summary{padding:.5rem .65rem;cursor:pointer;
 font-weight:600;color:var(--muted);font-size:.84rem}
.thinking-text{padding:0 .65rem .6rem;white-space:pre-wrap;font-style:italic;
 color:var(--muted);max-height:18rem;overflow:auto}
.tool-card summary{display:flex;justify-content:space-between;gap:.5rem;
 align-items:center}
.tool-status{font-size:.75rem;font-weight:700;color:var(--success-text)}
.tool-status.failed{color:var(--danger-text)}
.tool-status.running{color:var(--warn-text)}
.tool-card pre{margin:0;padding:0 .65rem .65rem;white-space:pre-wrap;
 overflow-wrap:anywhere;font-size:.78rem;color:var(--muted);
 max-height:16rem;overflow:auto}
.result-body{min-height:0;flex:1;overflow:auto;padding:.75rem .15rem .5rem}
.result-body .live-msg{min-height:3rem}
.result-summary{background:var(--bg-elev);border:1px solid var(--line-strong);
 border-radius:var(--radius-sm);padding:.7rem .75rem;margin-bottom:.65rem}
.result-summary-title{margin:0 0 .35rem;font-size:.86rem;color:var(--text)}
.result-summary-head{display:flex;flex-wrap:wrap;gap:.45rem .7rem;
 align-items:center;margin-bottom:.45rem}
.result-summary-decision{font-size:.84rem;color:var(--muted)}
.result-summary-grid{display:grid;gap:.25rem;font-size:.82rem;color:var(--muted)}
.result-summary-grid p{margin:.1rem 0;overflow-wrap:anywhere}
.result-summary-grid b{color:var(--text)}
.result-summary code{font-family:var(--mono);font-size:.78rem;
 background:#0b1420;border:1px solid var(--line);border-radius:4px;
 padding:.05rem .25rem}
.result-diff{margin-top:.5rem}
.result-diff summary{font-size:.8rem;font-weight:700;color:var(--accent-soft);
 cursor:pointer}
.result-diff-pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.76rem;
 background:var(--bg);border:1px solid var(--line);border-radius:8px;
 padding:.45rem .55rem;max-height:14rem;overflow:auto;margin:.35rem 0 0}
.row-actions{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center}
#live-down{position:absolute;right:1.1rem;bottom:1.1rem;min-height:2.5rem;
 border-radius:999px;box-shadow:0 4px 16px #000a;z-index:2}
/* toast e diálogo */
#toast{position:fixed;top:1rem;left:50%;transform:translateX(-50%);
 max-width:min(92vw,34rem);background:var(--success);color:#fff;
 padding:.7rem 1rem;border-radius:12px;font-weight:600;z-index:200;
 box-shadow:0 8px 24px #000a;display:flex;gap:.75rem;align-items:center}
#toast.erro{background:#991b1b}
#toast button{background:transparent;border:0;color:#fff;font-size:1rem;
 padding:.15rem .35rem;min-height:0;width:2rem;height:2rem;border-radius:50%}
#toast button:hover{background:#ffffff22}
dialog#confirm-dialog{border:1px solid var(--line-strong);
 border-radius:var(--radius);background:var(--bg-elev);color:var(--text);
 padding:0;max-width:min(92vw,30rem);width:100%;
 box-shadow:0 20px 60px #000c}
dialog#confirm-dialog::backdrop{background:rgba(4,8,14,.7)}
.dialog-card{padding:1.1rem}
.dialog-card h2{font-size:1.05rem;margin:0 0 .5rem}
.dialog-card p{margin:0 0 .9rem;color:var(--muted);font-size:.92rem;
 line-height:1.5;white-space:pre-wrap;overflow-wrap:anywhere}
.dialog-actions{display:flex;flex-wrap:wrap;gap:.5rem;justify-content:flex-end}
@media(min-width:960px){.grid{grid-template-columns:minmax(0,1.15fr) minmax(0,1fr)}}
@media(max-width:640px){
 body{padding:.75rem}
 button,.btn{min-height:2.75rem}
 .btn-sm{min-height:2.75rem}
 .header-actions{width:100%;justify-content:space-between}
 .panel,.attention{padding:.75rem}
 .item-card{align-items:stretch}
 .item-actions{width:100%}
 .item-actions form{flex:1 1 auto}
 .item-actions .btn{width:100%}
 .table-tools .field.state{flex:1 1 100%}
 .table-tools .filter-count{margin-left:0;padding-bottom:0}
}
@media(max-width:560px){
 .avatar{transform:translate(-50%,-100%) scale(.84);transform-origin:50% 100%}
 .bubble{font-size:.58rem;max-width:8rem;padding:.18rem .4rem}
 .tag{padding:.2rem .45rem}
}
@media(pointer:coarse){
 button,.btn,input,select{min-height:2.75rem}
 .btn-sm{min-height:2.75rem}
 .btn-icon{width:2.75rem;height:2.75rem}
 .link-btn{min-height:1.5rem}
}
.badge.manual{background:#7c3aed}
.badge.warn{background:var(--warn)}
.badge.info{background:#1d4ed8;color:#eff6ff}
.badge.danger{background:#991b1b;color:#fff}
.pill.info{background:#1d4ed8;color:#eff6ff}
.decision-pills{display:inline-flex;flex-wrap:wrap;gap:.35rem;align-items:center}
.decision-card.severity-info{border-color:#3b82f655;background:var(--bg-elev-2)}
.decision-card.severity-danger{border-color:#b91c1c88}
.mentor-panel{background:var(--bg);border:1px solid #1d4ed855;
 border-radius:var(--radius-sm);padding:.6rem .7rem;margin:0 0 .6rem}
.mentor-head{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;
 justify-content:space-between;margin-bottom:.35rem}
.mentor-head h4{font-size:.88rem;margin:0}
.mentor-status{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center;
 margin:.35rem 0}
.mentor-status .meta{margin:0;font-size:.78rem}
.mentor-blocked,.mentor-pending,.mentor-error{border-radius:8px;
 padding:.4rem .55rem;margin:.4rem 0;font-size:.82rem}
.mentor-pending{background:#1e3a8a33;border:1px solid #1d4ed866;
 color:var(--text)}
.mentor-blocked{background:var(--warn-bg);border:1px solid #d9770655;
 color:var(--warn-text)}
.mentor-error{background:#3a1d1c;border:1px solid var(--danger);
 color:var(--danger-text)}
.mentor-history{list-style:none;margin:.45rem 0;padding:0;display:grid;
 gap:.45rem;max-height:18rem;overflow:auto}
.mentor-entry{background:var(--bg-elev-2);border:1px solid var(--line);
 border-radius:8px;padding:.45rem .55rem;min-width:0}
.mentor-question,.mentor-answer{margin:.15rem 0;font-size:.83rem;
 white-space:pre-wrap;overflow-wrap:anywhere}
.mentor-question{color:var(--muted)}
.mentor-answer{color:var(--text)}
.mentor-form{margin:.45rem 0}
.mentor-form textarea,.mentor-form select,.mentor-form input[type="text"]{
 width:100%;background:#0c1420;color:var(--text);
 border:1px solid var(--line-strong);border-radius:10px;
 padding:.55rem .7rem;font:inherit;font-size:.88rem}
.mentor-form textarea{min-height:3.5rem;resize:vertical}
.mentor-bridge{margin-top:.6rem;border-top:1px dashed var(--line);
 padding-top:.5rem}
.mentor-bridge h5{font-size:.82rem;margin:0 0 .25rem;color:var(--text)}
.mentor-form .card-actions,.mentor-clear-form{display:inline-flex;
 flex-wrap:wrap;gap:.4rem;align-items:center;margin-top:.35rem}
.mentor-facts{margin-top:.45rem;border-top:1px dashed var(--line);
 padding-top:.4rem;font-size:.82rem;color:var(--muted)}
.mentor-facts summary{font-size:.8rem;font-weight:700;
 color:var(--accent-soft);cursor:pointer}
.mentor-facts p{margin:.25rem 0;overflow-wrap:anywhere}
.mentor-block{background:var(--bg-elev-2);border:1px solid var(--line);
 border-radius:8px;padding:.45rem .55rem;min-width:0;margin:.3rem 0}
.mentor-block h5{font-size:.72rem;text-transform:uppercase;
 letter-spacing:.04em;color:var(--muted);margin:0 0 .22rem}
.mentor-block p{font-size:.82rem;margin:0;color:var(--text);
 overflow-wrap:anywhere}
.mentor-options{margin:.25rem 0 0;padding-left:1.1rem;font-size:.81rem;
 color:var(--muted)}
.mentor-options li{margin:.2rem 0;overflow-wrap:anywhere}
.question-card .question-field{margin:.4rem 0}
.question-card .question-options{border:1px solid var(--line);
 border-radius:8px;padding:.35rem .5rem;margin:.25rem 0}
.question-option{display:flex;align-items:center;gap:.45rem;
 padding:.25rem 0;font-size:.88rem;cursor:pointer}
.question-option input{width:1.15rem;height:1.15rem;flex:none}
.question-card form+form{margin-top:.35rem}
.model-control{margin-top:.45rem;border-top:1px dashed var(--line);
 padding-top:.45rem}
.model-control .model-form{margin:0}
.model-control .field{margin:.3rem 0}
.model-control .paid-fields{background:var(--warn-bg,#3a2a12);
 border:1px solid #d9770655;border-radius:8px;padding:.35rem .45rem}
.model-control .paid-fields[hidden]{display:none}
.model-control .card-actions{margin-top:.35rem}
.queue-panel{margin-top:.85rem}
dialog#model-dialog{border:1px solid var(--line-strong);
 border-radius:var(--radius);background:var(--bg-elev);color:var(--text);
 padding:0;max-width:min(94vw,38rem);width:100%;
 box-shadow:0 20px 60px #000c}
dialog#model-dialog::backdrop{background:rgba(4,8,14,.7)}
.model-dialog-card{max-height:min(86vh,46rem);overflow:auto}
.model-dialog-card h3{font-size:.94rem;margin:.65rem 0 .35rem}
.model-dialog-section{border-top:1px dashed var(--line);padding-top:.45rem;
 margin-top:.55rem}
.model-dialog-agent[hidden]{display:none}
.model-dialog-running{margin:.35rem 0}
.model-dialog-running p{margin:.2rem 0}
@media(max-width:720px){
 .project-room .room-zones{grid-template-columns:1fr;
  grid-template-areas:"stations" "decisions" "infra" "archive"}
 .building-grid{grid-template-columns:1fr}
 .project-lower.grid{grid-template-columns:1fr}
}
@media(prefers-contrast:more){
 :root{--muted:#e2e8f0;--line:#ffffff4d;--line-strong:#ffffff80}
 .badge,.pill{border:1px solid #ffffff66}
 .panel,.attention,.attention-block,.attention-card,.room-zone,
 .building-room,.daily-usage-bar,.seat-timeline{border-color:var(--line-strong)}
 .dialog-card p,.hint,.meta{color:var(--muted)}
}
@media(prefers-reduced-motion:reduce){
 *,*::before,*::after{animation-duration:.001ms!important;
  animation-iteration-count:1!important;transition-duration:.001ms!important;
  scroll-behavior:auto!important}
 .avatar,.room-zone,.building-room,.daily-usage-bar,.usage-fill{animation:none!important;
  transition:none!important}
}

/* Corte E1: composição responsiva, HUD único, drawer do assento e backlog */
html,body{max-width:100%;overflow-x:hidden}
.project-hud{display:flex;align-items:center;gap:.65rem;flex-wrap:nowrap;
 background:var(--bg-elev);border:1px solid var(--line);
 border-radius:var(--radius-sm);padding:.32rem .6rem;margin:0 0 .45rem;
 min-height:2.65rem;min-width:0;box-shadow:var(--shadow)}
.project-hud .attention-strip{flex:1 1 auto;min-width:0;margin:0;
 padding:0;border:0;background:transparent;box-shadow:none;
 display:flex;align-items:center;gap:.45rem;overflow:hidden}
.project-hud .attention-strip-head{display:flex;flex-wrap:nowrap;gap:.4rem;
 align-items:center;margin:0;min-width:0;flex:none}
/* .project-hud .attention-strip-label usa .sr-only global */
.hud-attention-btn{display:inline-flex;align-items:center;gap:.35rem;
 min-height:2.75rem;padding:.3rem .7rem;border-radius:999px;
 border:1px solid var(--line);background:var(--bg);color:var(--muted);
 font:inherit;font-size:clamp(.75rem,.35vw + .68rem,.82rem);font-weight:700;
 white-space:nowrap}
.hud-attention-btn:hover{background:var(--bg-hover);color:var(--text)}
.hud-attention-btn .hud-attention-number{font-size:clamp(.8rem,.35vw + .72rem,.9rem);
 color:var(--text);font-variant-numeric:tabular-nums}
.hud-attention-btn.calm{color:var(--muted);border-color:var(--line);
 background:transparent;font-weight:600}
.hud-attention-btn.warn{background:var(--warn-bg);border-color:#d97706;
 color:var(--warn-text)}
.hud-attention-btn.warn .hud-attention-number{color:var(--warn-text)}
.hud-paused{display:inline-flex;align-items:center;border-radius:999px;
 padding:.15rem .5rem;font-size:clamp(.75rem,.35vw + .68rem,.78rem);
 font-weight:800}
.hud-attention-items{display:flex;gap:.35rem;list-style:none;margin:0;
 padding:0;overflow-x:auto;min-width:0;flex:1 1 auto}
.hud-attention-items .attention-strip-item{flex:0 0 auto;
 max-width:min(34vw,20rem)}
.hud-attention-items .attention-strip-open{min-height:2rem}
.project-hud .hud-usage{flex:0 1 27rem;min-width:11rem;margin-left:auto;
 overflow:hidden}
.project-hud .daily-usage-bar{display:flex;align-items:center;gap:.45rem;
 margin:0;padding:0;border:0;background:transparent;box-shadow:none;
 min-width:0}
.project-hud .daily-usage-head{display:flex;flex-direction:column;
 gap:0;min-width:0;margin:0;font-size:clamp(.75rem,.35vw + .67rem,.78rem);
 line-height:1.15;color:var(--muted);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
.project-hud .daily-usage-head b{font-size:clamp(.75rem,.35vw + .68rem,.8rem);
 color:var(--text)}
.project-hud .daily-usage-head span{overflow:hidden;text-overflow:ellipsis}
.project-hud .usage-track{flex:1 1 6rem;height:.32rem;min-width:3rem;
 margin:0;border-radius:999px}
.project-room[data-office-first="1"]{min-height:calc(100vh - 14.5rem);
 display:flex;flex-direction:column;gap:.35rem;padding:.75rem .9rem}
.project-room[data-office-first="1"] .section-head{margin:0}
.project-room[data-office-first="1"] .zone-drawer-nav{margin:0 0 .1rem}
.project-room[data-office-first="1"] .room-zones{display:flex;
 flex-direction:column;gap:.55rem;flex:1 1 auto;min-height:0;
 align-items:stretch}
.project-room[data-office-first="1"] .room-zone[data-area="stations"]{
 flex:1 1 auto;display:flex;flex-direction:column;min-height:0;
 padding:.55rem .65rem}
.room-frame{display:flex;flex-direction:column;gap:.45rem;flex:1 1 auto;
 min-height:0}
.room-frame-band{display:flex;flex-wrap:wrap;gap:.45rem;align-items:center;
 justify-content:space-between;min-width:0}
.room-tags{display:flex;flex-wrap:wrap;gap:.3rem;align-items:center;
 min-width:0}
.room-tags .tag{position:static;background:var(--bg);
 border:1px solid var(--line);border-radius:999px;padding:.16rem .5rem;
 color:var(--muted);font-size:clamp(.75rem,.3vw + .69rem,.78rem);
 line-height:1.2;white-space:nowrap;max-width:min(100%,18rem);
 overflow:hidden;text-overflow:ellipsis}
.room-frame-band .tasks-tv{position:static;width:min(100%,22rem);
 flex:0 1 22rem;margin-left:auto;z-index:auto}
.room-frame-band .tasks-tv .tv-head{font-size:clamp(.75rem,.3vw + .69rem,.78rem)}
.room-frame-band .tasks-tv .tv-frame{padding:.3rem .4rem}
.room-frame-band .tasks-tv .tv-feed{max-height:3.4rem;font-size:clamp(.75rem,.3vw + .69rem,.78rem);
 display:flex;flex-wrap:wrap;gap:.25rem .65rem}
.room-frame-band .tasks-tv .tv-foot{font-size:clamp(.75rem,.3vw + .69rem,.76rem);
 margin-top:.18rem;padding-top:.15rem}
.project-room[data-office-first="1"] .station-floor{aspect-ratio:auto;
 height:clamp(280px, calc(100vh - 32rem), 568px);min-height:280px;
 width:100%;border-radius:12px;background:#243447}
.project-room[data-office-first="1"] .station-floor .room-svg{
 width:100%;height:100%;display:block}
.scene-legend{font-size:clamp(.75rem,.3vw + .66rem,.76rem);opacity:.78;
 margin:.3rem 0 0;gap:.3rem}
.scene-legend li{padding:.06rem .38rem;background:transparent;border-color:transparent}
.coordination-doll{width:auto;min-width:5.5rem;max-width:9rem}
.coordination-doll .coord-plate{display:flex;flex-direction:column;
 align-items:center;gap:.02rem;margin-top:.14rem;padding:.14rem .38rem;
 background:#111827f2;border:1px solid #fbbf2499;border-radius:7px;
 box-shadow:0 2px 8px #0008;max-width:8.6rem}
.coordination-doll .coord-plate .coord-label{display:block;
 font-size:clamp(.75rem,.4vw + .68rem,.8rem);line-height:1.15;margin:0;
 color:#fff7ed;text-shadow:none;white-space:nowrap}
.coordination-doll .coord-plate .coord-state-label{display:block;
 font-size:clamp(.75rem,.4vw + .68rem,.78rem);line-height:1.15;margin:0;
 max-width:none;color:#fde68a;text-shadow:none;white-space:normal}
.avatar .doll-role{font-size:clamp(.75rem,.4vw + .66rem,.78rem);
 bottom:-1.35rem}
.zone-drawer{width:min(420px,90vw)}
.seat-drawer .seat-switcher{display:flex;flex-wrap:wrap;gap:.35rem;
 margin:0 0 .6rem;padding:0}
.seat-drawer .seat-switcher li{display:block;margin:0}
.seat-row-btn{display:inline-flex;flex-wrap:wrap;align-items:center;
 justify-content:flex-start;gap:.35rem;width:100%;min-height:2rem;
 padding:.28rem .55rem;border-radius:999px;border:1px solid var(--line);
 background:var(--bg);color:var(--muted);font:inherit;font-size:.78rem;
 font-weight:600;text-align:left;white-space:normal}
.seat-row-btn:hover{background:var(--bg-hover);color:var(--text)}
.seat-row-btn[aria-pressed="true"]{border-color:var(--accent);
 background:#1b2d42;color:#fff}
.seat-detail[hidden]{display:none}
.seat-detail-title{font-size:clamp(.86rem,.4vw + .76rem,.96rem);
 margin:.1rem 0 .45rem;color:var(--text)}
.seat-detail-actions{display:flex;flex-wrap:wrap;gap:.4rem;margin:0 0 .55rem}
.infra-config{margin-top:.7rem;border-top:1px dashed var(--line);
 padding-top:.55rem}
.infra-config h4{font-size:clamp(.74rem,.3vw + .68rem,.8rem);
 text-transform:uppercase;letter-spacing:.05em;color:var(--muted);
 margin:0 0 .35rem}
.infra-config .config-badges{display:flex;flex-wrap:wrap;gap:.35rem}
.mobile-room-toggle{display:none}
.seat-mobile-list{display:none;list-style:none;margin:0 0 .55rem;
 padding:0;gap:.55rem}
.seat-mobile-card{display:flex;gap:.65rem;align-items:flex-start;
 background:var(--bg-elev-2);border:1px solid var(--line);
 border-radius:var(--radius-sm);padding:.65rem;min-width:0}
.seat-mobile-doll{position:relative;display:flex;flex-direction:column;
 align-items:center;width:3rem;flex:none;padding-top:.1rem}
.sm-head{display:block;width:1.7rem;height:1.7rem;border-radius:8px;
 background:#4a3220;position:relative}
.sm-face{position:absolute;left:.18rem;right:.18rem;top:.4rem;bottom:.12rem;
 background:#f2c79b;border-radius:5px}
.sm-body{display:flex;align-items:center;justify-content:center;
 width:2.1rem;height:2rem;margin-top:.1rem;border-radius:6px;
 background:#5b7fa6;color:#fff;font-weight:800;font-size:.85rem}
.sm-prop{position:absolute;right:-.1rem;top:-.1rem;font-size:.8rem;
 filter:drop-shadow(0 1px 2px #000)}
.seat-mobile-main{min-width:0;flex:1;display:flex;flex-direction:column;gap:.22rem}
.seat-mobile-title{font-size:clamp(.875rem,.4vw + .78rem,1rem);margin:0;
 overflow-wrap:anywhere}
.seat-mobile-meta{font-size:clamp(.75rem,.35vw + .68rem,.82rem);margin:0;
 color:var(--muted);overflow-wrap:anywhere;display:flex;flex-wrap:wrap;
 gap:.3rem;align-items:center}
.seat-mobile-actions{display:flex;flex-wrap:wrap;gap:.4rem;margin-top:.2rem}
.meta,.hint,.sub,.seat-meta,.seat-activity,.task-card .meta,.result-summary-grid{
 font-size:clamp(.75rem,.35vw + .68rem,.84rem)}
.badge,.pill{font-size:clamp(.75rem,.35vw + .67rem,.78rem)}
#tasks-board-region:empty,#attention-region:empty,#prs-region:empty{
 display:none}
@media(max-width:1199px) and (min-width:720px){
 .project-room[data-office-first="1"]{min-height:60vh;padding:.6rem .65rem}
 .project-room[data-office-first="1"] .station-floor{height:clamp(240px,42vh,440px);
 min-height:240px}
 .zone-drawer-nav .btn{min-height:2.25rem;padding:.25rem .55rem;
  font-size:clamp(.75rem,.4vw + .66rem,.82rem)}
 .room-frame-band{gap:.3rem}
 .room-frame-band .tasks-tv .tv-frame{padding:.2rem .35rem}
 .room-frame-band .tasks-tv .tv-feed{max-height:2.4rem}
 .room-frame-band .tasks-tv .tv-foot{margin-top:.12rem;padding-top:.1rem}
 .project-hud{flex-wrap:wrap;row-gap:.3rem;padding:.32rem .55rem}
 .project-hud .attention-strip{flex:1 1 100%;min-width:0}
 .project-hud .hud-usage{flex:1 1 100%;margin-left:0;min-width:0}
 .project-hud .daily-usage-head{font-size:clamp(.75rem,.4vw + .67rem,.8rem)}
 .room-frame-band .tasks-tv{flex-basis:18rem;width:min(100%,18rem)}
 .zone-drawer{width:min(420px,90vw)}
}
@media(max-width:720px){
 body{padding:.5rem}
 .project-room[data-office-first="1"]{min-height:auto;padding:.6rem .55rem}
 .mobile-room-toggle{display:inline-flex;align-items:center;justify-content:center;
  min-height:2.75rem;margin:.15rem 0;width:100%}
 .seat-mobile-list{display:grid}
 .room-frame-band{flex-direction:column;align-items:stretch}
 .room-tags{gap:.25rem}
 .room-tags .tag{max-width:100%;white-space:normal}
 .room-frame-band .tasks-tv{width:100%;flex:1 1 100%;margin-left:0}
 .room-frame-band .tasks-tv .tv-feed{max-height:none;display:grid;
  grid-template-columns:1fr;gap:.25rem}
 .room-frame-band .tasks-tv .tv-foot,.room-frame-band .tasks-tv .tv-task-row,
 .room-frame-band .tasks-tv .tv-head{font-size:clamp(.75rem,.4vw + .7rem,.82rem)}
 .project-hud{flex-wrap:wrap;row-gap:.3rem;padding:.3rem .45rem}
 .project-hud .attention-strip{flex:1 1 100%;min-width:0}
 .project-hud .hud-usage{flex:1 1 100%;margin-left:0;min-width:0}
 .project-hud .daily-usage-head{font-size:clamp(.75rem,.4vw + .68rem,.8rem)}
 .zone-drawer{width:100vw;max-width:100vw;top:auto;left:0;right:0;bottom:0;
  max-height:85vh;border-radius:16px 16px 0 0;border-left:0;
  border-top:1px solid var(--line-strong);padding:.85rem .85rem
  calc(.85rem + env(safe-area-inset-bottom));overflow:auto}
 .zone-drawer-close,.btn-icon{width:2.75rem;height:2.75rem;min-height:2.75rem}
 .tasks-board-grid{display:flex;flex-direction:column}
 .task-card{padding:.55rem .6rem}
 .seat-row-btn{min-height:2.75rem}
 .seat-detail-actions .btn,.seat-mobile-actions .btn,.zone-drawer-nav .btn{
  min-height:2.75rem}
 .project-lower.grid{grid-template-columns:1fr}
 .app-main{padding:0 .55rem 5.25rem}
 .header-building{display:none}
 .page-header{gap:.25rem .5rem;margin-bottom:.45rem;align-items:flex-start}
 .page-header .eyebrow{display:block;font-size:.75rem;margin-bottom:.1rem}
 .page-header .sub{display:block;font-size:.8125rem;margin-top:.1rem}
 .page-header h1{font-size:1.1rem}
 .project-room[data-office-first="1"] .section-head .pill{font-size:.75rem}
}
"""


PAGE_JS = r"""
(() => {
  'use strict';
  const REFRESH_MS = 8000;
  const LIVE_MS = 1000;
  const REGIONS = ['config', 'scene', 'attention', 'budget', 'prs',
                   'missions', 'results', 'building'];
  const LIGHTING = ['on', 'dim', 'warn', 'locked', 'off'];
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  let modelCatalog = null;
  let modelCatalogRetry = null;
  function projectQuery() {
    const pid = document.body.dataset.project || '';
    return pid ? '?project=' + encodeURIComponent(pid) : '';
  }
  function syncPaidFields(scope) {
    const paidRefs = new Set(((modelCatalog && modelCatalog.paid) || []).map(item => item.ref));
    $$('[data-model-control]', scope || document).forEach(control => {
      const select = $('[data-model-picker]', control);
      const fields = $('[data-paid-fields]', control);
      if (select && fields && modelCatalog) fields.hidden = !paidRefs.has(select.value);
    });
  }
  function fillModelPickers(payload) {
    const free = (payload && payload.free) || [];
    const paid = (payload && payload.paid) || [];
    $$('select[data-model-picker]').forEach(select => {
      if (select.dataset.modelPopulated === '1') return;
      const current = select.dataset.current || '';
      select.innerHTML = '';
      const auto = document.createElement('option');
      auto.value = '';
      auto.textContent = 'Automático (padrão / rotação)';
      select.appendChild(auto);
      function addGroup(label, items) {
        if (!items || !items.length) return;
        const group = document.createElement('optgroup');
        group.label = label;
        items.forEach(item => {
          const option = document.createElement('option');
          option.value = item.ref;
          option.textContent = item.ref + (item.context_window_tokens ? ' · ' + Math.round(item.context_window_tokens / 1000) + 'k' : '');
          group.appendChild(option);
        });
        select.appendChild(group);
      }
      addGroup('Gratuitos (pool)', free);
      addGroup('Pagos (franquia Go · D-014)', paid);
      if (current && !Array.from(select.options).some(o => o.value === current)) {
        const option = document.createElement('option');
        option.value = current;
        option.textContent = current + ' (atual)';
        select.appendChild(option);
      }
      select.value = current;
      select.dataset.modelPopulated = '1';
    });
    fillDefaultPickers(payload);
    syncPaidFields(document);
  }
  function fillDefaultPickers(payload) {
    const free = ((payload && payload.free) || []).filter(item => item && item.ref && !String(item.ref).startsWith('opencode-go/'));
    $$('select[data-default-picker]').forEach(select => {
      if (select.dataset.defaultPopulated === '1') return;
      const current = select.dataset.current || '';
      select.innerHTML = '';
      const auto = document.createElement('option');
      auto.value = '';
      auto.textContent = 'Automático (rotação)';
      select.appendChild(auto);
      if (free.length) {
        const group = document.createElement('optgroup');
        group.label = 'Gratuitos (pool)';
        free.forEach(item => {
          const option = document.createElement('option');
          option.value = item.ref;
          option.textContent = item.ref + (item.context_window_tokens ? ' · ' + Math.round(item.context_window_tokens / 1000) + 'k' : '');
          group.appendChild(option);
        });
        select.appendChild(group);
      }
      if (current && !Array.from(select.options).some(o => o.value === current)) {
        const option = document.createElement('option');
        option.value = current;
        option.textContent = current + ' (atual)';
        select.appendChild(option);
      }
      select.value = current;
      select.dataset.defaultPopulated = '1';
    });
  }
  const modelDialogState = {seat: '', opener: null, missionId: ''};
  function openModelDialog(seat, opener) {
    const dialog = $('#model-dialog');
    if (!dialog) return;
    modelDialogState.seat = seat || '';
    modelDialogState.opener = opener || document.activeElement;
    modelDialogState.missionId = (opener && opener.dataset) ? (opener.dataset.mission || '') : '';
    const title = $('#model-dialog-title', dialog);
    if (title) title.textContent = seat ? ('Modelo do assento ' + seat) : 'Modelo do assento';
    $$('[data-model-seat]', dialog).forEach(section => {
      section.hidden = section.dataset.modelSeat !== seat;
    });
    const liveButton = $('#model-dialog-live', dialog);
    if (liveButton) liveButton.hidden = !modelDialogState.missionId;
    const defaultPicker = $('[data-default-picker]', dialog);
    if (defaultPicker && dialog.dataset.defaultModel) defaultPicker.value = dialog.dataset.defaultModel;
    syncPaidFields(dialog);
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
    if (!modelCatalog) loadModelCatalog();
    const closeButton = $('#model-dialog-close', dialog);
    if (closeButton) closeButton.focus();
  }
  function closeModelDialog() {
    const dialog = $('#model-dialog');
    if (!dialog) return;
    if (dialog.open && typeof dialog.close === 'function') dialog.close();
    else dialog.removeAttribute('open');
    const opener = modelDialogState.opener;
    modelDialogState.opener = null;
    modelDialogState.missionId = '';
    modelDialogState.seat = '';
    if (opener && document.body.contains(opener) && typeof opener.focus === 'function') opener.focus();
  }
  async function loadModelCatalog() {
    if (!document.querySelector('select[data-model-picker], select[data-default-picker]')) return;
    try {
      const response = await fetch('/api/model' + projectQuery(), {cache: 'no-store'});
      if (!response.ok) return;
      const payload = await response.json();
      if (payload && payload.loading) {
        clearTimeout(modelCatalogRetry);
        modelCatalogRetry = setTimeout(loadModelCatalog, 1200);
        return;
      }
      modelCatalog = payload;
      fillModelPickers(payload);
    } catch (_) {}
  }

  let toastTimer = null;
  function showToast(message, kind) {
    const toast = $('#toast');
    if (!toast) return;
    toast.className = kind === 'erro' ? 'erro' : '';
    toast.replaceChildren();
    const icon = document.createElement('span');
    icon.setAttribute('aria-hidden', 'true');
    icon.textContent = kind === 'erro' ? '⚠️' : '✅';
    const text = document.createElement('span');
    text.textContent = message;
    const close = document.createElement('button');
    close.type = 'button';
    close.setAttribute('aria-label', 'Fechar aviso');
    close.textContent = '✕';
    close.addEventListener('click', () => { toast.hidden = true; });
    toast.append(icon, text, close);
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, kind === 'erro' ? 10000 : 6000);
  }

  function setConn(ok, when) {
    const status = $('#conn-status');
    const label = $('#conn-label');
    const time = $('#last-updated');
    if (!status) return;
    status.classList.toggle('offline', !ok);
    if (label) label.textContent = ok ? 'Ao vivo' : 'Sem conexão';
    if (time) time.textContent = ok && when ? '· ' + when.toLocaleTimeString('pt-BR', {hour12: false}) : '';
    if (ok) {
      try { localStorage.setItem('bt-panel-last-sync', String(Date.now())); } catch (_) {}
    }
  }

  document.addEventListener('toggle', event => {
    const details = event.target;
    if (!details || !details.matches || !details.matches('details[data-persist-key]')) return;
    try { sessionStorage.setItem('det:' + details.dataset.persistKey, details.open ? '1' : '0'); } catch (_) {}
  }, true);
  function restoreDetails(scope = document) {
    $$('details[data-persist-key]', scope).forEach(details => {
      try {
        if (sessionStorage.getItem('det:' + details.dataset.persistKey) === '1') details.open = true;
      } catch (_) {}
    });
  }

  function askConfirm(message, kind) {
    return new Promise(resolve => {
      const dialog = $('#confirm-dialog');
      if (!dialog || typeof dialog.showModal !== 'function') {
        resolve(window.confirm(message));
        return;
      }
      const opener = document.activeElement;
      const text = $('#confirm-text', dialog);
      const ok = $('#confirm-ok', dialog);
      text.textContent = message;
      ok.className = 'btn ' + (kind === 'danger' ? 'btn-danger' : '');
      ok.textContent = kind === 'danger' ? 'Confirmar mesmo assim' : 'Confirmar';
      dialog.returnValue = '';
      const onClose = () => {
        dialog.removeEventListener('close', onClose);
        const confirmed = dialog.returnValue === 'confirm';
        if (opener && document.body.contains(opener) && typeof opener.focus === 'function') opener.focus();
        resolve(confirmed);
      };
      dialog.addEventListener('close', onClose);
      dialog.showModal();
      const cancel = dialog.querySelector('button[value="cancel"]');
      (cancel || ok).focus();
    });
  }

  document.addEventListener('submit', async event => {
    const form = event.target && event.target.closest ? event.target.closest('form[method="post"]') : null;
    if (!form) return;
    event.preventDefault();
    if (form.dataset.submitting === '1') return;
    let message = form.dataset.confirm || '';
    if (form.id === 'start-form') {
      const select = form.querySelector('select[name="item"]');
      const input = form.querySelector('input[name="item"]');
      let label = '';
      if (select && select.selectedOptions && select.selectedOptions[0]) label = select.selectedOptions[0].textContent.trim();
      else if (input) label = input.value.trim();
      message = 'Iniciar uma missão para: ' + (label || 'item selecionado') + '?';
    }
    if (form.getAttribute('action') === '/set-mission-model') {
      const picker = form.querySelector('[data-model-picker]');
      if (picker) {
        const missionField = form.querySelector('input[name="mission_id"]');
        const mid = missionField ? missionField.value : '';
        const chosen = picker.value || 'Automático (padrão / rotação)';
        message = 'Definir o modelo da missão ' + mid + ' como ' + chosen + '?';
      }
    }
    if (form.getAttribute('action') === '/set-default-model') {
      const picker = form.querySelector('[data-default-picker]');
      const chosen = (picker && picker.value) ? picker.value : 'Automático (rotação)';
      message = 'Definir o modelo padrão global como ' + chosen + '?';
    }
    if (message) {
      const confirmed = await askConfirm(message, form.dataset.confirmKind || '');
      if (!confirmed) return;
    }
    const button = form.querySelector('button[type="submit"], button:not([type])');
    if (button) { button.disabled = true; button.classList.add('busy'); }
    form.dataset.submitting = '1';
    try {
      const formData = new FormData(form);
      if (document.body.dataset.project && !formData.has('project')) formData.set('project', document.body.dataset.project);
      const response = await fetch(form.getAttribute('action'), {
        method: 'POST',
        body: new URLSearchParams(formData),
        headers: {'Accept': 'application/json', 'X-Requested-With': 'fetch'}
      });
      let data = null;
      try { data = await response.json(); } catch (_) {}
      const ok = response.ok && !(data && data.ok === false);
      const msg = (data && data.message) || (ok ? 'Ação concluída.' : 'Não foi possível concluir a ação.');
      showToast(msg, ok ? 'ok' : 'erro');
      if (button) button.blur();
      if (ok && form.id === 'start-form') { form.reset(); updateBacklogSummary(); }
      if (ok && form.getAttribute('action') === '/mentor-ask') {
        form.reset();
        setTimeout(() => refreshAll(), 1200);
      }
      if (ok && form.getAttribute('action') === '/mentor-intent') {
        form.reset();
      }
      if (ok && form.getAttribute('action') === '/set-default-model') {
        const picker = form.querySelector('[data-default-picker]');
        const value = picker ? picker.value : '';
        const dialog = $('#model-dialog');
        if (dialog) {
          dialog.dataset.defaultModel = value;
          const current = $('[data-default-current]', dialog);
          if (current) current.textContent = value || 'automático (rotação)';
        }
        if (picker) picker.dataset.current = value;
      }
      if (ok && form.closest && form.closest('#model-dialog')) closeModelDialog();
      await refreshAll();
    } catch (_) {
      showToast('Falha de conexão com o painel. Tente novamente.', 'erro');
    } finally {
      delete form.dataset.submitting;
      if (button && document.body.contains(button)) {
        button.disabled = false;
        button.classList.remove('busy');
      }
    }
  });

  function updateBacklogSummary() {
    const select = $('#start-item');
    const summary = $('#start-item-summary');
    if (!select || !summary || select.tagName !== 'SELECT') return;
    const option = select.selectedOptions && select.selectedOptions[0];
    if (option) summary.textContent = option.textContent.trim();
  }
  document.addEventListener('change', event => {
    if (!event.target) return;
    if (event.target.id === 'start-item') updateBacklogSummary();
    if (event.target.id === 'missions-filter' || event.target.id === 'missions-state') {
      applyMissionFilters();
      saveMissionFilters();
    }
    if (event.target.matches && event.target.matches('[data-model-picker]')) {
      const control = event.target.closest('[data-model-control]');
      if (control) syncPaidFields(control);
    }
  });
  document.addEventListener('input', event => {
    if (event.target && event.target.id === 'missions-filter') {
      applyMissionFilters();
      saveMissionFilters();
    }
  });

  function saveMissionFilters() {
    try {
      sessionStorage.setItem('missions-filter', ($('#missions-filter') || {}).value || '');
      sessionStorage.setItem('missions-state', ($('#missions-state') || {}).value || '');
    } catch (_) {}
  }
  function restoreMissionFilters() {
    try {
      const q = sessionStorage.getItem('missions-filter');
      const st = sessionStorage.getItem('missions-state');
      if (q && $('#missions-filter')) $('#missions-filter').value = q;
      if (st && $('#missions-state')) $('#missions-state').value = st;
    } catch (_) {}
  }
  function applyMissionFilters() {
    const region = $('#missions-region');
    if (!region) return;
    const query = (($('#missions-filter') || {}).value || '').trim().toLowerCase();
    const state = ($('#missions-state') || {}).value || '';
    const rows = $$('tr[data-mission-row]', region);
    let visible = 0;
    rows.forEach(row => {
      const matchText = !query || (row.dataset.search || '').includes(query);
      const matchState = !state || row.dataset.state === state;
      const show = matchText && matchState;
      row.hidden = !show;
      if (show) visible += 1;
    });
    const empty = $('#missions-empty', region);
    if (empty) empty.hidden = rows.length === 0 || visible > 0;
    const shown = $('#missions-shown');
    if (shown) shown.textContent = 'Mostrando ' + visible + ' de ' + rows.length;
  }

  const ACTIVE_STATES = ['DISPATCHING', 'RUNNING', 'UNKNOWN', 'RESULT_NOT_OBSERVED'];
  function applyLighting(el, level) {
    if (!el) return;
    const safe = LIGHTING.includes(level) ? level : 'dim';
    el.dataset.lighting = safe;
    LIGHTING.forEach(item => el.classList.remove('lighting-' + item));
    el.classList.add('lighting-' + safe);
  }
  function seatModelLabel(model) {
    if (model && typeof model === 'object') return String(model.ref || model.model_id || '');
    return model ? String(model) : '—';
  }
  function seatSpot(seat, index, total) {
    const x = total <= 1 ? 50 : 22 + 56 * index / (total - 1);
    return {x: x.toFixed(2) + '%', y: '88.00%'};
  }
  function updateScene(scene) {
    if (!scene) return;
    const paused = !!scene.paused;
    const overall = scene.lighting || (paused ? 'off' : 'on');
    const house = $('#house');
    if (house) {
      applyLighting(house, overall);
      house.classList.toggle('off', paused || overall === 'off');
    }
    const qpill = $('#scene-queue-pill');
    if (qpill) {
      qpill.textContent = paused ? 'Fila pausada' : 'Fila ativa';
      qpill.className = 'pill ' + (paused ? 'warn' : 'ok');
    }
    const areaById = new Map((scene.areas || []).map(a => [String(a.id), a]));
    $$('[data-area]').forEach(zone => {
      const area = areaById.get(String(zone.dataset.area || ''));
      if (area) applyLighting(zone, area.lighting);
    });
    const seats = Array.isArray(scene.seats) ? scene.seats : [];
    const byId = new Map(seats.map(seat => [String(seat.id), seat]));
    const avatars = $$('.avatar[data-seat]');
    avatars.forEach((avatar, index) => {
      const seatId = String(avatar.dataset.seat || '');
      const info = byId.get(seatId) || {id: seatId, state: 'idle', text: 'Ocioso', mission_id: '', model: ''};
      const state = SEAT_STATE_LABELS[info.state] ? info.state : 'idle';
      let cls = 'avatar worker-doll hrm-doll';
      if (state === 'working' || state === 'dispatching') cls += ' desk working';
      else if (state === 'limited') cls += ' desk sleeping limited';
      else if (state === 'dirty') cls += ' sleeping dirty';
      else cls += ' idle';
      avatar.className = cls;
      const spot = seatSpot(info, index, avatars.length);
      avatar.style.left = spot.x;
      avatar.style.top = spot.y;
      const missionId = info.mission_id || '';
      const roleLabel = info.role_label || 'Sem missão';
      const roleKey = info.role || 'sem_missao';
      avatar.dataset.seat = seatId;
      avatar.dataset.model = seatModelLabel(info.model);
      avatar.dataset.state = state;
      avatar.dataset.role = roleKey;
      avatar.dataset.roleLabel = roleLabel;
      const gearEl = avatar.querySelector('[data-doll-role-gear]');
      if (gearEl) gearEl.textContent = DOLL_ROLE_GEARS[roleKey] || '☕';
      const tileEl = avatar.closest('[data-hrm-worker]');
      if (tileEl) {
        tileEl.dataset.role = roleKey;
        tileEl.dataset.hrmState = state;
        tileEl.className = 'hrm-worker-tile hrm-iso-seat state-' + state;
      }
      avatar.dataset.doll = 'rich';
      avatar.dataset.dollState = state;
      avatar.dataset.mission = missionId;
      avatar.dataset.modelAction = 'seat';
      avatar.disabled = false;
      avatar.setAttribute('aria-label', 'Modelo do assento ' + seatId);
      avatar.title = 'Modelo do assento ' + seatId + ' · papel ' + roleLabel + (missionId ? ' · ' + missionId : '');
      const roleEl = avatar.querySelector('.doll-role');
      if (roleEl) roleEl.textContent = roleLabel;
      const propEl = avatar.querySelector('[data-doll-prop]');
      if (propEl) propEl.textContent = DOLL_PROPS[state] || '☕';
      const oldBubble = avatar.querySelector('.bubble');
      if ((state === 'working' || state === 'dispatching') && missionId) {
        let bubble = oldBubble;
        if (!bubble) {
          bubble = document.createElement('span');
          bubble.className = 'bubble';
          avatar.prepend(bubble);
        }
        bubble.textContent = missionId;
      } else if (oldBubble) {
        oldBubble.remove();
      }
      const status = document.querySelector('[data-seat-status="' + seatId + '"]');
      if (status) status.textContent = info.text || SEAT_STATE_LABELS[state];
      const dot = document.querySelector('[data-seat-dot="' + seatId + '"]');
      if (dot) dot.className = 'status-dot ' + state;
      const roleStatus = document.querySelector('[data-seat-role="' + seatId + '"]');
      if (roleStatus) roleStatus.textContent = roleLabel;
    });
    const railFlow = document.querySelector('[data-hrm-rail-flow]');
    if (railFlow) {
      const activeSeats = seats.filter(seat => {
        const st = String(seat && seat.state || '');
        return (st === 'working' || st === 'dispatching') &&
          String(seat && seat.mission_id || '');
      }).length;
      const active = activeSeats > 0 && !paused;
      railFlow.dataset.railActive = active ? 'true' : 'false';
      const grid = railFlow.closest('[data-hrm-grid]');
      if (grid) {
        grid.dataset.railActive = active ? 'true' : 'false';
        grid.dataset.railPulses = String(activeSeats);
      }
    }
    updateCoordination(scene.coordination || {});
    updateProgram(scene.program || {});
    if (typeof updatePeripheralOverflow === 'function') updatePeripheralOverflow();
    updateDelegation(seats);
    updateTasksTv(scene.tasks_tv || {});
  }
  const DOLL_PROPS = {working: '⌨', dispatching: '⌨', limited: '⚠',
    dirty: '🧹', idle: '☕', asking: '?', blocked: '⛔', error: '⛔',
    paused: '⏸'};
  const DOLL_ROLE_GEARS = {diagnostico: '🔎', implementacao: '🛠',
    revisao: '👓', correcao: '🩹', publicacao: '📤', coordenacao: '◆',
    execucao: '▶', sem_missao: '☕'};
  function updateTasksTv(tv) {
    const box = document.querySelector('[data-tasks-tv]');
    if (!box) return;
    const active = Array.isArray(tv.active) ? tv.active : [];
    const feed = box.querySelector('[data-tasks-tv-feed]');
    if (feed) {
      if (!active.length) {
        feed.innerHTML = '<p class="empty" data-tasks-tv-idle>Sem tarefa em execução</p>';
      } else {
        feed.innerHTML = active.slice(0, 3).map(item =>
          '<p class="tv-task-row" data-tasks-tv-row data-task-mission-id="' + esc(item.mission_id || '') + '">' +
          '<b class="mono">' + esc(item.mission_id || '') + '</b> ' +
          '<span class="badge info">' + esc(item.role_label || 'Execução') + '</span>' +
          ' · ' + esc(item.seat || '') + ' · ' + esc(item.state_label || '') + '</p>'
        ).join('');
      }
    }
    const summary = box.querySelector('[data-tasks-tv-summary]');
    if (summary) {
      const today = tv.today || {};
      summary.textContent = 'Na fila: ' + (tv.queued || 0) + ' · Hoje: ' +
        (today.total || 0) + ' ' + ((today.total || 0) === 1 ? 'tarefa' : 'tarefas') + ' · ' + (today.done || 0) +
        ' ' + ((today.done || 0) === 1 ? 'concluída' : 'concluídas') + ' · ' + (today.running || 0) + ' em execução';
    }
    box.dataset.taskCount = String(active.length);
    const label = active.length
      ? 'Tasks TV — ' + active.length + ' ' + (active.length === 1 ? 'tarefa ativa' : 'tarefas ativas') + ': ' +
        active.slice(0, 3).map(item => item.mission_id || '').join(', ')
      : 'Tasks TV — sem tarefa em execução';
    box.setAttribute('aria-label', label);
  }
  function updateCoordination(coord) {
    const doll = document.querySelector('[data-coordination-character]');
    if (!doll) return;
    const state = String(coord && coord.state || 'idle');
    const label = String(coord && coord.state_label || 'Coordenação ociosa');
    const shortLabel = String(coord && coord.state_short ||
      label.replace(/^Coordenação\s+/, ''));
    doll.dataset.coordState = state;
    doll.dataset.coordinationState = state;
    const labelEl = doll.querySelector('[data-coordination-label]');
    if (labelEl) labelEl.textContent = shortLabel;
    const phrase = label.indexOf('Coordenação') === 0 ? label : 'Coordenação — ' + label;
    const aria = phrase + '. Abrir Mesa de Decisões e explain_state';
    doll.setAttribute('aria-label', aria);
    doll.title = phrase + ' · clique abre a Mesa de Decisões e explain_state';
  }
  function updateProgram(program) {
    const box = document.querySelector('[data-hrm-program-machine]');
    if (!box || !program) return;
    const waiting = !!program.waiting;
    const currentKey = String(program.current_key || '');
    const currentStep = String(program.current_step || '');
    box.dataset.programStage = String(program.stage || '');
    box.dataset.programCurrent = currentKey;
    box.dataset.programCurrentStep = currentStep;
    box.dataset.programPointer = currentStep || 'waiting';
    box.dataset.programWaiting = waiting ? 'true' : 'false';
    const waitEl = box.querySelector('[data-program-waiting]');
    if (waitEl) waitEl.hidden = !waiting;
    box.querySelectorAll('[data-program-step]').forEach(step => {
      const current = !!currentKey && step.dataset.programKey === currentKey;
      step.classList.toggle('is-current', current);
      if (current) step.setAttribute('aria-current', 'step');
      else step.removeAttribute('aria-current');
      let pointer = step.querySelector('.hrm-program-pointer');
      if (current && !pointer) {
        pointer = document.createElement('span');
        pointer.className = 'hrm-program-pointer';
        pointer.dataset.programPointerMeasure = '';
        pointer.setAttribute('aria-hidden', 'true');
        pointer.textContent = '▶';
        step.prepend(pointer);
      } else if (!current && pointer) {
        pointer.remove();
      }
    });
  }
  function updateDelegation(seats) {
    const svg = document.querySelector('[data-delegation-arrows]');
    if (!svg) return;
    $$('[data-delegation-arrow]', svg).forEach(group => group.remove());
    const list = Array.isArray(seats) ? seats : [];
    const ns = 'http://www.w3.org/2000/svg';
    const active = [];
    list.forEach((seat, index) => {
      const state = String(seat && seat.state || 'idle');
      const missionId = String(seat && seat.mission_id || '');
      if (!missionId || (state !== 'working' && state !== 'dispatching')) return;
      const spot = seatSpot(seat, index, list.length);
      const x2 = parseFloat(spot.x) || 50;
      const y2 = parseFloat(spot.y) || 60;
      const group = document.createElementNS(ns, 'g');
      group.setAttribute('data-delegation-arrow', '');
      group.setAttribute('data-from', 'coordination');
      group.setAttribute('data-to-seat', String(seat.id || ''));
      group.setAttribute('data-mission-id', missionId);
      const title = document.createElementNS(ns, 'title');
      const role = seat.role_label ? ' (' + seat.role_label + ')' : '';
      title.textContent = 'Delegação da coordenação para ' + String(seat.id || '') + ': ' + missionId + role;
      group.appendChild(title);
      const line = document.createElementNS(ns, 'line');
      line.setAttribute('x1', '50');
      line.setAttribute('y1', '34');
      line.setAttribute('x2', String(x2));
      line.setAttribute('y2', String(y2));
      line.setAttribute('marker-end', 'url(#delegation-arrowhead)');
      group.appendChild(line);
      svg.appendChild(group);
      active.push(String(seat.id || '') + ' (' + missionId + ')');
    });
    const label = active.length
      ? 'Delegação da coordenação para ' + active.join(', ')
      : 'Delegação da coordenação: nenhum assento ativo';
    svg.setAttribute('aria-label', label);
    const desc = svg.querySelector('desc');
    if (desc) desc.textContent = active.length
      ? 'Setas somente visuais, atualizadas pelo /api/scene; não clicáveis e sem ação automática.'
      : 'Sem missão ativa para delegar; setas somente visuais e não clicáveis.';
  }

  const SEAT_STATE_LABELS = {
    working: 'Executando', dispatching: 'Iniciando', limited: 'Limite do modelo',
    idle: 'Ocioso', paused: 'Pausado', blocked: 'Bloqueado', error: 'Erro',
    dirty: 'Worktree suja',
    asking: 'Pergunta'
  };
  function formatDuration(seconds) {
    if (seconds == null) return '';
    const total = Math.max(0, Math.trunc(Number(seconds) || 0));
    if (total < 60) return total + 's';
    const minutes = Math.floor(total / 60);
    const sec = total % 60;
    if (minutes < 60) return minutes + 'm ' + String(sec).padStart(2, '0') + 's';
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return hours + 'h ' + String(rest).padStart(2, '0') + 'm';
  }
  function seatMeta(seat) {
    const parts = [];
    if (seat.model) parts.push(String(seat.model));
    if (seat.attempt != null) parts.push('tent. ' + seat.attempt);
    if (seat.elapsed_seconds != null) parts.push(formatDuration(seat.elapsed_seconds));
    return parts.join(' · ');
  }
  function updateSeatCards(seats) {
    if (!Array.isArray(seats)) return;
    const cards = $$('.seat-card[data-seat-id]');
    if (!cards.length) return;
    const byKey = new Map(seats.map(s => [String(s.project_id) + '|' + String(s.id), s]));
    cards.forEach(card => {
      const seat = byKey.get(card.dataset.projectId + '|' + card.dataset.seatId);
      if (!seat) return;
      const state = SEAT_STATE_LABELS[seat.state] ? seat.state : 'idle';
      const label = SEAT_STATE_LABELS[state];
      const missionId = seat.mission_id || '';
      card.className = 'seat-card state-' + state;
      if (seat.project_color) card.style.setProperty('--project-color', seat.project_color);
      card.dataset.mission = missionId;
      if (seat.live_available && missionId) {
        card.dataset.liveMission = missionId;
        card.disabled = false;
        card.setAttribute('aria-label', 'Abrir sessão ao vivo de ' + missionId);
        card.title = missionId;
      } else {
        delete card.dataset.liveMission;
        card.disabled = true;
        const base = seat.label || card.dataset.seatId;
        card.setAttribute('aria-label', base + ' — ' + label);
        card.title = label;
      }
      const stateEl = card.querySelector('[data-seat-state]');
      if (stateEl) stateEl.textContent = label;
      const missionEl = card.querySelector('[data-seat-mission]');
      if (missionEl) missionEl.textContent = missionId || 'sem missão ativa';
      const metaEl = card.querySelector('[data-seat-meta]');
      if (metaEl) {
        const metaText = seatMeta(seat);
        metaEl.textContent = metaText;
        metaEl.hidden = !metaText;
      }
      const activityEl = card.querySelector('[data-seat-activity]');
      if (activityEl) activityEl.textContent = seat.text || label;
    });
  }

  function swapRegion(name, freshDoc) {
    const current = document.querySelector('[data-region="' + name + '"]');
    const fresh = freshDoc.querySelector('[data-region="' + name + '"]');
    if (!current || !fresh) return false;
    if (current.contains(document.activeElement)) return false;
    if (current.innerHTML === fresh.innerHTML) return false;
    const openStates = $$('details', current).map((d, i) => ({key: d.dataset.persistKey || '', index: i, open: d.open}));
    current.innerHTML = fresh.innerHTML;
    restoreDetails(current);
    $$('details', current).forEach((d, i) => {
      const saved = openStates.find(s => (s.key && s.key === d.dataset.persistKey) || (!s.key && s.index === i && s.open));
      if (saved && saved.open && !d.dataset.persistKey) d.open = true;
    });
    return true;
  }
  let refreshing = false;
  let agentsRefreshing = false;
  let mentorPollTimer = null;
  let openZoneDrawer = null;
  let openZoneDrawerSection = null;
  let zoneDrawerOpener = null;
  let activeSeatId = null;
  const timelineReplay = {index: -1, timer: null};
  function timelineEventNodes() {
    return $$('[data-timeline-event-index]');
  }
  function stopTimelineReplay() {
    clearInterval(timelineReplay.timer);
    timelineReplay.timer = null;
    const play = $('[data-replay-play]');
    if (play) {
      play.setAttribute('aria-pressed', 'false');
      play.textContent = '▶ Reproduzir';
    }
  }
  function updateTimelineReplayUi(total) {
    const prev = $('[data-replay-prev]');
    const next = $('[data-replay-next]');
    const play = $('[data-replay-play]');
    const counter = $('[data-replay-counter]');
    if (counter) counter.textContent = (total ? timelineReplay.index + 1 : 0) + '/' + total;
    if (prev) prev.disabled = total === 0 || timelineReplay.index <= 0;
    if (next) next.disabled = total === 0 || timelineReplay.index >= total - 1;
    if (play) play.disabled = total === 0;
  }
  function timelineSelect(index) {
    const events = timelineEventNodes();
    if (!events.length) {
      timelineReplay.index = -1;
      updateTimelineReplayUi(0);
      return;
    }
    const nextIndex = Math.max(0, Math.min(events.length - 1, index));
    events.forEach((item, i) => {
      const active = i === nextIndex;
      item.classList.toggle('current', active);
      if (active) item.setAttribute('aria-current', 'true');
      else item.removeAttribute('aria-current');
    });
    timelineReplay.index = nextIndex;
    updateTimelineReplayUi(events.length);
    const detail = $('[data-replay-detail]');
    if (detail) {
      const event = events[nextIndex];
      const title = event.dataset.eventTitle || '';
      const extra = event.dataset.eventDetail || '';
      detail.textContent = (nextIndex + 1) + '/' + events.length + ' · ' + title + (extra ? ' — ' + extra : '');
    }
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    try { events[nextIndex].scrollIntoView({block: 'nearest', behavior: reduce ? 'auto' : 'smooth'}); } catch (_) {}
  }
  function timelinePlayToggle() {
    const events = timelineEventNodes();
    if (!events.length) return;
    const play = $('[data-replay-play]');
    if (timelineReplay.timer) {
      stopTimelineReplay();
      return;
    }
    if (timelineReplay.index >= events.length - 1) timelineSelect(-1);
    if (play) {
      play.setAttribute('aria-pressed', 'true');
      play.textContent = '⏸ Pausar';
    }
    timelineSelect(timelineReplay.index + 1);
    timelineReplay.timer = setInterval(() => {
      const current = timelineEventNodes();
      if (!current.length || timelineReplay.index >= current.length - 1) {
        stopTimelineReplay();
        return;
      }
      timelineSelect(timelineReplay.index + 1);
    }, 1200);
  }
  function focusDrawerSection(name) {
    if (name === 'mentor') {
      const panel = document.querySelector('[data-zone-drawer="mentor"]');
      if (!panel) return;
      const target = panel.querySelector('[data-mentor-panel]') || panel.querySelector('#mentor-title') || panel;
      if (target && !target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
      try { target.focus({preventScroll: true}); } catch (_) {}
      return;
    }
    const panel = document.querySelector('[data-zone-drawer="decisions"]');
    if (!panel) return;
    const details = panel.querySelector('details[data-drawer-section="decisions"]');
    if (details) details.open = true;
    const target = panel.querySelector('#decisions-block');
    if (target) {
      if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
      const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      try { target.scrollIntoView({block: 'start', behavior: reduce ? 'auto' : 'smooth'}); } catch (_) {}
      target.focus({preventScroll: true});
    }
  }
  function focusSelector(el) {
    if (!el || !el.tagName) return null;
    if (el.id) return '#' + CSS.escape(el.id);
    for (const attr of ['data-replay-play','data-replay-prev','data-replay-next','data-drawer-close','data-drawer-section-switch','data-model-action','data-result-file','data-focus-target','name']) {
      const v = el.getAttribute && el.getAttribute(attr);
      if (v === '' && attr.startsWith('data-')) return '[' + attr + ']';
      if (v) return '[' + attr + '="' + CSS.escape(v) + '"]';
    }
    return null;
  }
  function captureFragmentState(host) {
    const details = {};
    $$('details[data-persist-key]', host).forEach(d => { details[d.dataset.persistKey] = d.open; });
    const active = document.activeElement;
    const focus = (active && host.contains(active)) ? {id: active.id || null, selector: focusSelector(active), start: active.selectionStart, end: active.selectionEnd} : null;
    const scroller = host.closest('[data-zone-drawer]') || host;
    return {scrollTop: scroller.scrollTop, hostScrollTop: host.scrollTop, details, focus};
  }
  function restoreFragmentState(host, state) {
    if (!state) return;
    $$('details[data-persist-key]', host).forEach(d => { if (state.details && d.dataset.persistKey in state.details) d.open = !!state.details[d.dataset.persistKey]; });
    const scroller = host.closest('[data-zone-drawer]') || host;
    scroller.scrollTop = state.scrollTop || 0;
    host.scrollTop = state.hostScrollTop || 0;
    if (state.focus) {
      let el = null;
      if (state.focus.id) el = document.getElementById(state.focus.id);
      if ((!el || !host.contains(el)) && state.focus.selector) {
        try { const found = host.querySelector(state.focus.selector); if (found) el = found; } catch (_) {}
      }
      if (el && host.contains(el) && typeof el.focus === 'function') {
        try { el.focus({preventScroll:true}); if (typeof state.focus.start === 'number' && el.setSelectionRange) el.setSelectionRange(state.focus.start, state.focus.end); } catch (_) {}
      }
    }
  }
  async function loadLazyFragment(name, projectId, opts) {
    const host = document.querySelector('[data-lazy-fragment="' + name + '"]');
    const force = !!(opts && opts.force);
    if (!host || host.dataset.loading === '1') return;
    if (host.dataset.loaded === '1' && !force) return;
    const preserve = !!(opts && opts.preserveState);
    const state = preserve ? captureFragmentState(host) : null;
    host.dataset.loading = '1';
    try {
      const params = new URLSearchParams();
      if (projectId) params.set('project', projectId);
      params.set('name', name);
      const r = await fetch('/api/panel-fragment?' + params.toString(), {cache:'no-store'});
      if (!r.ok) throw new Error('http ' + r.status);
      const html = await r.text();
      if (preserve && host.dataset.loaded === '1' && host.innerHTML === html) return;
      host.innerHTML = html;
      host.dataset.loaded = '1';
      if (name === 'timeline' && typeof initTimelineReplay === 'function') initTimelineReplay();
      if (name === 'ops') {
        if (typeof restoreDetails === 'function') restoreDetails(host);
        if (typeof applyMissionFilters === 'function') applyMissionFilters();
      }
      if (preserve) restoreFragmentState(host, state);
    } catch (_) {
      if (host.dataset.loaded !== '1') host.innerHTML = '<p class="empty">Não foi possível carregar. Tente abrir novamente.</p>';
    } finally {
      host.dataset.loading = '0';
    }
  }
  function syncMentorFab() {
    const fab = document.querySelector('[data-mentor-fab]');
    if (!fab) return;
    const badge = fab.querySelector('[data-mentor-fab-badge]');
    const intents = Number(document.querySelector('[data-mentor-intents]')?.dataset?.mentorIntents || 0);
    const busy = !!document.querySelector('[data-mentor-streaming="1"], .mentor-pending');
    if (badge) badge.hidden = !(intents > 0 || busy);
    // hide when any modal-like overlay is open
    const liveOpen = !!document.querySelector('#live:not([hidden])') || !!document.querySelector('#result-panel:not([hidden])');
    fab.hidden = !!openZoneDrawer || liveOpen;
  }
  function syncZoneDrawer() {
    if (openZoneDrawer && !document.querySelector('[data-zone-drawer="' + openZoneDrawer + '"]')) {
      openZoneDrawer = null;
      openZoneDrawerSection = null;
      zoneDrawerOpener = null;
    }
    $$('[data-zone-drawer]').forEach(panel => {
      const active = !!openZoneDrawer && panel.dataset.zoneDrawer === openZoneDrawer;
      panel.hidden = !active;
      panel.classList.toggle('open', active);
      panel.setAttribute('aria-hidden', active ? 'false' : 'true');
    });
    $$('[data-drawer-open]').forEach(btn => {
      const requested = String(btn.dataset.drawerOpen || '');
      let active = !!openZoneDrawer && requested === openZoneDrawer;
      btn.setAttribute('aria-expanded', active ? 'true' : 'false');
      btn.classList.toggle('active-drawer', active);
    });
    const backdrop = $('#zone-drawer-backdrop');
    if (backdrop) backdrop.hidden = !openZoneDrawer;
    document.body.classList.toggle('zone-drawer-open', !!openZoneDrawer);
    syncMentorFab();
  }
  function syncSeatDetail() {
    const drawer = document.querySelector('[data-zone-drawer="seat"]');
    if (!drawer) return;
    const blocks = $$('[data-seat-detail]', drawer);
    let matched = null;
    blocks.forEach(block => {
      const active = block.dataset.seatDetail === activeSeatId;
      block.hidden = !active;
      if (active) matched = block;
    });
    $$('.seat-row-btn', drawer).forEach(btn => {
      btn.setAttribute('aria-pressed',
        btn.dataset.seatSelect === activeSeatId ? 'true' : 'false');
    });
    const title = $('#area-seat-title');
    if (title) title.textContent = activeSeatId
      ? ('Assento ' + activeSeatId) : 'Assento';
  }
  function openSeatDrawer(seatId, opener) {
    const drawer = document.querySelector('[data-zone-drawer="seat"]');
    if (!drawer) return;
    activeSeatId = String(seatId || '');
    if (openZoneDrawer !== 'seat') stopTimelineReplay();
    openZoneDrawer = 'seat';
    openZoneDrawerSection = null;
    zoneDrawerOpener = opener || document.activeElement;
    syncSeatDetail();
    syncZoneDrawer();
    const closeBtn = $('[data-drawer-close]', drawer);
    if (closeBtn) closeBtn.focus();
  }
  function openZoneDrawerByName(name, opener) {
    const requested = String(name || '');
    const panel = document.querySelector('[data-zone-drawer="' + requested + '"]');
    if (!panel) return;
    if (openZoneDrawer !== requested) stopTimelineReplay();
    openZoneDrawer = requested;
    openZoneDrawerSection = requested === 'decisions' ? 'decisions' : null;
    zoneDrawerOpener = opener || document.activeElement;
    syncZoneDrawer();
    if (requested === 'mentor') {
      focusDrawerSection('mentor');
    } else if (requested === 'decisions') {
      focusDrawerSection('decisions');
    } else {
      const closeBtn = $('[data-drawer-close]', panel);
      if (closeBtn) closeBtn.focus();
    }
  }
  function closeZoneDrawer() {
    if (!openZoneDrawer) return;
    stopTimelineReplay();
    const opener = zoneDrawerOpener;
    openZoneDrawer = null;
    openZoneDrawerSection = null;
    zoneDrawerOpener = null;
    activeSeatId = null;
    syncZoneDrawer();
    if (opener && document.body.contains(opener) && typeof opener.focus === 'function') opener.focus();
  }
  function sceneUrl() {
    const projectId = document.body.dataset.project || '';
    if (projectId) return '/api/scene?project=' + encodeURIComponent(projectId);
    return '/api/agents?all=1';
  }
  async function refreshAgents() {
    if (agentsRefreshing || document.hidden) return;
    agentsRefreshing = true;
    try {
      const response = await fetch(sceneUrl(), {cache: 'no-store'});
      if (!response.ok) throw new Error('http');
      const scene = await response.json();
      updateScene(scene);
      updateSeatCards(scene.all_seats || scene.seats || []);
    } catch (_) {
      /* a próxima rodada tenta de novo; o status de conexão vem do refreshAll */
    } finally {
      agentsRefreshing = false;
    }
  }
  function decisionsUrl() {
    const projectId = document.body.dataset.project || '';
    return '/api/decisions' + (projectId ? ('?project=' + encodeURIComponent(projectId)) : '');
  }
  function updateAttentionBadges(decisions) {
    if (!decisions || typeof decisions !== 'object') return;
    const count = Number(decisions.attention_count != null ? decisions.attention_count : (decisions.count || 0));
    const zero = count <= 0;
    $$('[data-nav-attention]').forEach(el => {
      el.textContent = String(count);
      el.classList.toggle('zero', zero);
    });
    const btn = $('[data-attention-count]');
    if (btn) {
      btn.dataset.attentionCount = String(count);
      const label = count === 0 ? 'Nada precisa de você' : (count + ' ' + (count === 1 ? 'decisão precisa' : 'decisões precisam') + ' de você');
      const num = btn.querySelector('.hud-attention-number');
      if (num) num.textContent = count === 0 ? '' : String(count);
      const txt = btn.querySelector('.hud-attention-text');
      if (txt) txt.textContent = count === 0 ? 'Nada precisa de você' : (count === 1 ? 'decisão precisa de você' : 'decisões precisam de você');
      btn.classList.toggle('warn', count > 0);
      btn.classList.toggle('calm', count <= 0);
      btn.setAttribute('aria-label', label + '. Abrir Mesa de Decisões');
      btn.title = label + ' — abrir Mesa de Decisões';
    }
  }
  async function refreshOpenFragments(projectId) {
    const names = [];
    if (openZoneDrawer === 'ops') names.push('ops');
    if (openZoneDrawer === 'timeline') names.push('timeline');
    for (const name of names) {
      const host = document.querySelector('[data-lazy-fragment="' + name + '"]');
      if (host && host.dataset.loaded === '1') await loadLazyFragment(name, projectId, {force:true, preserveState:true});
    }
  }
  async function refreshAll() {
    if (refreshing || document.hidden) return;
    refreshing = true;
    const refreshButton = $('#refresh-now');
    if (refreshButton) { refreshButton.disabled = true; refreshButton.classList.add('busy'); }
    try {
      const projectId = document.body.dataset.project || '';
      const htmlUrl = location.pathname + location.search;
      const [htmlResponse, sceneResponse, decisionsResponse] = await Promise.all([
        fetch(htmlUrl, {cache: 'no-store', headers: {'Accept': 'text/html'}}),
        fetch(sceneUrl(), {cache: 'no-store'}),
        fetch(decisionsUrl(), {cache: 'no-store'})
      ]);
      if (!sceneResponse.ok) throw new Error('http');
      const scene = await sceneResponse.json();
      let decisions = null;
      if (decisionsResponse.ok) { try { decisions = await decisionsResponse.json(); } catch (_) {} }
      let freshDoc = null;
      if (htmlResponse.ok) {
        const html = await htmlResponse.text();
        freshDoc = new DOMParser().parseFromString(html, 'text/html');
        // atualiza só regiões leves (fora dos fragmentos lazy pesados)
        ['attention-strip-region','usage-region','tasks-board-region','attention-region','budget-region','queue-region','prs-region']
          .forEach(name => swapRegion(name, freshDoc));
        const freshBadge = freshDoc.querySelector('[data-nav-attention]');
        if (freshBadge) {
          const badgeText = freshBadge.textContent.trim();
          const zero = freshBadge.classList.contains('zero');
          $$('[data-nav-attention]').forEach(el => { el.textContent = badgeText; el.classList.toggle('zero', zero); });
        }
        if (freshDoc.querySelector('[data-mentor-pending]')) {
          clearTimeout(mentorPollTimer);
          mentorPollTimer = setTimeout(() => { if (!document.hidden) refreshAll(); }, 1500);
        }
      }
      updateAttentionBadges(decisions);
      updateScene(scene);
      updateSeatCards(scene.all_seats || []);
      if (modelCatalog) fillModelPickers(modelCatalog);
      else loadModelCatalog();
      applyMissionFilters();
      await refreshOpenFragments(projectId);
      syncZoneDrawer();
      syncSeatDetail();
      setConn(true, new Date());
    } catch (_) {
      setConn(false);
    } finally {
      refreshing = false;
      if (refreshButton) { refreshButton.disabled = false; refreshButton.classList.remove('busy'); }
    }
  }

  const live = {mission: null, project: null, timer: null, loading: false, lastHtml: '', lastStatsHtml: '', opener: null};
  function liveSetConn(ok, text) {
    const conn = $('#live-conn');
    const label = $('#live-conn-label');
    if (conn) conn.classList.toggle('offline', !ok);
    if (label) label.textContent = text || (ok ? 'ao vivo' : 'reconectando…');
  }
  function toolStatusInfo(status) {
    const s = String(status || '').toLowerCase();
    if (s === 'completed' || s === 'success' || s === 'done') return {cls: '', label: 'concluída'};
    if (s === 'error' || s === 'failed' || s === 'cancelled') return {cls: 'failed', label: 'falhou'};
    if (s === 'running' || s === 'pending') return {cls: 'running', label: s === 'pending' ? 'pendente' : 'em andamento'};
    return {cls: '', label: status || '—'};
  }
  function formatMessage(text) {
    let out = esc(text);
    out = out.replace(/^#{1,6}\s+(.+)$/gm, '<strong>$1</strong>');
    out = out.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    out = out.replace(/`([^`\n]+)`/g, '<code>$1</code>');
    return out;
  }
  function renderLiveStats(stats) {
    const target = $('#live-stats');
    if (!target) return;
    const model = (stats && stats.modelo) || {};
    const items = [];
    if (typeof model === 'string') items.push(['Modelo', model]);
    else {
      if (model.model_id) items.push(['Modelo', model.model_id]);
      if (model.provider_id) items.push(['Provedor', model.provider_id]);
      if (model.variant) items.push(['Variante', model.variant]);
      if (!model.model_id && model.ref) items.push(['Modelo', model.ref]);
    }
    if (stats && stats.ferramentas != null) items.push(['Ferramentas', String(stats.ferramentas)]);
    const html = items.map(([k, v]) => '<span class="chip"><span class="chip-label">' + esc(k) + '</span> <b title="' + esc(v) + '">' + esc(v) + '</b></span>').join('');
    if (html !== live.lastStatsHtml) {
      target.innerHTML = html;
      live.lastStatsHtml = html;
    }
  }
  function renderLivePayload(payload) {
    const body = $('#live-body');
    if (!body) return;
    renderLiveStats(payload.stats);
    const parts = Array.isArray(payload.parts) ? payload.parts.slice().reverse() : [];
    let html = '';
    if (!payload.ok) {
      html = '<div class="live-error">' + esc(payload.error || 'Não foi possível ler a sessão.') + ' <button type="button" class="btn btn-sm" data-live-retry>Tentar de novo</button></div>';
    } else if (!parts.length) {
      html = '<div class="live-empty">Nada na sessão ainda. Os eventos aparecerão aqui conforme o agente trabalhar.</div>';
    } else {
      html = parts.map((part, idx) => {
        const key = 'p' + idx;
        if (part.type === 'tool') {
          const status = toolStatusInfo(part.status);
          const input = JSON.stringify(part.input || {}, null, 2);
          return '<details class="tool-card" data-live-key="' + key + '"><summary><span>🔧 <b>' + esc(part.name || 'ferramenta') + '</b></span><span class="tool-status ' + status.cls + '">' + esc(status.label) + '</span></summary><pre>' + esc(input) + '</pre></details>';
        }
        if (part.type === 'reasoning') {
          if (!part.text) return '';
          return '<details class="thinking" data-live-key="' + key + '"><summary>💭 Raciocínio</summary><div class="thinking-text">' + esc(part.text) + '</div></details>';
        }
        return '<div class="live-msg" data-type="' + esc(part.type || 'text') + '">' + formatMessage(part.text || '') + '</div>';
      }).join('');
    }
    if (html === live.lastHtml) return;
    const openKeys = new Set($$('details[open]', body).map(d => d.dataset.liveKey).filter(Boolean));
    live.lastHtml = html;
    body.innerHTML = html;
    if (openKeys.size) {
      $$('details', body).forEach(d => { if (openKeys.has(d.dataset.liveKey)) d.open = true; });
    }
    if (window._seguindo !== false) body.scrollTop = body.scrollHeight;
    updateJump();
  }
  async function loadLive() {
    if (!live.mission || live.loading) return;
    live.loading = true;
    try {
      const liveUrl = '/api/session?mission=' + encodeURIComponent(live.mission)
        + (live.project ? '&project=' + encodeURIComponent(live.project) : '');
      const response = await fetch(liveUrl, {cache: 'no-store'});
      if (!response.ok) throw new Error('http');
      const payload = await response.json();
      renderLivePayload(payload);
      liveSetConn(payload.ok !== false, payload.ok === false ? 'erro na sessão' : 'ao vivo');
    } catch (_) {
      liveSetConn(false, 'reconectando…');
      const body = $('#live-body');
      if (body && !body.children.length) {
        body.innerHTML = '<div class="live-error">Não foi possível conectar à sessão. <button type="button" class="btn btn-sm" data-live-retry>Tentar de novo</button></div>';
      }
    } finally {
      live.loading = false;
    }
  }
  function updateJump() {
    const button = $('#live-down');
    if (!button) return;
    const box = $('#live');
    button.hidden = !box || box.hidden || window._seguindo !== false;
  }
  function openLive(missionId, opener, projectId) {
    if (!missionId) return;
    const box = $('#live');
    const backdrop = $('#live-backdrop');
    if (!box) return;
    live.mission = missionId;
    live.project = projectId || document.body.dataset.project || '';
    live.opener = opener || document.activeElement;
    live.lastHtml = '';
    live.lastStatsHtml = '';
    window._seguindo = true;
    $('#live-title').textContent = missionId;
    $('#live-stats').innerHTML = '';
    $('#live-body').innerHTML = '<div class="live-empty">Carregando sessão…</div>';
    liveSetConn(true, 'conectando…');
    box.hidden = false;
    if (backdrop) backdrop.hidden = false;
    syncModalBody();
    try { sessionStorage.setItem('live', JSON.stringify({mission: missionId, project: live.project})); } catch (_) {}
    $('#live-close').focus();
    loadLive();
    clearInterval(live.timer);
    live.timer = setInterval(() => { if (!document.hidden) loadLive(); }, LIVE_MS);
    updateJump();
  }
  function syncModalBody() {
    const liveBox = $('#live');
    const resultBox = $('#result-panel');
    const open = (liveBox && !liveBox.hidden) || (resultBox && !resultBox.hidden);
    document.body.classList.toggle('live-open', !!open);
  }
  function closeLive() {
    const box = $('#live');
    const backdrop = $('#live-backdrop');
    if (!box || box.hidden) return;
    box.hidden = true;
    if (backdrop) backdrop.hidden = true;
    syncModalBody();
    clearInterval(live.timer);
    live.timer = null;
    live.mission = null;
    try { sessionStorage.removeItem('live'); } catch (_) {}
    if (live.opener && document.body.contains(live.opener) && typeof live.opener.focus === 'function') live.opener.focus();
    live.opener = null;
  }
  const result = {file: null, opener: null, project: null};
  function resultVerdictClass(verdict) {
    const value = String(verdict || '');
    if (value === 'aprovado') return 'completed';
    if (value === 'aprovado_com_ressalvas') return 'model_limited';
    if (value === 'reprovado' || value === 'defeito_nao_confirmado') return 'failed';
    if (value === 'defeito_confirmado') return 'warn';
    return '';
  }
  function resultSummaryHtml(summary) {
    if (!summary || typeof summary !== 'object') return '';
    const verdict = summary.verdict ? String(summary.verdict) : 'sem veredito';
    const verdictClass = resultVerdictClass(summary.verdict);
    const risk = summary.risk ? String(summary.risk) : '—';
    const decision = summary.decision_hint || 'revisar resultado';
    const paths = Array.isArray(summary.paths) && summary.paths.length
      ? summary.paths.map(p => '<code>' + esc(p) + '</code>').join(' ')
      : '—';
    const cost = summary.cost != null ? String(summary.cost) : '—';
    const tokens = summary.tokens != null ? String(summary.tokens) : '—';
    const meta = [];
    if (summary.mission_id) meta.push('missão <span class="mono">' + esc(summary.mission_id) + '</span>');
    if (summary.agent) meta.push('agente ' + esc(summary.agent));
    if (summary.execution_profile) meta.push('perfil ' + esc(summary.execution_profile));
    if (summary.state) meta.push('estado ' + esc(summary.state));
    if (summary.attempt != null) meta.push('tentativa ' + esc(summary.attempt));
    if (summary.model) meta.push('modelo <span class="mono">' + esc(summary.model) + '</span>');
    const diff = summary.diff_stat != null ? String(summary.diff_stat) : 'sem diff';
    const truncated = summary.truncated
      ? '<p class="hint">Resumo/diff truncado pelo limite seguro do painel.</p>' : '';
    return '<section class="result-summary" data-result-summary aria-label="Resumo executivo">' +
      '<p class="result-summary-title"><b>Resumo executivo</b></p>' +
      '<div class="result-summary-head"><span class="badge ' + verdictClass + '" data-result-verdict>' + esc(verdict) + '</span>' +
      '<span class="result-summary-decision" data-result-decision><b>Decisão:</b> ' + esc(decision) + '</span></div>' +
      '<div class="result-summary-grid">' +
      '<p><b>Missão/agente:</b> ' + (meta.length ? meta.join(' · ') : '—') + '</p>' +
      '<p><b>Risco:</b> ' + esc(risk) + '</p>' +
      '<p><b>Custo/tokens:</b> ' + esc(cost) + ' · ' + esc(tokens) + '</p>' +
      '<p><b>Arquivos:</b> ' + paths + '</p>' +
      '</div>' +
      '<details class="result-diff" open><summary>Diff compacto (somente leitura)</summary>' +
      '<pre class="result-diff-pre" data-result-diff>' + esc(diff) + '</pre></details>' +
      truncated + '</section>';
  }
  async function openResult(file, opener, projectId) {
    if (!file) return;
    const box = $('#result-panel');
    const backdrop = $('#result-backdrop');
    const body = $('#result-body');
    if (!box || !body) return;
    result.file = file;
    result.project = projectId || document.body.dataset.project || '';
    result.opener = opener || document.activeElement;
    $('#result-file').textContent = file;
    body.innerHTML = '<div class="live-empty">Carregando resultado…</div>';
    box.hidden = false;
    if (backdrop) backdrop.hidden = false;
    syncModalBody();
    $('#result-close').focus();
    try {
      const resultUrl = '/api/result?file=' + encodeURIComponent(file)
        + (result.project ? '&project=' + encodeURIComponent(result.project) : '');
      const summaryUrl = '/api/result-summary?file=' + encodeURIComponent(file)
        + (result.project ? '&project=' + encodeURIComponent(result.project) : '');
      let summaryPayload = null;
      try {
        const summaryResponse = await fetch(summaryUrl, {cache: 'no-store'});
        if (summaryResponse.ok) summaryPayload = await summaryResponse.json();
      } catch (_) {}
      const response = await fetch(resultUrl, {cache: 'no-store'});
      const payload = await response.json();
      if (!response.ok || !payload.ok) throw new Error(payload.error || 'erro ao abrir resultado');
      let html = '';
      if (summaryPayload && summaryPayload.ok) {
        html += resultSummaryHtml(summaryPayload.summary || summaryPayload);
      }
      html += '<div class="live-msg result-text">' + formatMessage(payload.text || '') + '</div>';
      if (payload.truncated) html += '<p class="hint">Resultado muito longo; exibindo os primeiros 200 mil caracteres.</p>';
      body.innerHTML = html;
      body.scrollTop = 0;
    } catch (err) {
      body.innerHTML = '<div class="live-error">Não foi possível abrir o resultado: ' + esc(err && err.message ? err.message : 'erro') + ' <button type="button" class="btn btn-sm" data-result-retry>Tentar de novo</button></div>';
    }
  }
  function closeResult() {
    const box = $('#result-panel');
    const backdrop = $('#result-backdrop');
    if (!box || box.hidden) return;
    box.hidden = true;
    if (backdrop) backdrop.hidden = true;
    syncModalBody();
    const opener = result.opener;
    result.opener = null;
    if (opener && document.body.contains(opener) && typeof opener.focus === 'function') opener.focus();
  }

  document.addEventListener('click', event => {
    if (!event.target || !event.target.closest) return;
    const drawerOpen = event.target.closest('[data-drawer-open]');
    if (drawerOpen) {
      event.preventDefault();
      const name = drawerOpen.dataset.drawerOpen || '';
      openZoneDrawerByName(name, drawerOpen);
      const projectId = document.body.dataset.project || '';
      const maybeLoad = (name === 'ops' || name === 'timeline') ? loadLazyFragment(name, projectId) : Promise.resolve();
      const focusTarget = drawerOpen.dataset.focusTarget || '';
      if (focusTarget) {
        Promise.resolve(maybeLoad).then(() => {
          const target = document.querySelector(focusTarget);
          if (target) {
            if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
            const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            try { target.scrollIntoView({block: 'start', behavior: reduce ? 'auto' : 'smooth'}); } catch (_) {}
            target.focus({preventScroll: true});
          }
        });
      }
      return;
    }
    if (event.target.closest('[data-drawer-close]')) {
      closeZoneDrawer();
      return;
    }
    const sectionSwitch = event.target.closest('[data-drawer-section-switch]');
    if (sectionSwitch) {
      const name = sectionSwitch.dataset.drawerSectionSwitch || 'decisions';
      openZoneDrawerSection = name;
      focusDrawerSection(name);
      syncZoneDrawer();
      return;
    }
    if (event.target.closest('[data-replay-prev]')) {
      stopTimelineReplay();
      timelineSelect(timelineReplay.index - 1);
      return;
    }
    if (event.target.closest('[data-replay-next]')) {
      stopTimelineReplay();
      timelineSelect(timelineReplay.index + 1);
      return;
    }
    if (event.target.closest('[data-replay-play]')) {
      timelinePlayToggle();
      return;
    }
    const resultTarget = event.target.closest('[data-result-file]');
    if (resultTarget) {
      openResult(resultTarget.dataset.resultFile || '', resultTarget,
                 resultTarget.dataset.resultProject || '');
      return;
    }
    if (event.target.closest('[data-result-retry]')) {
      openResult(result.file, result.opener, result.project);
      return;
    }
    const mobileRoomToggle = event.target.closest('[data-mobile-room-toggle]');
    if (mobileRoomToggle) {
      const zone = mobileRoomToggle.closest('[data-area="stations"]');
      if (zone) {
        const open = !zone.classList.contains('room-open');
        zone.classList.toggle('room-open', open);
        mobileRoomToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        mobileRoomToggle.textContent = open ? 'Recolher sala' : 'Ver sala';
      }
      return;
    }
    const seatSelect = event.target.closest('[data-seat-select]');
    if (seatSelect) {
      event.preventDefault();
      openSeatDrawer(seatSelect.dataset.seatSelect || '', seatSelect);
      return;
    }
    const seatOpen = event.target.closest('[data-seat-open]');
    if (seatOpen) {
      event.preventDefault();
      openSeatDrawer(seatOpen.dataset.seatOpen || seatOpen.dataset.seat || '', seatOpen);
      return;
    }
    const modelTarget = event.target.closest('.avatar[data-model-action="seat"], [data-seat][data-model-action="seat"]');
    if (modelTarget) {
      openModelDialog(modelTarget.dataset.seat || '', modelTarget);
      return;
    }
    if (event.target.closest('[data-model-open-live]')) {
      const missionId = modelDialogState.missionId;
      const opener = modelDialogState.opener;
      const projectId = document.body.dataset.project || '';
      closeModelDialog();
      if (missionId) openLive(missionId, opener, projectId);
      return;
    }
    if (event.target.closest('#model-dialog-close')) {
      closeModelDialog();
      return;
    }
    const target = event.target.closest('[data-live-mission], .avatar[data-mission]');
    if (target) {
      const missionId = target.dataset.liveMission || target.dataset.mission || '';
      const projectId = target.dataset.projectId || document.body.dataset.project || '';
      if (missionId && !target.disabled) openLive(missionId, target, projectId);
      return;
    }
    if (event.target.closest('[data-live-retry]')) loadLive();
  });
  const modelDialogEl = $('#model-dialog');
  if (modelDialogEl) {
    modelDialogEl.addEventListener('close', () => {
      const opener = modelDialogState.opener;
      modelDialogState.opener = null;
      modelDialogState.missionId = '';
      modelDialogState.seat = '';
      if (opener && document.body.contains(opener) && typeof opener.focus === 'function') opener.focus();
    });
    modelDialogEl.addEventListener('click', event => {
      if (event.target === modelDialogEl) closeModelDialog();
    });
  }
  const resultCloseButton = $('#result-close');
  if (resultCloseButton) resultCloseButton.addEventListener('click', closeResult);
  const resultBackdrop = $('#result-backdrop');
  if (resultBackdrop) resultBackdrop.addEventListener('click', closeResult);
  const liveCloseButton = $('#live-close');
  if (liveCloseButton) liveCloseButton.addEventListener('click', closeLive);
  const liveBackdrop = $('#live-backdrop');
  if (liveBackdrop) liveBackdrop.addEventListener('click', closeLive);
  const zoneBackdrop = $('#zone-drawer-backdrop');
  if (zoneBackdrop) zoneBackdrop.addEventListener('click', closeZoneDrawer);
  const liveBody = $('#live-body');
  if (liveBody) {
    liveBody.addEventListener('scroll', () => {
      const near = liveBody.scrollHeight - liveBody.scrollTop - liveBody.clientHeight < 120;
      window._seguindo = near;
      updateJump();
    }, {passive: true});
  }
  const liveDown = $('#live-down');
  if (liveDown) {
    liveDown.addEventListener('click', () => {
      window._seguindo = true;
      const body = $('#live-body');
      const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      body.scrollTo({top: body.scrollHeight, behavior: reduce ? 'auto' : 'smooth'});
      updateJump();
    });
  }
  function setSidebarOpen(open) {
    const isOpen = !!open;
    document.body.classList.toggle('sidebar-open', isOpen);
    const toggle = $('#sidebar-toggle');
    if (toggle) {
      toggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
      toggle.setAttribute('aria-label', isOpen ? 'Fechar menu' : 'Abrir menu');
    }
    const backdrop = $('#sidebar-backdrop');
    if (backdrop) backdrop.hidden = !isOpen;
  }
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && document.body.classList.contains('sidebar-open')) {
      event.preventDefault();
      setSidebarOpen(false);
      return;
    }
    const liveBox = $('#live');
    const resultBox = $('#result-panel');
    const zoneBox = openZoneDrawer ? document.querySelector('[data-zone-drawer="' + openZoneDrawer + '"]') : null;
    const activeBox = resultBox && !resultBox.hidden ? resultBox : (liveBox && !liveBox.hidden ? liveBox : (zoneBox || null));
    if (!activeBox) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      if (activeBox === resultBox) closeResult();
      else if (activeBox === liveBox) closeLive();
      else closeZoneDrawer();
      return;
    }
    if (openZoneDrawer === 'timeline' && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
      event.preventDefault();
      stopTimelineReplay();
      timelineSelect(timelineReplay.index + (event.key === 'ArrowRight' ? 1 : -1));
      return;
    }
    if (event.key === 'Tab') {
      const focusable = $$('button:not([disabled]), summary, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])', activeBox).filter(el => el.offsetParent !== null);
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });

  const sidebarToggle = $('[data-sidebar-toggle], #sidebar-toggle');
  if (sidebarToggle) sidebarToggle.addEventListener('click', () => {
    setSidebarOpen(!document.body.classList.contains('sidebar-open'));
  });
  const sidebarBackdrop = $('#sidebar-backdrop');
  if (sidebarBackdrop) sidebarBackdrop.addEventListener('click', () => setSidebarOpen(false));
  const refreshNow = $('#refresh-now');
  if (refreshNow) refreshNow.addEventListener('click', () => refreshAll());
  const projectSwitcher = $('#project-switcher');
  if (projectSwitcher) projectSwitcher.addEventListener('change', () => {
    if (projectSwitcher.value) location.href = '/projetos/' + encodeURIComponent(projectSwitcher.value);
  });
  function updatePeripheralOverflow() {
    const box = document.querySelector('[data-hrm-peripherals]');
    if (!box) return;
    const more = box.querySelector('[data-periph-more]');
    if (!more) return;
    const overflow = box.scrollHeight > box.clientHeight + 2;
    box.classList.toggle('is-overflow', overflow);
    more.hidden = !overflow;
  }
  window.addEventListener('resize', updatePeripheralOverflow);
  restoreDetails(document);
  restoreMissionFilters();
  updateBacklogSummary();
  applyMissionFilters();
  updatePeripheralOverflow();
  refreshAll();
  loadModelCatalog();
  setInterval(() => { if (!document.hidden) refreshAll(); }, REFRESH_MS);
  setInterval(refreshAgents, 3000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) { refreshAll(); refreshAgents(); }
  });
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    });
  }
  try {
    const savedLive = sessionStorage.getItem('live');
    if (savedLive) {
      try {
        const parsed = JSON.parse(savedLive);
        if (parsed && parsed.mission) openLive(parsed.mission, null, parsed.project || '');
        else openLive(savedLive, null, '');
      } catch (_) {
        openLive(savedLive, null, '');
      }
    }
  } catch (_) {}
})();
"""


SHELL_CSS = r"""
/* casca multi-projeto */
.app-shell{display:grid;grid-template-columns:14rem minmax(0,1fr);min-height:100vh}
.sidebar{position:sticky;top:0;align-self:start;height:100vh;padding:1rem .7rem;
 background:#0b131e;border-right:1px solid var(--line);display:flex;
 flex-direction:column;gap:1rem;z-index:20;overflow-y:auto}
.brand{display:flex;align-items:center;gap:.55rem;text-decoration:none;
 color:var(--text);font-weight:800;padding:.2rem .35rem;line-height:1.15}
.brand-mark{display:inline-flex;width:2rem;height:2rem;border-radius:10px;
 background:linear-gradient(135deg,#2563eb,#10b981);align-items:center;
 justify-content:center;font-size:.72rem;color:#fff;flex:none}
.brand small{display:block;color:var(--muted);font-weight:500;font-size:.7rem;
 letter-spacing:.02em}
.sidebar-label{font-size:.68rem;text-transform:uppercase;letter-spacing:.08em;
 color:var(--muted);padding:0 .45rem;margin-top:.2rem}
.nav-links{display:flex;flex-direction:column;gap:.2rem}
.nav-link{display:flex;align-items:center;gap:.55rem;min-height:2.5rem;
 padding:.5rem .65rem;border-radius:10px;color:var(--muted);text-decoration:none;
 font-size:.88rem;font-weight:600}
.nav-link:hover{background:var(--bg-hover);color:var(--text)}
.nav-link.active{background:#1b2d42;color:#fff}
.nav-icon{width:1.15rem;text-align:center;flex:none;font-size:.95rem}
.nav-badge{margin-left:auto;font-size:.72rem;font-weight:800;border-radius:999px;
 padding:.08rem .45rem;background:var(--warn);color:#fff;min-width:1.35rem;
 text-align:center}
.nav-badge.zero{background:#33475e}
.sidebar-foot{margin-top:auto;padding:.5rem .35rem;font-size:.74rem;
 color:var(--muted);line-height:1.4}
.app-main{min-width:0;padding:0 1rem 2rem}
.app-main .topbar{margin:.75rem 0 1rem}
.topbar-title-label{font-size:1.05rem;margin:0;color:var(--muted);font-weight:600}
.project-switcher{display:flex;align-items:center;gap:.4rem;font-size:.82rem;
 color:var(--muted)}
.project-switcher select{width:auto;min-width:11rem;max-width:16rem;
 padding:.4rem .6rem;border-radius:999px;min-height:2.5rem}
.bottom-nav{display:none}
.page-header{display:flex;flex-wrap:wrap;gap:.75rem 1rem;align-items:flex-start;
 justify-content:space-between;margin-bottom:.85rem}
.page-header h1{font-size:1.5rem;margin:0;font-weight:700;line-height:1.2}
.page-header .eyebrow{text-transform:uppercase;letter-spacing:.08em;
 font-size:.72rem;color:var(--muted);margin:0 0 .2rem}
.page-header .sub{margin:.25rem 0 0;font-size:.875rem;color:var(--muted)}
.page-header-compact{margin:.2rem 0 .35rem;gap:.25rem .75rem;align-items:flex-end}
.page-header-compact h1{font-size:1.2rem}
.page-header-compact .eyebrow{margin-bottom:.08rem}
.page-header-compact .sub{margin-top:.08rem;font-size:.78rem}
.history-filter{display:flex;flex-wrap:wrap;gap:.5rem;align-items:flex-end;margin:0 0 .75rem}
.history-summary{max-width:28rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.history-table td,.history-table th{vertical-align:middle}
@media(max-width:720px){
 .history-table thead{display:none}
 .history-table,.history-table tbody,.history-table tr,.history-table td{display:block;width:100%}
 .history-table tr{border:1px solid var(--line);border-radius:10px;padding:.5rem .6rem;margin-bottom:.5rem;background:var(--bg-elev-2)}
 .history-table td{padding:.2rem 0;border:0}
 .history-summary{max-width:none;white-space:normal}
}
.project-accent{width:.65rem;height:.65rem;border-radius:50%;
 background:var(--project-color,var(--accent));display:inline-block;flex:none}
.overview-grid{display:grid;gap:.85rem}
.project-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));
 gap:.75rem}
.project-card{display:flex;flex-direction:column;gap:.55rem;text-decoration:none;
 color:inherit;background:var(--bg-elev-2);border:1px solid var(--line);
 border-left:4px solid var(--project-color,var(--accent));
 border-radius:var(--radius-sm);padding:.85rem;min-width:0;
 transition:background .15s ease,border-color .15s ease}
.project-card:hover{background:var(--bg-hover);border-color:var(--line-strong);
 border-left-color:var(--project-color,var(--accent))}
.project-card-top{display:flex;gap:.6rem;align-items:center;min-width:0}
.project-monogram{display:inline-flex;align-items:center;justify-content:center;
 width:2.35rem;height:2.35rem;border-radius:10px;background:#0c1420;
 border:1px solid var(--project-color,var(--accent));
 color:var(--project-color,var(--accent));font-weight:800;font-size:.82rem;
 flex:none}
.project-name{font-weight:700;font-size:.98rem;margin:0;overflow-wrap:anywhere}
.project-card .repo-line{font-size:.78rem;color:var(--muted);display:flex;
 flex-wrap:wrap;gap:.35rem .55rem;align-items:center}
.project-card .project-stats{display:flex;flex-wrap:wrap;gap:.35rem;margin-top:auto}
.project-card .status-note{font-size:.78rem;color:var(--muted);margin:0}
.project-card .status-note.warn{color:var(--warn-text)}
.seat-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr));
 gap:.7rem}
.seat-card{display:flex;gap:.7rem;align-items:flex-start;text-align:left;
 background:var(--bg-elev-2);border:1px solid var(--line);
 border-radius:var(--radius-sm);padding:.75rem;color:var(--text);
 cursor:pointer;white-space:normal;min-height:0;font:inherit;width:100%}
.seat-card:hover:not(:disabled){background:var(--bg-hover)}
.seat-card:disabled{cursor:default;opacity:1}
.seat-avatar{width:2.55rem;height:2.55rem;border-radius:12px;display:inline-flex;
 align-items:center;justify-content:center;font-weight:800;background:#0c1420;
 border:2px solid var(--project-color,var(--accent));
 color:var(--project-color,var(--accent));flex:none}
.seat-card.state-working .seat-avatar{animation:bob .5s infinite alternate;
 box-shadow:0 0 18px #4ade8055}
.seat-card.state-dirty .seat-avatar{border-color:#f59e0b;color:#f59e0b;}
.seat-card.state-limited .seat-avatar{border-color:#fbbf24;color:#fbbf24;
 animation:pulse 1.8s ease-in-out infinite alternate}
.seat-card.state-idle .seat-avatar{opacity:.72}
.seat-card.state-error .seat-avatar,.seat-card.state-blocked .seat-avatar{
 border-color:var(--danger);color:var(--danger-text)}
.seat-info{min-width:0;flex:1;display:flex;flex-direction:column;gap:.2rem}
.seat-top{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center}
.seat-top b{font-size:.9rem}
.seat-project{font-size:.7rem;border:1px solid var(--project-color,var(--line-strong));
 color:var(--project-color,var(--muted));border-radius:999px;
 padding:.05rem .4rem;font-weight:700}
.seat-state{font-size:.72rem;font-weight:700;border-radius:999px;
 padding:.08rem .45rem;background:#33475e;color:#e8eef5;white-space:nowrap}
.seat-card.state-working .seat-state{background:var(--success)}
.seat-card.state-limited .seat-state{background:var(--warn)}
.seat-card.state-idle .seat-state{background:#475569}
.seat-card.state-error .seat-state,.seat-card.state-blocked .seat-state{
 background:#991b1b}
.seat-mission{font-family:var(--mono);font-size:.78rem;color:var(--accent-soft);
 overflow-wrap:anywhere}
.seat-meta,.seat-activity{font-size:.78rem;color:var(--muted);
 overflow-wrap:anywhere}
.seat-activity{display:-webkit-box;-webkit-line-clamp:2;
 -webkit-box-orient:vertical;overflow:hidden}
.global-budget-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,11rem),1fr));
 gap:.65rem .9rem;margin-bottom:.7rem}
.attention-global-list{display:flex;flex-direction:column;gap:.55rem;margin:0;
 padding:0;list-style:none}
.attention-global-card{display:flex;flex-wrap:wrap;gap:.55rem .8rem;
 align-items:flex-start;justify-content:space-between;background:var(--bg-elev-2);
 border:1px solid var(--line);border-left:3px solid var(--project-color,var(--accent));
 border-radius:var(--radius-sm);padding:.65rem .75rem}
.attention-global-main{min-width:0;flex:1 1 18rem}
.attention-global-top{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center;
 margin-bottom:.2rem}
.attention-global-card .title{font-weight:700;font-size:.9rem;margin:.1rem 0;
 overflow-wrap:anywhere}
.attention-global-card .summary{margin:.1rem 0;color:var(--muted);
 font-size:.82rem;overflow-wrap:anywhere}
.attention-global-card .actions{display:flex;flex-wrap:wrap;gap:.4rem;
 align-items:center}
.read-only-note{font-size:.76rem;color:var(--muted);font-style:italic}
@media(max-width:900px){
 .app-shell{display:block}
 .sidebar{display:none}
 .app-main{padding:0 .75rem 5.25rem}
 .bottom-nav{display:flex;position:fixed;left:0;right:0;bottom:0;z-index:55;
  background:#0b131e;border-top:1px solid var(--line);
  padding:.3rem .25rem calc(.3rem + env(safe-area-inset-bottom));
  justify-content:space-around;gap:.15rem}
 .bottom-link{flex:1;display:flex;flex-direction:column;align-items:center;
  justify-content:center;gap:.1rem;min-height:3.1rem;padding:.2rem .1rem;
  border-radius:10px;color:var(--muted);text-decoration:none;font-size:.66rem;
  font-weight:600;text-align:center;position:relative}
 .bottom-link.active{color:#fff;background:#1b2d42}
 .bottom-icon{font-size:1rem;line-height:1}
 .bottom-badge{position:absolute;top:.15rem;right:calc(50% - 1.45rem);
  font-size:.6rem;font-weight:800;background:var(--warn);color:#fff;
  border-radius:999px;padding:.02rem .3rem}
 .bottom-badge.zero{display:none}
 .topbar{gap:.55rem}
 .header-actions{width:100%;justify-content:space-between}
 .project-switcher{width:100%}
 .project-switcher select{flex:1;max-width:none;min-width:0}
}

/* Corte E1: sidebar em barra de ícones (720-1199) e menu off-canvas */
.sidebar-toggle{display:none;min-height:2.75rem;min-width:2.75rem;
 padding:.35rem .6rem;font-size:1rem}
#sidebar-backdrop{display:none}
@media(min-width:720px) and (max-width:1199px){
 .app-shell{display:grid;grid-template-columns:4rem minmax(0,1fr)}
 .topbar{flex-wrap:wrap;gap:.5rem}
 .header-actions{width:auto;flex-wrap:wrap;justify-content:flex-start}
 .project-switcher{width:auto}
 .project-switcher select{flex:0 1 auto;max-width:15rem;min-width:9rem}
 .sidebar{display:flex;position:sticky;top:0;align-self:start;height:100vh;
  width:4rem;padding:.75rem .3rem;align-items:center;overflow:visible}
 .sidebar .brand{padding:.2rem;justify-content:center}
 .sidebar .brand > span:not(.brand-mark),.sidebar-label,.sidebar-foot,
 .sidebar .nav-link > span:not(.nav-icon){display:none}
 .sidebar .nav-links{width:100%}
 .sidebar .nav-link{justify-content:center;padding:.5rem .25rem;
  position:relative;min-height:2.75rem}
 .sidebar .nav-badge{position:absolute;top:.15rem;right:.1rem;
  min-width:1.1rem;padding:.02rem .25rem;font-size:.64rem}
 .sidebar .nav-badge.zero{display:none}
 .sidebar-toggle{display:inline-flex}
 .bottom-nav{display:none}
 .app-main{padding:0 .75rem 2rem}
 body.sidebar-open .sidebar{position:fixed;left:0;top:0;bottom:0;width:14rem;
  height:100vh;padding:1rem .7rem;align-items:stretch;overflow-y:auto;
  z-index:80;box-shadow:14px 0 40px #000a}
 body.sidebar-open .sidebar .brand > span:not(.brand-mark){display:block}
 body.sidebar-open .sidebar-label,body.sidebar-open .sidebar-foot{
  display:block}
 body.sidebar-open .sidebar .nav-link{justify-content:flex-start;
  padding:.5rem .65rem}
 body.sidebar-open .sidebar .nav-link > span:not(.nav-icon){display:inline}
 body.sidebar-open .sidebar .nav-badge{position:static;margin-left:auto;
  min-width:1.35rem;padding:.08rem .45rem;font-size:.72rem}
 #sidebar-backdrop:not([hidden]){display:block;position:fixed;inset:0;
  background:rgba(4,8,14,.66);z-index:75}
 body.sidebar-open{overflow:hidden}
}
@media(max-width:720px){
 .sidebar-toggle{display:none}
}

/* Corte E1-B: Piso HRM em grade, 100dvh sem scroll no main (desktop/tablet) */
@media(min-width:720px){
 body[data-page="project"]{height:100dvh;max-height:100dvh;overflow:hidden;padding:0}
 body[data-page="project"] .app-shell{height:100dvh;min-height:0;overflow:hidden}
 body[data-page="project"] .sidebar{height:100dvh}
 body[data-page="project"] .app-main{height:100dvh;min-height:0;overflow:hidden;
  display:flex;flex-direction:column;padding:0 1rem .45rem}
 body[data-page="project"] .app-main .topbar{flex:none;margin:.45rem 0 .3rem}
 body[data-page="project"] .page-header{flex:none;margin-bottom:.4rem;
  gap:.35rem 1rem;align-items:center}
 body[data-page="project"] .page-header h1{font-size:clamp(1.1rem,1.5vw,1.4rem)}
 body[data-page="project"] .page-header .eyebrow{margin:0 0 .05rem}
 body[data-page="project"] .page-header .sub{margin:.12rem 0 0;font-size:clamp(.75rem,.3vw + .68rem,.82rem)}
 body[data-page="project"] #main{flex:1 1 auto;min-height:0;overflow:hidden;
  display:flex;flex-direction:column}
 body[data-page="project"] #scene-region{flex:1 1 auto;min-height:0;
  overflow:hidden;display:flex}
}
.project-room[data-office-first="1"].hrm-floor{display:grid;height:100%;
 min-height:0;max-height:100%;overflow:hidden;flex:1 1 auto;gap:.5rem;
 padding:.5rem .6rem;grid-template-columns:minmax(0,1fr);
 grid-template-rows:auto minmax(0,1fr) auto;
 grid-template-areas:"hud" "rails" "program"}
.hrm-hud{grid-area:hud;margin:0;min-height:0;padding:.25rem .5rem;
 gap:.45rem;flex-wrap:nowrap;overflow:hidden}
.hrm-hud #attention-strip-region{flex:1 1 auto;min-width:0;display:flex;
 align-items:center;overflow:hidden}
.hrm-hud #attention-strip-region .attention-strip{display:flex;
 align-items:center;gap:.4rem;margin:0;padding:0;border:0;
 background:transparent;box-shadow:none;overflow:hidden;min-width:0}
.hrm-hud .hud-usage{flex:0 1 25rem;min-width:9rem;margin-left:auto}
.hrm-rails{grid-area:rails;display:flex;flex-direction:column;min-height:0;
 min-width:0;overflow:hidden;padding:.45rem .55rem;background:var(--bg-elev-2);
 border:1px solid var(--line);border-radius:var(--radius-sm)}
.hrm-region-head{display:flex;justify-content:space-between;align-items:center;
 gap:.4rem;margin:0 0 .3rem;flex:none;min-width:0}
.hrm-region-head h3{font-size:clamp(.75rem,.4vw + .68rem,.82rem);margin:0;
 letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.hrm-floor-grid{flex:1 1 auto;min-height:0;min-width:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(min(100%,9rem),1fr));
 grid-auto-rows:minmax(7.5rem,11.5rem);align-content:start;gap:.45rem;
 padding:.45rem;border-radius:10px;
 position:relative;overflow:hidden;background-color:#111b28;
 background-image:
  linear-gradient(#ffffff0f 1px,transparent 1px),
  linear-gradient(90deg,#ffffff0f 1px,transparent 1px),
  repeating-linear-gradient(0deg,transparent 0 2.2rem,#38bdf812 2.2rem 2.34rem);
 background-size:1.15rem 1.15rem,1.15rem 1.15rem,auto}
.project-room[data-office-first="1"] .hrm-floor-grid.station-floor{height:auto;
 min-height:0;width:auto;margin:0;padding:.45rem;border-radius:10px;
 background-color:#111b28}
.hrm-rails > .delegation-arrows{display:none}
.hrm-worker-tile,.hrm-coordination-tile{position:relative;display:flex;
 flex-direction:column;min-height:0;min-width:0;border:1px solid var(--line);
 border-radius:10px;background:linear-gradient(180deg,#182638d9,#111b28e6);
 padding:.4rem .45rem;overflow:hidden}
.hrm-worker-tile.state-working,.hrm-worker-tile.state-dispatching{
 border-color:#4ade8055;box-shadow:inset 0 0 0 1px #4ade8018}
.hrm-worker-tile.state-limited{border-color:#fbbf2466}
.hrm-worker-tile.state-dirty{border-color:#f59e0b66}
.hrm-coordination-tile{align-items:center;justify-content:center;
 border-color:#fbbf2455;background:radial-gradient(circle at 50% 30%,#2a2355,#111827)}
.hrm-tile-caption{position:absolute;top:.3rem;left:.4rem;font-size:.65rem;
 letter-spacing:.06em;color:#fde68a;font-weight:700}
.hrm-tile-top{display:flex;justify-content:space-between;align-items:center;
 gap:.15rem;min-width:0;flex:none}
.hrm-tile-top .badge{font-size:clamp(.75rem,.25vw + .7rem,.76rem);
 padding:.06rem .26rem}
.hrm-tile-name{font-weight:700;font-size:clamp(.875rem,.4vw + .78rem,.96rem);
 overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.hrm-tile-stage{flex:1 1 auto;min-height:0;display:flex;align-items:center;
 justify-content:center;position:relative}
.hrm-tile-bottom{display:flex;justify-content:space-between;align-items:center;
 gap:.3rem;font-size:clamp(.7rem,.3vw + .65rem,.76rem);color:var(--muted);
 flex:none;min-width:0}
.hrm-tile-model{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hrm-rails .hrm-doll.avatar{position:static!important;transform:none!important;
 left:auto!important;top:auto!important;width:auto;height:auto;display:flex;
 flex-direction:column;align-items:center;justify-content:center;
 padding:0;margin:0;min-height:0;z-index:1}
.hrm-rails .hrm-doll .bubble{position:static;transform:none;margin-bottom:.12rem;
 max-width:100%;font-size:clamp(.7rem,.3vw + .65rem,.76rem);padding:.16rem .4rem}
.hrm-rails .hrm-doll .doll-role{display:none}
.hrm-coordination-tile .coordination-doll{position:static!important;
 transform:none!important;left:auto!important;top:auto!important;width:auto;
 min-width:0;max-width:none;display:flex;flex-direction:column;align-items:center}
.hrm-side{grid-area:side;display:flex;flex-direction:column;gap:.45rem;
 min-height:0;min-width:0;overflow:hidden}
.hrm-program{flex:none;min-width:0;min-height:0;border:1px solid var(--line);
 border-radius:var(--radius-sm);background:var(--bg-elev-2);padding:.4rem .5rem}
.hrm-program .tasks-tv{position:static;width:100%;flex:none;margin:0;z-index:auto}
.hrm-program .tasks-tv .tv-frame{padding:.22rem .38rem}
.hrm-program .tasks-tv .tv-feed{max-height:2.7rem;font-size:clamp(.75rem,.3vw + .69rem,.78rem);
 display:flex;flex-wrap:wrap;gap:.2rem .55rem}
.hrm-program .tasks-tv .tv-foot{font-size:clamp(.75rem,.3vw + .69rem,.76rem);
 margin-top:.12rem;padding-top:.1rem;white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
.hrm-program .tasks-tv .tv-head{font-size:clamp(.75rem,.3vw + .69rem,.78rem)}
.hrm-peripherals{flex:1 1 auto;min-height:0;overflow:auto;margin:0;
 padding:.4rem .5rem;border:1px solid var(--line);border-radius:var(--radius-sm);
 background:var(--bg-elev-2);display:flex;flex-direction:column;
 flex-wrap:nowrap;align-items:stretch;gap:.3rem}
.hrm-peripherals{overflow-x:hidden}
.hrm-peripherals .hrm-region-head{margin-bottom:.12rem}
.hrm-peripheral-buttons{display:grid;grid-template-columns:1fr;gap:.28rem;
 min-width:0}
.hrm-peripheral-buttons .btn{justify-content:space-between;width:100%;
 min-width:0;min-height:2.75rem;padding:.28rem .5rem;
 font-size:clamp(.75rem,.35vw + .68rem,.82rem);white-space:normal;
 text-align:left;line-height:1.15;overflow:hidden}
.hrm-peripheral-buttons .btn .pill{flex:none}
.hrm-peripheral-label{min-width:0;overflow-wrap:anywhere}
.hrm-footer{grid-area:footer;display:flex;align-items:center;flex-wrap:nowrap;
 gap:.5rem;min-width:0;min-height:0;overflow:hidden}
.hrm-footer .room-tags{flex:0 0 auto;min-width:0;overflow:hidden;flex-wrap:nowrap}
.hrm-footer .hrm-meters{flex:0 1 auto}
.hrm-footer .scene-legend{flex:1 1 auto;justify-content:flex-end;margin:0;
 min-width:0;max-width:32rem;overflow:hidden;flex-wrap:nowrap}
.hrm-footer .scene-legend li{white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis;min-width:0}
.project-room.hrm-floor[data-office-first="1"] > .hrm-hud{grid-area:hud}
.project-room.hrm-floor[data-office-first="1"] > .hrm-rails{grid-area:rails}
.project-room.hrm-floor[data-office-first="1"] > .hrm-program-bar{grid-area:program}
.hrm-program-bar{display:flex;align-items:center;min-height:0;overflow:hidden;
 padding:.35rem .55rem;border:1px solid var(--line);border-radius:var(--radius-sm);
 background:var(--bg-elev-2)}
.hrm-program-bar-inner{display:flex;align-items:center;gap:.65rem;min-width:0;
 width:100%;overflow:hidden}
.hrm-program-bar .hrm-program-label{font-size:clamp(.72rem,.35vw + .66rem,.8rem);
 font-weight:700;letter-spacing:.04em;color:var(--muted);white-space:nowrap;flex:none}
.hrm-program-bar .hrm-program-machine{min-width:0;overflow:hidden}
.hrm-mobile-actions{display:none;gap:.5rem;align-items:center;margin:0 0 .45rem}
.hrm-mobile-actions .btn{min-height:2.75rem}
@media(max-width:1199px) and (min-width:720px){
 body[data-page="project"] .app-main{padding:0 .65rem .35rem}
 body[data-page="project"] .app-main .topbar{margin:.3rem 0 .22rem}
 body[data-page="project"] .page-header{margin-bottom:.28rem}
 .project-room[data-office-first="1"].hrm-floor{
  grid-template-columns:minmax(0,1fr) minmax(15rem,16rem);gap:.35rem;
  padding:.35rem .4rem}
 .hrm-hud{flex-wrap:wrap;row-gap:.22rem;padding:.22rem .42rem}
 .hrm-hud #attention-strip-region{flex:1 1 100%}
 .hrm-hud .hud-usage{flex:1 1 100%;min-width:0;margin-left:0}
 .hrm-floor-grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,7.5rem),1fr));
  gap:.3rem;padding:.3rem}
 .hrm-peripheral-buttons{grid-template-columns:repeat(2,minmax(0,1fr))}
 .hrm-peripheral-buttons .btn{min-height:2.75rem;padding:.24rem .4rem;
  font-size:clamp(.75rem,.3vw + .68rem,.8rem)}
 .hrm-program .tasks-tv .tv-feed{max-height:1.9rem;flex-wrap:nowrap;
  overflow:hidden;white-space:nowrap}
 .hrm-program .tasks-tv .tv-foot{display:none}
 .hrm-footer .scene-legend{display:none}
}
@media(max-width:720px){
 body[data-page="project"]{height:auto;max-height:none;overflow:visible}
 .project-room[data-office-first="1"].hrm-floor{display:flex;flex-direction:column;
  height:auto;max-height:none;overflow:visible;padding:.55rem .5rem;gap:.45rem;justify-content:flex-start}
 .hrm-hud{flex-wrap:wrap;row-gap:.25rem;padding:.28rem .42rem}
 .hrm-hud #attention-strip-region{flex:1 1 100%}
 .hrm-hud .hud-usage{flex:1 1 100%;min-width:0;margin-left:0}
 .hrm-side{flex:none;overflow:visible}
 .hrm-program{flex:none}
 .hrm-peripherals{overflow:visible;max-height:none}
 .hrm-peripheral-buttons{grid-template-columns:repeat(2,minmax(0,1fr))}
 .hrm-peripheral-buttons .btn{min-height:2.75rem}
 .hrm-floor-grid{display:none}
 .project-room[data-office-first="1"] .hrm-rails.room-open .hrm-floor-grid.station-floor{
  display:grid;height:auto;min-height:11rem;aspect-ratio:auto;margin-top:.35rem;
  grid-auto-rows:minmax(7rem,auto)}
 .hrm-footer{flex-wrap:wrap;overflow:visible;flex-wrap:wrap}
 .hrm-footer .scene-legend{display:none}
 .hrm-coordination-tile,.hrm-worker-tile{min-height:7rem}
}

/* Corte E2: arte gamificada sobre a grade, comandos, trilhos, recarga e mobile zero-scroll */
.hrm-worker-tile[data-role="diagnostico"]{--hrm-role-col:#38bdf8;--hrm-role-soft:#38bdf81f}
.hrm-worker-tile[data-role="implementacao"]{--hrm-role-col:#a78bfa;--hrm-role-soft:#a78bfa1f}
.hrm-worker-tile[data-role="revisao"]{--hrm-role-col:#fbbf24;--hrm-role-soft:#fbbf241f}
.hrm-worker-tile[data-role="correcao"]{--hrm-role-col:#fb7185;--hrm-role-soft:#fb71851f}
.hrm-worker-tile[data-role="publicacao"]{--hrm-role-col:#34d399;--hrm-role-soft:#34d3991f}
.hrm-worker-tile[data-role="coordenacao"]{--hrm-role-col:#fde68a;--hrm-role-soft:#fde68a1f}
.hrm-worker-tile[data-role="execucao"]{--hrm-role-col:#60a5fa;--hrm-role-soft:#60a5fa1f}
.hrm-worker-tile[data-role="sem_missao"]{--hrm-role-col:#94a3b8;--hrm-role-soft:#94a3b81f}
.hrm-worker-tile{border-top:3px solid var(--hrm-role-col,var(--line))}
.hrm-worker-tile .hrm-tile-bottom .seat-role{background:var(--hrm-role-soft,#1e3a5f);
 color:#f8fafc}
.hrm-worker-tile .hrm-doll.avatar{position:relative!important}
.hrm-worker-tile .hrm-doll .body{background:linear-gradient(135deg,
 var(--hrm-role-col,#5b7fa6),#1e293b)!important}
.hrm-worker-tile .hrm-doll .hair{background:var(--hrm-role-col,#4a3220)}
.hrm-worker-tile .hrm-doll .doll-gear{position:absolute;left:-.2rem;top:.05rem;
 font-size:.72rem;line-height:1;background:#0b1420;
 border:1px solid var(--hrm-role-col,#475569);border-radius:999px;
 padding:.08rem .22rem;z-index:3;pointer-events:none}
.seat-mobile-card[data-mobile-role-key="diagnostico"]{--hrm-role-col:#38bdf8}
.seat-mobile-card[data-mobile-role-key="implementacao"]{--hrm-role-col:#a78bfa}
.seat-mobile-card[data-mobile-role-key="revisao"]{--hrm-role-col:#fbbf24}
.seat-mobile-card[data-mobile-role-key="correcao"]{--hrm-role-col:#fb7185}
.seat-mobile-card[data-mobile-role-key="publicacao"]{--hrm-role-col:#34d399}
.seat-mobile-card[data-mobile-role-key="coordenacao"]{--hrm-role-col:#fde68a}
.seat-mobile-card[data-mobile-role-key="execucao"]{--hrm-role-col:#60a5fa}
.seat-mobile-card[data-mobile-role-key="sem_missao"]{--hrm-role-col:#94a3b8}
.seat-mobile-card{border-left:3px solid var(--hrm-role-col,var(--line))}
.seat-mobile-card .sm-body{background:linear-gradient(135deg,
 var(--hrm-role-col,#5b7fa6),#1e293b)}
.seat-mobile-doll .sm-gear{position:absolute;left:-.15rem;top:-.1rem;
 font-size:.72rem;line-height:1;background:#0b1420;
 border:1px solid var(--hrm-role-col,#475569);border-radius:999px;
 padding:.06rem .18rem}
.hrm-commands{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));
 gap:.28rem;margin:0 0 .3rem;flex:none;min-width:0}
.hrm-command-tile{display:flex;flex-direction:column;gap:.12rem;min-width:0;
 border:1px solid var(--line);border-radius:8px;background:#101a27;
 padding:.25rem .35rem;overflow:hidden}
.cmd-code{font-family:var(--mono);font-size:clamp(.75rem,.35vw + .68rem,.82rem);
 font-weight:800;letter-spacing:.04em;color:var(--accent-soft)}
.cmd-body{display:flex;align-items:baseline;gap:.25rem;min-width:0}
.cmd-count{font-size:clamp(.8rem,.4vw + .7rem,.9rem);line-height:1.05}
.cmd-detail{font-size:clamp(.75rem,.25vw + .68rem,.76rem);color:var(--muted);
 overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.hrm-command-tile.state-active{border-color:#38bdf877;background:#12283a}
.hrm-command-tile.state-queued{border-color:#fbbf2466;background:#221d12}
.hrm-command-tile.state-busy{border-color:#34d39977;background:#102a25}
.hrm-command-tile.state-idle{opacity:.86}
.hrm-floor-grid{position:relative}
.hrm-worker-tile,.hrm-coordination-tile{z-index:1}
.hrm-rail-flow{position:absolute;left:0;right:0;top:50%;height:2px;z-index:2;
 pointer-events:none;overflow:hidden;opacity:.7;
 background:repeating-linear-gradient(90deg,#38bdf855 0 .8rem,transparent .8rem 1.6rem)}
.hrm-rail-pulse{position:absolute;top:-.22rem;left:-2%;width:.55rem;height:.55rem;
 border-radius:50%;background:#38bdf8;box-shadow:0 0 10px #38bdf8;opacity:0;
 animation:hrm-rail-flow 2.6s linear infinite;animation-play-state:paused}
.hrm-rail-pulse:nth-child(2){animation-delay:-.85s;background:#fbbf24;
 box-shadow:0 0 10px #fbbf24}
.hrm-rail-pulse:nth-child(3){animation-delay:-1.7s;background:#34d399;
 box-shadow:0 0 10px #34d399}
.hrm-rail-pulse:nth-child(4){animation-delay:-2.1s;background:#a78bfa;
 box-shadow:0 0 10px #a78bfa}
.hrm-rail-flow[data-rail-active="true"] .hrm-rail-pulse{opacity:1;
 animation-play-state:running}
@keyframes hrm-rail-flow{from{left:-2%}to{left:102%}}
.hrm-meters{display:flex;align-items:center;gap:.5rem;min-width:0;flex:0 1 auto}
.hrm-meter{display:flex;align-items:center;gap:.3rem;min-width:0;
 font-size:clamp(.75rem,.3vw + .68rem,.78rem);color:var(--muted)}
.hrm-meter-label{font-weight:700;color:var(--text);white-space:nowrap}
.hrm-meter-track{width:4.5rem;height:.38rem;border-radius:999px;
 background:#0c1420;border:1px solid var(--line);overflow:hidden;flex:none;
 display:block}
.hrm-meter-fill{display:block;height:100%;background:#34d399}
.hrm-energy.level-warn .hrm-meter-fill{background:#fbbf24}
.hrm-energy.level-over .hrm-meter-fill{background:#f87171}
.hrm-energy.level-unknown .hrm-meter-fill{background:#64748b}
.hrm-cooldown .hrm-meter-fill{background:#38bdf8}
.hrm-meter-value{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
 max-width:11rem}
.hrm-mobile-active{display:none}
.ops-seats{margin-bottom:.6rem}
.ops-seats h4{font-size:.8rem;margin:0 0 .35rem;color:var(--muted);
 text-transform:uppercase;letter-spacing:.05em}
.ops-seat-list{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(min(100%,12rem),1fr));
 gap:.35rem}
@media(prefers-reduced-motion:reduce){
 .hrm-rail-pulse{animation:none!important;opacity:.55!important;
  left:50%!important}
}
@media(max-width:1199px){
 .hrm-footer .room-tags{display:none}
 .hrm-footer .scene-legend{display:none}
 .hrm-footer .hrm-meters{flex:1 1 auto;min-width:0}
 .hrm-footer .hrm-meter-value{max-width:9rem}
}
@media(max-width:720px){
 body[data-page="project"]{height:100dvh;max-height:100dvh;overflow:hidden;
  padding:0}
 body[data-page="project"] .app-shell{height:100dvh;min-height:0;
  overflow:hidden}
 body[data-page="project"] .sidebar{height:100dvh}
 body[data-page="project"] .app-main{height:100dvh;min-height:0;
  overflow:hidden;display:flex;flex-direction:column;
  padding:0 .45rem calc(.35rem + 4.1rem)}
 body[data-page="project"] .app-main .topbar{margin:.25rem 0 .2rem;
  flex:none;flex-wrap:nowrap;gap:.25rem}
 body[data-page="project"] .topbar-title{display:none}
 body[data-page="project"] .header-actions{width:100%;flex-wrap:nowrap;
  gap:.25rem;justify-content:space-between;align-items:center}
 body[data-page="project"] .project-switcher{flex:1 1 auto;min-width:0;
  font-size:.7rem;gap:.2rem}
 body[data-page="project"] .project-switcher select{min-height:2.75rem;
  padding:.15rem .35rem;font-size:.78rem;max-width:100%;min-width:0;
  flex:1 1 auto}
 body[data-page="project"] .conn{font-size:.7rem;padding:.2rem .45rem;
  white-space:nowrap}
 body[data-page="project"] .conn-time{display:none}
 body[data-page="project"] .page-header{display:flex;flex:none;margin:0 0 .2rem;gap:.2rem .5rem;align-items:flex-end}
 body[data-page="project"] .page-header .eyebrow{font-size:.75rem;margin:0}
 body[data-page="project"] .page-header h1{font-size:1rem;margin:0;line-height:1.1}
 body[data-page="project"] .page-header .sub{margin:0;font-size:.8125rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 body[data-page="project"] #main{flex:1 1 auto;min-height:0;overflow:hidden;
  display:flex;flex-direction:column}
 body[data-page="project"] #scene-region{flex:1 1 auto;min-height:0;
  overflow:hidden;display:flex}
 .project-room[data-office-first="1"].hrm-floor{flex:1 1 auto;height:auto;
  min-height:0;max-height:none;overflow:hidden;display:flex;
  flex-direction:column;padding:.28rem .34rem;gap:.24rem}
 .hrm-hud{flex-wrap:nowrap;padding:.18rem .34rem;gap:.28rem;
  min-height:0;overflow:hidden}
 .hrm-hud #attention-strip-region{flex:1 1 auto;min-width:0}
 .hrm-hud .hud-usage{flex:0 1 8.5rem;min-width:0;margin-left:auto}
 .hrm-hud .daily-usage-head span{display:none}
 .hrm-hud .daily-usage-head b{font-size:.75rem}
 .hrm-hud .usage-track{min-width:2.5rem}
 .hrm-hud .attention-strip-head{gap:.25rem}
 .hrm-hud .hud-attention-btn{min-height:2.75rem;padding:.15rem .45rem;
  font-size:.75rem}
 .hrm-rails{flex:0 0 auto;min-height:0;overflow:hidden;padding:.3rem .35rem}
 .hrm-region-head{margin-bottom:.15rem}
 .hrm-region-head h3{font-size:.75rem}
 .hrm-commands{grid-template-columns:repeat(5,minmax(0,1fr));gap:.18rem;
  margin-bottom:.2rem}
 .hrm-command-tile{padding:.16rem .18rem;align-items:center;gap:0;
  border-radius:6px}
 .hrm-commands .cmd-detail{display:none}
 .hrm-commands .cmd-code{font-size:.75rem}
 .hrm-commands .cmd-body{flex-direction:column;align-items:center;gap:0}
 .hrm-commands .cmd-count{font-size:.78rem}
 .hrm-mobile-actions{display:flex;align-items:center;gap:.35rem;
  min-height:2.75rem;padding:.2rem 0;margin-bottom:.25rem;min-width:0}
 .hrm-mobile-actions .btn{min-height:2.75rem;padding:.2rem .55rem;
  flex:1 1 0;min-width:0;font-size:.75rem}
 .hrm-mobile-actions .mobile-room-toggle,.hrm-mobile-actions [data-drawer-open="ops"]{display:inline-flex;align-items:center;justify-content:center;width:auto;margin:0}
 .hrm-mobile-actions [data-drawer-open="ops"]{flex:0 0 auto}
 .seat-mobile-list{display:grid;gap:.28rem;margin:0 0 .2rem}
 .seat-mobile-list .seat-mobile-card:nth-child(n+3){display:none}
 .seat-mobile-card{padding:.3rem .38rem;gap:.35rem;align-items:center}
 .seat-mobile-doll{width:2.1rem}
 .sm-head{width:1.3rem;height:1.3rem}
 .sm-face{left:.13rem;right:.13rem;top:.28rem;bottom:.08rem}
 .sm-body{width:1.7rem;height:1.55rem;font-size:.75rem}
 .sm-prop{font-size:.75rem}
 .seat-mobile-title{font-size:.8rem}
 .seat-mobile-meta{font-size:.75rem;gap:.2rem;line-height:1.15}
 .seat-mobile-actions{gap:.22rem;margin-top:.12rem}
 .seat-mobile-actions .btn{min-height:2.75rem;padding:.18rem .35rem;
  font-size:.75rem;flex:1 1 auto}
 .mobile-room-toggle{min-height:2.75rem;margin:0;padding:.15rem .45rem;
  font-size:.75rem}
 .project-room[data-office-first="1"] .hrm-rails.room-open .hrm-floor-grid.station-floor{
  min-height:8rem;max-height:38vh;overflow:auto}
 .hrm-side{flex:none;gap:.22rem;overflow:visible}
 .hrm-program{padding:.22rem .35rem}
 .hrm-program .hrm-region-head{margin-bottom:.1rem}
 .hrm-program .hrm-region-head h3{font-size:.75rem}
 .hrm-program .tasks-tv .tv-frame{padding:.15rem .28rem}
 .hrm-program .tasks-tv .tv-foot{display:none}
 .hrm-program .tasks-tv .tv-feed{max-height:1.5rem;flex-wrap:nowrap;
  overflow:hidden;white-space:nowrap;font-size:.75rem}
 .hrm-peripherals{padding:.22rem .35rem;flex:none;overflow:visible}
 .hrm-peripherals .hrm-region-head{display:none}
 .hrm-peripheral-buttons{grid-template-columns:repeat(2,minmax(0,1fr));
  gap:.2rem}
 .hrm-peripheral-buttons .btn{min-height:2.75rem;padding:.16rem .35rem;
  font-size:.75rem}
 .hrm-footer{flex-wrap:wrap;gap:.2rem;overflow:hidden;padding-top:.05rem}
 .hrm-footer .room-tags{display:none}
 .hrm-footer .hrm-meters{flex:1 1 100%;gap:.35rem}
 .hrm-footer .scene-legend{display:none}
 .hrm-footer #scene-queue-pill{margin-left:auto;font-size:.7rem;
  padding:.1rem .4rem}
 .hrm-meters .hrm-meter{font-size:.75rem;gap:.22rem;flex:1 1 0;min-width:0}
 .hrm-meters .hrm-meter-label{display:none}
 .hrm-meters .hrm-meter-track{width:2.2rem}
 .hrm-meters .hrm-meter-value{max-width:none;flex:1 1 auto;min-width:0;
  font-size:.75rem}
}
/* Corte E3: motor numerado 01..07, IN/OUT e acabamento visual */
:root{--gap-xs:.2rem;--gap-sm:.35rem;--gap-md:.55rem;--gap-lg:.85rem;
 --radius:14px;--radius-sm:10px;--font-mono:var(--mono)}
.page-header.project-header{display:flex;flex-wrap:nowrap;align-items:center;
 justify-content:space-between;gap:var(--gap-sm);min-height:0;
 margin:0 0 .25rem;padding:0;min-width:0}
.project-breadcrumb{display:flex;align-items:center;gap:var(--gap-xs);
 min-width:0;font-size:clamp(.72rem,.3vw + .66rem,.8rem);color:var(--muted);
 white-space:nowrap;overflow:hidden}
.project-breadcrumb .project-accent{width:.55rem;height:.55rem;flex:none}
.project-breadcrumb .crumb-root,.project-breadcrumb .crumb-name,
.project-breadcrumb .crumb-head{overflow:hidden;text-overflow:ellipsis;
 white-space:nowrap;min-width:0}
.project-breadcrumb .crumb-name{color:var(--text);font-weight:700}
.project-breadcrumb .crumb-head{color:var(--accent-soft);font-weight:700}
.project-breadcrumb .crumb-sep{color:var(--muted);opacity:.6;flex:none}
.project-header .header-building{flex:none;flex-wrap:nowrap;gap:var(--gap-xs);
 min-width:0;overflow:hidden}
.project-header .building-minimap{flex-wrap:nowrap;gap:var(--gap-xs);
 min-width:0;overflow:hidden}
.project-header .building-minimap-rooms{flex-wrap:nowrap;gap:var(--gap-xs);
 min-width:0;overflow:hidden}
.project-header .building-minimap-room{flex:none}
.project-header .building-minimap-label{display:none}
.project-header .header-building .btn{min-height:2rem;padding:.25rem .55rem;
 font-size:.75rem;white-space:nowrap}
.hrm-hud{flex-wrap:nowrap!important;gap:var(--gap-md);align-items:center;
 padding:.26rem .5rem;min-width:0;overflow:hidden}
.hrm-hud #attention-strip-region{flex:1 1 auto;min-width:0;overflow:hidden}
.hrm-hud .hud-usage{flex:1 1 auto;max-width:36rem;min-width:0;overflow:hidden;margin-left:auto}
.hrm-hud .daily-usage-head{display:flex;align-items:baseline;
 gap:var(--gap-xs);min-width:0;overflow:hidden}
.hrm-hud .daily-usage-head span{overflow:hidden;text-overflow:ellipsis;
 white-space:nowrap;min-width:0}
.hrm-hud .usage-track{min-width:0}
.project-room[data-office-first="1"].hrm-floor{
 grid-template-columns:minmax(0,1fr) minmax(15rem,22rem);gap:var(--gap-md);
 padding:.45rem .55rem;min-width:0;min-height:0;overflow:hidden}
.hrm-rails{padding:.42rem .5rem;gap:var(--gap-sm);min-width:0;min-height:0;
 overflow:hidden}
.hrm-side{min-width:0;min-height:0;overflow:hidden;gap:var(--gap-sm)}
.hrm-region-head{gap:var(--gap-sm);min-width:0;margin:0 0 var(--gap-xs)}
.hrm-region-head .pill{flex:none}
.hrm-commands{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));
 gap:var(--gap-sm);margin:0 0 var(--gap-xs);min-width:0;flex:none}
.hrm-command-tile{display:flex;flex-direction:row;align-items:center;
 gap:var(--gap-md);min-width:0;padding:.28rem .4rem;min-height:2.1rem;
 overflow:hidden;border-radius:8px}
.cmd-code{font-family:var(--font-mono);flex:none;line-height:1.1}
.cmd-body{display:flex;align-items:baseline;gap:.2rem;min-width:0;
 flex:1 1 auto;overflow:hidden;line-height:1.1}
.cmd-sep{flex:none;color:var(--muted);opacity:.65}
.cmd-count{flex:none;line-height:1.05;font-variant-numeric:tabular-nums}
.cmd-detail{min-width:0;overflow:hidden;text-overflow:ellipsis;
 white-space:nowrap;line-height:1.1}
.hrm-io{display:flex;align-items:center;gap:var(--gap-sm);
 margin:0 0 var(--gap-xs);flex:none;min-width:0;overflow:hidden}
.hrm-io-block{display:flex;align-items:center;gap:var(--gap-xs);min-width:0;
 flex:1 1 0;min-height:1.9rem;padding:.18rem .45rem;border:1px solid var(--line);
 border-radius:8px;background:#0d1926;color:var(--text);font:inherit;
 font-size:clamp(.68rem,.3vw + .62rem,.75rem);line-height:1.1;
 white-space:nowrap;overflow:hidden;cursor:pointer}
.hrm-io-block:hover{background:var(--bg-hover)}
.hrm-io-block .io-label{font-family:var(--font-mono);font-weight:800;
 color:var(--accent-soft);flex:none}
.hrm-io-block.hrm-in .io-label{color:var(--accent-soft)}
.hrm-io-block.hrm-out .io-label{color:#86efac}
.hrm-io-block .io-meta{display:flex;align-items:center;gap:.2rem;min-width:0;
 overflow:hidden;text-overflow:ellipsis;color:var(--muted)}
.hrm-io-block .io-dot{opacity:.65;flex:none}
.hrm-program{flex:none;padding:.35rem .45rem;min-width:0;min-height:0;
 overflow:hidden}
.hrm-program-machine{display:flex;align-items:center;gap:var(--gap-xs);
 flex-wrap:wrap;min-width:0;margin:0 0 var(--gap-xs)}
.hrm-program-steps{list-style:none;margin:0;padding:0;display:flex;
 flex-wrap:wrap;align-items:center;gap:.14rem;min-width:0;flex:1 1 auto}
.hrm-program-step{display:inline-flex;align-items:center;gap:.1rem;
 padding:.08rem .2rem;border:1px solid var(--line);border-radius:6px;
 background:#0d1723;color:var(--muted);font-family:var(--font-mono);
 font-size:clamp(.55rem,.3vw + .5rem,.64rem);line-height:1.1;
 white-space:nowrap;min-width:0}
.hrm-program-step .step-arrow{margin-left:.12rem;color:var(--muted);
 opacity:.55;font-size:.85em}
.hrm-program-step .step-num{opacity:.7;font-variant-numeric:tabular-nums}
.hrm-program-step .step-label{font-weight:800;letter-spacing:.02em}
.hrm-program-step.is-current{border-color:#fbbf24;background:#3b2a12;
 color:#fef3c7;box-shadow:0 0 0 1px #fbbf2455,0 0 10px #fbbf2440}
.hrm-program-pointer{font-size:.52rem;line-height:1;color:#fbbf24;flex:none;
 animation:hrm-program-pulse 1.8s ease-in-out infinite}
@keyframes hrm-program-pulse{0%,100%{opacity:.55}50%{opacity:1}}
.hrm-program-waiting{font-size:clamp(.62rem,.25vw + .58rem,.68rem);
 color:var(--muted);border:1px dashed var(--line);border-radius:999px;
 padding:.06rem .35rem;white-space:nowrap;flex:none}
.hrm-program .tasks-tv{margin-top:0}
.hrm-program .tasks-tv .tv-feed{max-height:2.2rem;
 font-size:clamp(.72rem,.25vw + .66rem,.76rem)}
.hrm-program .tasks-tv .tv-foot{display:none}
.hrm-worker-tile .hrm-tile-top{gap:var(--gap-xs);min-width:0}
.hrm-worker-tile .hrm-tile-bottom{flex-direction:column;align-items:flex-start;
 justify-content:flex-start;gap:.08rem;min-width:0;line-height:1.15}
.hrm-worker-tile .hrm-tile-bottom .seat-role,
.hrm-worker-tile .hrm-tile-bottom .hrm-tile-model{display:block;width:100%;
 min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
 line-height:1.15}
.hrm-coordination-tile{min-width:0;overflow:hidden}
.hrm-coordination-tile .coordination-doll .coord-plate{display:flex!important;
 flex-direction:row!important;align-items:center;gap:var(--gap-xs);
 white-space:nowrap;max-width:100%;min-width:0}
.hrm-coordination-tile .coord-label,
.hrm-coordination-tile .coord-state-label{font-size:clamp(.62rem,.25vw + .58rem,.7rem);
 line-height:1.15;min-width:0;overflow:hidden;text-overflow:ellipsis;
 white-space:nowrap}
.hrm-coordination-tile .coord-sep{color:var(--muted);opacity:.7;flex:none}
.hrm-coordination-tile .coord-state-label{color:#fde68a}
.hrm-rail-flow{top:calc(.45rem + 5.75rem);height:2px;z-index:0}
.hrm-worker-tile,.hrm-coordination-tile{z-index:1}
.hrm-floor-grid{align-content:start;grid-auto-rows:minmax(7.75rem,10.5rem)}
.hrm-peripherals{flex:1 1 auto;min-height:0;min-width:0;overflow:hidden!important;
 padding:.35rem .45rem;display:flex;flex-direction:column;align-items:stretch;
 gap:var(--gap-xs)}
.hrm-peripheral-buttons{display:grid;grid-template-columns:1fr;
 gap:.22rem;min-width:0;overflow:hidden}
.hrm-peripheral-buttons .btn{min-height:1.95rem;padding:.18rem .45rem;
 font-size:clamp(.7rem,.3vw + .64rem,.77rem);line-height:1.1;
 gap:var(--gap-xs);overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.hrm-peripheral-label{min-width:0;overflow:hidden;text-overflow:ellipsis;
 white-space:nowrap}
.hrm-peripheral-buttons .btn .pill,.hrm-peripheral-buttons .btn .badge{flex:none}
.hrm-periph-more{min-height:2rem;padding:.2rem .45rem;font-size:.72rem}
.hrm-footer{grid-area:footer;display:flex;align-items:center;flex-wrap:nowrap;
 gap:var(--gap-sm);min-width:0;min-height:0;overflow:hidden;white-space:nowrap}
.hrm-footer .room-tags{display:none!important}
.hrm-footer .hrm-meters{display:flex;align-items:center;gap:.25rem;
 flex:0 1 auto;min-width:0;white-space:nowrap;overflow:hidden}
.hrm-meter{display:flex;align-items:center;gap:.25rem;min-width:0;
 white-space:nowrap;line-height:1.15}
.hrm-meter-sep,.hrm-meter-divider{color:var(--muted);opacity:.65;flex:none}
.hrm-meter-track{width:3.2rem;height:.34rem}
.hrm-meter-value{max-width:none;overflow:visible;text-overflow:clip;
 white-space:nowrap;min-width:0}
.hrm-footer .scene-legend{flex:1 1 auto;justify-content:flex-end;margin:0;
 min-width:0;max-width:none;overflow:hidden;flex-wrap:nowrap;gap:.45rem;
 font-size:clamp(.64rem,.25vw + .58rem,.7rem)}
.hrm-footer .scene-legend li{white-space:nowrap;overflow:visible;
 text-overflow:clip;min-width:0}
.hrm-footer .pill{flex:none;border-radius:999px;line-height:1.1;
 padding:.12rem .5rem;font-size:clamp(.66rem,.25vw + .6rem,.72rem)}
@media(prefers-reduced-motion:reduce){
 .hrm-program-pointer{animation:none!important;opacity:.8!important}
}
@media(max-width:1199px) and (min-width:720px){
 body[data-page="project"] .app-main{padding:0 .55rem .3rem}
 .project-header .building-minimap{display:none}
 .hrm-hud{flex-wrap:nowrap;row-gap:0;padding:.22rem .4rem}
 .hrm-hud #attention-strip-region{flex:1 1 auto;min-width:0}
 .hrm-hud .hud-usage{flex:0 1 16rem;min-width:0;margin-left:auto}
 .hrm-hud .daily-usage-head span{display:none}
 .project-room[data-office-first="1"].hrm-floor{
  grid-template-columns:minmax(0,1fr) minmax(15rem,16rem);
  gap:var(--gap-sm);padding:.35rem .4rem}
 .hrm-peripheral-buttons{grid-template-columns:repeat(2,minmax(0,1fr))}
 .hrm-peripheral-buttons .btn{min-height:2rem;padding:.18rem .35rem;
  font-size:.72rem}
 .hrm-program .tasks-tv .tv-feed{max-height:1.6rem;flex-wrap:nowrap;
  overflow:hidden;white-space:nowrap}
 .hrm-footer .scene-legend{display:none}
}
@media(max-width:720px){
 .page-header.project-header{display:none}
 body[data-page="project"] .app-main{padding:0 .45rem calc(.35rem + 4.1rem)}
 .project-room[data-office-first="1"].hrm-floor{display:flex;
  flex-direction:column;padding:.24rem .32rem;gap:.2rem;height:auto;
  min-height:0;max-height:none;overflow:hidden}
 .hrm-hud{flex-wrap:nowrap;row-gap:0;padding:.16rem .3rem;gap:.25rem}
 .hrm-hud .hud-usage{flex:0 1 8.5rem;min-width:0;margin-left:auto}
 .hrm-hud .daily-usage-head span{display:none}
 .hrm-rails{padding:.24rem .32rem;gap:.2rem}
 .hrm-commands{gap:.08rem;margin-bottom:.14rem}
 .hrm-command-tile{flex-direction:row;align-items:center;gap:.3rem;
  padding:.08rem .06rem;min-height:2.2rem}
 .hrm-commands .cmd-detail{display:none}
 .hrm-commands .cmd-code{font-size:.6rem;letter-spacing:0}
 .hrm-commands .cmd-body{flex-direction:row;align-items:baseline;gap:.1rem;
  flex:1 1 auto;min-width:0}
 .hrm-commands .cmd-sep{display:none}
 .hrm-commands .cmd-count{font-size:.68rem}
 .hrm-io{gap:.2rem;margin-bottom:.16rem}
 .hrm-io-block{min-height:2.75rem;padding:.16rem .3rem;font-size:.7rem;
  gap:.18rem}
 .hrm-program{padding:.18rem .34rem}
 .hrm-program-machine{margin-bottom:.14rem;gap:.16rem}
 .hrm-program-steps{gap:.12rem}
 .hrm-program-step{padding:.06rem .14rem;font-size:.62rem;gap:.08rem}
 .hrm-program-step .step-arrow{margin-left:.08rem;font-size:.8em}
 .hrm-program-waiting{font-size:.62rem;padding:.04rem .28rem}
 .hrm-program .tasks-tv{display:none}
 .hrm-program .tasks-tv .tv-frame{padding:.08rem .25rem}
 .hrm-program .tasks-tv .tv-head{display:none}
 .hrm-program .tasks-tv .tv-feed{max-height:1.25rem;font-size:.68rem}
 .seat-mobile-card{padding:.2rem .34rem;gap:.3rem;align-items:center}
 .seat-mobile-main{gap:.12rem}
 .seat-mobile-title{font-size:.78rem;line-height:1.1}
 .seat-mobile-meta{font-size:.72rem;line-height:1.08;gap:.15rem}
 .seat-mobile-actions{gap:.18rem;margin-top:.05rem}
 .seat-mobile-actions .btn{min-height:2.75rem;padding:.12rem .3rem;
  font-size:.72rem}
 .hrm-side{flex:none;gap:.18rem;overflow:visible}
 .hrm-peripherals{padding:.18rem .34rem;overflow:visible!important;flex:none}
 .hrm-peripherals .hrm-region-head{display:none}
 .hrm-peripheral-buttons{grid-template-columns:repeat(2,minmax(0,1fr));
  gap:.18rem}
 .hrm-peripheral-buttons .btn{min-height:2.75rem;padding:.14rem .32rem;
  font-size:.74rem}
 .hrm-footer{flex-wrap:nowrap;gap:.18rem;overflow:hidden;
  padding-top:.05rem;white-space:nowrap;justify-content:space-between}
 .hrm-footer .room-tags,.hrm-footer .scene-legend{display:none}
 .hrm-footer .hrm-meters{flex:1 1 auto;gap:.12rem;min-width:0;
  overflow:hidden}
 .hrm-footer .hrm-meter{font-size:.64rem;gap:.1rem;flex:0 1 auto;
  min-width:0}
 .hrm-meters .hrm-meter-label{display:none}
 .hrm-meters .hrm-meter-track{width:1.8rem}
 .hrm-meters .hrm-meter-value{max-width:none;overflow:hidden;
  text-overflow:ellipsis;min-width:0;font-size:.64rem}
 .hrm-footer #scene-queue-pill{margin-left:0;font-size:.6rem;
  padding:.08rem .3rem;flex:none}
}

/* Corte E4: palco isométrico restaurado + moldura HRM + matriz estreita */
.hrm-palco-frame-band{display:flex;align-items:center;justify-content:space-between;
 gap:var(--gap-sm);width:min(100%,92vh);max-width:100%;margin:0 auto var(--gap-xs);
 padding:.14rem .45rem;border:1px solid var(--line);border-radius:8px;
 background:#0d1724;min-width:0;flex:none;overflow:hidden;white-space:nowrap}
.hrm-palco-frame-title{font-size:clamp(.6rem,.25vw + .56rem,.68rem);font-weight:800;
 letter-spacing:.06em;color:var(--muted);flex:none}
.hrm-palco-tags{display:flex;align-items:center;gap:var(--gap-sm);min-width:0;
 overflow:hidden}
.hrm-palco-tag{font-size:clamp(.62rem,.25vw + .58rem,.7rem);color:var(--muted);
 white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.hrm-floor-grid.hrm-stage{display:block;position:relative;width:min(100%,92vh);
 max-width:100%;aspect-ratio:760/380;height:auto;min-height:0;max-height:none;
 flex:0 1 auto;margin:0 auto;padding:0;overflow:hidden;border-radius:10px;
 border:1px solid var(--line);background:#0e1a28;align-content:initial;
 grid-auto-rows:initial}
.project-room[data-office-first="1"] .hrm-floor-grid.hrm-stage{display:block;
 width:min(100%,92vh);aspect-ratio:760/380;height:auto;min-height:0;
 max-height:none;padding:0;margin:0 auto;overflow:hidden;background:#0e1a28}
.hrm-stage .hrm-room-svg{position:absolute;inset:0;width:100%;height:100%;
 display:block;z-index:0}
.hrm-stage .hrm-palco-overlay{position:absolute;inset:0;z-index:1;
 pointer-events:none}
.hrm-stage .hrm-palco-overlay > *{pointer-events:auto}
.hrm-stage .hrm-palco-overlay .hrm-rail-flow,
.hrm-stage .hrm-palco-overlay .hrm-rail-flow *{pointer-events:none}
.hrm-stage .hrm-rail-flow{left:4%;right:4%;top:88%;height:4px;z-index:1;
 opacity:0;border-radius:999px;transition:opacity .2s ease;
 background:repeating-linear-gradient(90deg,#38bdf855 0 .8rem,transparent .8rem 1.6rem)}
.hrm-stage .hrm-rail-flow[data-rail-active="true"]{opacity:.85}
.hrm-stage .hrm-rail-flow[data-rail-active="true"] .hrm-rail-pulse{opacity:1;
 animation-play-state:running}
.hrm-stage .hrm-rail-pulse{top:-.14rem;width:.5rem;height:.5rem}
.hrm-stage .hrm-palco-overlay .delegation-arrows{position:absolute;inset:0;
 width:100%;height:100%;z-index:2}
.hrm-stage .hrm-coordination-tile{position:absolute;left:50%;top:20%;
 transform:translate(-50%,-50%);width:auto;height:auto;min-height:0;max-width:42%;
 padding:0;margin:0;border:0;background:transparent;box-shadow:none;
 display:flex;align-items:center;justify-content:center;overflow:visible;
 z-index:3;min-width:0}
.hrm-stage .hrm-coordination-tile .coordination-doll{position:static!important;
 transform:none!important;left:auto!important;top:auto!important;width:auto;
 min-width:0;max-width:none;display:flex;flex-direction:column;align-items:center}
.hrm-stage .hrm-coordination-tile .coordination-doll .coord-plate{
 display:flex!important;flex-direction:row!important;align-items:center;
 justify-content:center;gap:var(--gap-xs);white-space:nowrap;max-width:100%;
 min-width:0;background:#111827f2;border:1px solid #fbbf2499;border-radius:7px;
 padding:.14rem .45rem;box-shadow:0 2px 8px #0008}
.hrm-stage .hrm-coordination-tile .coordination-doll .coord-head{width:22px;
 height:22px}
.hrm-stage .hrm-coordination-tile .coordination-doll .coord-body{width:32px;
 height:28px;line-height:28px;font-size:.82rem}
.hrm-stage .hrm-coordination-tile .coordination-doll .coord-crown{font-size:.64rem}
.hrm-stage .hrm-coordination-tile .coord-label,
.hrm-stage .hrm-coordination-tile .coord-state-label{
 font-size:clamp(.62rem,.25vw + .58rem,.7rem);line-height:1.15;min-width:0;
 overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
 text-shadow:none}
.hrm-stage .hrm-coordination-tile .coord-label{color:#ede9fe}
.hrm-stage .hrm-coordination-tile .coord-sep{color:var(--muted);opacity:.7;flex:none}
.hrm-stage .hrm-coordination-tile .coord-state-label{color:#fde68a}
.hrm-stage .hrm-iso-seat{position:absolute;left:var(--seat-x,50%);
 top:var(--seat-y,86%);transform:translate(-50%,-100%);
 width:clamp(6.2rem,22%,9.6rem);min-width:0;max-width:9.6rem;height:auto;
 min-height:0;padding:.26rem .3rem .3rem;border-radius:9px;
 border:1px solid var(--line);border-top:3px solid var(--hrm-role-col,var(--line));
 border-bottom:4px solid #a9743f;background:#0e1826e6;
 box-shadow:0 6px 16px #0007;display:flex;flex-direction:column;gap:.14rem;
 overflow:clip;z-index:4;line-height:1.12}
.hrm-stage .hrm-iso-seat .hrm-tile-top{gap:var(--gap-xs);min-width:0;flex:none}
.hrm-stage .hrm-iso-seat .hrm-tile-name{font-size:clamp(.68rem,.28vw + .62rem,.78rem);
 min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hrm-stage .hrm-iso-seat .hrm-tile-top .badge{font-size:clamp(.6rem,.25vw + .55rem,.68rem);
 padding:.04rem .24rem;flex:none}
.hrm-stage .hrm-iso-seat .hrm-tile-stage{flex:0 0 auto;height:2.8rem;
 min-height:0;display:flex;align-items:center;justify-content:center;
 overflow:hidden;position:relative;padding:0}
.hrm-stage .hrm-iso-seat .hrm-doll.avatar{position:relative!important;
 display:flex;flex-direction:column;align-items:center;justify-content:center;
 padding:0;margin:0;min-height:0;left:auto!important;top:auto!important;
 transform:none!important;scale:.62;transform-origin:center center;z-index:2}
.hrm-stage .hrm-iso-seat .hrm-doll .bubble{position:static;transform:none;
 margin-bottom:.1rem;max-width:100%;font-size:clamp(.58rem,.22vw + .54rem,.66rem);
 padding:.08rem .28rem}
.hrm-stage .hrm-iso-seat .hrm-doll .doll-role{display:none}
.hrm-stage .hrm-iso-seat .hrm-doll .doll-gear{position:absolute;left:-.2rem;
 top:.05rem;font-size:.66rem;line-height:1;background:#0b1420;
 border:1px solid var(--hrm-role-col,#475569);border-radius:999px;
 padding:.05rem .18rem;z-index:3;pointer-events:none}
.hrm-stage .hrm-iso-seat .hrm-tile-bottom{flex-direction:column;align-items:flex-start;
 justify-content:flex-start;gap:.04rem;min-width:0;line-height:1.12;flex:none}
.hrm-stage .hrm-iso-seat .hrm-tile-bottom .seat-role,
.hrm-stage .hrm-iso-seat .hrm-tile-bottom .hrm-tile-model,
.hrm-stage .hrm-iso-seat .hrm-tile-cooldown{display:block;width:100%;
 min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
 line-height:1.12}
.hrm-stage .hrm-iso-seat .hrm-tile-bottom .seat-role{
 font-size:clamp(.62rem,.25vw + .57rem,.7rem);color:#f8fafc}
.hrm-stage .hrm-iso-seat .hrm-tile-bottom .hrm-tile-model,
.hrm-stage .hrm-iso-seat .hrm-tile-cooldown{
 font-size:clamp(.56rem,.22vw + .52rem,.64rem);color:var(--muted)}
.hrm-stage .hrm-iso-seat .hrm-tile-cooldown{color:#fde68a}
@media(min-height:900px){
 .hrm-palco-frame-band,.hrm-floor-grid.hrm-stage,
 .project-room[data-office-first="1"] .hrm-floor-grid.hrm-stage{
  width:min(100%,112vh)}
}
@media(max-width:1199px) and (min-width:720px){
 .hrm-floor-grid.hrm-stage,
 .project-room[data-office-first="1"] .hrm-floor-grid.hrm-stage{
  width:min(100%,92vh);max-width:100%;margin:auto}
 .hrm-palco-frame-band{width:min(100%,92vh);max-width:100%;margin:0 auto var(--gap-xs)}
 .hrm-stage .hrm-iso-seat{width:clamp(5.8rem,21%,8.2rem);max-width:8.2rem;
  padding:.22rem .24rem .24rem;gap:.1rem}
 .hrm-stage .hrm-iso-seat .hrm-tile-stage{height:2.6rem}
 .hrm-stage .hrm-iso-seat .hrm-doll.avatar{scale:.58}
 .hrm-stage .hrm-coordination-tile{top:22%;max-width:46%}
}
@media(max-width:720px){
 .hrm-palco-frame-band{display:none;width:100%;margin:.1rem 0;
  padding:.08rem .28rem}
 .hrm-palco-frame-title{display:none}
 .hrm-floor-grid.hrm-stage,
 .project-room[data-office-first="1"] .hrm-floor-grid.hrm-stage{
  display:none;width:100%;max-width:100%;aspect-ratio:760/380;height:auto;
  min-height:0;max-height:none;margin:.12rem 0 0;padding:0;overflow:hidden}
 .hrm-rails.room-open .hrm-palco-frame-band{display:flex}
 .hrm-rails.room-open .hrm-floor-grid.hrm-stage,
 .project-room[data-office-first="1"] .hrm-rails.room-open .hrm-floor-grid.hrm-stage{
  display:block;width:100%;height:auto;min-height:0;max-height:none;
  aspect-ratio:760/380;flex:0 0 auto;overflow:hidden;margin:.12rem 0 0}
 .hrm-rails.room-open .seat-mobile-list{display:none}
 .hrm-stage .hrm-iso-seat{top:94%;width:26%;max-width:none;padding:.12rem .16rem .14rem;
  border-radius:7px;border-bottom-width:3px;gap:.06rem}
 .hrm-stage .hrm-iso-seat .hrm-tile-top{gap:.08rem}
 .hrm-stage .hrm-iso-seat .hrm-tile-name{font-size:.56rem}
 .hrm-stage .hrm-iso-seat .hrm-tile-top .badge{font-size:.5rem;padding:.02rem .12rem}
 .hrm-stage .hrm-iso-seat .hrm-tile-stage{height:2rem}
 .hrm-stage .hrm-iso-seat .hrm-doll.avatar{scale:.46}
 .hrm-stage .hrm-iso-seat .hrm-doll .bubble{font-size:.5rem;padding:.04rem .18rem}
 .hrm-stage .hrm-iso-seat .hrm-tile-bottom .seat-role{font-size:.54rem}
 .hrm-stage .hrm-iso-seat .hrm-tile-bottom .hrm-tile-model,
 .hrm-stage .hrm-iso-seat .hrm-tile-cooldown{font-size:.48rem}
 .hrm-stage .hrm-coordination-tile{top:25%;max-width:42%}
 .hrm-stage .hrm-coordination-tile .coord-label,
 .hrm-stage .hrm-coordination-tile .coord-state-label{font-size:.5rem}
 .hrm-stage .hrm-coordination-tile .coordination-doll .coord-plate{
  padding:.02rem .16rem;gap:.08rem}
 .hrm-stage .hrm-coordination-tile .coordination-doll .coord-head{width:14px;
  height:14px}
 .hrm-stage .hrm-coordination-tile .coordination-doll .coord-body{width:22px;
  height:18px;line-height:18px;font-size:.58rem}
 .hrm-stage .hrm-coordination-tile .coordination-doll .coord-crown{font-size:.46rem}
 .seat-mobile-actions{display:grid!important;grid-template-columns:repeat(3,1fr);
  gap:0!important;margin-top:.08rem!important;border-radius:9px;overflow:hidden;
  border:1px solid var(--line)}
 .seat-mobile-actions .btn{min-height:2.2rem!important;padding:.12rem .18rem!important;
  font-size:.66rem!important;border-radius:0!important;border:0!important;
  border-right:1px solid var(--line)!important;gap:.15rem!important}
 .seat-mobile-actions .btn:last-child{border-right:0!important}
 .seat-mobile-actions .btn::before{font-size:.66rem;line-height:1}
 .seat-mobile-actions .btn[data-model-action="seat"]::before{content:"⚙"}
 .seat-mobile-actions .btn[data-live-mission]::before{content:"▶"}
 .seat-mobile-actions .btn:not([data-live-mission])::before{content:"▶";opacity:.45}
 .seat-mobile-actions .btn[data-seat-open]::before{content:"▤"}
 .hrm-rails.room-open .mobile-room-toggle{border-color:var(--accent-soft)}
}

@media(min-width:720px) and (max-width:1199px) and (min-height:900px){
 .project-room[data-office-first="1"].hrm-floor{
  grid-template-columns:minmax(0,1fr);
  grid-template-areas:"hud" "rails" "side" "footer";
  grid-template-rows:auto minmax(0,1fr) auto auto;gap:var(--gap-sm)}
 .hrm-side{flex-direction:row;flex:none;min-height:0;height:auto;
  align-items:stretch;overflow:hidden;gap:var(--gap-sm)}
 .hrm-program,.hrm-peripherals{flex:1 1 0;min-width:0}
 .hrm-peripheral-buttons{grid-template-columns:repeat(2,minmax(0,1fr))}
 .hrm-floor-grid.hrm-stage,
 .project-room[data-office-first="1"] .hrm-floor-grid.hrm-stage{
  width:min(100%,112vh);margin:0 auto}
 .hrm-palco-frame-band{width:min(100%,112vh);margin:0 auto var(--gap-xs)}
}

"""


_SEAT_STATE_LABELS = {
    "working": "Executando",
    "dispatching": "Iniciando",
    "limited": "Limite do modelo",
    "idle": "Ocioso",
    "paused": "Pausado",
    "blocked": "Bloqueado",
    "error": "Erro",
    "asking": "Pergunta",
    "dirty": "Worktree suja",
}


def _format_duration(seconds) -> str:
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return ""
    if total < 60:
        return f"{total}s"
    minutes, sec = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m {sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def _format_age(seconds) -> str:
    if seconds is None:
        return ""
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return ""
    if total < 60:
        return "agora"
    if total < 3600:
        return f"há {total // 60} min"
    if total < 86400:
        return f"há {total // 3600} h"
    return f"há {total // 86400} d"


def _seat_meta_text(seat: dict) -> str:
    parts = []
    if seat.get("model"):
        parts.append(str(seat["model"]))
    if seat.get("attempt") is not None:
        parts.append(f"tent. {seat['attempt']}")
    if seat.get("elapsed_seconds") is not None:
        parts.append(_format_duration(seat["elapsed_seconds"]))
    return " · ".join(parts)


def _seat_card_html(seat: dict) -> str:
    state = str(seat.get("state") or "idle")
    state = state if state in _SEAT_STATE_LABELS else "idle"
    state_label = _SEAT_STATE_LABELS[state]
    pid = str(seat.get("project_id") or "")
    sid = str(seat.get("id") or "")
    color = str(seat.get("project_color") or "#3b82f6")
    mission_id = str(seat.get("mission_id") or "")
    live = bool(seat.get("live_available") and mission_id)
    disabled = "" if live else " disabled"
    live_attr = (f' data-live-mission="{_esc(mission_id)}"'
                 if live else "")
    if live:
        aria = f' aria-label="Abrir sessão ao vivo de {_esc(mission_id)}"'
        title = f' title="{_esc(mission_id)}"'
    else:
        aria = f' aria-label="{_esc(seat.get("label") or sid)} — {_esc(state_label)}"'
        title = f' title="{_esc(state_label)}"'
    meta = _seat_meta_text(seat)
    activity = str(seat.get("text") or state_label)
    meta_hidden = "" if meta else " hidden"
    return (
        f'<button type="button" class="seat-card state-{state}" '
        f'data-seat-id="{_esc(sid)}" data-project-id="{_esc(pid)}" '
        f'data-mission="{_esc(mission_id)}" style="--project-color:{_esc(color)}"'
        f'{live_attr}{aria}{title}{disabled}>'
        f'<span class="seat-avatar" data-seat-avatar aria-hidden="true">{_esc(sid[7:] if sid.startswith("worker-") else sid)}</span>'
        f'<span class="seat-info"><span class="seat-top">'
        f'<b data-seat-name>{_esc(seat.get("label") or sid)}</b>'
        f'<span class="seat-project" data-seat-project>'
        f'{_esc(seat.get("project_monogram") or pid)}</span>'
        f'<span class="seat-state" data-seat-state>{_esc(state_label)}</span>'
        f'</span><span class="seat-mission mono" data-seat-mission>'
        f'{_esc(mission_id or "sem missão ativa")}</span>'
        f'<span class="seat-meta" data-seat-meta{meta_hidden}>{_esc(meta)}</span>'
        f'<span class="seat-activity" data-seat-activity>{_esc(activity)}</span>'
        f'</span></button>')


def _seat_grid_html(seats: list[dict], empty_text: str = "Nenhum assento configurado.") -> str:
    if not seats:
        return f'<p class="empty">{_esc(empty_text)}</p>'
    return '<div class="seat-grid" id="seat-grid">' + "".join(
        _seat_card_html(seat) for seat in seats) + "</div>"


def _project_card_html(summary: dict) -> str:
    repo = summary.get("repo") or {}
    auto = summary.get("automation") or {}
    availability = summary.get("availability") or {}
    color = summary.get("color") or "#3b82f6"
    repo_bits = []
    if repo.get("branch"):
        repo_bits.append(f'<span class="mono">{_esc(repo["branch"])}</span>')
    if repo.get("dirty") is not None:
        dirty = repo.get("dirty")
        repo_bits.append("árvore limpa" if dirty == 0 else _pt_plural(int(dirty), "alteração", "alterações"))
    if repo.get("last_commit"):
        commit = repo["last_commit"]
        sha = str(commit.get("sha") or "")
        date = str(commit.get("date") or "")[:10]
        repo_bits.append(f'<span class="mono">{_esc(sha)}</span> {_esc(date)}')
    stats = []
    if not auto.get("configured"):
        stats.append('<span class="pill">somente leitura</span>')
    else:
        paused = bool(auto.get("paused"))
        stats.append(f'<span class="pill {"warn" if paused else "ok"}">'
                     f'{"Fila pausada" if paused else "Fila ativa"}</span>')
        stats.append(f'<span class="pill">{int(auto.get("active_seats") or 0)} ativo(s)</span>')
        pending = int(auto.get("pending_attention") or 0)
        if pending:
            stats.append(f'<span class="pill warn">{pending} atenção</span>')
    if repo.get("open_prs") is not None:
        n_prs = int(repo["open_prs"])
        stats.append(f'<span class="pill">{_pt_plural(n_prs, "PR", "PRs")}</span>')
    if repo.get("open_issues") is not None:
        n_issues = int(repo["open_issues"])
        stats.append(f'<span class="pill">{_pt_plural(n_issues, "issue", "issues")}</span>')
    note = ""
    if not availability.get("ok"):
        note = (f'<p class="status-note warn">⚠️ '
                f'{_esc(availability.get("reason") or "indisponível")}</p>')
    elif not auto.get("configured"):
        note = (f'<p class="status-note">ℹ️ '
                f'{_esc(availability.get("reason") or "automação não configurada")}</p>')
    return (
        f'<a class="project-card" href="/projetos/{_esc(summary["id"])}" '
        f'style="--project-color:{_esc(color)}">'
        f'<div class="project-card-top"><span class="project-monogram">'
        f'{_esc(summary.get("monogram") or "P")}</span>'
        f'<div><p class="project-name">{_esc(summary["name"])}</p>'
        f'<div class="repo-line">{"".join(f"<span>{b}</span>" for b in repo_bits)}</div>'
        f'</div></div>{note}'
        f'<div class="project-stats">{"".join(stats)}</div></a>')


def _attention_global_card(item: dict) -> str:
    color = item.get("project_color") or "#3b82f6"
    pid = item.get("project_id") or ""
    kind = item.get("kind") or ""
    kind_class = ("model_limited" if kind in ("model_limited", "escalation")
                  else "running")
    target = item.get("target") or {}
    actions = item.get("actions") or []
    action_html = []
    if "approve" in actions and target.get("file"):
        confirm = (f"Aprovar a proposta {item.get('mission_id') or ''} "
                   f"({item.get('title') or ''}) e enfileirar a missão?")
        action_html.append(
            f'<form method="post" action="/approve" '
            f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
            f'<input type="hidden" name="project" value="{_esc(pid)}">'
            f'<input type="hidden" name="file" value="{_esc(target["file"])}">'
            f'<button type="submit" class="btn btn-sm">Aprovar</button></form>')
    if "merge" in actions and target.get("pr_url"):
        pr_url = str(target["pr_url"])
        action_html.append(
            f'<a class="btn btn-sm btn-secondary" href="{_esc(pr_url)}" '
            f'target="_blank" rel="noopener">Abrir PR</a>')
        confirm = f"Fazer merge do PR {pr_url}?"
        action_html.append(
            f'<form method="post" action="/merge" '
            f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
            f'<input type="hidden" name="project" value="{_esc(pid)}">'
            f'<input type="hidden" name="pr_url" value="{_esc(pr_url)}">'
            f'<button type="submit" class="btn btn-sm btn-success">Fazer merge</button>'
            f'</form>')
    if "resume" in actions and target.get("mission_id"):
        mid = str(target["mission_id"])
        confirm = _resume_confirm(mid)
        action_html.append(
            f'<form method="post" action="/resume-mission" '
            f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
            f'<input type="hidden" name="project" value="{_esc(pid)}">'
            f'<input type="hidden" name="mission_id" value="{_esc(mid)}">'
            f'<button type="submit" class="btn btn-sm btn-warn">Retomar</button>'
            f'</form>')
    if "discard" in actions and target.get("mission_id"):
        mid = str(target["mission_id"])
        confirm = (f"Descartar a missão {mid}? Ela será encerrada sem "
                   "resultado e não será reexecutada.")
        action_html.append(
            f'<form method="post" action="/discard-mission" '
            f'data-confirm="{_esc(confirm)}" data-confirm-kind="danger">'
            f'<input type="hidden" name="project" value="{_esc(pid)}">'
            f'<input type="hidden" name="mission_id" value="{_esc(mid)}">'
            f'<button type="submit" class="btn btn-sm btn-danger fechar">Descartar</button>'
            f'</form>')
    if "forward" in actions and target.get("intent_id"):
        intent_id = str(target["intent_id"])
        confirm = (
            f"Encaminhar a intenção {intent_id} ao coordenador? O "
            "coordenador gerará uma proposta na Mesa de Decisões; nada "
            "será enfileirado sem aprovação humana separada.")
        action_html.append(
            f'<form method="post" action="/mentor-forward" '
            f'data-confirm="{_esc(confirm)}" data-confirm-kind="">'
            f'<input type="hidden" name="project" value="{_esc(pid)}">'
            f'<input type="hidden" name="intent_id" '
            f'value="{_esc(intent_id)}">'
            '<button type="submit" class="btn btn-sm">Encaminhar</button>'
            '</form>')
    if kind == "question":
        action_html.append(
            f'<a class="btn btn-sm btn-secondary" '
            f'href="/projetos/{_esc(pid)}">Responder no projeto</a>')
    if not action_html:
        reason = item.get("summary") or "ação indisponível"
        action_html.append(
            f'<span class="read-only-note">Somente leitura — {_esc(reason)}</span>')
    age = _format_age(item.get("age_seconds"))
    age_html = f'<span class="hint">{_esc(age)}</span>' if age else ""
    summary = str(item.get("summary") or "")
    summary_html = f'<p class="summary">{_esc(summary)}</p>' if summary else ""
    return (
        f'<li class="attention-global-card" style="--project-color:{_esc(color)}">'
        f'<div class="attention-global-main"><div class="attention-global-top">'
        f'<a class="seat-project" href="/projetos/{_esc(pid)}">'
        f'{_esc(item.get("project_monogram") or pid)} · {_esc(item.get("project_name") or pid)}</a>'
        f'<span class="badge {kind_class}">{_esc(item.get("kind_label") or kind)}</span>'
        f'{age_html}'
        f'</div><p class="title">{_esc(item.get("title") or "")}</p>'
        f'{summary_html}'
        f'</div><div class="actions">{"".join(action_html)}</div></li>')


def _attention_global_list_html(items: list[dict], limit: int | None = None) -> str:
    shown = items if limit is None else items[:limit]
    if not shown:
        return '<p class="empty">Nada aguardando decisão agora.</p>'
    return ('<ul class="attention-global-list">' +
            "".join(_attention_global_card(item) for item in shown) + "</ul>")


def _global_budget_html(budget: dict) -> str:
    usage = budget.get("usage") if isinstance(budget, dict) else None
    limits = (budget.get("limits") if isinstance(budget, dict) else None) or {}
    cycle = (budget.get("cycle") if isinstance(budget, dict) else None) or {}
    if not usage:
        return ('<section class="panel"><div class="section-head">'
                '<h2>Orçamento compartilhado</h2></div>'
                '<p class="empty">Sem dados de orçamento disponíveis.</p></section>')
    missions_value = usage.get("missions") or 0
    missions_limit = limits.get("missions") or 0
    tokens_value = usage.get("tokens") or 0
    tokens_limit = limits.get("tokens") or 0
    paid_value = usage.get("paid_cost") or 0
    paid_limit = limits.get("paid_cost") or 0
    meters = [
        _meter("Missões hoje", missions_value, missions_limit,
               f"{_fmt_int_br(missions_value)} / {_fmt_int_br(missions_limit) if missions_limit else '—'}",
               f"{_fmt_int_br(missions_value)} de {_fmt_int_br(missions_limit)} missões hoje"),
        _meter("Tokens", tokens_value, tokens_limit,
               f"{_compact_tokens(tokens_value)} / {_compact_tokens(tokens_limit) if tokens_limit else '—'}",
               f"{_fmt_int_br(tokens_value)} de {_fmt_int_br(tokens_limit)} tokens"),
        _meter("Pago", paid_value, paid_limit,
               f"{_fmt_brl(paid_value)} / {_fmt_brl(paid_limit) if paid_limit else '—'}",
               f"{_fmt_brl(paid_value)} de {_fmt_brl(paid_limit)} pagos"),
    ]
    chips = []
    if cycle.get("missions"):
        chips.append(f'<span class="chip">ciclo <b>{_esc(cycle["missions"])} missões</b></span>')
    if cycle.get("tokens"):
        chips.append(f'<span class="chip">tokens/ciclo <b>{_compact_tokens(cycle["tokens"])}</b></span>')
    for project in budget.get("projects") or []:
        if project.get("configured"):
            chips.append(
                f'<span class="chip"><span class="project-accent" '
                f'style="--project-color:{_esc(project.get("color") or "#3b82f6")}"></span> '
                f'<b>{_esc(project.get("name") or project.get("id"))}</b> com automação</span>')
        else:
            chips.append(
                f'<span class="chip"><span class="project-accent" '
                f'style="--project-color:{_esc(project.get("color") or "#3b82f6")}"></span> '
                f'<b>{_esc(project.get("name") or project.get("id"))}</b> —</span>')
    source = budget.get("source")
    note = (f'<p class="hint">Orçamento compartilhado; valores atuais de '
            f'{_esc(source)}. Projetos sem automação aparecem como —.</p>'
            if source else "")
    return (
        '<section class="panel" aria-labelledby="global-budget-title">'
        '<div class="section-head"><h2 id="global-budget-title">Orçamento compartilhado</h2>'
        '<span class="pill">global</span></div>'
        f'<div class="global-budget-grid">{"".join(meters)}</div>'
        f'<div class="budget-foot">{"".join(chips)}</div>{note}</section>')


def _project_header_html(project: dict, summary: dict | None = None, *,
                         building: dict | None = None,
                         registry: dict | None = None) -> str:
    color = project.get("color") or "#3b82f6"
    name = str(project.get("name") or project.get("id") or "Projeto")
    commit_sha = ""
    bits = []
    if summary:
        repo = summary.get("repo") or {}
        if repo.get("branch"):
            bits.append(str(repo["branch"]))
        if repo.get("dirty") is not None:
            dirty = repo.get("dirty")
            bits.append("árvore limpa" if dirty == 0
                        else _pt_plural(int(dirty), "alteração", "alterações"))
        if repo.get("last_commit"):
            commit = repo["last_commit"]
            commit_sha = str(commit.get("sha") or "")
            if commit_sha:
                bits.append(commit_sha)
    head_title = " · ".join(bits) if bits else (
        str(project.get("github") or project.get("repo_path") or ""))
    minimap = _building_minimap_html(building, str(project.get("id") or ""),
                                     registry=registry)
    return (
        '<div class="page-header project-header">'
        '<nav class="project-breadcrumb" data-project-breadcrumb '
        'aria-label="Trilha de navegação">'
        '<span class="crumb-root">Central de operações</span>'
        '<span class="crumb-sep" aria-hidden="true"> / </span>'
        f'<span class="project-accent" style="--project-color:{_esc(color)}"></span>'
        f'<span class="crumb-name" title="{_esc(name)}">{_esc(name)}</span>'
        '<span class="crumb-sep" aria-hidden="true"> / </span>'
        f'<span class="mono crumb-head" data-head-sha="{_esc(commit_sha)}" '
        f'title="{_esc(head_title)}">HEAD</span>'
        f' <span class="sr-only">{_esc(name)} — painel de aprovação</span>'
        '</nav>'
        f'<div class="header-actions header-building">{minimap}'
        '<a class="btn btn-ghost btn-sm" href="/hoje" title="Visão geral do prédio (todos os projetos)">🏢 Prédio</a>'
        '</div></div>')


def _project_body_content(snap: dict, project: dict, *,
                          seats: list[dict] | None = None,
                          attention_items: list[dict] | None = None) -> str:
    if not isinstance(seats, list):
        stored = snap.get("seats")
        if isinstance(stored, list):
            seats = stored
        else:
            seats = _scene_seats_from_snap(snap, project)
    scene = _agent_scene(snap, project, seats=seats)
    model_dialog = _model_dialog_html(snap, seats=seats)
    return (f'<div id="scene-region" data-region="scene">{scene}</div>'
            f'{model_dialog}')

def _page_header_html(eyebrow: str, title: str, sub: str = "", *,
                      compact: bool = False, actions: str = "") -> str:
    sub_html = f'<p class="sub">{_esc(sub)}</p>' if sub else ""
    actions_html = f'<div class="header-actions">{actions}</div>' if actions else ""
    cls = "page-header" + (" page-header-compact" if compact else "")
    return (f'<div class="{cls}"><div>'
            f'<p class="eyebrow">{_esc(eyebrow)}</p>'
            f'<h1>{_esc(title)}</h1>{sub_html}</div>{actions_html}</div>')


def _inject_project_field(html_text: str, project_id: str) -> str:
    if not project_id:
        return html_text
    field = f'<input type="hidden" name="project" value="{_esc(project_id)}">'
    return html_text.replace("</form>", field + "</form>")


def _nav_link(href: str, icon: str, label: str, key: str, active: str,
              badge: int | None = None) -> str:
    cls = "nav-link active" if key == active else "nav-link"
    badge_html = ""
    if badge is not None:
        zero = " zero" if badge == 0 else ""
        badge_html = (f'<span class="nav-badge{zero}" '
                      f'data-nav-attention>{badge}</span>')
    return (f'<a class="{cls}" href="{href}" aria-label="{_esc(label)}">'
            f'<span class="nav-icon" aria-hidden="true">{icon}</span>'
            f'<span>{_esc(label)}</span>{badge_html}</a>')


def _bottom_link(href: str, icon: str, label: str, key: str, active: str,
                 badge: int | None = None) -> str:
    cls = "bottom-link active" if key == active else "bottom-link"
    badge_html = ""
    if badge is not None:
        zero = " zero" if badge == 0 else ""
        badge_html = (f'<span class="bottom-badge{zero}" '
                      f'data-nav-attention>{badge}</span>')
    return (f'<a class="{cls}" href="{href}" aria-label="{_esc(label)}">'
            f'<span class="bottom-icon" aria-hidden="true">{icon}</span>'
            f'<span>{_esc(label)}</span>{badge_html}</a>')


def _drawers_html() -> str:
    return """
<div id="zone-drawer-backdrop" hidden></div>
<div id="live-backdrop" hidden></div>
<aside id="live" role="dialog" aria-modal="true" aria-labelledby="live-title" hidden>
 <div class="live-head">
  <div>
   <h2 id="live-title"></h2>
   <div class="live-sub"><span id="live-conn" class="live-conn"><span class="dot" aria-hidden="true"></span><span id="live-conn-label">ao vivo</span></span></div>
   <div id="live-stats"></div>
  </div>
  <button type="button" id="live-close" class="btn-icon" aria-label="Fechar sessão ao vivo">✕</button>
 </div>
 <div id="live-body" tabindex="0" aria-label="Transcrição da sessão"></div>
 <button type="button" id="live-down" class="btn btn-secondary" hidden>↓ Ir para o fim</button>
</aside>
<div id="result-backdrop" hidden></div>
<aside id="result-panel" role="dialog" aria-modal="true" aria-labelledby="result-title" hidden>
 <div class="live-head">
  <div>
   <h2 id="result-title">Resultado</h2>
   <div class="live-sub"><span id="result-file" class="mono"></span></div>
  </div>
  <button type="button" id="result-close" class="btn-icon" aria-label="Fechar resultado">✕</button>
 </div>
 <div id="result-body" class="result-body" tabindex="0" aria-label="Conteúdo do resultado"><div class="live-empty">Carregando resultado…</div></div>
</aside>
<dialog id="confirm-dialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-text">
 <form method="dialog" class="dialog-card">
  <h2 id="confirm-title">Confirmar ação</h2>
  <p id="confirm-text"></p>
  <div class="dialog-actions">
   <button type="submit" value="cancel" class="btn btn-secondary">Cancelar</button>
   <button type="submit" value="confirm" id="confirm-ok" class="btn">Confirmar</button>
  </div>
 </form>
</dialog>"""


def _asset_version() -> str:
    import hashlib
    return hashlib.sha256(
        (PAGE_CSS + SHELL_CSS + PAGE_JS).encode()).hexdigest()[:12]


def _service_worker_js() -> str:
    prefix = 'bt-panel-demo-' if DEMO_MODE else 'bt-panel-v2-'
    legacy = _asset_version()
    try:
        import coord_panel_v2 as _v2
        v2 = _v2.asset_version()
    except Exception:
        v2 = legacy
    template = r"""
const CACHE = '__PREFIX____V2__-__LEGACY__';
const SHELL = [
  '/static/v2/v2.css?v=__V2__',
  '/static/v2/v2.js?v=__V2__',
  '/static/panel.css?v=__LEGACY__',
  '/static/panel.js?v=__LEGACY__',
  '/manifest.webmanifest',
  '/icon.svg',
  '/offline'
];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key !== CACHE).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // Nunca cachear API/POST/state sensível nem text/event-stream (/api/events).
  if (url.pathname.startsWith('/api/')) return;
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(caches.match(request).then(cached => cached || fetch(request).then(resp => {
      if (resp && resp.ok) { const copy = resp.clone(); caches.open(CACHE).then(c => c.put(request, copy)); }
      return resp;
    })));
    return;
  }
  if (url.pathname === '/manifest.webmanifest' || url.pathname === '/icon.svg' || url.pathname === '/offline') {
    event.respondWith(caches.match(request).then(cached => cached || fetch(request)));
    return;
  }
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(() => caches.match('/offline')));
  }
});
"""
    template = template.replace("__PREFIX__", prefix)
    return template.replace("__V2__", v2).replace("__LEGACY__", legacy)


def _render_shell(*, title: str, page: str, active: str,
                  project: dict | None, content: str,
                  registry: dict, attention_count: int) -> str:
    projects = registry.get("projects") or []
    current_id = project.get("id") if project else ""
    options = ['<option value="">Selecionar projeto…</option>']
    for item in projects:
        selected = " selected" if item.get("id") == current_id else ""
        options.append(
            f'<option value="{_esc(item["id"])}"{selected}>'
            f'{_esc(item["monogram"])} · {_esc(item["name"])}</option>')
    switcher = (
        '<label class="project-switcher">Projeto '
        f'<select id="project-switcher" aria-label="Trocar de projeto">'
        f'{"".join(options)}</select></label>')
    nav_links = "".join([
        _nav_link("/", "🏢", "Sala", "office", active),
        _nav_link("/projetos", "📁", "Projetos", "projects", active),
        _nav_link("/atencao", "⚠️", "Atenção", "attention", active, attention_count),
        _nav_link("/historico", "🕘", "Histórico", "history", active),
    ])
    bottom_links = "".join([
        _bottom_link("/", "🏢", "Sala", "office", active),
        _bottom_link("/projetos", "📁", "Projetos", "projects", active),
        _bottom_link("/atencao", "⚠️", "Atenção", "attention", active, attention_count),
        _bottom_link("/historico", "🕘", "Histórico", "history", active),
    ])
    body_project = current_id or ""
    version = _asset_version()
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0f1722">
<title>{_esc(title)}</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="stylesheet" href="/static/panel.css?v={version}">
</head><body data-page="{_esc(page)}" data-project="{_esc(body_project)}">
<a class="skip-link" href="#main">Pular para o conteúdo</a>
<div class="app-shell">
 <aside class="sidebar" id="app-sidebar" aria-label="Navegação principal">
  <a class="brand" href="/"><span class="brand-mark" aria-hidden="true">BT</span>
   <span>Central<small>operações &amp; agentes</small></span></a>
  <div class="sidebar-label">Navegação</div>
  <nav class="nav-links" aria-label="Seções">{nav_links}</nav>
  <div class="sidebar-foot">Painel local · dados reais dos projetos registrados.</div>
 </aside>
 <div class="app-main">
  <header class="topbar">
   <div class="topbar-title"></div>
   <div class="header-actions">
    <button type="button" id="sidebar-toggle" class="btn btn-sm btn-secondary sidebar-toggle" data-sidebar-toggle aria-controls="app-sidebar" aria-expanded="false" aria-label="Abrir menu">☰</button>
    {switcher}
    <span id="conn-status" class="conn" role="status" aria-live="polite"><span class="dot" aria-hidden="true"></span><span id="conn-label">Ao vivo</span><span id="last-updated" class="conn-time" aria-hidden="true"></span></span>
    <button type="button" id="refresh-now" class="btn btn-secondary btn-sm" title="Atualizar dados agora">↻ Atualizar</button>
   </div>
  </header>
  <main id="main">{content}</main>
 </div>
</div>
<nav class="bottom-nav" aria-label="Navegação principal">{bottom_links}</nav>
<div id="sidebar-backdrop" hidden></div>
<div id="toast" role="status" aria-live="polite" hidden></div>
{_drawers_html()}
<script src="/static/panel.js?v={version}" defer></script>
</body></html>"""


def _attention_count_snap(snap: dict) -> int:
    limited = sum(1 for m in (snap.get("missions") or [])
                  if m.get("state") in _LIMITED_STATES)
    if isinstance(snap.get("pending_decisions"), list):
        return _decision_attention_count(
            snap["pending_decisions"]) + limited
    return (len(snap.get("pending_proposals") or [])
            + len(snap.get("pending_questions") or [])
            + len(snap.get("escalations") or [])
            + limited)


def _history_summary(text: str) -> str:
    t = str(text or "").strip()
    t = re.sub(r"^RESULTADO\s+[A-Za-z0-9._:-]+\s*[—-]\s*", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t or "—"

def _render_projects_page(registry: dict, overview: dict) -> str:
    cards = "".join(_project_card_html(p) for p in overview["projects"])
    content = f"""
 {_page_header_html('Workspace', 'Projetos', 'Cada projeto mantém seu próprio repositório, estado e limites.')}
 <div id="projects-grid-region" data-region="projects-grid">
  <div class="project-grid">{cards}</div>
 </div>"""
    return _render_shell(
        title="Projetos — Central Better Talker", page="projects",
        active="projects", project=None, content=content,
        registry=registry, attention_count=len(overview["attention"]))


def _render_agents_page(registry: dict, overview: dict) -> str:
    seats = overview["seats"]
    content = f"""
 <div class="page-header"><div><p class="eyebrow">Execução</p><h1>Agentes</h1>
  <p class="sub">Assentos reais configurados nos projetos. Estados e animações seguem a atividade atual.</p></div></div>
 <section class="panel" aria-labelledby="agents-title">
  <div class="section-head"><h2 id="agents-title">Piso de assentos</h2>
   <span class="pill">{len(seats)}</span></div>
  {_seat_grid_html(seats, "Nenhum assento configurado nos projetos registrados.")}
 </section>"""
    return _render_shell(
        title="Agentes — Central Better Talker", page="agents",
        active="agents", project=None, content=content,
        registry=registry, attention_count=len(overview["attention"]))


def render(snap: dict) -> str:
    """Compatível com chamadas antigas: renderiza o projeto default."""
    registry = safe_load_projects()
    project = get_project(registry, None) or _fallback_registry()["projects"][0]
    seats = _scene_seats_from_snap(snap, project)
    body = _project_body_content(snap, project, seats=seats)
    body = _inject_project_field(body, project["id"])
    content = body
    return _render_shell(
        title=f'{project["name"]} — painel de aprovação', page="project",
        active="office", project=project, content=content,
        registry=registry, attention_count=_attention_count_snap(snap))


def _safe_result_path(filename: str, state_dir: Path) -> tuple[
        Path | None, str, str | None]:
    name = str(filename or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.md", name):
        return None, name, "resultado inválido"
    results_dir = (Path(state_dir) / "results").resolve()
    path = (results_dir / name).resolve()
    if results_dir not in path.parents:
        return None, name, "resultado inválido"
    return path, name, None


def result_content(filename: str, state_dir: Path = STATE_DIR) -> dict:
    """Lê um resultado .md da pasta de resultados, sem permitir path traversal."""
    path, name, error = _safe_result_path(filename, state_dir)
    if error:
        return {"ok": False, "error": error}
    try:
        if path is None or not path.is_file():
            return {"ok": False, "error": "resultado não encontrado"}
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"ok": False, "error": "não foi possível ler o resultado"}
    limit = 200_000
    return {"ok": True, "file": name, "text": text[:limit],
            "truncated": len(text) > limit}


# ------------------------------------------------- result_summary (contrato AUTO-6)

RESULT_SUMMARY_KEYS = (
    "verdict", "mission_id", "agent", "execution_profile", "state",
    "attempt", "model", "cost", "tokens", "paths", "diff_stat", "risk",
    "decision_hint", "result_file", "truncated",
)
RESULT_SUMMARY_TEXT_LIMIT = 200_000
RESULT_DIFF_MAX_LINES = 40
RESULT_DIFF_MAX_CHARS = 4000
RESULT_DIFF_TIMEOUT_SECONDS = 5.0


def _panel_verdict_of(text: str) -> str | None:
    """Equivalente local de coord_coordinator.verdict_of (sem importar)."""
    found = re.search(
        r"veredito[:\s]*\*?\*?(APROVADO COM RESSALVAS|APROVADO|"
        r"REPROVADO)\b", text or "", re.IGNORECASE)
    if not found:
        return None
    return _norm_text(found.group(1)).replace(" ", "_")


def _panel_diagnosis_confirmed(text: str) -> bool | None:
    """Equivalente local de coord_coordinator.diagnosis_confirmed."""
    blob = _norm_text(text or "")
    found = re.search(
        r"defeito (nao confirmado|inexistente|nao existe|"
        r"nao reproduz|confirmado)|exposicao confirmada", blob)
    if found:
        return found.group(1) in (None, "confirmado")
    if re.search(r"confirmado[.:]", blob):
        return True
    return None


def _result_header_fields(text: str) -> dict[str, str]:
    header: dict[str, str] = {}
    for line in (text or "").splitlines()[:40]:
        if line.startswith("# Resultado") and "—" in line:
            header["mission_id"] = line.split("—", 1)[1].strip()
            continue
        match = re.match(r"^- ([^:]+):\s*(.*)$", line.strip())
        if match:
            header[_norm_text(match.group(1)).strip()] = match.group(2).strip()
    return header


def _result_verdict(text: str) -> str | None:
    review = _panel_verdict_of(text)
    if review is not None:
        return review
    confirmed = _panel_diagnosis_confirmed(text)
    if confirmed is True:
        return "defeito_confirmado"
    if confirmed is False:
        return "defeito_nao_confirmado"
    return None


def _result_model_label(mission: dict, header: dict[str, str]) -> str | None:
    model = mission.get("model")
    if isinstance(model, dict):
        model = model.get("ref") or model.get("model_id") or ""
    if not model:
        model = mission.get("model_ref") or header.get("modelo")
    text = str(model or "").strip()
    return text or None


def _result_cost_tokens(state_data: dict, mission_id: str
                        ) -> tuple[float | None, float | None]:
    matches = []
    for evaluation in state_data.get("evaluations") or []:
        if not isinstance(evaluation, dict):
            continue
        if str(evaluation.get("mission_id") or "") == mission_id:
            matches.append(evaluation)
    if not matches:
        return None, None
    evaluation = matches[-1]
    cost = evaluation.get("cost")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)):
        cost = None
    else:
        cost = float(cost)
    tokens_raw = evaluation.get("tokens")
    if isinstance(tokens_raw, (int, float)) and not isinstance(tokens_raw, bool):
        tokens = float(tokens_raw)
    elif isinstance(tokens_raw, dict):
        total = 0.0
        for field in ("input", "output", "reasoning"):
            value = tokens_raw.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                total += float(value)
        tokens = total
    else:
        tokens = None
    return cost, tokens


def _result_decision_hint(verdict: str | None, state: str | None,
                          risk: str | None) -> str:
    if verdict == "aprovado":
        if risk == "high":
            return ("merge exige autorização expressa do mantenedor "
                    "(risco alto)")
        return "pronto para merge (exige autorização expressa do mantenedor)"
    if verdict == "aprovado_com_ressalvas":
        return "revisar as ressalvas antes do merge"
    if verdict == "reprovado":
        return "corrigir os defeitos e revisar novamente"
    if verdict == "defeito_confirmado":
        return "avaliar a implementação do delta mínimo"
    if verdict == "defeito_nao_confirmado":
        return "repriorizar ou fechar o item"
    if state in ("UNKNOWN", "RESULT_NOT_OBSERVED"):
        return "reconciliar somente leitura antes de decidir"
    if state in ("MODEL_LIMITED", "BLOCKED_LIMIT"):
        return "avaliar retomada da missão"
    if state in ("BLOCKED", "FAILED"):
        return "revisar bloqueio/falha da missão"
    return "revisar o resultado (sem veredito explícito)"


def _bounded_diff_text(parts: list[str], *, max_lines: int,
                       max_chars: int) -> tuple[str, bool]:
    text = "\n".join(part for part in parts if part).strip()
    lines = text.splitlines()
    truncated = False
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True
    bounded = "\n".join(lines)
    if len(bounded) > max_chars:
        bounded = bounded[:max_chars]
        truncated = True
    if truncated:
        bounded = bounded.rstrip() + "\n… (truncado)"
    return bounded, truncated


def _readonly_diff_stat(worktree: str | None,
                        paths: list[str]) -> tuple[str, bool]:
    """diff --stat/--numstat + untracked somente leitura, sem shell."""
    clean_paths = [str(path) for path in (paths or [])
                   if isinstance(path, str) and path.strip()][:50]
    if not clean_paths:
        return "sem diff: paths não declarados", False
    if not worktree:
        return "sem diff: worktree ausente", False
    wt = Path(str(worktree))
    if not wt.is_dir():
        return "sem diff: worktree ausente", False
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("LC_ALL", "C")
    base = ["git", "-C", str(wt)]
    diff_flags = ["--no-color", "--no-ext-diff", "--no-textconv"]
    try:
        stat = subprocess.run(
            base + ["diff", *diff_flags, "--stat", "--", *clean_paths],
            capture_output=True, text=True, timeout=RESULT_DIFF_TIMEOUT_SECONDS,
            env=env, shell=False)
        numstat = subprocess.run(
            base + ["diff", *diff_flags, "--numstat", "--", *clean_paths],
            capture_output=True, text=True, timeout=RESULT_DIFF_TIMEOUT_SECONDS,
            env=env, shell=False)
        status = subprocess.run(
            base + ["status", "--porcelain=v1", "-uall", "--",
                    *clean_paths],
            capture_output=True, text=True, timeout=RESULT_DIFF_TIMEOUT_SECONDS,
            env=env, shell=False)
    except FileNotFoundError:
        return "diff indisponível: git não encontrado", False
    except subprocess.TimeoutExpired:
        return "diff indisponível: timeout do git", False
    except OSError as exc:
        return f"diff indisponível: {type(exc).__name__}", False
    if stat.returncode != 0 or numstat.returncode != 0 or status.returncode != 0:
        return "diff indisponível: worktree não é repositório git válido", False
    parts = []
    stat_text = (stat.stdout or "").strip()
    if stat_text:
        parts.append(stat_text)
    elif (numstat.stdout or "").strip():
        parts.append((numstat.stdout or "").strip())
    untracked = []
    for line in (status.stdout or "").splitlines():
        if line.startswith("?? "):
            untracked.append(line[3:].strip())
    if untracked:
        shown = ", ".join(untracked[:20])
        if len(untracked) > 20:
            shown += " …"
        parts.append("untracked: " + shown)
    if not parts:
        return "sem diff nos paths declarados", False
    return _bounded_diff_text(
        parts, max_lines=RESULT_DIFF_MAX_LINES,
        max_chars=RESULT_DIFF_MAX_CHARS)


def result_summary(filename: str | Path | None = None,
                   state_dir: Path | str = STATE_DIR, *,
                   result_file: str | None = None,
                   mission: dict | None = None,
                   state: dict | None = None,
                   text: str | None = None,
                   diff_stat_override: str | None = None,
                   worktree: str | None = None,
                   run_diff: bool = True) -> dict:
    """Contrato fixo de resumo de resultado para o painel/AUTO-6.

    Função de leitura (sem mutação): devolve exatamente as chaves
    RESULT_SUMMARY_KEYS. O parser de veredito replica localmente
    coord_coordinator.verdict_of/diagnosis_confirmed, sem importar
    coord_dispatcher/coord_checkpoint. O diff é opcional, somente
    leitura e limitado.
    """
    # Aceita também a ordem (state_dir, filename) por conveniência.
    if filename is not None and isinstance(state_dir, str) \
            and state_dir.endswith(".md"):
        first = Path(str(filename))
        if first.is_dir() or isinstance(filename, Path):
            filename, state_dir = state_dir, filename
    if result_file is not None:
        filename = result_file
    root = Path(state_dir)
    name = str(filename or "")
    safe_path, safe_name, path_error = _safe_result_path(name, root)
    exists = bool(safe_path and safe_path.is_file()) if safe_path else False
    raw_text = text
    read_error = None
    truncated = False
    if raw_text is None:
        if path_error:
            read_error = path_error
            raw_text = ""
        elif not exists:
            read_error = "resultado não encontrado"
            raw_text = ""
        else:
            try:
                loaded = safe_path.read_text(encoding="utf-8",
                                             errors="replace")
                truncated = len(loaded) > RESULT_SUMMARY_TEXT_LIMIT
                raw_text = loaded[:RESULT_SUMMARY_TEXT_LIMIT]
            except OSError:
                read_error = "não foi possível ler o resultado"
                raw_text = ""
    else:
        raw_text = str(raw_text)
        truncated = len(raw_text) > RESULT_SUMMARY_TEXT_LIMIT
        raw_text = raw_text[:RESULT_SUMMARY_TEXT_LIMIT]
    header = _result_header_fields(raw_text)
    state_missions = {}
    state_data: dict = {}
    if isinstance(state, dict):
        state_data = state
    elif mission is None:
        loaded_state = _read_json(root / "dispatcher" / "state.json")
        if isinstance(loaded_state, dict):
            state_data = loaded_state
    state_missions = state_data.get("missions") if \
        isinstance(state_data.get("missions"), dict) else {}
    mission_id = (str((mission or {}).get("mission_id") or "")
                  or header.get("mission_id") or Path(name).stem or None)
    record = mission if isinstance(mission, dict) else None
    if record is None:
        record = state_missions.get(mission_id)
    if not isinstance(record, dict):
        record = None
        if safe_name:
            for candidate in state_missions.values():
                if not isinstance(candidate, dict):
                    continue
                result_path = str(candidate.get("result_file") or "")
                if result_path and Path(result_path).name == safe_name:
                    record = candidate
                    if candidate.get("mission_id"):
                        mission_id = str(candidate["mission_id"])
                    break
    record = record or {}
    if record.get("mission_id"):
        mission_id = str(record["mission_id"])
    try:
        attempt = record.get("attempt")
        if isinstance(attempt, bool) or not isinstance(attempt, int):
            attempt = int(header.get("tentativa")) \
                if header.get("tentativa", "").lstrip("-").isdigit() else None
    except (TypeError, ValueError):
        attempt = None
    verdict = _result_verdict(raw_text)
    risk = record.get("risk")
    if not isinstance(risk, str):
        risk = None
    mission_state = record.get("state")
    if not isinstance(mission_state, str):
        mission_state = None
    cost, tokens = _result_cost_tokens(state_data, mission_id or "")
    paths = []
    raw_paths = record.get("paths")
    if isinstance(raw_paths, list):
        paths = [str(path) for path in raw_paths
                 if isinstance(path, str) and path.strip()][:100]
    if diff_stat_override is not None:
        diff_text = str(diff_stat_override)
        diff_truncated = False
    elif run_diff:
        diff_text, diff_truncated = _readonly_diff_stat(
            worktree or record.get("worktree"), paths)
    else:
        diff_text, diff_truncated = "sem diff: execução desativada", False
    truncated = bool(truncated or diff_truncated)
    if read_error and not raw_text:
        decision_hint = "resultado inválido ou não encontrado"
    else:
        decision_hint = _result_decision_hint(verdict, mission_state, risk)
    execution_profile = record.get("execution_profile")
    if execution_profile is not None:
        execution_profile = str(execution_profile)
    return {
        "verdict": verdict,
        "mission_id": mission_id or None,
        "agent": (str(record.get("agent")) if record.get("agent")
                  else header.get("agente") or None),
        "execution_profile": execution_profile,
        "state": mission_state,
        "attempt": attempt,
        "model": _result_model_label(record, header),
        "cost": cost,
        "tokens": tokens,
        "paths": paths,
        "diff_stat": diff_text,
        "risk": risk,
        "decision_hint": decision_hint,
        "result_file": safe_name if (exists or text is not None) else None,
        "truncated": truncated,
    }


def session_messages(mission_id: str = "", state_dir: Path = STATE_DIR,
                     seat: str = "") -> dict:
    """Visão ao vivo: busca a conversa da sessão na instância OpenCode.

    A senha vem do ambiente do servidor (PW ou OPENCODE_SERVER_PASSWORD)
    e nunca vai para a página; só o conteúdo buscado é devolvido.
    """
    state = _read_json(state_dir / "dispatcher" / "state.json") or {}
    missions = state.get("missions") or {}
    mission_id = (mission_id or "").strip()
    seat = (seat or "").strip()
    if not mission_id and seat:
        own = [m for m in missions.values()
               if isinstance(m, dict)
               and _mission_seat_id(m) == seat
               and m.get("state") in _ACTIVE_STATES]
        if len(own) == 0:
            return {"ok": True, "seat": seat, "active": False,
                    "reason": "sem missão ativa no assento"}
        if len(own) > 1:
            return {"ok": True, "seat": seat, "active": False,
                    "reason": "ambíguo; reconcilie antes"}
        mission_id = str(own[0].get("mission_id") or "")
    mission = missions.get(mission_id) or {}
    session_id = mission.get("session_id")
    if not mission_id:
        return {"ok": False, "error": "missão não encontrada",
                "mission_id": mission_id, "seat": seat}
    if not session_id:
        return {"ok": False, "error": "missão sem sessão registrada",
                "mission_id": mission_id, "seat": seat}
    endpoint = (_read_json(state_dir / "endpoint.json") or {}).get(
        "endpoint", "http://127.0.0.1:42623")
    password = os.environ.get("PW") or os.environ.get(
        "OPENCODE_SERVER_PASSWORD") or ""
    auth = base64.b64encode(f"opencode:{password}".encode()).decode()
    url = f"{endpoint}/api/session/{session_id}/message"
    request = urllib.request.Request(
        url, headers={"Authorization": f"Basic {auth}"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read()).get("data", [])
    except Exception as exc:  # instância fora ou senha ausente
        return {"ok": False, "error": f"não consegui ler a sessão: {exc}",
                "mission_id": mission_id, "seat": seat}
    parts = []
    for message in data:
        for part in message.get("content", []):
            kind = part.get("type")
            if kind in ("text", "reasoning") and part.get("text"):
                parts.append({"type": kind, "text": part["text"]})
            elif kind == "tool":
                state_part = part.get("state") or {}
                parts.append({
                    "type": "tool",
                    "name": part.get("name"),
                    "status": state_part.get("status"),
                    "input": state_part.get("input"),
                })
    stats = {
        "modelo": mission.get("model") or mission.get("model_id"),
        "tokens": mission.get("tokens") or mission.get("usage"),
        "ferramentas": sum(1 for x in parts if x["type"] == "tool"),
        "sessao": session_id,
    }
    payload = {"ok": True, "mission_id": mission_id, "parts": parts,
               "stats": stats}
    if seat:
        payload["seat"] = seat
    if not mission_id and not seat:
        payload["ok"] = False
    return payload


MANIFEST = {
    "name": "Better Talker — central de operações",
    "short_name": "Painel BT",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#070b10",
    "theme_color": "#070b10",
    "icons": [{"src": "/icon.svg", "sizes": "any",
               "type": "image/svg+xml", "purpose": "any maskable"}],
    "shortcuts": [
        {"name": "Central", "short_name": "Central", "url": "/"},
        {"name": "Chamados", "short_name": "Chamados", "url": "/chamados"},
        {"name": "Missões", "short_name": "Missões", "url": "/missoes"},
        {"name": "Arquivo", "short_name": "Arquivo", "url": "/arquivo"},
    ],
}

ICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
    "<rect width='100' height='100' rx='20' fill='#1d2733'/>"
    "<rect x='18' y='55' width='64' height='8' rx='3' fill='#c98f4e'/>"
    "<circle cx='38' cy='40' r='11' fill='#ffd9a0'/>"
    "<circle cx='64' cy='40' r='11' fill='#a0d8ff'/>"
    "<rect x='30' y='63' width='6' height='18' fill='#8a5a2b'/>"
    "<rect x='64' y='63' width='6' height='18' fill='#8a5a2b'/></svg>")

OFFLINE_HTML = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sem conexão — Painel Better Talker</title>
<style>
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
 padding:1.5rem;background:#0f1722;color:#e8eef5;font-family:system-ui,sans-serif;line-height:1.5}
main{max-width:28rem;background:#172433;border:1px solid #ffffff22;border-radius:14px;
 padding:1.4rem}
h1{font-size:1.25rem;margin:0 0 .6rem}
p{color:#a8b8ca;margin:.5rem 0}
button{margin-top:.8rem;min-height:2.75rem;padding:.6rem 1rem;border:0;border-radius:999px;
 background:#2563eb;color:#fff;font-weight:700;cursor:pointer}
</style></head><body><main>
<h1>Sem conexão com o painel</h1>
<p>O painel precisa do servidor local para mostrar dados atuais. As ações estão desabilitadas neste modo offline.</p>
<p id="last-sync">Ainda não há sincronização registrada neste navegador.</p>
<button type="button" onclick="location.reload()">Tentar novamente</button>
</main><script>
try{const t=localStorage.getItem('bt-panel-last-sync');
if(t){const d=new Date(Number(t));if(!isNaN(d.getTime())){
document.getElementById('last-sync').textContent='Última sincronização: '+d.toLocaleString('pt-BR');}}}catch(e){}
</script></body></html>"""

REPO = Path(os.environ.get(
    "BETTER_TALKER_REPO",
    str(Path.home() / "Documentos" / "better-talker" / "repo")))


def _today_paid_cost(state: dict) -> float:
    today = datetime.datetime.now(
        datetime.timezone.utc).date().isoformat()
    total = 0.0
    for evaluation in state.get("evaluations") or []:
        if not isinstance(evaluation, dict):
            continue
        stamp = str(evaluation.get("finished_at")
                    or evaluation.get("dispatched_at") or "")
        if not stamp.startswith(today):
            continue
        if evaluation.get("cost_category") in (None, "free"):
            continue
        try:
            total += float(evaluation.get("cost") or 0)
        except (TypeError, ValueError):
            pass
    return total


def _parse_model_ref(ref: str) -> tuple[str, str, str]:
    base, _, variant = str(ref or "").partition("#")
    provider, _, model = base.partition("/")
    if not provider or not model:
        raise ValueError(f"model_ref inválido: {ref!r}")
    return provider, model, variant or "none"


def _base_model_ref(ref: str) -> str:
    return str(ref or "").split("#", 1)[0]


def _active_model_limits(state: dict,
                         now: datetime.datetime | None = None) -> dict:
    now = now or datetime.datetime.now(datetime.timezone.utc)
    active = {}
    for ref, info in (state.get("model_limits") or {}).items():
        if not isinstance(info, dict):
            continue
        try:
            until = datetime.datetime.fromisoformat(
                str(info.get("cooldown_until") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if until.tzinfo is None:
            until = until.replace(tzinfo=datetime.timezone.utc)
        if until > now:
            active[ref] = info
    return active


@contextlib.contextmanager
def _panel_queue_lock(queue_dir: Path):
    """Mesmo lock de enfileiramento do coordenador (arquivo ao lado da fila)."""
    queue_dir = Path(queue_dir)
    os.makedirs(queue_dir, mode=0o700, exist_ok=True)
    parent = queue_dir.resolve().parent
    os.makedirs(parent, mode=0o700, exist_ok=True)
    lock_path = parent / ".queue-enqueue.lock"
    fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@contextlib.contextmanager
def _panel_state_lock(path: Path):
    """Lock equivalente ao _state_lock do despachante (arquivo .lock ao lado)."""
    path = Path(path)
    os.makedirs(path.parent, mode=0o700, exist_ok=True)
    lock_path = Path(str(path) + ".lock")
    fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def validate_mission_model(model_ref: str, *, state_dir: Path = STATE_DIR,
                           state: dict | None = None,
                           criterion: str = "",
                           justification: str = "") -> dict:
    """Valida override manual contra catálogo vivo, cooldown e D-014/teto pago."""
    ref = str(model_ref or "").strip()
    if not ref:
        return {"ok": False, "error": "modelo vazio"}
    if any(ch.isspace() for ch in ref):
        return {"ok": False, "error": "model_ref inválido"}
    try:
        _parse_model_ref(ref)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    state_dir = Path(state_dir)
    if state is None:
        state = _read_json(state_dir / "dispatcher" / "state.json") or {}
    try:
        catalog = _model_catalog_sync(state_dir)
    except Exception as exc:
        return {"ok": False,
                "error": f"não consegui ler o catálogo vivo: {exc}"}
    free = {entry.get("ref"): entry
            for entry in catalog.get("free") or [] if isinstance(entry, dict)}
    paid = {entry.get("ref"): entry
            for entry in catalog.get("paid") or [] if isinstance(entry, dict)}
    limits = _active_model_limits(state)
    if ref in free:
        base = _base_model_ref(ref)
        limited = [item for item in limits
                   if _base_model_ref(item) == base]
        if limited:
            until = ((limits.get(limited[0]) or {}).get("cooldown_until")
                     or "?")
            return {"ok": False,
                    "error": f"modelo {ref} em cooldown/carência até {until}"}
        return {"ok": True, "kind": "free", "model_ref": ref,
                "context_window_tokens": free[ref].get(
                    "context_window_tokens")}
    if ref in paid:
        criterion = str(criterion or "").strip()
        justification = str(justification or "").strip()
        if criterion not in _PANEL_PAID_CRITERIA:
            allowed = ", ".join(sorted(_PANEL_PAID_CRITERIA))
            return {"ok": False,
                    "error": "modelo pago exige critério D-014 válido "
                             f"({allowed})"}
        if not justification:
            return {"ok": False,
                    "error": "modelo pago exige justificativa D-014 "
                             "(paid_justification)"}
        if ref in limits:
            until = ((limits.get(ref) or {}).get("cooldown_until") or "?")
            return {"ok": False,
                    "error": f"modelo {ref} em cooldown/carência até {until}"}
        auto_config = _read_json(state_dir / "dispatcher" / "auto.json") or {}
        try:
            cap = float(auto_config.get("max_paid_cost_per_day") or 0)
        except (TypeError, ValueError):
            return {"ok": False,
                    "error": "auto.json: max_paid_cost_per_day inválido"}
        paid_used = _today_paid_cost(state)
        if cap <= 0 or paid_used >= cap:
            return {"ok": False,
                    "error": "teto de custo pago do dia bloqueia modelo pago "
                             f"(usado {paid_used}/{cap})"}
        return {"ok": True, "kind": "paid", "model_ref": ref,
                "criterion": criterion, "justification": justification,
                "context_window_tokens": paid[ref].get(
                    "context_window_tokens")}
    return {"ok": False,
            "error": f"modelo {ref} não está no pool gratuito nem na "
                     "franquia Go do catálogo vivo"}


def _atomic_write_json(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2,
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


def _pending_mission_targets(state_dir: Path,
                             mission_id: str) -> list[dict]:
    targets = []
    queue_dir = state_dir / "queue"
    if queue_dir.is_dir():
        for path in sorted(queue_dir.glob("*.json")):
            data = _read_json(path)
            if isinstance(data, dict) and \
                    data.get("mission_id") == mission_id:
                targets.append({"kind": "queue", "path": path,
                                "container": None, "mission": data})
    proposals_dir = state_dir / "proposals"
    if proposals_dir.is_dir():
        for path in sorted(proposals_dir.glob("*.json")):
            data = _read_json(path)
            if not isinstance(data, dict) or \
                    data.get("action") != "propose":
                continue
            mission = data.get("mission")
            if isinstance(mission, dict) and \
                    mission.get("mission_id") == mission_id:
                targets.append({"kind": "proposal", "path": path,
                                "container": data, "mission": mission})
    return targets


def set_mission_model(mission_id: str, model_ref: str = "", *,
                      criterion: str = "", justification: str = "",
                      state_dir: Path = STATE_DIR) -> dict:
    """Define (ou volta ao automático) o modelo de missão pendente/proposta."""
    state_dir = Path(state_dir)
    mission_id = str(mission_id or "").strip()
    if not mission_id:
        return {"ok": False, "error": "missão inválida"}
    ref = str(model_ref or "").strip()
    reset = ref in ("", "__auto__")

    def blocked_by_state(state_data: dict) -> str | None:
        record = (state_data.get("missions") or {}).get(mission_id)
        if isinstance(record, dict) and \
                record.get("state") != "BLOCKED_LIMIT":
            return (f"missão {mission_id} já está "
                    f"{record.get('state')}; só missão pendente/proposta "
                    "pode trocar o modelo")
        return None

    state = _read_json(state_dir / "dispatcher" / "state.json") or {}
    blocked = blocked_by_state(state)
    if blocked:
        return {"ok": False, "error": blocked}
    validation = None
    if not reset:
        validation = validate_mission_model(
            ref, state_dir=state_dir, state=state,
            criterion=criterion, justification=justification)
        if not validation.get("ok"):
            return {"ok": False,
                    "error": validation.get("error") or "modelo inválido"}
    queue_dir = state_dir / "queue"
    try:
        with _panel_queue_lock(queue_dir):
            state = _read_json(
                state_dir / "dispatcher" / "state.json") or {}
            blocked = blocked_by_state(state)
            if blocked:
                return {"ok": False, "error": blocked}
            targets = _pending_mission_targets(state_dir, mission_id)
            if not targets:
                return {"ok": False,
                        "error": "missão pendente/proposta não encontrada"}
            canonical = targets[0]["mission"]
            previous = None
            if not reset:
                existing_override = canonical.get("model_override")
                if isinstance(existing_override, dict) and \
                        isinstance(existing_override.get("previous"), dict):
                    previous = dict(existing_override["previous"])
                else:
                    previous = {
                        "model_ref": canonical.get("model_ref"),
                        "paid_criterion": canonical.get("paid_criterion"),
                        "paid_justification": canonical.get(
                            "paid_justification"),
                    }
            previous_ref = canonical.get("model_ref")
            written = []
            now = datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds")
            for target in targets:
                mission = target["mission"]
                if reset:
                    override = mission.get("model_override")
                    prev = (override.get("previous")
                            if isinstance(override, dict) else None) or {}
                    coordinator_meta = mission.get("coordinator")
                    default_ref = (coordinator_meta.get("default_model_ref")
                                   if isinstance(coordinator_meta, dict)
                                   else None)
                    for key in ("model_ref", "paid_criterion",
                                "paid_justification"):
                        value = (prev.get(key)
                                 if isinstance(prev, dict) else None)
                        if value is None and key == "model_ref" \
                                and default_ref:
                            value = default_ref
                        if value is not None:
                            mission[key] = value
                        else:
                            mission.pop(key, None)
                    mission.pop("model_override", None)
                else:
                    mission["model_ref"] = validation["model_ref"]
                    if validation["kind"] == "paid":
                        mission["paid_criterion"] = validation["criterion"]
                        mission["paid_justification"] = validation[
                            "justification"]
                    else:
                        mission.pop("paid_criterion", None)
                        mission.pop("paid_justification", None)
                    mission["model_override"] = {
                        "source": "painel", "at": now,
                        "previous": previous,
                    }
                payload = (target["container"]
                           if target["kind"] == "proposal" else mission)
                _atomic_write_json(target["path"], payload)
                written.append(str(target["path"]))
    except Exception as exc:
        return {"ok": False, "error": f"falha ao gravar a missão: {exc}"}
    record = {
        "action": "set_mission_model",
        "authorized_by": "painel",
        "mission_id": mission_id,
        "model_ref": None if reset else validation["model_ref"],
        "reset": reset,
        "previous_model_ref": previous_ref,
        "criterion": None if reset else validation.get("criterion"),
        "justification": None if reset else validation.get(
            "justification"),
        "files": written,
        "at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    audit_error = None
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        with (state_dir / "approvals.jsonl").open(
                "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        audit_error = str(exc)
    result = {"ok": True, "mission_id": mission_id,
              "model_ref": record["model_ref"], "reset": reset,
              "previous_model_ref": previous_ref, "files": written}
    if audit_error:
        result["warning"] = f"falha ao auditar em approvals.jsonl: {audit_error}"
    return result


def set_default_model(model_ref: str = "", *,
                      state_dir: Path = STATE_DIR) -> dict:
    """Padrão global (Nível 2) pelo painel: grava só default_model_ref em auto.json."""
    state_dir = Path(state_dir)
    dispatcher = state_dir / "dispatcher"

    def queue_paused() -> bool:
        return ((state_dir / "PAUSED").exists()
                or (dispatcher / "PAUSED").exists())

    if queue_paused():
        return {"ok": False,
                "error": "fila pausada (PAUSED); retome a fila para alterar "
                         "o padrão global"}
    raw_ref = str(model_ref or "")
    reset = raw_ref in ("", "__auto__")
    ref = raw_ref
    if not reset:
        if (ref != ref.strip() or any(ch.isspace() for ch in ref)
                or ref.count("#") > 1 or ref.endswith("#")):
            return {"ok": False,
                    "error": "default_model_ref inválido; esperado "
                             "provider/modelo[#variante]"}
        try:
            provider, _model, _variant = _parse_model_ref(ref)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if provider == "opencode-go":
            return {"ok": False,
                    "error": "padrão global restrito ao pool gratuito; "
                             "opencode-go (franquia paga) é bloqueado — "
                             "use override por missão com D-014"}
        try:
            catalog = _model_catalog_sync(state_dir)
        except Exception as exc:
            return {"ok": False,
                    "error": f"não consegui ler o catálogo vivo: {exc}"}
        free = {entry.get("ref") for entry in catalog.get("free") or []
                if isinstance(entry, dict)}
        if ref not in free:
            return {"ok": False,
                    "error": f"modelo {ref} não está no pool gratuito do "
                             "catálogo vivo"}
    auto_path = dispatcher / "auto.json"
    try:
        with _panel_state_lock(auto_path):
            if queue_paused():
                return {"ok": False,
                        "error": "fila pausada (PAUSED); retome a fila "
                                 "para alterar o padrão global"}
            raw = _read_json(auto_path) if auto_path.exists() else {}
            if raw is None:
                return {"ok": False,
                        "error": f"auto.json ilegível ({auto_path}); "
                                 "nada gravado"}
            if not isinstance(raw, dict):
                return {"ok": False,
                        "error": "auto.json inválido; nada gravado"}
            previous = raw.get("default_model_ref")
            previous_ref = previous if isinstance(previous, str) and \
                previous.strip() else None
            if reset:
                raw.pop("default_model_ref", None)
            else:
                raw["default_model_ref"] = ref
            _atomic_write_json(auto_path, raw)
    except Exception as exc:
        return {"ok": False,
                "error": f"falha ao gravar auto.json: {exc}"}
    record = {
        "action": "set_default_model",
        "authorized_by": "painel",
        "model_ref": None if reset else ref,
        "previous_model_ref": previous_ref,
        "reset": reset,
        "at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    audit_error = None
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        with (state_dir / "approvals.jsonl").open(
                "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        audit_error = str(exc)
    result = {"ok": True, "model_ref": record["model_ref"],
              "previous_model_ref": previous_ref, "reset": reset}
    if audit_error:
        result["warning"] = f"falha ao auditar em approvals.jsonl: {audit_error}"
    return result


def _form_first_value(values, default: str = "") -> str:
    if isinstance(values, (list, tuple)):
        return str(values[0]) if values else default
    if values is None:
        return default
    return str(values)


def _answers_from_form(fields: list[dict], form_values: dict) -> dict:
    answers: dict = {}
    for field in fields:
        key = str(field.get("id") or "")
        if not key:
            continue
        kind = str(field.get("type") or "string")
        required = field.get("required", True) is not False
        if kind == "multiselect":
            raw = form_values.get(key)
            if raw is None:
                values = []
            elif isinstance(raw, (list, tuple)):
                values = [str(item).strip() for item in raw
                          if str(item).strip()]
            else:
                text = str(raw).strip()
                values = [text] if text else []
            custom = _form_first_value(
                form_values.get(f"{key}__custom"), "").strip()
            if custom:
                if not field.get("custom"):
                    return {"ok": False,
                            "error": f"campo {key} não aceita resposta "
                                     "personalizada"}
                values.append(custom)
            if not values and not required:
                continue
            answers[key] = values
        elif kind == "string":
            raw = _form_first_value(form_values.get(key), "")
            if not raw and not required and key not in form_values:
                continue
            answers[key] = raw
        elif kind == "number":
            raw = _form_first_value(form_values.get(key), "").strip()
            if not raw:
                if not required:
                    continue
                return {"ok": False,
                        "error": f"informe um número em {key}"}
            try:
                number = int(raw)
            except ValueError:
                try:
                    number = float(raw)
                except ValueError:
                    return {"ok": False,
                            "error": f"número inválido em {key}: {raw!r}"}
            answers[key] = number
        elif kind == "boolean":
            raw = _form_first_value(form_values.get(key), "").strip().lower()
            if not raw:
                if not required:
                    continue
                return {"ok": False,
                        "error": f"selecione sim/não em {key}"}
            if raw in ("true", "1", "on", "sim", "yes"):
                answers[key] = True
            elif raw in ("false", "0", "off", "nao", "não", "no"):
                answers[key] = False
            else:
                return {"ok": False,
                        "error": f"booleano inválido em {key}"}
        else:
            raw = form_values.get(key)
            if raw is None and not required:
                continue
            answers[key] = raw[0] if isinstance(raw, (list, tuple)) and raw \
                else raw
    return {"ok": True, "answer": answers}


def reply_question(mission_id: str, session_id: str, form_id: str,
                   form_values: dict, *, state_dir: Path = STATE_DIR) -> dict:
    """Responde a pergunta pendente pela API do formulário (sem interromper)."""
    state_dir = Path(state_dir)
    if _state_paused(state_dir):
        return {"ok": False,
                "error": "fila pausada (PAUSED); retome a fila para "
                         "responder perguntas"}
    mission_id = str(mission_id or "").strip()
    session_id = str(session_id or "").strip()
    form_id = str(form_id or "").strip()
    if not mission_id or not session_id or not form_id:
        return {"ok": False,
                "error": "mission_id, session_id e form_id são obrigatórios"}
    state = _read_json(state_dir / "dispatcher" / "state.json") or {}
    record = (state.get("missions") or {}).get(mission_id)
    if not isinstance(record, dict):
        return {"ok": False, "error": f"missão {mission_id} não registrada"}
    if record.get("state") not in ("RUNNING", "DISPATCHING"):
        return {"ok": False,
                "error": f"missão {mission_id} está {record.get('state')}; "
                         "não há pergunta ativa"}
    if str(record.get("session_id") or "") != session_id:
        return {"ok": False,
                "error": "session_id não corresponde à missão"}
    if record.get("question_policy") == "forbid":
        return {"ok": False,
                "error": "missão com question_policy=forbid não aceita "
                         "resposta a pergunta"}
    import coord_question_bridge as bridge
    try:
        detail = bridge.session_form_detail(state_dir, session_id, form_id)
    except Exception as exc:
        return {"ok": False,
                "error": f"não consegui ler o formulário: {exc}"}
    status = bridge.form_status(detail)
    if status is not None and status != "pending":
        bridge.forget_question_wait(state_dir, session_id, form_id)
        _drop_question_from_cache(state_dir, session_id, form_id)
        return {"ok": False,
                "error": f"formulário {form_id} não está pendente "
                         f"(status: {status})"}
    fields = bridge.normalized_fields(detail.get("fields"))
    built = _answers_from_form(fields, form_values or {})
    if not built.get("ok"):
        return {"ok": False,
                "error": built.get("error") or "resposta inválida"}
    validation = bridge.validate_answer(detail, built["answer"])
    if not validation.get("ok"):
        return {"ok": False,
                "error": validation.get("error") or "resposta inválida"}
    try:
        bridge.reply_form(state_dir, session_id, form_id,
                          validation["answer"])
    except Exception as exc:
        return {"ok": False,
                "error": f"não consegui responder: {exc}"}
    record_audit = {
        "action": "reply_question",
        "authorized_by": "painel",
        "mission_id": mission_id,
        "session_id": session_id,
        "form_id": form_id,
        "answer": validation["answer"],
        "at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    warning = _audit_append(state_dir, record_audit)
    bridge.forget_question_wait(state_dir, session_id, form_id)
    _drop_question_from_cache(state_dir, session_id, form_id)
    result = {"ok": True, "mission_id": mission_id,
              "session_id": session_id, "form_id": form_id,
              "answer": validation["answer"]}
    if warning:
        result["warning"] = f"falha ao auditar em approvals.jsonl: {warning}"
    return result


def interrupt_question(mission_id: str, session_id: str, form_id: str, *,
                       state_dir: Path = STATE_DIR,
                       close_mission=None, interrupt=None) -> dict:
    """Interrompe a sessão e encerra a missão sem reenvio (ação manual)."""
    state_dir = Path(state_dir)
    if _state_paused(state_dir):
        return {"ok": False,
                "error": "fila pausada (PAUSED); retome a fila para "
                         "interromper perguntas"}
    mission_id = str(mission_id or "").strip()
    session_id = str(session_id or "").strip()
    form_id = str(form_id or "").strip()
    if not mission_id or not session_id or not form_id:
        return {"ok": False,
                "error": "mission_id, session_id e form_id são obrigatórios"}
    state = _read_json(state_dir / "dispatcher" / "state.json") or {}
    record = (state.get("missions") or {}).get(mission_id)
    if not isinstance(record, dict):
        return {"ok": False, "error": f"missão {mission_id} não registrada"}
    if record.get("state") not in ("RUNNING", "DISPATCHING"):
        return {"ok": False,
                "error": f"missão {mission_id} está {record.get('state')}; "
                         "não há pergunta ativa"}
    if str(record.get("session_id") or "") != session_id:
        return {"ok": False,
                "error": "session_id não corresponde à missão"}
    worktree = str(record.get("worktree") or "")
    question = {
        "mission_id": mission_id, "session_id": session_id,
        "form_id": form_id, "agent": record.get("agent"),
        "worktree": worktree,
        "seat": Path(worktree).name if worktree else "",
        "title": "Pergunta do agente", "first_seen": None,
    }
    for pending in pending_questions(state_dir):
        if isinstance(pending, dict) and \
                pending.get("session_id") == session_id and \
                pending.get("form_id") == form_id:
            question.update(pending)
            break
    import coord_question_bridge as bridge
    reason = (
        f"interrupção manual pelo mantenedor: pergunta {form_id} sem "
        f"resposta (sessão {session_id}); sessão interrompida e missão "
        "encerrada sem reenvio")
    outcome = bridge.interrupt_and_close_question(
        state_dir, question, reason=reason, action="question-interrupt",
        interrupt=interrupt, close_mission=close_mission)
    close_result = outcome.get("close_result")
    close_state = (close_result or {}).get("state") \
        if isinstance(close_result, dict) else None
    record_audit = {
        "action": "interrupt_question",
        "authorized_by": "painel",
        "mission_id": mission_id,
        "session_id": session_id,
        "form_id": form_id,
        "escalation_file": outcome.get("escalation_file"),
        "interrupted": bool(outcome.get("interrupted")),
        "state": close_state,
        "errors": outcome.get("errors") or [],
        "at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    warning = _audit_append(state_dir, record_audit)
    bridge.forget_question_wait(state_dir, session_id, form_id)
    _drop_question_from_cache(state_dir, session_id, form_id)
    result = {
        "ok": bool(outcome.get("ok")),
        "mission_id": mission_id,
        "session_id": session_id,
        "form_id": form_id,
        "escalation_file": outcome.get("escalation_file"),
        "interrupted": bool(outcome.get("interrupted")),
        "state": close_state,
        "errors": outcome.get("errors") or [],
    }
    if not result["ok"]:
        result["error"] = ("; ".join(result["errors"])
                           or "não foi possível encerrar a missão")
    if warning:
        result["warning"] = f"falha ao auditar em approvals.jsonl: {warning}"
    return result


def approve_proposal(filename: str, state_dir: Path = STATE_DIR,
                     repo: Path = REPO) -> dict:
    name = Path(filename).name
    proposal = state_dir / "proposals" / name
    if not proposal.is_file():
        return {"ok": False, "error": "proposta não encontrada"}
    result = subprocess.run(
        ["python3", str(repo / ".opencode" / "scripts" / "coord_coordinator.py"),
         "--backlog", str(repo / "docs" / "operations" / "BACKLOG.md"),
         "--approve-proposal", str(proposal)],
        capture_output=True, text=True, timeout=120)
    return {"ok": result.returncode == 0,
            "output": (result.stdout or result.stderr)[-2000:]}


def _path_inside_worktree(worktree, raw_path) -> bool:
    if not isinstance(raw_path, str) or not raw_path.strip():
        return False
    path = raw_path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    if (not path or path.startswith("/")
            or re.match(r"^[A-Za-z]:", path)):
        return False
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return False
    try:
        root = Path(worktree).resolve()
        candidate = root.joinpath(*parts).resolve()
        candidate.relative_to(root)
    except (OSError, ValueError):
        return False
    return candidate != root


def _worktree_under_pool(state_root: Path, worktree) -> bool:
    try:
        wt = Path(str(worktree)).resolve()
        expected = (Path(state_root) / "worktrees").resolve()
    except (OSError, ValueError):
        return False
    return wt.parent == expected and bool(
        re.fullmatch(r"worker-[1-9][0-9]*", wt.name))


def _worktree_clean_for_batch(worktree) -> tuple[bool, str | None]:
    try:
        import coord_ops
        info = coord_ops.worktree_git_status(Path(str(worktree)))
    except Exception as exc:
        return False, f"não foi possível ler status da worktree: {exc}"
    if not info.get("is_git"):
        return False, info.get("error") or "worktree não é git"
    if info.get("error"):
        return False, str(info["error"])
    if info.get("dirty"):
        return False, (
            f"worktree suja ({_pt_plural(int(info.get('dirty_count') or 0), 'arquivo', 'arquivos')}); "
            "reconciliar antes do próximo ciclo")
    return True, None


def _batch_escalation_terms(coord) -> list[str]:
    terms = []
    raw_terms = list(getattr(coord, "ESCALATION_KEYWORDS", ()) or ())
    raw_terms += ["schema", "trust", "release", "merge",
                  "decisao de produto", "decisão de produto"]
    for term in raw_terms:
        normalized = _norm_text(term)
        if normalized and normalized not in terms:
            terms.append(normalized)
    return terms


def _batch_text_blob(proposal: dict, mission: dict) -> str:
    parts = []
    for key in ("title", "decision", "reason", "instructions", "summary"):
        value = proposal.get(key)
        if value is not None:
            parts.append(str(value))
    for key in ("instructions", "scope", "task_type", "risk_reason"):
        value = mission.get(key)
        if value is not None:
            parts.append(str(value))
    blob = " ".join(_norm_text(" ".join(parts)).split())
    # O template padrão do coordenador contém a cláusula negativa
    # "sem commit, sem push, sem PR, sem merge, sem schema/TRUST/release".
    # Ela é uma proibição (não uma decisão pendente) e não pode fazer
    # toda proposta legítima cair na política de escalação. Removemos
    # apenas essa cláusula exata antes de procurar termos de escalação.
    blob = re.sub(
        r"sem commit, sem push, sem pr, sem merge, "
        r"sem schema/trust/release\.?", " ", blob)
    return " ".join(blob.split())


def _batch_is_paid_override(validated: dict, mission: dict) -> bool:
    if validated.get("paid_criterion") or mission.get("paid_criterion"):
        return True
    for source in (validated, mission):
        ref = source.get("model_ref")
        if isinstance(ref, str) and ref.strip():
            provider = ref.strip().split("/", 1)[0]
            if provider == "opencode-go":
                return True
    return False


def approve_batch(state_dir: Path = STATE_DIR, *, max_items=3) -> dict:
    """Aprova em lote propostas de baixo risco, com política fechada.

    Clique humano explícito; watcher_auto_approve continua false. Só
    enfileira propostas action=propose que passam em validate_mission,
    têm paths não vazios dentro da worktree, classify_risk=low, nenhum
    termo de escalação em título/decisão/instruções, worktree sob
    <state>/worktrees/worker-N limpa, sem conflito de paths/WIP com
    lote/missões ativas e dentro do orçamento diário. A gravação ocorre
    sob _panel_queue_lock + _panel_state_lock reutilizando
    coord_coordinator.approve_proposal (PAUSED, enabled, dedup e
    numeração atômica NNN.json preservados) e audita approve_batch.
    """
    requested_raw = 3 if max_items is None or max_items == "" else max_items
    try:
        requested = int(requested_raw)
    except (TypeError, ValueError):
        return {"ok": False, "error": "max_items inválido"}
    if isinstance(requested_raw, bool) or requested < 1:
        return {"ok": False, "error": "max_items deve ser inteiro >= 1"}
    limit = min(requested, 5)
    state_dir = Path(state_dir)
    root = state_dir
    state_file = root / "dispatcher" / "state.json"
    queue_dir = root / "queue"
    proposals_dir = root / "proposals"
    if _state_paused(root):
        return {"ok": False, "error": (
            "fila pausada (PAUSED); retome a fila para aprovar em lote")}
    try:
        import coord_dispatcher as disp
        import coord_coordinator as coord
        import coord_dispatcher_auto as auto
    except Exception as exc:
        return {"ok": False, "error": f"módulos da automação indisponíveis: {exc}"}
    try:
        config = auto.load_config(str(state_file))
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if not config.get("enabled"):
        return {"ok": False, "error": (
            "Fase 2 desligada (auto.json ausente ou enabled=false); "
            "nada aprovado em lote")}
    try:
        state = disp.load_state(str(state_file))
    except Exception as exc:
        return {"ok": False, "error": f"estado ilegível: {exc}"}
    usage = auto.daily_usage(state)
    initial_block = auto.budget_block(config, usage)
    if initial_block:
        return {"ok": False, "error": (
            f"orçamento diário da Fase 2: {initial_block}; "
            "nada aprovado em lote")}
    if not proposals_dir.is_dir():
        return {"ok": False, "error": "nenhuma proposta encontrada",
                "approved": [], "skipped": []}
    terms = _batch_escalation_terms(coord)
    queued_ids = set()
    if queue_dir.is_dir():
        for name in os.listdir(queue_dir):
            if not name.endswith(".json"):
                continue
            data = _read_json(queue_dir / name)
            if isinstance(data, dict) and data.get("mission_id"):
                queued_ids.add(str(data["mission_id"]))

    def evaluate(proposal_file: Path, proposal_data: dict, current_state: dict,
                 extra_missions: list[dict], current_usage: dict,
                 already_selected: int) -> tuple[dict | None, str | None]:
        if proposal_data.get("action") != "propose" or \
                not isinstance(proposal_data.get("mission"), dict):
            return None, "não é proposta enfileirável (action=propose)"
        mission_raw = proposal_data["mission"]
        try:
            validated = disp.validate_mission(dict(mission_raw))
        except Exception as exc:
            return None, f"validate_mission: {exc}"
        mission_id = validated["mission_id"]
        if mission_id in (current_state.get("missions") or {}) or \
                mission_id in queued_ids or \
                any(m.get("mission_id") == mission_id
                    for m in extra_missions):
            return None, f"missão {mission_id} já registrada/enfileirada"
        paths = validated.get("paths")
        worktree = validated.get("worktree")
        if not isinstance(paths, list) or not paths:
            return None, "paths vazios"
        if not all(_path_inside_worktree(worktree, p) for p in paths):
            return None, "path fora da worktree"
        if validated.get("risk") != "low" or \
                disp.classify_risk(paths).get("risk") != "low":
            return None, (
                "classify_risk não é low: "
                f"{validated.get('risk_reason') or validated.get('risk')}")
        blob = _batch_text_blob(proposal_data, mission_raw)
        for term in terms:
            if term in blob:
                return None, f"termo de escalação no texto: {term}"
        if _batch_is_paid_override(validated, mission_raw):
            return None, "modelo pago/override D-014 exige aprovação individual"
        if not _worktree_under_pool(root, worktree):
            return None, "worktree fora de <state>/worktrees/worker-N"
        clean, clean_error = _worktree_clean_for_batch(worktree)
        if not clean:
            return None, clean_error or "worktree suja"
        conflict = disp.path_lock_conflict(
            current_state, validated, extra_active=extra_missions)
        if conflict:
            return None, conflict
        wip = disp.wip_conflict(
            current_state, validated, extra_active=extra_missions)
        if wip:
            return None, wip
        simulated = dict(current_usage)
        simulated["missions"] = int(current_usage.get("missions") or 0) \
            + int(already_selected)
        budget = auto.budget_block(config, simulated)
        if budget:
            return None, f"orçamento do lote: {budget}"
        return validated, None

    selected: list[dict] = []
    skipped: list[dict] = []
    try:
        proposal_files = sorted(proposals_dir.glob("*.json"))
    except OSError as exc:
        return {"ok": False, "error": f"não foi possível listar propostas: {exc}"}
    for proposal_file in proposal_files:
        data = _read_json(proposal_file)
        if not isinstance(data, dict):
            skipped.append({"file": proposal_file.name,
                            "reason": "JSON inválido"})
            continue
        if data.get("action") != "propose":
            continue
        if len(selected) >= limit:
            skipped.append({"file": proposal_file.name,
                            "reason": f"limite do lote ({limit})"})
            continue
        validated, reason = evaluate(
            proposal_file, data, state, [m["mission"] for m in selected],
            usage, len(selected))
        if validated is None:
            skipped.append({"file": proposal_file.name,
                            "reason": reason or "não elegível"})
            continue
        selected.append({"file": proposal_file.name,
                         "path": proposal_file,
                         "proposal": data,
                         "mission": validated})
    if not selected:
        detail = skipped[0]["reason"] if skipped else "nenhuma proposta"
        return {
            "ok": False,
            "error": f"nenhuma proposta elegível para lote ({detail})",
            "approved": [], "count": 0, "max_items": limit,
            "skipped": skipped,
        }
    approved: list[dict] = []
    skipped_extra: list[dict] = []
    audit_warning = None
    try:
        with _panel_queue_lock(queue_dir):
            with _panel_state_lock(state_file):
                if _state_paused(root):
                    return {"ok": False, "error": (
                        "fila pausada (PAUSED); nada aprovado em lote"),
                        "approved": [], "count": 0, "skipped": skipped}
                try:
                    fresh_config = auto.load_config(str(state_file))
                    fresh_state = disp.load_state(str(state_file))
                except Exception as exc:
                    return {"ok": False, "error": str(exc),
                            "approved": [], "count": 0, "skipped": skipped}
                if not fresh_config.get("enabled"):
                    return {"ok": False, "error": (
                        "Fase 2 desligada; nada aprovado em lote"),
                        "approved": [], "count": 0, "skipped": skipped}
                fresh_usage = auto.daily_usage(fresh_state)
                fresh_block = auto.budget_block(fresh_config, fresh_usage)
                if fresh_block:
                    return {"ok": False, "error": (
                        f"orçamento diário da Fase 2: {fresh_block}; "
                        "nada aprovado em lote"),
                        "approved": [], "count": 0, "skipped": skipped}
                extra_missions: list[dict] = []
                for candidate in selected:
                    validated, reason = evaluate(
                        candidate["path"], candidate["proposal"],
                        fresh_state, extra_missions, fresh_usage,
                        len(approved))
                    if validated is None:
                        skipped_extra.append({
                            "file": candidate["file"],
                            "reason": reason or "não elegível"})
                        continue
                    simulated = dict(fresh_usage)
                    simulated["missions"] = int(
                        fresh_usage.get("missions") or 0) + len(approved)
                    budget = auto.budget_block(fresh_config, simulated)
                    if budget:
                        skipped_extra.append({
                            "file": candidate["file"],
                            "reason": f"orçamento do lote: {budget}"})
                        continue
                    try:
                        outcome = coord.approve_proposal(
                            str(candidate["path"]),
                            queue_dir=str(queue_dir),
                            state_path=str(state_file),
                            queue_locked=True)
                    except Exception as exc:
                        skipped_extra.append({
                            "file": candidate["file"],
                            "reason": str(exc)})
                        continue
                    approved.append({
                        "mission_id": validated["mission_id"],
                        "queue_file": outcome["queue_file"],
                        "proposal_file": str(candidate["path"]),
                    })
                    extra_missions.append(validated)
                if approved:
                    all_skipped = skipped + skipped_extra
                    record = {
                        "action": "approve_batch",
                        "authorized_by": "painel",
                        "at": datetime.datetime.now(
                            datetime.timezone.utc).isoformat(
                                timespec="seconds"),
                        "max_items": limit,
                        "requested_max_items": requested,
                        "mission_ids": [item["mission_id"]
                                        for item in approved],
                        "queue_files": [item["queue_file"]
                                        for item in approved],
                        "proposal_files": [item["proposal_file"]
                                           for item in approved],
                        "skipped": all_skipped[:50],
                    }
                    audit_warning = _audit_append(root, record)
    except Exception as exc:
        return {"ok": False, "error": f"falha ao gravar lote: {exc}",
                "approved": approved, "count": len(approved),
                "skipped": skipped + skipped_extra}
    if not approved:
        detail = (skipped_extra[0]["reason"]
                  if skipped_extra else "nenhuma proposta elegível")
        return {
            "ok": False,
            "error": f"nenhuma proposta elegível para lote ({detail})",
            "approved": [], "count": 0, "max_items": limit,
            "skipped": skipped + skipped_extra,
        }
    result = {
        "ok": True,
        "approved": approved,
        "count": len(approved),
        "mission_ids": [item["mission_id"] for item in approved],
        "queue_files": [item["queue_file"] for item in approved],
        "max_items": limit,
        "requested_max_items": requested,
        "skipped": skipped + skipped_extra,
    }
    if audit_warning:
        result["warning"] = (
            f"falha ao auditar em approvals.jsonl: {audit_warning}")
    return result


def archive_artifacts(state_dir: Path = STATE_DIR, *,
                      older_than_hours: float = 24.0,
                      dry_run: bool = False,
                      authorized_by: str = "painel") -> dict:
    """Higiene explícita: arquiva concluídos/órfãos via coord_ops."""
    try:
        import coord_ops
        return coord_ops.archive_artifacts(
            state_dir, older_than_hours=older_than_hours,
            dry_run=dry_run, authorized_by=authorized_by)
    except Exception as exc:
        return {"ok": False, "error": f"falha na higiene: {exc}"}


def ops_status(state_dir: Path = STATE_DIR) -> dict:
    try:
        import coord_ops
        return coord_ops.status(state_dir)
    except Exception as exc:
        return {"ok": False, "error": f"falha no status de ops: {exc}"}


def set_paused(paused: bool, state_dir: Path = STATE_DIR) -> dict:
    for path in (state_dir / "PAUSED", state_dir / "dispatcher" / "PAUSED"):
        if paused:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("pausado pelo painel\n", encoding="utf-8")
        elif path.exists():
            path.unlink()
    return {"ok": True, "paused": paused}


def resume_mission(mission_id: str, state_dir: Path = STATE_DIR,
                   repo: Path = REPO) -> dict:
    """AUTO-7: dispara a retomada reconciliada no despachante.

    Não reenfileira mais um -R1 cego: valida o estado resumível e lança
    em segundo plano ``coord_dispatcher.py --resume-limited`` (o painel é
    single-thread; o despacho pode durar minutos). O despachante faz a
    reconciliação somente leitura, o claim DISPATCHING sob lock, revalida
    PAUSED/orçamento/WIP/paths e audita a renovação em approvals.jsonl.
    """
    state_dir = Path(state_dir)
    mission_id = str(mission_id or "").strip()
    if not mission_id:
        return {"ok": False, "error": "missão inválida"}
    if _state_paused(state_dir):
        return {"ok": False,
                "error": "fila pausada (PAUSED); retome a fila para "
                         "retomar a missão"}
    state_file = state_dir / "dispatcher" / "state.json"
    state = _read_json(state_file) or {}
    current = (state.get("missions") or {}).get(mission_id) or {}
    if not isinstance(current, dict) or not current:
        return {"ok": False,
                "error": f"missão {mission_id} não encontrada no estado"}
    previous_state = current.get("state")
    if previous_state not in _LIMITED_STATES:
        return {"ok": False,
                "error": f"missão {mission_id} está {previous_state}; "
                         "retomada só para MODEL_LIMITED/BLOCKED_LIMIT"}
    script = Path(repo) / ".opencode" / "scripts" / "coord_dispatcher.py"
    if not script.is_file():
        return {"ok": False,
                "error": "despachante não encontrado no repositório"}
    cmd = [
        "python3", str(script),
        "--state", str(state_file),
        "--queue-dir", str(state_dir / "queue"),
        "--resume-limited", mission_id,
        "--resume-authorized-by", "painel",
        "--endpoint", _instance_endpoint(state_dir),
    ]
    auth_env = None
    if os.environ.get("PW"):
        auth_env = "PW"
    elif os.environ.get("OPENCODE_SERVER_PASSWORD"):
        auth_env = "OPENCODE_SERVER_PASSWORD"
    if auth_env:
        cmd += ["--auth-env", auth_env]
    try:
        proc = subprocess.Popen(cmd, close_fds=True, start_new_session=True)
    except Exception as exc:
        return {"ok": False, "error": f"falha ao chamar despachante: {exc}"}
    try:
        import threading
        threading.Thread(target=proc.wait, daemon=True).start()
    except Exception:
        pass
    record_audit = {
        "action": "resume_mission",
        "authorized_by": "painel",
        "mission_id": mission_id,
        "previous_state": previous_state,
        "mode": "background",
        "dispatcher": "coord_dispatcher.py --resume-limited",
        "pid": getattr(proc, "pid", None),
        "reconciliation": "somente leitura no despachante; checkpoint "
                          "reaproveitado; teto renovado com auditoria",
        "at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    warning = _audit_append(state_dir, record_audit)
    result = {
        "ok": True, "mission_id": mission_id,
        "state": "RESUME_STARTED", "previous_state": previous_state,
        "pid": getattr(proc, "pid", None), "queued": False,
    }
    if warning:
        result["warning"] = f"falha ao auditar em approvals.jsonl: {warning}"
    return result


def discard_mission(mission_id: str, reason: str | None = None,
                    state_dir: Path = STATE_DIR,
                    repo: Path = REPO) -> dict:
    """Descarta missão pelo despachante (sem rede, com auditoria)."""
    state_file = Path(state_dir) / "dispatcher" / "state.json"
    script = Path(repo) / ".opencode/scripts/coord_dispatcher.py"
    cmd = ["python3", str(script), "--state", str(state_file),
           "--discard-mission", str(mission_id)]
    if reason:
        cmd += ["--discard-reason", str(reason)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception as exc:
        return {"ok": False, "error": f"falha ao chamar despachante: {exc}"}
    try:
        data = json.loads(out.stdout or "{}")
    except ValueError:
        data = {}
    if out.returncode != 0 or data.get("blocked") or not data.get("state"):
        detail = (data.get("reason") or out.stderr or out.stdout
                  or "falha ao descartar")
        return {"ok": False, "error": str(detail).strip()[-300:]}
    return {"ok": True, "mission_id": mission_id,
            "state": data.get("state"),
            "previous_state": data.get("previous_state"),
            "closure": data.get("closure")}


def merge_pr(pr_url, runner=subprocess.run,
             repo_slug: str = DEFAULT_GITHUB_REPO,
             state_dir: Path = STATE_DIR):
    """Merge autorizado no painel: só PR aberto com checks verdes."""
    import re
    m = re.search(r"/pull/(\d+)", pr_url or "")
    if not m:
        return {"ok": False, "error": "PR não identificado"}
    number = m.group(1)
    view = runner(
        ["gh", "pr", "view", number, "--repo", repo_slug, "--json",
         "state,mergeable,statusCheckRollup,title"],
        capture_output=True, text=True, timeout=60)
    if view.returncode != 0:
        return {"ok": False, "error": "gh pr view falhou"}
    data = json.loads(view.stdout or "{}")
    if data.get("state") != "OPEN":
        return {"ok": False, "error": f"PR {data.get('state')}"}
    checks = data.get("statusCheckRollup") or []
    bad = [c for c in checks
           if c.get("conclusion") not in ("SUCCESS", "SKIPPED", None)
           or c.get("status") not in ("COMPLETED", None)]
    if bad:
        return {"ok": False, "error": "checks não estão verdes"}
    done = runner(
        ["gh", "pr", "merge", number, "--repo", repo_slug, "--merge"],
        capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        return {"ok": False, "error": (done.stderr or "merge falhou")[:300]}
    record = {"pr": int(number), "title": data.get("title"),
              "authorized_by": "painel",
              "at": datetime.datetime.now().isoformat(timespec="seconds")}
    state_dir.mkdir(parents=True, exist_ok=True)
    _PR_LIST_CACHE.pop(repo_slug, None)
    log = state_dir / "approvals.jsonl"
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {"ok": True, "merged": int(number), "title": data.get("title")}


def close_pr(pr_url, runner=subprocess.run,
             repo_slug: str = DEFAULT_GITHUB_REPO):
    import re
    m = re.search(r"/pull/(\d+)", pr_url or "")
    if not m:
        return {"ok": False, "error": "PR não identificado"}
    done = runner(
        ["gh", "pr", "close", m.group(1), "--repo", repo_slug,
         "--comment", "Fechado pelo painel por decisão do mantenedor."],
        capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        return {"ok": False, "error": (done.stderr or "falhou")[:300]}
    _PR_LIST_CACHE.pop(repo_slug, None)
    return {"ok": True, "closed": int(m.group(1))}


def start_item(item, paths_text, repo: Path = REPO,
               question_auto_answer: str = "off", guided: bool = False):
    """Começa um item do backlog pelo painel, sem terminal."""
    import re
    if not re.fullmatch(r"(BL|AUTO)-\d+", item or ""):
        return {"ok": False, "error": "item inválido"}
    if question_auto_answer not in ("off", "bounded"):
        return {"ok": False, "error": "question_auto_answer inválido"}
    if guided and question_auto_answer != "off":
        return {"ok": False,
                "error": "teste guiado usa perguntas ao vivo "
                         "(question_auto_answer=off)"}
    repo = Path(repo)
    cmd = ["python3", str(repo / ".opencode/scripts/coord_coordinator.py"),
           "--backlog", str(repo / "docs/operations/BACKLOG.md"),
           "--item", item, "--worktree", str(repo),
           "--seat-worktrees",
           "--question-auto-answer", question_auto_answer]
    if guided:
        cmd.append("--guided")
    paths = [p for p in (paths_text or "").split() if p]
    if paths:
        cmd += ["--paths", *paths]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    ok = "proposta gerada" in (out.stdout or "")
    return {"ok": ok, "item": item,
            "error": None if ok else (out.stdout or out.stderr)[-300:]}

def backlog_items(repo: Path = REPO):
    """Itens prontos do backlog para o seletor do painel.

    Lê o campo ``Estado/próxima ação:`` de cada seção ``### ID — título``
    e inclui somente itens ``pronto`` (ou sem o campo, compatibilidade).
    Concluído, adiado, bloqueado, em-ciclo e outros estados ficam fora do
    dropdown — dado stale (ex.: BL-115 concluído) não é oferecido.
    """
    import re
    repo = Path(repo)
    try:
        text = (repo / "docs/operations/BACKLOG.md").read_text(
            encoding="utf-8")
    except OSError:
        return []
    matches = list(re.finditer(
        r"^### ((?:BL|AUTO)-\d+) — (.+)$", text, re.M))
    items = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) \
            else len(text)
        block = text[match.end():end]
        state_match = re.search(
            r"Estado/próxima ação:\s*\*?\*?\s*([^\n]+)", block)
        if state_match is not None:
            raw = state_match.group(1).strip()
            bold = re.search(r"`([^`]+)`", raw)
            status = (bold.group(1) if bold else raw).strip()
            normalized = _norm_text(status).strip(" .:;-")
            if not normalized.startswith("pronto"):
                continue
        items.append((match.group(1), match.group(2).strip()))
    return items


def _brief(value, limit: int = 300) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


def action_message(path: str, result, form: dict) -> str:
    """Mensagem humana e específica para o resultado de uma ação POST."""
    data = result if isinstance(result, dict) else {}
    ok = bool(data.get("ok"))
    if ok:
        if path == "/approve":
            name = Path((form.get("file") or [""])[0]).name
            return (f"Proposta {name} aprovada." if name
                    else "Proposta aprovada.")
        if path == "/pause":
            return "Fila pausada."
        if path == "/resume":
            return "Fila retomada."
        if path == "/resume-mission":
            mid = (data.get("mission_id") or
                   (form.get("mission_id") or [""])[0])
            return (f"Retomada da missão {mid} iniciada: reconciliação "
                    "somente leitura, checkpoint reaproveitado e teto "
                    "renovado antes do envio.")
        if path == "/discard-mission":
            mid = (data.get("mission_id") or
                   (form.get("mission_id") or [""])[0])
            return f"Missão {mid} descartada."
        if path == "/expire-unknown":
            mid = (data.get("mission_id") or
                   (form.get("mission_id") or [""])[0])
            return (f"Expiração segura de {mid}: "
                    + (data.get("state") or data.get("reason")
                       or "sem efeito") + ".")
        if path == "/set-mission-model":
            mid = (data.get("mission_id") or
                   (form.get("mission_id") or [""])[0])
            if data.get("reset") or not data.get("model_ref"):
                return f"Missão {mid} voltou ao modelo automático."
            return (f"Modelo da missão {mid} definido como "
                    f"{data.get('model_ref')}.")
        if path == "/set-default-model":
            if data.get("reset") or not data.get("model_ref"):
                return "Padrão global voltou à rotação automática."
            return (f"Modelo padrão global definido como "
                    f"{data.get('model_ref')}.")
        if path == "/reply-question":
            fid = data.get("form_id") or (form.get("form_id") or [""])[0]
            return f"Resposta enviada para a pergunta {fid}."
        if path == "/interrupt-question":
            mid = (data.get("mission_id") or
                   (form.get("mission_id") or [""])[0])
            return f"Sessão interrompida e missão {mid} encerrada."
        if path == "/start-item":
            item = data.get("item") or (form.get("item") or [""])[0]
            return f"Missão iniciada para {item}."
        if path == "/close-pr":
            return f"PR #{data.get('closed')} fechado sem merge."
        if path == "/merge":
            return f"PR #{data.get('merged')} mergeado."
        if path == "/approve-batch":
            count = data.get("count") or len(data.get("approved") or [])
            ids = data.get("mission_ids") or []
            suffix = f": {', '.join(ids)}" if ids else ""
            return f"{count} proposta(s) aprovada(s) em lote{suffix}."
        if path == "/archive-artifacts":
            count = data.get("count") or len(data.get("moved") or [])
            if count:
                return (f"{count} artefato(s) arquivado(s) em *-arquivo/ "
                        "(nada apagado).")
            return "Nenhum artefato elegível para arquivar."
        if path == "/mentor-ask":
            return ("Pergunta enviada ao mentor; pensando… "
                    "O histórico atualiza em instantes.")
        if path == "/mentor-clear":
            return "Conversa do mentor arquivada sem apagar evidências."
        if path == "/mentor-intent":
            if data.get("dedup"):
                return "Intenção já estava registrada na Mesa de Decisões."
            return ("Intenção registrada na Mesa de Decisões; nada foi "
                    "enfileirado nem enviado ao coordenador ainda.")
        if path == "/mentor-forward":
            name = data.get("proposal_name") or Path(str(
                data.get("proposal_file") or "")).name
            return ("Intenção encaminhada ao coordenador: proposta "
                    f"{name or 'registrada'} aguardando aprovação humana "
                    "(nada enfileirado).")
        return "Ação concluída."
    prefix = {
        "/approve": "Não foi possível aprovar a proposta",
        "/pause": "Não foi possível pausar a fila",
        "/resume": "Não foi possível retomar a fila",
        "/resume-mission": "Não foi possível retomar a missão",
        "/discard-mission": "Não foi possível descartar a missão",
        "/expire-unknown": "Não foi possível expirar UNKNOWN com segurança",
        "/set-mission-model": "Não foi possível definir o modelo da missão",
        "/set-default-model": "Não foi possível definir o modelo padrão",
        "/reply-question": "Não foi possível responder à pergunta",
        "/interrupt-question": "Não foi possível interromper a sessão",
        "/start-item": "Não foi possível iniciar a missão",
        "/close-pr": "Não foi possível fechar o PR",
        "/merge": "Não foi possível fazer merge",
        "/approve-batch": "Não foi possível aprovar o lote",
        "/archive-artifacts": "Não foi possível arquivar os artefatos",
        "/mentor-ask": "Não foi possível perguntar ao mentor",
        "/mentor-clear": "Não foi possível limpar a conversa do mentor",
        "/mentor-intent": "Não foi possível registrar a intenção do mentor",
        "/mentor-forward": "Não foi possível encaminhar a intenção ao coordenador",
    }.get(path, "Não foi possível concluir a ação")
    detail = _brief(data.get("error") or data.get("output") or "")
    return f"{prefix}: {detail}" if detail else f"{prefix}."


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _write(self, body: bytes, content_type: str,
               status: int = 200,
               cache_control: str = "no-store",
               extra_headers: dict | None = None) -> None:
        if DEMO_MODE and content_type.startswith("text/html"):
            text = body.decode("utf-8", "replace")
            if 'data-demo="true"' not in text:
                text = text.replace("<body", '<body data-demo="true"', 1)
            if "<title>" in text and "MODO DEMO" not in text:
                text = text.replace("<title>", "<title>MODO DEMO — ", 1)
            banner = ('<div class="v2-demo-banner" role="status" '
                      'style="position:fixed;top:0;left:0;right:0;z-index:9999;'
                      'background:#f59e0b;color:#111;text-align:center;'
                      'font-weight:700;padding:.5rem;font-size:.9rem;">'
                      'MODO DEMO — DADOS SIMULADOS</div>')
            if "MODO DEMO — DADOS SIMULADOS" not in text:
                if "</body>" in text:
                    text = text.replace("</body>", banner + "</body>", 1)
                else:
                    text += banner
            body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, payload, status: int = 200) -> None:
        self._write(json.dumps(payload, ensure_ascii=False).encode(),
                    "application/json; charset=utf-8", status)

    def _sse_chunk(self, frame: str) -> bool:
        """Escreve um chunk HTTP/1.1 e faz flush; False se cliente saiu."""
        raw = frame.encode("utf-8")
        data = f"{len(raw):x}\r\n".encode("ascii") + raw + b"\r\n"
        try:
            self.wfile.write(data)
            self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            return False

    def _sse_peer_closed(self) -> bool:
        """Detecta FIN do cliente sem consumir bytes da requisição."""
        try:
            ready, _, _ = select.select([self.connection], [], [], 0)
            if not ready:
                return False
            data = self.connection.recv(
                1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
            return data == b""
        except (BlockingIOError, InterruptedError):
            return False
        except OSError:
            return True

    def _serve_sse(self) -> None:
        global _SSE_ACTIVE
        guard = coord_panel_ingest.check_loopback_request(
            self.headers, port=8765)
        if not guard.ok:
            self._json({"ok": False, "error": guard.reason}, guard.status)
            return
        with _SSE_LOCK:
            if _SSE_ACTIVE >= SSE_MAX_CLIENTS:
                body = json.dumps({
                    "ok": False,
                    "error": "limite de clientes SSE atingido",
                    "retry_after": 5,
                }, ensure_ascii=False).encode()
                self.send_response(503)
                self.send_header("Retry-After", "5")
                self.send_header("Content-Type",
                                 "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass
                return
            _SSE_ACTIVE += 1
        watcher = _get_state_watcher()
        q = None
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", SSE_CSP)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            q = watcher.subscribe()
            if not self._sse_chunk(coord_panel_stream.format_event(
                    "hello", watcher.hello_payload())):
                return
            next_ping = time.monotonic() + 15.0
            while True:
                try:
                    frame = q.get(timeout=1.0)
                except queue.Empty:
                    if self._sse_peer_closed():
                        return
                    if time.monotonic() < next_ping:
                        continue
                    frame = coord_panel_stream.format_event(
                        "ping", {"at": coord_panel_stream._iso_utc()})
                    next_ping = time.monotonic() + 15.0
                if frame is None or not self._sse_chunk(frame):
                    return
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            if q is not None:
                watcher.unsubscribe(q)
            self.close_connection = True
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except OSError:
                pass
            with _SSE_LOCK:
                _SSE_ACTIVE = max(0, _SSE_ACTIVE - 1)

    def _html_error(self, message: str, status: int = 404) -> None:
        body = (f"<!doctype html><html lang=pt-BR><meta charset=utf-8>"
                f"<meta name=viewport content='width=device-width,initial-scale=1'>"
                f"<body style='font-family:system-ui;background:#0f1722;"
                f"color:#e8eef5;padding:2rem;line-height:1.5'>"
                f"<p>{_esc(message)}</p><p><a style='color:#93c5fd' href='/'>"
                f"Voltar ao painel</a></p></body></html>").encode()
        self._write(body, "text/html; charset=utf-8", status)

    def _serve_v2_asset(self, path: str) -> None:
        """Assets v2 (whitelist) com no-store e CSP; lazy import do módulo v2."""
        import coord_panel_v2
        asset = coord_panel_v2.asset_response(path[len("/static/v2/"):])
        if asset is None:
            self._html_error("Recurso não encontrado.", 404)
            return
        body, content_type = asset
        self._write(body, content_type, cache_control="no-store",
                    extra_headers=coord_panel_v2.SECURITY_HEADERS)

    def _serve_v2_central(self, query: dict) -> None:
        """Central v2 somente leitura (F1): dados reais, zero POST/escrita."""
        import coord_panel_v2
        registry = safe_load_projects()
        project_id = (query.get("project") or [""])[0] or None
        if project_id:
            project = get_project(registry, project_id)
            if project is None:
                self._html_error("Projeto não encontrado.", 404)
                return
        else:
            project = get_project(registry, None)
        overview = collect_overview(registry, include_github=False)
        entry = next((item for item in overview["entries"]
                      if project is not None
                      and item["project"]["id"] == project["id"]), None)
        snap = entry["snapshot"] if isinstance(entry, dict) else None
        scene = (scene_api(project["id"], registry)
                 if project is not None else
                 {"ok": False, "paused": False, "seats": [],
                  "lighting": "dim"})
        config = snap.get("config_status") if isinstance(snap, dict) else None
        canonical = self._v2_canonical_payload(overview)
        context = {
            "registry": registry,
            "project": project,
            "snapshot": snap,
            "scene": scene,
            "config": config if isinstance(config, dict) else None,
            "decisions": canonical["decisions"],
            "attention_items": canonical["attention_items"],
            "info_items": canonical["info_items"],
            "canonical": canonical["canonical"],
            "attention_count": canonical["canonical"]["attention_count"],
            "info_count": canonical["canonical"]["info_count"],
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        page = coord_panel_v2.render_central(context)
        self._write(page.encode("utf-8"), "text/html; charset=utf-8",
                    cache_control="no-store",
                    extra_headers=coord_panel_v2.SECURITY_HEADERS)

    def _v2_canonical_payload(self, overview: dict) -> dict:
        """Agrega decisões + overview.attention com a regra canônica do v2."""
        import coord_panel_v2
        decisions = []
        for item in overview["entries"]:
            snap_item = item.get("snapshot")
            if not isinstance(snap_item, dict):
                continue
            project_entry = item.get("project") or {}
            entry_pid = str(project_entry.get("id") or "")
            for decision in snap_item.get("pending_decisions") or []:
                if not isinstance(decision, dict):
                    continue
                entry = dict(decision)
                if entry_pid and not entry.get("project_id"):
                    entry["project_id"] = entry_pid
                decisions.append(entry)
        attention_items = [item for item in (overview.get("attention") or [])
                           if isinstance(item, dict)]
        info_items = [item for item in decisions
                      if coord_panel_v2._is_attention_item(item) is False]
        canonical = coord_panel_v2.canonical_chamados(
            decisions, attention_items)
        return {"decisions": decisions, "attention_items": attention_items,
                "info_items": info_items, "canonical": canonical}

    def _serve_v2_chamados(self, query: dict) -> None:
        """Chamados v2 globais (F2): lista canônica + Briefing, zero escrita."""
        import coord_panel_v2
        registry = safe_load_projects()
        raw_filter = ((query.get("project") or query.get("base") or [""])[0]
                      or "").strip()
        if raw_filter and get_project(registry, raw_filter) is None:
            self._html_error("Projeto não encontrado.", 404)
            return
        overview = collect_overview(registry, include_github=False)
        payload = self._v2_canonical_payload(overview)
        context = {
            "registry": registry,
            "filter_project": raw_filter,
            "decisions": payload["decisions"],
            "attention_items": payload["attention_items"],
            "info_items": payload["info_items"],
            "canonical": payload["canonical"],
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        page = coord_panel_v2.render_chamados(context)
        self._write(page.encode("utf-8"), "text/html; charset=utf-8",
                    cache_control="no-store",
                    extra_headers=coord_panel_v2.SECURITY_HEADERS)

    def _serve_v2_missoes(self, query: dict) -> None:
        """Missões v2 por base (F3): dados reais, ações só com gesto."""
        import coord_panel_v2
        registry = safe_load_projects()
        project_id = (query.get("project") or [""])[0] or None
        if project_id:
            project = get_project(registry, project_id)
            if project is None:
                self._html_error("Projeto não encontrado.", 404)
                return
        else:
            project = get_project(registry, None)
        overview = collect_overview(registry, include_github=False)
        entry = next((item for item in overview["entries"]
                      if project is not None
                      and item["project"]["id"] == project["id"]), None)
        snap = entry["snapshot"] if isinstance(entry, dict) else None
        scene = (scene_api(project["id"], registry)
                 if project is not None else
                 {"ok": False, "paused": False, "seats": [],
                  "tasks_today": {"queued": []}})
        config = snap.get("config_status") if isinstance(snap, dict) else None
        payload = self._v2_canonical_payload(overview)
        context = {
            "registry": registry,
            "project": project,
            "snapshot": snap,
            "scene": scene,
            "config": config if isinstance(config, dict) else None,
            "decisions": payload["decisions"],
            "attention_items": payload["attention_items"],
            "info_items": payload["info_items"],
            "canonical": payload["canonical"],
            "query": (query.get("q") or [""])[0].strip(),
            "all": (query.get("all") or [""])[0] == "1",
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        page = coord_panel_v2.render_missoes(context)
        self._write(page.encode("utf-8"), "text/html; charset=utf-8",
                    cache_control="no-store",
                    extra_headers=coord_panel_v2.SECURITY_HEADERS)

    def _serve_v2_arquivo(self, query: dict) -> None:
        """Arquivo v2 global (F4): timeline + entregas, zero POST/escrita."""
        import coord_panel_v2
        registry = safe_load_projects()
        project_id = str((query.get("project") or [""])[0] or "")
        if project_id and get_project(registry, project_id) is None:
            self._html_error("Projeto não encontrado.", 404)
            return
        overview = collect_overview(registry, include_github=False)
        payload = self._v2_canonical_payload(overview)
        context = {
            "registry": registry,
            "overview": overview,
            "project_id": project_id,
            "period": str((query.get("period") or ["all"])[0] or "all"),
            "kind": str((query.get("kind") or [""])[0] or ""),
            "agent": str((query.get("agent") or [""])[0] or ""),
            "mission": str((query.get("mission") or [""])[0] or ""),
            "q": str((query.get("q") or [""])[0] or ""),
            "deliveries_all": str((query.get("all") or [""])[0] or "") == "1",
            "canonical": payload["canonical"],
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        page = coord_panel_v2.render_arquivo(context)
        self._write(page.encode("utf-8"), "text/html; charset=utf-8",
                    cache_control="no-store",
                    extra_headers=coord_panel_v2.SECURITY_HEADERS)

    def _serve_v2_inteligencia(self, query: dict) -> None:
        """Inteligência v2 (F5): abas Mentor/Supervisor/Config/Bases/Sistema."""
        import coord_panel_v2
        registry = safe_load_projects()
        project_id = str((query.get("project") or [""])[0] or "")
        if project_id and get_project(registry, project_id) is None:
            self._html_error("Projeto não encontrado.", 404)
            return
        tab = str((query.get("tab") or ["mentor"])[0] or "mentor").lower()
        if tab not in ("mentor", "supervisor", "config", "bases", "sistema"):
            tab = "mentor"
        overview = collect_overview(registry, include_github=False)
        payload = self._v2_canonical_payload(overview)
        project = get_project(registry, project_id) if project_id else get_project(registry, None)
        selected_id = project["id"] if isinstance(project, dict) else ""
        entry = next((item for item in overview["entries"]
                      if isinstance(project, dict)
                      and item.get("project", {}).get("id") == project.get("id")), None)
        snap = entry.get("snapshot") if isinstance(entry, dict) else None
        scene = (scene_api(selected_id, registry)
                 if selected_id else {"ok": False, "paused": False, "seats": [], "coordination": {}})
        mentor = mentor_api(selected_id, registry) if selected_id else {"ok": False, "error": "selecione uma base"}
        if selected_id and isinstance(project, dict) and project.get("state_dir"):
            state_dir = Path(str(project["state_dir"]))
            ops = {"ok": True, "status": ops_status(state_dir)}
            config = {"ok": True, "status": config_status(state_dir)}
        else:
            ops = {"ok": False, "status": {}}
            config = {"ok": False, "status": {}}
        projects_api_data = projects_api(registry)
        building = building_api(registry)
        context = {
            "registry": registry,
            "overview": overview,
            "project": project,
            "project_id": selected_id,
            "tab": tab,
            "snapshot": snap,
            "scene": scene,
            "mentor": mentor,
            "ops": ops,
            "config": config,
            "projects_api": projects_api_data,
            "building": building,
            "canonical": payload["canonical"],
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        page = coord_panel_v2.render_inteligencia(context)
        self._write(page.encode("utf-8"), "text/html; charset=utf-8",
                    cache_control="no-store",
                    extra_headers=coord_panel_v2.SECURITY_HEADERS)

    def do_POST(self):  # noqa: N802
        if DEMO_MODE:
            self._json({"ok": False,
                        "error": "ação desabilitada em modo demo"}, 403)
            return
        length = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(
            self.rfile.read(length).decode("utf-8", "replace"))
        allowed_paths = {
            "/approve", "/approve-batch", "/pause", "/resume",
            "/resume-mission", "/discard-mission",
            "/set-mission-model", "/set-default-model",
            "/reply-question", "/interrupt-question",
            "/start-item", "/close-pr", "/merge", "/expire-unknown",
            "/archive-artifacts", "/mentor-ask", "/mentor-clear",
            "/mentor-intent", "/mentor-forward",
        }
        if self.path not in allowed_paths:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        registry = safe_load_projects()
        project = get_project(
            registry, (form.get("project") or [""])[0] or None)
        if project is None:
            result = {"ok": False, "error": "projeto desconhecido"}
        elif not (project.get("capabilities") or {}).get("actions"):
            result = {
                "ok": False,
                "error": (f"projeto {project['name']} é somente leitura "
                          "(ações desabilitadas)"),
            }
        else:
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else STATE_DIR)
            repo = Path(project["repo_path"]) if project.get("repo_path") else REPO
            repo_slug = project.get("github") or ""
            value = (form.get("file") or form.get("mission_id") or [""])[0]
            if self.path == "/approve":
                result = approve_proposal(value, state_dir=state_dir, repo=repo)
            elif self.path == "/approve-batch":
                result = approve_batch(
                    state_dir=state_dir,
                    max_items=(form.get("max_items") or ["3"])[0])
            elif self.path == "/archive-artifacts":
                raw_hours = (form.get("older_than_hours") or ["24"])[0]
                try:
                    hours = float(raw_hours)
                    if hours < 0:
                        raise ValueError
                except (TypeError, ValueError):
                    result = {"ok": False,
                              "error": "older_than_hours inválido"}
                else:
                    result = archive_artifacts(
                        state_dir=state_dir, older_than_hours=hours,
                        dry_run=False, authorized_by="painel")
            elif self.path == "/mentor-ask":
                result = mentor_ask_async(
                    state_dir=state_dir, project_id=project["id"],
                    question=(form.get("question") or [""])[0],
                    project=project, repo=repo)
            elif self.path == "/mentor-clear":
                result = mentor_clear(
                    state_dir=state_dir, project_id=project["id"])
            elif self.path == "/mentor-intent":
                result = mentor_intent_create(
                    state_dir=state_dir, project_id=project["id"],
                    text=(form.get("text") or [""])[0],
                    proposal_file=(form.get("proposal_file") or [""])[0],
                    item_id=(form.get("item_id") or [""])[0],
                    paths=(form.get("paths") or [""])[0],
                    project=project, repo=repo)
            elif self.path == "/mentor-forward":
                result = mentor_forward(
                    state_dir=state_dir, project_id=project["id"],
                    intent_id=(form.get("intent_id") or
                               form.get("file") or
                               form.get("id") or [""])[0],
                    repo=repo,
                    backlog_path=_project_backlog_file(project, repo))
            elif self.path == "/pause":
                result = set_paused(True, state_dir=state_dir)
            elif self.path == "/resume":
                result = set_paused(False, state_dir=state_dir)
            elif self.path == "/resume-mission":
                result = resume_mission(value, state_dir=state_dir,
                                        repo=repo)
            elif self.path == "/discard-mission":
                result = discard_mission(
                    value, (form.get("reason") or [None])[0],
                    state_dir=state_dir, repo=repo)
            elif self.path == "/expire-unknown":
                confirmed = (form.get("allowed") or [""])[0] == "1"
                if not confirmed:
                    result = {"ok": False, "allowed": False,
                              "error": "ação requer confirmação do "
                                       "mantenedor"}
                else:
                    import coord_ops
                    client = coord_ops._local_client(state_dir)
                    result = coord_ops.expire_unknown_safe(
                        state_dir,
                        (form.get("mission_id") or [""])[0],
                        dry_run=False, authorized_by="painel",
                        client=client)
                    if not result.get("ok"):
                        result["allowed"] = False
            elif self.path == "/set-mission-model":
                result = set_mission_model(
                    (form.get("mission_id") or [""])[0],
                    (form.get("model_ref") or [""])[0],
                    criterion=(form.get("criterion") or [""])[0],
                    justification=(form.get("justification") or [""])[0],
                    state_dir=state_dir)
            elif self.path == "/set-default-model":
                result = set_default_model(
                    (form.get("model_ref") or [""])[0],
                    state_dir=state_dir)
            elif self.path == "/reply-question":
                result = reply_question(
                    (form.get("mission_id") or [""])[0],
                    (form.get("session_id") or [""])[0],
                    (form.get("form_id") or [""])[0],
                    form, state_dir=state_dir)
            elif self.path == "/interrupt-question":
                result = interrupt_question(
                    (form.get("mission_id") or [""])[0],
                    (form.get("session_id") or [""])[0],
                    (form.get("form_id") or [""])[0],
                    state_dir=state_dir)
            elif self.path == "/start-item":
                result = start_item(
                    (form.get("item") or [""])[0],
                    (form.get("paths") or [""])[0],
                    repo=repo,
                    question_auto_answer=(
                        form.get("question_auto_answer") or ["off"])[0],
                    guided=((form.get("guided") or [""])[0]
                            in ("1", "on", "true", "sim")),
                )
            elif self.path == "/close-pr":
                if not repo_slug:
                    result = {"ok": False,
                              "error": "projeto sem repositório GitHub configurado"}
                else:
                    result = close_pr((form.get("pr_url") or [""])[0],
                                      repo_slug=repo_slug)
            else:  # /merge
                if not repo_slug:
                    result = {"ok": False,
                              "error": "projeto sem repositório GitHub configurado"}
                else:
                    result = merge_pr((form.get("pr_url") or [""])[0],
                                      repo_slug=repo_slug,
                                      state_dir=state_dir)
        ok = bool(result.get("ok")) if isinstance(result, dict) else False
        msg = action_message(self.path, result, form)
        wants_json = (
            "application/json" in (self.headers.get("Accept") or "")
            or self.headers.get("X-Requested-With") == "fetch")
        if wants_json:
            payload = {"ok": ok, "message": msg}
            if isinstance(result, dict):
                for key in ("allowed", "state", "reason", "error"):
                    if key in result:
                        payload[key] = result[key]
            self._json(payload,
                       403 if result.get("allowed") is False else 200)
            return
        body = (f"<!doctype html><html lang=pt-BR><meta charset=utf-8>"
                f"<meta name=viewport content='width=device-width,initial-scale=1'>"
                f"<meta http-equiv=refresh content='1;url=/'>"
                f"<body style='font-family:system-ui;background:#0f1722;"
                f"color:#e8eef5;padding:2rem;line-height:1.5'>"
                f"<p>{_esc(('✅ ' if ok else '⚠️ ') + msg)}</p>"
                f"<p>voltando ao painel…</p></body></html>").encode()
        self._write(body, "text/html; charset=utf-8")

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        if path == "/manifest.webmanifest":
            self._write(json.dumps(MANIFEST).encode(),
                        "application/manifest+json")
            return
        if path == "/icon.svg":
            self._write(ICON_SVG.encode(), "image/svg+xml")
            return
        if path == "/sw.js":
            self._write(_service_worker_js().encode(), "text/javascript")
            return
        if path == "/offline":
            self._write(OFFLINE_HTML.encode(), "text/html; charset=utf-8")
            return
        if path == "/static/panel.css":
            self._write((PAGE_CSS + SHELL_CSS).encode(), "text/css; charset=utf-8",
                        cache_control="public, max-age=31536000, immutable")
            return
        if path == "/static/panel.js":
            self._write(PAGE_JS.encode(), "text/javascript; charset=utf-8",
                        cache_control="public, max-age=31536000, immutable")
            return
        if path == "/central":
            # alias compatível (canônico é /)
            self._serve_v2_central(query)
            return
        if path == "/chamados":
            self._serve_v2_chamados(query)
            return
        if path == "/missoes":
            self._serve_v2_missoes(query)
            return
        if path == "/arquivo":
            self._serve_v2_arquivo(query)
            return
        if path == "/inteligencia":
            self._serve_v2_inteligencia(query)
            return
        if path.startswith("/static/v2/"):
            self._serve_v2_asset(path)
            return
        if path == "/api/events":
            if DEMO_MODE:
                self._json({"ok": False,
                            "reason": "stream desligado em modo demo"}, 503)
                return
            self._serve_sse()
            return
        if path == "/api/projects":
            self._json(projects_api())
            return
        if path.startswith("/api/projects/") and path.endswith("/snapshot"):
            project_id = path[len("/api/projects/"):-len("/snapshot")].strip("/")
            registry = safe_load_projects()
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            snap = _project_snapshot(project)
            self._json({
                "project": {
                    "id": project["id"],
                    "name": project["name"],
                    "monogram": project["monogram"],
                    "color": project["color"],
                    "capabilities": project["capabilities"],
                },
                "configured": snap is not None,
                "snapshot": snap,
            })
            return
        if path == "/api/decisions":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False,
                            "error": "projeto não encontrado"}, 404)
                return
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else None)
            if not state_dir or not (project.get("capabilities") or {}).get("automation") \
                    or not state_dir.is_dir():
                self._json({"ok": False, "project_id": project["id"],
                            "error": "projeto sem automação configurada",
                            "items": [], "count": 0,
                            "attention_count": 0, "info_count": 0})
                return
            allowed = bool((project.get("capabilities") or {}).get("actions"))
            items = pending_decisions(
                state_dir, allowed=allowed,
                repo_slug=project.get("github") or "",
                project_id=project["id"])
            attention_count = _decision_attention_count(items)
            self._json({"ok": True, "project_id": project["id"],
                        "items": items, "count": len(items),
                        "attention_count": attention_count,
                        "info_count": len(items) - attention_count})
            return
        if path == "/api/config-status":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False,
                            "error": "projeto não encontrado"}, 404)
                return
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else None)
            if not state_dir or not (project.get("capabilities") or {}).get("automation"):
                self._json({"ok": False, "project_id": project["id"],
                            "error": "projeto sem automação configurada"})
                return
            status = config_status(state_dir)
            self._json({"ok": True, "project_id": project["id"],
                        "status": status})
            return
        if path == "/api/ops-status":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False,
                            "error": "projeto não encontrado"}, 404)
                return
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else None)
            if not state_dir or not (project.get("capabilities") or {}).get("automation"):
                self._json({"ok": False, "project_id": project["id"],
                            "error": "projeto sem automação configurada"})
                return
            status = ops_status(state_dir)
            self._json({"ok": bool(status.get("ok")),
                        "project_id": project["id"],
                        "status": status})
            return
        if path == "/api/building":
            self._json(building_api())
            return
        if path == "/api/mentor":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            if project_id and get_project(registry, project_id) is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            payload = mentor_api(project_id, registry)
            self._json(payload, 200)
            return
        if path == "/api/scene":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            if project_id and get_project(registry, project_id) is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            payload = scene_api(project_id, registry)
            self._json(payload, 200 if payload.get("ok") else 404)
            return
        if path == "/api/seat-dossier":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            if project_id and get_project(registry, project_id) is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            seat = (query.get("seat") or query.get("id") or [""])[0]
            payload = seat_dossier_api(project_id, seat, registry)
            self._json(payload, 200)
            return
        if path == "/api/timeline":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            if project_id and get_project(registry, project_id) is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            payload = timeline_events_api(project_id, registry)
            self._json(payload, 200)
            return
        if path == "/api/panel-fragment":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            name = (query.get("name") or [""])[0]
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            snap = _project_snapshot(project)
            if not isinstance(snap, dict):
                self._json({"ok": False, "error": "snapshot indisponível"}, 404)
                return
            if name == "ops":
                body = _ops_drawer_body_html(snap, project)
            elif name == "timeline":
                body = _timeline_drawer_body_html(snap, project)
            else:
                self._json({"ok": False, "error": "fragmento inválido"}, 400)
                return
            payload = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == "/api/attention":
            self._json(attention_api())
            return
        if path == "/api/agents":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            if project_id and get_project(registry, project_id) is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            self._json(agents_api(project_id, registry))
            return
        if path == "/api/model":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else None)
            if not state_dir or not (project.get("capabilities") or {}).get("automation"):
                self._json({"ok": False,
                            "error": "projeto sem automação configurada"})
                return
            self._json(model_catalog(state_dir))
            return
        if path.startswith("/api/session"):
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else None)
            if not state_dir or not (project.get("capabilities") or {}).get("automation"):
                self._json({"ok": False, "error": "projeto sem sessão configurada"})
                return
            self._json(session_messages(
                (query.get("mission") or [""])[0], state_dir=state_dir,
                seat=(query.get("seat") or [""])[0]))
            return
        if path == "/api/result-summary":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else None)
            if not state_dir or not (project.get("capabilities") or {}).get("automation"):
                self._json({"ok": False,
                            "error": "projeto sem resultados configurados"})
                return
            name = (query.get("file") or [""])[0]
            mission_id = (query.get("mission") or [""])[0]
            if not name and mission_id:
                state_data = _read_json(
                    state_dir / "dispatcher" / "state.json") or {}
                record = (state_data.get("missions") or {}).get(
                    mission_id) or {}
                result_path = record.get("result_file") if \
                    isinstance(record, dict) else None
                name = Path(str(result_path)).name if result_path \
                    else f"{mission_id}.md"
            content_result = result_content(name, state_dir=state_dir)
            if not content_result.get("ok"):
                self._json(content_result)
                return
            summary = result_summary(
                content_result["file"], state_dir=state_dir)
            payload = {"ok": True, "file": content_result["file"],
                       "summary": summary}
            payload.update({key: summary.get(key)
                            for key in RESULT_SUMMARY_KEYS})
            self._json(payload)
            return
        if path.startswith("/api/result"):
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            state_dir = (Path(project["state_dir"])
                         if project.get("state_dir") else None)
            if not state_dir or not (project.get("capabilities") or {}).get("automation"):
                self._json({"ok": False, "error": "projeto sem resultados configurados"})
                return
            self._json(result_content(
                (query.get("file") or [""])[0], state_dir=state_dir))
            return
        if path == "/api/snapshot":
            registry = safe_load_projects()
            project_id = (query.get("project") or [""])[0] or None
            project = get_project(registry, project_id)
            if project is None:
                self._json({"ok": False, "error": "projeto não encontrado"}, 404)
                return
            snap = _project_snapshot(project)
            if snap is None:
                self._json({"ok": False, "error": "projeto sem automação configurada"})
                return
            self._json(snap)
            return
        def _redir(location):
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        if path in ("/", "/index.html"):
            self._serve_v2_central(query)
            return
        if path == "/central":
            # alias/canonical para / (302 temporário)
            target = "/"
            if parsed.query:
                target += "?" + parsed.query
            _redir(target)
            return
        if path == "/hoje":
            target = "/"
            if parsed.query:
                target += "?" + parsed.query
            _redir(target)
            return
        if path in ("/projetos", "/projetos/"):
            registry = safe_load_projects()
            overview = collect_overview(registry)
            page = _render_projects_page(registry, overview)
            self._write(page.encode(), "text/html; charset=utf-8")
            return
        if path.startswith("/projetos/"):
            project_id = urllib.parse.unquote(path[len("/projetos/"):].strip("/"))
            # compatível: resolve Central daquela base (v2)
            q = dict(query)
            q["project"] = [project_id]
            self._serve_v2_central(q)
            return
        if path == "/agentes":
            # Redirect leve: assentos vivem em /projetos (links existentes preservados).
            self.send_response(302)
            self.send_header("Location", "/projetos")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/atencao":
            target = "/chamados"
            if parsed.query:
                target += "?" + parsed.query
            _redir(target)
            return
        if path == "/historico":
            target = "/arquivo"
            if parsed.query:
                target += "?" + parsed.query
            _redir(target)
            return
        self._html_error("Página não encontrada.", 404)

    def log_message(self, *args):  # silêncio: sem log de acesso
        pass


class PanelHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True



def _demo_prepare() -> tuple[Path, Path]:
    """Cria estado sintético determinístico para --demo (S5).

    Retorna (demo_state_root, config_path). Nunca toca estado real.
    """
    global DEMO_MODE, STATE_DIR
    global DEMO_MODE, STATE_DIR, DEMO_NOW
    DEMO_MODE = True
    DEMO_NOW = 1767360000.0  # 2026-01-02T12:00:00Z fixo para digest
    os.environ.pop("BETTER_TALKER_STATE_DIR", None)
    root = Path("/tmp/opencode/bt-panel-demo")
    import shutil
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    state_root = root / "state"
    # 3 projetos: 1 com automação, 2 sem
    projects = [
        ("better-talker", "Better Talker", True, state_root),
        ("alpha", "Projeto Alpha", False, root / "state-alpha"),
        ("beta", "Projeto Beta", False, root / "state-beta"),
    ]
    registry_projects = []
    for pid, name, auto, sdir in projects:
        _demo_write_project_state(sdir, pid, auto)
        registry_projects.append({
            "id": pid, "name": name, "monogram": pid[:2].upper(),
            "color": "#3b82f6", "state_dir": str(sdir),
            "repo_path": str(sdir / "repo"),
            "capabilities": {"automation": auto, "actions": auto},
        })
    config_path = root / "panel-projects.json"
    config_path.write_text(json.dumps(
        {"default_project": "better-talker", "projects": registry_projects},
        ensure_ascii=False, indent=2), encoding="utf-8")
    fixed = 1735689600  # 2025-01-01T00:00:00Z determinístico
    for pth in root.rglob("*"):
        try:
            os.utime(pth, (fixed, fixed))
        except OSError:
            pass
    STATE_DIR = state_root
    os.environ["BETTER_TALKER_PANEL_CONFIG"] = str(config_path)
    return state_root, config_path


def _demo_write_project_state(sdir: Path, pid: str, automation: bool) -> None:
    (sdir / "dispatcher").mkdir(parents=True, exist_ok=True)
    (sdir / "queue").mkdir(parents=True, exist_ok=True)
    (sdir / "results").mkdir(parents=True, exist_ok=True)
    (sdir / "proposals").mkdir(parents=True, exist_ok=True)
    (sdir / "escalations").mkdir(parents=True, exist_ok=True)
    (sdir / "worktrees" / "worker-1").mkdir(parents=True, exist_ok=True)
    (sdir / "worktrees" / "worker-2").mkdir(parents=True, exist_ok=True)
    (sdir / "worktrees" / "worker-3").mkdir(parents=True, exist_ok=True)
    (sdir / "approvals.jsonl").write_text("", encoding="utf-8")
    auto_cfg = {
        "enabled": automation,
        "workers": 3,
        "max_missions_per_day": 80,
        "max_tokens_per_day": 5000000,
        "max_paid_cost_per_day": 0.5,
        "watcher_auto_approve": False,
        "watcher_cleanup_backlog": False,
    }
    (sdir / "dispatcher" / "auto.json").write_text(
        json.dumps(auto_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    coord_cfg = {"question_policy": "forbid"}
    (sdir / "dispatcher" / "coordinator.json").write_text(
        json.dumps(coord_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    (sdir / "dispatcher" / "pr.json").write_text(
        json.dumps({"enabled": False}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    if not automation:
        (sdir / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {}, "evaluations": [], "model_limits": {}},
            ensure_ascii=False, indent=2), encoding="utf-8")
        return

    OLD_TS = "2027-01-01T10:00:00+00:00"
    missions = {
        "MISS-RUN": {
            "mission_id": "MISS-RUN", "agent": "A",
            "state": "RUNNING", "task_type": "execucao",
            "scope": "demo", "instructions": "demo",
            "authorization_reference": "demo",
            "attempt": 1, "session_id": "ses_demo_run",
            "worktree": str(sdir / "worktrees" / "worker-1"),
            "dispatched_at": "2027-01-02T10:00:00+00:00",
            "updated_at": "2027-01-02T10:05:00+00:00",
            "worktree_status_known": True, "changed_files": [],
            "pending_permissions": 0, "model": "opencode/hy4-flash-free",
            "coordinator": {"cycle_id": "C-DEMO", "item_id": "AUTO-1"},
        },
        "MISS-LIM": {
            "mission_id": "MISS-LIM", "agent": "B",
            "state": "MODEL_LIMITED", "task_type": "execucao",
            "scope": "demo", "instructions": "demo",
            "authorization_reference": "demo",
            "attempt": 1, "session_id": "ses_demo_lim",
            "worktree": str(sdir / "worktrees" / "worker-2"),
            "dispatched_at": "2027-01-02T09:00:00+00:00",
            "updated_at": "2027-01-02T09:05:00+00:00",
            "worktree_status_known": True, "changed_files": [],
            "pending_permissions": 0, "block_reason": "limite de modelo",
            "model": "opencode/hy4-flash-free",
            "coordinator": {"cycle_id": "C-DEMO", "item_id": "AUTO-2"},
        },
        "MISS-UNK": {
            "mission_id": "MISS-UNK", "agent": "C",
            "state": "UNKNOWN", "task_type": "diagnostico-produto",
            "scope": "demo", "instructions": "demo",
            "authorization_reference": "demo",
            "attempt": 1, "session_id": "ses_demo_unk",
            "worktree": str(sdir / "worktrees" / "worker-3"),
            "dispatched_at": OLD_TS, "updated_at": OLD_TS,
            "worktree_status_known": True, "changed_files": [],
            "pending_permissions": 0, "model": "opencode/hy4-flash-free",
            "coordinator": {"cycle_id": "C-DEMO", "item_id": "AUTO-3"},
            "evidence_final": {"time": {"updated": OLD_TS}},
            "last_progress_at": OLD_TS,
        },
    }
    # proposals
    (sdir / "proposals" / "001.json").write_text(json.dumps({
        "action": "propose",
        "mission": {"mission_id": "MISS-PROP1"},
        "instructions": "proposta demo 1",
        "coordinator": {"item_id": "AUTO-4", "stage": "proposta"},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (sdir / "proposals" / "002.json").write_text(json.dumps({
        "action": "propose",
        "mission": {"mission_id": "MISS-PROP2"},
        "instructions": "proposta demo 2",
        "coordinator": {"item_id": "AUTO-5", "stage": "proposta"},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (sdir / "dispatcher" / "state.json").write_text(json.dumps({
        "missions": missions, "evaluations": [], "model_limits": {},
    }, ensure_ascii=False, indent=2), encoding="utf-8")

def main() -> None:
    global DEMO_MODE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--once", action="store_true",
                        help="imprime o snapshot JSON e sai")
    parser.add_argument("--demo", action="store_true",
                        help="modo demo com estado sintético (S5)")
    args = parser.parse_args()
    if args.demo or os.environ.get("BETTER_TALKER_PANEL_DEMO") == "1":
        _demo_prepare()
    if args.once:
        print(json.dumps(snapshot(state_dir=STATE_DIR),
                         ensure_ascii=False, indent=2))
        return
    server = PanelHTTPServer(("127.0.0.1", args.port), Handler)
    mode = " (MODO DEMO — DADOS SIMULADOS)" if DEMO_MODE else ""
    print(f"painel em http://127.0.0.1:{args.port} (somente leitura){mode}")
    try:
        server.serve_forever()
    finally:
        _reset_state_watcher()


if __name__ == "__main__":
    main()
