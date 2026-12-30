#!/usr/bin/env python3
"""AUTO-11 corte 2: pool de assentos + trava por paths (sem rede real)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_dispatcher_auto as auto  # noqa: E402
import coord_build_gate as build_gate  # noqa: E402
from test_coord_dispatcher import FakeClient  # noqa: E402


WRITE_PERMS = [
    {"action": "*", "resource": "*", "effect": "deny"},
    {"action": "edit", "resource": "src/A.kt", "effect": "allow"},
    {"action": "edit", "resource": "src/B.kt", "effect": "allow"},
]


class WorkerPoolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state_dir = self.root / "state" / "dispatcher"
        self.state_dir.mkdir(parents=True)
        self.state = str(self.state_dir / "state.json")
        self.queue = self.root / "state" / "queue"
        self.queue.mkdir(parents=True)
        self.worktrees = {}
        for name in ("worker-1", "worker-2", "worker-3"):
            wt = self.root / "state" / "worktrees" / name
            (wt / "docs" / "operations").mkdir(parents=True)
            (wt / disp.KERNEL_REL).write_text(
                "# Kernel\n## 2. Gates duros\n", encoding="utf-8")
            (wt / "src").mkdir()
            (wt / "src" / "A.kt").write_text("class A\n")
            (wt / "src" / "B.kt").write_text("class B\n")
            self.worktrees[name] = str(wt)
        self.cred = self.root / "cred"
        self.cred.write_text("senha-teste\n", encoding="utf-8")
        os.chmod(self.cred, 0o600)

    def write_config(self, **overrides):
        cfg = {"enabled": True, "workers": 3,
               "max_missions_per_day": 20,
               "max_tokens_per_day": 1_000_000,
               "max_paid_cost_per_day": 0.0}
        cfg.update(overrides)
        (self.state_dir / "auto.json").write_text(
            json.dumps(cfg), encoding="utf-8")

    def enqueue(self, name, mission_id, *, worktree, paths,
                agent="A", profile="declared", task_type="implementacao"):
        mission = {
            "mission_id": mission_id, "agent": agent,
            "worktree": worktree, "scope": "teste",
            "instructions": "leia o kernel", "task_type": task_type,
            "authorization_reference": "auto11-c2",
            "paths": paths, "permission_profile": profile,
        }
        if profile == "declared":
            mission["permissions"] = WRITE_PERMS
        (self.queue / name).write_text(json.dumps(mission),
                                       encoding="utf-8")
        return mission

    def run_pool(self, *, max_cycles=2, factory=None, logs=None, config=None):
        if config is not None:
            self.write_config(**config)
        elif not (self.state_dir / "auto.json").exists():
            self.write_config()
        logs = logs if logs is not None else []
        code = auto.run_loop(
            interval_seconds=0.01, max_cycles=max_cycles,
            sleep=lambda s: None, log=logs.append,
            queue_dir=str(self.queue), state_path=self.state,
            endpoint="http://127.0.0.1:42623",
            credential_file=str(self.cred),
            client_factory=factory or (lambda endpoint, password: FakeClient()),
            dispatch_kwargs={"sleep": lambda s: None, "poll_seconds": 0,
                             "timeout_seconds": 5})
        return code, logs

    def test_path_lock_blocks_writer_and_reader_but_allows_readers(self):
        active = {
            "mission_id": "M-ACTIVE", "agent": "A",
            "worktree": self.worktrees["worker-1"],
            "state": "RUNNING", "attempt": 1, "paths": ["src/A.kt"],
            "permission_profile": "declared",
            "permissions": WRITE_PERMS,
        }
        disp._write_state(self.state, {
            "missions": {"M-ACTIVE": active}, "evaluations": [],
            "model_limits": {}})
        self.enqueue("001.json", "M-WRITE", worktree=self.worktrees["worker-2"],
                     paths=["src/A.kt"], agent="A")
        with self.assertRaises(disp.DispatchError) as ctx:
            disp.dispatch_next(
                FakeClient(), queue_dir=str(self.queue),
                state_path=self.state, mission_id="M-WRITE",
                sleep=lambda s: None, poll_seconds=0, timeout_seconds=5)
        self.assertIn("trava por paths", str(ctx.exception))
        state = disp.load_state(self.state)
        self.assertNotIn("M-WRITE", state["missions"])
        self.assertEqual(state["evaluations"], [])
        # leitura vs escrita também bloqueia
        self.enqueue("002.json", "M-READ", worktree=self.worktrees["worker-2"],
                     paths=["src/A.kt"], agent="B", profile="read_only",
                     task_type="revisao")
        with self.assertRaises(disp.DispatchError) as ctx:
            disp.dispatch_next(
                FakeClient(), queue_dir=str(self.queue),
                state_path=self.state, mission_id="M-READ",
                sleep=lambda s: None, poll_seconds=0, timeout_seconds=5)
        self.assertIn("trava por paths", str(ctx.exception))
        # leitura vs leitura no mesmo path é permitida
        reader = dict(active, permission_profile="read_only",
                      permissions=None, agent="A")
        disp._write_state(self.state, {
            "missions": {"M-ACTIVE": reader}, "evaluations": [],
            "model_limits": {}})
        result = disp.dispatch_next(
            FakeClient(), queue_dir=str(self.queue),
            state_path=self.state, mission_id="M-READ",
            sleep=lambda s: None, poll_seconds=0, timeout_seconds=5)
        self.assertEqual(result["state"], "COMPLETED")

    def test_wip_is_per_seat_so_same_agent_can_use_another_seat(self):
        active = {
            "mission_id": "M-ACTIVE", "agent": "A",
            "worktree": self.worktrees["worker-1"],
            "state": "RUNNING", "attempt": 1, "paths": ["src/A.kt"],
            "permission_profile": "declared",
            "permissions": WRITE_PERMS,
        }
        disp._write_state(self.state, {
            "missions": {"M-ACTIVE": active}, "evaluations": [],
            "model_limits": {}})
        self.enqueue("001.json", "M-OTHER", worktree=self.worktrees["worker-2"],
                     paths=["src/B.kt"], agent="A")
        result = disp.dispatch_next(
            FakeClient(), queue_dir=str(self.queue),
            state_path=self.state, mission_id="M-OTHER",
            sleep=lambda s: None, poll_seconds=0, timeout_seconds=5)
        self.assertEqual(result["state"], "COMPLETED")

    def test_diagnosis_declared_without_edit_is_not_writer(self):
        diag = {
            "mission_id": "M-DIAG", "agent": "A",
            "worktree": self.worktrees["worker-2"],
            "state": "RUNNING", "attempt": 1, "paths": ["src/A.kt"],
            "permission_profile": "declared", "task_type": "diagnostico-produto",
            "permissions": [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "bash",
                 "resource": build_gate.build_command(
                     self.worktrees["worker-2"]),
                 "effect": "allow"},
                {"action": "read", "resource": "src/A.kt",
                 "effect": "allow"},
            ],
        }
        self.assertFalse(disp.mission_is_writer(diag))
        active_reader = dict(diag, mission_id="M-READER",
                             worktree=self.worktrees["worker-1"])
        state = {"missions": {"M-READER": active_reader},
                 "evaluations": [], "model_limits": {}}
        self.assertIsNone(disp.path_lock_conflict(state, diag))
        writer = dict(diag, mission_id="M-WRITER",
                      permissions=WRITE_PERMS)
        self.assertTrue(disp.mission_is_writer(writer))
        self.assertIsNotNone(disp.path_lock_conflict(state, writer))

    def test_pool_ignores_legacy_queue_missions_in_main_repo(self):
        legacy = self.root / "legacy-wt"
        (legacy / "docs" / "operations").mkdir(parents=True)
        (legacy / disp.KERNEL_REL).write_text("# Kernel\n", encoding="utf-8")
        self.enqueue("000.json", "MISS-LEGACY",
                     worktree=str(legacy), paths=["src/A.kt"], agent="A")
        self.enqueue("001.json", "MISS-POOL-OK",
                     worktree=self.worktrees["worker-1"],
                     paths=["src/B.kt"], agent="B")
        clients = []
        def factory(endpoint, password):
            client = FakeClient()
            client.endpoint = endpoint
            clients.append(client)
            return client
        code, logs = self.run_pool(max_cycles=1, factory=factory)
        self.assertEqual(code, 0)
        state = disp.load_state(self.state)
        self.assertIn("MISS-POOL-OK", state["missions"])
        self.assertNotIn("MISS-LEGACY", state["missions"])
        self.assertEqual(len(clients), 1)
        self.assertEqual(clients[0].location, self.worktrees["worker-1"])

    def test_two_independent_cycles_run_concurrently_and_merge_state(self):
        self.enqueue("001.json", "MISS-POOL-1",
                     worktree=self.worktrees["worker-1"],
                     paths=["src/A.kt"], agent="A")
        self.enqueue("002.json", "MISS-POOL-2",
                     worktree=self.worktrees["worker-2"],
                     paths=["src/B.kt"], agent="B")
        barrier = threading.Barrier(2)
        clients = []
        lock = threading.Lock()

        class BarrierClient(FakeClient):
            def request(self, method, path, body=None):
                if method == "POST" and path.endswith("/prompt"):
                    barrier.wait(timeout=5)
                return super().request(method, path, body)

        def factory(endpoint, password):
            client = BarrierClient()
            client.endpoint = endpoint
            with lock:
                clients.append(client)
            return client

        logs = []
        code, logs = self.run_pool(max_cycles=2, factory=factory, logs=logs)
        self.assertEqual(code, 0)
        state = disp.load_state(self.state)
        for mission_id in ("MISS-POOL-1", "MISS-POOL-2"):
            self.assertEqual(state["missions"][mission_id]["state"],
                             "COMPLETED")
        self.assertEqual(len(state["evaluations"]), 2)
        locations = {c.mission_id: c.location for c in clients}
        self.assertEqual(locations["MISS-POOL-1"],
                         self.worktrees["worker-1"])
        self.assertEqual(locations["MISS-POOL-2"],
                         self.worktrees["worker-2"])
        dispatched = [r for r in logs if r.get("dispatched")]
        self.assertEqual({r["mission_id"] for r in dispatched},
                         {"MISS-POOL-1", "MISS-POOL-2"})

    def test_global_budget_caps_concurrent_launches(self):
        self.enqueue("001.json", "MISS-BUDGET-1",
                     worktree=self.worktrees["worker-1"],
                     paths=["src/A.kt"], agent="A")
        self.enqueue("002.json", "MISS-BUDGET-2",
                     worktree=self.worktrees["worker-2"],
                     paths=["src/B.kt"], agent="B")
        clients = []
        def factory(endpoint, password):
            client = FakeClient()
            client.endpoint = endpoint
            clients.append(client)
            return client
        code, logs = self.run_pool(
            max_cycles=1, factory=factory,
            config={"max_missions_per_day": 1})
        self.assertEqual(code, 0)
        state = disp.load_state(self.state)
        self.assertEqual(len(state["evaluations"]), 1)
        self.assertEqual(len(clients), 1)
        self.assertEqual(
            sum(1 for r in state["missions"].values()
                if r.get("state") == "COMPLETED"), 1)

    def test_token_reservation_caps_concurrent_launches(self):
        self.enqueue("001.json", "MISS-TOKEN-1",
                     worktree=self.worktrees["worker-1"],
                     paths=["src/A.kt"], agent="A")
        self.enqueue("002.json", "MISS-TOKEN-2",
                     worktree=self.worktrees["worker-2"],
                     paths=["src/B.kt"], agent="B")
        clients = []
        def factory(endpoint, password):
            client = FakeClient()
            client.endpoint = endpoint
            clients.append(client)
            return client
        code, logs = self.run_pool(
            max_cycles=1, factory=factory,
            config={"max_tokens_per_day": 100,
                    "token_reservation_per_mission": 60,
                    "max_missions_per_day": 20})
        self.assertEqual(code, 0)
        state = disp.load_state(self.state)
        self.assertEqual(len(state["evaluations"]), 1)
        self.assertEqual(len(clients), 1)

    def test_paid_cap_is_checked_by_budget_block(self):
        config = {"max_missions_per_day": 10, "max_tokens_per_day": 1000,
                  "max_paid_cost_per_day": 0.5}
        usage = {"missions": 1, "tokens": 10, "paid_cost": 0.5}
        reason = auto.budget_block(config, usage)
        self.assertIsNotNone(reason)
        self.assertIn("custo pago", reason)
        self.assertIsNone(auto.budget_block(
            config, {"missions": 1, "tokens": 10, "paid_cost": 0.4}))

    def test_path_conflict_waits_for_first_mission_to_finish(self):
        self.enqueue("001.json", "MISS-CONFLICT-1",
                     worktree=self.worktrees["worker-1"],
                     paths=["src/A.kt"], agent="A")
        self.enqueue("002.json", "MISS-CONFLICT-2",
                     worktree=self.worktrees["worker-2"],
                     paths=["src/A.kt"], agent="B")
        self.run_pool(max_cycles=1)
        state = disp.load_state(self.state)
        self.assertEqual(state["missions"]["MISS-CONFLICT-1"]["state"],
                         "COMPLETED")
        self.assertNotIn("MISS-CONFLICT-2", state["missions"])
        # depois que o primeiro termina, o segundo é despachado
        self.run_pool(max_cycles=1)
        state = disp.load_state(self.state)
        self.assertEqual(state["missions"]["MISS-CONFLICT-2"]["state"],
                         "COMPLETED")
        self.assertEqual(len(state["evaluations"]), 2)


if __name__ == "__main__":
    unittest.main()
