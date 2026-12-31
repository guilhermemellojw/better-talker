#!/usr/bin/env python3
"""Serviço de fila autônoma do despachante (Fase 2 da visão do
aprovador, D-016) — instalado e ativo no Fedora do mantenedor.

Quando ativado pelo mantenedor, vigia a fila por polling curto e
despacha uma missão por vez reusando ``dispatch_next`` como está
(WIP 1 por papel, quarentena/cooldown, UNKNOWN nunca reenviado nem
fechado automaticamente, troca em limite e pago só pelo critério
D-014). Muda o gatilho, não a lógica.

Fail-closed em três camadas:

1. A unidade systemd está instalada e ativa no Fedora do mantenedor;
   instalar, habilitar, pausar ou desligar continua ato do mantenedor
   (roteiro em ``docs/operations/AUTO_SERVICE.md``).
2. Sem o arquivo de configuração ``auto.json`` ao lado do estado — ou
   com ``"enabled": false`` — o ciclo registra ``disabled`` e não lê
   credencial, não consulta a instância e não envia nada. Configuração
   inválida bloqueia (falha fechado), nunca despacha.
3. Kill switch em duas camadas: arquivo ``PAUSED`` ao lado do estado
   impede despachos novos sem matar a missão em andamento;
   ``systemctl --user stop`` para o serviço na hora (a missão em
   andamento fica registrada no estado para reconciliação somente
   leitura com ``--status``; nunca é reenviada).

Orçamento diário (``auto.json``, relido a cada ciclo): teto de
missões/dia e de tokens/dia (entrada+saída+raciocínio das avaliações
do dia, cache fora da conta) e teto de custo pago/dia com **default
0** — com teto 0, pool gratuito esgotado pausa em vez de cair em pago
da franquia, e missão pedindo modelo pago explicitamente é bloqueada
sem POST. Estouro de qualquer teto pausa a fila com registro no
journal; no dia seguinte o orçamento zera e a fila retoma sozinha
(``PAUSED`` continua valendo se o mantenedor quiser parar de vez).
O teto de custo é portão de entrada: com teto > 0 ainda não atingido,
uma missão paga pelo critério D-014 pode passar e o custo registrado
na avaliação conta para os ciclos seguintes.

Credencial e endpoint: mesmos mecanismos da Fase 1
(``coord_dispatcher_shadow``) — ``systemd-creds`` e ``endpoint.json``
relido a cada ciclo. Log: uma linha JSON por decisão no journal;
decisão repetida (desligado, pausado, bloqueado, orçamento) não
reloga; despacho sempre loga o resumo, sem o texto do resultado.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
import unicodedata
from pathlib import Path
from datetime import date, datetime, timezone
from typing import Any, Callable, Optional, Sequence

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_dispatcher_shadow as shadow  # noqa: E402
import coord_pilot as pilot  # noqa: E402

DEFAULT_INTERVAL_SECONDS = 30.0
CONFIG_NAME = "auto.json"
# Defaults só valem com "enabled": true explícito. O teto diário
# foi calibrado em 27/12/2026 a partir do ciclo BL-098: 6 missões/dia
# apertaram um único ciclo com correções e revisões repetidas. 12 é
# ajuste operacional a rever após mais ciclos, não verdade fechada
# (ver docs/operations/CYCLE_LESSONS_BL098.md). Configuração já
# gravada em auto.json continua valendo sobre o default.
DEFAULT_MAX_MISSIONS_PER_DAY = 12
DEFAULT_MAX_TOKENS_PER_DAY = 500_000
DEFAULT_MAX_PAID_COST_PER_DAY = 0.0
DEFAULT_WORKERS = 1
MAX_WORKERS = 8
DEFAULT_QUESTION_TIMEOUT_SECONDS = 900
MIN_QUESTION_TIMEOUT_SECONDS = 30
DEFAULT_COORDINATOR_AUTO_ANSWER = False
DEFAULT_MAX_AUTO_ANSWERS_PER_CYCLE = 1
DEFAULT_MENTOR_ENABLED = False
DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY = 20
DEFAULT_MENTOR_MAX_TOKENS_PER_DAY = 200_000
DEFAULT_MENTOR_TIMEOUT_SECONDS = 120
DEFAULT_MENTOR_MODEL_REF = "opencode/muse-ember-1.1-free#high"
MENTOR_PAID_CRITERIA = ("pool_esgotado", "avaliacao", "qualidade")
AUTO_ANSWER_RULE_ID = "multiselect_first_offered_option_bounded_v1"
AUTO_ANSWER_STAGES = ("diagnostico", "implementacao", "revisao", "correcao")
# Termos normalizados sem acento: qualquer ocorrência na pergunta/opções
# escala para decisão humana (fail-closed estrutural, sem NLP).
AUTO_ANSWER_RISK_TERMS = (
    "merge", "schema", "trust", "release", "autonomia", "senha",
    "token", "pago", "orcamento", "escopo", "aprovacao", "decisao",
)
_COORDINATOR_PROPOSAL_LOCK = threading.Lock()


def _log(record: dict[str, Any]) -> None:
    print(json.dumps(record, ensure_ascii=False, sort_keys=True),
          flush=True)


def config_path(state_path: str,
                config_file: Optional[str] = None) -> str:
    if config_file:
        return config_file
    return os.path.join(
        os.path.dirname(os.path.abspath(state_path)), CONFIG_NAME)


def validate_mentor_model_ref(value: Any, *,
                              criterion: Any = None,
                              justification: Any = None) -> str:
    """Valida mentor_model_ref: pool gratuito por padrão; Go só com D-014."""
    if value is None or value == "":
        return DEFAULT_MENTOR_MODEL_REF
    if not isinstance(value, str):
        raise disp.DispatchError(
            "auto.json: 'mentor_model_ref' deve ser texto "
            "provider/modelo[#variante] ou null; nada despachado")
    ref = value
    if (not ref or ref != ref.strip()
            or any(ch.isspace() for ch in ref)
            or ref.count("#") > 1 or ref.endswith("#")):
        raise disp.DispatchError(
            "auto.json: 'mentor_model_ref' inválido; esperado "
            "provider/modelo[#variante]; nada despachado")
    try:
        provider, model, _variant = disp._parse_ref(ref)
    except disp.DispatchError as exc:
        raise disp.DispatchError(
            "auto.json: 'mentor_model_ref' inválido "
            f"({exc}); nada despachado") from exc
    if not provider or not model:
        raise disp.DispatchError(
            "auto.json: 'mentor_model_ref' inválido; nada despachado")
    if provider == "opencode-go":
        crit = str(criterion or "").strip()
        just = str(justification or "").strip()
        if crit not in MENTOR_PAID_CRITERIA or not just:
            raise disp.DispatchError(
                "auto.json: 'mentor_model_ref' opencode-go exige D-014 "
                "(mentor_paid_criterion válido + "
                "mentor_paid_justification); use o pool gratuito ou "
                "registre o critério/justificativa; nada despachado")
    return ref


def validate_default_model_ref(value: Any) -> Optional[str]:
    """Valida o modelo padrão global (Nível 2) restrito ao pool gratuito.

    Pago da franquia Go exige critério D-014 por missão (override
    manual no painel) e nunca entra como padrão global. A presença no
    pool gratuito é confirmada de novo contra o catálogo vivo no
    ``select_model`` na hora do despacho; aqui o fail-closed é de
    formato e de provedor pago conhecido.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise disp.DispatchError(
            "auto.json: 'default_model_ref' deve ser texto "
            "provider/modelo[#variante] ou null; nada despachado")
    ref = value
    if (not ref or ref != ref.strip()
            or any(ch.isspace() for ch in ref)
            or ref.count("#") > 1 or ref.endswith("#")):
        raise disp.DispatchError(
            "auto.json: 'default_model_ref' inválido; esperado "
            "provider/modelo[#variante]; nada despachado")
    try:
        provider, model, _variant = disp._parse_ref(ref)
    except disp.DispatchError as exc:
        raise disp.DispatchError(
            "auto.json: 'default_model_ref' inválido "
            f"({exc}); nada despachado") from exc
    if not provider or not model:
        raise disp.DispatchError(
            "auto.json: 'default_model_ref' inválido; esperado "
            "provider/modelo[#variante]; nada despachado")
    if provider == "opencode-go":
        raise disp.DispatchError(
            "auto.json: 'default_model_ref' restrito ao pool gratuito; "
            "pago da franquia Go é bloqueado como padrão (use override "
            "por missão com D-014 no painel); nada despachado")
    return ref


