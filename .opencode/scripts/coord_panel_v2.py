#!/usr/bin/env python3
"""Painel Better Talker v2 — esqueleto F0 (experimental, somente leitura).

Esta fatia entrega apenas a casca v2 e a rota experimental `/central`:

    GET /central?project=<id>       shell v2 read-only (dados reais)
    GET /static/v2/v2.css?v=<hash>  asset versionado (Cache-Control: no-store)
    GET /static/v2/v2.js?v=<hash>   asset versionado (Cache-Control: no-store)

Contratos desta fatia (F0):
- Este módulo NÃO importa `coord_panel` (evita ciclo). A cola mínima em
  `coord_panel.py` coleta snapshot/overview/scene/config com as funções
  existentes e entrega um contexto pronto para `render_central(ctx)`.
- Nenhum POST, nenhuma escrita, nenhum estado novo: tudo é derivado do
  estado real existente. Ações (Briefing/Chamados/Mentor) ficam para F2+.
- HTML v2 sem CSS/JS inline: apenas `/static/v2/v2.css` e
  `/static/v2/v2.js` (versão por hash) + CSP restritiva em
  `SECURITY_HEADERS`.
- Rotas legadas (`/`, `/projetos`, `/atencao`, `/historico`, `/hoje`,
  `/agentes`) permanecem intactas e sem CSP (comportamento antigo).

Inventário autoritativo (conferido em coord_panel.py na base 58b698fa):
ver `INVENTORY` abaixo e o resumo em `docs/operations/PHASE5_PANEL.md`.
"""
from __future__ import annotations

import hashlib
import html
import urllib.parse
from pathlib import Path

ASSET_DIR = Path(__file__).resolve().parent / "panel_v2"
ASSET_FILES = {
    "v2.css": "text/css; charset=utf-8",
    "v2.js": "text/javascript; charset=utf-8",
}
ASSET_VERSION_LENGTH = 12

# CSP restritiva para a casca v2: nada inline, nada de terceiros, sem
# frames e sem formulários para fora do próprio painel. Aplicada somente
# em /central e /static/v2/* (o legado continua como está).
CSP_POLICY = (
    "default-src 'self'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self'; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "manifest-src 'self'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}

