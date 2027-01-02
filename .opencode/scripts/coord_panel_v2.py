#!/usr/bin/env python3
"""Painel Better Talker v2 — Central F1/F1.1 + Chamados F2 + Missões F3.

Rotas desta fatia:

    GET /central?project=<id>       Central v2 read-only (dados reais)
    GET /chamados?project=<id>      Chamados globais + Briefing (F2)
    GET /missoes?project=<id>&q=    Missões por base + ficha (F3)
    GET /static/v2/v2.css?v=<hash>  asset versionado (Cache-Control: no-store)
    GET /static/v2/v2.js?v=<hash>   asset versionado (Cache-Control: no-store)

Contratos F3 (Missões):
- `render_missoes` agrupa `snapshot.missions`/`pending_queue`/`results` e
  `scene.seats[].timeline` em Em curso / Na fila / Atenção / Concluídas
  (recolhível, por dia, limite 30 + "Ver todas"); busca `?q=` por ID;
  estágio/trilha SÓ com fases observadas; ficha com ações existentes
  `/resume-mission` e `/discard-mission` (confirmação forte), sessão/dossiê/
  resultado somente leitura, `allowed=false` e erro de leitura sem ações;
  banner pausado reutiliza o mesmo POST `/resume` + confirmação do F2.

Contratos F2 (Briefing/ações só com gesto + endpoints existentes):
- `render_chamados` usa `canonical_chamados` (sem info), seções Agora /
  Aguardando / Avisos, filtros por tipo/base, limite + "Ver mais", âncoras
  estáveis `#<id-estavel>`; `INVENTORY["briefing_actions"]` mapeia kinds a
  POSTs reais, confirmação, erro real, HOLD (GET de reconciliação, sem
  reenvio automático), obsoleto e `allowed=false`.
- Ações explícitas da Central (Acordar/Ver chamado/Ligar a central) passam a
  apontar aos Chamados ou ao POST /resume com confirmação única.

Contratos F1/F1.1 (Central read-only; sem FAB Mentor ainda):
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
- Faixa "Agora": chamado mais antigo (CTA Atender → `/chamados#<id>`),
  missão em curso e última entrega; estados calmo/rodando/pausado/limitado/
  erro/sem base/sem conexão.
- Ficha da unidade (painel/sheet) read-only com papel, estado, missão,
  modelo, última atividade, Sessão ao vivo (`GET /api/session`, 1s enquanto
  aberta e visível) e Dossiê (`GET /api/seat-dossier`); Esc fecha, foco
  preso/devolvido. Ações contextuais (Acordar/Ver chamado) apontam ao
  chamado correspondente; Ligar a central usa POST /resume com confirmação.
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

import pathlib
import hashlib
import html
import urllib.parse
from pathlib import Path

ASSET_DIR = Path(__file__).resolve().parent / "panel_v2"
ASSET_FILES = {
    "v2.css": "text/css; charset=utf-8",
    "v2.js": "text/javascript; charset=utf-8",
    "3d/bt-3d.js": "text/javascript; charset=utf-8",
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
    "img-src 'self' data:; "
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
            "status": "v2-F6 alias de /",
            "query": ["project"],
            "note": "alias compatível para Central canônica em /; query preservada",
        },
        "/chamados": {
            "status": "v2-F2 experimental",
            "query": ["project", "base"],
            "note": "lista global (todas as bases) + Briefing; canonical_chamados; "
                    "filtro ?project=/base= opcional; âncora #<id-estavel>",
        },
        "/missoes": {
            "status": "v2-F3 experimental",
            "query": ["project", "q"],
            "note": "por base (default=projeto atual); grupos Em curso/Na fila/"
                    "Atenção/Concluídas; busca ?q= por ID; ficha da missão",
        },
        "/arquivo": {
            "status": "v2-F4 experimental",
            "query": ["project", "period", "kind", "agent", "mission", "q", "all"],
            "note": "global (todas as bases), read-only; filtros server-side; "
                    "timeline agrupada por dia + replay + entregas; sem POST",
        },
        "/inteligencia": {
            "status": "v2-F5 experimental",
            "query": ["project", "tab"],
            "note": "abas mentor|supervisor|config|bases|sistema; mentor+FAB mesmo sistema; config pausa/retoma compartilhado",
        },
        "/": {
            "status": "v2-F6 central (cutover)",
            "query": ["project"],
            "note": "Central v2 (canônico). /index.html alias.",
        },
        "/index.html": {"status": "legado", "note": "alias de /"},
        "/hoje": {"status": "302 -> /", "note": "redirect temporário"},
        "/projetos": {"status": "legado", "note": "lista de bases"},
        "/projetos/<id>": {"status": "legado", "note": "sala do projeto"},
        "/agentes": {"status": "302 -> /projetos", "note": "redirect temporário"},
        "/atencao": {"status": "302 -> /chamados", "note": "redirect temporário"},
        "/historico": {
            "status": "302 -> /arquivo",
            "query": ["project", "limit", "all"],
            "note": "redirect temporário preservando query",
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
            "query": ["project", "mission", "seat"],
            "fields": ["ok", "mission_id", "parts[]", "seat", "active",
                       "reason"],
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
        "/expire-unknown": {
            "fields": ["project", "mission_id", "allowed=1 (confirmado)"],
            "function": "coord_ops.expire_unknown_safe (opt-in humano)",
            "note": "allowed=false/403 sem confirmação explícita; sem "
                    "reenvio e sem descarte; apenas após reconciliação "
                    "somente leitura",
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
        "stale_unknown": {
            "source": "/api/decisions",
            "kind_label": "UNKNOWN sem sinal",
            "severity": "warn",
            "actions": ["expire_unknown"],
            "endpoints": {
                "expire_unknown": {
                    "method": "POST", "path": "/expire-unknown",
                    "fields": ["project", "mission_id", "allowed=1"],
                    "confirm": True,
                    "note": "allowed=false até clique confirmado (askConfirm); "
                            "SSE nunca chama POST",
                },
            },
            "target": ["mission_id", "agent", "stale_seconds",
                       "reconcile_command"],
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
    "briefing_actions": {
        "formato": "POST application/x-www-form-urlencoded, campo project "
                   "obrigatório, Accept: application/json + "
                   "X-Requested-With: fetch; só endpoints de post_routes",
        "consequencias": "texto derivado do tipo/ação real: 'Se você aceitar…' "
                         "e 'Se reter…'; sem efeito inventado",
        "confirmacao": "toda ação forte pede confirmação explícita mostrando "
                       "o efeito; botão desabilita durante POST (anti-duplo)",
        "resultado": "sucesso -> cartão sai + toast + link Ver no diário "
                     "(/historico); erro -> erro real; timeout/5xx/rede -> "
                     "HOLD explícito + reconciliação via GET (sem reenvio "
                     "automático); item sumido -> já resolvido",
        "allowed_false": "sem formulário; mostra motivo de somente leitura "
                         "(capabilities.actions=false ou item.read_only)",
        "proposal": {
            "approve": {"method": "POST", "path": "/approve",
                        "fields": ["project", "file"], "confirm": True},
        },
        "mentor_intent": {
            "forward": {"method": "POST", "path": "/mentor-forward",
                        "fields": ["project", "intent_id"], "confirm": True},
        },
        "question": {
            "reply_question": {
                "method": "POST", "path": "/reply-question",
                "fields": ["project", "mission_id", "session_id", "form_id",
                           "campos dinâmicos de target.fields"],
                "confirm": True,
            },
            "interrupt_question": {
                "method": "POST", "path": "/interrupt-question",
                "fields": ["project", "mission_id", "session_id", "form_id"],
                "confirm": True,
            },
        },
        "merge_pr": {
            "merge": {"method": "POST", "path": "/merge",
                      "fields": ["project", "pr_url"], "confirm": True},
            "close_pr": {
                "method": "POST", "path": "/close-pr",
                "fields": ["project", "pr_url"], "confirm": True,
                "note": "endpoint real, mas fora de actions[] do tipo "
                        "merge_pr; não é oferecido como ação do Briefing",
            },
        },
        "dirty_worktree": {
            "reconcile": {
                "method": None, "path": None,
                "note": "sem POST de reconciliação no painel; só orientação "
                        "manual com target.reconcile_command",
            },
        },
        "config_alert": {
            "paused": {
                "resume": {"method": "POST", "path": "/resume",
                           "fields": ["project"], "confirm": True,
                           "note": "mesma função lógica de /central e F5"},
            },
            "dev_window": {"note": "informativo operacional; sem ação"},
            "coordinator_auto_answer": {"note": "AUTO-12; sem ação"},
            "config_error": {"note": "configuração inválida; sem ação"},
            "default_model_ref": {
                "note": "severidade info; nunca entra no contador canônico"},
        },
        "model_limited": {
            "resume": {"method": "POST", "path": "/resume-mission",
                       "fields": ["project", "mission_id"], "confirm": True},
            "discard": {"method": "POST", "path": "/discard-mission",
                        "fields": ["project", "mission_id", "reason"],
                        "confirm": True},
        },
        "escalation": {
            "merge": {"method": "POST", "path": "/merge",
                      "fields": ["project", "pr_url"], "confirm": True,
                      "note": "apenas quando há pr_url; se não houver, "
                              "orientação manual sem POST"},
        },
    },
    "missoes": {
        "source": "snapshot (missions, pending_queue, results) + "
                  "scene (seats[].timeline, tasks_today.queued, paused) + "
                  "canonical_chamados",
        "groups": {
            "em_curso": "states DISPATCHING/RUNNING/UNKNOWN/"
                        "RESULT_NOT_OBSERVED",
            "na_fila": "pending_queue / tasks_today.queued com posição real",
            "atencao": "missões que geram chamado (canonical attention "
                       "por mission_id/target.mission_id ou estados limitados) "
                       "com link /chamados#<id-estavel>",
            "concluidas": "COMPLETED/DISCARDED (recolhível, agrupada por dia, "
                          "link ao resultado/veredito)",
        },
        "fases": "Diagnóstico→Implementação→Revisão→Correção→Publicação "
                 "somente com fases observadas em coordinator.stage/task_type "
                 "ou seats[].timeline; nunca inventar etapa",
        "acoes": {
            "resume": {"method": "POST", "path": "/resume-mission",
                       "fields": ["project", "mission_id"],
                       "confirm": True,
                       "nota": "reconcilia sessão, reaproveita checkpoint e "
                               "renova teto sob auditoria"},
            "discard": {"method": "POST", "path": "/discard-mission",
                        "fields": ["project", "mission_id", "reason"],
                        "confirm": "forte"},
            "set_mission_model": {
                "method": None, "path": "/set-mission-model",
                "nota": "endpoint real, mas sem fluxo/briefing F2; não "
                        "oferecido em F3",
            },
            "sessao": {"method": "GET", "path": "/api/session"},
            "dossie": {"method": "GET", "path": "/api/seat-dossier"},
            "resultado": {"method": "GET", "path": "/api/result"},
        },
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


def _bottom_nav_html(project_id: str, attention_count: int, active: str = "central") -> str:
    query = f"?project={urllib.parse.quote(project_id)}" if project_id else ""
    items = [
        ("central", "/", "Central", "⌂"),
        ("missoes", f"/missoes{query}", "Missões", "▣"),
        ("chamados", "/chamados", "Chamados", "🔔"),
        ("arquivo", "/arquivo", "Arquivo", "◷"),
        ("inteligencia", f"/inteligencia{query}", "Mais", "✦"),
    ]
    out = ['<nav class="v2-bottom-nav" aria-label="Navegação mobile">']
    for key, href, label, icon in items:
        cls = "v2-bottom-nav-item" + (" is-active" if active == key else "")
        aria = ' aria-current="page"' if active == key else ""
        badge = ""
        if key == "chamados" and attention_count:
            badge = f'<span class="v2-bottom-nav-badge">{attention_count}</span>'
        out.append(f'<a class="{cls}" href="{_esc(href)}"{aria}><span class="v2-bottom-nav-icon" aria-hidden="true">{icon}</span><span class="v2-bottom-nav-label">{_esc(label)}</span>{badge}</a>')
    out.append('</nav>')
    return "".join(out)


def _rail_html(project_id: str, attention_count: int,
               active: str = "central") -> str:
    query = f"?project={urllib.parse.quote(project_id)}" if project_id else ""
    count_html = ""
    if attention_count:
        count_html = (f'<span class="v2-rail-count" '
                      f'data-v2-rail-attention>{attention_count}</span>')

    def link(route, label, *, is_active=False, extra_cls="", extra=""):
        cls = "v2-rail-link" + (" is-active" if is_active else "")
        if extra_cls:
            cls += " " + extra_cls
        aria = ' aria-current="page"' if is_active else ""
        return (f'<a class="{cls}" href="{_esc(route)}"{aria}>{_esc(label)}'
                f'{extra}</a>')

    central_cls = "v2-rail-link" + (" is-active" if active == "central" else "")
    central_aria = ' aria-current="page"' if active == "central" else ""
    chamados_cls = "v2-rail-link v2-rail-chamados" + (
        " is-active" if active == "chamados" else "")
    chamados_aria = ' aria-current="page"' if active == "chamados" else ""
    missoes_cls = "v2-rail-link" + (" is-active" if active == "missoes" else "")
    missoes_aria = ' aria-current="page"' if active == "missoes" else ""
    arquivo_cls = "v2-rail-link" + (" is-active" if active == "arquivo" else "")
    arquivo_aria = ' aria-current="page"' if active == "arquivo" else ""
    intel_cls = "v2-rail-link" + (" is-active" if active == "inteligencia" else "")
    intel_aria = ' aria-current="page"' if active == "inteligencia" else ""
    return (
        '<nav class="v2-rail" aria-label="Navegação principal">'
        f'<a class="{central_cls}" href="/{_esc(query)}"{central_aria}>Central</a>'
        f'<a class="{chamados_cls}" href="/chamados" data-v2-route="/chamados"{chamados_aria}>Chamados {count_html}</a>'
        f'<a class="{missoes_cls}" href="/missoes{_esc(query)}"{missoes_aria}>Missões</a>'
        f'<a class="{arquivo_cls}" href="/arquivo"{arquivo_aria}>Arquivo</a>'
        f'<a class="{intel_cls}" href="/inteligencia{_esc(query)}" data-v2-route="/inteligencia"{intel_aria}>Inteligência</a>'
        '</nav>')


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
    # IDs de decisions não são prefixados pela base; se duas bases tiverem
    # ids iguais, o identificador estável global recebe o prefixo do projeto.
    raw_counts: dict[str, int] = {}
    for item in items:
        raw_id = str(item.get("id") or "")
        raw_counts[raw_id] = raw_counts.get(raw_id, 0) + 1
    for item in items:
        raw_id = str(item.get("id") or "")
        pid = str(item.get("project_id") or "")
        if raw_counts.get(raw_id, 0) > 1 and pid and not raw_id.startswith(
                pid + ":"):
            item["stable_id"] = f"{pid}:{raw_id}"
        else:
            item["stable_id"] = raw_id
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
    title = "Abrir Chamados — contagem global de atenção real"
    if count > 0 and paused:
        title = "Abrir Chamados (pulso congelado: fila pausada)"
    return (
        f'<a class="{cls}" href="/chamados" data-v2-door '
        'data-v2-route="/chamados" '
        f'data-v2-door-count="{count}" '
        f'data-v2-door-pulse="{"true" if pulse else "false"}" '
        f'title="{_esc(title)}">'
        f'{pulse_ring}'
        '<span class="v2-door-icon" aria-hidden="true">🚪</span>'
        '<span class="v2-door-label">Porta dos chamados</span>'
        f'<strong class="v2-door-count" data-v2-door-count-num>{count}'
        '</strong>'
        '<span class="v2-door-note">abrir</span>'
        '</a>')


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


def _unit_context_html(seat: dict, *, acordar_href: str = "",
                       ver_chamado_href: str = "") -> str:
    state_name = str(seat.get("state") or "idle")
    mission_state = str(seat.get("mission_state") or "")
    buttons = []
    if state_name == "limited":
        if acordar_href:
            buttons.append(
                f'<a class="v2-btn v2-btn-warn" href="{_esc(acordar_href)}" '
                'data-v2-action="open-chamado">Acordar</a>')
        else:
            buttons.append(
                '<button type="button" class="v2-btn v2-btn-warn" '
                'aria-disabled="true" disabled '
                'title="Sem chamado de missão limitada associado">'
                'Acordar</button>')
    if state_name == "dirty" or seat.get("dirty") or mission_state in (
            "FAILED", "BLOCKED", "BLOCKED_LIMIT", "CLOSED_UNKNOWN"):
        href = ver_chamado_href or "/chamados"
        buttons.append(
            f'<a class="v2-btn v2-btn-secondary" href="{_esc(href)}" '
            'data-v2-action="open-chamado">Ver chamado</a>')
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
    look_btn = (
        '<button type="button" class="v2-btn v2-btn-secondary" '
        f'data-v2-look-toggle="{_esc(seat_id)}" '
        f'aria-pressed="false" aria-controls="v2-look-{_esc(seat_id)}">'
        'Olhar unidade</button>')
    dossier_btn = (
        '<button type="button" class="v2-btn v2-btn-secondary" '
        f'data-v2-dossier-open="{_esc(seat_id)}" '
        'aria-expanded="false">Dossiê</button>')
    return look_btn + session_btn + dossier_btn


def _chamado_href_for_seat(seat: dict, canonical_items: list[dict] | None,
                           kind: str) -> str:
    if not canonical_items:
        return ""
    seat_id = str(seat.get("id") or "")
    mission_id = str(seat.get("mission_id") or "")
    for item in canonical_items:
        if not isinstance(item, dict) or item.get("kind") != kind:
            continue
        target = item.get("target") if isinstance(item.get("target"), dict) else {}
        if kind == "model_limited" and mission_id and (
                str(target.get("mission_id") or "") == mission_id
                or str(item.get("id") or "").endswith(mission_id)):
            return "/chamados#" + urllib.parse.quote(
                str(item.get("stable_id") or item.get("id") or ""), safe="")
        if kind == "dirty_worktree" and seat_id and (
                str(target.get("seat") or "") == seat_id):
            return "/chamados#" + urllib.parse.quote(
                str(item.get("stable_id") or item.get("id") or ""), safe="")
    return ""


def _unit_panel_html(project: dict | None, seats: list[dict],
                     canonical_items: list[dict] | None = None) -> str:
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
        details = []
        for seat in seats:
            acordar = _chamado_href_for_seat(
                seat, canonical_items, "model_limited")
            ver_chamado = _chamado_href_for_seat(
                seat, canonical_items, "dirty_worktree")
            context_html = _unit_context_html(
                seat, acordar_href=acordar, ver_chamado_href=ver_chamado)
            details.append(
                f'<section class="v2-unit-detail" '
                f'data-v2-unit-detail="{_esc(seat.get("id"))}" '
                f'data-seat-state="{_esc(seat.get("state") or "idle")}" hidden>'
                f'<div class="v2-unit-fields" data-v2-unit-fields>'
                f'{_unit_fields_html(seat, project)}</div>'
                f'<div class="v2-unit-context" data-v2-unit-context>'
                f'{context_html}</div>'
                f'<div class="v2-unit-actions" data-v2-unit-actions>'
                f'{_unit_actions_html(seat, project)}</div>'
                '<section class="v2-live-region" data-v2-session-region hidden '
                'aria-label="Sessão ao vivo"></section>'
                '<section class="v2-dossier-region" data-v2-dossier-region '
                'hidden aria-label="Dossiê da unidade"></section>'
                f'<section id="v2-look-{_esc(seat.get("id"))}" '
                f'data-v2-look-region hidden aria-label="Visão da unidade">'
                f'<header data-v2-look-header>'
                f'<span data-v2-look-seat>{_esc(seat.get("id"))}</span> '
                f'<span data-v2-look-mission>{_esc(seat.get("mission_id") or "—")}</span> '
                f'<span data-v2-look-role>{_esc(seat.get("role_label") or "—")}</span> '
                f'<span data-v2-look-model>{_esc(_seat_model_text(seat.get("model")))}</span> '
                f'<span data-v2-look-state>{_esc(seat.get("state") or "idle")}</span>'
                f'</header>'
                f'<button type="button" data-v2-look-exit>Sair da visão</button>'
                f'</section>'
                '</section>')
        body = "".join(details)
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
        'data-v2-post-url="/resume" '
        f'data-v2-post-project="{_esc(str(project.get("id") or ""))}" '
        'data-v2-confirm-text="Retomar a fila? O arquivo PAUSED será '
        'removido e novas missões poderão iniciar; ação registrada no diário '
        'via /resume." '
        'data-v2-effect="A fila volta a despachar; nenhuma missão é '
        'enfileirada por esta ação, que usa o endpoint existente /resume." '
        'data-v2-action-label="Ligar a central">Ligar a central</button>'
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
        target_id = str(oldest.get("stable_id") or oldest.get("id") or "")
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
            f'<a class="v2-cta" href="/chamados#'
            f'{urllib.parse.quote(target_id, safe="") if target_id else ""}" '
            'data-v2-cta="atender" data-v2-route="/chamados" '
            f'data-v2-target-id="{_esc(target_id)}">Atender</a>'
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



def _3d_stage_html(project: dict | None) -> str:
    if project is None:
        return ""
    return (
        '<section class="v2-3d-stage" data-v2-3d-stage aria-label="Colmeia 3D">'
        '<button type="button" class="v2-btn v2-btn-secondary" '
        'data-v2-3d-toggle aria-pressed="false" '
        'aria-controls="bt-3d-root">Ver colmeia 3D</button>'
        '<div id="bt-3d-root" data-bt-3d-root hidden></div>'
        '<p class="v2-reason" data-v2-3d-status>'
        'A cena 3D carrega sob demanda (WebGL). '
        'Alternativa: Ver em lista.</p>'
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
                      + _board_html(scene, configured, paused)
                      + _3d_stage_html(project))
        now_html = _now_html(project, canonical, scene, snapshot, configured,
                             projects_map)
        banners_html = _banners_html(project, snapshot, config, paused)
        panel_html = _unit_panel_html(
            project, seats, canonical.get("items") or [])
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
  <a class="{badge_cls}" href="/chamados" data-v2-chamados data-v2-route="/chamados" data-v2-canonical-count="{canonical_count}" data-v2-attention-count="{canonical_count}" data-v2-info-count="{info_count}" role="status" aria-label="{_esc(count_label)}" title="{_esc(count_label)}"><span class="v2-ico" aria-hidden="true">🔔</span> <span class="v2-hud-badge-label">Chamados</span> <strong class="v2-badge-num">{canonical_count}</strong></a>
  <span class="v2-pill v2-pill-state state-{paused_state}" data-v2-paused="{paused_state}" title="{_esc(state_title)}">{_esc(state_label)}</span>
  {info_note}
 </div>
 <div class="v2-hud-usage-wrap" data-v2-fragment="usage">{_usage_html(config if project is not None else None)}</div>
 <span class="v2-conn" id="v2-conn" data-v2-conn data-state="online" role="status" aria-live="polite"><span class="v2-conn-dot" aria-hidden="true"></span><span data-v2-conn-label>Ao vivo</span><span class="v2-conn-sep" aria-hidden="true"> · </span><span data-v2-last-updated data-datetime="{_esc(generated_at)}">atualizado {_esc(_fmt_local(generated_at))}</span></span>
</header>
{_rail_html(current_id, canonical_count, active='central')}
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
 <div id="v2-toast" class="v2-toast" data-v2-toast role="status" aria-live="polite" hidden></div>
</main>
{_bottom_nav_html(current_id, canonical_count, active="central")}
</div>
{_v2_fab_html(current_id)}
<script src="/static/v2/v2.js?v={version}" defer></script>
</body></html>"""