def load_config(state_path: str,
                config_file: Optional[str] = None) -> dict[str, Any]:
    """Configuração do serviço; ausente = desligado (default seguro).

    Arquivo presente mas inválido levanta ``DispatchError``: o ciclo
    bloqueia sem despachar, nunca assume limite por conta própria.
    """
    path = config_path(state_path, config_file)
    if not os.path.exists(path):
        return {
            "enabled": False, "config_present": False,
            "mentor_enabled": DEFAULT_MENTOR_ENABLED,
            "mentor_max_messages_per_day":
                DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY,
            "mentor_max_tokens_per_day": DEFAULT_MENTOR_MAX_TOKENS_PER_DAY,
            "mentor_timeout_seconds": DEFAULT_MENTOR_TIMEOUT_SECONDS,
            "mentor_model_ref": DEFAULT_MENTOR_MODEL_REF,
        }
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        raise disp.DispatchError(
            f"configuração da Fase 2 ilegível ({path}): {exc}; "
            "nada despachado")
    if not isinstance(raw, dict):
        raise disp.DispatchError(
            f"configuração da Fase 2 inválida ({path}): esperado "
            "objeto JSON; nada despachado")
    config: dict[str, Any] = {"config_present": True}
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise disp.DispatchError(
            "auto.json: 'enabled' deve ser true/false; nada despachado")
    config["enabled"] = enabled
    for field, default in (
            ("max_missions_per_day", DEFAULT_MAX_MISSIONS_PER_DAY),
            ("max_tokens_per_day", DEFAULT_MAX_TOKENS_PER_DAY)):
        value = raw.get(field, default)
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 0:
            raise disp.DispatchError(
                f"auto.json: '{field}' deve ser inteiro >= 0; "
                "nada despachado")
        config[field] = value
    paid = raw.get("max_paid_cost_per_day",
                   DEFAULT_MAX_PAID_COST_PER_DAY)
    if isinstance(paid, bool) or not isinstance(paid, (int, float)) \
            or paid < 0:
        raise disp.DispatchError(
            "auto.json: 'max_paid_cost_per_day' deve ser número >= 0; "
            "nada despachado")
    config["max_paid_cost_per_day"] = float(paid)
    proposals = raw.get("coordinator_proposals", False)
    if not isinstance(proposals, bool):
        raise disp.DispatchError(
            "auto.json: 'coordinator_proposals' deve ser true/false; "
            "nada despachado")
    config["coordinator_proposals"] = proposals
    backlog = raw.get("coordinator_backlog")
    if backlog is not None and not isinstance(backlog, str):
        raise disp.DispatchError(
            "auto.json: 'coordinator_backlog' deve ser texto; "
            "nada despachado")
    config["coordinator_backlog"] = backlog
    workers = raw.get("workers", DEFAULT_WORKERS)
    if isinstance(workers, bool) or not isinstance(workers, int) or \
            not 1 <= workers <= MAX_WORKERS:
        raise disp.DispatchError(
            f"auto.json: 'workers' deve ser inteiro 1..{MAX_WORKERS}; "
            "nada despachado")
    config["workers"] = workers
    reserve = raw.get("token_reservation_per_mission")
    if reserve is not None:
        if isinstance(reserve, bool) or not isinstance(reserve, int) or reserve < 0:
            raise disp.DispatchError(
                "auto.json: 'token_reservation_per_mission' deve ser "
                "inteiro >= 0; nada despachado")
    config["token_reservation_per_mission"] = reserve
    question_timeout = raw.get("question_timeout_seconds",
                                DEFAULT_QUESTION_TIMEOUT_SECONDS)
    if isinstance(question_timeout, bool) or \
            not isinstance(question_timeout, int) or \
            question_timeout < MIN_QUESTION_TIMEOUT_SECONDS:
        raise disp.DispatchError(
            "auto.json: 'question_timeout_seconds' deve ser inteiro >= "
            f"{MIN_QUESTION_TIMEOUT_SECONDS}; nada despachado")
    config["question_timeout_seconds"] = question_timeout
    auto_answer = raw.get("coordinator_auto_answer",
                          DEFAULT_COORDINATOR_AUTO_ANSWER)
    if not isinstance(auto_answer, bool):
        raise disp.DispatchError(
            "auto.json: 'coordinator_auto_answer' deve ser true/false; "
            "nada despachado")
    config["coordinator_auto_answer"] = auto_answer
    max_auto = raw.get("max_auto_answers_per_cycle",
                       DEFAULT_MAX_AUTO_ANSWERS_PER_CYCLE)
    if isinstance(max_auto, bool) or not isinstance(max_auto, int) or \
            max_auto < 0:
        raise disp.DispatchError(
            "auto.json: 'max_auto_answers_per_cycle' deve ser inteiro "
            ">= 0; nada despachado")
    config["max_auto_answers_per_cycle"] = max_auto
    stall = raw.get("no_progress_stall_seconds",
                    disp.DEFAULT_NO_PROGRESS_STALL_SECONDS)
    if isinstance(stall, bool) or not isinstance(stall, (int, float)) \
            or stall <= 0:
        raise disp.DispatchError(
            "auto.json: 'no_progress_stall_seconds' deve ser número > 0; "
            "nada despachado")
    config["no_progress_stall_seconds"] = float(stall)
    repeat = raw.get("repeat_threshold", disp.DEFAULT_REPEAT_THRESHOLD)
    if isinstance(repeat, bool) or not isinstance(repeat, int) or \
            repeat < disp.MIN_REPEAT_THRESHOLD:
        raise disp.DispatchError(
            "auto.json: 'repeat_threshold' deve ser inteiro >= "
            f"{disp.MIN_REPEAT_THRESHOLD}; nada despachado")
    config["repeat_threshold"] = repeat
    config["default_model_ref"] = validate_default_model_ref(
        raw.get("default_model_ref"))
    mentor_enabled = raw.get("mentor_enabled", DEFAULT_MENTOR_ENABLED)
    if not isinstance(mentor_enabled, bool):
        raise disp.DispatchError(
            "auto.json: 'mentor_enabled' deve ser true/false; "
            "nada despachado")
    config["mentor_enabled"] = mentor_enabled
    mentor_messages = raw.get("mentor_max_messages_per_day",
                              DEFAULT_MENTOR_MAX_MESSAGES_PER_DAY)
    if isinstance(mentor_messages, bool) or             not isinstance(mentor_messages, int) or mentor_messages < 0:
        raise disp.DispatchError(
            "auto.json: 'mentor_max_messages_per_day' deve ser inteiro "
            ">= 0; nada despachado")
    config["mentor_max_messages_per_day"] = mentor_messages
    mentor_tokens = raw.get("mentor_max_tokens_per_day",
                            DEFAULT_MENTOR_MAX_TOKENS_PER_DAY)
    if isinstance(mentor_tokens, bool) or             not isinstance(mentor_tokens, int) or mentor_tokens < 0:
        raise disp.DispatchError(
            "auto.json: 'mentor_max_tokens_per_day' deve ser inteiro "
            ">= 0; nada despachado")
    config["mentor_max_tokens_per_day"] = mentor_tokens
    mentor_timeout = raw.get("mentor_timeout_seconds",
                             DEFAULT_MENTOR_TIMEOUT_SECONDS)
    if isinstance(mentor_timeout, bool) or             not isinstance(mentor_timeout, int) or mentor_timeout < 1:
        raise disp.DispatchError(
            "auto.json: 'mentor_timeout_seconds' deve ser inteiro >= 1; "
            "nada despachado")
    config["mentor_timeout_seconds"] = mentor_timeout
    mentor_criterion = raw.get("mentor_paid_criterion",
                               raw.get("paid_criterion"))
    mentor_justification = raw.get("mentor_paid_justification",
                                   raw.get("paid_justification"))
    config["mentor_model_ref"] = validate_mentor_model_ref(
        raw.get("mentor_model_ref"), criterion=mentor_criterion,
        justification=mentor_justification)
    return config