# ---------------------------------------------------------------------------
# Inventário autoritativo (F0) — rotas, POSTs, kinds/ações e endpoints reais.
# Fonte: coord_panel.py (Handler.do_GET/do_POST, _decisions_from_snap,
# _project_attention_items e funções de API). Qualquer fatia futura deve
# atualizar este dicionário junto com o código (há teste de deriva).
# ---------------------------------------------------------------------------
INVENTORY = {
    "base_commit": "58b698fafa86bbfb2ebd47a4b8cfe1cc16956c99",
    "get_routes": {
        "/central": {
            "status": "v2-F0 experimental",
            "query": ["project"],
            "note": "shell v2 somente leitura; lazy import de coord_panel_v2",
        },
        "/": {
            "status": "legado",
            "query": ["project"],
            "note": "sala do projeto padrão (ou ?project=<id>)",
        },
        "/index.html": {"status": "legado", "note": "alias de /"},
        "/hoje": {"status": "legado", "note": "visão geral multi-projeto"},
        "/projetos": {"status": "legado", "note": "lista de bases"},
        "/projetos/<id>": {"status": "legado", "note": "sala do projeto"},
        "/agentes": {"status": "legado", "note": "302 -> /projetos"},
        "/atencao": {"status": "legado", "note": "atenção global"},
        "/historico": {
            "status": "legado",
            "query": ["project", "limit", "all"],
            "note": "histórico/entregas",
        },
        "/manifest.webmanifest": {"status": "legado", "note": "PWA manifest"},
        "/icon.svg": {"status": "legado", "note": "PWA ícone"},
        "/sw.js": {"status": "legado", "note": "service worker da casca"},
        "/offline": {"status": "legado", "note": "fallback offline"},
        "/static/panel.css": {"status": "legado", "note": "CSS antigo"},
        "/static/panel.js": {"status": "legado", "note": "JS antigo"},
        "/static/v2/v2.css": {"status": "v2-F0", "note": "CSS v2 no-store"},
        "/static/v2/v2.js": {"status": "v2-F0", "note": "JS v2 no-store"},
        "/api/projects": {
            "fields": [
                "default_project", "projects[] (id, name, monogram, color, "
                "capabilities, repo, automation, availability, "
                "unavailable_reason)", "attention_count (overview; inclui "
                "model_limited; difere de /api/decisions)",
            ],
        },
        "/api/projects/<id>/snapshot": {
            "fields": ["project", "configured", "snapshot"],
            "errors": "404 projeto desconhecido",
        },
        "/api/snapshot": {
            "query": ["project"],
            "fields": [
                "paused", "usage", "model_limits", "pending_queue",
                "pending_proposals", "auto_config", "coordinator_config",
                "pr_config", "queue", "missions", "proposals",
                "escalations", "pending_questions", "mentor_intents",
                "open_prs", "results", "config_status", "pending_decisions[]",
            ],
        },
        "/api/decisions": {
            "query": ["project"],
            "fields": [
                "ok", "project_id", "items[]", "count", "attention_count",
                "info_count",
            ],
            "item_fields": [
                "id", "kind", "kind_label", "severity", "title", "summary",
                "mission_id", "age_seconds", "actions[]", "action",
                "target{}", "project_id", "config_key?", "question?",
            ],
            "errors": "404 projeto desconhecido; ok=false se sem automação",
        },
        "/api/scene": {
            "query": ["project"],
            "fields": [
                "ok", "project_id", "paused", "seats[]", "coordination",
                "program", "tasks_tv", "tasks_today", "areas[]", "lighting",
            ],
            "seat_fields": [
                "id", "label", "project_id", "state", "text", "mission_id",
                "mission_state", "agent", "model", "attempt", "role",
                "role_label", "role_source", "elapsed_seconds",
                "live_available", "result_available", "dirty", "inactive",
                "timeline", "dossier",
            ],
        },
        "/api/config-status": {
            "query": ["project"],
            "fields": ["ok", "project_id", "status"],
            "status_fields": [
                "rotation_active", "default_model_ref", "rotation_warning",
                "dev_window", "coordinator_auto_answer",
                "max_auto_answers_per_cycle", "question_timeout_seconds",
                "paused", "budget (usage, limits, remaining)",
                "daily_usage (percent, level, usage, limits)", "mentor",
                "config_error", "warnings[]",
            ],
        },
        "/api/ops-status": {
            "query": ["project"],
            "fields": ["ok", "project_id", "status"],
        },
        "/api/building": {
            "fields": ["ok", "lobby", "projects[]", "generated_at"],
        },
        "/api/attention": {
            "fields": ["items[]", "count"],
            "note": "overview.attention: inclui model_limited e escalation; "
                    "use /api/decisions para attention_count canônico",
        },
        "/api/agents": {
            "query": ["project"],
            "fields": [
                "project_id", "paused", "seats[]", "all_seats[]",
                "coordination", "tasks_tv", "tasks_today", "areas[]",
                "lighting",
            ],
        },
        "/api/mentor": {
            "query": ["project"],
            "fields": [
                "ok", "project_id", "mentor (mode, read_only, autonomy, "
                "status, history[-20:], intents[], context, context_sha256)",
            ],
        },
        "/api/seat-dossier": {
            "query": ["project", "seat", "id"],
            "fields": ["ok", "project_id", "dossiê somente leitura"],
        },
        "/api/timeline": {
            "query": ["project"],
            "fields": [
                "ok", "mode", "read_only", "persisted", "project_id",
                "sources[]", "limit (80)", "total", "count", "truncated",
                "events[]",
            ],
        },
        "/api/panel-fragment": {
            "query": ["project", "name=ops|timeline"],
            "fields": ["HTML do fragmento (ops|timeline) ou JSON de erro"],
        },
        "/api/model": {
            "query": ["project"],
            "fields": ["ok", "loading", "observed_at", "free[]", "paid[]"],
        },
        "/api/session": {
            "query": ["project", "mission"],
            "fields": ["ok", "mission_id", "parts[]"],
        },
        "/api/result": {
            "query": ["project", "file"],
            "fields": ["ok", "file", "text"],
        },
        "/api/result-summary": {
            "query": ["project", "file", "mission"],
            "fields": ["ok", "file", "summary", "RESULT_SUMMARY_KEYS"],
        },
    },
    "post_routes": {
        "/approve": {
            "fields": ["project", "file", "mission_id"],
            "function": "approve_proposal",
        },
        "/approve-batch": {
            "fields": ["project", "max_items (default 3)"],
            "function": "approve_batch",
        },
        "/archive-artifacts": {
            "fields": ["project", "older_than_hours (default 24)"],
            "function": "archive_artifacts",
        },
        "/pause": {"fields": ["project"], "function": "set_paused(True)"},
        "/resume": {"fields": ["project"], "function": "set_paused(False)"},
        "/resume-mission": {
            "fields": ["project", "mission_id"],
            "function": "resume_mission",
        },
        "/discard-mission": {
            "fields": ["project", "mission_id", "reason"],
            "function": "discard_mission",
        },
        "/set-mission-model": {
            "fields": ["project", "mission_id", "model_ref", "criterion",
                       "justification"],
            "function": "set_mission_model",
        },
        "/set-default-model": {
            "fields": ["project", "model_ref"],
            "function": "set_default_model",
        },
        "/reply-question": {
            "fields": ["project", "mission_id", "session_id", "form_id",
                       "campos dinâmicos do formulário"],
            "function": "reply_question",
        },
        "/interrupt-question": {
            "fields": ["project", "mission_id", "session_id", "form_id"],
            "function": "interrupt_question",
        },
        "/start-item": {
            "fields": ["project", "item", "paths", "question_auto_answer",
                       "guided"],
            "function": "start_item",
        },
        "/close-pr": {
            "fields": ["project", "pr_url"],
            "function": "close_pr",
        },
        "/merge": {
            "fields": ["project", "pr_url"],
            "function": "merge_pr",
        },
        "/mentor-ask": {
            "fields": ["project", "question"],
            "function": "mentor_ask_async",
        },
        "/mentor-clear": {
            "fields": ["project"],
            "function": "mentor_clear",
        },
        "/mentor-intent": {
            "fields": ["project", "text", "proposal_file", "item_id",
                       "paths"],
            "function": "mentor_intent_create",
        },
        "/mentor-forward": {
            "fields": ["project", "intent_id (ou file/id)"],
            "function": "mentor_forward",
        },
    },
    "post_semantics": {
        "content_type": "application/x-www-form-urlencoded",
        "project_field": "obrigatório; capabilities.actions=false => erro "
                         "somente leitura, sem chamar função",
        "json": "Accept: application/json ou X-Requested-With: fetch => "
                "{ok, message}; senão HTML com meta-refresh para /",
        "unknown_path": "404 sem corpo",
        "actions": "todas as ações são explícitas via gesto; sem ação "
                   "automática, sem retry automático",
    },
    "decision_kinds": {
        "proposal": {
            "source": "/api/decisions",
            "kind_label": "Proposta",
            "severity": "warn",
            "actions": ["approve"],
            "endpoints": {"approve": {"method": "POST", "path": "/approve",
                                      "fields": ["project", "file"]}},
            "target": ["file", "mission_id", "item_id", "stage"],
        },
        "mentor_intent": {
            "source": "/api/decisions",
            "kind_label": "Intenção do mentor",
            "severity": "warn",
            "actions": ["forward"],
            "endpoints": {"forward": {"method": "POST",
                                      "path": "/mentor-forward",
                                      "fields": ["project", "intent_id"]}},
            "target": ["intent_id", "file", "mission_id", "item_id",
                       "proposal_file"],
        },
        "question": {
            "source": "/api/decisions",
            "kind_label": "Pergunta do agente",
            "severity": "warn",
            "actions": ["reply_question", "interrupt_question"],
            "endpoints": {
                "reply_question": {
                    "method": "POST", "path": "/reply-question",
                    "fields": ["project", "mission_id", "session_id",
                               "form_id", "campos do formulário"]},
                "interrupt_question": {
                    "method": "POST", "path": "/interrupt-question",
                    "fields": ["project", "mission_id", "session_id",
                               "form_id"]},
            },
            "target": ["mission_id", "session_id", "form_id", "fields"],
        },
        "merge_pr": {
            "source": "/api/decisions",
            "kind_label": "PR pronto para merge",
            "severity": "warn",
            "actions": ["merge"],
            "endpoints": {
                "merge": {"method": "POST", "path": "/merge",
                          "fields": ["project", "pr_url"]},
                "close_pr (fora de actions; endpoint real)": {
                    "method": "POST", "path": "/close-pr",
                    "fields": ["project", "pr_url"]},
            },
            "target": ["pr_url", "file", "reason"],
        },
        "dirty_worktree": {
            "source": "/api/decisions",
            "kind_label": "Worktree suja",
            "severity": "warn",
            "actions": ["reconcile"],
            "endpoints": {},
            "manual_command": (
                "python3 .opencode/scripts/coord_ops.py reconcile "
                "--worktree <path> --against origin/main"),
            "note": "NÃO existe POST de reconciliação no painel; o cartão "
                    "legado só exibe o comando manual. F2 não deve inventar "
                    "endpoint: mostrar instrução/estado somente leitura.",
            "target": ["seat", "path", "dirty_files", "dirty_count",
                       "reconcile_command"],
        },
        "config_alert": {
            "source": "/api/decisions",
            "kind_label": "Configuração / Aviso informativo",
            "subkinds": {
                "dev_window": {
                    "severity": "warn", "actions": [], "endpoints": {},
                    "note": "informativo operacional; sem ação no painel",
                },
                "default_model_ref": {
                    "severity": "info", "actions": [], "endpoints": {},
                    "note": "AVISO INFORMATIVO: nunca conta em "
                            "attention_count nem no badge de Chamados",
                },
                "paused": {
                    "severity": "danger", "actions": ["resume"],
                    "endpoints": {
                        "resume": {"method": "POST", "path": "/resume",
                                   "fields": ["project"]},
                        "pause (oposto; endpoint real)": {
                            "method": "POST", "path": "/pause",
                            "fields": ["project"]},
                    },
                },
                "coordinator_auto_answer": {
                    "severity": "warn", "actions": [], "endpoints": {},
                    "note": "AUTO-12 ligado; sem ação no painel",
                },
                "config_error": {
                    "severity": "danger", "actions": [], "endpoints": {},
                    "note": "auto.json inválido; sem ação no painel",
                },
            },
            "target": ["config_key", "target{}"],
        },
    },
    "attention_only_kinds": {
        "model_limited": {
            "source": "/api/attention (+ overview.attention, /api/projects)",
            "kind_label": "Limite do modelo",
            "severity": "warn",
            "actions": ["resume", "discard"],
            "endpoints": {
                "resume": {"method": "POST", "path": "/resume-mission",
                           "fields": ["project", "mission_id"]},
                "discard": {"method": "POST", "path": "/discard-mission",
                            "fields": ["project", "mission_id", "reason"]},
            },
            "note": "NÃO sai em /api/decisions (pending_decisions). Para F2, "
                    "decidir explicitamente se Chamados agrega também "
                    "/api/attention; o badge do HUD em F0 usa somente "
                    "attention_count de /api/decisions, como o plano pede.",
        },
        "escalation": {
            "source": "/api/attention",
            "kind_label": "Escalação",
            "severity": "warn",
            "actions": ["merge"],
            "endpoints": {"merge": {"method": "POST", "path": "/merge",
                                     "fields": ["project", "pr_url"]}},
            "note": "No /api/decisions a mesma escalação com pr_url vira "
                    "kind=merge_pr.",
        },
    },
    "badge_rule": {
        "hud_chamados": "soma de attention_count de /api/decisions por "
                        "base (severity != info); NUNCA soma info_count",
        "info": "severidade info fica fora do badge (Avisos informativos)",
        "paused": "scene.paused (/api/scene) ou snapshot.paused",
        "usage": "config_status.daily_usage (percent/level/usage/limits)",
    },
}


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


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