# ---------------------------------------------------------------------------
# F2 — Chamados globais + Briefing (somente endpoints POST existentes).
# ---------------------------------------------------------------------------
_STALE_SECONDS = 3600
_CALLODS_LIMIT = 8
_ACTIONABLE_KINDS = {
    "proposal", "mentor_intent", "question", "merge_pr", "model_limited",
    "escalation", "dirty_worktree", "stale_unknown",
}


def _severity_rank(item: dict) -> int:
    return 0 if str(item.get("severity") or "warn").lower() == "danger" else 1


def _age_num(item: dict) -> float:
    try:
        return float(item.get("age_seconds"))
    except (TypeError, ValueError):
        return -1.0


def _sort_chamados(items: list[dict]) -> list[dict]:
    return sorted(items,
                  key=lambda item: (_severity_rank(item), -_age_num(item)))


def _classify_chamados(canonical_items: list[dict], info_items: list[dict],
                       filter_project: str = "") -> dict[str, list[dict]]:
    def match(item: dict) -> bool:
        return not filter_project or str(
            item.get("project_id") or "") == filter_project

    agora: list[dict] = []
    aguardando: list[dict] = []
    for item in canonical_items:
        if not isinstance(item, dict) or not match(item):
            continue
        severity = str(item.get("severity") or "warn").lower()
        age = _age_num(item)
        if severity == "danger" or age >= _STALE_SECONDS:
            agora.append(item)
        else:
            aguardando.append(item)
    avisos = [item for item in info_items
              if isinstance(item, dict) and match(item)]
    return {
        "agora": _sort_chamados(agora),
        "aguardando": _sort_chamados(aguardando),
        "avisos": sorted(avisos, key=lambda item: -_age_num(item)),
    }


def _consequence_text(kind: str, actions: list[str], target: dict) -> tuple[str, str]:
    """Efeitos reais derivados do tipo/ação; sem progresso/efeito inventado."""
    file_name = str(target.get("file") or "")
    intent_id = str(target.get("intent_id") or "")
    mission_id = str(target.get("mission_id") or "")
    pr_url = str(target.get("pr_url") or "")
    config_key = str(target.get("config_key") or "")
    if kind == "proposal":
        return (
            f"Se você aceitar: a proposta {file_name or 'aguardando'} é "
            "aprovada pelo endpoint /approve e registrada no diário; nada é "
            "enfileirado automaticamente pela aprovação.",
            "Se você reter: a proposta continua aguardando decisão e nada é "
            "enfileirado.",
        )
    if kind == "mentor_intent":
        return (
            f"Se você aceitar: a intenção {intent_id or 'pendente'} é "
            "encaminhada ao coordenador via /mentor-forward; nada é "
            "enfileirado sem aprovação humana.",
            "Se você reter: a intenção permanece registrada sem "
            "encaminhamento.",
        )
    if kind == "question":
        parts = []
        if "reply_question" in actions:
            parts.append("responder via /reply-question encaminha a resposta "
                         "à sessão pendente")
        if "interrupt_question" in actions:
            parts.append("interromper via /interrupt-question encerra a "
                         "sessão e a missão sem reenvio")
        return (
            "Se você aceitar: " + ("; ".join(parts) or "ação registrada no "
                                   "diário") + ".",
            "Se você reter: a pergunta segue pendente; nenhuma resposta ou "
            "interrupção é enviada.",
        )
    if kind in ("merge_pr", "escalation"):
        if pr_url and "merge" in actions:
            return (
                f"Se você aceitar: o PR {pr_url} é mergeado via /merge e "
                "registrado no diário.",
                "Se você reter: o PR permanece aberto; nenhum merge é feito.",
            )
        return (
            "Sem PR aberto confirmado: não há endpoint de merge disponível "
            "para este item; use a verificação manual do PR.",
            "Se você reter: o item segue pendente sem ação automática.",
        )
    if kind == "stale_unknown":
        return (
            f"Se você confirmar: a missão {mission_id or 'UNKNOWN'} passa por "
            "reconciliação somente leitura (GET sessão/mensagens); com "
            "resultado integral fecha COMPLETED; sem resultado, worktree "
            "limpa e sem permissões pendentes fecha CLOSED_UNKNOWN e libera "
            "o WIP. Sem reenvio e sem descarte (posts: 0).",
            "Se você reter: a missão permanece UNKNOWN/RESULT_NOT_OBSERVED "
            "em ACTIVE_STATES, mantendo WIP 1 ocupado até reconciliação "
            "explícita.",
        )
    if kind == "dirty_worktree":
        cmd = str(target.get("reconcile_command") or
                  "python3 .opencode/scripts/coord_ops.py reconcile "
                  "--worktree <path> --against origin/main")
        return (
            "Não existe POST de reconciliação no painel: a resolução é "
            f"manual no terminal com `{cmd}`.",
            "Se você reter: a worktree permanece suja e não é usada antes da "
            "reconciliação.",
        )
    if kind == "config_alert" and config_key == "paused":
        return (
            "Se você aceitar: o arquivo PAUSED é removido via /resume, a "
            "central volta a acender e novas missões podem iniciar.",
            "Se você reter: a fila segue pausada e nenhuma missão nova "
            "inicia.",
        )
    if kind == "model_limited":
        parts = []
        if "resume" in actions:
            parts.append(f"retomar {mission_id or 'a missão'} via "
                         "/resume-mission reconcilia a sessão e renova o "
                         "teto sob auditoria")
        if "discard" in actions:
            parts.append(f"descartar {mission_id or 'a missão'} via "
                         "/discard-mission encerra sem resultado e sem "
                         "reenvio")
        return (
            "Se você aceitar: " + ("; ".join(parts) or "ação registrada no "
                                   "diário") + ".",
            "Se você reter: a missão segue limitada (Zzz), sem despacho.",
        )
    return (
        "Aviso informativo: não há efeito de aprovação; nenhuma ação é "
        "exigida.",
        "Se você reter: o aviso permanece visível na seção Avisos e não "
        "conta como atenção.",
    )


def _action_form(*, item: dict, endpoint: str, fields: dict, label: str,
                 effect: str, confirm_text: str,
                 btn_cls: str = "v2-btn", extra_html: str = "") -> str:
    item_id = str(item.get("stable_id") or item.get("id") or "")
    kind = str(item.get("kind") or "")
    project = str(item.get("project_id") or "")
    hidden = "".join(
        f'<input type="hidden" name="{_esc(key)}" value="{_esc(value)}">'
        for key, value in fields.items())
    return (
        f'<form class="v2-action-form" method="post" action="{_esc(endpoint)}" '
        f'data-v2-post-url="{_esc(endpoint)}" '
        f'data-v2-confirm-text="{_esc(confirm_text)}" '
        f'data-v2-effect="{_esc(effect)}" '
        f'data-v2-item-id="{_esc(item_id)}" '
        f'data-v2-item-kind="{_esc(kind)}" '
        f'data-v2-project="{_esc(project)}">'
        f'{hidden}{extra_html}'
        f'<button type="submit" class="{btn_cls}" '
        f'data-v2-action-label="{_esc(label)}" '
        f'data-v2-endpoint="{_esc(endpoint)}">{_esc(label)}</button>'
        '</form>')


def _question_fields_html(fields: list[dict] | None) -> str:
    parts = []
    for field in fields or []:
        if not isinstance(field, dict):
            continue
        key = str(field.get("id") or "")
        if not key:
            continue
        label = str(field.get("label") or key)
        kind = str(field.get("type") or "string")
        required = field.get("required", True) is not False
        req = " required" if required else ""
        options = field.get("options") or []
        if kind in ("select", "multiselect"):
            multiple = " multiple" if kind == "multiselect" else ""
            opt_html = []
            for opt in options:
                if isinstance(opt, dict):
                    value = str(opt.get("value") or opt.get("id") or "")
                    label = str(opt.get("label") or value)
                else:
                    value = label = str(opt)
                opt_html.append(
                    f'<option value="{_esc(value)}">{_esc(label)}</option>')
            opts = "".join(opt_html)
            parts.append(
                f'<label class="v2-field"><span class="v2-field-label">'
                f'{_esc(label)}</span><select name="{_esc(key)}"{multiple}'
                f'{req}>{opts}</select></label>')
            if field.get("custom"):
                parts.append(
                    f'<label class="v2-field"><span class="v2-field-label">'
                    f'{_esc(label)} — personalizado</span>'
                    f'<input type="text" name="{_esc(key)}__custom"></label>')
        elif kind == "number":
            parts.append(
                f'<label class="v2-field"><span class="v2-field-label">'
                f'{_esc(label)}</span><input type="number" '
                f'name="{_esc(key)}"{req}></label>')
        else:
            parts.append(
                f'<label class="v2-field"><span class="v2-field-label">'
                f'{_esc(label)}</span><input type="text" '
                f'name="{_esc(key)}"{req}></label>')
    return '<div class="v2-question-fields">' + "".join(parts) + '</div>'


def _briefing_actions_html(item: dict, read_only_reason: str) -> str:
    kind = str(item.get("kind") or "")
    actions = [str(a) for a in (item.get("actions") or [])]
    target = item.get("target") if isinstance(item.get("target"), dict) else {}
    item_id = str(item.get("id") or "")
    project = str(item.get("project_id") or "")
    title = str(item.get("title") or item_id)
    mission_id = str(item.get("mission_id") or
                     target.get("mission_id") or "")
    file_name = str(target.get("file") or "")
    intent_id = str(target.get("intent_id") or "")
    pr_url = str(target.get("pr_url") or "")
    severity = str(item.get("severity") or "warn").lower()
    accept_text, retain_text = _consequence_text(kind, actions, target)
    dismiss = ('<button type="button" class="v2-btn v2-btn-secondary" '
               'data-v2-briefing-dismiss>Reter / Depois</button>')
    forms: list[str] = []
    if read_only_reason:
        return (
            f'<p class="v2-readonly-reason" data-v2-readonly-reason>'
            f'{_esc(read_only_reason)}</p>{dismiss}')
    if kind == "proposal" and "approve" in actions:
        effects = ("Aprovar a proposta, registrando a decisão no diário; "
                   "nada é enfileirado automaticamente.")
        forms.append(_action_form(
            item=item, endpoint="/approve",
            fields={"project": project, "file": file_name,
                    "mission_id": mission_id},
            label="Aprovar proposta", btn_cls="v2-btn v2-btn-primary",
            effect=effects,
            confirm_text=f"Confirmar aprovação da proposta "
                         f"{file_name or item_id}? {effects}"))
    elif kind == "mentor_intent" and "forward" in actions:
        effects = ("Encaminhar a intenção ao coordenador via /mentor-forward; "
                   "nada é enfileirado sem aprovação humana.")
        forms.append(_action_form(
            item=item, endpoint="/mentor-forward",
            fields={"project": project, "intent_id": intent_id},
            label="Encaminhar ao coordenador",
            btn_cls="v2-btn v2-btn-primary", effect=effects,
            confirm_text=f"Confirmar encaminhamento da intenção "
                         f"{intent_id or item_id}? {effects}"))
    elif kind == "question":
        base_fields = {
            "project": project, "mission_id": mission_id,
            "session_id": str(target.get("session_id") or ""),
            "form_id": str(target.get("form_id") or ""),
        }
        if "reply_question" in actions:
            effects = ("Enviar a resposta ao formulário pendente via "
                       "/reply-question e registrar no diário.")
            forms.append(_action_form(
                item=item, endpoint="/reply-question", fields=base_fields,
                label="Responder pergunta", btn_cls="v2-btn v2-btn-primary",
                effect=effects,
                confirm_text=f"Confirmar resposta à pergunta "
                             f"{base_fields['form_id'] or item_id}? {effects}",
                extra_html=_question_fields_html(target.get("fields"))))
        if "interrupt_question" in actions:
            effects = ("Interromper a sessão e encerrar a missão via "
                       "/interrupt-question, sem reenvio.")
            forms.append(_action_form(
                item=item, endpoint="/interrupt-question",
                fields=base_fields, label="Interromper sessão",
                btn_cls="v2-btn v2-btn-danger", effect=effects,
                confirm_text=f"Confirmar interrupção da sessão "
                             f"{base_fields['session_id'] or item_id}? "
                             f"{effects}"))
    elif kind in ("merge_pr", "escalation"):
        if "merge" in actions and pr_url:
            effects = f"Fazer merge do PR {pr_url} via /merge e registrar no diário."
            forms.append(_action_form(
                item=item, endpoint="/merge",
                fields={"project": project, "pr_url": pr_url},
                label="Fazer merge", btn_cls="v2-btn v2-btn-primary",
                effect=effects,
                confirm_text=f"Confirmar merge do PR {pr_url}? {effects}"))
        elif not pr_url:
            forms.append('<p class="v2-empty" data-v2-manual-note>'
                         'Sem PR aberto associado: nenhuma ação de merge '
                         'disponível no painel.</p>')
    elif kind == "stale_unknown" and "expire_unknown" in actions:
        effects = (
            f"Reconciliar {mission_id or 'a missão'} somente leitura e, se "
            "seguro, encerrar sem resultado (CLOSED_UNKNOWN) liberando o "
            "WIP; sem reenvio, sem descarte, sem POST fora deste clique "
            "confirmado.")
        forms.append(_action_form(
            item=item, endpoint="/expire-unknown",
            fields={"project": project, "mission_id": mission_id,
                    "allowed": "1"},
            label="Reconciliar / Expirar órfão",
            btn_cls="v2-btn v2-btn-primary", effect=effects,
            confirm_text=f"Confirmar reconciliação/expiração segura da "
                         f"missão {mission_id or item_id}? {effects}"))
    elif kind == "dirty_worktree":
        cmd = str(target.get("reconcile_command") or
                  "python3 .opencode/scripts/coord_ops.py reconcile "
                  "--worktree <path> --against origin/main")
        forms.append(
            '<div class="v2-manual-command" data-v2-manual-command>'
            '<p class="v2-field-label">Sem endpoint POST de reconciliação '
            'no painel — comando manual:</p>'
            f'<code class="v2-mono">{_esc(cmd)}</code></div>')
    elif kind == "config_alert" and str(
            item.get("config_key") or "") == "paused" and "resume" in actions:
        effects = ("Retomar a fila (remover PAUSED) via /resume; novas "
                   "missões poderão iniciar.")
        forms.append(_action_form(
            item=item, endpoint="/resume", fields={"project": project},
            label="Ligar a central", btn_cls="v2-btn v2-btn-primary",
            effect=effects, confirm_text=f"Confirmar retomada da fila? "
                                         f"{effects}"))
    elif kind == "model_limited":
        if "resume" in actions:
            effects = (f"Retomar a missão {mission_id or item_id} via "
                       "/resume-mission: reconcilia a sessão e renova o teto "
                       "de tentativas sob auditoria.")
            forms.append(_action_form(
                item=item, endpoint="/resume-mission",
                fields={"project": project, "mission_id": mission_id},
                label="Acordar / retomar", btn_cls="v2-btn v2-btn-primary",
                effect=effects,
                confirm_text=f"Confirmar retomada da missão "
                             f"{mission_id or item_id}? {effects}"))
        if "discard" in actions:
            effects = (f"Descartar a missão {mission_id or item_id} via "
                       "/discard-mission: encerra sem resultado e não será "
                       "reexecutada.")
            forms.append(_action_form(
                item=item, endpoint="/discard-mission",
                fields={"project": project, "mission_id": mission_id},
                label="Descartar missão", btn_cls="v2-btn v2-btn-danger",
                effect=effects,
                confirm_text=f"Confirmar descarte da missão "
                             f"{mission_id or item_id}? {effects}",
                extra_html=('<label class="v2-field">'
                            '<span class="v2-field-label">Motivo '
                            '(opcional)</span>'
                            '<input type="text" name="reason"></label>')))
    if not forms:
        if severity == "info" or kind == "config_alert":
            forms.append('<p class="v2-empty" data-v2-info-note>'
                         'Aviso informativo: nenhuma ação disponível; '
                         'não bloqueia a fila nem entra no badge.</p>')
        else:
            forms.append('<p class="v2-empty" data-v2-no-action>'
                         'Nenhuma ação disponível para este item no painel '
                         '(somente leitura).</p>')
    consequences = (
        '<section class="v2-briefing-section" data-v2-consequences>'
        '<h3>Consequências</h3>'
        '<div class="v2-consequence-grid">'
        f'<div class="v2-consequence"><h4>Se você aceitar…</h4>'
        f'<p>{_esc(accept_text)}</p></div>'
        f'<div class="v2-consequence"><h4>Se você reter…</h4>'
        f'<p>{_esc(retain_text)}</p></div>'
        '</div></section>')
    action_block = (
        '<section class="v2-briefing-section" data-v2-briefing-actions>'
        '<h3>Ações</h3>'
        f'<div class="v2-action-list">{"".join(forms)}{dismiss}</div>'
        '</section>')
    return consequences + action_block