def _local_date(value: Any) -> Optional[date]:
    parsed = disp._parse_time(value)
    if parsed is None:
        return None
    return parsed.astimezone().date()


def _tokens_counted(tokens: Any) -> float:
    """Entrada+saída+raciocínio; cache fora (não é consumo novo)."""
    if not isinstance(tokens, dict):
        return 0.0
    total = 0.0
    for field in ("input", "output", "reasoning"):
        value = tokens.get(field)
        if isinstance(value, (int, float)) \
                and not isinstance(value, bool):
            total += value
    return total


def daily_usage(state: dict[str, Any],
                today: Optional[date] = None) -> dict[str, Any]:
    """Uso do dia a partir das avaliações e missões ativas do estado."""
    today = today or datetime.now().astimezone().date()
    missions: set[str] = set()
    tokens = 0.0
    paid_cost = 0.0
    for evaluation in state.get("evaluations", []):
        if _local_date(evaluation.get("dispatched_at")) != today:
            continue
        if evaluation.get("mission_id"):
            missions.add(str(evaluation["mission_id"]))
        tokens += _tokens_counted(evaluation.get("tokens"))
        cost = evaluation.get("cost")
        if isinstance(cost, (int, float)) \
                and not isinstance(cost, bool):
            paid_cost += cost
    for record in state.get("missions", {}).values():
        if record.get("state") in disp.ACTIVE_STATES and \
                _local_date(record.get("dispatched_at")) == today and \
                record.get("mission_id"):
            missions.add(str(record["mission_id"]))
    return {"date": today.isoformat(), "missions": len(missions),
            "tokens": tokens, "paid_cost": paid_cost}


