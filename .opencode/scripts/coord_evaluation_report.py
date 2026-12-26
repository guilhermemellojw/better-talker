#!/usr/bin/env python3
"""Agregador da avaliação integrada (P1.7/D-014): nota por modelo e tarefa.

Somente leitura: lê o estado único do despachante
(``~/.local/state/better-talker/dispatcher/state.json``) e imprime, em
markdown pronto para colar no arquivo de métricas, a primeira nota de
cada modelo por tipo de tarefa a partir dos registros de avaliação
coletados desde a P1.3: missões/tentativas, sucesso, falha, blocked,
unknown, retrabalho, tokens médios, custo e limites atingidos.

Nenhuma rede, nenhuma escrita, nenhum dado inventado: registro sem
tokens/custo observados conta como ``—`` na média, não como zero;
modelo sem registro não aparece. A nota é descritiva (contagem e
taxas), não um escore composto — com poucas missões, escore fingiria
precisão que o dado não tem. Limites vêm de ``model_limits`` do estado
(última marcação por modelo) somados às avaliações cuja razão indica
limite, sem dupla contagem da mesma missão/tentativa.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from typing import Any, Optional, Sequence

sys.dont_write_bytecode = True

DEFAULT_STATE = os.path.expanduser(
    "~/.local/state/better-talker/dispatcher/state.json")
OUTCOMES = ("success", "failure", "blocked", "unknown")
_LIMIT_HINTS = ("limite", "limit", "quota", "rate limit", "429")


class ReportError(Exception):
    pass


def load_state(state_path: str) -> dict[str, Any]:
    if not os.path.exists(state_path):
        raise ReportError(f"estado não encontrado: {state_path}")
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    if not isinstance(state, dict) or \
            not isinstance(state.get("evaluations"), list):
        raise ReportError(f"estado inválido: {state_path}")
    if not isinstance(state.get("model_limits"), dict):
        state["model_limits"] = {}
    return state


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _tokens_total(tokens: Any) -> Optional[float]:
    if not isinstance(tokens, dict):
        return None
    parts = [_num(tokens.get(k)) for k in ("input", "output", "reasoning")]
    if all(p is None for p in parts):
        return None
    return sum(p or 0 for p in parts)


def _is_limit(evaluation: dict[str, Any]) -> bool:
    reason = str(evaluation.get("reason") or "").lower()
    return any(hint in reason for hint in _LIMIT_HINTS)


def aggregate(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Uma linha por (modelo, tipo de tarefa), ordenada para leitura."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for evaluation in state["evaluations"]:
        if not isinstance(evaluation, dict):
            continue
        model = evaluation.get("model_ref") or "(sem modelo)"
        task = evaluation.get("task_type") or "(sem tipo)"
        row = groups.setdefault((model, task), {
            "model_ref": model, "task_type": task,
            "cost_category": evaluation.get("cost_category"),
            "attempts": 0, "missions": set(),
            "outcomes": defaultdict(int), "rework": 0,
            "tokens": [], "costs": [], "limits": 0,
            "paid_selections": 0,
        })
        row["attempts"] += 1
        if evaluation.get("mission_id"):
            row["missions"].add(evaluation["mission_id"])
        outcome = evaluation.get("outcome")
        row["outcomes"][outcome if outcome in OUTCOMES else "unknown"] += 1
        rework = _num(evaluation.get("rework_count"))
        row["rework"] += int(rework) if rework else 0
        total = _tokens_total(evaluation.get("tokens"))
        if total is not None:
            row["tokens"].append(total)
        cost = _num(evaluation.get("cost"))
        if cost is not None:
            row["costs"].append(cost)
        if _is_limit(evaluation):
            row["limits"] += 1
        if str(evaluation.get("selection") or "").startswith("paid_included"):
            row["paid_selections"] += 1
    rows = []
    for row in groups.values():
        attempts = row["attempts"]
        rows.append({
            "model_ref": row["model_ref"],
            "task_type": row["task_type"],
            "cost_category": row["cost_category"],
            "missions": len(row["missions"]),
            "attempts": attempts,
            "success": row["outcomes"]["success"],
            "failure": row["outcomes"]["failure"],
            "blocked": row["outcomes"]["blocked"],
            "unknown": row["outcomes"]["unknown"],
            "success_rate": (row["outcomes"]["success"] / attempts
                             if attempts else None),
            "rework": row["rework"],
            "tokens_avg": (sum(row["tokens"]) / len(row["tokens"])
                           if row["tokens"] else None),
            "cost_total": sum(row["costs"]) if row["costs"] else None,
            "limits": row["limits"],
            "paid_selections": row["paid_selections"],
        })
    rows.sort(key=lambda r: (r["task_type"], -(r["success_rate"] or 0),
                             r["model_ref"]))
    return rows


def _fmt(value: Optional[float], *, digits: int = 0) -> str:
    if value is None:
        return "—"
    return f"{value:,.{digits}f}".replace(",", "X").replace(".", ",") \
        .replace("X", ".")


def render_markdown(state: dict[str, Any]) -> str:
    rows = aggregate(state)
    limits = state.get("model_limits") or {}
    lines = [
        "## Nota dos modelos por tipo de tarefa (avaliação integrada, D-014)",
        "",
        f"Registros de avaliação: **{len(state['evaluations'])}** "
        f"tentativa(s). Nota descritiva, sem escore composto: com poucas "
        f"missões, a contagem é o dado.",
        "",
    ]
    if not rows:
        lines += ["_Nenhum registro de avaliação no estado — rode as "
                  "missões de medição antes de concluir._", ""]
    else:
        lines += [
            "| Modelo | Tarefa | Missões | Tentativas | Sucesso | Falha "
            "| Blocked | Unknown | Taxa de sucesso | Retrabalho "
            "| Tokens médios/tentativa | Custo total | Limites | Pago c/ critério |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for row in rows:
            rate = ("—" if row["success_rate"] is None else
                    f"{row['success_rate'] * 100:.0f}%")
            lines.append(
                f"| `{row['model_ref']}` | {row['task_type']} "
                f"| {row['missions']} | {row['attempts']} "
                f"| {row['success']} | {row['failure']} "
                f"| {row['blocked']} | {row['unknown']} | {rate} "
                f"| {row['rework']} | {_fmt(row['tokens_avg'])} "
                f"| {_fmt(row['cost_total'], digits=4)} "
                f"| {row['limits']} | {row['paid_selections']} |")
        lines.append("")
    if limits:
        lines += ["Modelos com marcação de limite no estado "
                  "(última marcação por modelo):", ""]
        for ref in sorted(limits):
            info = limits[ref] or {}
            lines.append(
                f"- `{ref}` — limitado em {info.get('limited_at', '—')}, "
                f"cooldown até {info.get('cooldown_until', '—')} "
                f"(missão {info.get('source_mission_id', '—')})")
        lines.append("")
    else:
        lines += ["Nenhum modelo com marcação de limite no estado.", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Nota dos modelos por tipo de tarefa (P1.7); "
                    "somente leitura do estado do despachante")
    parser.add_argument("--state", default=DEFAULT_STATE,
                        help="arquivo de estado único do despachante")
    parser.add_argument("--json", action="store_true",
                        help="emite as linhas agregadas em JSON")
    args = parser.parse_args(argv)
    try:
        state = load_state(args.state)
    except (ReportError, OSError, ValueError) as exc:
        print(json.dumps({"blocked": True, "reason": str(exc)},
                         ensure_ascii=False))
        return 2
    if args.json:
        print(json.dumps(aggregate(state), ensure_ascii=False,
                         indent=2, sort_keys=True))
    else:
        print(render_markdown(state))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
