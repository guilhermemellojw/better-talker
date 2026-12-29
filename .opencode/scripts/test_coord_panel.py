#!/usr/bin/env python3
"""Testes do painel somente leitura (Fase 5, corte 1)."""
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import coord_panel  # noqa: E402


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        (self.root / "dispatcher").mkdir()
        (self.root / "queue").mkdir()
        (self.root / "proposals").mkdir()
        (self.root / "escalations").mkdir()
        (self.root / "results").mkdir()
        (self.root / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-X-001": {
                    "state": "MODEL_LIMITED", "agent": "A", "attempt": 3,
                    "model": {"ref": "openrouter/exemplo:free"},
                    "block_reason": "teto de tentativas",
                    "result_file": None,
                },
            },
            "usage": {"missions": 5, "tokens": 1000, "paid_cost": 0},
        }))
        (self.root / "dispatcher" / "auto.json").write_text(
            json.dumps({"max_missions_per_day": 20}))
        (self.root / "proposals" / "pronto-para-pr-X.json").write_text(
            json.dumps({"action": "pronto_para_pr"}))
        (self.root / "escalations" / "escalate-1.json").write_text(
            json.dumps({"reason": "pronto_para_merge",
                        "pr_url": "https://example.invalid/pr/1"}))
        (self.root / "results" / "MISS-X-001.md").write_text(
            "# Resultado\n\nRESULTADO MISS-X-001 — Veredito: APROVADO\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_reads_existing_state(self):
        snap = coord_panel.snapshot(self.root)
        self.assertFalse(snap["paused"])
        self.assertEqual(snap["missions"][0]["state"], "MODEL_LIMITED")
        self.assertEqual(snap["missions"][0]["model"],
                         "openrouter/exemplo:free")
        self.assertEqual(snap["usage"]["missions"], 5)
        self.assertEqual(snap["auto_config"]["max_missions_per_day"], 20)
        self.assertEqual(len(snap["proposals"]), 1)
        self.assertEqual(len(snap["escalations"]), 1)
        self.assertIn("APROVADO", snap["results"][0]["verdict_line"])

    def test_snapshot_empty_state_dir(self):
        snap = coord_panel.snapshot(self.root / "inexistente")
        self.assertEqual(snap["missions"], [])
        self.assertEqual(snap["queue"], [])

    def test_render_escapes_and_shows_sections(self):
        page = coord_panel.render(coord_panel.snapshot(self.root))
        self.assertIn("painel de aprovação", page)
        self.assertIn("MODEL_LIMITED", page)
        self.assertIn("pronto_para_merge", page)


if __name__ == "__main__":
    unittest.main()