def _briefing_html(item: dict, projects_map: dict[str, str],
                   projects: list[dict] | None = None,
                   *, info: bool = False) -> str:
    item_id = str(item.get("stable_id") or item.get("id") or "")
    kind = str(item.get("kind") or "config_alert")
    kind_label = str(item.get("kind_label") or kind)
    severity = ("info" if info else
                str(item.get("severity") or "warn").lower())
    sev_label = {"danger": "Urgente", "warn": "Atenção",
                 "info": "Informativo"}.get(severity, severity)
    age = _age_text(item.get("age_seconds"))
    pid = str(item.get("project_id") or "")
    pname = projects_map.get(pid, pid or "Global")
    mission_id = str(item.get("mission_id") or "")
    target = item.get("target") if isinstance(item.get("target"), dict) else {}
    title = str(item.get("title") or item_id)
    summary = str(item.get("summary") or "")
    caps_by_id = {
        str(p.get("id") or ""): (p.get("capabilities") or {})
        for p in (projects or []) if isinstance(p, dict)}
    allowed = bool((caps_by_id.get(pid) or {}).get("actions"))
    read_only_reason = ""
    if not allowed and (info or kind in _ACTIONABLE_KINDS or
                        (kind == "config_alert" and
                         str(item.get("config_key") or "") == "paused")):
        read_only_reason = (
            f"Somente leitura: projeto {pname} tem ações desabilitadas "
            "(allowed=false).")
    elif item.get("read_only") is True and kind in _ACTIONABLE_KINDS:
        read_only_reason = (
            "Somente leitura: este chamado não permite ações no painel "
            "(allowed=false).")
    links = []
    if mission_id:
        links.append(
            f'<a class="v2-btn v2-btn-secondary" '
            f'href="/central?project={urllib.parse.quote(pid)}#v2-now" '
            'data-v2-link-pending="/missoes" '
            'title="Página Missões chega na F3; abre a Central da base">'
            'Ver missão</a>')
        links.append(
            f'<a class="v2-btn v2-btn-secondary" '
            f'href="/api/session?project={urllib.parse.quote(pid)}&mission='
            f'{urllib.parse.quote(mission_id)}" target="_blank" '
            'rel="noopener">Ver sessão</a>')
    seat = str(target.get("seat") or "")
    if seat:
        links.append(
            f'<a class="v2-btn v2-btn-secondary" '
            f'href="/api/seat-dossier?project={urllib.parse.quote(pid)}'
            f'&seat={urllib.parse.quote(seat)}" target="_blank" '
            'rel="noopener">Dossiê</a>')
    header = (
        '<div class="v2-briefing-meta">'
        f'<span class="v2-chip sev-{sev_label.lower()}">{_esc(kind_label)}</span>'
        f'<span class="v2-chip">{_esc(sev_label)}</span>'
        f'<span class="v2-now-age">{_esc(age)}</span>'
        f'<span>{_esc(pname)}</span>'
        + (f'<span class="v2-mono">{_esc(mission_id)}</span>'
           if mission_id else "")
        + '</div>'
        f'<h3 class="v2-briefing-title">{_esc(title)}</h3>'
        f'<p class="v2-briefing-id v2-mono">{_esc(item_id)}</p>')
    situation = (
        '<section class="v2-briefing-section" data-v2-situation>'
        '<h3>Situação</h3>'
        f'<p class="v2-briefing-summary">{_esc(summary)}</p>'
        f'<div class="v2-briefing-links">{"".join(links)}</div>'
        '</section>')
    actions = _briefing_actions_html(item, read_only_reason)
    return (
        f'<div class="v2-briefing-content" data-v2-item-id="{_esc(item_id)}" '
        f'data-v2-item-kind="{_esc(kind)}" data-v2-project="{_esc(pid)}" '
        f'data-v2-severity="{_esc(severity)}" '
        f'data-v2-allowed="{"true" if allowed else "false"}">'
        f'{header}{situation}{actions}</div>')


def _call_card_html(item: dict, projects_map: dict[str, str],
                    projects: list[dict], extra: bool = False) -> str:
    item_id = str(item.get("stable_id") or item.get("id") or "")
    kind = str(item.get("kind") or "config_alert")
    kind_label = str(item.get("kind_label") or kind)
    severity = str(item.get("severity") or "warn").lower()
    sev_cls = "danger" if severity == "danger" else "warn"
    pid = str(item.get("project_id") or "")
    pname = projects_map.get(pid, pid or "Global")
    mission_id = str(item.get("mission_id") or "")
    title = str(item.get("title") or item_id)
    summary = str(item.get("summary") or "")
    age = _age_text(item.get("age_seconds"))
    caps = next((p.get("capabilities") or {} for p in (projects or [])
                 if isinstance(p, dict) and str(p.get("id")) == pid), {})
    ro = " <span class=\"v2-chip\">somente leitura</span>" if not caps.get(
        "actions") else ""
    href = "/chamados#" + urllib.parse.quote(item_id, safe="")
    extra_attr = ' hidden data-v2-extra="true"' if extra else ""
    return (
        f'<li class="v2-call-card severity-{sev_cls}" id="{_esc(item_id)}" '
        f'data-v2-call-id="{_esc(item_id)}" data-v2-kind="{_esc(kind)}" '
        f'data-v2-project="{_esc(pid)}" data-v2-severity="{_esc(severity)}" '
        f'data-v2-age="{_esc(age)}"{extra_attr}>'
        '<div class="v2-call-head">'
        f'<span class="v2-chip sev-{sev_cls}">{_esc(kind_label)}</span>'
        f'{ro}<span class="v2-now-age">{_esc(age)}</span></div>'
        f'<h3 class="v2-call-title">{_esc(title)}</h3>'
        f'<p class="v2-call-summary" title="{_esc(summary)}">'
        f'{_esc(summary)}</p>'
        f'<p class="v2-call-meta">{_esc(pname)}'
        + (f' · <span class="v2-mono">{_esc(mission_id)}</span>'
           if mission_id else "")
        + '</p>'
        f'<a class="v2-btn v2-btn-primary v2-call-cta" href="{_esc(href)}" '
        f'data-v2-open-briefing="{_esc(item_id)}">Atender</a>'
        f'<template data-v2-briefing-for="{_esc(item_id)}">'
        f'{_briefing_html(item, projects_map, projects)}</template>'
        '</li>')


def _info_card_html(item: dict, projects_map: dict[str, str],
                    projects: list[dict], extra: bool = False) -> str:
    item_id = str(item.get("stable_id") or item.get("id") or "")
    pid = str(item.get("project_id") or "")
    pname = projects_map.get(pid, pid or "Global")
    title = str(item.get("title") or item_id)
    summary = str(item.get("summary") or "")
    extra_attr = ' hidden data-v2-extra="true"' if extra else ""
    href = "/chamados#" + urllib.parse.quote(item_id, safe="")
    return (
        f'<li class="v2-call-card severity-info" id="{_esc(item_id)}" '
        f'data-v2-call-id="{_esc(item_id)}" '
        f'data-v2-kind="{_esc(item.get("kind") or "config_alert")}" '
        f'data-v2-project="{_esc(pid)}" data-v2-severity="info"{extra_attr}>'
        '<div class="v2-call-head">'
        '<span class="v2-chip is-calm">Aviso informativo</span>'
        f'<span class="v2-now-age">{_esc(_age_text(item.get("age_seconds")))}'
        '</span></div>'
        f'<h3 class="v2-call-title">{_esc(title)}</h3>'
        f'<p class="v2-call-summary">{_esc(summary)}</p>'
        f'<p class="v2-call-meta">{_esc(pname)}</p>'
        f'<button type="button" class="v2-btn v2-btn-secondary" '
        f'data-v2-open-briefing="{_esc(item_id)}" '
        f'data-v2-href="{_esc(href)}">Ver aviso</button>'
        f'<template data-v2-briefing-for="{_esc(item_id)}">'
        f'{_briefing_html(item, projects_map, projects, info=True)}'
        '</template>'
        '</li>')


def _section_html(key: str, title: str, items: list[dict],
                  projects_map: dict[str, str], projects: list[dict],
                  *, info: bool = False) -> str:
    limit = _CALLODS_LIMIT
    shown = items[:limit]
    extra = items[limit:]
    renderer = _info_card_html if info else _call_card_html
    cards = "".join(renderer(item, projects_map, projects, extra=False)
                    for item in shown)
    cards += "".join(renderer(item, projects_map, projects, extra=True)
                     for item in extra)
    more = ""
    if extra:
        more = (f'<button type="button" class="v2-btn v2-btn-secondary '
                f'data-v2-show-more="{key}" '
                f'data-v2-remaining="{len(extra)}" '
                f'aria-expanded="false">Ver mais ({len(extra)})</button>')
    empty = ""
    if not items:
        empty = ('<p class="v2-empty" data-v2-section-empty>'
                 + ("Nenhum aviso informativo." if info else
                    "Nenhum chamado nesta seção.") + '</p>')
    body = (
        f'<ul class="v2-call-list" data-v2-list="{key}">'
        f'{cards}</ul>{more}{empty}')
    if info:
        return (
            f'<details class="v2-avisos" data-v2-section="avisos">'
            f'<summary class="v2-avisos-summary">'
            f'<span>{_esc(title)}</span>'
            f'<span class="v2-chip is-calm" data-v2-section-count="{key}">'
            f'{len(items)}</span></summary>'
            f'<div class="v2-avisos-body">{body}</div>'
            '</details>')
    return (
        f'<section class="v2-call-section severity-{key}" '
        f'data-v2-section="{key}" aria-labelledby="v2-section-{key}">'
        '<div class="v2-section-head">'
        f'<h2 id="v2-section-{key}">{_esc(title)}</h2>'
        f'<span class="v2-chip {"sev-danger" if key == "agora" else "sev-warn"}" '
        f'data-v2-section-count="{key}">{len(items)}</span></div>'
        f'{body}</section>')


def render_chamados(ctx: dict | None = None) -> str:
    """Lista global de Chamados + Briefing (F2), somente leitura até POST."""
    ctx = ctx if isinstance(ctx, dict) else {}
    registry = ctx.get("registry") if isinstance(
        ctx.get("registry"), dict) else {}
    projects = registry.get("projects") if isinstance(
        registry.get("projects"), list) else []
    canonical = ctx.get("canonical") if isinstance(
        ctx.get("canonical"), dict) else canonical_chamados([], [])
    info_items = [item for item in (ctx.get("info_items") or [])
                  if isinstance(item, dict)]
    filter_project = str(ctx.get("filter_project") or "")
    generated_at = str(ctx.get("generated_at") or "")
    version = asset_version()
    projects_map = _project_name_map(projects)
    try:
        canonical_count = max(0, int(canonical.get("attention_count")
                                     or canonical.get("count") or 0))
    except (TypeError, ValueError):
        canonical_count = 0
    try:
        info_count = max(0, int(canonical.get("info_count") or 0))
    except (TypeError, ValueError):
        info_count = 0
    sections = _classify_chamados(
        canonical.get("items") or [], info_items, filter_project)
    total_filtered = (len(sections["agora"]) + len(sections["aguardando"]))
    options = ['<option value=""'
               + ("" if filter_project else " selected")
               + '>Todas as bases</option>']
    for item in projects:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        pid = str(item["id"])
        selected = " selected" if pid == filter_project else ""
        label = f"{item.get('monogram') or ''} · {item.get('name') or pid}".strip(" ·")
        options.append(
            f'<option value="{_esc(pid)}"{selected}>{_esc(label)}</option>')
    kinds = []
    for item in list(canonical.get("items") or []) + info_items:
        if isinstance(item, dict):
            kind = str(item.get("kind") or "config_alert")
            if kind not in kinds:
                kinds.append(kind)
    kind_filters = (
        '<button type="button" class="v2-filter-chip is-active" '
        'data-v2-kind-filter="" aria-pressed="true">Todos</button>'
        + "".join(
            f'<button type="button" class="v2-filter-chip" '
            f'data-v2-kind-filter="{_esc(kind)}" aria-pressed="false">'
            f'{_esc(kind.replace("_", " ").title())}</button>'
            for kind in kinds))
    calm = ""
    if canonical_count == 0:
        calm = (
            '<section class="v2-card v2-call-empty" data-v2-calm>'
            '<h2>Nenhum chamado. A central está tranquila.</h2>'
            '<p>Sem atenção real em todas as bases. Avisos informativos '
            'ficam recolhidos abaixo e nunca entram no badge.</p>'
            '</section>')
    list_html = (
        calm
        + _section_html("agora", "Agora", sections["agora"],
                        projects_map, projects)
        + _section_html("aguardando", "Aguardando", sections["aguardando"],
                        projects_map, projects)
        + _section_html("avisos", "Avisos informativos", sections["avisos"],
                        projects_map, projects, info=True))
    status_html = (
        f'<a class="v2-hud-badge {"has-attention" if canonical_count else "is-calm"}" '
        'href="/chamados" data-v2-chamados data-v2-route="/chamados" '
        f'data-v2-canonical-count="{canonical_count}" '
        f'data-v2-attention-count="{canonical_count}" '
        f'data-v2-info-count="{info_count}" role="status" '
        f'aria-label="Chamados: {canonical_count} de atenção real" '
        'title="Chamados: atenção real (sem info)">'
        '<span class="v2-ico" aria-hidden="true">🔔</span>'
        '<span class="v2-hud-badge-label">Chamados</span>'
        f'<strong class="v2-badge-num">{canonical_count}</strong></a>'
        '<span class="v2-pill v2-pill-subtle" data-v2-scope>'
        'Todas as bases</span>'
        + (f'<span class="v2-hud-info" data-v2-info-note>'
           f'Avisos informativos: {info_count} (não contam como atenção)'
           '</span>' if info_count else ""))
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#070b10">
<title>Chamados — Better Talker</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/static/v2/v2.css?v={version}">
</head><body class="v2-body" data-page="chamados" data-v2-phase="F2" data-v2-version="{version}" data-project="{_esc(filter_project)}" data-v2-refresh-ms="8000" data-v2-live-ms="1000">
<a class="v2-skip" href="#v2-main">Pular para o conteúdo</a>
<div class="v2-shell" data-v2-shell data-v2-paused="false">
<header class="v2-hud" data-v2-region="hud">
 <div class="v2-hud-base">
  <form class="v2-base-form" method="get" action="/chamados">
   <label class="v2-base-label" for="v2-base-select">Base</label>
   <select class="v2-base-select" id="v2-base-select" name="project" data-v2-base-select aria-label="Filtrar por base">{"".join(options)}</select>
   <noscript><button class="v2-btn" type="submit">Abrir</button></noscript>
  </form>
 </div>
 <div class="v2-hud-status" data-v2-fragment="hud-status">{status_html}</div>
 <span class="v2-conn" id="v2-conn" data-v2-conn data-state="online" role="status" aria-live="polite"><span class="v2-conn-dot" aria-hidden="true"></span><span data-v2-conn-label>Ao vivo</span><span class="v2-conn-sep" aria-hidden="true"> · </span><span data-v2-last-updated data-datetime="{_esc(generated_at)}">atualizado {_esc(_fmt_local(generated_at))}</span></span>
</header>
{_rail_html(filter_project, canonical_count, active="chamados")}
<main id="v2-main" class="v2-main" tabindex="-1" data-v2-generated="{_esc(generated_at)}">
 <header class="v2-page-head">
  <p class="v2-eyebrow">Chamados · todas as bases</p>
  <h1>Chamados</h1>
  <p class="v2-sub">Atenção real de todas as bases, deduplicada. Avisos informativos não contam no badge.</p>
 </header>
 <div class="v2-filters" data-v2-filters>
  <div class="v2-filter-row" role="group" aria-label="Filtrar por tipo">{kind_filters}</div>
  <p class="v2-filter-summary" data-v2-filter-summary>{total_filtered} chamado(s) de atenção · {len(sections["avisos"])} aviso(s)</p>
 </div>
 <div class="v2-fragment" data-v2-fragment="chamados-list">{list_html}</div>
 <div id="v2-announcer" class="v2-sr-only" role="status" aria-live="polite" aria-atomic="true" data-v2-announcer></div>
</main>
<div class="v2-panel-backdrop" data-v2-briefing-backdrop hidden></div>
<section id="v2-briefing" class="v2-briefing" role="dialog" aria-modal="true" aria-labelledby="v2-briefing-title" data-v2-briefing-dialog hidden>
 <div class="v2-briefing-head">
  <div><p class="v2-briefing-kicker" data-v2-briefing-kicker>Briefing</p>
   <h2 id="v2-briefing-title" data-v2-briefing-title>Chamado</h2></div>
  <button type="button" class="v2-panel-close" data-v2-briefing-close aria-label="Fechar briefing">✕</button>
 </div>
 <div class="v2-briefing-body" data-v2-briefing-body tabindex="-1"></div>