def _read_asset_bytes(name: str) -> bytes | None:
    if name not in ASSET_FILES:
        return None
    path = ASSET_DIR / name
    try:
        return path.read_bytes()
    except OSError:
        return None


def asset_version() -> str:
    """Hash estável dos assets v2 (usado em ?v=<hash>)."""
    digest = hashlib.sha256()
    for name in sorted(ASSET_FILES):
        digest.update(_read_asset_bytes(name) or b"")
    return digest.hexdigest()[:ASSET_VERSION_LENGTH]


def asset_response(name: str) -> tuple[bytes, str] | None:
    """Devolve (bytes, content-type) para nomes da whitelist; senão None."""
    if name not in ASSET_FILES:
        return None
    body = _read_asset_bytes(name)
    if body is None:
        return None
    return body, ASSET_FILES[name]


def _base_options(projects: list[dict], current_id: str) -> str:
    options = []
    if not current_id:
        options.append('<option value="" selected>Selecionar base…</option>')
    for item in projects:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "")
        if not pid:
            continue
        selected = " selected" if pid == current_id else ""
        monogram = str(item.get("monogram") or "")
        name = str(item.get("name") or pid)
        label = f"{monogram} · {name}" if monogram else name
        options.append(
            f'<option value="{_esc(pid)}"{selected}>{_esc(label)}</option>')
    return "".join(options)


