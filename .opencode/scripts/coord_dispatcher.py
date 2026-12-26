#!/usr/bin/env python3
"""Despachante mínimo da automação (P1.3): fila local -> sessão certa.

Gatilho **manual** (sem daemon): lê missões JSON de um diretório local no
Fedora, valida destinatário/escopo/modelo **antes de qualquer POST**,
cria a sessão na worktree da missão com o kernel entregue no prompt,
coleta evidências e grava o registro de avaliação da D-014 ao fim
(modelo, custo, tokens, sucesso/falha, retrabalho).

Reutiliza as peças provadas: pool vivo da P1.1 (``coord_model_pool``),
criação de sessão/prompt/evidências da P1.2 (mesmos endpoints, id de
prompt ``msg_...``, estado persistido antes de cada POST) e as
primitivas do piloto (``coord_pilot``: cliente restrito a 127.0.0.1,
``--auth-env``). Seleção de modelo: gratuito do pool primeiro; pago da
franquia Go só com critério da D-014 registrado na missão
(``pool_esgotado`` | ``avaliacao`` | ``qualidade`` + justificativa);
consumo extraordinário além da assinatura nunca é selecionado.

Garantias:

- Sem ``--dispatch-next`` é somente leitura (dry-run): nenhum POST.
- Divergência de destinatário, escopo, worktree, modelo ou autorização
  bloqueia **sem enviar** e fica registrada no estado.
- WIP 1 por agente: missão em andamento/UNKNOWN do mesmo agente bloqueia
  novo despacho para ele.
- Ambiguidade em POST vira ``UNKNOWN`` persistido; nunca reenvio cego.
  ``--status`` reconcilia somente com GET.
- Estado numa fonte única local (JSON 0600): missões + avaliações.
- Merge/schema/TRUST/release continuam só com autorização do mantenedor;
  o despachante não mergeia nada.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import coord_model_pool as pool_mod  # noqa: E402
import coord_pilot as pilot  # noqa: E402

KERNEL_REL = "docs/operations/AGENT_KERNEL.md"
AGENT_ID = "build"  # agente OpenCode das sessões; papel vai no prompt/estado
ROLES = {"A", "B", "C", "D", "E", "S", "coordenador"}
PAID_CRITERIA = {"pool_esgotado", "avaliacao", "qualidade"}
ACTIVE_STATES = {"DISPATCHING", "RUNNING", "UNKNOWN", "RESULT_NOT_OBSERVED"}
DEFAULT_QUEUE = os.path.expanduser("~/.local/state/better-talker/queue")
DEFAULT_STATE = os.path.expanduser(
    "~/.local/state/better-talker/dispatcher/state.json")
_MISSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,80}$")


class DispatchError(Exception):
    """Bloqueio explícito; nunca vira fallback silencioso."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _data(payload: Any) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else {}


def _get(client: Any, path: str) -> dict[str, Any]:
    status, payload = client.request("GET", path)
    if status != 200:
        raise DispatchError(f"GET {path} falhou: HTTP {status}")
    return payload


def _error_summary(response: Any) -> Optional[str]:
    if not isinstance(response, dict):
        return None
    parts = []
    for key in ("_tag", "name", "message", "error"):
        value = response.get(key)
        if isinstance(value, str) and value:
            parts.append(f"{key}={value}")
    if not parts:
        return None
    return "; ".join(parts)[:500]


# ---------------------------------------------------------------- fila

