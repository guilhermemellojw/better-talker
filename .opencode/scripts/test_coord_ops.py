#!/usr/bin/env python3
"""Testes do Item 4: higiene (status/archive) e reconciliação de worktrees."""
from __future__ import annotations

import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_ops  # noqa: E402


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data,
                    encoding="utf-8")


def _old(path, hours=48):
    ts = time.time() - hours * 3600
    os.utime(path, (ts, ts))


def _git(path, *args):
    return subprocess.run(
        ["git", "-C", str(path), *args], capture_output=True, text=True,
        check=True)


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)],
                   check=True)
    _git(path, "config", "user.email", "teste@local")
    _git(path, "config", "user.name", "Teste")
    return path


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "state"
        for name in ("queue", "proposals", "escalations", "dispatcher",
                     "results", "worktrees"):
            (self.root / name).mkdir(parents=True)
        today = __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat()
        _write(self.root / "dispatcher" / "state.json", {
            "missions": {
                "MISS-RUN": {
                    "mission_id": "MISS-RUN", "state": "RUNNING",
                    "agent": "A", "attempt": 1,
                    "worktree": str(self.root / "worktrees" / "worker-1"),
                    "dispatched_at": today,
                    "session_id": "ses_r",
                },
                "MISS-DONE": {
                    "mission_id": "MISS-DONE", "state": "COMPLETED",
                    "agent": "B", "attempt": 2,
                },
            },
            "evaluations": [{
                "mission_id": "MISS-RUN", "dispatched_at": today,
                "tokens": {"input": 700, "output": 300},
                "cost": 0, "cost_category": "free",
            }],
            "auto_answer_counts": {"BL-1-ciclo-1": 1},
        })
        _write(self.root / "dispatcher" / "auto.json", {
            "enabled": True, "max_missions_per_day": 10,
            "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 1.5,
            "workers": 2, "question_timeout_seconds": 300,
        })
        _write(self.root / "worktrees" / "seat-leases.json",
               {"worker-1": {"cycle_id": "BL-1-ciclo-1"}})
        _write(self.root / "question-waits.json", {
            "ses_q:f1": {
                "mission_id": "MISS-RUN", "agent": "A",
                "worktree": str(self.root / "worktrees" / "worker-1"),
                "title": "Qual caminho?",
                "first_seen": today,
            },
        })
        _write(self.root / "DEV-WINDOW", {
            "until": "2027-01-01T00:00:00Z",
            "activated_at": "2026-12-31T00:00:00Z",
        })
        _write(self.root / "queue" / "001.json",
               {"mission_id": "MISS-DONE"})
        _write(self.root / "proposals" / "p1.json", {
            "action": "propose", "mission": {"mission_id": "MISS-DONE"}})
        _write(self.root / "escalations" / "e1.json", {
            "pr_url": "https://example.invalid/pull/1",
            "reason": "pronto_para_merge",
        })
        # worktree worker-1 suja e com missão ativa
        wt = _init_repo(self.root / "worktrees" / "worker-1")
        (wt / "a.txt").write_text("base\n")
        _git(wt, "add", ".")
        _git(wt, "commit", "-qm", "init")
        (wt / "a.txt").write_text("sujo\n")
        # worktree worker-2 limpa
        wt2 = _init_repo(self.root / "worktrees" / "worker-2")
        (wt2 / "b.txt").write_text("base\n")
        _git(wt2, "add", ".")
        _git(wt2, "commit", "-qm", "init")

    def test_status_summarizes_everything(self):
        data = coord_ops.status(self.root)
        self.assertTrue(data["ok"])
        self.assertEqual(data["queue"]["count"], 1)
        self.assertEqual(data["proposals"]["count"], 1)
        self.assertEqual(data["escalations"]["count"], 1)
        self.assertEqual(data["active_missions"]["count"], 1)
        self.assertEqual(data["active_missions"]["items"][0]["mission_id"],
                         "MISS-RUN")
        self.assertEqual(data["leases"]["worker-1"]["cycle_id"],
                         "BL-1-ciclo-1")
        dirty = data["dirty_worktrees"]
        self.assertEqual(len(dirty), 1)
        self.assertEqual(dirty[0]["seat"], "worker-1")
        self.assertTrue(dirty[0]["active"])
        self.assertEqual(dirty[0]["active_mission_id"], "MISS-RUN")
        self.assertEqual(data["question_waits"]["count"], 1)
        self.assertEqual(data["auto_answer_counts"],
                         {"BL-1-ciclo-1": 1})
        self.assertTrue(data["dev_window"]["active"])
        self.assertEqual(data["dev_window"]["until"],
                         "2027-01-01T00:00:00Z")
        budget = data["budget"]
        self.assertEqual(budget["limits"]["max_missions_per_day"], 10)
        self.assertEqual(budget["limits"]["max_tokens_per_day"], 5000)
        self.assertEqual(budget["usage"]["missions"], 1)
        self.assertEqual(budget["usage"]["tokens"], 1000.0)
        self.assertEqual(budget["remaining"]["missions"], 9)
        self.assertEqual(budget["remaining"]["tokens"], 4000.0)
        self.assertEqual(budget["remaining"]["paid_cost"], 1.5)
        self.assertTrue(budget["enabled"])
        self.assertEqual(budget["question_timeout_seconds"], 300)

    def test_status_empty_and_legacy_state_file(self):
        empty = coord_ops.status(pathlib.Path(self.tmp.name) / "vazio")
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["queue"]["count"], 0)
        self.assertFalse(empty["dev_window"]["active"])
        # aceita state.json e dispatcher/ como apontadores para a raiz
        for target in (self.root / "dispatcher",
                       self.root / "dispatcher" / "state.json"):
            self.assertEqual(coord_ops.resolve_state_root(target),
                             self.root.resolve())

    def test_status_never_reconciles_automatically(self):
        coord_ops.status(self.root)
        self.assertFalse((self.root / "reconciliation").exists())
        out = subprocess.run(
            ["git", "-C", str(self.root / "worktrees" / "worker-1"),
             "branch", "--list", "reconcile/*"],
            capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.strip(), "")

    def test_cli_status_json_and_state_arg_orders(self):
        import io
        import contextlib
        for argv in (["--state-dir", str(self.root), "status"],
                     ["status", "--state-dir", str(self.root)]):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = coord_ops.main(argv)
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["state_dir"], str(self.root.resolve()))
            self.assertTrue(payload["dev_window"]["active"])


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "state"
        for name in ("queue", "proposals", "escalations", "dispatcher"):
            (self.root / name).mkdir(parents=True)
        _write(self.root / "dispatcher" / "state.json", {
            "missions": {
                "MISS-DONE": {"mission_id": "MISS-DONE",
                              "state": "COMPLETED"},
                "MISS-BLOCK": {"mission_id": "MISS-BLOCK",
                               "state": "BLOCKED_LIMIT"},
                "MISS-ACTIVE": {"mission_id": "MISS-ACTIVE",
                                "state": "RUNNING"},
                "MISS-UNK": {"mission_id": "MISS-UNK", "state": "UNKNOWN",
                             "session_id": "ses_u"},
                "MISS-LIM": {"mission_id": "MISS-LIM",
                             "state": "MODEL_LIMITED"},
            },
            "evaluations": [],
        })

    def _file(self, category, name, data, *, hours=None):
        path = self.root / category / name
        _write(path, data)
        if hours is not None:
            _old(path, hours)
        return path

    def test_dry_run_is_default_and_never_moves_or_audits(self):
        self._file("queue", "done.json",
                   {"mission_id": "MISS-DONE"})
        self._file("queue", "orphan.json",
                   {"mission_id": "MISS-OLD"}, hours=48)
        result = coord_ops.archive_artifacts(self.root)
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["moved"], [])
        self.assertEqual(result["planned_count"], 2)
        self.assertTrue((self.root / "queue" / "done.json").exists())
        self.assertTrue((self.root / "queue" / "orphan.json").exists())
        self.assertFalse((self.root / "queue-arquivo").exists())
        self.assertFalse((self.root / "approvals.jsonl").exists())

    def test_apply_archives_only_terminal_or_old_orphan_preserving_content(self):
        done = self._file("queue", "done.json",
                          {"mission_id": "MISS-DONE", "keep": "x"})
        self._file("queue", "active.json",
                   {"mission_id": "MISS-ACTIVE"}, hours=72)
        self._file("queue", "unknown.json",
                   {"mission_id": "MISS-UNK"}, hours=72)
        self._file("queue", "limited.json",
                   {"mission_id": "MISS-LIM"}, hours=72)
        self._file("queue", "orphan-old.json",
                   {"mission_id": "MISS-OLD"}, hours=48)
        self._file("queue", "orphan-new.json",
                   {"mission_id": "MISS-NEW"})
        self._file("queue", "no-mission-old.json",
                   {"mission_id": None}, hours=48)
        prop = self._file("proposals", "p-done.json", {
            "action": "propose",
            "mission": {"mission_id": "MISS-DONE"}}, hours=1)
        self._file("proposals", "p-active.json", {
            "action": "propose",
            "mission": {"mission_id": "MISS-ACTIVE"}})
        self._file("proposals", "p-new.json", {
            "action": "propose",
            "mission": {"mission_id": "MISS-NEW"}})
        esc_old = self._file("escalations", "push-old.json",
                             {"pr_url": "https://x/pull/2",
                              "reason": "pronto_para_merge"},
                             hours=48)
        self._file("escalations", "push-new.json",
                   {"pr_url": "https://x/pull/3",
                    "reason": "pronto_para_merge"})
        self._file("queue", "block.json",
                   {"mission_id": "MISS-BLOCK"})
        before = done.read_text(encoding="utf-8")
        result = coord_ops.archive_artifacts(
            self.root, older_than_hours=24, dry_run=False,
            authorized_by="painel")
        self.assertTrue(result["ok"], result)
        moved_files = {(item["category"], item["file"])
                       for item in result["moved"]}
        self.assertEqual(moved_files, {
            ("queue", "done.json"), ("queue", "block.json"),
            ("queue", "orphan-old.json"), ("queue", "no-mission-old.json"),
            ("proposals", "p-done.json"),
            ("escalations", "push-old.json"),
        })
        dest = self.root / "queue-arquivo" / "done.json"
        self.assertEqual(dest.read_text(encoding="utf-8"), before)
        self.assertTrue((self.root / "proposals-arquivo" / "p-done.json")
                        .exists())
        self.assertTrue((self.root / "escalations-arquivo" / "push-old.json")
                        .exists())
        # nada ativo/unknown com sessão/model_limited/recente foi movido
        for name in ("active.json", "unknown.json", "limited.json",
                     "orphan-new.json"):
            self.assertTrue((self.root / "queue" / name).exists(), name)
        self.assertTrue((self.root / "proposals" / "p-active.json").exists())
        self.assertTrue((self.root / "proposals" / "p-new.json").exists())
        self.assertTrue((self.root / "escalations" / "push-new.json").exists())
        skipped = {item["file"]: item["reason"]
                   for item in result["skipped"]}
        self.assertIn("ativa", skipped["active.json"])
        self.assertIn("UNKNOWN com sessão", skipped["unknown.json"])
        self.assertIn("não terminal", skipped["limited.json"])
        audit = [json.loads(line) for line in
                 (self.root / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "archive_artifacts")
        self.assertEqual(audit[-1]["authorized_by"], "painel")
        self.assertIn("MISS-DONE", audit[-1]["mission_ids"])
        self.assertFalse(audit[-1]["dry_run"])
        self.assertEqual(len(audit[-1]["moved"]), 6)

    def test_collision_never_overwrites(self):
        self._file("queue", "done.json", {"mission_id": "MISS-DONE"},
                   hours=0)
        dest_dir = self.root / "queue-arquivo"
        dest_dir.mkdir()
        _write(dest_dir / "done.json", {"pre-existente": True})
        result = coord_ops.archive_artifacts(
            self.root, older_than_hours=24, dry_run=False)
        self.assertTrue(result["ok"], result)
        moved = result["moved"][0]
        self.assertNotEqual(pathlib.Path(moved["destination"]).name,
                            "done.json")
        self.assertTrue((dest_dir / "done.json").exists())
        self.assertEqual(json.loads(
            (dest_dir / "done.json").read_text())["pre-existente"], True)
        self.assertEqual(json.loads(
            pathlib.Path(moved["destination"]).read_text())["mission_id"],
            "MISS-DONE")

    def test_cli_archive_is_dry_run_unless_apply(self):
        path = self._file("queue", "done.json",
                          {"mission_id": "MISS-DONE"})
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = coord_ops.main([
                "archive", "--state-dir", str(self.root),
                "--older-than-hours", "1"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(buf.getvalue())["dry_run"])
        self.assertTrue(path.exists())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = coord_ops.main([
                "archive", "--state-dir", str(self.root),
                "--older-than-hours", "1", "--apply"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["dry_run"])
        self.assertFalse(path.exists())
        self.assertTrue((self.root / "queue-arquivo" / "done.json").exists())


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "state"
        self.root.mkdir()
        self.repo = _init_repo(
            pathlib.Path(self.tmp.name) / "worker-1")
        (self.repo / "a.txt").write_text("base\n")
        (self.repo / "b.txt").write_text("removido\n")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "guia.md").write_text("guia\n")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "init")
        self.base = _git(
            self.repo, "rev-parse", "HEAD").stdout.strip()
        _git(self.repo, "update-ref", "refs/remotes/origin/main",
             self.base)

    def _dirty(self):
        (self.repo / "a.txt").write_text("modificado\n")
        (self.repo / "novo.txt").write_text("novo\n")
        (self.repo / "b.txt").unlink()
        (self.repo / "docs" / "guia.md").write_text("guia alterado\n")

    def _status(self):
        return _git(self.repo, "status", "--porcelain=v1", "-uall").stdout

    def test_reconcile_preserves_branch_and_diff_without_touching_worktree(self):
        self._dirty()
        status_before = self._status()
        head_before = _git(
            self.repo, "rev-parse", "HEAD").stdout.strip()
        index_before = _git(
            self.repo, "diff", "--cached", "--name-only").stdout
        result = coord_ops.reconcile_worktree(
            self.root, self.repo, against="origin/main")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["dirty"])
        self.assertFalse(result["worktree_touched"])
        self.assertFalse(result["branch_existed"])
        branch = result["branch"]
        self.assertRegex(branch, r"^reconcile/worker-1-[0-9a-f]{12}$")
        diff_path = pathlib.Path(result["diff_file"])
        self.assertEqual(diff_path.parent,
                         self.root / "reconciliation")
        self.assertTrue(diff_path.is_file())
        self.assertEqual(stat.S_IMODE(diff_path.stat().st_mode), 0o600)
        diff_text = diff_path.read_text(encoding="utf-8")
        self.assertIn("modificado", diff_text)
        self.assertIn("novo.txt", diff_text)
        self.assertIn("removido", diff_text)
        self.assertIn("guia alterado", diff_text)
        # worktree, HEAD e índice reais intactos
        self.assertEqual(self._status(), status_before)
        self.assertEqual(_git(
            self.repo, "rev-parse", "HEAD").stdout.strip(), head_before)
        self.assertEqual(_git(
            self.repo, "diff", "--cached", "--name-only").stdout,
            index_before)
        self.assertEqual((self.repo / "a.txt").read_text(),
                         "modificado\n")
        self.assertTrue((self.repo / "novo.txt").exists())
        # branch contém os arquivos sujos sobre origin/main
        self.assertEqual(_git(
            self.repo, "show", f"{branch}:a.txt").stdout, "modificado\n")
        self.assertEqual(_git(
            self.repo, "show", f"{branch}:novo.txt").stdout, "novo\n")
        self.assertEqual(_git(
            self.repo, "show", f"{branch}:docs/guia.md").stdout,
            "guia alterado\n")
        deleted = subprocess.run(
            ["git", "-C", str(self.repo), "cat-file", "-e",
             f"{branch}:b.txt"], capture_output=True)
        self.assertNotEqual(deleted.returncode, 0)
        parent = _git(
            self.repo, "rev-list", "--parents", "-n", "1",
            branch).stdout.strip().split()
        self.assertEqual(parent[1], self.base)
        labels = " ".join(item["label"] for item in result["options"])
        self.assertIn("Adotar main", labels)
        self.assertIn("Preservar em branch e liberar assento", labels)
        self.assertIn("Mesclar manualmente", labels)
        audit = [json.loads(line) for line in
                 (self.root / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "reconcile_worktree")
        self.assertEqual(audit[-1]["branch"], branch)

    def test_clean_worktree_does_nothing_and_rejects_invalid(self):
        clean = coord_ops.reconcile_worktree(
            self.root, self.repo, against="origin/main")
        self.assertTrue(clean["ok"])
        self.assertFalse(clean["dirty"])
        self.assertIsNone(clean["branch"])
        self.assertIsNone(clean["diff_file"])
        self.assertFalse((self.root / "reconciliation").exists())
        missing = coord_ops.reconcile_worktree(
            self.root, pathlib.Path(self.tmp.name) / "nao-existe")
        self.assertFalse(missing["ok"])
        bad_ref = coord_ops.reconcile_worktree(
            self.root, self.repo, against="origin/inexistente")
        self.assertFalse(bad_ref["ok"])

    def test_reconcile_rerun_is_idempotent_for_same_content(self):
        self._dirty()
        first = coord_ops.reconcile_worktree(
            self.root, self.repo, against="origin/main")
        self.assertTrue(first["ok"], first)
        second = coord_ops.reconcile_worktree(
            self.root, self.repo, against="origin/main")
        self.assertTrue(second["ok"], second)
        self.assertEqual(second["branch"], first["branch"])
        self.assertTrue(second["branch_existed"])
        self.assertEqual(second["commit"], first["commit"])

    def test_cli_reconcile_prints_result(self):
        self._dirty()
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = coord_ops.main([
                "reconcile", "--state-dir", str(self.root),
                "--worktree", str(self.repo),
                "--against", "origin/main"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertRegex(payload["branch"],
                         r"^reconcile/worker-1-[0-9a-f]{12}$")


if __name__ == "__main__":
    unittest.main()
