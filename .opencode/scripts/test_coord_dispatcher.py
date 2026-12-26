#!/usr/bin/env python3
"""Testes host-only do despachante P1.3 com cliente falso (sem rede)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402

CATALOG = {"data": [
    {"providerID": "opencode", "modelID": "hy4-flash-free",
     "cost": [{"input": 0, "output": 0, "cache": {"read": 0, "write": 0}}],
     "capabilities": {"toolcall": True}, "enabled": True,
     "status": "active", "limit": {"context": 1048576},
     "variants": [{"id": "none"}]},
    {"providerID": "opencode-go", "modelID": "deepseek-v4.1-flash",
     "cost": [{"input": 0.15, "output": 0.60}],
     "capabilities": {"toolcall": True}, "enabled": True,
     "status": "active", "limit": {"context": 1048576},
     "variants": [{"id": "none"}]},
]}


class FakeClient:
    endpoint = "http://127.0.0.1:42623"

    def __init__(self, *, model_id="hy4-flash-free", provider="opencode",
                 prompt_status=202, fail_prompt=False, catalog=None):
        self.calls = []
        self.model_id = model_id
        self.provider = provider
        self.prompt_status = prompt_status
        self.fail_prompt = fail_prompt
        self.catalog = catalog if catalog is not None else CATALOG
        self.location = None
        self.prompted = False
        self.mission_id = None

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/info":
            return 200, {"version": "2.6.7", "pid": 7,
                         "urls": [self.endpoint], "hostname": "fedora"}
        if method == "GET" and path == "/api/model":
            return 200, self.catalog
        if method == "POST" and path == "/api/session":
            self.location = body["location"]["directory"]
            return 201, {"data": self._session()}
        if method == "GET" and path == "/api/session/ses_p13":
            return 200, {"data": self._session()}
        if method == "GET" and path.endswith("/permission"):
            return 200, {"data": []}
        if method == "POST" and path.endswith("/prompt"):
            if self.fail_prompt:
                raise TimeoutError("simulado")
            self.prompted = True
            self.mission_id = body["metadata"]["mission_id"]
            assert "AGENT_KERNEL" in body["text"]
            return self.prompt_status, {"data": {"id": body["id"]}}
        if method == "GET" and "/message" in path:
            if not self.prompted:
                return 200, {"data": []}
            return 200, {"data": [{
                "id": "msg_resp", "type": "assistant",
                "content": [{"type": "text",
                             "text": f"RESULTADO {self.mission_id}\nok"}]}]}
        return 404, {"error": "not_found"}

    def _session(self):
        return {
            "id": "ses_p13", "agent": "build",
            "model": {"providerID": self.provider, "id": self.model_id,
                      "variant": "none"},
            "location": {"directory": self.location},
            "permissions": [],
            "cost": 0, "tokens": {"input": 10, "output": 5},
            "time": {"created": 1, "updated": 1},
        }


class DispatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(self.worktree, "docs", "operations"))
        with open(os.path.join(self.worktree, disp.KERNEL_REL), "w") as fh:
            fh.write("# Kernel\n## 2. Gates duros\n")
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        self.state = os.path.join(self.tmp.name, "state.json")

    def enqueue(self, name="001.json", **overrides):
        mission = {
            "mission_id": "MISS-TESTE-001", "agent": "A",
            "worktree": self.worktree, "scope": "somente leitura",
            "instructions": "Resuma o kernel.",
            "task_type": "docs", "authorization_reference": "teste-1",
        }
        mission.update(overrides)
        with open(os.path.join(self.queue, name), "w") as fh:
            json.dump(mission, fh)
        return mission

    def dispatch(self, client, **kw):
        return disp.dispatch_next(
            client, queue_dir=self.queue, state_path=self.state,
            sleep=lambda s: None, poll_seconds=0, timeout_seconds=5, **kw)

    def test_dispatch_happy_path_and_evaluation(self):
        self.enqueue()
        client = FakeClient()
        result = self.dispatch(client)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["ref"], "opencode/hy4-flash-free")
        self.assertEqual(len(client.posts()), 2)
        state = disp.load_state(self.state)
        self.assertEqual(
            state["missions"]["MISS-TESTE-001"]["state"], "COMPLETED")
        [evaluation] = state["evaluations"]
        self.assertEqual(evaluation["outcome"], "success")
        self.assertEqual(evaluation["model_ref"], "opencode/hy4-flash-free")
        self.assertEqual(evaluation["cost"], 0)
        self.assertEqual(evaluation["tokens"], {"input": 10, "output": 5})
        self.assertEqual(evaluation["rework_count"], 0)

    def test_dry_run_posts_nothing(self):
        self.enqueue()
        client = FakeClient()
        result = disp.dry_run(client, queue_dir=self.queue,
                              state_path=self.state)
        self.assertEqual(result["posts"], 0)
        self.assertEqual(client.posts(), [])
        self.assertFalse(os.path.exists(self.state))

    def test_divergence_blocks_without_post(self):
        self.enqueue(agent="Z")
        client = FakeClient()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        self.assertEqual(client.posts(), [])

    def test_paid_without_criterion_blocks_without_post(self):
        self.enqueue(model_ref="opencode-go/deepseek-v4.1-flash")
        client = FakeClient()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        self.assertEqual(client.posts(), [])

    def test_paid_with_criterion_dispatches(self):
        self.enqueue(model_ref="opencode-go/deepseek-v4.1-flash",
                     paid_criterion="qualidade",
                     paid_justification="tarefa exige qualidade")
        client = FakeClient(model_id="deepseek-v4.1-flash",
                            provider="opencode-go")
        result = self.dispatch(client)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["cost_category"], "included")
        [evaluation] = disp.load_state(self.state)["evaluations"]
        self.assertEqual(evaluation["selection"], "paid_included:qualidade")

    def test_unknown_prompt_no_resend(self):
        self.enqueue()
        client = FakeClient(fail_prompt=True)
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        state = disp.load_state(self.state)
        self.assertEqual(
            state["missions"]["MISS-TESTE-001"]["state"], "UNKNOWN")
        [evaluation] = state["evaluations"]
        self.assertEqual(evaluation["outcome"], "unknown")
        # Segunda tentativa: missão já registrada, nada é reenviado.
        client2 = FakeClient()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client2)
        self.assertEqual(client2.posts(), [])

    def test_session_divergence_blocks_prompt(self):
        self.enqueue()
        client = FakeClient(model_id="outro-modelo")
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        self.assertEqual(len(client.posts()), 1)  # só a criação
        state = disp.load_state(self.state)
        self.assertEqual(
            state["missions"]["MISS-TESTE-001"]["state"], "BLOCKED")

    def test_wip_one_per_agent(self):
        self.enqueue()
        state = {"missions": {"MISS-ANTIGA": {
            "mission_id": "MISS-ANTIGA", "agent": "A", "state": "RUNNING"}},
            "evaluations": []}
        disp._write_state(self.state, state)
        client = FakeClient()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        self.assertEqual(client.posts(), [])

    def test_empty_and_invalid_queue_fail_closed(self):
        client = FakeClient()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        with open(os.path.join(self.queue, "bad.json"), "w") as fh:
            fh.write("{não é json")
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        self.assertEqual(client.posts(), [])

    def test_declared_permissions_must_start_with_deny(self):
        self.enqueue(permission_profile="declared",
                     permissions=[{"action": "*", "resource": "*",
                                   "effect": "allow"}])
        client = FakeClient()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        self.assertEqual(client.posts(), [])


if __name__ == "__main__":
    unittest.main()