def load_queue(queue_dir: str) -> list[dict[str, Any]]:
    """Missões *.json do diretório local, ordenadas por nome de arquivo."""
    if not os.path.isdir(queue_dir):
        raise DispatchError(f"diretório da fila inexistente: {queue_dir}")
    missions = []
    for name in sorted(os.listdir(queue_dir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(queue_dir, name)
        try:
            with open(path, encoding="utf-8") as handle:
                mission = json.load(handle)
        except (OSError, ValueError) as exc:
            raise DispatchError(f"missão inválida em {name}: {exc}") from exc
        if not isinstance(mission, dict):
            raise DispatchError(f"missão inválida em {name}: esperado objeto")
        mission["_queue_file"] = name
        missions.append(mission)
    return missions


def validate_mission(mission: dict[str, Any]) -> dict[str, Any]:
    """Valida o formato da missão; divergência bloqueia antes de POST."""
    def text(field: str) -> str:
        value = mission.get(field)
        if not isinstance(value, str) or not value.strip():
            raise DispatchError(f"campo obrigatório ausente/vazio: {field}")
        return value.strip()

    mission_id = text("mission_id")
    if not _MISSION_ID_RE.match(mission_id):
        raise DispatchError(f"mission_id inválido: {mission_id!r}")
    role = text("agent")
    if role not in ROLES:
        raise DispatchError(
            f"agente/papel desconhecido: {role!r} (esperado {sorted(ROLES)})")
    worktree = os.path.abspath(text("worktree"))
    if not os.path.isdir(worktree):
        raise DispatchError(f"worktree inexistente: {worktree}")
    kernel_path = os.path.join(worktree, KERNEL_REL)
    if not os.path.isfile(kernel_path):
        raise DispatchError(f"kernel ausente na worktree: {kernel_path}")
    profile = mission.get("permission_profile", "read_only")
    if profile not in ("read_only", "declared"):
        raise DispatchError(f"permission_profile desconhecido: {profile!r}")
    permissions = None
    if profile == "declared":
        permissions = mission.get("permissions")
        if not isinstance(permissions, list) or not permissions or \
                permissions[0] != {"action": "*", "resource": "*",
                                   "effect": "deny"}:
            raise DispatchError(
                "perfil 'declared' exige permissions começando com "
                "deny *; sem isso, nada é enviado")
        for rule in permissions:
            if not isinstance(rule, dict) or \
                    set(rule) != {"action", "resource", "effect"} or \
                    rule["effect"] not in ("allow", "deny", "ask"):
                raise DispatchError(f"regra de permissão inválida: {rule!r}")
    model_ref = mission.get("model_ref")
    if model_ref is not None and not isinstance(model_ref, str):
        raise DispatchError("model_ref deve ser texto ou ausente")
    return {
        "mission_id": mission_id,
        "agent": role,
        "worktree": worktree,
        "scope": text("scope"),
        "instructions": text("instructions"),
        "task_type": text("task_type"),
        "authorization_reference": text("authorization_reference"),
        "model_ref": model_ref,
        "paid_criterion": mission.get("paid_criterion"),
        "paid_justification": mission.get("paid_justification"),
        "permission_profile": profile,
        "permissions": permissions,
        "queue_file": mission.get("_queue_file"),
    }


def permission_policy(mission: dict[str, Any]) -> list[dict[str, str]]:
    if mission["permission_profile"] == "declared":
        return mission["permissions"]
    worktree = mission["worktree"]
    return [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": "question", "resource": "*", "effect": "allow"},
        {"action": "read", "resource": worktree, "effect": "allow"},
        {"action": "read", "resource": os.path.join(worktree, "*"),
         "effect": "allow"},
    ]


# ------------------------------------------------------------- modelos

def _catalog_rows(catalog: Any) -> list[dict[str, Any]]:
    rows = catalog.get("data") if isinstance(catalog, dict) else catalog
    if not isinstance(rows, list):
        raise DispatchError("catálogo inválido: esperado envelope 'data'")
    return [r for r in rows if isinstance(r, dict)]


def _parse_ref(ref: str) -> tuple[str, str, str]:
    base, _, variant = ref.partition("#")
    provider, _, model = base.partition("/")
    if not provider or not model:
        raise DispatchError(f"model_ref inválido: {ref!r}")
    return provider, model, variant or "none"


def select_model(mission: dict[str, Any], catalog: Any) -> dict[str, Any]:
    """Gratuito do pool primeiro; pago da franquia só com critério D-014."""
    live = pool_mod.build_pool(catalog, observed_at=_now())
    pool = live["pool"]
    wanted = mission.get("model_ref")
    if wanted is None:
        if not pool:
            raise DispatchError(
                "pool gratuito vazio no catálogo vivo; sem seleção "
                "automática de pago — registre model_ref + critério D-014")
        entry = pool[0]
        return {**entry, "selection": "pool_free_first"}
    for entry in pool:
        if entry["ref"] == wanted:
            return {**entry, "selection": "pool_free_requested"}
    provider, model, variant = _parse_ref(wanted)
    if provider != "opencode-go":
        raise DispatchError(
            f"modelo {wanted!r} fora do pool gratuito e fora da franquia "
            "Go; bloqueado sem enviar")
    criterion = mission.get("paid_criterion")
    justification = mission.get("paid_justification")
    if criterion not in PAID_CRITERIA or not (
            isinstance(justification, str) and justification.strip()):
        raise DispatchError(
            "pago da franquia exige paid_criterion "
            f"{sorted(PAID_CRITERIA)} + paid_justification (D-014)")
    for row in _catalog_rows(catalog):
        if str(row.get("providerID")) != provider or \
                str(row.get("modelID") or row.get("id")) != model:
            continue
        free, _ = pool_mod._zero_cost(row)
        if free:
            raise DispatchError(
                f"{wanted!r} consta gratuito mas fora do pool "
                "(critério mínimo); bloqueado sem enviar")
        if pool_mod._availability(row) is not None or \
                pool_mod._tools(row) is not True:
            raise DispatchError(
                f"{wanted!r} indisponível ou sem ferramentas no catálogo")
        return {"ref": wanted, "provider_id": provider, "model_id": model,
                "variant": variant,
                "context_window_tokens": pool_mod._context(row),
                "cost_category": "included",
                "selection": f"paid_included:{criterion}",
                "paid_criterion": criterion,
                "paid_justification": justification.strip()}
    raise DispatchError(f"modelo {wanted!r} ausente do catálogo vivo")


# -------------------------------------------------------------- estado

def load_state(state_path: str) -> dict[str, Any]:
    if not os.path.exists(state_path):
        return {"missions": {}, "evaluations": []}
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    if not isinstance(state, dict) or \
            not isinstance(state.get("missions"), dict) or \
            not isinstance(state.get("evaluations"), list):
        raise DispatchError(f"estado inválido: {state_path}")
    return state


def _write_state(state_path: str, state: dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(directory, mode=0o700, exist_ok=True)
    tmp = state_path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, state_path)


def _record_evaluation(state: dict[str, Any], record: dict[str, Any],
                       *, outcome: str, evidence: Optional[dict] = None,
                       reason: Optional[str] = None) -> None:
    """Coleta da avaliação integrada (D-014), uma por missão terminal."""
    if any(e.get("mission_id") == record["mission_id"]
           for e in state["evaluations"]):
        return
    evidence = evidence or {}
    state["evaluations"].append({
        "mission_id": record["mission_id"],
        "task_type": record["task_type"],
        "agent": record["agent"],
        "model_ref": (record.get("model") or {}).get("ref"),
        "cost_category": (record.get("model") or {}).get("cost_category"),
        "selection": (record.get("model") or {}).get("selection"),
        "outcome": outcome,  # success | failure | blocked | unknown
        "reason": reason,
        "cost": evidence.get("cost"),
        "tokens": evidence.get("tokens"),
        "rework_count": 0,
        "rework_notes": None,
        "dispatched_at": record.get("dispatched_at"),
        "finished_at": _now(),
    })


# ------------------------------------------------------------- sessão

def _session_evidence(client: Any, session_id: str) -> dict[str, Any]:
    session = _data(_get(client, f"/api/session/{session_id}"))
    model = session.get("model") or {}
    pending = _get(client, f"/api/session/{session_id}/permission")
    pending_data = pending.get("data") if isinstance(pending, dict) else None
    return {
        "session_id": session.get("id"),
        "agent_id": session.get("agent"),
        "model_observed": pilot.canonical_model_ref(
            model.get("providerID"), model.get("id"), model.get("variant")),
        "location": (session.get("location") or {}).get("directory"),
        "permissions_observed": session.get("permissions"),
        "permission_policy_sha256": pilot.canonical_policy_sha256(
            session.get("permissions")),
        "pending_permissions": (len(pending_data)
                                if isinstance(pending_data, list) else None),
        "cost": session.get("cost"),
        "tokens": session.get("tokens"),
        "time": session.get("time"),
    }


def _result_marker(mission_id: str) -> str:
    return f"RESULTADO {mission_id}"


def _assistant_result(client: Any, session_id: str,
                      mission_id: str) -> Optional[dict[str, Any]]:
    payload = _get(
        client, f"/api/session/{session_id}/message?limit=20&order=desc")
    messages = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(messages, list):
        return None
    for item in messages:
        if not isinstance(item, dict) or item.get("type") != "assistant":
            continue
        text = "\n".join(
            part.get("text", "") for part in item.get("content", [])
            if isinstance(part, dict) and part.get("type") == "text")
        if _result_marker(mission_id) in text:
            return {"message_id": item.get("id"), "text": text.strip()}
    return None


def build_prompt(mission: dict[str, Any], kernel_text: str) -> str:
    return (
        f"Missão {mission['mission_id']} para o agente {mission['agent']} "
        f"(tipo de tarefa: {mission['task_type']}).\n"
        f"Escopo autorizado: {mission['scope']}\n"
        "Fora desse escopo, pare e pergunte. Merge, schema, TRUST e "
        "release só com autorização explícita do mantenedor.\n\n"
        "=== AGENT_KERNEL (leitura obrigatória de retomada) ===\n"
        f"{kernel_text}\n"
        "=== FIM DO KERNEL ===\n\n"
        f"Instruções da missão:\n{mission['instructions']}\n\n"
        f"Ao concluir, responda começando com a linha "
        f"'{_result_marker(mission['mission_id'])}', seguida do resumo "
        "do que foi feito e das evidências."
    )


def prompt_request_id(mission_id: str) -> str:
    digest = hashlib.sha256(f"{mission_id}:prompt:1".encode()).hexdigest()
    return f"msg_{digest[:32]}"


# ------------------------------------------------------------ despacho

def _pick_mission(queue: list[dict[str, Any]], state: dict[str, Any],
                  mission_id: Optional[str]) -> dict[str, Any]:
    if not queue:
        raise DispatchError("fila vazia; nada a despachar")
    validated = []
    for raw in queue:
        mission = validate_mission(raw)
        if mission["mission_id"] in state["missions"]:
            continue  # já despachada/terminal: nunca reenviar
        validated.append(mission)
    if mission_id:
        for mission in validated:
            if mission["mission_id"] == mission_id:
                return mission
        raise DispatchError(
            f"missão {mission_id!r} não está pendente na fila "
            "(ausente ou já registrada no estado)")
    if not validated:
        raise DispatchError("nenhuma missão pendente na fila")
    return validated[0]


def _check_wip(state: dict[str, Any], role: str) -> None:
    for record in state["missions"].values():
        if record.get("agent") == role and \
                record.get("state") in ACTIVE_STATES:
            raise DispatchError(
                f"WIP 1: agente {role} já tem missão "
                f"{record['mission_id']} em {record['state']}; "
                "nada enviado")


def dry_run(client: Any, *, queue_dir: str, state_path: str,
            mission_id: Optional[str] = None) -> dict[str, Any]:
    """Somente leitura: valida fila, WIP e modelo; nenhum POST."""
    state = load_state(state_path)
    mission = _pick_mission(load_queue(queue_dir), state, mission_id)
    _check_wip(state, mission["agent"])
    info = _get(client, pilot.INFO_PATH)
    catalog = _get(client, "/api/model")
    model = select_model(mission, catalog)
    return {"mode": "dry_run", "read_only": True, "posts": 0,
            "endpoint": pilot.client_endpoint(client),
            "instance_id": pilot.instance_identity(info),
            "mission": {k: mission[k] for k in (
                "mission_id", "agent", "worktree", "task_type",
                "permission_profile", "authorization_reference")},
            "model": model}


def dispatch_next(client: Any, *, queue_dir: str, state_path: str,
                  mission_id: Optional[str] = None,
                  sleep: Callable[[float], None] = time.sleep,
                  poll_seconds: float = 5.0,
                  timeout_seconds: float = 1800.0,
                  clock: Callable[[], float] = time.monotonic
                  ) -> dict[str, Any]:
    """Despacha UMA missão da fila, com estado antes de cada POST."""
    state = load_state(state_path)
    mission = _pick_mission(load_queue(queue_dir), state, mission_id)
    _check_wip(state, mission["agent"])
    info = _get(client, pilot.INFO_PATH)
    catalog = _get(client, "/api/model")
    model = select_model(mission, catalog)
    with open(os.path.join(mission["worktree"], KERNEL_REL),
              encoding="utf-8") as handle:
        kernel_text = handle.read()
    prompt = build_prompt(mission, kernel_text)
    policy = permission_policy(mission)
    record: dict[str, Any] = {
        **{k: mission[k] for k in (
            "mission_id", "agent", "worktree", "scope", "task_type",
            "authorization_reference", "permission_profile", "queue_file")},
        "model": model,
        "endpoint": pilot.client_endpoint(client),
        "instance_id": pilot.instance_identity(info),
        "kernel_sha256": hashlib.sha256(kernel_text.encode()).hexdigest(),
        "prompt_sha256": pilot.sha256_text(prompt),
        "permission_policy": policy,
        "permission_policy_sha256": pilot.canonical_policy_sha256(policy),
        "state": "PLANNED", "session_id": None,
        "dispatched_at": _now(),
    }
    state["missions"][mission["mission_id"]] = record
    _write_state(state_path, state)

    def block(reason: str, outcome: str = "blocked",
              evidence: Optional[dict] = None) -> DispatchError:
        record["state"] = "BLOCKED" if outcome == "blocked" else "UNKNOWN"
        record["block_reason"] = reason
        _record_evaluation(state, record, outcome=outcome,
                           evidence=evidence, reason=reason)
        _write_state(state_path, state)
        return DispatchError(reason)

    payload = {
        "title": f"{mission['mission_id']} ({mission['agent']})",
        "agent": AGENT_ID,
        "model": {"id": model["model_id"], "providerID": model["provider_id"],
                  "variant": model.get("variant") or "none"},
        "location": {"directory": mission["worktree"]},
        "permissions": policy,
    }
    record["state"] = "DISPATCHING"
    _write_state(state_path, state)
    try:
        status, response = client.request("POST", "/api/session", payload)
    except Exception as exc:
        raise block(f"criação indeterminada ({type(exc).__name__}); "
                    "UNKNOWN, não repetir", outcome="unknown") from exc
    session_id = _data(response).get("id")
    if status not in (200, 201) or not isinstance(session_id, str) \
            or not session_id:
        record["http_status"] = status
        record["http_error"] = _error_summary(response)
        raise block(f"criação sem sessão identificada (HTTP {status}); "
                    "UNKNOWN, não repetir", outcome="unknown")
    record["session_id"] = session_id
    record["state"] = "RUNNING"
    _write_state(state_path, state)

    evidence = _session_evidence(client, session_id)
    record["evidence_after_create"] = evidence
    _write_state(state_path, state)
    if evidence["model_observed"] != model["ref"] or \
            evidence["agent_id"] != AGENT_ID or \
            evidence["location"] != mission["worktree"]:
        raise block(
            "sessão criada diverge do esperado "
            f"(modelo={evidence['model_observed']!r}, "
            f"agente={evidence['agent_id']!r}, "
            f"location={evidence['location']!r}); prompt NÃO enviado",
            evidence=evidence)

    request_id = prompt_request_id(mission["mission_id"])
    body = {"id": request_id, "text": prompt,
            "metadata": {"mission_id": mission["mission_id"],
                         "agent": mission["agent"]}}
    record["prompt_request_id"] = request_id
    _write_state(state_path, state)
    try:
        status, response = client.request(
            "POST", f"/api/session/{session_id}/prompt", body)
    except Exception as exc:
        raise block(f"prompt indeterminado ({type(exc).__name__}); "
                    "UNKNOWN, não reenviar", outcome="unknown",
                    evidence=evidence) from exc
    observed_id = _data(response).get("id")
    if status not in (200, 201, 202) or observed_id != request_id:
        record["http_status"] = status
        record["http_error"] = _error_summary(response)
        raise block(f"prompt sem confirmação exata (HTTP {status}, "
                    f"id={observed_id!r}, erro={record['http_error']!r}); "
                    "UNKNOWN, não reenviar", outcome="unknown",
                    evidence=evidence)

    deadline = clock() + timeout_seconds
    result = None
    while clock() < deadline:
        result = _assistant_result(client, session_id, mission["mission_id"])
        if result is not None:
            break
        sleep(poll_seconds)
    final = _session_evidence(client, session_id)
    record["evidence_final"] = final
    record["result"] = result
    record["state"] = "COMPLETED" if result else "RESULT_NOT_OBSERVED"
    _record_evaluation(
        state, record,
        outcome="success" if result else "failure",
        evidence=final,
        reason=None if result else "resultado não observado no prazo")
    _write_state(state_path, state)
    return {"mode": "dispatch", "state": record["state"],
            "mission_id": mission["mission_id"], "agent": mission["agent"],
            "model": model, "session_id": session_id,
            "evidence_final": final, "result": result,
            "state_path": state_path}


def list_queue(queue_dir: str, state_path: str) -> dict[str, Any]:
    """Fila + estado, sem rede."""
    state = load_state(state_path)
    pending, invalid = [], []
    for raw in load_queue(queue_dir):
        try:
            mission = validate_mission(raw)
        except DispatchError as exc:
            invalid.append({"file": raw.get("_queue_file"),
                            "reason": str(exc)})
            continue
        if mission["mission_id"] not in state["missions"]:
            pending.append({k: mission[k] for k in (
                "mission_id", "agent", "worktree", "task_type")})
    return {"mode": "list", "pending": pending, "invalid": invalid,
            "missions": {mid: r.get("state")
                         for mid, r in state["missions"].items()},
            "evaluations": len(state["evaluations"])}


def status(client: Any, *, state_path: str,
           mission_id: str) -> dict[str, Any]:
    """Reconciliação somente leitura de uma missão registrada."""
    state = load_state(state_path)
    record = state["missions"].get(mission_id)
    if record is None:
        raise DispatchError(f"missão {mission_id!r} sem registro no estado")
    session_id = record.get("session_id")
    if not session_id:
        return {"mode": "status", "read_only": True, "record": record,
                "note": "sem sessão registrada; nada a reconciliar"}
    return {"mode": "status", "read_only": True,
            "recorded_state": record.get("state"),
            "evidence": _session_evidence(client, session_id),
            "result": _assistant_result(client, session_id, mission_id)}


def _client(endpoint: str, auth_env: Optional[str], *, write: bool) -> Any:
    endpoint = pilot.canonical_endpoint(endpoint)
    auth = None
    if auth_env:
        if not os.environ.get(auth_env):
            raise DispatchError(
                f"variável {auth_env} ausente ou vazia; defina a senha "
                "da instância nela (sem imprimir o valor)")
        auth = pilot.ExperimentalAuth(
            endpoint, password_provider=lambda: os.environ.get(auth_env, ""))
    return pilot.LocalHttpClient(
        endpoint, allowed_port=pilot.endpoint_port(endpoint),
        allow_write=write, auth=auth)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Despachante mínimo (P1.3); sem --dispatch-next é "
                    "somente leitura")
    parser.add_argument("--endpoint",
                        help="http://127.0.0.1:<porta> da instância")
    parser.add_argument("--auth-env", metavar="NOME",
                        help="nome da variável com a senha da instância")
    parser.add_argument("--queue-dir", default=DEFAULT_QUEUE,
                        help="diretório local da fila de missões (*.json)")
    parser.add_argument("--state", default=DEFAULT_STATE,
                        help="arquivo de estado único do despachante")
    parser.add_argument("--mission-id",
                        help="despacha esta missão (default: primeira pendente)")
    parser.add_argument("--list", action="store_true",
                        help="lista fila e estado, sem rede")
    parser.add_argument("--dispatch-next", action="store_true",
                        help="despacha UMA missão (gatilho manual)")
    parser.add_argument("--status", metavar="MISSION_ID",
                        help="reconcilia uma missão, somente leitura")
    parser.add_argument("--timeout-seconds", type=float, default=1800.0)
    args = parser.parse_args(argv)
    try:
        if args.list:
            result = list_queue(args.queue_dir, args.state)
        else:
            if not args.endpoint:
                raise DispatchError("--endpoint obrigatório fora de --list")
            client = _client(args.endpoint, args.auth_env,
                             write=args.dispatch_next)
            if args.status:
                result = status(client, state_path=args.state,
                                mission_id=args.status)
            elif args.dispatch_next:
                result = dispatch_next(
                    client, queue_dir=args.queue_dir, state_path=args.state,
                    mission_id=args.mission_id,
                    timeout_seconds=args.timeout_seconds)
            else:
                result = dry_run(client, queue_dir=args.queue_dir,
                                 state_path=args.state,
                                 mission_id=args.mission_id)
    except (DispatchError, OSError, ValueError) as exc:
        print(json.dumps({"blocked": True, "reason": str(exc)},
                         ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