</section>
<div id="v2-toast" class="v2-toast" data-v2-toast role="status" aria-live="polite" hidden></div>
{_bottom_nav_html(filter_project, canonical_count, active="chamados")}
{_v2_fab_html(filter_project)}
<script src="/static/v2/v2.js?v={version}" defer></script>
</body></html>"""

# ---------------------------------------------------------------------------
# F3 — Missões por base (somente endpoints/GET/POST existentes).
# ---------------------------------------------------------------------------
_MISSION_ACTIVE_STATES = (
    "DISPATCHING", "RUNNING", "UNKNOWN", "RESULT_NOT_OBSERVED")
_MISSION_DONE_STATES = ("COMPLETED", "DISCARDED")
_MISSION_LIMITED_STATES = ("MODEL_LIMITED", "BLOCKED_LIMIT")
_MISSION_DISCARDABLE_STATES = (
    "MODEL_LIMITED", "BLOCKED_LIMIT", "BLOCKED", "FAILED")
_PHASE_ORDER = (
    ("diagnostico", "Diagnóstico"),
    ("implementacao", "Implementação"),
    ("revisao", "Revisão"),
    ("correcao", "Correção"),
    ("publicacao", "Publicação"),
)
_PHASE_LABELS = dict(_PHASE_ORDER)
_MISSIONS_DONE_LIMIT = 30


def _mission_age_text(mission: dict) -> str:
    if mission.get("age_seconds") is not None:
        return _age_text(mission["age_seconds"])
    raw = (mission.get("when") or mission.get("finished_at")
           or mission.get("dispatched_at") or mission.get("updated_at") or "")
    if not raw:
        return "—"
    try:
        import datetime as _dt
        text = str(raw).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = _dt.datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return _age_text(int(max(0, (
            _dt.datetime.now(_dt.timezone.utc) - dt).total_seconds())))
    except Exception:
        return "—"


def _norm_phase(value) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    return raw.replace(" ", "_").replace("-", "_")


def _mission_phase(mission: dict) -> str:
    coord = mission.get("coordinator") if isinstance(
        mission.get("coordinator"), dict) else {}
    for raw in (coord.get("stage"), mission.get("task_type")):
        key = _norm_phase(raw)
        if key in _PHASE_LABELS:
            return key
    return ""


def _mission_stage_label(mission: dict) -> str:
    coord = mission.get("coordinator") if isinstance(
        mission.get("coordinator"), dict) else {}
    key = _mission_phase(mission)
    if key:
        return _PHASE_LABELS[key]
    raw = coord.get("stage") or mission.get("task_type") or ""
    return str(raw)


def _mission_seat(mission: dict) -> str:
    worktree = str(mission.get("worktree") or "")
    if not worktree:
        return ""
    path = pathlib.Path(worktree)
    name = path.name
    if name.startswith("worker-") and path.parent.name == "worktrees":
        return name
    return name if name.startswith("worker-") else ""


def _observed_stages(mission: dict, seats: list[dict] | None) -> list[tuple[str, str]]:
    """Fases realmente observadas (coordinator.stage/task_type + timeline)."""
    keys: set[str] = set()
    key = _mission_phase(mission)
    if key:
        keys.add(key)
    mid = str(mission.get("mission_id") or "")
    for seat in seats or []:
        if not isinstance(seat, dict):
            continue
        for entry in seat.get("timeline") or []:
            if not isinstance(entry, dict) or str(
                    entry.get("mission_id") or "") != mid:
                continue
            for raw in (entry.get("role"), entry.get("task_type")):
                phase = _norm_phase(raw)
                if phase in _PHASE_LABELS:
                    keys.add(phase)
    return [(k, label) for k, label in _PHASE_ORDER if k in keys]


def _local_day(value) -> str:
    if not value:
        return "—"
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo
        raw = str(value).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = _dt.datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y")
    except Exception:
        return str(value)[:10]


def _attention_mission_map(canonical_items: list[dict],
                           project_id: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for item in canonical_items or []:
        if not isinstance(item, dict):
            continue
        item_pid = str(item.get("project_id") or "")
        if project_id and item_pid and item_pid != project_id:
            continue
        target = item.get("target") if isinstance(item.get("target"), dict) else {}
        mid = str(item.get("mission_id") or target.get("mission_id") or "")
        if mid and mid not in out:
            out[mid] = str(item.get("stable_id") or item.get("id") or "")
    return out


def _mission_state_label(state) -> str:
    raw = str(state or "—")
    return _MISSION_STATE_LABELS.get(raw, raw.replace("_", " ").title())


def _mission_state_chip(state) -> str:
    raw = str(state or "")
    if raw in ("RUNNING", "DISPATCHING", "UNKNOWN", "RESULT_NOT_OBSERVED"):
        cls, icon = "is-working", "⌨"
    elif raw in _MISSION_LIMITED_STATES:
        cls, icon = "is-limited", "Zzz"
    elif raw in ("FAILED", "BLOCKED", "CLOSED_UNKNOWN"):
        cls, icon = "is-warn", "⚠"
    elif raw in _MISSION_DONE_STATES:
        cls, icon = "is-done", "✓"
    elif raw == "QUEUED":
        cls, icon = "is-queued", "⏳"
    else:
        cls, icon = "is-idle", "•"
    return (f'<span class="v2-state-chip {cls}">'
            f'<span aria-hidden="true">{_esc(icon)}</span> '
            f'{_esc(_mission_state_label(raw))}</span>')


def _mission_search_match(mission: dict, query: str) -> bool:
    if not query:
        return True
    q = query.strip().lower()
    haystacks = [str(mission.get("mission_id") or ""),
                 str(mission.get("item_id") or "")]
    coord = mission.get("coordinator") if isinstance(
        mission.get("coordinator"), dict) else {}
    haystacks.append(str(coord.get("item_id") or ""))
    return any(q in value.lower() for value in haystacks)


def _classify_missoes(ctx: dict) -> dict:
    snapshot = ctx.get("snapshot") if isinstance(
        ctx.get("snapshot"), dict) else None
    scene = ctx.get("scene") if isinstance(ctx.get("scene"), dict) else {}
    query = str(ctx.get("query") or "").strip()
    canonical = ctx.get("canonical") if isinstance(
        ctx.get("canonical"), dict) else canonical_chamados([], [])
    project = ctx.get("project") if isinstance(ctx.get("project"), dict) else {}
    attention_map = _attention_mission_map(
        canonical.get("items") or [], str(project.get("id") or ""))
    seats = [s for s in (scene.get("seats") or []) if isinstance(s, dict)]
    missions = [m for m in ((snapshot or {}).get("missions") or [])
                if isinstance(m, dict)]
    queue_entries = [q for q in ((snapshot or {}).get("queue") or [])
                     if isinstance(q, dict)]
    pending_queue = [q for q in ((snapshot or {}).get("pending_queue") or [])
                     if isinstance(q, dict)]
    if not pending_queue and not queue_entries:
        for row in ((scene.get("tasks_today") or {}).get("queued") or []):
            if isinstance(row, dict):
                pending_queue.append({"data": row})
    results_by_mission: dict[str, dict] = {}
    for result in ((snapshot or {}).get("results") or []):
        if isinstance(result, dict):
            mid = str(result.get("mission_id") or "")
            if mid and mid not in results_by_mission:
                results_by_mission[mid] = result

    groups: dict[str, list[dict]] = {
        "em_curso": [], "na_fila": [], "atencao": [], "concluidas": [],
    }
    for mission in missions:
        mid = str(mission.get("mission_id") or "")
        if not _mission_search_match(mission, query):
            continue
        state = str(mission.get("state") or "")
        row = {
            "kind": "mission", "mission": mission,
            "mission_id": mid, "state": state,
            "attention_id": attention_map.get(mid, ""),
            "phases": _observed_stages(mission, seats),
            "result": results_by_mission.get(mid),
            "seat": _mission_seat(mission),
        }
        if state in _MISSION_ACTIVE_STATES:
            groups["em_curso"].append(row)
        if state in _MISSION_LIMITED_STATES or mid in attention_map \
                or state in ("BLOCKED", "FAILED"):
            groups["atencao"].append(row)
        if state in _MISSION_DONE_STATES:
            groups["concluidas"].append(row)
    for position, entry in enumerate(pending_queue, start=1):
        data = entry.get("data") if isinstance(entry.get("data"), dict) else entry
        mission = dict(data) if isinstance(data, dict) else {}
        if not mission.get("state"):
            mission["state"] = "QUEUED"
        mid = str(mission.get("mission_id") or "")
        if not mid or not _mission_search_match(mission, query):
            continue
        groups["na_fila"].append({
            "kind": "queued", "mission": mission, "mission_id": mid,
            "state": "QUEUED", "position": position,
            "attention_id": attention_map.get(mid, ""),
            "phases": [], "result": results_by_mission.get(mid),
            "seat": _mission_seat(mission),
        })
    groups["em_curso"].sort(key=lambda r: str(
        r["mission"].get("when") or ""), reverse=True)
    groups["atencao"].sort(key=lambda r: str(
        r["mission"].get("when") or ""), reverse=True)
    groups["concluidas"].sort(key=lambda r: str(
        r["mission"].get("when") or ""), reverse=True)
    total_concluidas = len(groups["concluidas"])
    capped = not bool(ctx.get("all")) and total_concluidas > _MISSIONS_DONE_LIMIT
    if capped:
        groups["concluidas"] = groups["concluidas"][:_MISSIONS_DONE_LIMIT]
    return {"groups": groups, "attention_map": attention_map,
            "results_by_mission": results_by_mission, "query": query,
            "total_concluidas": total_concluidas, "capped": capped}


def _mission_card_html(row: dict, *, group: str, project_id: str,
                       allowed: bool) -> str:
    mission = row["mission"]
    mid = str(row["mission_id"] or "")
    state = str(row["state"] or "")
    seat = str(row["seat"] or "")
    agent = str(mission.get("agent") or "")
    attempt = mission.get("attempt")
    model_text = _seat_model_text(mission.get("model"))
    stage_label = _mission_stage_label(mission)
    role_label = str(mission.get("role_label") or "")
    when = str(mission.get("when")
               or mission.get("finished_at")
               or mission.get("dispatched_at")
               or "")
    age = _mission_age_text(mission)
    reason = str(mission.get("block_reason") or "")
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    attention_id = str(row.get("attention_id") or "")
    phases = row.get("phases") or []
    meta_bits = []
    if seat:
        meta_bits.append(f'<span class="v2-mono">{_esc(seat)}</span>')
    if agent:
        meta_bits.append(f'agente {_esc(agent)}')
    if attempt not in (None, ""):
        meta_bits.append(f'tentativa {_esc(attempt)}')
    if group == "na_fila":
        meta_bits.insert(0, f'<strong>#{int(row.get("position") or 1)}</strong> na fila')
    trail_html = ""
    if phases:
        items = "".join(
            f'<li class="v2-phase-step" data-v2-phase="{_esc(key)}">'
            f'<span aria-hidden="true">✓</span> {_esc(label)}</li>'
            for key, label in phases)
        trail_html = (f'<ol class="v2-phase-trail" '
                      f'data-v2-phases="{",".join(k for k, _ in phases)}">'
                      f'{items}</ol>')
    reason_html = ""
    if reason:
        preview = reason if len(reason) <= 110 else reason[:110].rstrip() + "…"
        reason_html = (
            '<div class="v2-mission-reason">'
            f'<p class="v2-mission-reason-preview">{_esc(preview)}</p>'
            '<details><summary>ver completo</summary>'
            f'<p>{_esc(reason)}</p></details></div>')
    verdict_html = ""
    if result:
        verdict = str(result.get("verdict_line") or "")
        file_name = str(result.get("file") or "")
        if verdict or file_name:
            href = ("/api/result?project=" + urllib.parse.quote(project_id)
                    + "&file=" + urllib.parse.quote(file_name)) if file_name else ""
            label = verdict.split("—")[-1].strip() if "—" in verdict else verdict
            verdict_html = (
                '<p class="v2-mission-verdict">'
                + (f'<a href="{_esc(href)}" target="_blank" rel="noopener">'
                   f'{_esc(label or file_name)}</a>' if href else
                   _esc(label)) + '</p>')
    attention_html = ""
    if attention_id:
        attention_html = (
            f'<a class="v2-btn v2-btn-secondary" '
            f'href="/chamados#{urllib.parse.quote(attention_id, safe="")}" '
            'data-v2-mission-chamado>Ver chamado</a>')
    readonly_note = "" if allowed else '<span class="v2-chip">somente leitura</span>'
    return (
        f'<article class="v2-mission-card" data-v2-mission-id="{_esc(mid)}" '
        f'data-v2-group="{group}" data-v2-state="{_esc(state)}" '
        f'data-v2-attention-id="{_esc(attention_id)}">'
        '<div class="v2-mission-card-head">'
        f'<span class="v2-mono">{_esc(mid)}</span>'
        f'{_mission_state_chip(state)}{readonly_note}'
        f'<span class="v2-now-age">{_esc(age)}</span></div>'
        f'<h3 class="v2-mission-stage">{_esc(stage_label or role_label or "Estágio não observado")}</h3>'
        + (f'<p class="v2-mission-meta">{" · ".join(meta_bits)}</p>'
           if meta_bits else "")
        + (f'<p class="v2-mission-model v2-mono">{_esc(model_text)}</p>'
           if model_text else "")
        + f'<time class="v2-mission-when" datetime="{_esc(when)}">{_esc(_fmt_local(when))}</time>'
        f'{trail_html}{reason_html}{verdict_html}'
        '<div class="v2-mission-card-foot">'
        f'{attention_html}'
        f'<button type="button" class="v2-btn v2-btn-secondary" '
        f'data-v2-open-mission="{_esc(mid)}">Abrir ficha</button>'
        '</div></article>')


def _mission_sheet_html(row: dict, *, project_id: str,
                        allowed: bool, read_only_reason: str) -> str:
    mission = row["mission"]
    mid = str(row["mission_id"] or "")
    state = str(row["state"] or "")
    seat = str(row["seat"] or "")
    when = str(mission.get("when") or mission.get("finished_at")
               or mission.get("dispatched_at") or "")
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    result_file = str(mission.get("result_file") or result.get("file") or "")
    attention_id = str(row.get("attention_id") or "")
    caption = _mission_stage_label(mission) or str(
        mission.get("role_label") or "Sem estágio observado")
    fields = [
        ("Base", _esc(project_id)),
        ("Estado", _mission_state_chip(state)),
        ("Papel / estágio real", _esc(caption)),
        ("Unidade / agente", _esc(
            " · ".join(part for part in (seat, str(mission.get("agent") or ""))
                       if part) or "—")),
        ("Modelo", _esc(_seat_model_text(mission.get("model")) or "—")),
        ("Tentativa", _esc(str(mission.get("attempt") if
                               mission.get("attempt") is not None else "—"))),
        ("Quando", f'<time datetime="{_esc(when)}">'
                   f'{_esc(_fmt_local(when))}</time>'),
        ("Motivo de bloqueio", _esc(
            str(mission.get("block_reason") or "—"))),
    ]
    if result:
        fields.append(("Veredito", _esc(
            str(result.get("verdict_line") or result.get("file") or "—"))))
    fields_html = "".join(
        f'<div class="v2-field" data-v2-mission-field="{_esc(key)}">'
        f'<span class="v2-field-label">{_esc(key)}</span>'
        f'<span class="v2-field-value">{value}</span></div>'
        for key, value in fields)
    phases = row.get("phases") or []
    phases_html = ""
    if phases:
        phases_html = (
            '<div class="v2-field" data-v2-mission-phases>'
            '<span class="v2-field-label">Fases observadas</span>'
            '<ol class="v2-phase-trail">'
            + "".join(f'<li class="v2-phase-step" data-v2-phase="{_esc(k)}">'
                      f'<span aria-hidden="true">✓</span> {_esc(lbl)}</li>'
                      for k, lbl in phases)
            + '</ol></div>')
    links = []
    links.append(
        '<button type="button" class="v2-btn v2-btn-secondary" '
        f'data-v2-mission-session-open="{_esc(mid)}" '
        'aria-expanded="false">Sessão ao vivo</button>')
    if seat:
        links.append(
            '<button type="button" class="v2-btn v2-btn-secondary" '
            f'data-v2-mission-dossier-open="{_esc(seat)}" '
            'aria-expanded="false">Ficha / Dossiê</button>')
    else:
        links.append('<span class="v2-reason">Sem assento associado ao '
                     'dossiê.</span>')
    if result_file:
        href = ("/api/result?project=" + urllib.parse.quote(project_id)
                + "&file=" + urllib.parse.quote(result_file))
        links.append(f'<a class="v2-btn v2-btn-secondary" href="{_esc(href)}" '
                     'target="_blank" rel="noopener">Ver resultado</a>')
    if attention_id:
        links.append(
            f'<a class="v2-btn v2-btn-secondary" '
            f'href="/chamados#{urllib.parse.quote(attention_id, safe="")}" '
            'data-v2-mission-chamado>Ver chamado</a>')
    forms_html = ""
    if not allowed:
        forms_html = (
            f'<p class="v2-readonly-reason" data-v2-readonly-reason>'
            f'{_esc(read_only_reason)}</p>')
    else:
        if state in _MISSION_LIMITED_STATES or state in (
                "RUNNING", "DISPATCHING", "BLOCKED", "BLOCKED_LIMIT"):
            # Retomar só faz sentido para estado limitado ou chamado limitado.
            pass
        attention_kind = ""
        if attention_id:
            for item in (row.get("canonical_items") or []):
                if str(item.get("stable_id") or item.get("id")) == attention_id:
                    attention_kind = str(item.get("kind") or "")
        if state in _MISSION_LIMITED_STATES or attention_kind == "model_limited":
            attempt = str(mission.get("attempt") if
                          mission.get("attempt") is not None else "?")
            effects = (
                f"Retomar a missão {mid} via /resume-mission: o despachante "
                "reconcilia a sessão (somente leitura), reaproveita o "
                "checkpoint e renova o teto de tentativas antes de enviar em "
                f"outro modelo (tentativa registrada: {attempt}); escrita "
                "ambígua bloqueia em UNKNOWN sem reenvio.")
            forms_html += (
                '<form class="v2-action-form" method="post" '
                'action="/resume-mission" data-v2-post-url="/resume-mission" '
                f'data-v2-item-id="{_esc(mid)}" data-v2-item-kind="mission" '
                f'data-v2-reconcile-id="{_esc(attention_id or mid)}" '
                f'data-v2-project="{_esc(project_id)}" '
                f'data-v2-effect="{_esc(effects)}" '
                f'data-v2-confirm-text="Confirmar retomada da missão '
                f'{_esc(mid)}? {_esc(effects)}">'
                f'<input type="hidden" name="project" value="{_esc(project_id)}">'
                f'<input type="hidden" name="mission_id" value="{_esc(mid)}">'
                '<button type="submit" class="v2-btn v2-btn-primary" '
                'data-v2-action-label="Retomar missão limitada" '
                'data-v2-endpoint="/resume-mission">'
                'Retomar missão limitada</button></form>')
        if state in _MISSION_DISCARDABLE_STATES:
            effects = (f"Descartar a missão {mid} via /discard-mission: "
                       "ela será encerrada sem resultado e não será "
                       "reexecutada; registrada no diário.")
            forms_html += (
                '<form class="v2-action-form" method="post" '
                'action="/discard-mission" data-v2-post-url="/discard-mission" '
                f'data-v2-item-id="{_esc(mid)}" data-v2-item-kind="mission" '
                f'data-v2-reconcile-id="{_esc(attention_id or mid)}" '
                f'data-v2-project="{_esc(project_id)}" '
                f'data-v2-effect="{_esc(effects)}" '
                f'data-v2-confirm-text="CONFIRMAÇÃO FORTE: {_esc(effects)}">'
                f'<input type="hidden" name="project" value="{_esc(project_id)}">'
                f'<input type="hidden" name="mission_id" value="{_esc(mid)}">'
                '<label class="v2-field"><span class="v2-field-label">'
                'Motivo (opcional)</span>'
                '<input type="text" name="reason"></label>'
                '<button type="submit" class="v2-btn v2-btn-danger" '
                'data-v2-action-label="Descartar missão" '
                'data-v2-endpoint="/discard-mission">'
                'Descartar missão</button></form>')
        if not forms_html:
            forms_html = ('<p class="v2-empty" data-v2-no-action>'
                          'Nenhuma ação de escrita disponível para esta '
                          'missão neste estado.</p>')
    return (
        f'<div class="v2-mission-sheet-content" data-v2-mission-id="{_esc(mid)}" '
        f'data-v2-state="{_esc(state)}" data-v2-project="{_esc(project_id)}" '
        f'data-v2-allowed="{"true" if allowed else "false"}">'
        '<div class="v2-briefing-meta">'
        f'<span class="v2-mono">{_esc(mid)}</span>{_mission_state_chip(state)}'
        '</div>'
        f'<h3 class="v2-briefing-title">{_esc(caption)}</h3>'
        f'<section class="v2-briefing-section" data-v2-mission-fields>'
        f'{fields_html}{phases_html}</section>'
        '<section class="v2-briefing-section" data-v2-mission-links>'
        '<h3>Sessão, dossiê e resultado</h3>'
        f'<div class="v2-action-list">{"".join(links)}</div>'
        '<section class="v2-mission-live" data-v2-mission-live hidden '
        'aria-label="Sessão ao vivo"></section>'
        '<section class="v2-mission-dossier" data-v2-mission-dossier hidden '
        'aria-label="Dossiê da unidade"></section>'
        '</section>'
        '<section class="v2-briefing-section" data-v2-mission-actions>'
        f'<h3>Ações</h3><div class="v2-action-list">{forms_html}</div>'
        '</section></div>')


# -*- coding: utf-8 -*-
# F4 Arquivo helpers/render (inserted into coord_panel_v2.py)

_ARQUIVO_PERIODS = {
    "today": "Hoje",
    "7days": "7 dias",
    "all": "Tudo",
}

_ARQUIVO_KINDS = {
    "dispatch": "Despacho",
    "verdict": "Veredito",
    "proposal": "Proposta",
    "approval": "Aprovação/auditoria",
    "state": "Estado",
    "error": "Erro",
    "result": "Resultado",
}

_ARQUIVO_KIND_ICONS = {
    "dispatch": "🚀",
    "verdict": "⚖️",
    "proposal": "📋",
    "approval": "✅",
    "state": "🔄",
    "error": "⚠️",
    "result": "📄",
    "other": "•",
}


def _arquivo_kind_bucket(event: dict) -> str:
    kind = str((event or {}).get("kind") or "")
    state = str((event or {}).get("state") or "")
    verdict = str((event or {}).get("verdict") or "")
    if kind == "mission_dispatched":
        return "dispatch"
    if kind == "proposal":
        return "proposal"
    if kind.startswith("audit_"):
        action = kind[len("audit_"):]
        if action in ("approve", "approved", "merge", "merged", "forward"):
            return "approval"
        return "approval"
    if verdict:
        return "verdict"
    if state in ("FAILED", "BLOCKED", "BLOCKED_LIMIT", "CLOSED_UNKNOWN",
                 "UNKNOWN", "RESULT_NOT_OBSERVED"):
        return "error"
    if state in ("COMPLETED", "DISCARDED"):
        return "result"
    if state:
        return "state"
    return "other"


def _arquivo_kind_label(bucket: str, event: dict) -> str:
    if bucket in _ARQUIVO_KINDS:
        return _ARQUIVO_KINDS[bucket]
    return str((event or {}).get("kind_label") or "Evento")


def _arquivo_when_text(raw: str) -> str:
    raw = str(raw or "").strip()
    if not raw:
        return "—"
    return _fmt_local(raw)


def _arquivo_day_key(raw: str) -> str:
    raw = str(raw or "").strip()
    if not raw:
        return ""
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo
        text = raw
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = _dt.datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        local = dt.astimezone(ZoneInfo("America/Sao_Paulo"))
        return local.strftime("%Y-%m-%d")
    except Exception:
        return ""


def _arquivo_day_label(day_key: str) -> str:
    if not day_key:
        return "Sem data"
    try:
        import datetime as _dt
        dt = _dt.date.fromisoformat(day_key)
        return dt.strftime("%d/%m/%Y")
    except Exception:
        return day_key


def _arquivo_event_ts(raw: str) -> float:
    raw = str(raw or "").strip()
    if not raw:
        return float("-inf")
    try:
        import datetime as _dt
        text = raw
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = _dt.datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.timestamp()
    except Exception:
        return float("-inf")


def _arquivo_period_ok(raw_when: str, period: str, now_ts: float) -> bool:
    period = str(period or "all")
    if period not in ("today", "7days"):
        return True
    ts = _arquivo_event_ts(raw_when)
    if ts == float("-inf"):
        return False
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo
        now = _dt.datetime.fromtimestamp(now_ts, tz=_dt.timezone.utc).astimezone(
            ZoneInfo("America/Sao_Paulo"))
        text = str(raw_when).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = _dt.datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        local = dt.astimezone(ZoneInfo("America/Sao_Paulo"))
    except Exception:
        return False
    if period == "today":
        return local.date() == now.date()
    if period == "7days":
        return (now.date() - local.date()).days <= 7 and local.date() <= now.date()
    return True


def _arquivo_collect_events(registry: dict, *, project_id: str = "") -> tuple[list[dict], list[dict]]:
    """Retorna (events, read_errors). Cada evento ganha project_id/name/monogram."""
    import coord_panel as cp
    events = []
    errors = []
    projects = list((registry or {}).get("projects") or [])
    for project in projects:
        if not isinstance(project, dict):
            continue
        pid = str(project.get("id") or "")
        if project_id and pid != project_id:
            continue
        state_dir = project.get("state_dir")
        caps = project.get("capabilities") or {}
        if not caps.get("automation") or not state_dir:
            continue
        p = Path(str(state_dir))
        if not p.is_dir():
            errors.append({"project_id": pid, "name": project.get("name") or pid,
                           "error": "diretório de estado indisponível"})
            continue
        try:
            payload = cp._timeline_events(p, project_id=pid, limit=9999)
        except Exception as exc:
            errors.append({"project_id": pid, "name": project.get("name") or pid,
                           "error": str(exc)})
            continue
        if not isinstance(payload, dict) or not payload.get("ok", True):
            errors.append({"project_id": pid, "name": project.get("name") or pid,
                           "error": str((payload or {}).get("error") or "timeline indisponível")})
            continue
        for event in (payload.get("events") or []):
            if not isinstance(event, dict):
                continue
            enriched = dict(event)
            enriched["project_id"] = pid
            enriched["project_name"] = str(project.get("name") or pid)
            enriched["project_monogram"] = str(project.get("monogram") or "")
            enriched["project_color"] = str(project.get("color") or "#3b82f6")
            events.append(enriched)
    return events, errors


def _arquivo_collect_deliveries(registry: dict, overview: dict, *,
                                project_id: str = "", limit: int = 9999) -> list[dict]:
    import coord_panel as cp
    items = []
    for entry in (overview or {}).get("entries") or []:
        project = entry.get("project") if isinstance(entry, dict) else None
        if not isinstance(project, dict):
            continue
        pid = str(project.get("id") or "")
        if project_id and pid != project_id:
            continue
        state_dir = project.get("state_dir")
        if state_dir and Path(str(state_dir)).is_dir():
            result_rows = cp._collect_results(Path(str(state_dir)) / "results", limit=limit)
        else:
            snap = entry.get("snapshot") or {}
            result_rows = list((snap.get("results") or []))[:limit]
        for result in result_rows:
            fname = str(result.get("file") or "")
            mission = str(result.get("mission_id") or fname.replace('.md', ''))
            when = str(result.get("when") or result.get("updated_at") or result.get("mtime") or "")
            verdict_line = str(result.get("verdict_line") or "")
            summary = cp._history_summary(verdict_line) or cp._history_summary(fname)
            status = str(result.get("verdict") or "")
            if not status:
                vl = verdict_line.lower()
                if "aprov" in vl:
                    status = "aprovado"
                elif "rejeit" in vl:
                    status = "rejeitado"
                elif "ressalv" in vl:
                    status = "ressalvas"
                else:
                    status = "registrado"
            badge_cls = "ok" if status in ("aprovado",) else ("warn" if status in ("ressalvas", "rejeitado", "falhou") else "info")
            items.append({
                "when": when, "project": project, "project_id": pid,
                "mission": mission, "file": fname, "summary": summary,
                "status": status, "badge_cls": badge_cls,
                "verdict_line": verdict_line,
            })
    items.sort(key=lambda x: str(x.get("when") or ""), reverse=True)
    return items


def _arquivo_filter_events(events: list[dict], *, period: str, kind: str,
                           agent: str, mission: str, q: str,
                           now_ts: float) -> list[dict]:
    kind = str(kind or "")
    agent = str(agent or "").strip().lower()
    mission = str(mission or "").strip().lower()
    q = str(q or "").strip().lower()
    out = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if not _arquivo_period_ok(str(event.get("when") or ""), period, now_ts):
            continue
        bucket = _arquivo_kind_bucket(event)
        if kind and bucket != kind:
            continue
        if agent:
            hay = " ".join(str(event.get(k) or "") for k in ("agent", "role_label", "role")).lower()
            if agent not in hay:
                continue
        if mission:
            if mission not in str(event.get("mission_id") or "").lower():
                continue
        if q:
            hay = " ".join(str(event.get(k) or "") for k in (
                "title", "detail", "mission_id", "project_name", "agent",
                "kind_label", "state_label", "verdict", "source")).lower()
            if q not in hay:
                continue
        out.append(event)
    return out


def _arquivo_filters_html(ctx: dict, agents: list[str], missions: list[str]) -> str:
    project_id = str(ctx.get("project_id") or "")
    period = str(ctx.get("period") or "all")
    kind = str(ctx.get("kind") or "")
    agent = str(ctx.get("agent") or "")
    mission = str(ctx.get("mission") or "")
    q = str(ctx.get("q") or "")
    projects = list(((ctx.get("registry") or {}).get("projects")) or [])

    def _opts(options, current, *, any_label):
        out = [f'<option value=""{" selected" if not current else ""}>{_esc(any_label)}</option>']
        for value, label in options:
            sel = " selected" if str(value) == str(current) else ""
            out.append(f'<option value="{_esc(value)}"{sel}>{_esc(label)}</option>')
        return "".join(out)

    period_opts = _opts(list(_ARQUIVO_PERIODS.items()), period, any_label="Período: Tudo")
    kind_opts = _opts(list(_ARQUIVO_KINDS.items()), kind, any_label="Todos os tipos")
    project_opts = ['<option value=""' + ("" if project_id else " selected") + '>Todas as bases</option>']
    for p in projects:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "")
        name = str(p.get("name") or pid)
        sel = " selected" if pid == project_id else ""
        project_opts.append(f'<option value="{_esc(pid)}"{sel}>{_esc(name)}</option>')
    agent_opts = _opts([(a, a) for a in agents], agent, any_label="Todos os agentes")
    mission_opts = _opts([(m, m) for m in missions], mission, any_label="Todas as missões")

    return (
        '<form class="v2-archive-filters" method="get" action="/arquivo" data-v2-archive-filters>'
        '<label class="v2-filter-field"><span class="v2-filter-label">Período</span>'
        f'<select name="period" class="v2-select">{period_opts}</select></label>'
        '<label class="v2-filter-field"><span class="v2-filter-label">Tipo</span>'
        f'<select name="kind" class="v2-select">{kind_opts}</select></label>'
        '<label class="v2-filter-field"><span class="v2-filter-label">Agente/unidade</span>'
        f'<select name="agent" class="v2-select">{agent_opts}</select></label>'
        '<label class="v2-filter-field"><span class="v2-filter-label">Missão</span>'
        f'<select name="mission" class="v2-select">{mission_opts}</select></label>'
        '<label class="v2-filter-field"><span class="v2-filter-label">Base</span>'
        f'<select name="project" class="v2-select">{"".join(project_opts)}</select></label>'
        '<label class="v2-filter-field v2-filter-field-grow"><span class="v2-filter-label">Busca</span>'
        f'<input type="search" name="q" value="{_esc(q)}" class="v2-input" placeholder="Título, detalhe, missão, agente…" autocomplete="off"></label>'
        '<div class="v2-filter-actions">'
        '<button type="submit" class="v2-btn v2-btn-primary">Filtrar</button>'
        f'<a class="v2-btn v2-btn-secondary" href="/arquivo">Limpar</a>'
        '</div></form>'
    )


def _arquivo_timeline_html(events: list[dict], *, total_before_limit: int,
                           truncated: bool, read_errors: list[dict]) -> str:
    # replay controls (preserve data-* contract)
    rows = []
    for index, event in enumerate(events):
        title = str(event.get("title") or "")
        detail = str(event.get("detail") or "")
        when = str(event.get("when") or "")
        bucket = _arquivo_kind_bucket(event)
        icon = _ARQUIVO_KIND_ICONS.get(bucket, _ARQUIVO_KIND_ICONS["other"])
        kind_label = _arquivo_kind_label(bucket, event)
        mission_id = str(event.get("mission_id") or "")
        project_name = str(event.get("project_name") or "")
        project_id = str(event.get("project_id") or "")
        project_color = str(event.get("project_color") or "#3b82f6")
        when_label = _arquivo_when_text(when)
        detail_short = detail if len(detail) <= 180 else (detail[:177].rstrip() + "…")
        mission_link = (
            f'<a class="v2-archive-link mono" href="/missoes?project={_esc(project_id)}&amp;q={_esc(mission_id)}">{_esc(mission_id)}</a>'
            if mission_id and project_id else
            (f'<span class="mono">{_esc(mission_id)}</span>' if mission_id else '')
        )
        result_name = ""
        # timeline events don't carry file name directly except in detail/source; keep mission link + no invented result link
        rows.append({
            "index": index,
            "day": _arquivo_day_key(when),
            "html": (
                f'<li class="v2-archive-event kind-{_esc(bucket)}" '
                f'data-timeline-event-index="{index}" '
                f'data-event-title="{_esc(title)}" '
                f'data-event-detail="{_esc(detail)}" '
                f'data-event-kind="{_esc(bucket)}" '
                f'data-archive-event="1">'
                '<div class="v2-archive-event-main">'
                f'<span class="v2-archive-icon" aria-hidden="true">{_esc(icon)}</span>'
                '<div class="v2-archive-event-body">'
                '<div class="v2-archive-event-head">'
                f'<span class="v2-badge v2-badge-muted">{_esc(kind_label)}</span>'
                + (f'<span class="v2-project-pill" style="--project-color:{_esc(project_color)}">{_esc(project_name)}</span>' if project_name else '')
                + (f' {mission_link}' if mission_link else '')
                + '</div>'
                f'<p class="v2-archive-title">{_esc(title)}</p>'
                + (f'<p class="v2-archive-detail" title="{_esc(detail)}">{_esc(detail_short)}</p>' if detail_short else '')
                + '</div>'
                f'<time class="v2-archive-time" datetime="{_esc(when)}">{_esc(when_label)}</time>'
                '</div></li>'
            )
        })

    # group by day (events already most-recent-first)
    groups_html = []
    current_day = None
    current_items = []
    def flush_day():
        nonlocal current_day, current_items
        if current_day is None:
            return
        label = _arquivo_day_label(current_day)
        groups_html.append(
            f'<section class="v2-archive-day" data-archive-day="{_esc(current_day)}">'
            f'<h3 class="v2-archive-day-title"><time datetime="{_esc(current_day)}">{_esc(label)}</time>'
            f' <span class="v2-muted">({len(current_items)})</span></h3>'
            f'<ol class="v2-archive-list">{"".join(current_items)}</ol></section>'
        )
        current_items = []
    for row in rows:
        if row["day"] != current_day:
            flush_day()
            current_day = row["day"]
        current_items.append(row["html"])
    flush_day()

    if not rows:
        list_html = (
            '<div class="v2-archive-groups" data-timeline-list '
            'aria-label="Linha do tempo (0 eventos)">'
            '<p class="v2-empty" data-timeline-empty>Nada registrado ainda.</p></div>'
        )
    else:
        list_html = (
            '<div class="v2-archive-groups" data-timeline-list '
            f'aria-label="Linha do tempo ({len(rows)} {"evento" if len(rows) == 1 else "eventos"})">'
            + "".join(groups_html) + '</div>'
        )

    disabled = "" if events else " disabled"
    trunc_html = ""
    if truncated:
        trunc_html = (
            f'<p class="v2-note v2-note-warn" data-timeline-truncated role="status">'
            f'Mostrando os últimos {len(rows)} de {total_before_limit} eventos '
            '(limite de 80; refine os filtros para ver um recorte específico).</p>'
        )
    err_html = ""
    if read_errors:
        names = ", ".join(_esc(str(e.get("name") or e.get("project_id") or "?")) for e in read_errors[:5])
        more = "" if len(read_errors) <= 5 else f" (+{len(read_errors)-5})"
        err_html = (
            '<p class="v2-note v2-note-warn" data-archive-read-error role="status">'
            f'Leitura parcial: não foi possível ler a timeline de {names}{more}. '
            'Os eventos exibidos vêm das bases lidas com sucesso; nada foi inventado.</p>'
        )

    replay = (
        '<div class="v2-timeline-replay timeline-replay" data-timeline-replay '
        f'data-timeline-count="{len(rows)}">'
        '<div class="timeline-replay-controls v2-replay-controls" data-replay-controls '
        'role="group" aria-label="Controles do replay">'
        f'<button type="button" class="v2-btn v2-btn-secondary btn btn-sm btn-secondary" '
        f'data-replay-prev aria-label="Evento anterior" disabled>◀ Anterior</button>'
        f'<button type="button" class="v2-btn v2-btn-secondary btn btn-sm" data-replay-play '
        f'aria-pressed="false"{disabled}>▶ Reproduzir</button>'
        f'<button type="button" class="v2-btn v2-btn-secondary btn btn-sm btn-secondary" '
        f'data-replay-next aria-label="Próximo evento"{disabled}>Próximo ▶</button>'
        f'<span class="replay-counter v2-replay-counter" data-replay-counter '
        f'aria-live="polite">0/{len(rows)}</span></div>'
        '<p class="timeline-replay-detail v2-replay-detail" data-replay-detail '
        'aria-live="polite">Use Anterior/Próximo ou Reproduzir para '
        'percorrer os eventos (replay somente visual; nenhuma ação é executada).</p>'
        f'{trunc_html}{err_html}{list_html}</div>'
    )
    return replay


def _arquivo_deliveries_html(items: list[dict], *, project_id: str,
                             deliveries_all: bool, query: dict | None = None) -> str:
    query = dict(query or {})
    limit = 9999 if deliveries_all else 20
    total = len(items)
    shown = items[:max(1, limit)]
    rows = []
    for it in shown:
        project = it["project"]
        when = _arquivo_when_text(it.get("when") or "")
        mission = str(it.get("mission") or "")
        summary = str(it.get("summary") or "—")
        file_name = str(it.get("file") or "")
        pid = str(it.get("project_id") or "")
        result_href = f"/api/result?project={urllib.parse.quote(pid)}&file={urllib.parse.quote(file_name)}" if (pid and file_name) else ""
        mission_href = f"/missoes?project={urllib.parse.quote(pid)}&q={urllib.parse.quote(mission)}" if (pid and mission) else ""
        mission_cell = (
            f'<a class="v2-archive-link mono" href="{_esc(mission_href)}">{_esc(mission)}</a>'
            if mission_href else f'<span class="mono">{_esc(mission)}</span>'
        )
        file_cell = (
            f'<a class="v2-archive-link mono" href="{_esc(result_href)}" data-result-file="{_esc(file_name)}" data-result-project="{_esc(pid)}">{_esc(file_name)}</a>'
            if result_href else '<span class="v2-muted">—</span>'
        )
        rows.append(
            '<tr>'
            f'<td class="v2-archive-td-time" data-label="Data/hora"><time datetime="{_esc(str(it.get("when") or ""))}">{_esc(when)}</time></td>'
            f'<td data-label="Base"><span class="project-accent v2-project-dot" style="--project-color:{_esc(str(project.get("color") or ""))}"></span> {_esc(str(project.get("name") or pid))}</td>'
            f'<td data-label="Missão">{mission_cell}</td>'
            f'<td class="v2-archive-summary" data-label="Resumo" title="{_esc(summary)}">{_esc(summary)}</td>'
            f'<td data-label="Veredito"><span class="v2-badge v2-badge-{_esc(it.get("badge_cls") or "info")}">{_esc(str(it.get("status") or "registrado"))}</span></td>'
            f'<td data-label="Arquivo">{file_cell}</td>'
            '</tr>'
        )

    if not rows:
        body = '<p class="v2-empty">Nenhuma entrega registrada ainda.</p>'
    else:
        more = ""
        if total > len(shown):
            params = []
            for key in ("project", "period", "kind", "agent", "mission", "q"):
                val = str(query.get(key) or "")
                if val:
                    params.append((key, val))
            params.append(("all", "1"))
            more_href = "/arquivo?" + urllib.parse.urlencode(params) + "#entregas"
            more = (
                f'<p class="v2-archive-more"><a class="v2-btn v2-btn-secondary" href="{_esc(more_href)}" data-archive-more>'
                f'Ver mais ({total - len(shown)})</a></p>'
            )
        body = (
            '<div class="v2-archive-table-wrap">'
            '<table class="v2-archive-table results-table history-table">'
            '<caption class="sr-only v2-sr-only">Entregas e resultados</caption>'
            '<thead><tr><th scope="col">Data/hora</th><th scope="col">Base</th><th scope="col">Missão</th>'
            '<th scope="col">Resumo</th><th scope="col">Veredito</th><th scope="col">Arquivo</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>{more}'
        )
    return (
        '<div class="v2-section-head"><div><p class="v2-kicker">Resultados</p>'
        '<h2 class="v2-section-title">Entregas</h2></div>'
        f'<span class="v2-badge v2-badge-muted">{total}</span></div>'
        f'{body}'
    )


def render_missoes(ctx: dict | None = None) -> str:
    """Página Missões por base (F3), somente leitura até POST explícito."""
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
        ctx.get("canonical"), dict) else canonical_chamados([], [])
    generated_at = str(ctx.get("generated_at") or "")
    version = asset_version()
    project_id = str(project.get("id") or "") if project else ""
    query = str(ctx.get("query") or "")
    caps = (project.get("capabilities") or {}) if project else {}
    allowed = bool(caps.get("actions"))
    read_only_reason = (
        "Somente leitura: projeto não tem ações habilitadas (allowed=false).")
    read_error = bool(project and caps.get("automation") and snapshot is None)
    paused = bool(scene.get("paused")) if project else False
    canonical_count = int(canonical.get("attention_count")
                          or canonical.get("count") or 0)
    info_count = int(canonical.get("info_count") or 0)
    classified = _classify_missoes(ctx)
    groups = classified["groups"]
    results_by_mission = classified["results_by_mission"]
    attention_map = classified["attention_map"]
    counts = {key: len(rows) for key, rows in groups.items()}
    counts["concluidas"] = classified["total_concluidas"]
    options = ['<option value=""'
               + ("" if project_id else " selected")
               + '>Selecionar base…</option>']
    for item in projects:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        pid = str(item["id"])
        selected = " selected" if pid == project_id else ""
        label = f"{item.get('monogram') or ''} · {item.get('name') or pid}".strip(" ·")
        options.append(f'<option value="{_esc(pid)}"{selected}>'
                       f'{_esc(label)}</option>')

    if project is None or snapshot is None and not read_error:
        content = (
            '<section class="v2-card v2-mission-empty" data-v2-no-project>'
            '<h2>Escolha uma base</h2>'
            '<p>Selecione uma base no topo para acompanhar suas missões. '
            'Nenhum dado é inventado.</p></section>')
        banners = ""
    else:
        banners = []
        if read_error:
            banners.append(
                '<section class="v2-banner v2-banner-error" '
                'data-v2-read-error role="alert">'
                '<div class="v2-banner-text"><strong>Leitura indisponível</strong>'
                '<span>Não foi possível ler o estado desta base '
                '(state_dir ausente ou ilegível); somente leitura, '
                'sem ações.</span></div></section>')
        if paused:
            resume_btn = (
                f'<button type="button" class="v2-btn v2-btn-warn" '
                'data-v2-post-url="/resume" '
                f'data-v2-post-project="{_esc(project_id)}" '
                'data-v2-confirm-text="Retomar a fila? O arquivo PAUSED será '
                'removido e novas missões poderão iniciar; ação registrada '
                'no diário via /resume." '
                'data-v2-effect="A fila volta a despachar; nenhuma missão é '
                'enfileirada por esta ação, que usa o endpoint /resume." '
                'data-v2-action-label="Ligar a central">Ligar a central'
                '</button>' if allowed else
                '<span class="v2-readonly-reason" data-v2-readonly-reason>'
                f'{_esc(read_only_reason)}</span>')
            banners.append(
                '<section class="v2-banner v2-banner-paused" '
                'data-v2-paused-banner role="status">'
                '<div class="v2-banner-text"><strong>PAUSADA</strong>'
                '<span>A fila está pausada; a fila continua visível e as '
                'luzes da central estão apagadas.</span></div>'
                f'{resume_btn}</section>')
        banners_html = '<div class="v2-banners">' + "".join(banners) + '</div>'

        def section_rows(key: str):
            return [r for r in groups[key]
                    for m in [r["mission"]]
                    if not read_error]

        active_rows = section_rows("em_curso")
        queued_rows = section_rows("na_fila")
        attention_rows = section_rows("atencao")
        done_rows = section_rows("concluidas")
        chips = "".join(
            f'<button type="button" class="v2-mission-chip" '
            f'data-v2-mission-group-filter="{key}" aria-pressed="false">'
            f'{_esc(label)} <span class="v2-rail-count">{counts[key]}</span>'
            '</button>'
            for key, label in (
                ("em_curso", "Em curso"), ("na_fila", "Na fila"),
                ("atencao", "Atenção"), ("concluidas", "Concluídas")))
        chip_all = ('<button type="button" class="v2-mission-chip is-active" '
                    'data-v2-mission-group-filter="" aria-pressed="true">'
                    'Todos</button>')
        search_form = (
            '<form class="v2-mission-search" method="get" action="/missoes">'
            f'<input type="hidden" name="project" value="{_esc(project_id)}">'
            '<label class="v2-sr-only" for="v2-mission-q">Buscar missão por ID'
            '</label>'
            '<input id="v2-mission-q" class="v2-mission-input" type="search" '
            'name="q" placeholder="Buscar por ID da missão…" '
            f'value="{_esc(query)}" autocomplete="off">'
            '<button type="submit" class="v2-btn v2-btn-secondary">'
            'Buscar</button>'
            + (f'<a class="v2-btn v2-btn-secondary" '
               f'href="/missoes?project={urllib.parse.quote(project_id)}">'
               'Limpar</a>' if query else "")
            + '</form>')
        group_sections = []
        for key, title, rows in (
                ("em_curso", "Em curso", active_rows),
                ("na_fila", "Na fila", queued_rows),
                ("atencao", "Atenção", attention_rows)):
            cards = "".join(
                _mission_card_html(row, group=key, project_id=project_id,
                                   allowed=allowed and not read_error)
                for row in rows)
            empty = ('<p class="v2-empty" data-v2-group-empty>'
                     + ("Nenhuma missão neste grupo." if not query else
                        "Nenhuma missão encontrada para esta busca.") + '</p>'
                     if not rows else "")
            group_sections.append(
                f'<section class="v2-mission-group" data-v2-mission-group="{key}" '
                f'aria-labelledby="v2-group-{key}">'
                '<div class="v2-section-head">'
                f'<h2 id="v2-group-{key}">{_esc(title)}</h2>'
                f'<span class="v2-chip" data-v2-mission-count="{key}">'
                f'{len(rows)}</span></div>'
                f'<div class="v2-mission-grid">{cards}{empty}</div>'
                '</section>')
        day_groups: dict[str, list[dict]] = {}
        for row in done_rows:
            day = _local_day(row["mission"].get("when"))
            day_groups.setdefault(day, []).append(row)
        done_inner = ""
        for day in sorted(day_groups, reverse=True):
            cards = "".join(
                _mission_card_html(row, group="concluidas",
                                   project_id=project_id,
                                   allowed=allowed and not read_error)
                for row in day_groups[day])
            done_inner += (
                f'<section class="v2-mission-day" data-v2-day="{_esc(day)}">'
                f'<h3 class="v2-mission-day-title">{_esc(day)}</h3>'
                f'<div class="v2-mission-grid">{cards}</div></section>')
        if not done_inner:
            done_inner = '<p class="v2-empty" data-v2-group-empty>Nenhuma missão concluída.</p>'
        capped_note = ""
        if classified.get("capped"):
            all_href = ("/missoes?project=" + urllib.parse.quote(project_id)
                        + "&all=1" + ("&q=" + urllib.parse.quote(query)
                                      if query else ""))
            capped_note = (
                f'<p class="v2-empty" data-v2-done-cap>Mostrando as '
                f'{_MISSIONS_DONE_LIMIT} mais recentes de '
                f'{classified["total_concluidas"]} concluídas. '
                f'<a href="{_esc(all_href)}">Ver todas</a> · '
                f'<a href="/historico?project={urllib.parse.quote(project_id)}">'
                'Ver no diário</a>.</p>')
        group_sections.append(
            '<details class="v2-mission-group v2-mission-done" '
            'data-v2-mission-group="concluidas">'
            '<summary class="v2-section-head v2-mission-done-summary">'
            '<h2>Concluídas</h2>'
            f'<span class="v2-chip" data-v2-mission-count="concluidas">'
            f'{classified["total_concluidas"]}</span></summary>'
            f'{capped_note}'
            f'<div class="v2-mission-days">{done_inner}</div></details>')
        all_empty = not (active_rows or queued_rows or attention_rows or done_rows)
        if all_empty and not query and not read_error:
            group_sections.insert(0,
                '<section class="v2-card v2-mission-empty" data-v2-empty>'
                '<h2>Nenhuma missão em curso.</h2>'
                '<p>Nenhuma missão registrada para esta base neste momento.'
                '</p></section>')
        templates = "".join(
            '<template data-v2-mission-briefing-for="'
            f'{_esc(str(row["mission_id"]))}">'
            + _mission_sheet_html(
                {**row, "canonical_items": canonical.get("items") or []},
                project_id=project_id, allowed=allowed and not read_error,
                read_only_reason=read_only_reason)
            + '</template>'
            for key in ("em_curso", "na_fila", "atencao", "concluidas")
            for row in groups[key])
        banners = banners_html
        total_attention = len(attention_rows)
        attention_links = "".join(
            f'<a class="v2-btn v2-btn-secondary" '
            f'href="/chamados#{urllib.parse.quote(str(row["attention_id"]), safe="")}" '
            'data-v2-group-attention>'
            f'{_esc(row["mission_id"])} → chamado</a>'
            for row in attention_rows if row.get("attention_id"))
        content = (
            f'<div class="v2-mission-header" data-v2-fragment="mission-summary">'
            f'{search_form}'
            '<div class="v2-mission-chips" role="group" '
            'aria-label="Filtrar por grupo">'
            f'{chip_all}{chips}</div>'
            f'<p class="v2-mission-summary" data-v2-mission-summary>'
            f'Em curso {counts["em_curso"]} · Na fila {counts["na_fila"]} · '
            f'Atenção {counts["atencao"]} · Concluídas {counts["concluidas"]}'
            + (f' · busca “{_esc(query)}”' if query else "")
            + '</p>'
            + (f'<div class="v2-mission-attention-links" '
               f'data-v2-attention-links>{attention_links}</div>'
               if attention_links else "")
            + '</div>'
            '<div class="v2-fragment" data-v2-fragment="missoes-list">'
            + "".join(group_sections) + '</div>'
            + templates)

    status_html = (
        f'<a class="v2-hud-badge {"has-attention" if canonical_count else "is-calm"}" '
        'href="/chamados" data-v2-chamados data-v2-route="/chamados" '
        f'data-v2-canonical-count="{canonical_count}" '
        f'data-v2-info-count="{info_count}" role="status" '
        f'aria-label="Chamados: {canonical_count} de atenção real" '
        'title="Chamados: atenção real">'
        '<span class="v2-ico" aria-hidden="true">🔔</span>'
        '<span class="v2-hud-badge-label">Chamados</span>'
        f'<strong class="v2-badge-num">{canonical_count}</strong></a>'
        + (f'<span class="v2-hud-info" data-v2-info-note>'
           f'Avisos informativos: {info_count} (não contam como atenção)'
           '</span>' if info_count else ""))
    usage_html = _usage_html(config) if project else (
        '<div class="v2-hud-usage is-unavailable" data-v2-usage '
        'data-v2-usage-level="unavailable">'
        '<span class="v2-ico" aria-hidden="true">⚡</span>'
        '<span class="v2-usage-title">Uso do dia</span>'
        '<span class="v2-usage-muted">selecione uma base</span></div>')
    paused_attr = "true" if paused else "false"
    project_name = str(project.get("name") or project_id) if project else ""
    eyebrow = (f"Base {project.get('monogram') or ''}".strip()
               if project else "Missões")
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#070b10">
<title>Missões — Better Talker</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/static/v2/v2.css?v={version}">
</head><body class="v2-body" data-page="missoes" data-v2-phase="F3" data-v2-version="{version}" data-project="{_esc(project_id)}" data-v2-refresh-ms="8000" data-v2-live-ms="1000">
<a class="v2-skip" href="#v2-main">Pular para o conteúdo</a>
<div class="v2-shell" data-v2-shell data-v2-paused="{paused_attr}">
<header class="v2-hud" data-v2-region="hud">
 <div class="v2-hud-base">
  <form class="v2-base-form" method="get" action="/missoes">
   <label class="v2-base-label" for="v2-base-select">Base</label>
   <select class="v2-base-select" id="v2-base-select" name="project" data-v2-base-select aria-label="Selecionar base">{"".join(options)}</select>
   <noscript><button class="v2-btn" type="submit">Abrir</button></noscript>
  </form>
 </div>
 <div class="v2-hud-status" data-v2-fragment="hud-status">{status_html}</div>
 <div class="v2-hud-usage-wrap" data-v2-fragment="usage">{usage_html}</div>
 <span class="v2-conn" id="v2-conn" data-v2-conn data-state="online" role="status" aria-live="polite"><span class="v2-conn-dot" aria-hidden="true"></span><span data-v2-conn-label>Ao vivo</span><span class="v2-conn-sep" aria-hidden="true"> · </span><span data-v2-last-updated data-datetime="{_esc(generated_at)}">atualizado {_esc(_fmt_local(generated_at))}</span></span>
</header>
<nav class="v2-rail" aria-label="Navegação principal">
 <a class="v2-rail-link" href="/central{('?project=' + urllib.parse.quote(project_id)) if project_id else ''}">Central</a>
 <a class="v2-rail-link" href="/chamados" data-v2-route="/chamados">Chamados <span class="v2-rail-count">{canonical_count}</span></a>
 <a class="v2-rail-link is-active" href="/missoes{('?project=' + urllib.parse.quote(project_id)) if project_id else ''}" aria-current="page">Missões</a>
 <span class="v2-rail-link is-pending" data-v2-route-pending="/arquivo" aria-disabled="true" title="Disponível na fatia F4">Arquivo</span>
 <span class="v2-rail-link is-pending" data-v2-route-pending="/inteligencia" aria-disabled="true" title="Disponível na fatia F5">Inteligência</span>
</nav>
<main id="v2-main" class="v2-main" tabindex="-1" data-v2-generated="{_esc(generated_at)}">
 <header class="v2-page-head">
  <p class="v2-eyebrow">{_esc(eyebrow)}</p>
  <h1>Missões{(' · ' + _esc(project_name)) if project_name else ''}</h1>
  <p class="v2-sub">Estágios, fila e chamados derivados do estado real da base.</p>
 </header>
 {banners if project is not None else ''}
 {content}
 <div id="v2-announcer" class="v2-sr-only" role="status" aria-live="polite" aria-atomic="true" data-v2-announcer></div>
 <div id="v2-toast" class="v2-toast" data-v2-toast role="status" aria-live="polite" hidden></div>
</main>
<div class="v2-panel-backdrop" data-v2-mission-backdrop hidden></div>
<section id="v2-mission-sheet" class="v2-briefing" role="dialog" aria-modal="true" aria-labelledby="v2-mission-sheet-title" data-v2-mission-dialog hidden>
 <div class="v2-briefing-head">
  <div><p class="v2-briefing-kicker" data-v2-mission-kicker>Ficha da missão</p>
   <h2 id="v2-mission-sheet-title" data-v2-mission-sheet-title>Missão</h2></div>
  <button type="button" class="v2-panel-close" data-v2-mission-close aria-label="Fechar ficha da missão">✕</button>
 </div>
 <div class="v2-briefing-body" data-v2-mission-body tabindex="-1"></div>
</section>
{_bottom_nav_html(project_id, canonical_count, active="missoes")}
{_v2_fab_html(project_id)}
<script src="/static/v2/v2.js?v={version}" defer></script>
</body></html>"""
def _mentor_badge_state(mentor_payload: dict | None) -> str:
    """Return 'pending' | 'thinking' | '' for FAB badge."""
    m = (mentor_payload or {}).get("mentor") if isinstance(mentor_payload, dict) else None
    if not isinstance(m, dict):
        return ""
    status = str(m.get("status") or m.get("state") or "").lower()
    if status in ("thinking", "running", "pending_question", "asking"):
        return "thinking"
    intents = m.get("intents") or []
    if isinstance(intents, list):
        for it in intents:
            if isinstance(it, dict) and str(it.get("status") or "pending").lower() in ("pending", "new", "open"):
                return "pending"
    return ""