def _rail_html(project_id: str, attention_count: int) -> str:
    query = f"?project={urllib.parse.quote(project_id)}" if project_id else ""
    count_html = ""
    if attention_count:
        count_html = (f'<span class="v2-rail-count" '
                      f'data-v2-rail-attention>{attention_count}</span>')
    pending = [
        ("/missoes", "Missões", "F3"),
        ("/chamados", "Chamados", "F2"),
        ("/arquivo", "Arquivo", "F4"),
        ("/inteligencia", "Inteligência", "F5"),
    ]
    pending_html = "".join(
        f'<span class="v2-rail-link is-pending" '
        f'data-v2-route-pending="{_esc(route)}" aria-disabled="true" '
        f'title="Disponível na fatia {_esc(phase)}">'
        f'{_esc(label)}'
        f'{" " + count_html if route == "/chamados" and count_html else ""}'
        '</span>'
        for route, label, phase in pending)
    return (
        '<nav class="v2-rail" aria-label="Navegação principal">'
        f'<a class="v2-rail-link is-active" href="/central{_esc(query)}" '
        'aria-current="page">Central</a>'
        f'{pending_html}</nav>')


def _usage_html(config: dict | None) -> str:
    if not isinstance(config, dict):
        return (
            '<div class="v2-hud-usage is-unavailable" data-v2-usage '
            'data-v2-usage-level="unavailable">'
            '<span class="v2-ico" aria-hidden="true">⚡</span>'
            '<span class="v2-usage-title">Uso do dia</span>'
            '<span class="v2-usage-muted">indisponível (sem automação)</span>'
            '</div>')
    daily = config.get("daily_usage") if isinstance(
        config.get("daily_usage"), dict) else {}
    usage = daily.get("usage") if isinstance(daily.get("usage"), dict) else {}
    limits = daily.get("limits") if isinstance(daily.get("limits"), dict) else {}
    level = str(daily.get("level") or "normal")
    if level not in ("normal", "warn", "over"):
        level = "normal"
    try:
        percent = float(daily.get("percent") or 0)
    except (TypeError, ValueError):
        percent = 0.0
    percent = max(0.0, min(100.0, percent))

    def _limit_text(key: str) -> str:
        limit = limits.get(key)
        if limit is None:
            return "—"
        if key == "tokens":
            return _compact_tokens(limit)
        if key == "paid_cost":
            return _fmt_brl(limit)
        return _fmt_int_br(limit)

    missions = (f"{_fmt_int_br(usage.get('missions'))}/"
                f"{_limit_text('missions')}")
    tokens = (f"{_compact_tokens(usage.get('tokens'))}/"
              f"{_limit_text('tokens')}")
    cost = (f"{_fmt_brl(usage.get('paid_cost'))}/"
            f"{_limit_text('paid_cost')}")
    full_title = (f"Uso do dia: {missions} missões · {tokens} tokens · "
                  f"{cost} (pago) · nível {level}")
    return (
        f'<div class="v2-hud-usage level-{_esc(level)}" data-v2-usage '
        f'data-v2-usage-level="{_esc(level)}" data-v2-usage-percent="'
        f'{_esc(f"{percent:.1f}")}" title="{_esc(full_title)}">'
        '<span class="v2-ico" aria-hidden="true">⚡</span>'
        '<span class="v2-usage-title">Uso do dia</span>'
        f'<span class="v2-usage-item" data-v2-usage-missions>{_esc(missions)}'
        ' missões</span>'
        f'<span class="v2-usage-item" data-v2-usage-tokens>{_esc(tokens)}'
        ' tokens</span>'
        f'<span class="v2-usage-item" data-v2-usage-cost>{_esc(cost)}</span>'
        f'<progress class="v2-usage-meter" max="100" '
        f'value="{_esc(f"{percent:.1f}")}" '
        'aria-label="Percentual do uso diário"></progress>'
        '</div>')


