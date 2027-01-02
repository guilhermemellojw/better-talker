#!/usr/bin/env python3
"""Testes host-only de estados honestos e expiração órfã no painel (S2)."""
from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_panel  # noqa: E402
import coord_panel_v2  # noqa: E402
import coord_ops  # noqa: E402

NOW = datetime.datetime.now(datetime.timezone.utc)
OLD = (NOW - datetime.timedelta(hours=5)).isoformat().replace("+00:00", "Z")
RECENT = (NOW - datetime.timedelta(minutes=2)).isoformat().replace("+00:00", "Z")


def make_registry(root: Path, *, actions: bool = True) -> dict:
    (root / "dispatcher").mkdir(parents=True, exist_ok=True)
    (root / "worktrees" / "worker-1").mkdir(parents=True, exist_ok=True)
    (root / "queue").mkdir(exist_ok=True)
    (root / "results").mkdir(exist_ok=True)
    (root / "proposals").mkdir(exist_ok=True)
    return {"projects": [{
        "id": "bt", "name": "Better Talker", "monogram": "BT",
        "color": "#3b82f6", "state_dir": str(root),
        "repo_path": str(root / "repo"),
        "capabilities": {"automation": True, "actions": actions},
    }]}


def write_mission(root: Path, *, state="UNKNOWN", updated=OLD) -> None:
    mission = {
        "mission_id": "M-STALE", "agent": "A", "state": state,
        "task_type": "diagnostico-produto", "scope": "x",
        "instructions": "x", "authorization_reference": "s2-test",
        "attempt": 1, "session_id": "ses_x",
        "worktree": str(root / "worktrees" / "worker-1"),
        "dispatched_at": OLD, "updated_at": updated,
        "worktree_status_known": True, "changed_files": [],
        "pending_permissions": 0,
        "coordinator": {"cycle_id": "C-STALE", "item_id": "AUTO-16"},
    }
    (root / "dispatcher" / "state.json").write_text(json.dumps({
        "missions": {"M-STALE": mission}, "evaluations": [],
        "model_limits": {}}), encoding="utf-8")


class StaleClassificationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.registry = make_registry(self.root)

    def test_stale_unknown_aparece_em_scene_agents_decisions_attention(self):
        write_mission(self.root)
        scene = coord_panel.scene_api("bt", self.registry)
        self.assertEqual(len(scene["stale_unknown"]), 1)
        self.assertEqual(scene["stale_unknown"][0]["mission_id"], "M-STALE")
        self.assertGreaterEqual(scene["stale_unknown"][0]["stale_seconds"], 18000)
        seat = next(s for s in scene["seats"] if s["id"] == "worker-1")
        self.assertEqual(seat["state"], "stale")
        self.assertIn("sem sinal há", seat["text"])
        self.assertIn("requer reconciliação", seat["text"])
        self.assertNotIn("Executando", seat["text"])
        agents = coord_panel.agents_api("bt", self.registry)
        self.assertEqual(agents["stale_unknown"], scene["stale_unknown"])
        decisions = coord_panel.pending_decisions(
            self.root, allowed=True)
        stale = [d for d in decisions if d.get("kind") == "stale_unknown"]
        self.assertEqual(len(stale), 1)
        self.assertTrue(stale[0]["stale_unknown"])
        self.assertIn("requer reconciliação", stale[0]["title"])
        self.assertEqual(stale[0]["actions"], ["expire_unknown"])
        overview = coord_panel.collect_overview(
            self.registry, include_github=False)
        with mock.patch.object(coord_panel, "collect_overview",
                               return_value=overview):
            attention = coord_panel.attention_api(self.registry)
        a = [i for i in attention["items"]
             if i.get("kind") == "stale_unknown"]
        self.assertEqual(len(a), 1)
        self.assertTrue(a[0]["stale_unknown"])
        self.assertEqual(a[0]["stale_seconds"],
                         scene["stale_unknown"][0]["stale_seconds"])

    def test_recent_unknown_nao_e_stale(self):
        write_mission(self.root, updated=RECENT)
        scene = coord_panel.scene_api("bt", self.registry)
        self.assertEqual(scene["stale_unknown"], [])
        decisions = coord_panel.pending_decisions(self.root, allowed=True)
        self.assertFalse(any(d.get("kind") == "stale_unknown"
                             for d in decisions))

    def test_sem_timestamp_confiavel_nao_classifica(self):
        write_mission(self.root)
        path = self.root / "dispatcher" / "state.json"
        data = json.loads(path.read_text())
        data["missions"]["M-STALE"].pop("dispatched_at")
        data["missions"]["M-STALE"].pop("updated_at")
        path.write_text(json.dumps(data), encoding="utf-8")
        scene = coord_panel.scene_api("bt", self.registry)
        self.assertEqual(scene["stale_unknown"], [])

    def test_allowed_false_sem_confirmacao_e_render_chamados(self):
        write_mission(self.root)
        read_only = make_registry(Path(self.tmp.name) / "ro", actions=False)[
            "projects"][0]
        read_only["state_dir"] = str(self.root)
        snap = coord_panel.snapshot(self.root, allowed_actions=False)
        decisions = coord_panel.pending_decisions(
            self.root, snap=snap, allowed=False)
        stale = [d for d in decisions if d.get("kind") == "stale_unknown"]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["actions"], [])
        overview = coord_panel.collect_overview(
            self.registry, include_github=False)
        payload = coord_panel.Handler._v2_canonical_payload(None, overview)
        html = coord_panel_v2.render_chamados({
            "registry": self.registry,
            "decisions": payload["decisions"],
            "attention_items": payload["attention_items"],
            "info_items": payload["info_items"],
            "canonical": payload["canonical"],
        })
        self.assertIn("/expire-unknown", html)
        self.assertIn("Reconciliar / Expirar órfão", html)
        self.assertIn('data-v2-confirm-text=', html)
        self.assertIn('name="allowed" value="1"', html)
        # projeto somente leitura: allowed=false com motivo
        ro_snap = coord_panel.snapshot(self.root, allowed_actions=False)
        ro_decisions = coord_panel.pending_decisions(
            self.root, snap=ro_snap, allowed=False)
        self.assertFalse(any("expire_unknown" in (d.get("actions") or [])
                             for d in ro_decisions))

    def test_threading_de_v2_nao_muda(self):
        self.assertIn("stale_unknown", coord_panel_v2.INVENTORY[
            "decision_kinds"])
        self.assertIn("/expire-unknown",
                      coord_panel_v2.INVENTORY["post_routes"])
        self.assertIn("stale_unknown", coord_panel_v2._ACTIONABLE_KINDS)


if __name__ == "__main__":
    unittest.main()