def _mentor_panel_html(project_id: str, mentor_payload: dict | None = None, *, tab_mode: bool = False) -> str:
    """Painel Mentor compartilhado (FAB/página). Sem segundo sistema."""
    m = (mentor_payload or {}).get("mentor") if isinstance(mentor_payload, dict) else {}
    ok = isinstance(mentor_payload, dict) and mentor_payload.get("ok")
    status = m if isinstance(m, dict) else {}
    history = status.get("history") if isinstance(status.get("history"), list) else []
    intents = status.get("intents") if isinstance(status.get("intents"), list) else []
    facts = status.get("facts") if isinstance(status.get("facts"), list) else []
    brief = status.get("context") if isinstance(status.get("context"), dict) else {}
    summary = str(brief.get("summary") or status.get("summary") or "")
    model = str(status.get("model") or status.get("model_ref") or "—")
    mode = str(status.get("mode") or "llm_read_only")
    can_ask = bool(project_id) and ok is not False
    ask_disabled = "" if can_ask else " disabled"
    pid_input = f'<input type="hidden" name="project" value="{_esc(project_id)}">'

    history_rows = []
    for item in history[-20:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or item.get("kind") or "msg")
        text = str(item.get("text") or item.get("content") or item.get("question") or "")
        when = _fmt_local(item.get("when") or item.get("at") or item.get("created_at"))
        history_rows.append(
            f'<li class="v2-mentor-msg role-{_esc(role)}">'
            f'<div class="v2-mentor-msg-meta"><span class="v2-badge v2-badge-muted">{_esc(role)}</span> <time>{_esc(when)}</time></div>'
            f'<p class="v2-mentor-msg-text">{_esc(text)}</p></li>')
    history_html = ('<ul class="v2-mentor-history">' + ''.join(history_rows) + '</ul>') if history_rows else '<p class="v2-empty">Nenhuma conversa registrada ainda.</p>'

    fact_rows = ''.join(f'<li>{_esc(str(f))}</li>' for f in facts[-12:]) if facts else '<li class="v2-muted">Sem fatos registrados.</li>'
    intent_rows = []
    for it in intents[:20]:
        if not isinstance(it, dict):
            continue
        iid = str(it.get("id") or it.get("intent_id") or it.get("file") or "")
        text = str(it.get("text") or it.get("summary") or it.get("title") or "(sem texto)")
        istatus = str(it.get("status") or "pending")
        when = _fmt_local(it.get("when") or it.get("created_at") or it.get("at"))
        fwd = ''
        if iid and project_id:
            fwd = (
                f'<form method="post" action="/mentor-forward" data-v2-post-url="/mentor-forward" '
                f'data-v2-confirm-text="Encaminhar esta intenção para o backlog/chamado do projeto?" '
                f'data-v2-effect="A intenção será encaminhada pelo endpoint existente /mentor-forward; pode gerar chamado/proposta sem duplicar decisão." '
                f'data-v2-action-label="Encaminhar intenção" class="v2-inline-form">'
                f'{pid_input}<input type="hidden" name="intent_id" value="{_esc(iid)}">'
                f'<button type="submit" class="v2-btn v2-btn-secondary"{ask_disabled}>Encaminhar</button></form>')
        intent_rows.append(
            f'<li class="v2-mentor-intent"><div class="v2-mentor-intent-head"><span class="v2-badge v2-badge-muted">{_esc(istatus)}</span> <time>{_esc(when)}</time></div>'
            f'<p class="v2-mentor-intent-text">{_esc(text)}</p>{fwd}</li>')
    intents_html = ('<ul class="v2-mentor-intents">' + ''.join(intent_rows) + '</ul>') if intent_rows else '<p class="v2-empty">Nenhuma intenção pendente.</p>'

    ask_form = (
        f'<form method="post" action="/mentor-ask" data-v2-post-url="/mentor-ask" class="v2-mentor-form" '
        f'data-v2-confirm-text="Enviar pergunta ao Mentor?" data-v2-effect="A pergunta será enviada ao Mentor (endpoint existente /mentor-ask) e a resposta aparecerá no histórico." data-v2-action-label="Perguntar ao Mentor">'
        f'{pid_input}'
        f'<label class="v2-field"><span class="v2-field-label">Pergunta / intenção</span>'
        f'<textarea name="question" rows="3" class="v2-input v2-textarea" placeholder="Descreva a dúvida ou intenção…"{" " if can_ask else " disabled"}></textarea></label>'
        f'<div class="v2-form-actions"><button type="submit" class="v2-btn v2-btn-primary"{ask_disabled}>Perguntar</button></div></form>')
    intent_form = (
        f'<form method="post" action="/mentor-intent" data-v2-post-url="/mentor-intent" class="v2-mentor-form" '
        f'data-v2-confirm-text="Registrar intenção para o Mentor?" data-v2-effect="A intenção será registrada via /mentor-intent e ficará visível para encaminhamento." data-v2-action-label="Registrar intenção">'
        f'{pid_input}'
        f'<label class="v2-field"><span class="v2-field-label">Registrar intenção</span>'
        f'<textarea name="text" rows="2" class="v2-input v2-textarea" placeholder="Quero que o sistema…"{" " if can_ask else " disabled"}></textarea></label>'
        f'<div class="v2-form-actions"><button type="submit" class="v2-btn v2-btn-secondary"{ask_disabled}>Registrar intenção</button></div></form>')
    clear_form = (
        f'<form method="post" action="/mentor-clear" data-v2-post-url="/mentor-clear" class="v2-mentor-form" '
        f'data-v2-confirm-text="Limpar histórico do Mentor desta base?" data-v2-effect="O histórico de conversa do Mentor será limpo via /mentor-clear." data-v2-action-label="Limpar conversa">'
        f'{pid_input}'
        f'<div class="v2-form-actions"><button type="submit" class="v2-btn v2-btn-ghost"{ask_disabled}>Limpar conversa</button></div></form>')

    badge = _mentor_badge_state(mentor_payload)
    badge_html = f'<span class="v2-mentor-fab-badge" data-v2-mentor-badge>{_esc(badge)}</span>' if badge else '<span class="v2-mentor-fab-badge" data-v2-mentor-badge hidden></span>'
    project_label = _esc(project_id or "base")

    body = f"""
      <div class="v2-mentor-status" data-v2-mentor-status>
        <p class="v2-muted">Projeto: <strong class="mono">{project_label}</strong> · modo: <span class="mono">{_esc(mode)}</span> · modelo: <span class="mono">{_esc(model)}</span></p>
        {f'<p class="v2-mentor-summary">{_esc(summary)}</p>' if summary else ''}
      </div>
      <section class="v2-mentor-block"><h3>Conversa</h3>{ask_form}{clear_form}<div class="v2-mentor-history-wrap">{history_html}</div></section>
      <section class="v2-mentor-block"><h3>Intenções</h3>{intent_form}{intents_html}</section>
      <section class="v2-mentor-block"><h3>Fatos / brief</h3><ul class="v2-mentor-facts">{fact_rows}</ul></section>
      <p class="v2-muted"><a class="v2-archive-link" href="/inteligencia?tab=mentor&amp;project={_esc(project_id)}">Abrir visão completa do Mentor</a></p>
    """
    panel = f"""
<div class="v2-modal-backdrop" data-v2-mentor-backdrop hidden></div>
<aside id="v2-mentor-panel" class="v2-mentor-panel v2-modal" role="dialog" aria-modal="true" aria-labelledby="v2-mentor-title" data-v2-mentor-panel hidden>
  <div class="v2-modal-head">
    <div><p class="v2-kicker">Mentor / Supervisor</p><h2 id="v2-mentor-title">Mentor</h2></div>
    <button type="button" class="v2-btn v2-btn-ghost" data-v2-mentor-close aria-label="Fechar Mentor">✕</button>
  </div>
  <div class="v2-modal-body" data-v2-mentor-body>{body}</div>
</aside>"""
    fab = f"""
<button type="button" class="v2-mentor-fab" data-v2-mentor-fab aria-haspopup="dialog" aria-expanded="false" aria-controls="v2-mentor-panel" aria-label="Abrir Mentor / Supervisor">
  <span class="v2-mentor-fab-icon" aria-hidden="true">✦</span>
  <span class="v2-mentor-fab-label">Mentor</span>
  {badge_html}
</button>"""
    return panel + fab