_SEAT_STATE_META = {
    "working": ("⌨", "Trabalhando", "is-working"),
    "dispatching": ("⌨", "Iniciando", "is-working"),
    "dirty": ("⚠", "Worktree suja", "is-warn"),
    "limited": ("Zzz", "Limite do modelo", "is-limited"),
    "idle": ("☕", "Ocioso", "is-idle"),
}


def _seat_model_text(model) -> str:
    if isinstance(model, dict):
        model = model.get("ref") or model.get("name") or ""
    return str(model or "")


def _seats_html(scene: dict | None, configured: bool) -> str:
    if not configured:
        return ('<p class="v2-empty" data-v2-seats-empty>'
                'Projeto sem automação configurada — nenhuma unidade '
                'para exibir.</p>')
    seats = (scene or {}).get("seats") if isinstance(scene, dict) else None
    seats = [seat for seat in (seats or []) if isinstance(seat, dict)]
    if not seats:
        return ('<p class="v2-empty" data-v2-seats-empty>'
                'Nenhuma unidade ativa nesta base.</p>')
    rows = []
    for seat in seats:
        state_name = str(seat.get("state") or "idle")
        icon, state_label, state_cls = _SEAT_STATE_META.get(
            state_name, ("•", state_name, "is-idle"))
        seat_id = str(seat.get("id") or "")
        role_label = str(seat.get("role_label") or "Sem missão")
        text = str(seat.get("text") or state_label)
        model_text = _seat_model_text(seat.get("model"))
        model_html = (f'<span class="v2-seat-model" title="{_esc(model_text)}">'
                      f'{_esc(model_text)}</span>' if model_text else "")
        rows.append(
            f'<li class="v2-seat" data-v2-seat="{_esc(seat_id)}" '
            f'data-seat-state="{_esc(state_name)}">'
            '<span class="v2-seat-head">'
            f'<span class="v2-seat-id">{_esc(seat_id)}</span>'
            f'<span class="v2-state-chip {state_cls}">'
            f'<span aria-hidden="true">{_esc(icon)}</span> '
            f'{_esc(state_label)}</span></span>'
            f'<span class="v2-seat-role">{_esc(role_label)}</span>'
            f'<span class="v2-seat-text">{_esc(text)}</span>'
            f'{model_html}</li>')
    return f'<ul class="v2-seat-list" data-v2-seat-list>{"".join(rows)}</ul>'


