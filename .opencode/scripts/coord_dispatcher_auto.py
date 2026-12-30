#!/usr/bin/env python3
"""Serviço de fila autônoma do despachante (Fase 2 da visão do
aprovador, D-016) — preparado DESLIGADO.

Quando ativado pelo mantenedor, vigia a fila por polling curto e
despacha uma missão por vez reusando ``dispatch_next`` como está
(WIP 1 por papel, quarentena/cooldown, UNKNOWN nunca reenviado nem
fechado automaticamente, troca em limite e pago só pelo critério
D-014). Muda o gatilho, não a lógica.

Desligado por padrão, em três camadas:

1. A unidade systemd não vem instalada nem habilitada; instalar e
   habilitar é o ato de ativação do mantenedor (roteiro em
   ``docs/operations/AUTO_SERVICE.md``).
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
from pathlib import Path
from datetime import date, datetime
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
        return {"enabled": False, "config_present": False}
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
