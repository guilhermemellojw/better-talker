#!/usr/bin/env python3
"""Testes host-only de /api/session?seat= (S3)."""
from __future__ import annotations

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

NOW = None


def make_registry(root: Path) -> dict:
    (root / "dispatcher").mkdir(parents=True, exist_ok=True)
    (root / "worktrees" / "worker-1").mkdir(parents=True, exist_ok=True)
    (root / "worktrees" / "worker-2").mkdir(parents=True, exist_ok=True)
    (root / "queue").mkdir(exist_ok=True)
    (root / "results").mkdir(exist_ok=True)
    return {"projects": [{
        "id": "bt", "name": "Better Talker", "monogram": "BT",
        "color": "#3b82f6", "state_dir": str(root),
        "repo_path": str(root / "repo"),
        "capabilities": {"automation": True, "actions": True},
    }]}


def write_state(root: Path, missions: dict) -> None:
    (root / "dispatcher" / "state.json").write_text(json.dumps({
        "missions": missions, "evaluations": [], "model_limits": {}}),
        encoding="utf-8")


def mission(mid, seat_worktree, state, session="ses_x", agent="A"):
    return {
        "mission_id": mid, "agent": agent, "state": state,
        "task_type": "diagnostico-produto", "scope": "x",
        "instructions": "x", "authorization_reference": "s3-test",
        "attempt": 1, "session_id": session,
        "worktree": str(root_worktree(seat_worktree)),
        "dispatched_at": "2027-01-02T10:00:00+00:00",
        "updated_at": "2027-01-02T10:00:00+00:00",
        "worktree_status_known": True, "changed_files": [],
        "pending_permissions": 0,
        "coordinator": {"cycle_id": "C", "item_id": "AUTO-16"},
    }


def root_worktree(seat):
    # placeholder replaced below
    return seat


class SessionSeatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "worktrees" / "worker-1").mkdir(parents=True, exist_ok=True)
        (self.root / "worktrees" / "worker-2").mkdir(parents=True, exist_ok=True)
        self.registry = make_registry(self.root)

    def _mission(self, mid, seat, state, session="ses_x", agent="A"):
        wt = self.root / "worktrees" / seat
        wt.mkdir(parents=True, exist_ok=True)
        return {
            "mission_id": mid, "agent": agent, "state": state,
            "task_type": "diagnostico-produto", "scope": "x",
            "instructions": "x", "authorization_reference": "s3-test",
            "attempt": 1, "session_id": session,
            "worktree": str(wt),
            "dispatched_at": "2027-01-02T10:00:00+00:00",
            "updated_at": "2027-01-02T10:00:00+00:00",
            "worktree_status_known": True, "changed_files": [],
            "pending_permissions": 0,
            "coordinator": {"cycle_id": "C", "item_id": "AUTO-16"},
        }

    def test_mission_precedence_over_seat(self):
        ms = {
            "M1": self._mission("M1", "worker-1", "RUNNING", session="ses_1"),
        }
        write_state(self.root, ms)
        with mock.patch.object(coord_panel, "session_messages",
                               wraps=coord_panel.session_messages) as sm:
            res = coord_panel.session_messages("M1", state_dir=self.root,
                                            seat="worker-2")
        self.assertEqual(res["mission_id"], "M1")
        self.assertNotIn("active", res)  # mission path doesn't set active

    def test_seat_zero_active(self):
        write_state(self.root, {})
        res = coord_panel.session_messages("", state_dir=self.root,
                                          seat="worker-1")
        self.assertTrue(res["ok"])
        self.assertEqual(res["seat"], "worker-1")
        self.assertFalse(res["active"])
        self.assertEqual(res["reason"],
                         "sem missão ativa no assento")

    def test_seat_ambiguous(self):
        ms = {
            "M1": self._mission("M1", "worker-1", "RUNNING"),
            "M2": self._mission("M2", "worker-1", "UNKNOWN"),
        }
        write_state(self.root, ms)
        res = coord_panel.session_messages("", state_dir=self.root,
                                          seat="worker-1")
        self.assertTrue(res["ok"])
        self.assertFalse(res["active"])
        self.assertEqual(res["reason"], "ambíguo; reconcilie antes")

    def test_seat_single_active_resolves_mission(self):
        ms = {
            "M1": self._mission("M1", "worker-1", "RUNNING", session=""),
        }
        write_state(self.root, ms)
        res = coord_panel.session_messages("", state_dir=self.root,
                                          seat="worker-1")
        # no session_id -> mission sem sessão registrada, but mission resolved
        self.assertFalse(res["ok"])
        self.assertIn("sessão", res["error"])
        self.assertEqual(res["mission_id"], "M1")

    def test_seat_ignores_terminal_states(self):
        ms = {
            "M1": self._mission("M1", "worker-1", "COMPLETED"),
        }
        write_state(self.root, ms)
        res = coord_panel.session_messages("", state_dir=self.root,
                                          seat="worker-1")
        self.assertTrue(res["ok"])
        self.assertFalse(res["active"])
        self.assertEqual(res["reason"],
                         "sem missão ativa no assento")

    def test_no_mission_no_seat(self):
        write_state(self.root, {})
        res = coord_panel.session_messages("", state_dir=self.root)
        self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main()
