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
import sys
import time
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


def _log(record: dict[str, Any]) -> None:
    print(json.dumps(record, ensure_ascii=False, sort_keys=True),
          flush=True)


def config_path(state_path: str,
                config_file: Optional[str] = None) -> str:
    if config_file:
        return config_file
    return os.path.join(
        os.path.dirname(os.path.abspath(state_path)), CONFIG_NAME)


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
        return {"mode": "auto", "budget_exceeded": True, "posts": 0,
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
        outcome = disp.dispatch_next(
            client, queue_dir=queue_dir, state_path=state_path,
            allow_paid=allow_paid, **(dispatch_kwargs or {}))
    except disp.DispatchError as exc:
        return {"mode": "auto", "blocked": True, "posts": 0,
                "reason": str(exc), "usage": usage, "limits": limits,
                "allow_paid": allow_paid}
    coordinator_note = None
    if config.get("coordinator_proposals") and \
            outcome.get("state") == "COMPLETED":
        # Fase 3 em modo proposta: gera e grava a proposta da
        # próxima missão; nunca enfileira sozinha aqui.
        try:
            import coord_coordinator as coordinator
            backlog = config.get("coordinator_backlog") or os.path.join(
                outcome.get("worktree") or "", "docs", "operations",
                "BACKLOG.md")
            proposal = coordinator.propose_next(
                backlog_path=backlog, state_path=state_path,
                queue_dir=queue_dir,
                source_mission_id=outcome.get("mission_id"))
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
    last_key: Optional[str] = None
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        if should_stop is not None and should_stop():
            log({"mode": "auto", "stopped": True, "posts": 0})
            return 0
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
