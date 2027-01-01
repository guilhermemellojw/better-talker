#!/usr/bin/env python3
"""Painel Better Talker v2 — Central F1/F1.1 (experimental, somente leitura).

Rotas desta fatia:

    GET /central?project=<id>       Central v2 read-only (dados reais)
    GET /static/v2/v2.css?v=<hash>  asset versionado (Cache-Control: no-store)
    GET /static/v2/v2.js?v=<hash>   asset versionado (Cache-Control: no-store)

Contratos F1/F1.1 (read-only; sem POST/FAB Mentor ainda):
- Este módulo NÃO importa `coord_panel` (evita ciclo). A cola mínima em
  `coord_panel.py` coleta snapshot/overview/scene/config com as funções
  existentes e entrega um contexto pronto para `render_central(ctx)`.
- Contador canônico de Chamados (`canonical_chamados`): união/deduplicação
  de pending_decisions de atenção (/api/decisions; severity != info) com
  overview.attention (/api/attention; inclui model_limited e escalation).
  Avisos `info` nunca entram no badge; ficam em "Avisos informativos".
- Cena isométrica com unidades reais (`scene.seats`), papel/estado/balão,
  porta dos chamados (contagem canônica), quadro de missões
  (`program`/`tasks_tv`/`tasks_today`) e alternativa "Ver em lista".
- F1.1 animações dos agentes: avatares SVG/CSS por assento (mesa, monitor,
  boneco, prop por papel) com `data-seat-state`/`data-v2-anim` derivados de
  estado real (typing/idle/queued/sleeping/error/paused); CSS/SVG puro
  (sem canvas/rAF); pausa congela tudo; `prefers-reduced-motion` desliga
  animação/typing; refresh compara estados, aplica `v2-seat-changed`/
  `v2-delivery-changed` e anuncia só mudanças reais via `#v2-announcer`.
- Faixa "Agora": chamado mais antigo (CTA Atender pendente de rota até F2),
  missão em curso e última entrega; estados calmo/rodando/pausado/limitado/
  erro/sem base/sem conexão.
- Ficha da unidade (painel/sheet) read-only com papel, estado, missão,
  modelo, última atividade, Sessão ao vivo (`GET /api/session`, 1s enquanto
  aberta e visível) e Dossiê (`GET /api/seat-dossier`); Esc fecha, foco
  preso/devolvido. Ações contextuais (Acordar/Ver chamado/Ligar a central)
  ficam desabilitadas com motivo até F2.
- HTML v2 sem CSS/JS inline: apenas `/static/v2/v2.css` e
  `/static/v2/v2.js` (versão por hash) + CSP restritiva em
  `SECURITY_HEADERS`. Refresh de 8s busca `GET /central?project=` (mesmo
  SSR/contador canônico) e pausa em `document.hidden`; nenhum POST/escrita.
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
            "note": "NÃO sai em /api/decisions (pending_decisions). Desde a "
                    "F1 entra no contador canônico de Chamados via união "
                    "com overview.attention (/api/attention), deduplicado; "
                    "info continua fora. F2 deve manter a mesma regra na "
                    "lista de Chamados.",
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
        "hud_chamados": "contador canônico (F1): união/deduplicação de "
                        "pending_decisions de atenção (/api/decisions; "
                        "severity != info) + overview.attention "
                        "(/api/attention; inclui model_limited e escalation). "
                        "Chave de dedup: (project_id, kind normalizado, alvo). "
                        "NUNCA soma info_count",
        "canonical_counter": "canonical_chamados() em coord_panel_v2.py; "
                             "mesma regra no render SSR e no refresh de "
                             "/central (o refresh busca /central?project=)",
        "info": "severidade info fica fora do badge (Avisos informativos)",
        "paused": "scene.paused (/api/scene) ou snapshot.paused",
        "usage": "config_status.daily_usage (percent/level/usage/limits)",
    },
    "animation_states": {
        "typing": "seat.state=working (missão ativa RUNNING) — digitação, "
                  "monitor ativo, luz da mesa e badge de estágio",
        "idle": "seat.state=idle sem fila — respiração/piscar lentos, "
                "monitor apagado, café; sem typing",
        "queued": "seat.state=dispatching ou assento em "
                  "tasks_today.queued[].seat — ⏳/… sem digitação",
        "sleeping": "seat.state=limited — Zzz + monitor escuro",
        "error": "seat.state=dirty ou mission_state FAILED/BLOCKED/"
                 "CLOSED_UNKNOWN — ⚠ com pulso discreto",
        "paused": "scene.paused=true sobrepõe todos — animações congeladas "
                  "(sem typing/breathing/pulsos), banner PAUSADA",
        "coordination": "program.current_step/current não vazio e não "
                        "waiting -> coordinating (olho pulsa); senão "
                        "waiting/paused; trilhas só com tasks_tv.active ou "
                        "active_flow>0",
        "door": "pulso âmbar somente canonical attention_count>0 e não "
                "pausado; avisos info nunca animam",
        "reduced_motion": "prefers-reduced-motion desliga animation e oculta "
                          "typing; ícone/rótulo estático permanece",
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

_MISSION_STATE_LABELS = {
    "DISPATCHING": "Iniciando",
    "RUNNING": "Executando",
    "COMPLETED": "Concluída",
    "MODEL_LIMITED": "Limite do modelo",
    "BLOCKED_LIMIT": "Limite do modelo (bloqueada)",
    "BLOCKED": "Bloqueada",
    "CLOSED_UNKNOWN": "Fechada sem resultado",
    "DISCARDED": "Descartada",
    "FAILED": "Falhou",
    "QUEUED": "Na fila",
    "UNKNOWN": "Indeterminada",
    "RESULT_NOT_OBSERVED": "Resultado não observado",
}
_ACTIVE_MISSION_STATES = ("DISPATCHING", "RUNNING", "UNKNOWN",
                          "RESULT_NOT_OBSERVED")


def _mission_state_label(state) -> str:
    raw = str(state or "")
    if not raw:
        return "—"
    return _MISSION_STATE_LABELS.get(
        raw, raw.replace("_", " ").title() if raw else "—")


def _fmt_local(value) -> str:
    """ISO/epoch -> dd/mm HH:MM em America/Sao_Paulo (determinístico)."""
    if value in (None, ""):
        return "—"
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo
        if isinstance(value, (int, float)):
            dt = _dt.datetime.fromtimestamp(float(value),
                                            tz=_dt.timezone.utc)
        else:
            raw = str(value).strip()
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            dt = _dt.datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.astimezone(ZoneInfo("America/Sao_Paulo")).strftime(
            "%d/%m %H:%M")
    except Exception:
        return str(value)[:16].replace("T", " ") or "—"


def _age_text(value) -> str:
    try:
        seconds = int(float(value))
    except (TypeError, ValueError):
        return "—"
    if seconds < 0:
        return "—"
    if seconds < 60:
        return "agora"
    if seconds < 3600:
        return f"há {seconds // 60} min"
    if seconds < 86400:
        return f"há {seconds // 3600} h"
    return f"há {seconds // 86400} d"


def _seat_model_text(model) -> str:
    if isinstance(model, dict):
        model = model.get("ref") or model.get("name") or ""
    return str(model or "")


def _seat_meta(seat: dict) -> tuple[str, str, str, str]:
    state_name = str(seat.get("state") or "idle")
    icon, state_label, state_cls = _SEAT_STATE_META.get(
        state_name, ("•", state_name, "is-idle"))
    return state_name, icon, state_label, state_cls


# ---------------------------------------------------------------------------
# Animações dos agentes (F1.1) — 100% derivadas de estado real (/api/scene).
# O SSR grava data-seat-state/data-v2-anim/classes; o JS só troca classes no
# refresh; o movimento fica todo em CSS/SVG (sem canvas/rAF/partículas).
# ---------------------------------------------------------------------------
_ANIM_META = {
    "typing": ("⌨", "Trabalhando", "is-working", "trabalhando"),
    "idle": ("☕", "Ocioso", "is-idle", "ocioso"),
    "queued": ("⏳", "Na fila", "is-queued", "designado (na fila)"),
    "sleeping": ("Zzz", "Dormindo", "is-limited",
                 "dormindo (limite do modelo)"),
    "error": ("⚠", "Erro/Bloqueada", "is-warn", "erro/bloqueado"),
}
_SEAT_PROPS = {
    "diagnostico": ("🔎", "lupa"),
    "implementacao": ("🛠", "ferramenta"),
    "revisao": ("👓", "revisão"),
    "correcao": ("🩹", "correção"),
    "publicacao": ("📤", "publicação"),
    "coordenacao": ("◆", "coordenação"),
    "execucao": ("▶", "execução"),
    "sem_missao": ("☕", "café"),
}


def _queued_seat_ids(scene: dict | None) -> set[str]:
    """Assentos com missão real na fila (tasks_today.queued[].seat)."""
    ids: set[str] = set()
    if not isinstance(scene, dict):
        return ids
    tasks_today = scene.get("tasks_today")
    if not isinstance(tasks_today, dict):
        return ids
    for row in tasks_today.get("queued") or []:
        if isinstance(row, dict):
            seat = str(row.get("seat") or "")
            if seat:
                ids.add(seat)
    return ids


def seat_animation_state(seat: dict, *, paused: bool = False,
                         queued_seats: set[str] | None = None) -> str:
    """Mapeia estado real do assento -> animação (typing/idle/queued/...)."""
    if paused:
        return "paused"
    if not isinstance(seat, dict):
        return "idle"
    state = str(seat.get("state") or "idle")
    mission_state = str(seat.get("mission_state") or "")
    seat_id = str(seat.get("id") or "")
    if state == "dirty":
        return "error"
    if state == "limited":
        return "sleeping"
    if state in ("working", "dispatching"):
        if state == "dispatching" or mission_state == "DISPATCHING":
            return "queued"
        return "typing"
    if mission_state in ("FAILED", "BLOCKED", "BLOCKED_LIMIT",
                         "CLOSED_UNKNOWN"):
        return "error"
    if mission_state == "MODEL_LIMITED":
        return "sleeping"
    if queued_seats and seat_id in queued_seats:
        return "queued"
    return "idle"


def _anim_chip(seat: dict, anim: str, *,
               queued_seats: set[str] | None = None) -> tuple[str, str, str, str]:
    """(ícone, rótulo visível, classe do chip, palavra de a11y) por animação."""
    if anim == "paused":
        base = seat_animation_state(seat, paused=False,
                                    queued_seats=queued_seats)
        icon, label, cls, word = _anim_chip(seat, base,
                                             queued_seats=queued_seats)
        return icon, label, cls, f"{word}, pausada"
    if anim == "error" and str(seat.get("state") or "") == "dirty":
        return ("⚠", "Worktree suja", "is-warn", "erro/bloqueado")
    return _ANIM_META.get(anim, _ANIM_META["idle"])


def _seat_prop(seat: dict) -> tuple[str, str, str]:
    role = str(seat.get("role") or "sem_missao")
    glyph, label = _SEAT_PROPS.get(role, _SEAT_PROPS["sem_missao"])
    return role, glyph, label


def _stage_label(scene: dict | None) -> str:
    if not isinstance(scene, dict):
        return ""
    program = scene.get("program")
    if not isinstance(program, dict):
        return ""
    if program.get("waiting"):
        return ""
    label = str(program.get("label") or "")
    if label:
        return label
    for step in program.get("steps") or []:
        if isinstance(step, dict) and step.get("current"):
            return f"{step.get('num') or ''} {step.get('label') or ''}".strip()
    return ""


def _flow_active(scene: dict | None) -> bool:
    if not isinstance(scene, dict):
        return False
    tasks_tv = scene.get("tasks_tv")
    if not isinstance(tasks_tv, dict):
        return False
    active = [item for item in (tasks_tv.get("active") or [])
              if isinstance(item, dict)]
    if active:
        return True
    active_flow = tasks_tv.get("active_flow")
    try:
        return int(active_flow or 0) > 0
    except (TypeError, ValueError):
        return False


def _coord_state(scene: dict | None, paused: bool = False) -> str:
    if paused:
        return "paused"
    if _stage_label(scene):
        return "coordinating"
    return "waiting"


def _coord_label(scene: dict | None, state: str) -> str:
    if state == "paused":
        return "Coordenação · pausada"
    if state == "coordinating":
        label = _stage_label(scene)
        return f"Coordenação · etapa {label}" if label else "Coordenação · ativa"
    return "Coordenação · aguardando"


def _seat_anim_map(scene: dict | None, seats: list[dict]) -> dict[str, str]:
    paused = bool((scene or {}).get("paused")) if isinstance(scene, dict) else False
    queued = _queued_seat_ids(scene)
    mapping: dict[str, str] = {}
    for seat in seats or []:
        if not isinstance(seat, dict):
            continue
        seat_id = str(seat.get("id") or "")
        mapping[seat_id] = seat_animation_state(
            seat, paused=paused, queued_seats=queued)
    return mapping


def _avatar_svg(seat: dict, anim: str) -> str:
    role, glyph, prop_label = _seat_prop(seat)
    prop_title = f"prop {prop_label}"
    seat_id = str(seat.get("id") or "")
    return (
        '<svg class="v2-avatar-svg" viewBox="0 0 120 86" aria-hidden="true" '
        f'data-v2-avatar="{_esc(seat_id)}" data-v2-anim="{_esc(anim)}" '
        'focusable="false">'
        '<g class="v2-desk">'
        '<rect class="v2-desk-top" x="6" y="58" width="108" height="7" rx="3"/>'
        '<rect class="v2-desk-leg" x="16" y="65" width="6" height="13" rx="2"/>'
        '<rect class="v2-desk-leg" x="98" y="65" width="6" height="13" rx="2"/>'
        '<g class="v2-monitor">'
        '<rect class="v2-monitor-frame" x="12" y="30" width="36" height="24" rx="3"/>'
        '<rect class="v2-monitor-screen" x="15" y="33" width="30" height="18" rx="2"/>'
        '<g class="v2-monitor-lines">'
        '<line x1="18" y1="37" x2="38" y2="37"/>'
        '<line x1="18" y1="41" x2="34" y2="41"/>'
        '<line x1="18" y1="45" x2="40" y2="45"/>'
        '</g>'
        '<rect class="v2-monitor-stand" x="27" y="54" width="6" height="4"/>'
        '</g>'
        '<g class="v2-keyboard">'
        '<rect x="56" y="57" width="34" height="5" rx="2"/>'
        '</g>'
        '<g class="v2-lamp">'
        '<rect class="v2-lamp-arm" x="103" y="44" width="2" height="14"/>'
        '<circle class="v2-lamp-glow" cx="104" cy="41" r="7"/>'
        '</g>'
        '<g class="v2-mug">'
        '<rect class="v2-mug-body" x="86" y="48" width="10" height="10" rx="2"/>'
        '<path class="v2-mug-handle" d="M96 51 h4 v4 h-4"/>'
        '<path class="v2-mug-steam" d="M89 45 q2 -3 0 -6 M93 45 q2 -3 0 -6"/>'
        '</g>'
        '</g>'
        '<g class="v2-doll">'
        '<circle class="v2-doll-head" cx="72" cy="28" r="12"/>'
        '<path class="v2-doll-hair" d="M60 27 a12 12 0 0 1 24 0 q-12 -6 -24 0"/>'
        '<g class="v2-doll-eyes"><circle cx="67" cy="28" r="1.6"/>'
        '<circle cx="77" cy="28" r="1.6"/></g>'
        '<rect class="v2-doll-body" x="60" y="40" width="24" height="20" rx="8"/>'
        '<g class="v2-arm v2-arm-left"><rect x="54" y="43" width="8" height="17" rx="4"/></g>'
        '<g class="v2-arm v2-arm-right"><rect x="82" y="43" width="8" height="17" rx="4"/></g>'
        '</g>'
        f'<g class="v2-avatar-prop" data-v2-prop="{_esc(role)}" '
        f'title="{_esc(prop_title)}"><text x="3" y="16">{_esc(glyph)}</text></g>'
        '<text class="v2-zzz-mark" x="84" y="18">Zzz</text>'
        '<text class="v2-queue-mark" x="90" y="18">⏳</text>'
        '<text class="v2-error-mark" x="86" y="18">⚠</text>'
        '</svg>')


def _is_attention_item(item: dict) -> bool:
    return str(item.get("severity") or "warn").lower() != "info"


def _canonical_key(item: dict) -> tuple:
    """Chave estável para unir /api/decisions e /api/attention sem duplicar."""
    kind = str(item.get("kind") or "")
    target = item.get("target") if isinstance(item.get("target"), dict) else {}
    pid = str(item.get("project_id") or "")
    if kind == "proposal":
        return (pid, "proposal", str(target.get("file") or item.get("id") or ""))
    if kind == "question":
        return (pid, "question",
                str(target.get("session_id") or ""),
                str(target.get("form_id") or ""))
    if kind == "mentor_intent":
        return (pid, "mentor_intent",
                str(target.get("intent_id") or item.get("id") or ""))
    if kind in ("merge_pr", "escalation"):
        return (pid, "merge_pr",
                str(target.get("pr_url") or target.get("file")
                    or item.get("id") or ""))
    if kind == "dirty_worktree":
        return (pid, "dirty_worktree",
                str(target.get("seat") or item.get("id") or ""))
    if kind == "config_alert":
        return (pid, "config_alert",
                str(item.get("config_key") or target.get("config_key")
                    or item.get("id") or ""))
    if kind == "model_limited":
        return (pid, "model_limited",
                str(target.get("mission_id") or item.get("mission_id")
                    or item.get("id") or ""))
    return (pid, kind, str(item.get("id") or ""))


def _oldest_item(items: list[dict]) -> dict | None:
    if not items:
        return None
    scored = []
    for index, item in enumerate(items):
        age = item.get("age_seconds")
        try:
            age_num = float(age)
        except (TypeError, ValueError):
            age_num = None
        scored.append((age_num is not None,
                       age_num if age_num is not None else -1.0,
                       -index, item))
    best = max(scored, key=lambda row: (row[0], row[1], row[2]))
    return best[3]


def canonical_chamados(decisions: list[dict] | None = None,
                       attention_items: list[dict] | None = None) -> dict:
    """Contador canônico de Chamados (F1): atenção real, sem info, sem dup.

    União/deduplicação de:
    - pending_decisions de atenção (/api/decisions; severity != info)
    - overview.attention (/api/attention; inclui model_limited e escalation)
    """
    decisions = [item for item in (decisions or []) if isinstance(item, dict)]
    attention_items = [item for item in (attention_items or [])
                       if isinstance(item, dict)]
    seen: set[tuple] = set()
    items: list[dict] = []
    info_count = 0
    decisions_attention = 0
    attention_only = 0
    for item in decisions:
        if not _is_attention_item(item):
            info_count += 1
            continue
        key = _canonical_key(item)
        if key in seen:
            continue
        seen.add(key)
        entry = dict(item)
        entry["_v2_source"] = "decisions"
        items.append(entry)
        decisions_attention += 1
    for item in attention_items:
        if not _is_attention_item(item):
            continue
        key = _canonical_key(item)
        if key in seen:
            continue
        seen.add(key)
        entry = dict(item)
        entry["_v2_source"] = "attention"
        items.append(entry)
        attention_only += 1
    by_project: dict[str, int] = {}
    for item in items:
        pid = str(item.get("project_id") or "")
        by_project[pid] = by_project.get(pid, 0) + 1
    return {
        "items": items,
        "count": len(items),
        "attention_count": len(items),
        "info_count": info_count,
        "oldest": _oldest_item(items),
        "by_project": by_project,
        "sources": {
            "decisions_attention": decisions_attention,
            "attention_only": attention_only,
            "attention_duplicates": len(attention_items) - attention_only,
        },
    }


def _project_name_map(projects: list[dict]) -> dict[str, str]:
    mapping = {}
    for item in projects or []:
        if isinstance(item, dict) and item.get("id"):
            mapping[str(item["id"])] = str(
                item.get("name") or item.get("id"))
    return mapping


def _unit_tile_html(seat: dict, index: int, project: dict | None,
                    anim: str = "idle", stage_label: str = "",
                    queued_seats: set[str] | None = None) -> str:
    state_name, _icon0, _label0, _cls0 = _seat_meta(seat)
    icon, state_label, state_cls, aria_anim = _anim_chip(
        seat, anim, queued_seats=queued_seats)
    seat_id = str(seat.get("id") or "")
    label = str(seat.get("label") or seat_id)
    role_label = str(seat.get("role_label") or "Sem missão")
    role_key, _glyph, _prop_label = _seat_prop(seat)
    text = str(seat.get("text") or state_label)
    model_text = _seat_model_text(seat.get("model"))
    aria = (f"{label} ({seat_id}) · {role_label} · {aria_anim} · {text} "
            "— abrir ficha")
    stage_badge = ""
    if anim == "typing" and stage_label:
        stage_badge = (f'<span class="v2-unit-stage" data-v2-stage="'
                       f'{_esc(stage_label)}">{_esc(stage_label)}</span>')
    elif anim == "queued":
        stage_badge = ('<span class="v2-unit-stage is-queued" '
                       'data-v2-stage="fila">⏳ na fila</span>')
    typing_html = ""
    if anim == "typing":
        typing_html = ('<span class="v2-typing" data-v2-typing="true" '
                       'aria-hidden="true"><span></span><span></span>'
                       '<span></span></span>')
    typing_slot = (f'<span class="v2-unit-typing-slot" aria-hidden="true">'
                   f'{typing_html}</span>')
    model_html = (f'<span class="v2-unit-model" title="{_esc(model_text)}">'
                  f'{_esc(model_text)}</span>' if model_text else "")
    return (
        f'<button type="button" class="v2-unit state-{_esc(state_name)} '
        f'v2-anim-{_esc(anim)}" '
        f'data-v2-unit="{_esc(seat_id)}" data-seat-state="{_esc(state_name)}" '
        f'data-v2-anim="{_esc(anim)}" data-v2-prop="{_esc(role_key)}" '
        f'data-v2-slot="{int(index)}" aria-haspopup="dialog" '
        f'aria-controls="v2-unit-panel" aria-label="{_esc(aria)}">'
        f'<span class="v2-avatar-wrap" aria-hidden="true">'
        f'{_avatar_svg(seat, anim)}</span>'
        '<span class="v2-unit-info">'
        '<span class="v2-unit-top">'
        f'<span class="v2-unit-id">{_esc(seat_id)}</span>'
        f'<span class="v2-state-chip {state_cls}">'
        f'<span aria-hidden="true">{_esc(icon)}</span> '
        f'{_esc(state_label)}</span></span>'
        f'<span class="v2-unit-role">{_esc(role_label)}</span>'
        f'<span class="v2-unit-balloon">{_esc(text)}</span>'
        f'{stage_badge}{typing_slot}{model_html}</span></button>')


def _scene_list_html(seats: list[dict],
                     anim_map: dict[str, str] | None = None) -> str:
    if not seats:
        return ('<ul class="v2-scene-list" id="v2-scene-list" '
                'data-v2-scene-list hidden aria-label="Unidades em lista">'
                '<li class="v2-empty">Nenhuma unidade para listar.</li></ul>')
    anim_map = anim_map or {}
    rows = []
    for seat in seats:
        seat_id = str(seat.get("id") or "")
        state_name, _icon0, _label0, _cls0 = _seat_meta(seat)
        anim = anim_map.get(seat_id, "idle")
        icon, state_label, state_cls, aria_anim = _anim_chip(seat, anim)
        role_key, glyph, prop_label = _seat_prop(seat)
        label = str(seat.get("label") or seat_id)
        role_label = str(seat.get("role_label") or "Sem missão")
        text = str(seat.get("text") or state_label)
        model_text = _seat_model_text(seat.get("model"))
        model_html = (f'<span class="v2-list-model" title="{_esc(model_text)}">'
                      f'{_esc(model_text)}</span>' if model_text else "")
        rows.append(
            f'<li class="v2-list-item v2-anim-{_esc(anim)}" '
            f'data-v2-list-item="{_esc(seat_id)}" '
            f'data-seat-state="{_esc(state_name)}" '
            f'data-v2-anim="{_esc(anim)}" data-v2-prop="{_esc(role_key)}">'
            '<span class="v2-list-head">'
            f'<span class="v2-unit-id">{_esc(label)}</span>'
            f'<span class="v2-state-chip {state_cls}">'
            f'<span aria-hidden="true">{_esc(icon)}</span> '
            f'{_esc(state_label)}</span></span>'
            f'<span class="v2-list-role"><span class="v2-list-prop" '
            f'title="prop {_esc(prop_label)}" aria-hidden="true">'
            f'{_esc(glyph)}</span> {_esc(role_label)}</span>'
            f'<span class="v2-list-text">{_esc(text)}</span>'
            f'<span class="v2-list-anim-note" data-v2-list-anim-note>'
            f'{_esc(aria_anim)}</span>'
            f'{model_html}'
            f'<button type="button" class="v2-btn v2-btn-secondary" '
            f'data-v2-list-open="{_esc(seat_id)}" '
            f'aria-label="Abrir ficha de {_esc(seat_id)}">Abrir ficha</button>'
            '</li>')
    return ('<ul class="v2-scene-list" id="v2-scene-list" '
            'data-v2-scene-list hidden aria-label="Unidades em lista">'
            f'{"".join(rows)}</ul>')


def _door_html(canonical_count: int, paused: bool = False) -> str:
    count = max(0, int(canonical_count or 0))
    pulse = bool(count > 0 and not paused)
    cls = "v2-door is-pending" + (" has-attention" if pulse else "")
    pulse_ring = ('<span class="v2-door-pulse" aria-hidden="true"></span>'
                  if pulse else "")
    title = ("Porta dos chamados — a rota /chamados chega na F2")
    if count > 0 and paused:
        title = ("Porta dos chamados (pulso congelado: fila pausada) — "
                 "a rota /chamados chega na F2")
    return (
        f'<div class="{cls}" data-v2-door '
        'data-v2-route-pending="/chamados" '
        f'data-v2-door-count="{count}" '
        f'data-v2-door-pulse="{"true" if pulse else "false"}" '
        f'title="{_esc(title)}">'
        f'{pulse_ring}'
        '<span class="v2-door-icon" aria-hidden="true">🚪</span>'
        '<span class="v2-door-label">Porta dos chamados</span>'
        f'<strong class="v2-door-count" data-v2-door-count-num>{count}'
        '</strong>'
        '<span class="v2-door-note">somente leitura</span>'
        '</div>')


def _lighting_label(lighting: str, paused: bool, configured: bool) -> str:
    if not configured:
        return "sem automação"
    if paused or lighting == "off":
        return "Luzes apagadas"
    if lighting == "warn":
        return "Luz de alerta"
    if lighting == "dim":
        return "Luz baixa"
    return "Luz acesa"


def _board_html(scene: dict | None, configured: bool,
                paused: bool = False) -> str:
    if not configured:
        return (
            '<section class="v2-card v2-board" '
            'data-v2-region="mission-board" '
            'data-v2-coord-anim="waiting" data-v2-flow-active="false" '
            'aria-labelledby="v2-board-title">'
            '<div class="v2-board-head"><h3 id="v2-board-title">'
            'Quadro de missões</h3></div>'
            '<p class="v2-empty" data-v2-board-empty>'
            'Sem automação configurada — sem missões para mostrar.</p>'
            '</section>')
    scene = scene if isinstance(scene, dict) else {}
    program = scene.get("program") if isinstance(
        scene.get("program"), dict) else {}
    steps = [step for step in (program.get("steps") or [])
             if isinstance(step, dict)]
    waiting = bool(program.get("waiting"))
    program_label = str(program.get("label") or "")
    current_step = str(program.get("current_step") or "")
    coord_state = _coord_state(scene, paused)
    coord_label = _coord_label(scene, coord_state)
    flow_active = _flow_active(scene) and not paused
    steps_html = []
    for step in steps:
        num = str(step.get("num") or "")
        label = str(step.get("label") or "")
        full = str(step.get("full") or label)
        key = str(step.get("key") or "")
        current = bool(step.get("current"))
        cls = "v2-step is-current" if current else "v2-step"
        aria = ' aria-current="step"' if current else ""
        title = f"{num} {label} — {full}"
        steps_html.append(
            f'<li class="{cls}" data-v2-program-step="{_esc(num)}" '
            f'data-program-key="{_esc(key)}" title="{_esc(title)}"{aria}>'
            f'<span class="v2-step-num">{_esc(num)}</span>'
            f'<span class="v2-step-label">{_esc(label)}</span></li>')
    tasks_tv = scene.get("tasks_tv") if isinstance(
        scene.get("tasks_tv"), dict) else {}
    active = [item for item in (tasks_tv.get("active") or [])
              if isinstance(item, dict)]
    today = tasks_tv.get("today") if isinstance(
        tasks_tv.get("today"), dict) else {}
    queued = tasks_tv.get("queued")
    if queued is None:
        queued = today.get("queued") or 0
    try:
        total = int(today.get("total") or 0)
        running = int(today.get("running") or 0)
        done = int(today.get("done") or 0)
        attention = int(today.get("attention") or 0)
        queued_n = int(queued or 0)
    except (TypeError, ValueError):
        total = running = done = attention = queued_n = 0
    active_html = "".join(
        f'<li class="v2-board-task" data-v2-task="{_esc(item.get("mission_id"))}">'
        f'<span class="v2-mono">{_esc(item.get("mission_id"))}</span> '
        f'<span class="v2-chip">{_esc(item.get("role_label") or "Execução")}</span> '
        f'<span class="v2-board-task-meta">{_esc(item.get("seat"))} · '
        f'{_esc(item.get("state_label") or "Executando")}</span></li>'
        for item in active[:3])
    if not active_html:
        active_html = ('<li class="v2-board-empty" data-v2-board-empty>'
                       'Nenhuma missão em execução agora.</li>')
    wait_text = ""
    if waiting:
        wait_text = ('<span class="v2-board-waiting" '
                     'data-v2-program-waiting="true">aguardando</span>')
    elif program_label:
        wait_text = (f'<span class="v2-board-stage" data-v2-program-current>'
                     f'etapa {_esc(program_label)}</span>')
    steps_block = ""
    if steps_html:
        steps_block = (
            '<ol class="v2-steps" data-v2-program-steps '
            f'data-v2-program-waiting="{"true" if waiting else "false"}">'
            f'{"".join(steps_html)}</ol>')
    coord_html = (
        f'<span class="v2-coordination v2-coord-{coord_state}" '
        f'data-v2-coordination data-v2-coord-anim="{coord_state}" '
        f'data-v2-current-step="{_esc(current_step)}" '
        f'data-v2-flow-active="{"true" if flow_active else "false"}" '
        f'aria-label="{_esc(coord_label)}" title="{_esc(coord_label)}">'
        '<span class="v2-coord-eye" aria-hidden="true">👁</span> '
        f'<span class="v2-coord-label">{_esc(coord_label)}</span></span>')
    return (
        '<section class="v2-card v2-board" '
        'data-v2-region="mission-board" '
        f'data-v2-coord-anim="{coord_state}" '
        f'data-v2-flow-active="{"true" if flow_active else "false"}" '
        'aria-labelledby="v2-board-title">'
        '<div class="v2-board-head">'
        '<h3 id="v2-board-title">Quadro de missões</h3>'
        f'{wait_text}'
        f'{coord_html}'
        '<span class="v2-board-counts" data-v2-board-counts>'
        f'Hoje {total} · execução {running} · concluídas {done} · '
        f'atenção {attention} · fila {queued_n}</span>'
        '</div>'
        f'{steps_block}'
        f'<ul class="v2-board-tasks" data-v2-board-tasks>'
        f'{active_html}</ul>'
        '</section>')


def _unit_fields_html(seat: dict, project: dict | None) -> str:
    state_name, icon, state_label, state_cls = _seat_meta(seat)
    seat_id = str(seat.get("id") or "")
    role_label = str(seat.get("role_label") or "Sem missão")
    mission_id = str(seat.get("mission_id") or "")
    mission_state = seat.get("mission_state")
    mission_label = (_mission_state_label(mission_state)
                     if mission_id else "Sem missão atual")
    agent = str(seat.get("agent") or "")
    model_text = _seat_model_text(seat.get("model"))
    attempt = seat.get("attempt")
    timeline = [entry for entry in (seat.get("timeline") or [])
                if isinstance(entry, dict)]
    last = timeline[0] if timeline else None
    if last:
        when = str(last.get("when") or "")
        last_mission = str(last.get("mission_id") or "")
        last_state = _mission_state_label(last.get("state"))
        last_role = str(last.get("role_label") or "")
        last_bits = []
        if last_mission:
            last_bits.append(f'<span class="v2-mono">{_esc(last_mission)}</span>')
        last_bits.append(_esc(last_state))
        if last_role:
            last_bits.append(_esc(last_role))
        activity_html = (
            f'<time datetime="{_esc(when)}">{_esc(_fmt_local(when))}</time>'
            f' · {" · ".join(last_bits)}')
    else:
        activity_html = "Sem atividade registrada."
    mission_bits = [f'<span class="v2-mono">{_esc(mission_id)}</span>',
                    _esc(mission_label)] if mission_id else []
    if agent:
        mission_bits.append(f'agente {_esc(agent)}')
    mission_html = " · ".join(mission_bits) if mission_bits else "Sem missão atual"
    model_bits = []
    if model_text:
        model_bits.append(f'<span class="v2-mono">{_esc(model_text)}</span>')
    if attempt not in (None, ""):
        model_bits.append(f'tentativa {_esc(attempt)}')
    model_html = " · ".join(model_bits) if model_bits else "—"
    project_line = ""
    if project:
        monogram = str(project.get("monogram") or "")
        name = str(project.get("name") or project.get("id") or "")
        label = f"{monogram} · {name}" if monogram else name
        project_line = (
            f'<div class="v2-field" data-v2-unit-field="base">'
            '<span class="v2-field-label">Base</span>'
            f'<span class="v2-field-value">{_esc(label)}</span></div>')
    return (
        project_line +
        '<div class="v2-field" data-v2-unit-field="role">'
        '<span class="v2-field-label">Papel</span>'
        f'<span class="v2-field-value" data-v2-unit-role>'
        f'{_esc(role_label)}</span></div>'
        '<div class="v2-field" data-v2-unit-field="state">'
        '<span class="v2-field-label">Estado</span>'
        f'<span class="v2-field-value"><span class="v2-state-chip '
        f'{state_cls}" data-v2-unit-state data-state="{_esc(state_name)}">'
        f'<span aria-hidden="true">{_esc(icon)}</span> '
        f'{_esc(state_label)}</span></span></div>'
        '<div class="v2-field" data-v2-unit-field="mission">'
        '<span class="v2-field-label">Missão atual</span>'
        f'<span class="v2-field-value" data-v2-unit-mission>'
        f'{mission_html}</span></div>'
        '<div class="v2-field" data-v2-unit-field="model">'
        '<span class="v2-field-label">Modelo</span>'
        f'<span class="v2-field-value" data-v2-unit-model>'
        f'{model_html}</span></div>'
        '<div class="v2-field" data-v2-unit-field="activity">'
        '<span class="v2-field-label">Última atividade</span>'
        f'<span class="v2-field-value" data-v2-unit-activity>'
        f'{activity_html}</span></div>')


def _unit_context_html(seat: dict) -> str:
    state_name = str(seat.get("state") or "idle")
    mission_state = str(seat.get("mission_state") or "")
    buttons = []
    if state_name == "limited":
        buttons.append(
            '<button type="button" class="v2-btn v2-btn-warn" '
            'data-v2-action-pending="/resume-mission" aria-disabled="true" '
            'disabled title="Ação disponível na F2 (retomar missão limitada)">'
            'Acordar</button>'
            '<span class="v2-reason">Ação de retomar a missão chega na F2; '
            'somente leitura agora.</span>')
    if state_name == "dirty" or seat.get("dirty") or mission_state in (
            "FAILED", "BLOCKED", "BLOCKED_LIMIT", "CLOSED_UNKNOWN"):
        buttons.append(
            '<button type="button" class="v2-btn v2-btn-secondary" '
            'data-v2-action-pending="/chamados" aria-disabled="true" '
            'disabled title="A rota /chamados chega na F2">'
            'Ver chamado</button>'
            '<span class="v2-reason">Chamados chega na F2; somente leitura '
            'agora.</span>')
    if not buttons:
        return '<p class="v2-empty" data-v2-unit-context-empty>Sem ação ' \
               'contextual pendente para esta unidade.</p>'
    return "".join(buttons)


def _unit_actions_html(seat: dict, project: dict | None) -> str:
    seat_id = str(seat.get("id") or "")
    mission_id = str(seat.get("mission_id") or "")
    live_available = bool(seat.get("live_available") and mission_id)
    if live_available:
        session_btn = (
            '<button type="button" class="v2-btn v2-btn-secondary" '
            f'data-v2-session-open="{_esc(mission_id)}" '
            f'data-v2-session-seat="{_esc(seat_id)}" '
            'aria-expanded="false">Sessão ao vivo</button>')
    else:
        session_btn = (
            '<button type="button" class="v2-btn v2-btn-secondary" '
            'data-v2-session-open="" aria-disabled="true" disabled '
            'title="Sem sessão registrada para esta unidade">'
            'Sessão ao vivo</button>'
            '<span class="v2-reason" data-v2-session-reason>'
            'Sem sessão registrada para esta unidade.</span>')
    dossier_btn = (
        '<button type="button" class="v2-btn v2-btn-secondary" '
        f'data-v2-dossier-open="{_esc(seat_id)}" '
        'aria-expanded="false">Dossiê</button>')
    return session_btn + dossier_btn


def _unit_panel_html(project: dict | None, seats: list[dict]) -> str:
    if project is None:
        return (
            '<div class="v2-panel-backdrop" data-v2-panel-backdrop hidden>'
            '</div>'
            '<aside id="v2-unit-panel" class="v2-unit-panel" role="dialog" '
            'aria-modal="true" aria-labelledby="v2-unit-title" '
            'data-v2-unit-panel hidden>'
            '<div class="v2-panel-head"><div>'
            '<p class="v2-panel-kicker" data-v2-unit-project>—</p>'
            '<h2 id="v2-unit-title" data-v2-unit-title>Ficha da unidade</h2>'
            '</div><button type="button" class="v2-panel-close" '
            'data-v2-panel-close aria-label="Fechar ficha da unidade">✕'
            '</button></div>'
            '<div class="v2-panel-body"><p class="v2-empty">'
            'Escolha uma base para abrir a ficha de uma unidade.</p>'
            '</div></aside>')
    monogram = str(project.get("monogram") or "")
    name = str(project.get("name") or project.get("id") or "")
    label = f"{monogram} · {name}" if monogram else name
    if seats:
        details = "".join(
            f'<section class="v2-unit-detail" '
            f'data-v2-unit-detail="{_esc(seat.get("id"))}" '
            f'data-seat-state="{_esc(seat.get("state") or "idle")}" hidden>'
            f'<div class="v2-unit-fields" data-v2-unit-fields>'
            f'{_unit_fields_html(seat, project)}</div>'
            f'<div class="v2-unit-context" data-v2-unit-context>'
            f'{_unit_context_html(seat)}</div>'
            f'<div class="v2-unit-actions" data-v2-unit-actions>'
            f'{_unit_actions_html(seat, project)}</div>'
            '<section class="v2-live-region" data-v2-session-region hidden '
            'aria-label="Sessão ao vivo"></section>'
            '<section class="v2-dossier-region" data-v2-dossier-region '
            'hidden aria-label="Dossiê da unidade"></section>'
            '</section>'
            for seat in seats)
        body = details
    else:
        body = ('<p class="v2-empty" data-v2-unit-empty>Nenhuma unidade '
                'para abrir ficha nesta base.</p>')
    return (
        '<div class="v2-panel-backdrop" data-v2-panel-backdrop hidden></div>'
        '<aside id="v2-unit-panel" class="v2-unit-panel" role="dialog" '
        'aria-modal="true" aria-labelledby="v2-unit-title" '
        'data-v2-unit-panel hidden>'
        '<div class="v2-panel-head"><div>'
        f'<p class="v2-panel-kicker" data-v2-unit-project>{_esc(label)}</p>'
        '<h2 id="v2-unit-title" data-v2-unit-title>Ficha da unidade</h2>'
        '</div><button type="button" class="v2-panel-close" '
        'data-v2-panel-close aria-label="Fechar ficha da unidade">✕'
        '</button></div>'
        f'<div class="v2-panel-body">{body}</div>'
        '</aside>')


def _banners_html(project: dict | None, snapshot: dict | None,
                  config: dict | None, paused: bool) -> str:
    if project is None:
        return ""
    parts = []
    hidden = "" if paused else " hidden"
    parts.append(
        f'<section class="v2-banner v2-banner-paused" '
        f'data-v2-paused-banner role="status"{hidden}>'
        '<div class="v2-banner-text"><strong>PAUSADA</strong>'
        '<span>A fila está pausada; as luzes da central estão apagadas.'
        '</span></div>'
        '<button type="button" class="v2-btn v2-btn-warn" '
        'data-v2-action-pending="/resume" aria-disabled="true" disabled '
        'title="Ação disponível na F2 (mesma confirmação da Configuração)">'
        'Ligar a central</button>'
        '</section>')
    if isinstance(config, dict) and config.get("config_error"):
        parts.append(
            '<section class="v2-banner v2-banner-warn" '
            'data-v2-warning="config_error" role="status">'
            '<div class="v2-banner-text"><strong>Configuração</strong>'
            f'<span>{_esc(config.get("config_error"))}</span></div>'
            '</section>')
    caps = project.get("capabilities") or {}
    if caps.get("automation") and snapshot is None:
        parts.append(
            '<section class="v2-banner v2-banner-error" '
            'data-v2-read-error role="alert">'
            '<div class="v2-banner-text"><strong>Leitura indisponível</strong>'
            '<span>Não foi possível ler o estado desta base '
            '(state_dir ausente ou ilegível).</span></div>'
            '</section>')
    return f'<div class="v2-banners" data-v2-fragment="banners">' \
           f'{"".join(parts)}</div>'


def _now_html(project: dict | None, canonical: dict, scene: dict | None,
              snapshot: dict | None, configured: bool,
              projects_map: dict[str, str]) -> str:
    oldest = canonical.get("oldest") if isinstance(
        canonical.get("oldest"), dict) else None
    if oldest:
        pid = str(oldest.get("project_id") or "")
        pname = str(oldest.get("project_name") or projects_map.get(pid, pid))
        kind_label = str(oldest.get("kind_label") or oldest.get("kind")
                         or "Chamado")
        title = str(oldest.get("title") or "Chamado pendente")
        summary = str(oldest.get("summary") or "")
        age = _age_text(oldest.get("age_seconds"))
        severity = str(oldest.get("severity") or "warn").lower()
        sev_cls = "danger" if severity == "danger" else "warn"
        target_id = str(oldest.get("id") or "")
        kind = str(oldest.get("kind") or "")
        mission_id = str(oldest.get("mission_id") or "")
        meta_bits = [_esc(pname)]
        if mission_id:
            meta_bits.append(f'<span class="v2-mono">{_esc(mission_id)}</span>')
        call_inner = (
            '<div class="v2-now-card-top">'
            '<span class="v2-now-kicker">Chamado mais antigo</span>'
            f'<span class="v2-chip sev-{sev_cls}">{_esc(kind_label)}</span>'
            '</div>'
            f'<h3 class="v2-now-card-title">{_esc(title)}</h3>'
            f'<p class="v2-now-card-text">{_esc(summary)}</p>'
            f'<p class="v2-now-card-meta">{" · ".join(meta_bits)}</p>'
            '<div class="v2-now-card-foot">'
            f'<span class="v2-now-age">{_esc(age)}</span>'
            '<span class="v2-cta is-pending" data-v2-cta="atender" '
            'data-v2-route-pending="/chamados" '
            f'data-v2-target-id="{_esc(target_id)}" aria-disabled="true" '
            'title="Chamados chega na F2">Atender</span>'
            '</div>')
        call_html = (
            f'<article class="v2-now-card v2-call-card severity-{sev_cls}" '
            f'data-v2-now-call="oldest" data-v2-call-id="{_esc(target_id)}" '
            f'data-v2-call-kind="{_esc(kind)}">{call_inner}</article>')
    else:
        call_html = (
            '<article class="v2-now-card v2-call-calm" '
            'data-v2-now-call="calm">'
            '<div class="v2-now-card-top">'
            '<span class="v2-now-kicker">Chamado mais antigo</span>'
            '<span class="v2-chip is-calm">em dia</span></div>'
            '<p class="v2-now-card-text" data-v2-now-calm>'
            'Nenhum chamado. A central está tranquila.</p></article>')

    scene = scene if isinstance(scene, dict) else {}
    seats = [seat for seat in (scene.get("seats") or [])
             if isinstance(seat, dict)] if configured else []
    active_seat = next(
        (seat for seat in seats
         if seat.get("state") in ("working", "dispatching")
         and seat.get("mission_id")), None)
    if active_seat:
        state_name, state_icon, state_label, state_cls = _seat_meta(
            active_seat)
        mission_meta = []
        role = str(active_seat.get("role_label") or "")
        if role:
            mission_meta.append(_esc(role))
        seat_id = str(active_seat.get("id") or "")
        if seat_id:
            mission_meta.append(f'<span class="v2-mono">{_esc(seat_id)}</span>')
        agent = str(active_seat.get("agent") or "")
        if agent:
            mission_meta.append(f'agente {_esc(agent)}')
        mission_html = (
            '<article class="v2-now-card" data-v2-now-mission="active">'
            '<div class="v2-now-card-top">'
            '<span class="v2-now-kicker">Missão em curso</span>'
            f'<span class="v2-state-chip {state_cls}">'
            f'<span aria-hidden="true">{_esc(state_icon)}</span> '
            f'{_esc(state_label)}</span></div>'
            f'<h3 class="v2-now-card-title v2-mono">'
            f'{_esc(active_seat.get("mission_id"))}</h3>'
            f'<p class="v2-now-card-meta">{" · ".join(mission_meta)}</p>'
            f'<p class="v2-now-card-text">{_esc(active_seat.get("text") or "")}'
            '</p></article>')
    else:
        active_task = None
        tasks_today = scene.get("tasks_today") if isinstance(
            scene.get("tasks_today"), dict) else {}
        for item in tasks_today.get("items") or []:
            if isinstance(item, dict) and item.get("state") in _ACTIVE_MISSION_STATES:
                active_task = item
                break
        if active_task:
            mission_id = str(active_task.get("mission_id") or "")
            role = str(active_task.get("role_label") or "")
            state_label = str(active_task.get("state_label")
                              or _mission_state_label(active_task.get("state")))
            seat_id = str(active_task.get("seat") or "")
            meta = [part for part in (role, seat_id) if part]
            mission_html = (
                '<article class="v2-now-card" data-v2-now-mission="active">'
                '<div class="v2-now-card-top">'
                '<span class="v2-now-kicker">Missão em curso</span>'
                f'<span class="v2-chip">{_esc(state_label)}</span></div>'
                f'<h3 class="v2-now-card-title v2-mono">{_esc(mission_id)}</h3>'
                f'<p class="v2-now-card-meta">{_esc(" · ".join(meta))}</p>'
                '</article>')
        else:
            empty_msg = ("Nenhuma missão em curso." if configured
                         else "Sem automação configurada nesta base.")
            mission_html = (
                '<article class="v2-now-card v2-now-empty" '
                'data-v2-now-mission="empty">'
                '<div class="v2-now-card-top">'
                '<span class="v2-now-kicker">Missão em curso</span></div>'
                f'<p class="v2-now-card-text">{_esc(empty_msg)}</p>'
                '</article>')

    results = snapshot.get("results") if isinstance(snapshot, dict) else None
    latest = next((item for item in (results or [])
                   if isinstance(item, dict)), None)
    if latest:
        when = str(latest.get("when") or "")
        mission_id = str(latest.get("mission_id") or "")
        verdict_line = str(latest.get("verdict_line") or "")
        file_name = str(latest.get("file") or "")
        delivery_key = f"{mission_id}|{when}|{file_name}"
        delivery_html = (
            '<article class="v2-now-card" data-v2-now-delivery="latest" '
            f'data-v2-delivery-key="{_esc(delivery_key)}">'
            '<div class="v2-now-card-top">'
            '<span class="v2-now-kicker">Última entrega</span>'
            f'<time datetime="{_esc(when)}">{_esc(_fmt_local(when))}</time>'
            '</div>'
            f'<h3 class="v2-now-card-title v2-mono">{_esc(mission_id)}</h3>'
            f'<p class="v2-now-card-text">{_esc(verdict_line or "Resultado registrado")}</p>'
            f'<p class="v2-now-card-meta v2-mono">{_esc(file_name)}</p>'
            '</article>')
    else:
        empty_msg = ("Nenhuma entrega registrada." if configured
                     else "Sem leitura de entregas (projeto sem automação).")
        delivery_html = (
            '<article class="v2-now-card v2-now-empty" '
            'data-v2-now-delivery="empty">'
            '<div class="v2-now-card-top">'
            '<span class="v2-now-kicker">Última entrega</span></div>'
            f'<p class="v2-now-card-text">{_esc(empty_msg)}</p>'
            '</article>')
    return (
        '<section class="v2-card v2-now" data-v2-region="now" '
        'aria-labelledby="v2-now-title">'
        '<div class="v2-card-head"><h2 id="v2-now-title">Agora</h2>'
        '<span class="v2-pill v2-pill-subtle">relance</span></div>'
        '<div class="v2-now-grid">'
        f'<div class="v2-now-col" data-v2-now-col="call">{call_html}</div>'
        f'<div class="v2-now-col" data-v2-now-col="mission">'
        f'{mission_html}</div>'
        f'<div class="v2-now-col" data-v2-now-col="delivery">'
        f'{delivery_html}</div>'
        '</div></section>')


def _scene_html(project: dict | None, snapshot: dict | None,
                scene: dict | None, canonical_count: int = 0) -> str:
    if project is None:
        return (
            '<section class="v2-card v2-scene" data-v2-region="scene" '
            'data-v2-paused="false" data-v2-lighting="dim" '
            'aria-labelledby="v2-scene-title">'
            '<div class="v2-card-head"><h2 id="v2-scene-title">Cena</h2>'
            '</div>'
            '<p class="v2-empty" data-v2-no-project>'
            'Escolha uma base no seletor acima para ver a cena e as '
            'unidades.</p></section>')
    configured = isinstance(snapshot, dict)
    scene = scene if isinstance(scene, dict) else {}
    seats = [seat for seat in (scene.get("seats") or [])
             if isinstance(seat, dict)] if configured else []
    lighting = str(scene.get("lighting") or "off")
    paused = bool(scene.get("paused"))
    paused_attr = "true" if paused else "false"
    state_note = _lighting_label(lighting, paused, configured)
    anim_map = _seat_anim_map(scene, seats)
    queued_seats = _queued_seat_ids(scene)
    stage_label = _stage_label(scene)
    flow_active = _flow_active(scene) and not paused
    coord_state = _coord_state(scene, paused)
    coord_label = _coord_label(scene, coord_state)
    current_step = str((scene.get("program") or {}).get("current_step") or "") \
        if isinstance(scene.get("program"), dict) else ""
    project_name = str(project.get("name") or project.get("id") or "")
    if configured:
        scene_note = ("Somente leitura · clique numa unidade para abrir a "
                      "ficha.")
        empty_msg = "Nenhuma unidade ativa nesta base."
    elif (project.get("capabilities") or {}).get("automation"):
        scene_note = ("Não foi possível ler o estado desta base — a cena "
                      "aparece vazia, sem dados inventados.")
        empty_msg = "Leitura do estado indisponível."
    else:
        scene_note = "Projeto sem automação configurada; a cena fica vazia."
        empty_msg = "Projeto sem automação configurada — nenhuma unidade para exibir."
    if seats:
        units_html = "".join(
            _unit_tile_html(
                seat, index, project,
                anim=anim_map.get(str(seat.get("id") or ""), "idle"),
                stage_label=stage_label, queued_seats=queued_seats)
            for index, seat in enumerate(seats, start=1))
    else:
        units_html = (f'<p class="v2-empty" data-v2-seats-empty>'
                      f'{_esc(empty_msg)}</p>')
    svg_aria = f"Sala isométrica da base {project_name} — {state_note}"
    return (
        '<section class="v2-card v2-scene" data-v2-region="scene" '
        f'data-v2-lighting="{_esc(lighting)}" data-v2-paused="{paused_attr}" '
        f'data-v2-seat-count="{len(seats)}" '
        f'data-v2-flow-active="{"true" if flow_active else "false"}" '
        f'data-v2-coord-anim="{coord_state}" '
        f'data-v2-current-step="{_esc(current_step)}" '
        'aria-labelledby="v2-scene-title">'
        '<div class="v2-card-head">'
        '<div class="v2-card-title"><h2 id="v2-scene-title">Cena da base</h2>'
        f'<span class="v2-pill v2-pill-subtle" data-v2-lighting-label>'
        f'{_esc(state_note)}</span></div>'
        '<button type="button" class="v2-btn v2-btn-secondary v2-list-toggle" '
        'data-v2-list-toggle aria-expanded="false" '
        'aria-controls="v2-scene-list">Ver em lista</button>'
        '</div>'
        f'<p class="v2-scene-note">{_esc(scene_note)}</p>'
        '<div class="v2-stage" data-v2-scene-stage>'
        '<svg class="v2-room-svg" viewBox="0 0 760 380" '
        'preserveAspectRatio="xMidYMid meet" role="img" '
        f'aria-label="{_esc(svg_aria)}">'
        '<title>Sala isométrica da base</title>'
        '<desc>Palco visual somente leitura; as unidades reais ficam nos '
        'cartões sobre a sala.</desc>'
        '<polygon class="v2-room-wall-l" points="40,190 380,30 380,110 40,270"/>'
        '<polygon class="v2-room-wall-r" points="720,190 380,30 380,110 720,270"/>'
        '<polygon class="v2-room-floor" points="380,30 720,190 380,350 40,190"/>'
        '<polygon class="v2-room-rug" points="380,90 590,190 380,290 170,190"/>'
        '<g class="v2-room-grid-lines">'
        '<line x1="380" y1="60" x2="100" y2="190"/>'
        '<line x1="380" y1="60" x2="660" y2="190"/>'
        '<line x1="380" y1="330" x2="100" y2="190"/>'
        '<line x1="380" y1="330" x2="660" y2="190"/>'
        '<line x1="240" y1="125" x2="520" y2="125"/>'
        '<line x1="190" y1="160" x2="570" y2="160"/>'
        '<line x1="190" y1="220" x2="570" y2="220"/>'
        '<line x1="240" y1="255" x2="520" y2="255"/>'
        '</g>'
        '<g class="v2-room-lamps">'
        '<circle class="v2-lamp" cx="190" cy="110" r="26"/>'
        '<circle class="v2-lamp" cx="570" cy="110" r="26"/>'
        '<circle class="v2-lamp" cx="380" cy="190" r="34"/>'
        '</g>'
        f'<g class="v2-flow-trails" data-v2-flow-active="'
        f'{"true" if flow_active else "false"}" aria-hidden="true">'
        '<line class="v2-flow-line" x1="380" y1="190" x2="170" y2="245"/>'
        '<line class="v2-flow-line" x1="380" y1="190" x2="590" y2="245"/>'
        '<line class="v2-flow-line" x1="380" y1="190" x2="380" y2="305"/>'
        '</g>'
        f'<g class="v2-coordination-hub v2-coord-{coord_state}" '
        f'data-v2-coordination-hub data-v2-coord-anim="{coord_state}" '
        'aria-hidden="true">'
        '<circle class="v2-hub-ring" cx="380" cy="190" r="17"/>'
        '<circle class="v2-hub-eye" cx="380" cy="190" r="6"/>'
        '</g>'
        '</svg>'
        '<div class="v2-stage-overlay">'
        '<div class="v2-stage-top">'
        f'{_door_html(canonical_count, paused)}'
        '<span class="v2-lights" data-v2-lights role="img" '
        f'aria-label="{_esc(state_note)}">'
        '<span class="v2-lights-icon" aria-hidden="true">💡</span> '
        f'{_esc(state_note)}</span>'
        '</div>'
        f'<div class="v2-units" data-v2-units>{units_html}</div>'
        '</div>'
        '</div>'
        f'{_scene_list_html(seats, anim_map)}'
        '</section>')


def render_central(ctx: dict | None = None) -> str:
    """Renderiza a Central v2 (F1) read-only com dados reais já coletados."""
    ctx = ctx if isinstance(ctx, dict) else {}
    registry = ctx.get("registry") if isinstance(
        ctx.get("registry"), dict) else {}
    projects = registry.get("projects") if isinstance(
        registry.get("projects"), list) else []
    project = ctx.get("project") if isinstance(
        ctx.get("project"), dict) else None
    snapshot = ctx.get("snapshot") if isinstance(
        ctx.get("snapshot"), dict) else None
    scene = ctx.get("scene") if isinstance(ctx.get("scene"), dict) else {}
    config = ctx.get("config") if isinstance(ctx.get("config"), dict) else None
    canonical = ctx.get("canonical") if isinstance(
        ctx.get("canonical"), dict) else None
    if canonical is None:
        canonical = canonical_chamados(
            ctx.get("decisions") if isinstance(ctx.get("decisions"), list)
            else [],
            ctx.get("attention_items")
            if isinstance(ctx.get("attention_items"), list) else [])
    try:
        canonical_count = max(
            0, int(canonical.get("attention_count")
                   or canonical.get("count") or 0))
    except (TypeError, ValueError):
        canonical_count = 0
    try:
        info_count = max(0, int(canonical.get("info_count") or 0))
    except (TypeError, ValueError):
        info_count = 0
    generated_at = str(ctx.get("generated_at") or "")
    version = asset_version()
    projects_map = _project_name_map(projects)
    configured = isinstance(snapshot, dict)

    current_id = str(project.get("id") or "") if project else ""
    current_name = str(project.get("name") or current_id) if project else ""
    current_monogram = str(project.get("monogram") or "") if project else ""
    paused = bool(scene.get("paused")) if project is not None else False
    paused_attr = "true" if paused else "false"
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

    if canonical_count:
        count_label = (
            f"Chamados: {canonical_count} "
            f"{'precisa' if canonical_count == 1 else 'precisam'} de atenção")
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
        sub = "Somente leitura · dados reais do painel, atualizados sozinhos."
        eyebrow = (f"Central · Base {current_monogram}"
                   if current_monogram else "Central")
    options = _base_options(projects, current_id)
    if project is not None:
        seats = [seat for seat in (scene.get("seats") or [])
                 if isinstance(seat, dict)] if configured else []
        scene_html = (_scene_html(project, snapshot, scene, canonical_count)
                      + _board_html(scene, configured, paused))
        now_html = _now_html(project, canonical, scene, snapshot, configured,
                             projects_map)
        banners_html = _banners_html(project, snapshot, config, paused)
        panel_html = _unit_panel_html(project, seats)
    else:
        scene_html = (_scene_html(None, None, {}, canonical_count)
                      + _board_html({}, False, False))
        now_html = _now_html(None, canonical, {}, None, False, projects_map)
        banners_html = ""
        panel_html = _unit_panel_html(None, [])
    projects_meta = "".join(
        f'<span data-v2-project-meta data-project-id="{_esc(item.get("id"))}" '
        f'data-project-name="{_esc(item.get("name") or item.get("id"))}" '
        f'data-project-monogram="{_esc(item.get("monogram") or "")}" '
        f'data-automation="{"true" if (item.get("capabilities") or {}).get("automation") else "false"}">'
        '</span>'
        for item in projects if isinstance(item, dict) and item.get("id"))
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#070b10">
<title>{_esc(page_title)}</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/static/v2/v2.css?v={version}">
</head><body class="v2-body" data-page="central" data-v2-phase="F1.1" data-v2-version="{version}" data-project="{_esc(current_id)}" data-v2-refresh-ms="8000" data-v2-live-ms="1000">
<a class="v2-skip" href="#v2-main">Pular para o conteúdo</a>
<div class="v2-shell" data-v2-shell data-v2-paused="{paused_attr}">
<header class="v2-hud" data-v2-region="hud">
 <div class="v2-hud-base">
  <form class="v2-base-form" method="get" action="/central">
   <label class="v2-base-label" for="v2-base-select">Base</label>
   <select class="v2-base-select" id="v2-base-select" name="project" data-v2-base-select aria-label="Selecionar base">{options}</select>
   <noscript><button class="v2-btn" type="submit">Abrir</button></noscript>
  </form>
 </div>
 <div class="v2-hud-status" data-v2-fragment="hud-status">
  <span class="{badge_cls}" data-v2-chamados data-v2-canonical-count="{canonical_count}" data-v2-attention-count="{canonical_count}" data-v2-info-count="{info_count}" role="status" aria-label="{_esc(count_label)}" title="{_esc(count_label)}"><span class="v2-ico" aria-hidden="true">🔔</span> <span class="v2-hud-badge-label">Chamados</span> <strong class="v2-badge-num">{canonical_count}</strong></span>
  <span class="v2-pill v2-pill-state state-{paused_state}" data-v2-paused="{paused_state}" title="{_esc(state_title)}">{_esc(state_label)}</span>
  {info_note}
 </div>
 <div class="v2-hud-usage-wrap" data-v2-fragment="usage">{_usage_html(config if project is not None else None)}</div>
 <span class="v2-conn" id="v2-conn" data-v2-conn data-state="online" role="status" aria-live="polite"><span class="v2-conn-dot" aria-hidden="true"></span><span data-v2-conn-label>Ao vivo</span><span class="v2-conn-sep" aria-hidden="true"> · </span><span data-v2-last-updated data-datetime="{_esc(generated_at)}">atualizado {_esc(_fmt_local(generated_at))}</span></span>
</header>
{_rail_html(current_id, canonical_count)}
<main id="v2-main" class="v2-main" tabindex="-1" data-v2-generated="{_esc(generated_at)}">
 <header class="v2-page-head">
  <p class="v2-eyebrow">{_esc(eyebrow)}</p>
  <h1>{_esc(heading)}</h1>
  <p class="v2-sub">{_esc(sub)}</p>
 </header>
 <div class="v2-fragment-banners" data-v2-fragment="banners-wrap">{banners_html}</div>
 <div class="v2-central-main" data-v2-central-main>
  <div class="v2-fragment v2-fragment-scene" data-v2-fragment="scene">{scene_html}</div>
  <div class="v2-fragment v2-fragment-now" data-v2-fragment="now">{now_html}</div>
 </div>
 {panel_html}
 <div class="v2-projects-meta" data-v2-projects-data hidden>{projects_meta}</div>
 <div id="v2-announcer" class="v2-sr-only" role="status" aria-live="polite" aria-atomic="true" data-v2-announcer></div>
</main>
</div>
<script src="/static/v2/v2.js?v={version}" defer></script>
</body></html>"""
