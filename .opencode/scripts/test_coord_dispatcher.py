#!/usr/bin/env python3
"""Testes host-only do despachante P1.3/P1.4, cliente falso (sem rede)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402

CATALOG = {"data": [
    {"providerID": "opencode", "modelID": "hy4-flash-free",
     "cost": [{"input": 0, "output": 0, "cache": {"read": 0, "write": 0}}],
     "capabilities": {"toolcall": True}, "enabled": True,
     "status": "active", "limit": {"context": 1048576},
     "variants": [{"id": "none"}]},
    {"providerID": "opencode", "modelID": "outro-free",
     "cost": [{"input": 0, "output": 0}],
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

    def __init__(self, *, model_id=None, provider=None,
                 prompt_status=202, fail_prompt=False, catalog=None,
                 limit_models=(), catalog_sequence=None,
                 execution_limit=False):
        self.calls = []
        self.model_id = model_id
        self.provider = provider
        self.prompt_status = prompt_status
        self.fail_prompt = fail_prompt
        self.catalog = catalog if catalog is not None else CATALOG
        self.limit_models = set(limit_models)
        self.catalog_sequence = list(catalog_sequence or [])
        self.execution_limit = execution_limit
        self.requested_model = None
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
            if self.catalog_sequence:
                return 200, self.catalog_sequence.pop(0)
            return 200, self.catalog
        if method == "POST" and path == "/api/session":
            self.location = body["location"]["directory"]
            self.requested_model = body["model"]
            if body["model"]["id"] in self.limit_models:
                return 429, {"error": "rate limit exceeded"}
            return 201, {"data": self._session()}
        if method == "GET" and path == "/api/session/ses_p13":
            return 200, {"data": self._session()}
        if method == "GET" and path.endswith("/permission"):
            return 200, {"data": []}
        if method == "POST" and path.endswith("/prompt"):
            if self.fail_prompt:
                raise TimeoutError("simulado")
            if (self.requested_model or {}).get("id") in self.limit_models:
                return 429, {"error": "quota exceeded for this model"}
            self.prompted = True
            self.mission_id = body["metadata"]["mission_id"]
            assert "AGENT_KERNEL" in body["text"]
            return self.prompt_status, {"data": {"id": body["id"]}}
        if method == "GET" and "/message" in path:
            if self.execution_limit and self.prompted:
                return 200, {"data": [{
                    "id": "msg_err", "type": "assistant",
                    "error": {"message": "rate limit reached"},
                    "content": []}]}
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
            "model": {"providerID": self.provider or
                      (self.requested_model or {}).get("providerID",
                                                       "opencode"),
                      "id": self.model_id or
                      (self.requested_model or {}).get("id",
                                                       "hy4-flash-free"),
                      "variant": (self.requested_model or {}).get(
                          "variant", "none")},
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


class LimitSwapTest(DispatcherTest):
    """P1.4: troca em limite entre missões."""

    def test_limit_marked_and_next_mission_other_model(self):
        self.enqueue()
        client = FakeClient(limit_models={"hy4-flash-free"})
        with self.assertRaises(disp.DispatchError):
            self.dispatch(client)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["state"], "BLOCKED_LIMIT")
        limit = state["model_limits"]["opencode/hy4-flash-free"]
        self.assertIn("429", limit["evidence"])
        self.assertTrue(limit["cooldown_until"] > limit["limited_at"])
        # Próximo despacho, sem intervenção: outro gratuito, conclui.
        client2 = FakeClient()
        result = self.dispatch(client2)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["ref"], "opencode/outro-free")
        self.assertEqual(result["model"]["skipped_limited"],
                         ["opencode/hy4-flash-free"])
        state = disp.load_state(self.state)
        self.assertEqual(
            state["missions"]["MISS-TESTE-001"]["attempt"], 2)
        outcomes = [e["outcome"] for e in state["evaluations"]]
        self.assertEqual(outcomes, ["failure", "success"])

    def test_execution_limit_marks_cooldown_no_resend(self):
        self.enqueue()
        client = FakeClient(execution_limit=True)
        result = self.dispatch(client)
        self.assertEqual(result["state"], "MODEL_LIMITED")
        state = disp.load_state(self.state)
        self.assertIn("opencode/hy4-flash-free", state["model_limits"])
        # Missão seguinte (outro agente) sai em outro modelo.
        self.enqueue("002.json", mission_id="MISS-TESTE-002", agent="B")
        result2 = self.dispatch(FakeClient())
        self.assertEqual(result2["model"]["ref"], "opencode/outro-free")
        self.assertEqual(result2["state"], "COMPLETED")

    def test_pool_exhausted_falls_to_paid_with_criterion(self):
        now = datetime.now(timezone.utc)
        state = {"missions": {}, "evaluations": [], "model_limits": {
            ref: {"limited_at": now.isoformat(),
                  "cooldown_until": (now + timedelta(hours=1)).isoformat(),
                  "evidence": "HTTP 429", "source_mission_id": "X"}
            for ref in ("opencode/hy4-flash-free", "opencode/outro-free")}}
        disp._write_state(self.state, state)
        self.enqueue()
        result = self.dispatch(FakeClient())
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["ref"],
                         "opencode-go/deepseek-v4.1-flash")
        self.assertEqual(result["model"]["selection"],
                         "paid_included:pool_esgotado")
        [evaluation] = disp.load_state(self.state)["evaluations"]
        self.assertEqual(evaluation["cost_category"], "included")

    def test_pool_exhausted_without_paid_pauses(self):
        catalog = {"data": [CATALOG["data"][0]]}  # só um gratuito
        now = datetime.now(timezone.utc)
        state = {"missions": {}, "evaluations": [], "model_limits": {
            "opencode/hy4-flash-free": {
                "limited_at": now.isoformat(),
                "cooldown_until": (now + timedelta(hours=1)).isoformat(),
                "evidence": "HTTP 429", "source_mission_id": "X"}}}
        disp._write_state(self.state, state)
        self.enqueue()
        client = FakeClient(catalog=catalog)
        with self.assertRaises(disp.DispatchError) as ctx:
            self.dispatch(client)
        self.assertIn("pausado", str(ctx.exception))
        self.assertEqual(client.posts(), [])

    def test_cooldown_expired_releases_model(self):
        past = datetime.now(timezone.utc) - timedelta(hours=2)
        state = {"missions": {}, "evaluations": [], "model_limits": {
            "opencode/hy4-flash-free": {
                "limited_at": past.isoformat(),
                "cooldown_until": (past + timedelta(hours=1)).isoformat(),
                "evidence": "HTTP 429", "source_mission_id": "X"}}}
        disp._write_state(self.state, state)
        self.enqueue()
        result = disp.dry_run(FakeClient(), queue_dir=self.queue,
                              state_path=self.state, sleep=lambda s: None)
        self.assertEqual(result["model"]["ref"], "opencode/hy4-flash-free")
        self.assertEqual(result["model"]["skipped_limited"], [])

    def test_dry_run_and_dispatch_select_same_after_warmup(self):
        # Catálogo aquecendo: primeira leitura vazia, segunda completa.
        self.enqueue()
        empty = {"data": []}
        dry_client = FakeClient(catalog_sequence=[empty, CATALOG])
        dry = disp.dry_run(dry_client, queue_dir=self.queue,
                           state_path=self.state, sleep=lambda s: None)
        self.assertEqual(dry["catalog_reads"], 2)
        self.assertEqual(dry_client.posts(), [])
        dispatch_client = FakeClient(catalog_sequence=[empty, CATALOG])
        result = self.dispatch(dispatch_client)
        self.assertEqual(result["model"]["ref"], dry["model"]["ref"])
        self.assertEqual(result["state"], "COMPLETED")

    def test_rotation_distributes_between_missions(self):
        self.enqueue()
        first = self.dispatch(FakeClient())
        self.enqueue("002.json", mission_id="MISS-TESTE-002", agent="B")
        second = self.dispatch(FakeClient())
        self.assertNotEqual(first["model"]["ref"], second["model"]["ref"])

    def test_evaluation_failures_escalate_to_paid(self):
        state = {"missions": {}, "model_limits": {}, "evaluations": [
            {"mission_id": f"MISS-ANTIGA-{i}", "task_type": "docs",
             "cost_category": "free", "outcome": "failure",
             "model_ref": "opencode/hy4-flash-free"}
            for i in (1, 2)]}
        disp._write_state(self.state, state)
        self.enqueue()
        result = disp.dry_run(FakeClient(), queue_dir=self.queue,
                              state_path=self.state, sleep=lambda s: None)
        self.assertEqual(result["model"]["selection"],
                         "paid_included:avaliacao")
        self.assertIn("MISS-ANTIGA-1",
                      result["model"]["paid_justification"])

    def test_classify_limit(self):
        self.assertIsNotNone(disp.classify_limit(429, {}))
        self.assertIsNotNone(disp.classify_limit(
            503, {"error": "model overloaded"}))
        self.assertIsNone(disp.classify_limit(
            400, {"error": "invalid prompt id"}))
        self.assertIsNone(disp.classify_limit(500, {"error": "boom"}))


if __name__ == "__main__":
    unittest.main()