def budget_block(config: dict[str, Any],
                 usage: dict[str, Any]) -> Optional[str]:
    """Motivo do estouro de orçamento, ou None se pode despachar."""
    if usage["missions"] >= config["max_missions_per_day"]:
        return (f"teto de missões do dia atingido "
                f"({usage['missions']}/{config['max_missions_per_day']})")
    if usage["tokens"] >= config["max_tokens_per_day"]:
        return (f"teto de tokens do dia atingido "
                f"({usage['tokens']:.0f}/"
                f"{config['max_tokens_per_day']})")
    paid_cap = float(config.get("max_paid_cost_per_day") or 0)
    if paid_cap > 0 and float(usage.get("paid_cost") or 0) >= paid_cap:
        return (f"teto de custo pago do dia atingido "
                f"({usage.get('paid_cost')}/{paid_cap})")
    return None


def auto_cycle(*, queue_dir: str, state_path: str,
               endpoint: Optional[str] = None,
               endpoint_file: Optional[str] = None,
               credential_file: Optional[str] = None,
               auth_env: Optional[str] = None,
               config_file: Optional[str] = None,
               client_factory: Optional[Callable[..., Any]] = None,
               today: Optional[date] = None,
               dispatch_kwargs: Optional[dict[str, Any]] = None,
               ) -> dict[str, Any]:
    """Um ciclo da Fase 2: no máximo uma missão despachada.

    Ordem das travas: PAUSED → configuração (desligado por padrão) →
    orçamento do dia → credencial/endpoint → ``dispatch_next`` com
    ``allow_paid`` conforme o teto de custo pago. Bloqueio do
    despachante (fila vazia, WIP/UNKNOWN do papel, modelo em
    quarentena) vira registro ``blocked`` sem POST novo além do que o
    próprio ``dispatch_next`` já registrou no estado.
    """
    if os.path.exists(shadow.paused_path(state_path)):
        return {"mode": "auto", "paused": True, "posts": 0,
                "reason": "arquivo PAUSED presente; nenhum despacho "
                          "novo (missão em andamento não é morta)"}
    config = load_config(state_path, config_file)
    if not config["enabled"]:
        return {"mode": "auto", "disabled": True, "posts": 0,
                "reason": "Fase 2 desligada: auto.json ausente ou "
                          "\"enabled\": false; ativação é decisão do "
                          "mantenedor"}
    usage = daily_usage(disp.load_state(state_path), today)
    limits = {field: config[field] for field in (
        "max_missions_per_day", "max_tokens_per_day",
        "max_paid_cost_per_day")}
    blocked_by = budget_block(config, usage)
    if blocked_by:
        return {"mode": "auto", "budget_exceeded": True, "blocked": True,
                "posts": 0, "allow_paid": False,
                "reason": blocked_by + "; fila pausada até o dia "
                                       "seguinte ou novo teto",
                "usage": usage, "limits": limits}
    allow_paid = config["max_paid_cost_per_day"] > 0 and \
        usage["paid_cost"] < config["max_paid_cost_per_day"]
    resolved = shadow.read_endpoint(endpoint=endpoint,
                                    endpoint_file=endpoint_file)
    password = shadow.read_credential(
        credential_file=credential_file, auth_env=auth_env)
    if client_factory is not None:
        client = client_factory(resolved, password)
    else:
        auth = pilot.ExperimentalAuth(
            resolved, password_provider=lambda: password)
        client = pilot.LocalHttpClient(
            resolved, allowed_port=pilot.endpoint_port(resolved),
            allow_write=True, auth=auth)
    try:
        dkw = dict(dispatch_kwargs or {})
        dkw.setdefault("no_progress_stall_seconds",
                       config["no_progress_stall_seconds"])
        dkw.setdefault("repeat_threshold", config["repeat_threshold"])
        outcome = disp.dispatch_next(
            client, queue_dir=queue_dir, state_path=state_path,
            allow_paid=allow_paid, **dkw)
    except disp.DispatchError as exc:
        return {"mode": "auto", "blocked": True, "posts": 0,
                "reason": str(exc), "usage": usage, "limits": limits,
                "allow_paid": allow_paid}
    coordinator_note = None
    if config.get("coordinator_proposals") and \
            outcome.get("state") == "COMPLETED":
        # Fase 3 em modo proposta: gera e grava a proposta da
        # próxima missão; nunca enfileira sozinha aqui.
        with _COORDINATOR_PROPOSAL_LOCK:
            try:
                import coord_coordinator as coordinator
                backlog = config.get("coordinator_backlog") or os.path.join(
                    outcome.get("worktree") or "", "docs", "operations",
                    "BACKLOG.md")
                proposal = coordinator.propose_next(
                    backlog_path=backlog, state_path=state_path,
                    queue_dir=queue_dir,
                    source_mission_id=outcome.get("mission_id"),
                    seat_worktrees=True)
                coordinator.write_proposal(state_path, proposal)
                coordinator_note = {
                    "action": proposal.get("action"),
                    "item_id": proposal.get("item_id"),
                    "stage": proposal.get("stage"),
                    "proposal_file": proposal.get("proposal_file"),
                    "reason": proposal.get("reason"),
                }
            except Exception as exc:  # proposta não derruba o despacho
                coordinator_note = {
                    "action": "error",
                    "reason": f"{type(exc).__name__}: {exc}"}
    record = {
        "mode": "auto", "dispatched": True,
        "mission_id": outcome.get("mission_id"),
        "state": outcome.get("state"),
        "agent": outcome.get("agent"),
        "model_ref": (outcome.get("model") or {}).get("ref"),
        "attempts_used": outcome.get("attempts_used"),
        "block_reason": outcome.get("block_reason"),
        "usage_before": usage, "limits": limits,
        "allow_paid": allow_paid,
        "result_file": outcome.get("result_file"),
        "coordinator": coordinator_note,
    }
    return record


def _decision_key(record: dict[str, Any]) -> str:
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True,
                         default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def expire_questions_safe(state_path: str,
                          config: dict[str, Any]) -> list[dict[str, Any]]:
    """Expira perguntas pendentes sem deixar erro de rede derrubar o ciclo."""
    try:
        import coord_question_bridge as question_bridge
        timeout = config.get("question_timeout_seconds",
                             DEFAULT_QUESTION_TIMEOUT_SECONDS)
        return question_bridge.expire_questions(state_path, timeout) or []
    except Exception:
        return []


