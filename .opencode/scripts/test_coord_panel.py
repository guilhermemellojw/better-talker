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


class VisualPanelTest(unittest.TestCase):
    def test_scene_shows_working_and_sleeping_agents(self):
        snap = {
            "paused": False, "usage": {"missions": 3, "tokens": 10},
            "pending_queue": [], "pending_proposals": [{"file": "p.json", "data": {"mission": {"mission_id": "M3"}}}],
            "auto_config": {}, "coordinator_config": {},
            "escalations": [], "results": [],
            "missions": [
                {"mission_id": "M1", "state": "RUNNING", "agent": "A",
                 "attempt": 1, "model": "x", "block_reason": None},
                {"mission_id": "M2", "state": "MODEL_LIMITED",
                 "agent": "B", "attempt": 3, "model": "y",
                 "block_reason": "limite"},
            ],
        }
        page = coord_panel.render(snap)
        self.assertIn("desk working", page)
        self.assertIn("desk sleeping", page)
        self.assertIn("manifest.webmanifest", page)
        self.assertIn("/api/session?mission=", page)

    def test_session_without_session_id_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = coord_panel.session_messages("X", pathlib.Path(tmp))
        self.assertFalse(result["ok"])

if __name__ == "__main__":
    unittest.main()
