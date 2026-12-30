#!/usr/bin/env python3
"""Testes host-only do agregador de avaliação P1.7 (estado sintético)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_evaluation_report as report  # noqa: E402


def _evaluation(**overrides):
    base = {
        "mission_id": "MISS-001", "attempt": 1, "task_type": "docs",
        "agent": "A", "model_ref": "opencode/hy4-flash-free",
        "cost_category": "free", "selection": "pool_free_first",
        "outcome": "success", "reason": None, "cost": 0,
        "tokens": {"input": 6000, "output": 300, "reasoning": 0,
                   "cache": {"read": 1000, "write": 0}},
        "rework_count": 0,
    }
    base.update(overrides)
    return base


STATE = {
    "missions": {},
    "evaluations": [
        _evaluation(),
        _evaluation(mission_id="MISS-002", outcome="failure",
                    reason="limite durante a execução (429)",
                    tokens={"input": 5000, "output": 100, "reasoning": 50},
                    rework_count=1),
        _evaluation(mission_id="MISS-002", attempt=2,
                    model_ref="opencode-go/beam-contributor#high",
                    tokens={"input": 5478, "output": 533, "reasoning": 210}),
        _evaluation(mission_id="MISS-003", task_type="codigo",
                    model_ref="opencode-go/deepseek-v4.1-flash",
                    cost_category="included",
                    selection="paid_included:avaliacao",
                    outcome="unknown", cost=None, tokens=None),
    ],
    "model_limits": {
        "opencode/hy4-flash-free": {
            "limited_at": "2026-12-26T16:00:00+00:00",
            "cooldown_until": "2026-12-26T17:00:00+00:00",
            "source_mission_id": "MISS-002",
        },
    },
}


class AggregateTest(unittest.TestCase):
    def test_nota_por_modelo_e_tarefa(self):
        rows = {(r["model_ref"], r["task_type"]): r
                for r in report.aggregate(STATE)}
        hy4 = rows[("opencode/hy4-flash-free", "docs")]
        self.assertEqual(hy4["missions"], 2)
        self.assertEqual(hy4["attempts"], 2)
        self.assertEqual((hy4["success"], hy4["failure"]), (1, 1))
        self.assertEqual(hy4["success_rate"], 0.5)
        self.assertEqual(hy4["rework"], 1)
        self.assertEqual(hy4["limits"], 1)
        self.assertAlmostEqual(hy4["tokens_avg"],
                               (6300 + 5150) / 2)
        self.assertEqual(hy4["cost_total"], 0)
        beam = rows[("opencode-go/beam-contributor#high", "docs")]
        self.assertEqual(beam["success_rate"], 1.0)
        pago = rows[("opencode-go/deepseek-v4.1-flash", "codigo")]
        self.assertEqual(pago["unknown"], 1)
        self.assertEqual(pago["paid_selections"], 1)
        # sem tokens/custo observados: média ausente, nunca zero inventado
        self.assertIsNone(pago["tokens_avg"])
        self.assertIsNone(pago["cost_total"])

    def test_estado_vazio_sem_inventar(self):
        state = {"missions": {}, "evaluations": [], "model_limits": {}}
        self.assertEqual(report.aggregate(state), [])
        markdown = report.render_markdown(state)
        self.assertIn("Nenhum registro", markdown)

    def test_markdown_pronto_para_colar(self):
        markdown = report.render_markdown(STATE)
        self.assertIn("| `opencode/hy4-flash-free` | docs |", markdown)
        self.assertIn("50%", markdown)
        self.assertIn("cooldown até", markdown)

    def test_load_state_invalido_falha_fechado(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            with self.assertRaises(report.ReportError):
                report.load_state(path)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"evaluations": "não é lista"}, handle)
            with self.assertRaises(report.ReportError):
                report.load_state(path)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(STATE, handle)
            self.assertEqual(
                len(report.load_state(path)["evaluations"]), 4)


if __name__ == "__main__":
    unittest.main()