def _auto_answer_norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in text
                   if not unicodedata.combining(ch)).lower()


def _iter_texts(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_texts(item)


def _question_risk_term(question: dict[str, Any]) -> Optional[str]:
    texts = [
        str(question.get("title") or ""),
        str(question.get("description") or ""),
    ]
    texts.extend(_iter_texts(question.get("metadata")))
    for field in question.get("fields") or []:
        if not isinstance(field, dict):
            continue
        texts.append(str(field.get("label") or ""))
        texts.append(str(field.get("description") or ""))
        for option in field.get("options") or []:
            if isinstance(option, dict):
                texts.append(str(option.get("label") or ""))
                texts.append(str(option.get("value") or ""))
            else:
                texts.append(str(option))
    joined = " ".join(_auto_answer_norm(text) for text in texts)
    for term in AUTO_ANSWER_RISK_TERMS:
        if term in joined:
            return term
    return None


def evaluate_auto_answer(question: dict[str, Any],
                         record: Any) -> dict[str, Any]:
    """Avaliação estrutural fail-closed de uma pergunta (AUTO-12).

    Só aceita formulário cujos campos obrigatórios são ``multiselect`` com
    opções oferecidas pelo próprio form, em missão ``question_policy=allow``
    + ``question_auto_answer=bounded`` + etapa/cycle previstos no
    coordenador e sem termos de risco. ``custom=true`` é aceito no campo
    desde que a resposta escolhida seja exatamente uma opção oferecida
    (texto livre/custom nunca é selecionado pelo resolvedor). A escolha é
    determinística e conservadora: primeira opção oferecida de cada campo
    obrigatório; qualquer dúvida retorna ok=False e escala humana.
    """
    def reject(reason: str) -> dict[str, Any]:
        return {"ok": False, "reason": reason}

    if not isinstance(question, dict):
        return reject("pergunta inválida")
    if not isinstance(record, dict):
        return reject("missão sem registro")
    if question.get("mission_id") and \
            question.get("mission_id") != record.get("mission_id"):
        return reject("pergunta de outra missão")
    if record.get("state") not in ("RUNNING", "DISPATCHING"):
        return reject(f"missão não está ativa ({record.get('state')})")
    if record.get("question_policy") != "allow":
        return reject("question_policy não é allow")
    if record.get("question_auto_answer") != "bounded":
        return reject("question_auto_answer não é bounded")
    coordinator = record.get("coordinator")
    if not isinstance(coordinator, dict):
        return reject("missão sem coordinator")
    stage = coordinator.get("stage")
    if stage not in AUTO_ANSWER_STAGES:
        return reject(f"coordinator.stage fora da etapa prevista ({stage!r})")
    cycle_id = coordinator.get("cycle_id")
    if not isinstance(cycle_id, str) or not cycle_id.strip():
        return reject("coordinator.cycle_id ausente")
    metadata = question.get("metadata")
    if isinstance(metadata, dict):
        q_stage = metadata.get("stage") or metadata.get("coordinator_stage")
        if q_stage is not None and q_stage != stage:
            return reject(
                f"etapa da pergunta ({q_stage!r}) diverge de "
                f"coordinator.stage ({stage!r})")
    risk = _question_risk_term(question)
    if risk is not None:
        return reject(f"termo de risco na pergunta/opções: {risk}")
    fields = question.get("fields")
    if not isinstance(fields, list) or not fields:
        return reject("form sem campos")
    answer: dict[str, Any] = {}
    selected_options: list[dict[str, Any]] = []
    for field in fields:
        if not isinstance(field, dict):
            return reject("campo de form inválido")
        field_id = field.get("id")
        if not isinstance(field_id, str) or not field_id.strip():
            return reject("campo sem id")
        if field.get("type") != "multiselect":
            return reject(f"campo {field_id} não é multiselect")
        # custom=true pode existir no form real; a escolha abaixo continua
        # sendo a primeira opção oferecida e o bloco offered_by_field
        # garante que nenhum texto custom/livre seja respondido.
        options = field.get("options")
        if not isinstance(options, list) or not options:
            return reject(f"campo {field_id} sem opções oferecidas")
        clean_options: list[dict[str, str]] = []
        seen: set[str] = set()
        for option in options:
            if not isinstance(option, dict):
                return reject(f"opção inválida em {field_id}")
            value = option.get("value")
            if not isinstance(value, str) or not value.strip():
                return reject(f"opção sem valor em {field_id}")
            if value in seen:
                return reject(f"opção duplicada em {field_id}")
            seen.add(value)
            label = option.get("label")
            clean_options.append({
                "value": value,
                "label": str(label if label is not None else value),
            })
        if field.get("required", True) is False:
            continue
        chosen = clean_options[0]
        answer[field_id] = [chosen["value"]]
        selected_options.append({
            "field_id": field_id,
            "value": chosen["value"],
            "label": chosen["label"],
        })
    if not answer:
        return reject("form sem campo obrigatório respondível")
    import coord_question_bridge as bridge_mod
    validation = bridge_mod.validate_answer({"fields": fields}, answer)
    if not validation.get("ok"):
        return reject(
            f"validate_answer recusou: {validation.get('error')}")
    normalized_answer = validation["answer"]
    # Garante que toda resposta é exatamente uma opção oferecida.
    offered_by_field = {
        str(field.get("id")): {
            str(option.get("value")) for option in field.get("options") or []
            if isinstance(option, dict)
        }
        for field in fields
    }
    for field_id, values in normalized_answer.items():
        if not isinstance(values, list) or len(values) != 1 or \
                values[0] not in offered_by_field.get(field_id, set()):
            return reject(f"resposta fora das opções oferecidas em {field_id}")
    return {
        "ok": True,
        "rule_id": AUTO_ANSWER_RULE_ID,
        "answer": normalized_answer,
        "selected_options": selected_options,
        "cycle_id": cycle_id.strip(),
        "stage": stage,
    }


def _auto_answer_paused(state_path: str) -> bool:
    path = Path(state_path).expanduser().resolve()
    directory = path.parent
    candidates = [directory / "PAUSED"]
    if directory.name == "dispatcher":
        candidates.append(directory.parent / "PAUSED")
    return any(candidate.exists() for candidate in candidates)


def _auto_answer_audit_path(state_path: str) -> Path:
    path = Path(state_path).expanduser().resolve()
    directory = path.parent
    if directory.name == "dispatcher":
        directory = directory.parent
    return directory / "approvals.jsonl"


def _append_auto_answer_audit(state_path: str,
                              record: dict[str, Any]) -> Optional[str]:
    path = _auto_answer_audit_path(state_path)
    try:
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False,
                                    sort_keys=True) + "\n")
        return None
    except OSError as exc:
        return str(exc)