def _scene_html(project: dict | None, snapshot: dict | None,
                scene: dict | None) -> str:
    if project is None:
        return (
            '<section class="v2-card v2-scene" data-v2-region="scene" '
            'data-v2-placeholder="scene" aria-labelledby="v2-scene-title">'
            '<div class="v2-card-head"><h2 id="v2-scene-title">Cena</h2>'
            '</div>'
            '<p class="v2-empty" data-v2-no-project>'
            'Escolha uma base no seletor acima para ver a cena e as '
            'unidades.</p></section>')
    configured = isinstance(snapshot, dict)
    lighting = str((scene or {}).get("lighting") or "off")
    paused = bool((scene or {}).get("paused"))
    seats_count = len((scene or {}).get("seats") or []) if configured else 0
    state_note = "PAUSADA · luzes apagadas" if paused else (
        "ATIVA" if configured else "sem automação")
    note = (
        "Estrutura reservada para a cena isométrica e a faixa “Agora” "
        "(F1). Abaixo, o estado real e somente leitura das unidades."
        if configured else
        "Projeto sem automação configurada; a cena ficará vazia.")
    return (
        '<section class="v2-card v2-scene" data-v2-region="scene" '
        'data-v2-placeholder="scene" '
        f'data-v2-lighting="{_esc(lighting)}" '
        f'data-v2-paused="{_esc("true" if paused else "false")}" '
        f'data-v2-seat-count="{seats_count}" '
        'aria-labelledby="v2-scene-title">'
        '<div class="v2-card-head">'
        '<h2 id="v2-scene-title">Cena da base</h2>'
        f'<span class="v2-pill v2-pill-subtle">{_esc(state_note)}</span>'
        '</div>'
        f'<p class="v2-placeholder-note">{_esc(note)}</p>'
        f'{_seats_html(scene, configured)}'
        '</section>')


