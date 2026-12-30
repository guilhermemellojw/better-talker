#!/usr/bin/env python3
"""Pool vivo de modelos gratuitos a partir do catálogo da instância (P1.1).

Somente leitura: faz ``GET /api/model`` na instância OpenCode local e monta o
pool da D-013 alimentando o motor existente ``coord_model_policy.py``.
Nenhuma sessão é criada, nenhum prompt é enviado, nenhum modelo é trocado e
nenhum custo é gerado.

Critério mínimo de entrada no pool (explícito, sem inferência por nome):

- custo nominal zero no catálogo (``cost[].input/output/cache`` numéricos e
  explicitamente 0; lista ausente/vazia é custo desconhecido, não gratuito);
- suporte a ferramentas declarado no catálogo (``capabilities.toolcall``
  booleano; campo ausente é desconhecido, não suporte presumido);
- modelo ativo no catálogo (``enabled is True`` e ``status`` não terminal;
  ``active``, quando presente, precisa ser ``True``).

Formato real observado em 26/12/2026: envelope ``{"location": ..., "data":
[...]}`` (lista direta também aceita), identidade ``providerID`` +
``modelID``/``id``, ``cost`` lista de preços, ``capabilities`` objeto,
``limit.context`` e ``enabled``/``status`` — sem campo ``active``.

Contexto de 1M é **preferência** de ordenação (Free First / 1M Preferred),
não exigência: gratuito válido com janela menor ou desconhecida entra no
pool, depois dos de 1M+. O nome do modelo nunca é evidência de gratuidade.

A instância real exige Basic auth (usuário fixo ``opencode``): use
``--auth-env NOME_DA_VARIAVEL`` com a senha na variável de ambiente, no
mesmo padrão do piloto. O segredo nunca aparece em comando, log ou snapshot.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from coord_model_policy import Inventory  # noqa: E402

DEFAULT_ENDPOINT = "http://127.0.0.1:49999"
PREFERRED_CONTEXT_TOKENS = 1_000_000


def _endpoint(value: str) -> str:
    parsed = urlparse(value)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
            or parsed.username or parsed.password or parsed.query
            or parsed.fragment or parsed.path not in ("", "/")
            or not parsed.port):
        raise ValueError(
            "endpoint inválido: exige http://127.0.0.1:<porta> sem caminho")
    return f"http://127.0.0.1:{parsed.port}"


def fetch_catalog(endpoint: str, *, timeout: float = 10.0,
                  auth_env: str | None = None) -> Any:
    """GET somente leitura em /api/model; nenhum outro método é emitido.

    Com ``auth_env``, reutiliza o ``ExperimentalAuth`` do piloto: o operador
    informa só o NOME da variável de ambiente com a senha (usuário fixo
    ``opencode``); o valor nunca é impresso, logado ou gravado, e o
    cabeçalho só é emitido para o endpoint local vinculado. Variável
    ausente/vazia falha fechado antes de qualquer requisição — nunca tenta
    sem autenticação silenciosamente. Sem ``auth_env``, comportamento
    original preservado.
    """
    canonical = _endpoint(endpoint)
    url = canonical + "/api/model"
    if auth_env is None:
        request = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", auth_env):
        raise ValueError("nome de variável de credencial inválido")
    if not os.environ.get(auth_env):
        raise ValueError(
            f"variável de credencial {auth_env} ausente ou vazia; "
            "defina-a antes de usar --auth-env")
    from coord_pilot import ExperimentalAuth, _NoRedirect  # noqa: E402

    # Apenas o provedor é injetado; o valor nunca é lido para logs/saída.
    auth = ExperimentalAuth(
        canonical, password_provider=lambda name=auth_env: os.environ.get(name, ""))
    headers = {"Accept": "application/json"}
    headers.update(auth.header(canonical))
    request = urllib.request.Request(url, headers=headers, method="GET")
    # Proxies externos desativados e redirecionamentos proibidos: a
    # credencial não vaza para outro destino.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect)
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _zero_cost(row: Mapping[str, Any]) -> tuple[bool, str | None]:
    costs = row.get("cost")
    if isinstance(costs, dict):  # preço único, sem lista
        costs = [costs]
    if not isinstance(costs, list) or not costs:
        return False, "cost_unknown"
    for item in costs:
        if not isinstance(item, dict):
            return False, "cost_unknown"
        amounts: list[Any] = [item.get("input"), item.get("output")]
        cache = item.get("cache")
        if cache is not None:
            if not isinstance(cache, dict):
                return False, "cost_unknown"
            amounts += [cache.get(k) for k in ("read", "write") if k in cache]
        for amount in amounts:
            if not isinstance(amount, (int, float)) or isinstance(amount, bool):
                return False, "cost_unknown"
            if amount != 0:
                return False, "cost_not_zero"
    return True, None


def _tools(row: Mapping[str, Any]) -> bool | None:
    for key in ("tools", "tool_call", "toolcall"):
        if isinstance(row.get(key), bool):
            return row[key]
    caps = row.get("capabilities")
    if isinstance(caps, dict):
        for key in ("toolcall", "tool_call", "tools"):
            if isinstance(caps.get(key), bool):
                return caps[key]
    if isinstance(caps, (list, tuple, set)):
        names = {str(c).lower() for c in caps}
        if names & {"tools", "tool_call", "toolcall"}:
            return True
    return None


def _context(row: Mapping[str, Any]) -> int | None:
    limit = row.get("limit")
    value = limit.get("context") if isinstance(limit, dict) else None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


_TERMINAL_STATUS = {"deprecated", "disabled", "inactive", "unavailable"}


def _availability(row: Mapping[str, Any]) -> str | None:
    """Motivo de exclusão por disponibilidade, ou None se ativo.

    Formato real: ``enabled`` booleano + ``status`` textual, sem ``active``.
    ``enabled`` ausente/não booleano é disponibilidade desconhecida — nunca
    presumida. ``active`` presente e diferente de True também exclui
    (compatibilidade com catálogos sintéticos anteriores).
    """
    if "active" in row and row.get("active") is not True:
        return "unavailable_in_catalog"
    if row.get("enabled") is False:
        return "unavailable_in_catalog"
    status = row.get("status")
    if isinstance(status, str) and status.strip().lower() in _TERMINAL_STATUS:
        return "unavailable_in_catalog"
    if row.get("enabled") is not True:
        return "availability_unknown"
    return None


def _variants(row: Mapping[str, Any]) -> list[str]:
    variants = row.get("variants")
    ids: list[str] = []
    if isinstance(variants, list):
        for v in variants:
            if isinstance(v, dict) and v.get("id"):
                ids.append(str(v["id"]))
            elif isinstance(v, str) and v:
                ids.append(v)
    elif isinstance(variants, dict):
        ids = [str(k) for k in variants if k]
    return sorted(set(ids)) or ["none"]


def build_pool(catalog: Any, *, observed_at: str,
               source: str = "GET /api/model") -> dict[str, Any]:
    """Monta pool + excluídos com motivos; determinístico para o mesmo catálogo."""
    if isinstance(catalog, list):
        rows = catalog
    elif isinstance(catalog, dict):
        rows = catalog.get("data")
    else:
        rows = None
    if not isinstance(rows, list):
        raise ValueError(
            "catálogo inválido: esperado envelope com lista 'data' ou lista direta")
    pool: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    inventory_models: list[dict[str, Any]] = []
    seen_refs: set[str] = set()
    for row in rows:
        model_raw = row.get("modelID") or row.get("id") if isinstance(row, dict) else None
        if (not isinstance(row, dict) or not row.get("providerID")
                or not model_raw):
            excluded.append({"ref": None, "reasons": ["identity_unknown"]})
            continue
        provider, model = str(row["providerID"]), str(model_raw)
        reasons: list[str] = []
        free, cost_reason = _zero_cost(row)
        if not free and cost_reason:
            reasons.append(cost_reason)
        tools = _tools(row)
        if tools is False:
            reasons.append("tools_unsupported")
        elif tools is None:
            reasons.append("tools_unknown")
        availability = _availability(row)
        if availability:
            reasons.append(availability)
        context = _context(row)
        for variant in _variants(row):
            ref = f"{provider}/{model}" + ("" if variant == "none" else f"#{variant}")
            if ref in seen_refs:
                excluded.append({"ref": ref,
                                 "reasons": ["duplicate_catalog_ref"]})
                continue
            seen_refs.add(ref)
            if reasons:
                excluded.append({"ref": ref, "reasons": sorted(set(reasons))})
                continue
            entry = {
                "ref": ref,
                "provider_id": provider,
                "model_id": model,
                "variant": variant,
                "context_window_tokens": context,
                "tools": True,
                "cost_category": "free",
            }
            pool.append(entry)
            inventory_models.append({
                "provider_id": provider,
                "model_id": model,
                "variant": variant,
                "context_window_tokens": context,
                "tools": True,
                "modalities": ["text"],
                "capabilities": [],
                "cost": {"category": "free", "source": "catalog",
                         "observed_at": observed_at,
                         "input_usd_per_million": "0",
                         "output_usd_per_million": "0"},
            })
    # Ranking Free First / 1M Preferred: 1M+ primeiro, contexto conhecido
    # antes do desconhecido, desempate lexical pela identidade exata.
    pool.sort(key=lambda e: (
        0 if (e["context_window_tokens"] or 0) >= PREFERRED_CONTEXT_TOKENS else 1,
        0 if e["context_window_tokens"] else 1,
        e["ref"],
    ))
    excluded.sort(key=lambda e: (e["ref"] or "", e["reasons"]))
    # Valida o pool no motor existente: inventário inválido falha fechado.
    Inventory.from_value({
        "source": source, "observed_at": observed_at,
        "version": "p1.1-pool", "models": inventory_models,
    })
    return {
        "observed_at": observed_at,
        "source": source,
        "criteria": {
            "cost": "nominal zero no catálogo",
            "tools": "suporte declarado obrigatório",
            "preferred_context_tokens": PREFERRED_CONTEXT_TOKENS,
            "context_is_preference_not_requirement": True,
        },
        "pool": pool,
        "excluded": excluded,
        "inventory": {
            "source": source, "observed_at": observed_at,
            "version": "p1.1-pool", "models": inventory_models,
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pool vivo de modelos gratuitos (somente leitura, P1.1).")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT,
                        help="instância OpenCode local (http://127.0.0.1:<porta>)")
    parser.add_argument("--auth-env", metavar="NOME",
                        help="nome da variável de ambiente com a senha da "
                             "instância (Basic auth, usuário 'opencode'); "
                             "o valor nunca é impresso nem gravado")
    parser.add_argument("--catalog", help="arquivo JSON de catálogo já lido "
                                          "(offline; não chama a instância)")
    parser.add_argument("--snapshot", help="grava o snapshot datado neste caminho")
    parser.add_argument("--json", action="store_true", help="imprime o snapshot JSON")
    args = parser.parse_args(argv)
    try:
        if args.catalog and args.auth_env:
            raise ValueError("--auth-env só se aplica à leitura da instância, "
                             "não ao catálogo offline")
        if args.catalog:
            catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8"))
            source = f"catalog-file:{args.catalog}"
        else:
            catalog = fetch_catalog(args.endpoint, auth_env=args.auth_env)
            source = f"GET {_endpoint(args.endpoint)}/api/model"
        observed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        snapshot = build_pool(catalog, observed_at=observed_at, source=source)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.snapshot:
        Path(args.snapshot).write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    if args.json:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
    else:
        print(f"pool ({len(snapshot['pool'])}):")
        for entry in snapshot["pool"]:
            ctx = entry["context_window_tokens"]
            print(f"  {entry['ref']}  contexto={ctx if ctx else 'desconhecido'}")
        print(f"excluídos ({len(snapshot['excluded'])}):")
        for entry in snapshot["excluded"]:
            print(f"  {entry['ref'] or '?'}  {','.join(entry['reasons'])}")
        if args.snapshot:
            print(f"snapshot: {args.snapshot}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