def _rollback_auto_answer_count(state_path: str, cycle_id: str) -> None:
    try:
        with disp._state_lock(state_path):
            fresh = disp.load_state(state_path)
            counts = fresh.get("auto_answer_counts")
            if not isinstance(counts, dict):
                return
            used = counts.get(cycle_id, 0)
            if isinstance(used, int) and not isinstance(used, bool) and \
                    used > 0:
                counts[cycle_id] = used - 1
                fresh["auto_answer_counts"] = counts
                disp._write_state_raw(state_path, fresh)
    except Exception:
        pass


def _reserve_auto_answer(state_path: str, question: dict[str, Any],
                         config: dict[str, Any]
                         ) -> tuple[Optional[dict[str, Any]],
                                    dict[str, Any]]:
    """Revalida e reserva a vaga do ciclo sob o lock do estado."""
    with disp._state_lock(state_path):
        if _auto_answer_paused(state_path):
            return None, {"ok": False, "reason": "PAUSED presente"}
        fresh = disp.load_state(state_path)
        record = (fresh.get("missions") or {}).get(
            question.get("mission_id"))
        evaluation = evaluate_auto_answer(question, record)
        if not evaluation.get("ok"):
            return None, evaluation
        limit = config.get("max_auto_answers_per_cycle",
                           DEFAULT_MAX_AUTO_ANSWERS_PER_CYCLE)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            limit = 0
        counts = fresh.get("auto_answer_counts")
        if not isinstance(counts, dict):
            counts = {}
        cycle_id = evaluation["cycle_id"]
        used = counts.get(cycle_id, 0)
        if isinstance(used, bool) or not isinstance(used, int) or used < 0:
            used = 0
        if used >= limit:
            return None, {
                "ok": False,
                "reason": (f"limite max_auto_answers_per_cycle atingido "
                           f"({used}/{limit}) no ciclo {cycle_id}"),
            }
        counts[cycle_id] = used + 1
        fresh["auto_answer_counts"] = counts
        disp._write_state_raw(state_path, fresh)
        return evaluation, {"ok": True}


