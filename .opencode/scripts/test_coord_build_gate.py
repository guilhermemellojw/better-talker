#!/usr/bin/env python3
"""Testes do wrapper/semáforo global de compilação (AUTO-11/T1)."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_build_gate as gate  # noqa: E402


FAKE_GRADLEW = """#!/bin/bash
echo "START $$" >> "$BT_TEST_LOG"
sleep "${BT_TEST_SLEEP:-0.25}"
echo "ARGS $$ $*" >> "$BT_TEST_LOG"
echo "END $$" >> "$BT_TEST_LOG"
exit "${BT_TEST_EXIT:-0}"
"""


class BuildGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.worktree = self.root / "wt"
        android = self.worktree / "android"
        android.mkdir(parents=True)
        gradlew = android / "gradlew"
        gradlew.write_text(FAKE_GRADLEW, encoding="utf-8")
        gradlew.chmod(gradlew.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
        self.lock_dir = self.root / "locks"
        self.log = self.root / "build.log"
        self.env = {**os.environ, "BT_TEST_LOG": str(self.log),
                    "BT_TEST_SLEEP": "0.25"}

    def wrapper(self, *extra, env=None):
        return subprocess.Popen(
            [sys.executable, str(Path(gate.__file__).resolve()),
             "--worktree", str(self.worktree),
             "--lock-dir", str(self.lock_dir), *extra],
            env=env or self.env)

    def test_build_command_is_anchored_no_wildcard(self):
        command = gate.build_command(self.worktree)
        self.assertIn(str(Path(gate.__file__).resolve()), command)
        self.assertIn(str(self.worktree.resolve()), command)
        self.assertNotIn("*", command)

    def test_wrapper_runs_fake_gradle_with_heap_and_no_daemon(self):
        proc = self.wrapper("--max-parallel", "1")
        self.assertEqual(proc.wait(timeout=10), 0)
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("--no-daemon", text)
        self.assertIn("-Xmx1536m", text)
        self.assertIn(gate.DEFAULT_TASK, text)

    def test_semaphore_serializes_builds_and_releases_after_failure(self):
        first = self.wrapper("--max-parallel", "1")
        time.sleep(0.08)
        second = self.wrapper("--max-parallel", "1")
        self.assertEqual(first.wait(timeout=10), 0)
        self.assertEqual(second.wait(timeout=10), 0)
        events = [line.split()[0] for line in
                  self.log.read_text(encoding="utf-8").splitlines()
                  if line.startswith(("START", "END"))]
        self.assertEqual(events, ["START", "END", "START", "END"])
        # falha libera o slot para a próxima compilação
        fail_env = dict(self.env, BT_TEST_EXIT="1")
        failed = self.wrapper("--max-parallel", "1", env=fail_env)
        self.assertEqual(failed.wait(timeout=10), 1)
        ok = self.wrapper("--max-parallel", "1")
        self.assertEqual(ok.wait(timeout=10), 0)

    def test_acquire_slot_rejects_symlink_lock(self):
        self.lock_dir.mkdir(parents=True)
        target = self.root / "target"
        target.write_text("x")
        (self.lock_dir / "build-slot-1.lock").symlink_to(target)
        with self.assertRaises(OSError):
            gate.acquire_slot(self.lock_dir, 1, timeout=1)

    def test_configured_max_parallel_from_auto_json(self):
        state = self.root / "state"
        (state / "dispatcher").mkdir(parents=True)
        (state / "dispatcher" / "auto.json").write_text(
            json.dumps({"max_parallel_builds": 2}))
        self.assertEqual(gate.configured_max_parallel(state), 2)
        (state / "dispatcher" / "auto.json").write_text(
            json.dumps({"max_parallel_builds": 9}))
        self.assertEqual(gate.configured_max_parallel(state), 1)


if __name__ == "__main__":
    unittest.main()