def render_central(ctx: dict | None = None) -> str:
    """Renderiza a casca v2 read-only com dados reais já coletados."""
    ctx = ctx if isinstance(ctx, dict) else {}
    registry = ctx.get("registry") if isinstance(
        ctx.get("registry"), dict) else {}
    projects = registry.get("projects") if isinstance(
        registry.get("projects"), list) else []
    project = ctx.get("project") if isinstance(ctx.get("project"), dict) else None
    snapshot = ctx.get("snapshot") if isinstance(ctx.get("snapshot"), dict) else None
    scene = ctx.get("scene") if isinstance(ctx.get("scene"), dict) else {}
    config = ctx.get("config") if isinstance(ctx.get("config"), dict) else None
    try:
        attention_count = max(0, int(ctx.get("attention_count") or 0))
    except (TypeError, ValueError):
        attention_count = 0
    try:
        info_count = max(0, int(ctx.get("info_count") or 0))
    except (TypeError, ValueError):
        info_count = 0
    generated_at = str(ctx.get("generated_at") or "")
    version = asset_version()

    current_id = str(project.get("id") or "") if project else ""
    current_name = str(project.get("name") or current_id) if project else ""
    current_monogram = str(project.get("monogram") or "") if project else ""
    paused = bool((scene or {}).get("paused")) if project is not None else False
    if project is None:
        paused_state = "unavailable"
        state_label = "SEM BASE"
        state_title = "Nenhuma base selecionada"
    elif paused:
        paused_state = "true"
        state_label = "● PAUSADA"
        state_title = "Fila pausada (PAUSED presente) — luzes apagadas"
    else:
        paused_state = "false"
        state_label = "● ATIVA"
        state_title = "Fila ativa — luzes acesas"

    if attention_count:
        count_label = (
            f"Chamados: {attention_count} "
            f"{'precisa' if attention_count == 1 else 'precisam'} de atenção")
        badge_cls = "v2-hud-badge has-attention"
    else:
        count_label = "Chamados: nenhum chamado precisa de atenção"
        badge_cls = "v2-hud-badge is-calm"
    info_note = ""
    if info_count:
        info_note = (
            f'<span class="v2-hud-info" data-v2-info-note>'
            f'Avisos informativos: {info_count} (não contam como atenção)'
            '</span>')

    if project is None:
        page_title = "Central — Better Talker"
        heading = "Central"
        sub = "Escolha uma base para começar."
        eyebrow = "Central · Better Talker"
    else:
        page_title = f"Central — {current_name}"
        heading = f"Central · {current_name}"
        sub = ("Esqueleto v2 (F0) · somente leitura · dados reais das APIs "
               "do painel.")
        eyebrow = (f"Central · Base {current_monogram}"
                   if current_monogram else "Central")
    options = _base_options(projects, current_id)
    paused_attr = _esc(paused_state)
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#070b10">
<title>{_esc(page_title)}</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/static/v2/v2.css?v={version}">
</head><body class="v2-body" data-page="central" data-v2-phase="F0" data-v2-version="{version}" data-project="{_esc(current_id)}">
<a class="v2-skip" href="#v2-main">Pular para o conteúdo</a>
<div class="v2-shell">
<header class="v2-hud" data-v2-region="hud">
 <div class="v2-hud-base">
  <form class="v2-base-form" method="get" action="/central">
   <label class="v2-base-label" for="v2-base-select">Base</label>
   <select class="v2-base-select" id="v2-base-select" name="project" data-v2-base-select aria-label="Selecionar base">{options}</select>
   <noscript><button class="v2-btn" type="submit">Abrir</button></noscript>
  </form>
 </div>
 <div class="v2-hud-status">
  <span class="{badge_cls}" data-v2-chamados data-v2-attention-count="{attention_count}" data-v2-info-count="{info_count}" role="status" aria-label="{_esc(count_label)}" title="{_esc(count_label)}"><span class="v2-ico" aria-hidden="true">🔔</span> <span class="v2-hud-badge-label">Chamados</span> <strong class="v2-badge-num">{attention_count}</strong></span>
  <span class="v2-pill v2-pill-state state-{paused_attr}" data-v2-paused="{paused_attr}" title="{_esc(state_title)}">{_esc(state_label)}</span>
  {info_note}
 </div>
 {_usage_html(config if project is not None else None)}
</header>
{_rail_html(current_id, attention_count)}
<main id="v2-main" class="v2-main" tabindex="-1" data-v2-generated="{_esc(generated_at)}">
 <header class="v2-page-head">
  <p class="v2-eyebrow">{_esc(eyebrow)}</p>
  <h1>{_esc(heading)}</h1>
  <p class="v2-sub">{_esc(sub)}</p>
 </header>
 {_scene_html(project, snapshot, scene)}
</main>
</div>
<script src="/static/v2/v2.js?v={version}" defer></script>
</body></html>"""