def auto_answer_questions(state_path: str, config: dict[str, Any], *,
                          bridge: Any = None,
                          now: Optional[datetime] = None
                          ) -> list[dict[str, Any]]:
    """Responde perguntas elegíveis do AUTO-12 antes do timeout.

    Fail-closed: flag desligada, PAUSED, missão sem opt-in bounded,
    etapa fora do coordenador, termos de risco, campo livre/custom ou
    limite do ciclo esgotado nunca são respondidos e caem no fluxo
    humano/timeout existente. A missão permanece RUNNING (sem interrupt).
    """
    if not config.get("coordinator_auto_answer", False):
        return []
    if _auto_answer_paused(state_path):
        return []
    if bridge is None:
        import coord_question_bridge as bridge
    try:
        pending = bridge.collect_pending_questions(state_path, now=now)
    except Exception:
        return []
    results: list[dict[str, Any]] = []
    for question in pending:
        if _auto_answer_paused(state_path):
            break
        evaluation, reservation = _reserve_auto_answer(
            state_path, question, config)
        if evaluation is None:
            continue
        cycle_id = evaluation["cycle_id"]
        answer = evaluation["answer"]
        if _auto_answer_paused(state_path):
            _rollback_auto_answer_count(state_path, cycle_id)
            break
        try:
            bridge.reply_form(state_path, question.get("session_id"),
                              question.get("form_id"), answer)
        except Exception as exc:
            _rollback_auto_answer_count(state_path, cycle_id)
            results.append({
                "ok": False,
                "mission_id": question.get("mission_id"),
                "cycle_id": cycle_id,
                "session_id": question.get("session_id"),
                "form_id": question.get("form_id"),
                "rule_id": evaluation["rule_id"],
                "error": f"{type(exc).__name__}: {exc}",
            })
            continue
        audit_record = {
            "action": "auto_answer_question",
            "authorized_by": "coordenador",
            "rule_id": evaluation["rule_id"],
            "mission_id": question.get("mission_id"),
            "cycle_id": cycle_id,
            "stage": evaluation["stage"],
            "session_id": question.get("session_id"),
            "form_id": question.get("form_id"),
            "question": {
                "title": question.get("title"),
                "description": question.get("description"),
                "fields": question.get("fields") or [],
            },
            "answer": answer,
            "selected_options": evaluation["selected_options"],
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        audit_error = _append_auto_answer_audit(state_path, audit_record)
        try:
            bridge.forget_question_wait(
                state_path, question.get("session_id"),
                question.get("form_id"))
        except Exception:
            pass
        results.append({
            "ok": True,
            "mission_id": question.get("mission_id"),
            "cycle_id": cycle_id,
            "session_id": question.get("session_id"),
            "form_id": question.get("form_id"),
            "rule_id": evaluation["rule_id"],
            "answer": answer,
            "audit_error": audit_error,
        })
    return results


def auto_answer_questions_safe(state_path: str,
                               config: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        return auto_answer_questions(state_path, config)
    except Exception:
        return []


def _question_event_log(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "mode": "auto",
        "question_auto_answered": bool(result.get("ok")),
        "mission_id": result.get("mission_id"),
        "cycle_id": result.get("cycle_id"),
        "session_id": result.get("session_id"),
        "form_id": result.get("form_id"),
        "rule_id": result.get("rule_id"),
        "answer": result.get("answer"),
        "error": result.get("error") or result.get("audit_error"),
    }


def pool_eligible_missions(queue_dir: str, state: dict[str, Any],
                            state_path: str) -> list[dict[str, Any]]:
    """Com pool de assentos, só despacha missões em worktrees worker-N.

    A fila histórica (worktree no repo principal ou em produto-*) fica
    preservada, mas nunca é despachada pelo pool: AUTO-11 exige que
    cada missão rode na worktree de um assento.
    """
    import coord_seat_worktrees as seat_worktrees
    root = seat_worktrees.worktree_root(state_path).resolve()
    selected = []
    for mission in disp.eligible_missions(disp.load_queue(queue_dir), state):
        try:
            worktree = Path(str(mission.get("worktree") or "")).resolve()
        except Exception:
            continue
        if worktree.parent != root or not re.fullmatch(
                r"worker-\d+", worktree.name):
            continue
        selected.append(mission)
    return selected


def _run_pool(*, workers: int, interval_seconds: float,
              max_cycles: Optional[int],
              sleep: Callable[[float], None],
              log: Callable[[dict[str, Any]], None],
              should_stop: Optional[Callable[[], bool]],
              **cycle_kwargs: Any) -> int:
    """Loop com pool de assentos: até N despachos simultâneos."""
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    state_path = cycle_kwargs.get("state_path", disp.DEFAULT_STATE)
    queue_dir = cycle_kwargs.get("queue_dir", disp.DEFAULT_QUEUE)
    today = cycle_kwargs.get("today")
    completed = 0
    blocked_cycles = 0
    logged_keys: set[str] = set()
    inflight: dict[Any, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        while max_cycles is None or completed < max_cycles:
            if should_stop is not None and should_stop():
                log({"mode": "auto", "stopped": True, "posts": 0})
                return 0
            # kill switch / configuração relidos a cada rodada
            try:
                if os.path.exists(shadow.paused_path(state_path)):
                    record = {"mode": "auto", "paused": True, "posts": 0,
                              "reason": "arquivo PAUSED presente; nenhum "
                                        "despacho novo"}
                else:
                    config = load_config(
                        state_path, cycle_kwargs.get("config_file"))
                    if not config["enabled"]:
                        record = {"mode": "auto", "disabled": True,
                                  "posts": 0,
                                  "reason": "Fase 2 desligada"}
                    else:
                        record = None
            except (disp.DispatchError, OSError, ValueError) as exc:
                record = {"mode": "auto", "blocked": True, "posts": 0,
                          "reason": str(exc)}
            if record is not None:
                key = _decision_key(record)
                if key not in logged_keys:
                    log(record)
                    logged_keys.add(key)
                blocked_cycles += 1
                if max_cycles is not None and blocked_cycles >= max_cycles:
                    break
                sleep(interval_seconds)
                continue
            for answered in auto_answer_questions_safe(state_path, config):
                log(_question_event_log(answered))
            for expired in expire_questions_safe(state_path, config):
                log({"mode": "auto", "question_expired": True,
                     "mission_id": expired.get("mission_id"),
                     "session_id": expired.get("session_id"),
                     "form_id": expired.get("form_id"),
                     "state": (expired.get("close_result") or {}).get(
                         "state") if isinstance(
                             expired.get("close_result"), dict) else None,
                     "escalation_file": expired.get("escalation_file"),
                     "errors": expired.get("errors") or []})
            try:
                import coord_seat_worktrees as _seat_worktrees
                _seat_worktrees.reconcile_orphan_leases(
                    state_path, min_age_seconds=120.0, apply=True)
            except Exception:
                pass
            try:
                state = disp.load_state(state_path)
                pending = pool_eligible_missions(
                    queue_dir, state, state_path)
            except (disp.DispatchError, OSError, ValueError) as exc:
                pending = []
                state = {"missions": {}, "evaluations": [],
                         "model_limits": {}}
                error_reason = str(exc)
            else:
                error_reason = None
            inflight_missions = {}
            for mission in inflight.values():
                inflight_missions[mission["mission_id"]] = mission
            extra_active = list(inflight_missions.values())
            usage = daily_usage(state, today)
            limits = {field: config[field] for field in (
                "max_missions_per_day", "max_tokens_per_day",
                "max_paid_cost_per_day")}
            blocked_reason = error_reason
            if blocked_reason is None:
                blocked_reason = budget_block(config, usage)
            if blocked_reason is None:
                remaining = config["max_missions_per_day"] - usage["missions"]
                slots = max(0, workers - len(inflight))
                slots = min(slots, remaining)
                if slots > 0 and config["max_tokens_per_day"] > 0:
                    reserve = config.get("token_reservation_per_mission")
                    if reserve is None:
                        reserve = max(
                            1, config["max_tokens_per_day"] //
                            max(1, config["max_missions_per_day"]))
                    reserved_tokens = len(inflight) * reserve
                    token_remaining = (config["max_tokens_per_day"]
                                       - usage["tokens"] - reserved_tokens)
                    if reserve > 0 and token_remaining < reserve:
                        blocked_reason = (
                            "orçamento de tokens reservado para missões "
                            "em voo; aguardando avaliação")
                        slots = 0
                    elif reserve > 0:
                        slots = min(slots, max(1, int(token_remaining // reserve)))
            else:
                slots = 0
            selected = []
            skipped_reasons = []
            if slots > 0:
                for mission in pending:
                    if len(selected) >= slots:
                        break
                    mid = mission["mission_id"]
                    if mid in inflight_missions:
                        continue
                    conflict = (disp.wip_conflict(
                        state, mission, extra_active) or
                        disp.path_lock_conflict(
                            state, mission, extra_active))
                    if conflict:
                        skipped_reasons.append(conflict)
                        continue
                    selected.append(mission)
                    extra_active.append(mission)
                    inflight_missions[mid] = mission
            for mission in selected:
                dkw = dict(cycle_kwargs.get("dispatch_kwargs") or {})
                dkw["mission_id"] = mission["mission_id"]
                kwargs = dict(cycle_kwargs)
                kwargs["dispatch_kwargs"] = dkw
                future = executor.submit(auto_cycle, **kwargs)
                inflight[future] = mission
            if not inflight:
                if selected:
                    continue
                reason = blocked_reason
                if reason is None:
                    if skipped_reasons:
                        reason = skipped_reasons[0]
                    elif pending:
                        reason = "assentos ocupados; aguardando conclusão"
                    else:
                        reason = "nenhuma missão pendente na fila"
                record = {"mode": "auto", "blocked": True, "posts": 0,
                          "reason": reason, "usage": usage,
                          "limits": limits}
                key = _decision_key(record)
                if key not in logged_keys:
                    log(record)
                    logged_keys.add(key)
                blocked_cycles += 1
                if max_cycles is not None and blocked_cycles >= max_cycles:
                    break
                sleep(interval_seconds)
                continue
            done, _ = wait(inflight, timeout=1.0,
                           return_when=FIRST_COMPLETED)
            if not done:
                continue
            for future in done:
                mission = inflight.pop(future)
                try:
                    result = future.result()
                except Exception as exc:
                    result = {"mode": "auto", "blocked": True,
                              "mission_id": mission["mission_id"],
                              "posts": 0,
                              "reason": f"{type(exc).__name__}: {exc}"}
                key = _decision_key(result)
                if result.get("dispatched") or key not in logged_keys:
                    log(result)
                    logged_keys.add(key)
                completed += 1
                blocked_cycles = 0
                if max_cycles is not None and completed >= max_cycles:
                    break
    return 0


def run_loop(*, interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
             max_cycles: Optional[int] = None,
             sleep: Callable[[float], None] = time.sleep,
             log: Callable[[dict[str, Any]], None] = _log,
             should_stop: Optional[Callable[[], bool]] = None,
             **cycle_kwargs: Any) -> int:
    """Loop da fila: despachou, segue já para a próxima; senão espera.

    Decisão repetida sem despacho não reloga (anti-spam do journal).
    ``systemctl --user stop`` (SIGTERM) encerra o processo na hora,
    inclusive no meio de um despacho — o estado registra a missão
    para reconciliação, sem reenvio.
    """
    if interval_seconds <= 0:
        raise disp.DispatchError("--interval-seconds deve ser positivo")
    try:
        _cfg = load_config(
            cycle_kwargs.get("state_path", disp.DEFAULT_STATE),
            cycle_kwargs.get("config_file"))
        _workers = int(_cfg.get("workers", DEFAULT_WORKERS)) \
            if _cfg.get("enabled") else 1
    except Exception:
        _workers = 1
    if _workers > 1:
        return _run_pool(
            workers=_workers, interval_seconds=interval_seconds,
            max_cycles=max_cycles, sleep=sleep, log=log,
            should_stop=should_stop, **cycle_kwargs)
    last_key: Optional[str] = None
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        if should_stop is not None and should_stop():
            log({"mode": "auto", "stopped": True, "posts": 0})
            return 0
        try:
            state_path = cycle_kwargs.get("state_path", disp.DEFAULT_STATE)
            config_now = load_config(
                state_path, cycle_kwargs.get("config_file"))
            if config_now.get("enabled") and not os.path.exists(
                    shadow.paused_path(state_path)):
                for answered in auto_answer_questions_safe(
                        state_path, config_now):
                    log(_question_event_log(answered))
                for expired in expire_questions_safe(state_path,
                                                      config_now):
                    log({"mode": "auto", "question_expired": True,
                         "mission_id": expired.get("mission_id"),
                         "session_id": expired.get("session_id"),
                         "form_id": expired.get("form_id"),
                         "escalation_file": expired.get(
                             "escalation_file")})
        except Exception:
            pass
        try:
            record = auto_cycle(**cycle_kwargs)
        except (disp.DispatchError, OSError, ValueError) as exc:
            record = {"mode": "auto", "blocked": True, "posts": 0,
                      "reason": str(exc)}
        key = _decision_key(record)
        if record.get("dispatched") or key != last_key:
            log(record)
            last_key = key
        cycles += 1
        if max_cycles is not None and cycles >= max_cycles:
            break
        if not record.get("dispatched"):
            sleep(interval_seconds)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fila autônoma do despachante (Fase 2, D-016): "
                    "desligada sem auto.json com \"enabled\": true")
    parser.add_argument("--endpoint",
                        help="http://127.0.0.1:<porta> fixo da instância")
    parser.add_argument("--endpoint-file",
                        default=shadow.DEFAULT_ENDPOINT_FILE,
                        help="arquivo com o endpoint atual da instância "
                             "(relido a cada ciclo)")
    parser.add_argument("--credential-file",
                        help="arquivo 0600 com a senha da instância "
                             "(default: $CREDENTIALS_DIRECTORY/"
                             f"{shadow.CREDENTIAL_NAME})")
    parser.add_argument("--auth-env", metavar="NOME",
                        help="variável com a senha (só teste manual)")
    parser.add_argument("--queue-dir", default=disp.DEFAULT_QUEUE)
    parser.add_argument("--state", default=disp.DEFAULT_STATE)
    parser.add_argument("--config",
                        help="auto.json da Fase 2 (default: ao lado "
                             "do estado); ausente = desligado")
    parser.add_argument("--interval-seconds", type=float,
                        default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--once", action="store_true",
                        help="um único ciclo e sai (validação manual; "
                             "respeita desligado/PAUSED/orçamento)")
    args = parser.parse_args(argv)
    try:
        return run_loop(
            interval_seconds=args.interval_seconds,
            max_cycles=1 if args.once else None,
            queue_dir=args.queue_dir, state_path=args.state,
            endpoint=args.endpoint, endpoint_file=args.endpoint_file,
            credential_file=args.credential_file,
            auth_env=args.auth_env, config_file=args.config)
    except disp.DispatchError as exc:
        _log({"mode": "auto", "blocked": True, "posts": 0,
              "reason": str(exc)})
        return 2
    except KeyboardInterrupt:
        _log({"mode": "auto", "stopped": True, "posts": 0})
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