def _v2_fab_html(project_id: str = "", mentor_payload: dict | None = None) -> str:
    """FAB + painel mentor para shell v2 (mesma fonte/ações)."""
    return _mentor_panel_html(project_id, mentor_payload)
def _intel_tabs_html(active: str, project_id: str) -> str:
    tabs = [("mentor","Mentor"),("supervisor","Supervisor"),("config","Configuração"),("bases","Bases"),("sistema","Sistema")]
    out = ['<nav class="v2-tabs" aria-label="Abas de Inteligência">']
    for key,label in tabs:
        href = f"/inteligencia?tab={urllib.parse.quote(key)}"
        if project_id and key != "bases":
            href += f"&project={urllib.parse.quote(project_id)}"
        elif project_id and key == "bases":
            href += f"&project={urllib.parse.quote(project_id)}"
        cls = "v2-tab" + (" is-active" if key == active else "")
        aria = ' aria-current="page"' if key == active else ''
        out.append(f'<a class="{cls}" href="{_esc(href)}"{aria}>{_esc(label)}</a>')
    out.append('</nav>')
    return ''.join(out)


def render_inteligencia(ctx: dict | None = None) -> str:
    ctx = dict(ctx or {})
    registry = ctx.get("registry") if isinstance(ctx.get("registry"), dict) else {"projects": []}
    project = ctx.get("project") if isinstance(ctx.get("project"), dict) else None
    project_id = str(ctx.get("project_id") or (project or {}).get("id") or "")
    tab = str(ctx.get("tab") or "mentor")
    canonical = ctx.get("canonical") if isinstance(ctx.get("canonical"), dict) else canonical_chamados([], [])
    canonical_count = int(canonical.get("attention_count") or 0)
    info_count = int(canonical.get("info_count") or 0)
    generated_at = str(ctx.get("generated_at") or "")
    version = asset_version()
    mentor = ctx.get("mentor") if isinstance(ctx.get("mentor"), dict) else {}
    scene = ctx.get("scene") if isinstance(ctx.get("scene"), dict) else {}
    config_payload = ctx.get("config") if isinstance(ctx.get("config"), dict) else {}
    ops = ctx.get("ops") if isinstance(ctx.get("ops"), dict) else {}
    overview = ctx.get("overview") if isinstance(ctx.get("overview"), dict) else {"entries":[]}
    projects_api_data = ctx.get("projects_api") if isinstance(ctx.get("projects_api"), dict) else {}
    building = ctx.get("building") if isinstance(ctx.get("building"), dict) else {}

    project_name = str((project or {}).get("name") or "Todas as bases")
    # base selector
    projects = list(registry.get("projects") or [])
    options = ['<option value="">Selecionar base…</option>'] if not project_id else []
    for item in projects:
        if not isinstance(item, dict): continue
        pid = str(item.get("id") or "")
        if not pid: continue
        selected = " selected" if pid == project_id else ""
        label = str(item.get("name") or pid)
        options.append(f'<option value="{_esc(pid)}"{selected}>{_esc(label)}</option>')

    body_inner = ""
    if tab == "mentor":
        m = (mentor or {}).get("mentor") if isinstance(mentor, dict) else {}
        ok = isinstance(mentor, dict) and mentor.get("ok")
        status = m if isinstance(m, dict) else {}
        history = status.get("history") if isinstance(status.get("history"), list) else []
        intents = status.get("intents") if isinstance(status.get("intents"), list) else []
        facts = status.get("facts") if isinstance(status.get("facts"), list) else []
        brief = status.get("context") if isinstance(status.get("context"), dict) else {}
        summary = str(brief.get("summary") or status.get("summary") or "")
        model = str(status.get("model") or status.get("model_ref") or "—")
        mode = str(status.get("mode") or "llm_read_only")
        can_ask = bool(project_id)
        ask_disabled = "" if can_ask else " disabled"
        pid_input = f'<input type="hidden" name="project" value="{_esc(project_id)}">'
        history_rows = []
        for item in history[-20:]:
            if not isinstance(item, dict): continue
            role = str(item.get("role") or item.get("kind") or "msg")
            text = str(item.get("text") or item.get("content") or item.get("question") or "")
            when = _fmt_local(item.get("when") or item.get("at") or item.get("created_at"))
            history_rows.append(f'<li class="v2-mentor-msg role-{_esc(role)}"><div class="v2-mentor-msg-meta"><span class="v2-badge v2-badge-muted">{_esc(role)}</span> <time>{_esc(when)}</time></div><p class="v2-mentor-msg-text">{_esc(text)}</p></li>')
        history_html = ('<ul class="v2-mentor-history">' + ''.join(history_rows) + '</ul>') if history_rows else '<p class="v2-empty">Nenhuma conversa registrada ainda.</p>'
        fact_rows = ''.join(f'<li>{_esc(str(f))}</li>' for f in facts[-12:]) if facts else '<li class="v2-muted">Sem fatos registrados.</li>'
        intent_rows = []
        for it in intents[:20]:
            if not isinstance(it, dict): continue
            iid = str(it.get("id") or it.get("intent_id") or it.get("file") or "")
            text = str(it.get("text") or it.get("summary") or it.get("title") or "(sem texto)")
            istatus = str(it.get("status") or "pending")
            when = _fmt_local(it.get("when") or it.get("created_at") or it.get("at"))
            fwd = ''
            if iid and project_id:
                fwd = (f'<form method="post" action="/mentor-forward" data-v2-post-url="/mentor-forward" data-v2-confirm-text="Encaminhar esta intenção para o backlog/chamado do projeto?" data-v2-effect="A intenção será encaminhada pelo endpoint existente /mentor-forward; pode gerar chamado/proposta sem duplicar decisão." data-v2-action-label="Encaminhar intenção" class="v2-inline-form">{pid_input}<input type="hidden" name="intent_id" value="{_esc(iid)}"><button type="submit" class="v2-btn v2-btn-secondary"{ask_disabled}>Encaminhar</button></form>')
            intent_rows.append(f'<li class="v2-mentor-intent"><div class="v2-mentor-intent-head"><span class="v2-badge v2-badge-muted">{_esc(istatus)}</span> <time>{_esc(when)}</time></div><p class="v2-mentor-intent-text">{_esc(text)}</p>{fwd}</li>')
        intents_html = ('<ul class="v2-mentor-intents">' + ''.join(intent_rows) + '</ul>') if intent_rows else '<p class="v2-empty">Nenhuma intenção pendente.</p>'
        ask_form = (f'<form method="post" action="/mentor-ask" data-v2-post-url="/mentor-ask" class="v2-mentor-form" data-v2-confirm-text="Enviar pergunta ao Mentor?" data-v2-effect="A pergunta será enviada ao Mentor (endpoint existente /mentor-ask) e a resposta aparecerá no histórico." data-v2-action-label="Perguntar ao Mentor">{pid_input}<label class="v2-field"><span class="v2-field-label">Pergunta / intenção</span><textarea name="question" rows="4" class="v2-input v2-textarea" placeholder="Descreva a dúvida ou intenção…"{" " if can_ask else " disabled"}></textarea></label><div class="v2-form-actions"><button type="submit" class="v2-btn v2-btn-primary"{ask_disabled}>Perguntar</button></div></form>')
        intent_form = (f'<form method="post" action="/mentor-intent" data-v2-post-url="/mentor-intent" class="v2-mentor-form" data-v2-confirm-text="Registrar intenção para o Mentor?" data-v2-effect="A intenção será registrada via /mentor-intent e ficará visível para encaminhamento." data-v2-action-label="Registrar intenção">{pid_input}<label class="v2-field"><span class="v2-field-label">Registrar intenção</span><textarea name="text" rows="2" class="v2-input v2-textarea" placeholder="Quero que o sistema…"{" " if can_ask else " disabled"}></textarea></label><div class="v2-form-actions"><button type="submit" class="v2-btn v2-btn-secondary"{ask_disabled}>Registrar intenção</button></div></form>')
        clear_form = (f'<form method="post" action="/mentor-clear" data-v2-post-url="/mentor-clear" class="v2-mentor-form" data-v2-confirm-text="Limpar histórico do Mentor desta base?" data-v2-effect="O histórico de conversa do Mentor será limpo via /mentor-clear." data-v2-action-label="Limpar conversa">{pid_input}<div class="v2-form-actions"><button type="submit" class="v2-btn v2-btn-ghost"{ask_disabled}>Limpar conversa</button></div></form>')
        err = ''
        if isinstance(mentor, dict) and not mentor.get("ok", True):
            err = f'<p class="v2-error" role="status">{_esc(str(mentor.get("error") or "Mentor indisponível"))}</p>'
        body_inner = f"""
        <section class="v2-card v2-intel-section" data-v2-intel-tab="mentor">
          <div class="v2-section-head"><div><p class="v2-kicker">Mentor</p><h2 class="v2-section-title">Conversa e intenções</h2></div></div>
          {err}
          <p class="v2-muted">Projeto: <strong class="mono">{_esc(project_id or "—")}</strong> · modo: <span class="mono">{_esc(mode)}</span> · modelo: <span class="mono">{_esc(model)}</span></p>
          {f'<p class="v2-mentor-summary">{_esc(summary)}</p>' if summary else ''}
          <div class="v2-intel-grid">
            <section class="v2-mentor-block"><h3>Perguntar</h3>{ask_form}{clear_form}</section>
            <section class="v2-mentor-block"><h3>Registrar intenção</h3>{intent_form}</section>
          </div>
          <section class="v2-mentor-block"><h3>Histórico</h3>{history_html}</section>
          <section class="v2-mentor-block"><h3>Intenções</h3>{intents_html}</section>
          <section class="v2-mentor-block"><h3>Fatos / brief</h3><ul class="v2-mentor-facts">{fact_rows}</ul></section>
        </section>"""
    elif tab == "supervisor":
        coord = scene.get("coordination") if isinstance(scene.get("coordination"), dict) else {}
        explain = coord.get("explain_state") if isinstance(coord.get("explain_state"), dict) else {}
        summary = str(explain.get("summary") or coord.get("summary") or "Sem resumo de coordenação.")
        pending = explain.get("pending") if isinstance(explain.get("pending"), list) else []
        pending_html = ''.join(f'<li>{_esc(str(x.get("summary") or x.get("title") or x))}</li>' for x in pending[:20]) or '<li class="v2-muted">Nenhuma pendência explícita.</li>'
        decisions = overview.get("attention") or []
        # use canonical attention count for coherence
        dec_items = []
        for entry in (overview.get("entries") or []):
            snap = entry.get("snapshot") or {}
            for d in (snap.get("pending_decisions") or []):
                if isinstance(d, dict): dec_items.append(d)
        dec_html = ''.join(
            f'<li><a class="v2-archive-link" href="/chamados#{_esc(str(d.get("id") or ""))}">{_esc(str(d.get("kind") or "chamado"))}</a> · {_esc(str(d.get("title") or d.get("summary") or d.get("mission_id") or ""))}</li>'
            for d in dec_items[:20]) or '<li class="v2-muted">Sem pendências de decisão.</li>'
        body_inner = f"""
        <section class="v2-card v2-intel-section" data-v2-intel-tab="supervisor">
          <div class="v2-section-head"><div><p class="v2-kicker">Supervisor</p><h2 class="v2-section-title">Coordenação</h2></div></div>
          <p class="v2-mentor-summary">{_esc(summary)}</p>
          <div class="v2-intel-grid">
            <section class="v2-mentor-block"><h3>Estado explicado</h3><ul class="v2-mentor-facts">{pending_html}</ul></section>
            <section class="v2-mentor-block"><h3>Pendências / Chamados</h3><ul class="v2-mentor-facts">{dec_html}</ul><p><a class="v2-btn v2-btn-secondary" href="/chamados">Abrir Chamados</a></p></section>
          </div>
        </section>"""
    elif tab == "config":
        cfg = config_payload.get("status") if isinstance(config_payload.get("status"), dict) else {}
        daily = cfg.get("daily_usage") if isinstance(cfg.get("daily_usage"), dict) else {}
        budget = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
        usage = (budget.get("usage") or daily.get("usage") or {})
        limits = (budget.get("limits") or daily.get("limits") or {})
        paused = bool(scene.get("paused"))
        warnings = cfg.get("warnings") if isinstance(cfg.get("warnings"), list) else []
        warn_html = ''.join(f'<li>{_esc(str(w))}</li>' for w in warnings) or '<li class="v2-muted">Sem avisos.</li>'
        pause_form = ''
        if project_id:
            if paused:
                pause_form = (f'<form method="post" action="/resume" data-v2-post-url="/resume" class="v2-inline-form" data-v2-confirm-text="Retomar a fila desta base?" data-v2-effect="A fila será retomada via /resume (mesmo handler do HUD)." data-v2-action-label="Retomar fila"><input type="hidden" name="project" value="{_esc(project_id)}"><button type="submit" class="v2-btn v2-btn-primary">Retomar fila</button></form>')
            else:
                pause_form = (f'<form method="post" action="/pause" data-v2-post-url="/pause" class="v2-inline-form" data-v2-confirm-text="Pausar a fila desta base?" data-v2-effect="A fila será pausada via /pause (mesmo handler do HUD); nenhuma nova missão será despachada." data-v2-action-label="Pausar fila"><input type="hidden" name="project" value="{_esc(project_id)}"><button type="submit" class="v2-btn v2-btn-secondary">Pausar fila</button></form>')
        body_inner = f"""
        <section class="v2-card v2-intel-section" data-v2-intel-tab="config">
          <div class="v2-section-head"><div><p class="v2-kicker">Configuração</p><h2 class="v2-section-title">Uso, modelo e fila</h2></div></div>
          <div class="v2-intel-grid">
            <section class="v2-mentor-block"><h3>Uso do dia / limites</h3>
              <ul class="v2-mentor-facts">
                <li>Missões: {_esc(str((usage or {}).get("missions","—")))} / {_esc(str((limits or {}).get("max_missions_per_day","—")))}</li>
                <li>Tokens: {_esc(str((usage or {}).get("tokens","—")))} / {_esc(str((limits or {}).get("max_tokens_per_day","—")))}</li>
                <li>Custo pago: {_esc(str((usage or {}).get("paid_cost","—")))} / {_esc(str((limits or {}).get("max_paid_cost_per_day","—")))}</li>
                <li>Nível: {_esc(str(daily.get("level") or "—"))}</li>
              </ul>
            </section>
            <section class="v2-mentor-block"><h3>Modelo / flags</h3>
              <ul class="v2-mentor-facts">
                <li>Modelo padrão: <span class="mono">{_esc(str(cfg.get("default_model") or cfg.get("model") or "—"))}</span></li>
                <li>Rotação: {_esc(str(cfg.get("rotation_enabled", "—")))}</li>
                <li>dev-window: {_esc(str(cfg.get("dev_window", "—")))}</li>
                <li>auto-answer: {_esc(str(cfg.get("auto_answer", "—")))}</li>
                <li>timeout: {_esc(str(cfg.get("timeout_seconds", "—")))}</li>
                <li>Pausada: {_esc("sim" if paused else "não")}</li>
              </ul>
              <div class="v2-form-actions">{pause_form or '<span class="v2-muted">Selecione uma base.</span>'}</div>
            </section>
          </div>
          <section class="v2-mentor-block"><h3>Avisos</h3><ul class="v2-mentor-facts">{warn_html}</ul></section>
        </section>"""
    elif tab == "bases":
        entries = projects_api_data.get("projects") if isinstance(projects_api_data.get("projects"), list) else []
        cards = []
        for p in entries:
            if not isinstance(p, dict): continue
            pid = str(p.get("id") or "")
            name = str(p.get("name") or pid)
            status = str((p.get("automation") or {}).get("status") or p.get("status") or "—")
            pending = p.get("pending") or p.get("attention_count") or 0
            cards.append(f'<article class="v2-card v2-base-card"><h3>{_esc(name)}</h3><p class="v2-muted mono">{_esc(pid)}</p><p>Status: {_esc(status)}</p><p>Pendências: {_esc(str(pending))}</p><p><a class="v2-btn v2-btn-secondary" href="/central?project={_esc(pid)}">Abrir Central</a></p></article>')
        if not cards:
            cards.append('<p class="v2-empty">Nenhuma base registrada.</p>')
        body_inner = f"""
        <section class="v2-card v2-intel-section" data-v2-intel-tab="bases">
          <div class="v2-section-head"><div><p class="v2-kicker">Bases</p><h2 class="v2-section-title">Projetos / salas</h2></div></div>
          <div class="v2-base-cards">{''.join(cards)}</div>
        </section>"""
    else: # sistema
        ops_s = ops.get("status") if isinstance(ops.get("status"), dict) else (ops if isinstance(ops, dict) else {})
        cfg_s = config_payload.get("status") if isinstance(config_payload.get("status"), dict) else {}
        def dl(d):
            if not isinstance(d, dict): return '<li class="v2-muted">Indisponível.</li>'
            return ''.join(f'<li><span class="mono">{_esc(str(k))}</span>: {_esc(str(v))}</li>' for k,v in list(d.items())[:30]) or '<li class="v2-muted">Sem dados.</li>'
        body_inner = f"""
        <section class="v2-card v2-intel-section" data-v2-intel-tab="sistema">
          <div class="v2-section-head"><div><p class="v2-kicker">Sistema</p><h2 class="v2-section-title">Ops / infra / config</h2></div></div>
          <div class="v2-intel-grid">
            <section class="v2-mentor-block"><h3>Ops / Infra</h3><ul class="v2-mentor-facts">{dl(ops_s)}</ul></section>
            <section class="v2-mentor-block"><h3>Config status</h3><ul class="v2-mentor-facts">{dl(cfg_s)}</ul></section>
          </div>
        </section>"""

    tabs_html = _intel_tabs_html(tab, project_id)
    fab_panel = _mentor_panel_html(project_id, mentor)

    status_html = (
        f'<a class="v2-hud-badge {"has-attention" if canonical_count else "is-calm"}" '
        'href="/chamados" data-v2-chamados data-v2-route="/chamados" '
        f'data-v2-canonical-count="{canonical_count}" '
        f'data-v2-info-count="{info_count}" role="status" '
        f'aria-label="Chamados: {canonical_count} de atenção real" '
        'title="Chamados: atenção real">'
        '<span class="v2-ico" aria-hidden="true">🔔</span>'
        '<span class="v2-hud-badge-label">Chamados</span>'
        f'<strong class="v2-badge-num">{canonical_count}</strong></a>'
        + (f'<span class="v2-hud-info" data-v2-info-note>Avisos informativos: {info_count} (não contam como atenção)</span>' if info_count else ""))
    usage_html = (
        '<div class="v2-hud-usage is-unavailable" data-v2-usage data-v2-usage-level="unavailable">'
        '<span class="v2-ico" aria-hidden="true">⚡</span>'
        '<span class="v2-usage-title">Inteligência</span>'
        '<span class="v2-usage-muted">mentor · supervisor · config</span></div>')

    content = f"""
 <header class="v2-page-head">
  <p class="v2-eyebrow">Inteligência</p>
  <h1>Inteligência</h1>
  <p class="v2-sub">{_esc(project_name)} · abas por base (Bases global).</p>
 </header>
 {tabs_html}
 <div data-v2-fragment="intel-body">{body_inner}</div>"""

    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#070b10">
