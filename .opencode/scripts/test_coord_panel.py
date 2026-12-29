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
            "evaluations": [{
                "mission_id": "MISS-X-001", "cost": 0,
                "cost_category": "free", "tokens": {"input": 700, "output": 300},
                "finished_at": __import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc).isoformat(),
            }],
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
        self.assertEqual(snap["usage"]["missions"], 1)
        self.assertEqual(snap["usage"]["tokens"], 1000)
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


class ControlsTest(unittest.TestCase):
    def test_pause_resume_and_resume_mission(self):
        import tempfile, pathlib, json
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "queue").mkdir()
            (root / "queue" / "1.json").write_text(json.dumps(
                {"mission_id": "MISS-X-001", "instructions": "x"}))
            self.assertTrue(coord_panel.set_paused(True, root)["paused"])
            self.assertTrue((root / "PAUSED").exists())
            self.assertFalse(coord_panel.set_paused(False, root)["paused"])
            result = coord_panel.resume_mission("MISS-X-001", root)
            self.assertTrue(result["ok"])
            self.assertEqual(result["mission_id"], "MISS-X-001-R1")
            self.assertTrue((root / "queue" / "2.json").exists())
