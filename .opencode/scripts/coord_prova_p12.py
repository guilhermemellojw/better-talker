#!/usr/bin/env python3
"""Prova de operação P1.2: primeira sessão real com modelo do pool.

Reutiliza as primitivas certificadas do piloto (``coord_pilot``:
``LocalHttpClient`` restrito a 127.0.0.1, ``ExperimentalAuth`` com
``--auth-env``, identidade de instância e hash canônico de política) e a
seleção do pool vivo da P1.1 (``coord_model_pool.build_pool``). O que o
piloto de novembro não tinha — e esta peça adiciona, no mínimo — é:
criação de sessão via ``POST /api/session`` (antes caminho administrativo
manual), envio de **um** prompt somente leitura e coleta de evidências
(modelo/permissões/custo observados, não por flag).

Garantias:

- Sem ``--execute`` é somente leitura (preflight): nenhum POST.
- Com ``--execute``: no máximo **uma** criação de sessão e **um** prompt,
  registrados em arquivo de estado ``0600`` **antes** de cada POST. Estado
  existente bloqueia nova execução — resultado indeterminado (UNKNOWN)
  nunca é reenviado; use ``--status`` (somente leitura) para reconciliar.
- Modelo fixo da prova: ``opencode/hy4-flash-free`` (gratuito do pool,
  contexto 1.048.576), conferido no snapshot da P1.1 **e** no catálogo
  vivo. Divergência para e reporta; nenhum fallback pago.
- Permissões da sessão: negar tudo, permitir ``question`` e leitura
  (``read``) apenas de ``docs/operations/AGENT_KERNEL.md``.
- A senha vem só da variável nomeada em ``--auth-env`` e nunca aparece em
  saída, estado ou evidência.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import coord_model_pool as pool_mod  # noqa: E402
import coord_pilot as pilot  # noqa: E402

MISSION_ID = "MISS-P12-PROVA-OPERACAO-001"
OPERATION_ID = "OP-P12-PROVA-OPERACAO-001"
MODEL_REF = "opencode/hy4-flash-free"
PROVIDER_ID, MODEL_ID = "opencode", "hy4-flash-free"
MIN_CONTEXT_TOKENS = 1_048_576
KERNEL_REL = "docs/operations/AGENT_KERNEL.md"
AGENT_ID = "build"
PROMPT = (
    f"{MISSION_ID} / {OPERATION_ID}. Missão somente leitura da prova de "
    f"operação P1.2. Leia o arquivo {KERNEL_REL} (somente esse arquivo) e "
    "responda apenas com: a linha 'P12-RESULTADO', depois a lista numerada "
    "dos títulos dos gates duros da seção 2 do kernel, um por linha, sem "
    "comentários. Não use nenhuma outra ferramenta, não edite nada, não "
    "execute shell nem Git."
)
DEFAULT_STATE = os.path.expanduser(
    "~/.local/state/better-talker/coord-p12/prova-operacao.json")


class ProvaError(Exception):
    """Bloqueio explícito da prova; nunca vira fallback silencioso."""


def permission_policy(location: str) -> list[dict[str, str]]:
    """Negar tudo; permitir question e leitura só do kernel."""
    return [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": "question", "resource": "*", "effect": "allow"},
        {"action": "read", "resource": KERNEL_REL, "effect": "allow"},
        {"action": "read",
         "resource": os.path.join(location, KERNEL_REL), "effect": "allow"},
    ]


def select_model(snapshot: Any, catalog: Any) -> dict[str, Any]:
    """Modelo da prova presente no snapshot P1.1 e no catálogo vivo."""
    def find(pool: Any) -> Optional[dict[str, Any]]:
        if not isinstance(pool, list):
            return None
        for entry in pool:
            if isinstance(entry, dict) and entry.get("ref") == MODEL_REF:
                return entry
        return None

    if not isinstance(snapshot, dict):
        raise ProvaError("snapshot do pool inválido")
    from_snapshot = find(snapshot.get("pool"))
    if from_snapshot is None:
        raise ProvaError(
            f"{MODEL_REF} ausente do snapshot do pool; refaça a P1.1")
    live = pool_mod.build_pool(
        catalog, observed_at=datetime.now(timezone.utc).isoformat())
    from_live = find(live["pool"])
    if from_live is None:
        raise ProvaError(
            f"{MODEL_REF} ausente do pool vivo do catálogo; sem fallback")
    context = from_live.get("context_window_tokens")
    if not isinstance(context, int) or context < MIN_CONTEXT_TOKENS:
        raise ProvaError(
            f"contexto observado {context!r} abaixo de {MIN_CONTEXT_TOKENS}")
    return {"ref": MODEL_REF, "provider_id": PROVIDER_ID,
            "model_id": MODEL_ID, "context_window_tokens": context,
            "cost_category": "free"}


def prompt_request_id(attempt: int = 1) -> str:
    """ID no formato da API v2: prefixo ``msg_`` + alfanuméricos.

    O id anterior (``msg-p12-OP-...``, com hífens) foi recusado com
    HTTP 400 na instância real 2.6.7 em 26/12/2026; os ids observados
    da API são ``msg_<alfanumérico>``. Determinístico por tentativa:
    reenviar o mesmo id devolve o item original, sem duplicar.
    """
    digest = hashlib.sha256(
        f"{OPERATION_ID}:prompt:{attempt}".encode()).hexdigest()
    return f"msg_{digest[:32]}"


def _error_summary(response: Any) -> Optional[str]:
    """Resumo sanitizado do corpo de erro HTTP, para diagnóstico."""
    if not isinstance(response, dict):
        return None
    parts = []
    for key in ("_tag", "name", "message", "error"):
        value = response.get(key)
        if isinstance(value, str) and value:
            parts.append(f"{key}={value}")
    data = response.get("data")
    if isinstance(data, dict):
        for key in ("message", "name", "code"):
            value = data.get(key)
            if isinstance(value, (str, int)) and str(value):
                parts.append(f"data.{key}={value}")
    if not parts:
        return None
    return "; ".join(parts)[:500]


def _data(payload: Any) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else {}


def _get(client: Any, path: str) -> dict[str, Any]:
    status, payload = client.request("GET", path)
    if status != 200:
        raise ProvaError(f"GET {path} falhou: HTTP {status}")
    return payload


def _write_state(path: str, state: dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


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


def _assistant_result(client: Any, session_id: str) -> Optional[dict[str, Any]]:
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
        if "P12-RESULTADO" in text:
            return {"message_id": item.get("id"), "text": text.strip()}
    return None


def preflight(client: Any, *, snapshot: Any) -> dict[str, Any]:
    """Somente leitura: instância, catálogo vivo e modelo da prova."""
    info = _get(client, pilot.INFO_PATH)
    catalog = _get(client, "/api/model")
    model = select_model(snapshot, catalog)
    return {
        "mode": "preflight", "read_only": True, "posts": 0,
        "endpoint": pilot.client_endpoint(client),
        "instance_id": pilot.instance_identity(info),
        "instance_version": info.get("version"),
        "model": model,
        "mission_id": MISSION_ID, "operation_id": OPERATION_ID,
    }


def execute(client: Any, *, snapshot: Any, location: str, state_path: str,
            authorization_reference: str,
            sleep: Callable[[float], None] = time.sleep,
            poll_seconds: float = 5.0, timeout_seconds: float = 300.0,
            clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Uma criação + um prompt, com estado persistido antes de cada POST."""
    if os.path.exists(state_path):
        raise ProvaError(
            "estado da prova já existe; não reenviar. "
            "Use --status para reconciliar por evidência.")
    if not authorization_reference:
        raise ProvaError("referência de autorização do mantenedor obrigatória")
    check = preflight(client, snapshot=snapshot)
    policy = permission_policy(location)
    payload = {
        "title": "P1.2 prova de operação (somente leitura)",
        "agent": AGENT_ID,
        "model": {"id": MODEL_ID, "providerID": PROVIDER_ID,
                  "variant": "none"},
        "location": {"directory": location},
        "permissions": policy,
    }
    state: dict[str, Any] = {
        "mission_id": MISSION_ID, "operation_id": OPERATION_ID,
        "authorization_reference": authorization_reference,
        "endpoint": check["endpoint"], "instance_id": check["instance_id"],
        "model": check["model"], "location": location,
        "permission_policy": policy,
        "permission_policy_sha256": pilot.canonical_policy_sha256(policy),
        "prompt_sha256": pilot.sha256_text(PROMPT),
        "session_payload_sha256": hashlib.sha256(json.dumps(
            payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        "max_session_creations": 1, "max_transmissions": 1,
        "state": "INTENT_RECORDED", "session_id": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_state(state_path, state)

    # POST único de criação. Qualquer ambiguidade vira UNKNOWN no estado.
    state["state"] = "SESSION_CREATE_DISPATCHING"
    _write_state(state_path, state)
    try:
        status, response = client.request("POST", "/api/session", payload)
    except Exception as exc:  # timeout/queda: resultado indeterminado
        state["state"] = "UNKNOWN"
        state["unknown_phase"] = "session_create"
        _write_state(state_path, state)
        raise ProvaError(
            f"criação indeterminada ({type(exc).__name__}); UNKNOWN, "
            "não repetir; reconcilie com --status") from exc
    session = _data(response)
    session_id = session.get("id")
    if status not in (200, 201) or not isinstance(session_id, str) \
            or not session_id:
        state["state"] = "UNKNOWN"
        state["unknown_phase"] = "session_create"
        state["http_status"] = status
        _write_state(state_path, state)
        raise ProvaError(
            f"criação sem sessão identificada (HTTP {status}); UNKNOWN, "
            "não repetir")
    state["session_id"] = session_id
    state["state"] = "SESSION_CREATED"
    _write_state(state_path, state)

    evidence = _session_evidence(client, session_id)
    state["evidence_after_create"] = evidence
    _write_state(state_path, state)
    if evidence["model_observed"] != MODEL_REF \
            or evidence["agent_id"] != AGENT_ID \
            or evidence["location"] != location:
        state["state"] = "BLOCKED_DIVERGENCE"
        _write_state(state_path, state)
        raise ProvaError(
            "sessão criada diverge do esperado "
            f"(modelo={evidence['model_observed']!r}, "
            f"agente={evidence['agent_id']!r}, "
            f"location={evidence['location']!r}); prompt NÃO enviado")
    if evidence["cost"] not in (0, 0.0):
        state["state"] = "BLOCKED_DIVERGENCE"
        _write_state(state_path, state)
        raise ProvaError(
            f"custo inicial observado {evidence['cost']!r} != 0; "
            "prompt NÃO enviado")

    result, final = _dispatch_prompt(
        client, state=state, state_path=state_path,
        session_id=session_id, attempt=1, sleep=sleep,
        poll_seconds=poll_seconds, timeout_seconds=timeout_seconds,
        clock=clock)
    return {"mode": "execute", "state": state["state"],
            "session_id": session_id, "model": check["model"],
            "evidence_after_create": evidence, "evidence_final": final,
            "result": result, "state_path": state_path}


def _dispatch_prompt(client: Any, *, state: dict[str, Any], state_path: str,
                     session_id: str, attempt: int,
                     sleep: Callable[[float], None],
                     poll_seconds: float, timeout_seconds: float,
                     clock: Callable[[], float]):
    """Um POST de prompt com estado antes; ambiguidade vira UNKNOWN."""
    request_id = prompt_request_id(attempt)
    body = {"id": request_id, "text": PROMPT,
            "metadata": {"operation_id": OPERATION_ID,
                         "mission_id": MISSION_ID}}
    state["state"] = "PROMPT_DISPATCHING"
    state["prompt_request_id"] = request_id
    state["prompt_attempt"] = attempt
    _write_state(state_path, state)
    try:
        status, response = client.request(
            "POST", f"/api/session/{session_id}/prompt", body)
    except Exception as exc:
        state["state"] = "UNKNOWN"
        state["unknown_phase"] = "prompt"
        _write_state(state_path, state)
        raise ProvaError(
            f"prompt indeterminado ({type(exc).__name__}); UNKNOWN, "
            "não reenviar; reconcilie com --status") from exc
    observed_id = _data(response).get("id")
    if status not in (200, 201, 202) or observed_id != request_id:
        state["state"] = "UNKNOWN"
        state["unknown_phase"] = "prompt"
        state["http_status"] = status
        state["http_error"] = _error_summary(response)
        state["observed_message_id"] = observed_id
        _write_state(state_path, state)
        raise ProvaError(
            f"prompt sem confirmação exata (HTTP {status}, "
            f"id={observed_id!r}, erro={state['http_error']!r}); "
            "UNKNOWN, não reenviar")
    state["state"] = "PROMPT_ACCEPTED"
    _write_state(state_path, state)
    deadline = clock() + timeout_seconds
    result = None
    while clock() < deadline:
        result = _assistant_result(client, session_id)
        if result is not None:
            break
        sleep(poll_seconds)
    final = _session_evidence(client, session_id)
    state["evidence_final"] = final
    state["result"] = result
    state["state"] = "COMPLETED" if result else "RESULT_NOT_OBSERVED"
    _write_state(state_path, state)
    return result, final


def resume(client: Any, *, state_path: str,
           authorization_reference: str,
           sleep: Callable[[float], None] = time.sleep,
           poll_seconds: float = 5.0, timeout_seconds: float = 300.0,
           clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Retomada única reusando a sessão, com nova autorização explícita.

    Só quando a evidência prova que nenhum prompt foi aceito: estado
    UNKNOWN na fase prompt, sessão registrada, custo e tokens zerados,
    nenhuma mensagem na sessão e nenhuma retomada anterior. Qualquer
    divergência bloqueia sem POST.
    """
    if not authorization_reference:
        raise ProvaError("nova referência de autorização obrigatória")
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    if state.get("state") != "UNKNOWN" \
            or state.get("unknown_phase") != "prompt":
        raise ProvaError(
            "retomada só a partir de UNKNOWN na fase prompt; "
            f"estado atual={state.get('state')!r}")
    if state.get("resume_attempts"):
        raise ProvaError("retomada já utilizada; não repetir")
    if authorization_reference == state.get("authorization_reference"):
        raise ProvaError(
            "retomada exige referência de autorização nova, "
            "diferente da original")
    session_id = state.get("session_id")
    if not session_id:
        raise ProvaError("sem sessão registrada; nada a retomar")
    evidence = _session_evidence(client, session_id)
    tokens = evidence.get("tokens") or {}
    token_total = sum(v for v in tokens.values() if isinstance(v, (int, float)))
    cache = tokens.get("cache") or {}
    token_total += sum(v for v in cache.values()
                       if isinstance(v, (int, float)))
    if evidence["model_observed"] != MODEL_REF \
            or evidence["agent_id"] != AGENT_ID \
            or evidence["location"] != state.get("location") \
            or evidence["cost"] not in (0, 0.0) or token_total != 0:
        raise ProvaError(
            "evidência diverge do esperado para retomada "
            f"(modelo={evidence['model_observed']!r}, "
            f"custo={evidence['cost']!r}, tokens={token_total}); "
            "prompt NÃO enviado")
    payload = _get(
        client, f"/api/session/{session_id}/message?limit=20&order=desc")
    messages = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(messages, list) or messages:
        raise ProvaError(
            "sessão já tem mensagens; prompt pode ter sido aceito, "
            "retomada bloqueada sem POST")
    state["resume_attempts"] = 1
    state["resume_authorization_reference"] = authorization_reference
    state["evidence_before_resume"] = evidence
    _write_state(state_path, state)
    result, final = _dispatch_prompt(
        client, state=state, state_path=state_path,
        session_id=session_id, attempt=2, sleep=sleep,
        poll_seconds=poll_seconds, timeout_seconds=timeout_seconds,
        clock=clock)
    return {"mode": "resume", "state": state["state"],
            "session_id": session_id, "evidence_before_resume": evidence,
            "evidence_final": final, "result": result,
            "state_path": state_path}


def status(client: Any, *, state_path: str) -> dict[str, Any]:
    """Reconciliação somente leitura a partir do estado persistido."""
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    session_id = state.get("session_id")
    if not session_id:
        return {"mode": "status", "read_only": True, "state": state,
                "note": "sem sessão registrada; nada a reconciliar"}
    return {"mode": "status", "read_only": True,
            "recorded_state": state.get("state"),
            "evidence": _session_evidence(client, session_id),
            "result": _assistant_result(client, session_id)}


def _client(endpoint: str, auth_env: Optional[str], *, write: bool) -> Any:
    endpoint = pilot.canonical_endpoint(endpoint)
    auth = None
    if auth_env:
        if not os.environ.get(auth_env):
            raise ProvaError(
                f"variável {auth_env} ausente ou vazia; defina a senha "
                "da instância nela (sem imprimir o valor)")
        auth = pilot.ExperimentalAuth(
            endpoint, password_provider=lambda: os.environ.get(auth_env, ""))
    return pilot.LocalHttpClient(
        endpoint, allowed_port=pilot.endpoint_port(endpoint),
        allow_write=write, auth=auth)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prova de operação P1.2 (somente leitura sem --execute)")
    parser.add_argument("--endpoint", required=True,
                        help="http://127.0.0.1:<porta> da instância")
    parser.add_argument("--auth-env", metavar="NOME",
                        help="nome da variável com a senha da instância")
    parser.add_argument("--snapshot", default="pool-snapshot.json",
                        help="snapshot do pool da P1.1")
    parser.add_argument("--location", default=os.getcwd(),
                        help="diretório da sessão (raiz do repo)")
    parser.add_argument("--state", default=DEFAULT_STATE,
                        help="arquivo de estado da prova")
    parser.add_argument("--authorization-reference",
                        help="referência da autorização do mantenedor")
    parser.add_argument("--execute", action="store_true",
                        help="cria a sessão e envia o prompt (1x cada)")
    parser.add_argument("--resume", action="store_true",
                        help="retomada única reusando a sessão registrada, "
                             "com nova referência de autorização")
    parser.add_argument("--status", action="store_true",
                        help="reconcilia por evidência, somente leitura")
    args = parser.parse_args(argv)
    try:
        client = _client(args.endpoint, args.auth_env,
                         write=args.execute or args.resume)
        if args.resume:
            result = resume(
                client, state_path=args.state,
                authorization_reference=args.authorization_reference or "")
        elif args.status:
            result = status(client, state_path=args.state)
        else:
            with open(args.snapshot, encoding="utf-8") as handle:
                snapshot = json.load(handle)
            if args.execute:
                result = execute(
                    client, snapshot=snapshot,
                    location=os.path.abspath(args.location),
                    state_path=args.state,
                    authorization_reference=args.authorization_reference or "")
            else:
                result = preflight(client, snapshot=snapshot)
    except (ProvaError, OSError, ValueError) as exc:
        print(json.dumps({"blocked": True, "reason": str(exc)},
                         ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