<title>Inteligência — Better Talker</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/static/v2/v2.css?v={version}">
</head><body class="v2-body" data-page="inteligencia" data-v2-phase="F5" data-v2-version="{version}" data-project="{_esc(project_id)}" data-v2-refresh-ms="8000" data-v2-live-ms="1000">
<a class="v2-skip" href="#v2-main">Pular para o conteúdo</a>
<div class="v2-shell" data-v2-shell>
<header class="v2-hud" data-v2-region="hud">
 <div class="v2-hud-base">
  <form class="v2-base-form" method="get" action="/inteligencia">
   <input type="hidden" name="tab" value="{_esc(tab)}">
   <label class="v2-base-label" for="v2-base-select">Base</label>
   <select class="v2-base-select" id="v2-base-select" name="project" data-v2-base-select aria-label="Selecionar base">{"".join(options)}</select>
   <noscript><button class="v2-btn" type="submit">Abrir</button></noscript>
  </form>
 </div>
 <div class="v2-hud-status" data-v2-fragment="hud-status">{status_html}</div>
 <div class="v2-hud-usage-wrap" data-v2-fragment="usage">{usage_html}</div>
 <p class="v2-updated" data-v2-last-updated aria-live="off">Atualizado agora</p>
</header>
<div class="v2-layout">
 {_rail_html(project_id, canonical_count, active="inteligencia")}
 <main id="v2-main" class="v2-main" tabindex="-1" data-v2-generated="{_esc(generated_at)}">
 {content}
 </main>
{_bottom_nav_html(project_id, canonical_count, active="inteligencia")}
</div>
</div>
{fab_panel}
<div class="v2-toast" data-v2-toast role="status" aria-live="polite" aria-atomic="true" hidden></div>
<div class="v2-announcer sr-only" data-v2-announcer aria-live="polite" aria-atomic="true"></div>
<script defer src="/static/v2/v2.js?v={version}"></script>
</body></html>"""


def render_arquivo(ctx: dict | None = None) -> str:
    """Página Arquivo global (F4), somente leitura (zero POST)."""
    ctx = dict(ctx or {})
    registry = ctx.get("registry") if isinstance(ctx.get("registry"), dict) else {"projects": []}
    overview = ctx.get("overview") if isinstance(ctx.get("overview"), dict) else {"entries": []}
    project_id = str(ctx.get("project_id") or "")
    period = str(ctx.get("period") or "all")
    if period not in _ARQUIVO_PERIODS:
        period = "all"
    kind = str(ctx.get("kind") or "")
    if kind and kind not in _ARQUIVO_KINDS:
        kind = ""
    agent = str(ctx.get("agent") or "")
    mission = str(ctx.get("mission") or "")
    q = str(ctx.get("q") or "")
    deliveries_all = bool(ctx.get("deliveries_all"))
    canonical = ctx.get("canonical") if isinstance(ctx.get("canonical"), dict) else canonical_chamados([], [])
    canonical_count = int(canonical.get("attention_count") or 0)
    info_count = int(canonical.get("info_count") or 0)
    generated_at = str(ctx.get("generated_at") or "")
    now_ts = _arquivo_event_ts(generated_at) if generated_at else 0.0
    if now_ts == float("-inf"):
        try:
            import datetime as _dt
            now_ts = _dt.datetime.now(_dt.timezone.utc).timestamp()
        except Exception:
            now_ts = 0.0

    events, read_errors = _arquivo_collect_events(registry, project_id=project_id)
    agents = sorted({str(e.get("agent") or "").strip() for e in events if str(e.get("agent") or "").strip()})
    mission_ids = sorted({str(e.get("mission_id") or "").strip() for e in events if str(e.get("mission_id") or "").strip()})
    filtered = _arquivo_filter_events(events, period=period, kind=kind,
                                      agent=agent, mission=mission, q=q,
                                      now_ts=now_ts)
    filtered.sort(key=lambda e: (_arquivo_event_ts(str(e.get("when") or "")), str(e.get("mission_id") or ""), str(e.get("title") or "")), reverse=True)
    total_before_limit = len(filtered)
    limit = 80
    truncated = total_before_limit > limit
    shown = filtered[:limit]

    filters_html = _arquivo_filters_html(ctx, agents, mission_ids)
    timeline_html = _arquivo_timeline_html(shown, total_before_limit=total_before_limit,
                                           truncated=truncated, read_errors=read_errors)
    deliveries = _arquivo_collect_deliveries(registry, overview, project_id=project_id, limit=9999)
    deliveries_html = _arquivo_deliveries_html(deliveries, project_id=project_id,
                                               deliveries_all=deliveries_all,
                                               query={"project": project_id, "period": period,
                                                      "kind": kind, "agent": agent,
                                                      "mission": mission, "q": q})

    current_name = "Todas as bases"
    if project_id:
        for p in (registry.get("projects") or []):
            if isinstance(p, dict) and str(p.get("id") or "") == project_id:
                current_name = str(p.get("name") or project_id)
                break
    subtitle = f"{current_name} · eventos reais do estado/entregas/propostas/aprovações."
    summary = (
        f'<p class="v2-muted" data-v2-archive-summary>'
        f'Mostrando <strong>{len(shown)}</strong> de <strong>{total_before_limit}</strong> evento(s)'
        + (" (filtrados)" if any([period != 'all', kind, agent, mission, q, project_id]) else "")
        + f'. Entregas: <strong>{len(deliveries)}</strong>.</p>')

    projects = list(registry.get("projects") or [])
    options = ['<option value="">Todas as bases</option>']
    for item in projects:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "")
        if not pid:
            continue
        selected = " selected" if pid == project_id else ""
        label = str(item.get("name") or pid)
        options.append(f'<option value="{_esc(pid)}"{selected}>{_esc(label)}</option>')

    version = asset_version()
    status_html = (
        f'<a class="v2-hud-badge {"has-attention" if canonical_count else "is-calm"}" '
        'href="/chamados" data-v2-chamados data-v2-route="/chamados" '
        f'data-v2-canonical-count="{canonical_count}" '
        f'data-v2-info-count="{info_count}" role="status" '
        f'aria-label="Chamados: {canonical_count} de atenção real" '
        'title="Chamados: atenção real">'
        '<span class="v2-ico" aria-hidden="true">🔔</span>'
        '<span class="v2-hud-badge-label">Chamados</span>'
        f'<strong class="v2-badge-num">{canonical_count}</strong></a>'
        + (f'<span class="v2-hud-info" data-v2-info-note>'
           f'Avisos informativos: {info_count} (não contam como atenção)'
           '</span>' if info_count else ""))
    usage_html = (
        '<div class="v2-hud-usage is-unavailable" data-v2-usage '
        'data-v2-usage-level="unavailable">'
        '<span class="v2-ico" aria-hidden="true">⚡</span>'
        '<span class="v2-usage-title">Arquivo global</span>'
        '<span class="v2-usage-muted">somente leitura · sem POST</span></div>')

    content = f"""
 <header class="v2-page-head">
  <p class="v2-eyebrow">Arquivo</p>
  <h1>Arquivo / Diário</h1>
  <p class="v2-sub">{_esc(subtitle)}</p>
 </header>
 <div class="v2-banners"></div>
 <section class="v2-card v2-archive-section" data-v2-archive-timeline data-v2-fragment="arquivo-timeline">
  <div class="v2-section-head">
   <div><p class="v2-kicker">Linha do tempo</p><h2 class="v2-section-title">Eventos recentes</h2></div>
   <span class="v2-badge v2-badge-muted">{len(shown)}/{total_before_limit}</span>
  </div>
  {filters_html}
  {summary}
  {timeline_html}
 </section>
 <section class="v2-card v2-archive-section" id="entregas" data-v2-archive-deliveries data-v2-fragment="arquivo-deliveries">
  {deliveries_html}
 </section>"""

    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#070b10">
<title>Arquivo — Better Talker</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/static/v2/v2.css?v={version}">
</head><body class="v2-body" data-page="arquivo" data-v2-phase="F4" data-v2-version="{version}" data-project="{_esc(project_id)}" data-v2-refresh-ms="8000" data-v2-live-ms="1000">
<a class="v2-skip" href="#v2-main">Pular para o conteúdo</a>
<div class="v2-shell" data-v2-shell data-v2-paused="false">
<header class="v2-hud" data-v2-region="hud">
 <div class="v2-hud-base">
  <form class="v2-base-form" method="get" action="/arquivo">
   <input type="hidden" name="period" value="{_esc(period)}">
   <input type="hidden" name="kind" value="{_esc(kind)}">
   <input type="hidden" name="agent" value="{_esc(agent)}">
   <input type="hidden" name="mission" value="{_esc(mission)}">
   <input type="hidden" name="q" value="{_esc(q)}">
   {('<input type="hidden" name="all" value="1">') if deliveries_all else ''}
   <label class="v2-base-label" for="v2-base-select">Base</label>
   <select class="v2-base-select" id="v2-base-select" name="project" data-v2-base-select aria-label="Filtrar por base">{"".join(options)}</select>
   <noscript><button class="v2-btn" type="submit">Abrir</button></noscript>
  </form>
 </div>
 <div class="v2-hud-status" data-v2-fragment="hud-status">{status_html}</div>
 <div class="v2-hud-usage-wrap" data-v2-fragment="usage">{usage_html}</div>
 <p class="v2-updated" data-v2-last-updated aria-live="off">Atualizado agora</p>
</header>
<div class="v2-layout">
 {_rail_html(project_id, canonical_count, active="arquivo")}
 <main id="v2-main" class="v2-main" tabindex="-1" data-v2-generated="{_esc(generated_at)}">
 {content}
 </main>
{_bottom_nav_html(project_id, canonical_count, active="arquivo")}
</div>
</div>
{_v2_fab_html(project_id)}
<script defer src="/static/v2/v2.js?v={version}"></script>
</body></html>"""
