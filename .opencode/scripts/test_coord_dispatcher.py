#!/usr/bin/env python3
"""Testes host-only do despachante P1.3/P1.4, cliente falso (sem rede)."""
from __future__ import annotations

import fnmatch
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
                 execution_limit=False, execution_limit_models=None,
                 ambiguous_write=False, delay_result=0,
                 stale_evidence_reads=0, empty_models=(),
                 silent_models=(), silent_tokens=None):
        self.calls = []
        self.model_id = model_id
        self.provider = provider
        self.prompt_status = prompt_status
        self.fail_prompt = fail_prompt
        self.catalog = catalog if catalog is not None else CATALOG
        self.limit_models = set(limit_models)
        self.catalog_sequence = list(catalog_sequence or [])
        self.execution_limit = execution_limit
        self.execution_limit_models = execution_limit_models
        self.ambiguous_write = ambiguous_write
        self.empty_models = set(empty_models)
        self.silent_models = set(silent_models)
        self.silent_tokens = silent_tokens
        self.delay_result = delay_result
        self.stale_evidence_reads = stale_evidence_reads
        self.requested_model = None
        self.location = None
        self.prompted = False
        self.mission_id = None
        self.prompts = []
        self.interrupts = []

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
            self.prompts.append(body["text"])
            self.mission_id = body["metadata"]["mission_id"]
            assert "AGENT_KERNEL" in body["text"]
            return self.prompt_status, {"data": {"id": body["id"]}}
        if method == "POST" and path.endswith("/interrupt"):
            self.interrupts.append(path)
            return 200, {"data": {"ok": True}}
        if method == "GET" and "/message" in path:
            limited = self.execution_limit_models or (
                {"hy4-flash-free"} if self.execution_limit else set())
            if self.prompted and \
                    (self.requested_model or {}).get("id") in limited:
                content = ([{"type": "tool", "tool": "edit",
                             "state": "running"}]
                           if self.ambiguous_write else
                           [{"type": "text",
                             "text": "parcial: li o kernel"}])
                return 200, {"data": [{
                    "id": "msg_err", "type": "assistant",
                    "error": {"message": "rate limit reached"},
                    "content": content}]}
            if not self.prompted:
                return 200, {"data": []}
            if (self.requested_model or {}).get("id") in \
                    self.empty_models | self.silent_models:
                return 200, {"data": []}
            if self.delay_result:
                self.delay_result -= 1
                return 200, {"data": []}
            return 200, {"data": [{
                "id": "msg_resp", "type": "assistant",
                "content": [{"type": "text",
                             "text": f"RESULTADO {self.mission_id}\nok"}]}]}
        return 404, {"error": "not_found"}

    def _session(self):
        stale = bool(self.prompted and self.stale_evidence_reads)
        if stale:
            self.stale_evidence_reads -= 1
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
            "cost": 0,
            "tokens": self._tokens(stale),
            "time": self._time(stale),
        }

    def _tokens(self, stale=False):
        model = (self.requested_model or {}).get("id")
        if stale or model in self.empty_models:
            return {"input": 0, "output": 0, "reasoning": 0,
                    "cache": {"read": 0, "write": 0}}
        if model in self.silent_models and self.silent_tokens is not None:
            return self.silent_tokens
        return {"input": 10, "output": 5}

    def _time(self, stale=False):
        model = (self.requested_model or {}).get("id")
        if model in self.empty_models:
            # Assinatura do caso iceman: busy e idle quase simultâneos.
            return {"created": 1000, "busy": 1000, "idle": 1025,
                    "updated": 1025}
        if stale:
            return {"created": 1, "updated": 1}
        return {"created": 1, "updated": 2, "idle": 2}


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
        # Fase 3, peça 1: resultado gravado em arquivo próprio.
        result_file = result["result_file"]
        self.assertTrue(result_file.endswith(
            os.path.join("results", "MISS-TESTE-001.md")))
        with open(result_file, encoding="utf-8") as fh:
            self.assertIn("RESULTADO MISS-TESTE-001", fh.read())
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["result_file"], result_file)
        self.assertTrue(record["result_sha256"])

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


    def _profile_mission(self, **overrides):
        mission = {
            "mission_id": "MISS-PROFILE-001", "agent": "A",
            "worktree": self.worktree, "scope": "docs",
            "instructions": "Leia o kernel.",
            "task_type": "docs", "authorization_reference": "perfil-teste",
        }
        mission.update(overrides)
        return mission

    def test_execution_profile_validation_and_docs_paths(self):
        default = disp.validate_mission(self._profile_mission())
        self.assertEqual(default["execution_profile"], "code")
        docs = disp.validate_mission(self._profile_mission(
            execution_profile="docs",
            paths=["docs/operations/DISPATCHER.md"]))
        self.assertEqual(docs["execution_profile"], "docs")
        normalized = disp.validate_mission(self._profile_mission(
            execution_profile="docs",
            paths=["./docs/operations/DISPATCHER.md"]))
        self.assertEqual(normalized["execution_profile"], "docs")
        review = disp.validate_mission(self._profile_mission(
            execution_profile="review", paths=["src/Foo.kt"]))
        self.assertEqual(review["execution_profile"], "review")
        code = disp.validate_mission(self._profile_mission(
            execution_profile="code", paths=["src/Foo.kt"]))
        self.assertEqual(code["execution_profile"], "code")
        for bad in ("talvez", "read_only", 1, "", None):
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                disp.validate_mission(self._profile_mission(
                    execution_profile=bad))
        for bad_paths in (None, [], ["docs/operations/AGENT_KERNEL.md"] * 0,
                          ["src/Foo.kt"], ["docs/foo.txt"],
                          ["docs/../src/Foo.kt"],
                          ["/docs/operations/X.md"]):
            with self.assertRaises(disp.DispatchError, msg=repr(bad_paths)):
                disp.validate_mission(self._profile_mission(
                    execution_profile="docs", paths=bad_paths))

    def test_execution_profile_recorded_and_resume_preserves_it(self):
        mission = self._profile_mission(
            mission_id="MISS-DOCSPROF-001",
            execution_profile="docs",
            paths=["docs/operations/AGENT_KERNEL.md"])
        with open(os.path.join(self.queue, "001.json"), "w") as fh:
            json.dump(mission, fh)
        result = self.dispatch(FakeClient())
        self.assertEqual(result["state"], "COMPLETED")
        record = disp.load_state(
            self.state)["missions"]["MISS-DOCSPROF-001"]
        self.assertEqual(record["execution_profile"], "docs")
        rebuilt = disp._mission_for_resume(record)
        self.assertEqual(rebuilt["execution_profile"], "docs")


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

    def test_execution_limit_marks_cooldown_and_resumes(self):
        # P1.5: limite na execução marca cooldown e retoma a MESMA
        # missão em outro modelo, sem reenvio cego.
        self.enqueue()
        client = FakeClient(execution_limit=True)
        result = self.dispatch(client)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["ref"], "opencode/outro-free")
        self.assertEqual(result["attempts_used"], 2)
        state = disp.load_state(self.state)
        self.assertIn("opencode/hy4-flash-free", state["model_limits"])
        outcomes = [e["outcome"] for e in state["evaluations"]]
        self.assertEqual(outcomes, ["failure", "success"])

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

    def test_weighted_rotation_prefers_recent_success_over_untried(self):
        self.enqueue()
        first = self.dispatch(FakeClient())
        self.enqueue("002.json", mission_id="MISS-TESTE-002", agent="B")
        second = self.dispatch(FakeClient())
        self.assertEqual(first["model"]["ref"], "opencode/hy4-flash-free")
        self.assertEqual(second["model"]["ref"], "opencode/hy4-flash-free")
        self.assertEqual(second["model"]["rotation"], "weighted")

    def test_bl093_weighted_rotation_by_task_type_and_zero_token_penalty(self):
        catalog = {"data": [
            {"providerID": "opencode", "modelID": "hy4-flash-free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1048576},
             "variants": [{"id": "none"}]},
            {"providerID": "openrouter", "modelID": "vazio:free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1048576},
             "variants": [{"id": "none"}]},
        ]}
        state = {"missions": {}, "model_limits": {}, "evaluations": [
            {"mission_id": f"OK-{i}", "task_type": "revisao",
             "model_ref": "opencode/hy4-flash-free",
             "cost_category": "free", "outcome": "success",
             "tokens": {"input": 100, "output": 20}}
            for i in (1, 2)
        ] + [
            {"mission_id": f"ZERO-{i}", "task_type": "revisao",
             "model_ref": "openrouter/vazio:free",
             "cost_category": "free", "outcome": "failure",
             "tokens": {"input": 0, "output": 0, "reasoning": 0}}
            for i in (1, 2)
        ]}
        entry = disp.select_model({"task_type": "revisao"}, catalog,
                                  state=state, allow_paid=False)
        self.assertEqual(entry["ref"], "opencode/hy4-flash-free")
        self.assertEqual(entry["selection"], "pool_free_first")
        self.assertEqual(entry["rotation"], "weighted")
        self.assertEqual(entry["zero_token_failures"], 0)
        # Por task_type: em "docs" o histórico inverte (vazio vence hy4).
        state["evaluations"] = [
            {"mission_id": "D1", "task_type": "docs",
             "model_ref": "opencode/hy4-flash-free",
             "cost_category": "free", "outcome": "failure",
             "tokens": {"input": 0, "output": 0}},
            {"mission_id": "D2", "task_type": "docs",
             "model_ref": "openrouter/vazio:free",
             "cost_category": "free", "outcome": "success",
             "tokens": {"input": 50, "output": 10}},
        ]
        entry_docs = disp.select_model({"task_type": "docs"}, catalog,
                                       state=state, allow_paid=False)
        self.assertEqual(entry_docs["ref"], "openrouter/vazio:free")

    def test_zero_token_limit_loses_priority_beyond_cooldown(self):
        now = datetime.now(timezone.utc)
        catalog = {"data": [
            {"providerID": "opencode", "modelID": "hy4-flash-free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1048576},
             "variants": [{"id": "none"}]},
            {"providerID": "openrouter", "modelID": "vazio:free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1048576},
             "variants": [{"id": "none"}]},
        ]}
        expired = (now - timedelta(minutes=5)).isoformat()
        state = {
            "missions": {},
            "model_limits": {"openrouter/vazio:free": {
                "limited_at": (now - timedelta(hours=2)).isoformat(),
                "cooldown_until": expired,
                "evidence": "resposta vazia do modelo",
                "source_mission_id": "MISS-ZERO",
            }},
            "evaluations": [{
                "mission_id": "MISS-ZERO", "task_type": "docs",
                "model_ref": "openrouter/vazio:free",
                "cost_category": "free", "outcome": "failure",
                "tokens": {"input": 0, "output": 0, "reasoning": 0},
            }],
        }
        entry = disp.select_model({"task_type": "docs"}, catalog,
                                  state=state, now=now, allow_paid=False)
        self.assertEqual(entry["ref"], "opencode/hy4-flash-free")
        self.assertEqual(entry["zero_token_failures"], 0)
        reliability = disp._model_reliability(state, "docs")
        self.assertLess(
            reliability["openrouter/vazio:free"]["score"], 0.0)

    def test_new_model_occasionally_explored_deterministically(self):
        catalog = {"data": [
            {"providerID": "opencode", "modelID": "hy4-flash-free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1048576},
             "variants": [{"id": "none"}]},
            {"providerID": "opencode", "modelID": "outro-free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1048576},
             "variants": [{"id": "none"}]},
        ]}
        state = {"missions": {}, "model_limits": {}, "evaluations": [
            {"mission_id": f"OK-{i}", "task_type": "docs",
             "model_ref": "opencode/hy4-flash-free",
             "cost_category": "free", "outcome": "success",
             "tokens": {"input": 100, "output": 20}}
            for i in range(4)
        ]}
        # 4 avaliações: exploração ainda não vence o modelo comprovado.
        weighted = disp.select_model({"task_type": "docs"}, catalog,
                                     state=state, allow_paid=False)
        self.assertEqual(weighted["ref"], "opencode/hy4-flash-free")
        self.assertEqual(weighted["rotation"], "weighted")
        # 5ª avaliação no task_type: rodada determinística de exploração
        # testa o modelo novo/limpo (menos usado) sem travar o ciclo.
        state["evaluations"].append({
            "mission_id": "OK-5", "task_type": "docs",
            "model_ref": "opencode/hy4-flash-free",
            "cost_category": "free", "outcome": "success",
            "tokens": {"input": 100, "output": 20}})
        first = disp.select_model({"task_type": "docs"}, catalog,
                                  state=state, allow_paid=False)
        second = disp.select_model({"task_type": "docs"}, catalog,
                                   state=state, allow_paid=False)
        self.assertEqual(first["ref"], "opencode/outro-free")
        self.assertEqual(first["rotation"], "exploration")
        self.assertEqual(second["ref"], first["ref"])

    def test_explicit_model_ref_preserved_over_weighted_preference(self):
        state = {"missions": {}, "model_limits": {}, "evaluations": [
            {"mission_id": f"OK-{i}", "task_type": "docs",
             "model_ref": "opencode/outro-free",
             "cost_category": "free", "outcome": "success",
             "tokens": {"input": 100, "output": 20}}
            for i in (1, 2)
        ]}
        entry = disp.select_model(
            {"task_type": "docs",
             "model_ref": "opencode/hy4-flash-free"},
            CATALOG, state=state, allow_paid=False)
        self.assertEqual(entry["ref"], "opencode/hy4-flash-free")
        self.assertEqual(entry["selection"], "pool_free_requested")

    def test_evaluation_failures_do_not_escalate_to_paid(self):
        # 30/12/2026: avaliação histórica não escala mais direto ao pago;
        # o pool gratuito disponível continua sendo preferido.
        state = {"missions": {}, "model_limits": {}, "evaluations": [
            {"mission_id": f"MISS-ANTIGA-{i}", "task_type": "docs",
             "cost_category": "free", "outcome": "failure",
             "model_ref": "opencode/hy4-flash-free"}
            for i in (1, 2)]}
        disp._write_state(self.state, state)
        self.enqueue()
        result = disp.dry_run(FakeClient(), queue_dir=self.queue,
                              state_path=self.state, sleep=lambda s: None)
        self.assertEqual(result["model"]["selection"], "pool_free_first")
        self.assertEqual(result["model"]["cost_category"], "free")

    def test_evaluation_escalation_with_zero_paid_cap_uses_free_pool(self):
        # Campo 29/12/2026 (BL-093): teto pago zero + falhas históricas
        # do gratuito pausava a fila com "pool esgotado" mesmo com 61
        # gratuitos disponíveis. Teto zero = só gratuito, não para tudo.
        state = {"missions": {}, "model_limits": {}, "evaluations": [
            {"mission_id": f"MISS-ANTIGA-{i}", "task_type": "docs",
             "cost_category": "free", "outcome": "failure",
             "model_ref": "opencode/hy4-flash-free"}
            for i in (1, 2, 3)]}
        entry = disp.select_model({"task_type": "docs"}, CATALOG,
                                  state=state, allow_paid=False)
        self.assertEqual(entry["selection"], "pool_free_first")
        self.assertEqual(entry["cost_category"], "free")

    def test_cooldown_and_rotation_use_base_model_not_variant(self):
        # Campo 29/12/2026: variantes do mesmo modelo vazio queimaram
        # as 3 tentativas; cooldown de uma variante exclui a família.
        now = datetime.now(timezone.utc)
        catalog = {"data": [
            {"providerID": "openrouter", "modelID": "vazio:free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1000000},
             "variants": [{"id": "medium"}, {"id": "high"}]},
            {"providerID": "opencode", "modelID": "outro-free",
             "cost": [{"input": 0, "output": 0}],
             "capabilities": {"toolcall": True}, "enabled": True,
             "status": "active", "limit": {"context": 1048576},
             "variants": [{"id": "none"}]}]}
        state = {"missions": {}, "evaluations": [], "model_limits": {
            "openrouter/vazio:free#medium": {
                "limited_at": now.isoformat(),
                "cooldown_until": (now + timedelta(hours=1)).isoformat(),
                "evidence": "resposta vazia",
                "source_mission_id": "MISS-X"}}}
        entry = disp.select_model({"task_type": "docs"}, catalog,
                                  state=state, allow_paid=False)
        self.assertEqual(entry["ref"], "opencode/outro-free")

    def test_classify_limit(self):
        self.assertIsNotNone(disp.classify_limit(429, {}))
        self.assertIsNotNone(disp.classify_limit(
            503, {"error": "model overloaded"}))
        self.assertIsNone(disp.classify_limit(
            400, {"error": "invalid prompt id"}))
        self.assertIsNone(disp.classify_limit(500, {"error": "boom"}))


class MidTaskResumeTest(DispatcherTest):
    """P1.5: troca no meio da tarefa, com checkpoint e reconciliação."""

    def test_resume_other_model_completes_without_duplicating(self):
        self.enqueue()
        client = FakeClient(execution_limit=True)
        result = self.dispatch(client)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["ref"], "opencode/outro-free")
        self.assertEqual(result["attempts_used"], 2)
        # Prompt de continuação carrega checkpoint e manda não repetir.
        self.assertEqual(len(client.prompts), 2)
        continuation = client.prompts[1]
        self.assertIn("RETOMADA", continuation)
        self.assertIn("CHECKPOINT", continuation)
        self.assertIn("NÃO repita escrita já feita", continuation)
        self.assertIn("parcial: li o kernel", continuation)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["attempt"], 2)
        self.assertTrue(record["resumed_from_checkpoint"])
        [checkpoint] = record["checkpoints"]
        self.assertEqual(checkpoint["model_ref"], "opencode/hy4-flash-free")
        self.assertTrue(
            checkpoint["reconciliation"]["safe_to_resume"])
        self.assertTrue(checkpoint["confirmed"]["prompt_accepted"])
        self.assertFalse(checkpoint["confirmed"]["result_observed"])
        outcomes = [(e["attempt"], e["outcome"])
                    for e in state["evaluations"]]
        self.assertEqual(outcomes, [(1, "failure"), (2, "success")])

    def test_ambiguous_write_blocks_unknown(self):
        self.enqueue(
            permission_profile="declared",
            permissions=[
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "edit", "resource": "*", "effect": "allow"}])
        client = FakeClient(execution_limit=True, ambiguous_write=True)
        with self.assertRaises(disp.DispatchError) as ctx:
            self.dispatch(client)
        self.assertIn("UNKNOWN", str(ctx.exception))
        self.assertIn("escrita ambígua", str(ctx.exception))
        # Nenhuma retomada: só criação + prompt da tentativa interrompida.
        self.assertEqual(len(client.posts()), 2)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["state"], "UNKNOWN")
        [evaluation] = state["evaluations"]
        self.assertEqual(evaluation["outcome"], "unknown")

    def test_pool_exhausted_resumes_on_paid_with_criterion(self):
        self.enqueue()
        client = FakeClient(
            execution_limit_models={"hy4-flash-free", "outro-free"})
        result = self.dispatch(client)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["ref"],
                         "opencode-go/deepseek-v4.1-flash")
        self.assertEqual(result["model"]["selection"],
                         "paid_included:pool_esgotado")
        self.assertEqual(result["attempts_used"], 3)
        state = disp.load_state(self.state)
        self.assertEqual(len(state["evaluations"]), 3)
        self.assertEqual(state["evaluations"][-1]["cost_category"],
                         "included")

    def test_attempt_cap_pauses_with_checkpoint(self):
        self.enqueue()
        client = FakeClient(
            execution_limit_models={"hy4-flash-free", "outro-free"})
        result = self.dispatch(client, max_attempts=2)
        self.assertEqual(result["state"], "MODEL_LIMITED")
        self.assertTrue(result["paused"])
        self.assertEqual(result["attempts_used"], 2)
        self.assertIn("teto de 2", result["block_reason"])
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(len(record["checkpoints"]), 2)
        self.assertEqual(len(state["evaluations"]), 2)

    def test_max_attempts_outside_safe_cap_rejected(self):
        self.enqueue()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(FakeClient(), max_attempts=99)

    def test_classify_risk_closed_list(self):
        low = disp.classify_risk(
            ["docs/operations/DISPATCHER.md",
             ".opencode/scripts/test_coord_dispatcher.py"])
        # teste dentro de .opencode/ é governança/automação: alto
        self.assertEqual(low["risk"], "high")
        low = disp.classify_risk(
            ["docs/operations/DISPATCHER.md", "app/src/test/FooTest.kt"])
        self.assertEqual(low, {"risk": "low",
                               "qa_required": "one_reviewer",
                               "risk_reason":
                               "só docs não-governança e/ou testes"})
        for paths in (None, [], ["docs/DECISIONS.md"],
                      ["docs/operations/AGENT_KERNEL.md"],
                      [".github/workflows/ci.yml"],
                      ["app/src/main/java/Foo.kt"],
                      ["docs/operations/DISPATCHER.md",
                       "app/src/main/java/Foo.kt"]):
            result = disp.classify_risk(paths)
            self.assertEqual(result["risk"], "high", paths)
            self.assertEqual(result["qa_required"],
                             "author_ne_reviewer_full", paths)

    def test_risk_recorded_in_mission_and_evaluation(self):
        self.enqueue(paths=["docs/operations/DISPATCHER.md"])
        result = self.dispatch(FakeClient())
        self.assertEqual(result["state"], "COMPLETED")
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["risk"], "low")
        self.assertEqual(record["qa_required"], "one_reviewer")
        [evaluation] = state["evaluations"]
        self.assertEqual(evaluation["risk"], "low")
        self.assertEqual(evaluation["qa_required"], "one_reviewer")

    def test_no_paths_defaults_high_and_list_shows_risk(self):
        self.enqueue()
        listing = disp.list_queue(self.queue, self.state)
        [pending] = listing["pending"]
        self.assertEqual(pending["risk"], "high")
        self.assertEqual(pending["qa_required"],
                         "author_ne_reviewer_full")

    def test_invalid_paths_rejected(self):
        self.enqueue(paths="docs/x.md")
        with self.assertRaises(disp.DispatchError):
            self.dispatch(FakeClient())


class MeasurementFixesTest(DispatcherTest):
    """Correções da medição real P1.7 (26/12/2026)."""

    @staticmethod
    def _effect(policy, action, resource):
        # Última regra que casa vence; `*` casa inclusive `/`.
        effect = "ask"
        for rule in policy:
            if fnmatch.fnmatchcase(action, rule["action"]) and \
                    fnmatch.fnmatchcase(resource, rule["resource"]):
                effect = rule["effect"]
        return effect

    def test_read_only_allows_relative_internal_read(self):
        # MISS-P17-MEDICAO-001: recurso interno é relativo à location.
        mission = disp.validate_mission({
            "mission_id": "MISS-TESTE-001", "agent": "A",
            "worktree": self.worktree, "scope": "somente leitura",
            "instructions": "Leia.", "task_type": "docs",
            "authorization_reference": "teste-1",
            "paths": ["docs/operations/DISPATCHER.md"]})
        policy = disp.permission_policy(mission)
        self.assertEqual(self._effect(
            policy, "read", "docs/operations/DISPATCHER.md"), "allow")
        self.assertEqual(self._effect(
            policy, "read", "docs/operations/AGENT_KERNEL.md"), "allow")
        self.assertEqual(self._effect(
            policy, "read", "/etc/passwd"), "deny")
        self.assertEqual(self._effect(
            policy, "read", "../segredo.txt"), "deny")
        self.assertEqual(self._effect(policy, "read", ".env"), "deny")
        self.assertEqual(self._effect(
            policy, "read", "config/.env.local"), "deny")
        self.assertEqual(self._effect(
            policy, "edit", "docs/operations/DISPATCHER.md"), "deny")
        self.assertEqual(self._effect(
            policy, "shell", "cat docs/operations/DISPATCHER.md"),
            "deny")
        self.assertFalse(disp._write_capable(policy))

    def test_keyboard_interrupt_polling_records_unknown(self):
        # MISS-P17-MEDICAO-002: Ctrl+C no polling, sem traceback.
        self.enqueue()
        client = FakeClient(delay_result=5)

        def interrupt(_seconds):
            raise KeyboardInterrupt

        with self.assertRaises(disp.DispatchError) as ctx:
            disp.dispatch_next(
                client, queue_dir=self.queue, state_path=self.state,
                sleep=interrupt, poll_seconds=0, timeout_seconds=5)
        self.assertIn("--status MISS-TESTE-001", str(ctx.exception))
        self.assertIn("UNKNOWN", str(ctx.exception))
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["state"], "UNKNOWN")
        self.assertTrue(record["interrupted_by_operator"])
        self.assertEqual(record["session_id"], "ses_p13")
        [evaluation] = state["evaluations"]
        self.assertEqual(evaluation["outcome"], "unknown")
        # Nada reenviado: só criação + prompt já aceito.
        self.assertEqual(len(client.posts()), 2)

    def test_final_evidence_rereads_until_tokens_settle(self):
        # MISS-P17-MEDICAO-003: resultado antes de idle/tokens.
        self.enqueue()
        client = FakeClient(stale_evidence_reads=2)
        result = self.dispatch(client)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["evidence_final"]["tokens"],
                         {"input": 10, "output": 5})
        self.assertEqual(result["evidence_final"]["time"]["idle"], 2)
        [evaluation] = disp.load_state(self.state)["evaluations"]
        self.assertEqual(evaluation["tokens"],
                         {"input": 10, "output": 5})

    def test_forbid_question_denied_blocks_without_resend_and_releases_lease(self):
        class DeniedClient(FakeClient):
            def request(self, method, path, body=None):
                if method == "GET" and "/message" in path and self.prompted:
                    return 200, {"data": [{
                        "id": "msg_qerr", "type": "assistant",
                        "content": [{
                            "id": "part_qerr", "type": "tool",
                            "name": "question",
                            "state": {
                                "status": "error",
                                "error": {
                                    "message": "Permission denied: question",
                                },
                            },
                        }],
                    }]}
                return super().request(method, path, body)

        self.enqueue(question_policy="forbid",
                     coordinator={"cycle_id": "C-forbid"})
        lease_dir = os.path.join(self.tmp.name, "worktrees")
        os.makedirs(lease_dir, exist_ok=True)
        lease_path = os.path.join(lease_dir, "seat-leases.json")
        with open(lease_path, "w", encoding="utf-8") as fh:
            json.dump({"worker-2": {
                "cycle_id": "C-forbid", "worktree": "/tmp/x",
                "created_at": "2026-12-30T16:00:00Z"}}, fh)
        client = DeniedClient()
        with self.assertRaises(disp.DispatchError) as ctx:
            self.dispatch(client)
        self.assertIn("question_policy=forbid", str(ctx.exception))
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["state"], "BLOCKED")
        self.assertEqual(record["question_denied"]["source"], "tool_error")
        self.assertEqual(record["question_denied"]["part_id"], "part_qerr")
        self.assertEqual(record["question_denied"]["tool"], "question")
        self.assertIn("Permission denied: question",
                      record["question_denied"]["evidence"])
        [evaluation] = state["evaluations"]
        self.assertEqual(evaluation["outcome"], "blocked")
        self.assertEqual(len(client.posts()), 2)
        with open(lease_path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {})
        # BLOCKED não volta a ser elegível nem é reenviado.
        self.assertEqual(
            disp.list_queue(self.queue, self.state)["pending"], [])

    def test_forbid_question_ignores_free_text_and_other_tool_errors(self):
        class GenericClient(FakeClient):
            def request(self, method, path, body=None):
                if method == "GET" and "/message" in path and self.prompted:
                    return 200, {"data": [
                        {"id": "msg_ok", "type": "assistant",
                         "content": [{"type": "text",
                                      "text": "RESULTADO MISS-TESTE-001\nok"}]},
                        {"id": "msg_text", "type": "assistant",
                         "content": [{"type": "text",
                                      "text": "Permission denied: question"}]},
                        {"id": "msg_bash", "type": "assistant",
                         "content": [{
                             "id": "p1", "type": "tool", "name": "bash",
                             "state": {
                                 "status": "error",
                                 "error": {
                                     "message": "Permission denied: bash",
                                 }}}]},
                    ]}
                return super().request(method, path, body)

        self.enqueue(question_policy="forbid")
        result = self.dispatch(GenericClient())
        self.assertEqual(result["state"], "COMPLETED")
        state = disp.load_state(self.state)
        self.assertEqual(state["evaluations"][0]["outcome"], "success")
        self.assertNotIn("question_denied",
                         state["missions"]["MISS-TESTE-001"])

    def test_close_unknown_guard_against_delayed_dispatch_state(self):
        state = {"missions": {"MISS-TESTE-001": {
            "mission_id": "MISS-TESTE-001", "agent": "A",
            "state": "RUNNING", "session_id": "ses_p13",
            "task_type": "docs", "attempt": 1,
            "model": {"ref": "opencode/hy4-flash-free"}}},
            "evaluations": [], "model_limits": {}}
        disp._write_state(self.state, state)
        stale = disp.load_state(self.state)  # snapshot atrasado da thread
        closed = disp.close_unknown(
            FakeClient(), state_path=self.state,
            mission_id="MISS-TESTE-001", reason="fechamento externo")
        self.assertEqual(closed["state"], "CLOSED_UNKNOWN")
        disp._save_dispatch_state(self.state, stale, "MISS-TESTE-001")
        fresh = disp.load_state(self.state)
        record = fresh["missions"]["MISS-TESTE-001"]
        self.assertEqual(record["state"], "CLOSED_UNKNOWN")
        self.assertEqual(record["closure"]["reason"], "fechamento externo")
        # Feche de novo é idempotente e preserva o mesmo closure.
        again = disp.close_unknown(
            FakeClient(), state_path=self.state,
            mission_id="MISS-TESTE-001", reason="outro motivo")
        self.assertEqual(again["state"], "CLOSED_UNKNOWN")
        self.assertTrue(again.get("idempotent"))
        self.assertEqual(again["closure"]["closed_at"],
                         record["closure"]["closed_at"])
        self.assertEqual(again["closure"]["reason"], "fechamento externo")

    def test_streaming_result_waits_for_stable_final_text(self):
        import hashlib

        class StreamingClient(FakeClient):
            def __init__(self):
                super().__init__()
                self.message_reads = 0

            def request(self, method, path, body=None):
                if method == "GET" and "/message" in path and self.prompted:
                    self.message_reads += 1
                    if self.message_reads <= 1:
                        text = "RESULTADO MISS-TESTE-001\nparcial"
                    else:
                        text = "RESULTADO MISS-TESTE-001\n" + (
                            "completo " * 400)
                    return 200, {"data": [{
                        "id": "msg_stream", "type": "assistant",
                        "content": [{"type": "text", "text": text}]}]}
                return super().request(method, path, body)

        self.enqueue()
        client = StreamingClient()
        outcome = self.dispatch(client)
        self.assertEqual(outcome["state"], "COMPLETED")
        record = disp.load_state(self.state)["missions"]["MISS-TESTE-001"]
        expected = ("RESULTADO MISS-TESTE-001\n" +
                    ("completo " * 400)).strip()
        self.assertEqual(record["result"]["text"], expected)
        with open(record["result_file"], encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("completo completo", content)
        self.assertNotIn("parcial", content)
        self.assertEqual(
            record["result_sha256"],
            hashlib.sha256(expected.encode("utf-8")).hexdigest())

    def test_question_denied_detection_reinforces_permission_endpoint(self):
        class Client:
            def request(self, method, path, body=None):
                if "/message" in path:
                    return 200, {"data": []}
                if path.endswith("/permission"):
                    return 200, {"data": [{
                        "id": "perm_q", "permission": "question",
                        "status": "deny"}]}
                return 404, {"error": "not found"}

        evidence = disp._question_denied_in_messages(Client(), "ses_1")
        self.assertEqual(evidence["source"], "permission")
        self.assertEqual(evidence["part_id"], "perm_q")


class FieldFailureTest(DispatcherTest):
    """Falhas de campo de 26/12/2026: vazio, UNKNOWN preso, timeout."""

    def test_empty_response_quarantined_and_resumed(self):
        self.enqueue()
        client = FakeClient(empty_models={"hy4-flash-free"})
        result = self.dispatch(client, empty_grace_seconds=0)
        # Sem Ctrl+C: quarentena do modelo vazio e retomada em outro.
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["model"]["ref"], "opencode/outro-free")
        self.assertEqual(result["attempts_used"], 2)
        state = disp.load_state(self.state)
        limit = state["model_limits"]["opencode/hy4-flash-free"]
        self.assertIn("resposta vazia", limit["evidence"])
        self.assertTrue(limit["cooldown_until"] > limit["limited_at"])
        record = state["missions"]["MISS-TESTE-001"]
        [checkpoint] = record["checkpoints"]
        self.assertEqual(checkpoint["interruption_kind"],
                         "empty_response")
        outcomes = [e["outcome"] for e in state["evaluations"]]
        self.assertEqual(outcomes, ["failure", "success"])

    def test_empty_evidence_requires_idle_and_zero_tokens(self):
        base = {"time": {"busy": 1000, "idle": 1025},
                "tokens": {"input": 0, "output": 0}}
        self.assertIsNotNone(disp._empty_response_evidence(base))
        working = {"time": {"busy": 1000}, "tokens": {"input": 0}}
        self.assertIsNone(disp._empty_response_evidence(working))
        answered = {"time": {"busy": 1000, "idle": 2000},
                    "tokens": {"input": 10, "output": 5}}
        self.assertIsNone(disp._empty_response_evidence(answered))

    def test_close_unknown_frees_wip_without_resend(self):
        self.enqueue()
        with self.assertRaises(disp.DispatchError):
            self.dispatch(FakeClient(fail_prompt=True))
        self.assertEqual(disp.load_state(self.state)
                         ["missions"]["MISS-TESTE-001"]["state"],
                         "UNKNOWN")
        close_client = FakeClient()
        result = disp.close_unknown(
            close_client, state_path=self.state,
            mission_id="MISS-TESTE-001",
            reason="reconciliado: sessão vazia, nada executado")
        self.assertEqual(result["state"], "CLOSED_UNKNOWN")
        self.assertEqual(result["previous_state"], "UNKNOWN")
        self.assertEqual(close_client.posts(), [])
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertTrue(record["closure"]["read_only_reconciliation"])
        [evaluation] = state["evaluations"]  # anotada, não duplicada
        self.assertEqual(evaluation["outcome"], "unknown")
        self.assertEqual(evaluation["closed_from_state"], "UNKNOWN")
        # WIP liberado: nova missão do mesmo agente despacha.
        self.enqueue("002.json", mission_id="MISS-TESTE-002")
        result = self.dispatch(FakeClient())
        self.assertEqual(result["state"], "COMPLETED")

    def test_close_unknown_with_result_completes(self):
        state = {"missions": {"MISS-TESTE-001": {
            "mission_id": "MISS-TESTE-001", "agent": "A",
            "state": "RUNNING", "session_id": "ses_p13",
            "task_type": "docs", "attempt": 1,
            "model": {"ref": "opencode/hy4-flash-free"}}},
            "evaluations": [], "model_limits": {}}
        disp._write_state(self.state, state)
        client = FakeClient()
        client.prompted = True
        client.mission_id = "MISS-TESTE-001"
        result = disp.close_unknown(client, state_path=self.state,
                                    mission_id="MISS-TESTE-001")
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(client.posts(), [])
        [evaluation] = disp.load_state(self.state)["evaluations"]
        self.assertEqual(evaluation["outcome"], "success")

    def test_close_terminal_rejected(self):
        self.enqueue()
        self.dispatch(FakeClient())
        with self.assertRaises(disp.DispatchError):
            disp.close_unknown(FakeClient(), state_path=self.state,
                               mission_id="MISS-TESTE-001")

    def _fake_clock(self, step=1.0):
        ticks = {"now": 0.0}

        def clock():
            return ticks["now"]

        def sleep(seconds):
            ticks["now"] += step
        return clock, sleep

    def test_polling_timeout_unknown_with_progress(self):
        self.enqueue()
        clock, sleep = self._fake_clock()
        result = disp.dispatch_next(
            FakeClient(silent_models={"hy4-flash-free"}),
            queue_dir=self.queue, state_path=self.state, sleep=sleep,
            poll_seconds=0, timeout_seconds=3, clock=clock)
        self.assertEqual(result["state"], "UNKNOWN")
        self.assertIn("timeout de polling", result["block_reason"])
        self.assertIn("progresso observado", result["block_reason"])
        self.assertIn("--close-unknown", result["block_reason"])
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-TESTE-001"]
        self.assertTrue(record["polling"]["progress_observed"])
        [evaluation] = state["evaluations"]
        self.assertEqual(evaluation["outcome"], "unknown")

    def test_polling_timeout_unknown_without_progress(self):
        self.enqueue()
        clock, sleep = self._fake_clock()
        result = disp.dispatch_next(
            FakeClient(silent_models={"hy4-flash-free"},
                       silent_tokens={"input": 0, "output": 0}),
            queue_dir=self.queue, state_path=self.state, sleep=sleep,
            poll_seconds=0, timeout_seconds=3, clock=clock)
        self.assertEqual(result["state"], "UNKNOWN")
        self.assertIn("nenhum progresso", result["block_reason"])
        record = disp.load_state(self.state)["missions"]["MISS-TESTE-001"]
        self.assertFalse(record["polling"]["progress_observed"])

    def test_timeout_must_be_positive(self):
        self.enqueue()
        with self.assertRaises(disp.DispatchError):
            disp.dispatch_next(
                FakeClient(), queue_dir=self.queue,
                state_path=self.state, timeout_seconds=0)


class NoProgressAuto8Test(unittest.TestCase):
    """AUTO-8: detector de repetição e falta de progresso no polling."""

    VARIANT_CATALOG = {"data": [
        {"providerID": "opencode", "modelID": "loopy-free",
         "cost": [{"input": 0, "output": 0}],
         "capabilities": {"toolcall": True}, "enabled": True,
         "status": "active", "limit": {"context": 1048576},
         "variants": [{"id": "high"}]},
        {"providerID": "opencode", "modelID": "outro-free",
         "cost": [{"input": 0, "output": 0}],
         "capabilities": {"toolcall": True}, "enabled": True,
         "status": "active", "limit": {"context": 1048576},
         "variants": [{"id": "none"}]},
    ]}

    class _MsgClient:
        def __init__(self, messages):
            self.messages = messages

        def request(self, method, path, body=None):
            if method == "GET" and "/message" in path:
                return 200, {"data": self.messages}
            return 404, {"error": "not_found"}

    class _LoopThenResultClient(FakeClient):
        def __init__(self, loop_text="tytyty " * 12, **kwargs):
            super().__init__(**kwargs)
            self.loop_text = loop_text

        def request(self, method, path, body=None):
            if method == "GET" and "/message" in path and self.prompted:
                model = (self.requested_model or {}).get("id")
                if model == "loopy-free":
                    return 200, {"data": [{
                        "id": "msg_loop", "type": "assistant",
                        "content": [{"type": "text",
                                     "text": self.loop_text}]}]}
            return super().request(method, path, body)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(self.worktree, "docs",
                                 "operations"))
        with open(os.path.join(self.worktree, disp.KERNEL_REL), "w") as fh:
            fh.write("# Kernel\n## 2. Gates duros\n")
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        self.state = os.path.join(self.tmp.name, "state.json")

    def enqueue(self, **overrides):
        mission = {
            "mission_id": "MISS-AUTO8-001", "agent": "A",
            "worktree": self.worktree, "scope": "somente leitura",
            "instructions": "Leia o kernel.", "task_type": "docs",
            "authorization_reference": "auto8-teste",
            "paths": ["docs/operations/DISPATCHER.md"],
        }
        mission.update(overrides)
        with open(os.path.join(self.queue, "001.json"), "w") as fh:
            json.dump(mission, fh)
        return mission

    def dispatch(self, client, **kwargs):
        kwargs.setdefault("sleep", lambda _s: None)
        kwargs.setdefault("poll_seconds", 0)
        kwargs.setdefault("timeout_seconds", 5)
        return disp.dispatch_next(
            client, queue_dir=self.queue, state_path=self.state, **kwargs)

    @staticmethod
    def _tracker(worktree_status=None):
        import hashlib
        return {
            "last_progress_at": 0.0,
            "text_signature": (0, hashlib.sha256(b"").hexdigest()),
            "tool_signatures": set(),
            "worktree_status": worktree_status,
        }

    @staticmethod
    def _assistant(content):
        return [{"id": "msg_1", "type": "assistant",
                 "content": content}]

    def test_loop_tytyty_triggers_interrupt_limit_and_checkpoint_resume(self):
        self.enqueue(mission_id="MISS-AUTO8-001")
        client = self._LoopThenResultClient(catalog=self.VARIANT_CATALOG)
        result = self.dispatch(client, max_attempts=2)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["attempts_used"], 2)
        self.assertEqual(result["model"]["ref"], "opencode/outro-free")
        # Interrompeu a sessão do modelo em loop antes de retomar.
        self.assertIn("/api/session/ses_p13/interrupt", client.interrupts)
        posts = client.posts()
        self.assertIn(("POST", "/api/session/ses_p13/interrupt", {}), posts)
        self.assertEqual(len(client.prompts), 2)
        self.assertIn("RETOMADA", client.prompts[1])
        self.assertIn("CHECKPOINT", client.prompts[1])
        self.assertIn("repetição normalizada", client.prompts[1])
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-AUTO8-001"]
        self.assertEqual(record["state"], "COMPLETED")
        self.assertEqual(record["attempt"], 2)
        self.assertTrue(record["resumed_from_checkpoint"])
        self.assertIn("opencode/loopy-free", state["model_limits"])
        self.assertNotIn("opencode/loopy-free#high",
                         state["model_limits"])
        limit = state["model_limits"]["opencode/loopy-free"]
        self.assertIn("repetição normalizada", limit["evidence"])
        self.assertIn("tytyty", limit["evidence"])
        self.assertGreater(limit["cooldown_until"], limit["limited_at"])
        self.assertEqual(len(record["checkpoints"]), 1)
        checkpoint = record["checkpoints"][0]
        self.assertEqual(checkpoint["interruption_kind"], "no_progress")
        self.assertEqual(checkpoint["model_ref"],
                         "opencode/loopy-free#high")
        self.assertIn("repetição normalizada",
                      checkpoint["limit_evidence"])
        self.assertTrue(checkpoint["reconciliation"]["safe_to_resume"])
        self.assertEqual(checkpoint["no_progress"]["interrupt"]["ok"], True)
        self.assertEqual(
            [(e["attempt"], e["outcome"], e["model_ref"])
             for e in state["evaluations"]],
            [(1, "failure", "opencode/loopy-free#high"),
             (2, "success", "opencode/outro-free")])
        self.assertEqual(record["previous_attempts"][-1]["state"],
                         "MODEL_LIMITED")

    def test_stall_without_real_progress_triggers_and_retries_checkpoint(self):
        self.enqueue(mission_id="MISS-AUTO8-001")
        client = FakeClient(silent_models={"hy4-flash-free"})
        ticks = {"now": 0.0}

        def clock():
            return ticks["now"]

        def sleep(_seconds):
            ticks["now"] += 1.0

        result = self.dispatch(
            client, sleep=sleep, clock=clock, timeout_seconds=30,
            no_progress_stall_seconds=10, repeat_threshold=3)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(result["attempts_used"], 2)
        self.assertEqual(result["model"]["ref"], "opencode/outro-free")
        self.assertIn("/api/session/ses_p13/interrupt", client.interrupts)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-AUTO8-001"]
        checkpoint = record["checkpoints"][0]
        self.assertEqual(checkpoint["interruption_kind"], "no_progress")
        self.assertIn("sem progresso", checkpoint["limit_evidence"])
        self.assertIn("nenhum texto novo", checkpoint["limit_evidence"])
        self.assertIn("opencode/hy4-flash-free", state["model_limits"])
        self.assertEqual(record["polling"]["no_progress_stall_seconds"],
                         10.0)
        self.assertEqual(record["polling"]["repeat_threshold"], 3)

    def test_no_progress_evidence_ignores_reasoning_and_valid_long_text(self):
        import hashlib
        loop = self._MsgClient(self._assistant(
            [{"type": "text", "text": "tytyty " * 12}]))
        tracker = self._tracker()
        evidence = disp._no_progress_evidence(
            loop, "ses_1", "MISS-1", self.worktree, tracker,
            now=1.0, stall_seconds=100, repeat_threshold=3)
        self.assertIsNotNone(evidence)
        self.assertIn("repetição normalizada", evidence)
        self.assertIn("tytyty", evidence)
        # Loop sem espaços (ex.: tytytyty...) também é detectado.
        compact_loop = self._MsgClient(self._assistant(
            [{"type": "text", "text": "tytyty" * 12}]))
        compact_tracker = self._tracker()
        compact_evidence = disp._no_progress_evidence(
            compact_loop, "ses_1", "MISS-1", self.worktree,
            compact_tracker, now=1.0, stall_seconds=100,
            repeat_threshold=3)
        self.assertIsNotNone(compact_evidence)
        self.assertIn("repetição normalizada", compact_evidence)

        # Reasoning repetido é ignorado (não conta como texto/repetição).
        reasoning = self._MsgClient(self._assistant(
            [{"type": "reasoning", "text": "tytyty " * 20}]))
        tracker = self._tracker()
        evidence = disp._no_progress_evidence(
            reasoning, "ses_1", "MISS-1", self.worktree, tracker,
            now=1.0, stall_seconds=100, repeat_threshold=3)
        self.assertIsNone(evidence)
        stalled = disp._no_progress_evidence(
            reasoning, "ses_1", "MISS-1", self.worktree, tracker,
            now=101.0, stall_seconds=100, repeat_threshold=3)
        self.assertIsNotNone(stalled)
        self.assertIn("sem progresso", stalled)
        self.assertNotIn("repetição", stalled)

        # Texto longo legítimo, mesmo com bloco de código repetitivo,
        # não dispara repetição.
        lines = [
            f"Parágrafo {i}: conteúdo técnico único com evidência {i} "
            f"e detalhe progressivo {i * 7}."
            for i in range(80)
        ]
        long_text = "\n".join(lines) + (
            "\n```kotlin\n" + "fun exemplo() { return 1 }\n" * 8 +
            "```\n")
        long_client = self._MsgClient(self._assistant(
            [{"type": "text", "text": long_text}]))
        tracker = self._tracker()
        evidence = disp._no_progress_evidence(
            long_client, "ses_1", "MISS-1", self.worktree, tracker,
            now=1.0, stall_seconds=100, repeat_threshold=3)
        self.assertIsNone(evidence)

    def test_text_tool_and_worktree_changes_reset_stall(self):
        from unittest import mock
        import hashlib
        worktree = self.worktree

        def message(text=None, content=None):
            if content is None:
                content = [{"type": "text", "text": text}]
            return [{"id": "msg_x", "type": "assistant",
                     "content": content}]

        # Texto novo reinicia o relógio de stall.
        tracker = self._tracker(worktree_status=[])
        client = self._MsgClient(message("primeiro texto"))
        with mock.patch.object(disp, "_worktree_status", return_value=[]):
            self.assertIsNone(disp._no_progress_evidence(
                client, "ses", "MISS", worktree, tracker, now=8.0,
                stall_seconds=10, repeat_threshold=3))
            self.assertEqual(tracker["last_progress_at"], 8.0)
            self.assertIsNone(disp._no_progress_evidence(
                client, "ses", "MISS", worktree, tracker, now=17.0,
                stall_seconds=10, repeat_threshold=3))
            stalled = disp._no_progress_evidence(
                client, "ses", "MISS", worktree, tracker, now=18.0,
                stall_seconds=10, repeat_threshold=3)
            self.assertIn("sem progresso", stalled)

        # Tool-call e tool-result contam como progresso.
        tracker = self._tracker(worktree_status=[])
        running = self._MsgClient(message(content=[{
            "id": "p1", "type": "tool", "name": "bash",
            "state": {"status": "running", "input": {"cmd": "ls"}}}]))
        done = self._MsgClient(message(content=[{
            "id": "p1", "type": "tool", "name": "bash",
            "state": {"status": "completed", "input": {"cmd": "ls"},
                      "output": "ok"}}]))
        with mock.patch.object(disp, "_worktree_status", return_value=[]):
            self.assertIsNone(disp._no_progress_evidence(
                running, "ses", "MISS", worktree, tracker, now=1.0,
                stall_seconds=10, repeat_threshold=3))
            self.assertEqual(tracker["last_progress_at"], 1.0)
            self.assertIsNone(disp._no_progress_evidence(
                done, "ses", "MISS", worktree, tracker, now=5.0,
                stall_seconds=10, repeat_threshold=3))
            self.assertEqual(tracker["last_progress_at"], 5.0)
            self.assertIsNone(disp._no_progress_evidence(
                done, "ses", "MISS", worktree, tracker, now=14.0,
                stall_seconds=10, repeat_threshold=3))
            stalled = disp._no_progress_evidence(
                done, "ses", "MISS", worktree, tracker, now=15.0,
                stall_seconds=10, repeat_threshold=3)
            self.assertIn("sem progresso", stalled)

        # Mudança no git status da worktree reinicia o stall.
        tracker = self._tracker(worktree_status=[" M docs/a.md"])
        empty = self._MsgClient([])
        statuses = iter([[" M docs/a.md"], [" M docs/a.md", " M docs/b.md"]])
        with mock.patch.object(disp, "_worktree_status",
                               side_effect=lambda _wt: next(statuses)):
            self.assertIsNone(disp._no_progress_evidence(
                empty, "ses", "MISS", worktree, tracker, now=8.0,
                stall_seconds=10, repeat_threshold=3))
            self.assertIsNone(disp._no_progress_evidence(
                empty, "ses", "MISS", worktree, tracker, now=12.0,
                stall_seconds=10, repeat_threshold=3))
            self.assertEqual(tracker["last_progress_at"], 12.0)
            self.assertIsNone(disp._no_progress_evidence(
                empty, "ses", "MISS", worktree, tracker, now=21.0,
                stall_seconds=10, repeat_threshold=3))
            stalled = disp._no_progress_evidence(
                empty, "ses", "MISS", worktree, tracker, now=22.0,
                stall_seconds=10, repeat_threshold=3)
            self.assertIn("sem progresso", stalled)

    def test_repeated_assistant_segments_and_threshold_validation(self):
        messages = [
            {"id": f"m{i}", "type": "assistant",
             "content": [{"type": "text", "text": "tytyty"}]}
            for i in range(3)
        ]
        client = self._MsgClient(messages)
        tracker = self._tracker()
        evidence = disp._no_progress_evidence(
            client, "ses", "MISS", self.worktree, tracker,
            now=1.0, stall_seconds=100, repeat_threshold=3)
        self.assertIn("repetição normalizada", evidence)
        for bad in (0, 1, -1, True, "3", 3.5):
            with self.assertRaises(disp.DispatchError):
                disp._validate_progress_settings(60, bad)
        for bad in (0, -1, True, "60", None):
            with self.assertRaises(disp.DispatchError):
                disp._validate_progress_settings(bad, 3)
        self.assertEqual(disp._validate_progress_settings(60, 3), (60.0, 3))


class LimitedResumeAuto7Test(unittest.TestCase):
    """AUTO-7: retomada explícita de MODEL_LIMITED/BLOCKED_LIMIT."""

    FOUR_FREE_CATALOG = {"data": [
        {"providerID": "opencode", "modelID": model,
         "cost": [{"input": 0, "output": 0}],
         "capabilities": {"toolcall": True}, "enabled": True,
         "status": "active", "limit": {"context": 1048576},
         "variants": [{"id": "none"}]}
        for model in ("a-free", "b-free", "c-free", "d-free")
    ]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(self.worktree, "docs",
                                 "operations"))
        with open(os.path.join(self.worktree, disp.KERNEL_REL), "w") as fh:
            fh.write("# Kernel\n## 2. Gates duros\n")
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        self.state = os.path.join(self.tmp.name, "state.json")

    def enqueue(self, **overrides):
        mission = {
            "mission_id": "MISS-BL093-001", "agent": "A",
            "worktree": self.worktree, "scope": "somente leitura",
            "instructions": "Resuma o kernel.", "task_type": "docs",
            "authorization_reference": "auto7-teste",
            "paths": ["docs/operations/DISPATCHER.md"],
        }
        mission.update(overrides)
        with open(os.path.join(self.queue, "001.json"), "w") as fh:
            json.dump(mission, fh)
        return mission

    def dispatch(self, client, **kwargs):
        kwargs.setdefault("sleep", lambda _s: None)
        kwargs.setdefault("poll_seconds", 0)
        kwargs.setdefault("timeout_seconds", 5)
        kwargs.setdefault("empty_grace_seconds", 0)
        return disp.dispatch_next(
            client, queue_dir=self.queue, state_path=self.state,
            **kwargs)

    def resume(self, client, **kwargs):
        kwargs.setdefault("sleep", lambda _s: None)
        kwargs.setdefault("poll_seconds", 0)
        kwargs.setdefault("timeout_seconds", 5)
        kwargs.setdefault("empty_grace_seconds", 0)
        kwargs.setdefault("authorized_by", "painel")
        return disp.resume_limited_mission(
            "MISS-BL093-001", state_path=self.state, client=client,
            **kwargs)

    def audit_lines(self):
        path = os.path.join(self.tmp.name, "approvals.jsonl")
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_bl093_three_empty_attempts_then_resume_uses_checkpoint(self):
        self.enqueue(mission_id="MISS-BL093-001")
        client = FakeClient(
            catalog=self.FOUR_FREE_CATALOG,
            empty_models={"a-free", "b-free", "c-free"})
        result = self.dispatch(client, max_attempts=3, allow_paid=False)
        self.assertEqual(result["state"], "MODEL_LIMITED")
        self.assertEqual(result["attempts_used"], 3)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        self.assertEqual(record["state"], "MODEL_LIMITED")
        self.assertEqual(record["attempt"], 3)
        self.assertEqual(len(record["checkpoints"]), 3)
        self.assertTrue(all(
            cp["interruption_kind"] == "empty_response"
            for cp in record["checkpoints"]))
        for model in ("a-free", "b-free", "c-free"):
            ref = f"opencode/{model}"
            self.assertIn(ref, state["model_limits"])
            self.assertIn("resposta vazia",
                          state["model_limits"][ref]["evidence"])
            self.assertGreater(
                state["model_limits"][ref]["cooldown_until"],
                state["model_limits"][ref]["limited_at"])
        self.assertEqual(
            [(e["attempt"], e["outcome"], e["tokens"]["input"])
             for e in state["evaluations"]],
            [(1, "failure", 0), (2, "failure", 0),
             (3, "failure", 0)])
        posts_before = len(client.posts())
        self.assertEqual(posts_before, 6)  # 3 create + 3 prompt

        resumed = self.resume(client, max_attempts=2, allow_paid=False)
        self.assertEqual(resumed["state"], "COMPLETED")
        self.assertEqual(resumed["model"]["ref"], "opencode/d-free")
        self.assertEqual(resumed["attempt"], 4)
        self.assertEqual(resumed["attempts_used"], 1)
        self.assertEqual(resumed["previous_state"], "MODEL_LIMITED")
        self.assertEqual(resumed["authorized_by"], "painel")
        self.assertTrue(resumed["reconciled_before_resume"])
        self.assertTrue(resumed["checkpoint_reused"])
        # Reconciliação somente leitura + nova tentativa, sem reenvio
        # duplicado do prompt antigo.
        self.assertEqual(len(client.posts()), posts_before + 2)
        self.assertEqual(len(client.prompts), 4)
        continuation = client.prompts[-1]
        self.assertIn("RETOMADA", continuation)
        self.assertIn("CHECKPOINT", continuation)
        self.assertIn("NÃO repita escrita já feita", continuation)
        self.assertIn("resposta vazia", continuation)

        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        self.assertEqual(record["state"], "COMPLETED")
        self.assertEqual(record["attempt"], 4)
        self.assertTrue(record["attempt_reset_reason"])
        self.assertEqual(record["authorized_by"], "painel")
        self.assertTrue(record["reconciled_before_resume"])
        self.assertTrue(record["resumed_from_checkpoint"])
        self.assertEqual(len(record["resume_history"]), 1)
        self.assertEqual(record["resume_history"][0]["previous_attempt"], 3)
        self.assertEqual(record["resume_history"][0]["next_attempt"], 4)
        self.assertEqual(len(record["checkpoints"]), 3)
        self.assertEqual(record["previous_attempts"][-1]["attempt"], 3)
        self.assertEqual(record["previous_attempts"][-1]["state"],
                         "MODEL_LIMITED")
        # Cooldowns e rotação preservados; novo modelo não em cooldown.
        for model in ("a-free", "b-free", "c-free"):
            self.assertIn(f"opencode/{model}", state["model_limits"])
        self.assertNotIn("opencode/d-free", state["model_limits"])
        self.assertEqual(
            [(e["attempt"], e["outcome"])
             for e in state["evaluations"]],
            [(1, "failure"), (2, "failure"),
             (3, "failure"), (4, "success")])
        audit = [line for line in self.audit_lines()
                 if line.get("action") == "resume_limited_mission"]
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["mission_id"], "MISS-BL093-001")
        self.assertEqual(audit[0]["authorized_by"], "painel")
        self.assertEqual(audit[0]["attempt"], 4)
        self.assertTrue(audit[0]["reconciled_before_resume"])
        self.assertTrue(audit[0]["checkpoint_reused"])
        self.assertIn("opencode/c-free", audit[0]["excluded_models"])
        self.assertEqual(audit[0]["max_attempts"], 2)

    def test_resume_reconciliation_completes_result_without_post(self):
        import hashlib
        self.enqueue(mission_id="MISS-BL093-001")
        client = FakeClient(empty_models={"hy4-flash-free"})
        first = self.dispatch(client, max_attempts=1, allow_paid=False)
        self.assertEqual(first["state"], "MODEL_LIMITED")
        posts_before = len(client.posts())
        # O resultado integral apareceu na sessão antes da retomada.
        client.empty_models.clear()
        resumed = self.resume(client)
        self.assertEqual(resumed["state"], "COMPLETED")
        self.assertTrue(resumed["read_only_reconciliation"])
        self.assertEqual(resumed["posts"], 0)
        self.assertEqual(len(client.posts()), posts_before)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        self.assertEqual(record["state"], "COMPLETED")
        self.assertEqual(record["attempt"], 1)
        self.assertTrue(record["result_file"].endswith(
            os.path.join("results", "MISS-BL093-001.md")))
        expected = "RESULTADO MISS-BL093-001\nok"
        self.assertEqual(
            record["result_sha256"],
            hashlib.sha256(expected.encode("utf-8")).hexdigest())
        with open(record["result_file"], encoding="utf-8") as fh:
            self.assertIn("RESULTADO MISS-BL093-001", fh.read())
        # A avaliação da tentativa interrompida vira success, sem duplicar.
        self.assertEqual(
            [(e["attempt"], e["outcome"])
             for e in state["evaluations"]],
            [(1, "success")])

    def test_resume_ambiguous_write_escalates_unknown_without_post(self):
        self.enqueue(mission_id="MISS-BL093-001")
        client = FakeClient(execution_limit=True)
        first = self.dispatch(client, max_attempts=1, allow_paid=False)
        self.assertEqual(first["state"], "MODEL_LIMITED")
        posts_before = len(client.posts())
        self.assertEqual(posts_before, 2)
        client.ambiguous_write = True
        with self.assertRaises(disp.DispatchError) as ctx:
            self.resume(client)
        self.assertIn("UNKNOWN", str(ctx.exception))
        self.assertIn("escrita ambígua", str(ctx.exception))
        self.assertEqual(len(client.posts()), posts_before)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        self.assertEqual(record["state"], "UNKNOWN")
        self.assertIn("nada reenviado", record["block_reason"])
        self.assertFalse(
            record["resume_reconciliation"]["safe_to_resume"])
        self.assertEqual(record["attempt"], 1)
        self.assertEqual(
            [(e["attempt"], e["outcome"])
             for e in state["evaluations"]],
            [(1, "failure")])

    def test_resumed_zero_tokens_exhausted_blocks_limit_and_guard(self):
        self.enqueue(mission_id="MISS-BL093-001")
        catalog = {"data": [
            row for row in self.FOUR_FREE_CATALOG["data"]
            if row["modelID"] != "d-free"]}
        client = FakeClient(
            catalog=catalog,
            empty_models={"a-free", "b-free", "c-free"})
        first = self.dispatch(client, max_attempts=1, allow_paid=False)
        self.assertEqual(first["state"], "MODEL_LIMITED")
        stale = disp.load_state(self.state)
        resumed = self.resume(client, max_attempts=2, allow_paid=False)
        self.assertEqual(resumed["state"], "BLOCKED_LIMIT")
        self.assertTrue(resumed["blocked_limit"])
        self.assertEqual(resumed["attempts_used"], 2)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        self.assertEqual(record["state"], "BLOCKED_LIMIT")
        self.assertEqual(record["attempt"], 3)
        closure = record["closure"]
        self.assertEqual(closure["action"], "blocked_limit")
        self.assertTrue(closure["zero_token"])
        self.assertEqual(closure["max_attempts"], 2)
        reason = record["block_reason"]
        for needle in ("0 tokens", "cooldown", "retomar pelo painel",
                       "opencode/b-free", "opencode/c-free",
                       "resposta vazia"):
            self.assertIn(needle, reason)
        self.assertEqual(closure["reason"], reason)
        self.assertIn("opencode/a-free", state["model_limits"])
        self.assertIn("opencode/b-free", state["model_limits"])
        self.assertIn("opencode/c-free", state["model_limits"])
        # BLOCKED_LIMIT com closure não é reeleito pelo despacho
        # automático; só volta por decisão explícita.
        self.assertEqual(
            disp.eligible_missions(disp.load_queue(self.queue), state), [])
        self.assertEqual(
            disp.list_queue(self.queue, self.state)["pending"], [])
        with self.assertRaises(disp.DispatchError):
            self.dispatch(FakeClient(catalog=catalog), allow_paid=False)
        # Guarda #194: snapshot atrasado do polling não desfaz o closure.
        disp._save_dispatch_state(
            self.state, stale, "MISS-BL093-001")
        fresh = disp.load_state(self.state)["missions"]["MISS-BL093-001"]
        self.assertEqual(fresh["state"], "BLOCKED_LIMIT")
        self.assertEqual(fresh["closure"]["reason"], reason)

    def test_resume_when_tier_exhausted_escalates_blocked_limit(self):
        # BL-093: após 3 tentativas vazias o tier inteiro fica em
        # cooldown; retomar sem modelo disponível não some em silêncio.
        self.enqueue(mission_id="MISS-BL093-001")
        catalog = {"data": [
            row for row in self.FOUR_FREE_CATALOG["data"]
            if row["modelID"] != "d-free"]}
        client = FakeClient(
            catalog=catalog,
            empty_models={"a-free", "b-free", "c-free"})
        first = self.dispatch(client, max_attempts=3, allow_paid=False)
        self.assertEqual(first["state"], "MODEL_LIMITED")
        posts_before = len(client.posts())
        resumed = self.resume(client, max_attempts=2, allow_paid=False)
        self.assertEqual(resumed["state"], "BLOCKED_LIMIT")
        self.assertEqual(resumed["attempts_used"], 0)
        self.assertEqual(len(client.posts()), posts_before)
        record = disp.load_state(
            self.state)["missions"]["MISS-BL093-001"]
        self.assertEqual(record["state"], "BLOCKED_LIMIT")
        self.assertEqual(record["closure"]["action"], "blocked_limit")
        self.assertEqual(record["attempt"], 3)
        for needle in ("0 tokens", "cooldown", "retomar pelo painel",
                       "opencode/a-free", "opencode/b-free",
                       "opencode/c-free", "seleção sem modelo disponível"):
            self.assertIn(needle, record["block_reason"])

    def test_resume_blocked_limit_with_closure_can_be_retaken(self):
        # BLOCKED_LIMIT com closure continua retomável pelo caminho
        # explícito (painel/CLI), que limpa o closure ao reivindicar.
        self.enqueue(mission_id="MISS-BL093-001")
        client = FakeClient(catalog=self.FOUR_FREE_CATALOG,
                            empty_models={"a-free"})
        first = self.dispatch(client, max_attempts=1, allow_paid=False)
        self.assertEqual(first["state"], "MODEL_LIMITED")
        # Simula fechamento anterior em BLOCKED_LIMIT com closure e
        # cooldown expirado; a retomada deve escolher outro modelo.
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        record["state"] = "BLOCKED_LIMIT"
        record["closure"] = {"action": "blocked_limit",
                             "closed_at": "2026-12-30T00:00:00+00:00",
                             "previous_state": "MODEL_LIMITED",
                             "reason": "bloqueio anterior"}
        record["block_reason"] = "bloqueio anterior"
        state["model_limits"] = {}
        disp._write_state(self.state, state)
        resumed = self.resume(client, max_attempts=1, allow_paid=False)
        # A sessão antiga (a-free) não tem resultado; o novo modelo
        # b-free conclui e o closure antigo não persiste.
        self.assertEqual(resumed["state"], "COMPLETED")
        fresh = disp.load_state(self.state)["missions"]["MISS-BL093-001"]
        self.assertEqual(fresh["state"], "COMPLETED")
        self.assertNotIn("closure", fresh)
        self.assertEqual(fresh["attempt"], 2)
        self.assertEqual(fresh["model"]["ref"], "opencode/b-free")

    def test_resume_preserves_model_ref_and_d014_fields_in_record(self):
        self.enqueue(
            mission_id="MISS-BL093-001",
            model_ref="opencode/hy4-flash-free",
            paid_criterion="qualidade",
            paid_justification="revisão profunda de teste")
        first_client = FakeClient(limit_models={"hy4-flash-free"})
        with self.assertRaises(disp.DispatchError):
            self.dispatch(first_client, max_attempts=1,
                          allow_paid=False)
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        self.assertEqual(record["state"], "BLOCKED_LIMIT")
        self.assertEqual(record["model_ref"], "opencode/hy4-flash-free")
        self.assertEqual(record["paid_criterion"], "qualidade")
        self.assertEqual(record["paid_justification"],
                         "revisão profunda de teste")
        # Retomada reconstrói a missão do registro e mantém os campos
        # explícitos/D-014, excluindo o base limitado e usando outro livre.
        resumed = self.resume(FakeClient(), max_attempts=1,
                              allow_paid=False)
        self.assertEqual(resumed["state"], "COMPLETED")
        self.assertEqual(resumed["model"]["ref"], "opencode/outro-free")
        fresh = disp.load_state(self.state)["missions"]["MISS-BL093-001"]
        self.assertEqual(fresh["model_ref"], "opencode/hy4-flash-free")
        self.assertEqual(fresh["paid_criterion"], "qualidade")
        self.assertEqual(fresh["paid_justification"],
                         "revisão profunda de teste")

    def test_resume_revalidates_paused_budget_wip_and_paths(self):
        self.enqueue(mission_id="MISS-BL093-001",
                     paths=["docs/operations/DISPATCHER.md"])
        client = FakeClient(catalog=self.FOUR_FREE_CATALOG,
                            empty_models={"a-free"})
        first = self.dispatch(client, max_attempts=1, allow_paid=False)
        self.assertEqual(first["state"], "MODEL_LIMITED")
        posts_before = len(client.posts())

        paused = os.path.join(self.tmp.name, "PAUSED")
        with open(paused, "w") as fh:
            fh.write("pausado\n")
        with self.assertRaises(disp.DispatchError) as ctx:
            self.resume(client)
        self.assertIn("PAUSED", str(ctx.exception))
        os.unlink(paused)

        auto_config = os.path.join(self.tmp.name, "auto.json")
        with open(auto_config, "w") as fh:
            json.dump({"enabled": True, "max_missions_per_day": 0}, fh)
        with self.assertRaises(disp.DispatchError) as ctx:
            self.resume(client)
        self.assertIn("orçamento", str(ctx.exception))
        os.unlink(auto_config)

        state = disp.load_state(self.state)
        state["missions"]["MISS-OUTRA"] = {
            "mission_id": "MISS-OUTRA", "agent": "A",
            "state": "RUNNING", "attempt": 1,
            "paths": ["docs/operations/OUTRO.md"],
        }
        disp._write_state(self.state, state)
        with self.assertRaises(disp.DispatchError) as ctx:
            self.resume(client)
        self.assertIn("WIP 1", str(ctx.exception))
        state = disp.load_state(self.state)
        del state["missions"]["MISS-OUTRA"]
        state["missions"]["MISS-ESCRITA"] = {
            "mission_id": "MISS-ESCRITA", "agent": "B",
            "state": "RUNNING", "attempt": 1,
            "permission_profile": "declared",
            "permissions": [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "edit", "resource": "*", "effect": "allow"}],
            "paths": ["docs/operations/DISPATCHER.md"],
        }
        disp._write_state(self.state, state)
        with self.assertRaises(disp.DispatchError) as ctx:
            self.resume(client)
        self.assertIn("trava por paths", str(ctx.exception))
        self.assertEqual(len(client.posts()), posts_before)
        self.assertEqual(
            disp.load_state(self.state)["missions"]["MISS-BL093-001"]["state"],
            "MODEL_LIMITED")

    def test_cli_resume_limited_dispatches_and_audits_cli(self):
        import contextlib
        import io
        from unittest import mock
        self.enqueue(mission_id="MISS-BL093-001")
        client = FakeClient(empty_models={"hy4-flash-free"})
        first = self.dispatch(client, max_attempts=1, allow_paid=False)
        self.assertEqual(first["state"], "MODEL_LIMITED")
        out = io.StringIO()
        with mock.patch.object(disp, "_client", return_value=client) as mocked:
            with contextlib.redirect_stdout(out):
                code = disp.main([
                    "--state", self.state, "--queue-dir", self.queue,
                    "--endpoint", "http://127.0.0.1:42623",
                    "--resume-limited", "MISS-BL093-001",
                    "--max-attempts", "2"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertTrue(mocked.call_args.kwargs["write"])
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["mode"], "resume_limited")
        self.assertEqual(payload["state"], "COMPLETED")
        self.assertEqual(payload["attempt"], 2)
        self.assertEqual(payload["authorized_by"], "CLI")
        state = disp.load_state(self.state)
        record = state["missions"]["MISS-BL093-001"]
        self.assertEqual(record["authorized_by"], "CLI")
        self.assertTrue(record["attempt_reset_reason"])
        self.assertEqual(
            record["resume_history"][0]["authorized_by"], "CLI")
        audit = [line for line in self.audit_lines()
                 if line.get("action") == "resume_limited_mission"]
        self.assertEqual(audit[0]["authorized_by"], "CLI")

    def test_resume_rejects_terminal_active_and_unknown_id(self):
        self.enqueue(mission_id="MISS-BL093-001")
        client = FakeClient()
        state = disp.load_state(self.state)
        state["missions"]["MISS-BL093-001"] = {
            "mission_id": "MISS-BL093-001", "agent": "A",
            "state": "COMPLETED", "attempt": 1,
        }
        disp._write_state(self.state, state)
        with self.assertRaises(disp.DispatchError) as ctx:
            self.resume(client)
        self.assertIn("COMPLETED", str(ctx.exception))
        state["missions"]["MISS-BL093-001"]["state"] = "RUNNING"
        disp._write_state(self.state, state)
        with self.assertRaises(disp.DispatchError) as ctx:
            self.resume(client)
        self.assertIn("RUNNING", str(ctx.exception))
        with self.assertRaises(disp.DispatchError):
            disp.resume_limited_mission(
                "MISS-NAO-EXISTE", state_path=self.state,
                client=client, sleep=lambda _s: None, poll_seconds=0)
        self.assertEqual(client.posts(), [])


class DiscardMissionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state.json")

    def write(self, missions):
        state = {"missions": missions, "evaluations": [
            {"mission_id": "M-LIM", "attempt": 2, "outcome": "failure",
             "tokens": {"input": 1}, "cost": 0}
        ], "model_limits": {}}
        disp._write_state(self.state, state)

    def test_discard_limited_and_blocked_with_audit(self):
        self.write({
            "M-LIM": {"mission_id": "M-LIM", "agent": "B",
                      "state": "MODEL_LIMITED", "attempt": 2,
                      "block_reason": "limite"},
            "M-BLOCK": {"mission_id": "M-BLOCK", "agent": "A",
                        "state": "BLOCKED_LIMIT", "attempt": 1},
            "M-RUN": {"mission_id": "M-RUN", "agent": "A",
                      "state": "RUNNING", "attempt": 1},
            "M-UNK": {"mission_id": "M-UNK", "agent": "B",
                      "state": "UNKNOWN", "attempt": 1},
        })
        result = disp.discard_mission(
            state_path=self.state, mission_id="M-LIM",
            reason="não interessa mais")
        self.assertEqual(result["state"], "DISCARDED")
        self.assertEqual(result["previous_state"], "MODEL_LIMITED")
        self.assertEqual(result["posts"], 0)
        state = disp.load_state(self.state)
        record = state["missions"]["M-LIM"]
        self.assertEqual(record["state"], "DISCARDED")
        self.assertEqual(record["closure"]["action"], "discard")
        self.assertIn("não interessa mais", record["block_reason"])
        self.assertEqual(len(state["evaluations"]), 1)
        self.assertEqual(state["evaluations"][0]["discard_reason"],
                         "não interessa mais")
        self.assertEqual(state["evaluations"][0]["discarded_from_state"],
                         "MODEL_LIMITED")
        # descarte de BLOCKED_LIMIT também impede redespacho
        ok = disp.discard_mission(
            state_path=self.state, mission_id="M-BLOCK")
        self.assertTrue(ok["state"] == "DISCARDED")
        self.assertIn("descartada", disp.load_state(
            self.state)["missions"]["M-BLOCK"]["block_reason"])
        # já descartada, ativa ou ambígua não podem ser descartadas
        with self.assertRaises(disp.DispatchError):
            disp.discard_mission(state_path=self.state, mission_id="M-LIM")
        with self.assertRaises(disp.DispatchError):
            disp.discard_mission(state_path=self.state, mission_id="M-RUN")
        with self.assertRaises(disp.DispatchError):
            disp.discard_mission(state_path=self.state, mission_id="M-UNK")
        with self.assertRaises(disp.DispatchError):
            disp.discard_mission(state_path=self.state, mission_id="NAO")
        # CLI sem endpoint/rede
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = disp.main(["--state", self.state,
                              "--discard-mission", "M-BLOCK",
                              "--discard-reason", "teste"])
        self.assertEqual(code, 2)  # já descartada acima
        self.assertIn("blocked", out.getvalue())
        # limpa estado e testa CLI de sucesso sem endpoint
        self.write({"M-LIM": {"mission_id": "M-LIM", "agent": "B",
                              "state": "MODEL_LIMITED", "attempt": 1}})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = disp.main(["--state", self.state,
                              "--discard-mission", "M-LIM",
                              "--discard-reason", "cli"])
        self.assertEqual(code, 0)
        self.assertIn('"DISCARDED"', out.getvalue())


class QuestionAutoAnswerMissionTest(unittest.TestCase):
    """AUTO-12: campo por missão validado e propagado no registro."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(self.worktree, "docs",
                                 "operations"))
        with open(os.path.join(self.worktree, disp.KERNEL_REL), "w") as fh:
            fh.write("# Kernel\n")
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        self.state = os.path.join(self.tmp.name, "state.json")

    def mission(self, **overrides):
        mission = {
            "mission_id": "MISS-QA-001", "agent": "A",
            "worktree": self.worktree, "scope": "somente leitura",
            "instructions": "Leia o kernel.", "task_type": "docs",
            "authorization_reference": "auto12-teste",
            "paths": ["docs/operations/DISPATCHER.md"],
        }
        mission.update(overrides)
        return mission

    def test_default_off_bounded_validated_and_recorded(self):
        default = disp.validate_mission(self.mission())
        self.assertEqual(default["question_policy"], "forbid")
        self.assertEqual(default["question_auto_answer"], "off")
        with self.assertRaises(disp.DispatchError):
            disp.validate_mission(
                self.mission(question_auto_answer="bounded"))
        bounded = disp.validate_mission(
            self.mission(question_policy="allow",
                         question_auto_answer="bounded"))
        self.assertEqual(bounded["question_policy"], "allow")
        self.assertEqual(bounded["question_auto_answer"], "bounded")
        for bad in ("yes", "BOUNDED", 1):
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                disp.validate_mission(
                    self.mission(question_auto_answer=bad))
        self.assertRaises(disp.DispatchError,
                          disp.validate_mission,
                          self.mission(question_auto_answer="talvez"))

    def test_guided_interaction_mode_validation(self):
        guided = disp.validate_mission(
            self.mission(interaction_mode="guided",
                         question_policy="allow",
                         question_auto_answer="off"))
        self.assertEqual(guided["interaction_mode"], "guided")
        self.assertEqual(guided["question_policy"], "allow")
        with self.assertRaises(disp.DispatchError):
            disp.validate_mission(self.mission(interaction_mode="guided"))
        with self.assertRaises(disp.DispatchError):
            disp.validate_mission(self.mission(
                interaction_mode="guided", question_policy="allow",
                question_auto_answer="bounded"))
        with self.assertRaises(disp.DispatchError):
            disp.validate_mission(self.mission(interaction_mode="outro"))

    def test_guided_mission_record_and_resume_keep_interaction_mode(self):
        mission = self.mission(interaction_mode="guided",
                               question_policy="allow",
                               question_auto_answer="off")
        with open(os.path.join(self.queue, "001.json"), "w") as fh:
            json.dump(mission, fh)
        result = disp.dispatch_next(
            FakeClient(), queue_dir=self.queue, state_path=self.state,
            sleep=lambda _s: None, poll_seconds=0, timeout_seconds=5)
        self.assertEqual(result["state"], "COMPLETED")
        record = disp.load_state(self.state)["missions"]["MISS-QA-001"]
        self.assertEqual(record["interaction_mode"], "guided")
        rebuilt = disp._mission_for_resume(record)
        self.assertEqual(rebuilt["interaction_mode"], "guided")

    def test_bounded_mission_record_keeps_field(self):
        mission = self.mission(question_policy="allow",
                               question_auto_answer="bounded")
        with open(os.path.join(self.queue, "001.json"), "w") as fh:
            json.dump(mission, fh)
        result = disp.dispatch_next(
            FakeClient(), queue_dir=self.queue, state_path=self.state,
            sleep=lambda _s: None, poll_seconds=0, timeout_seconds=5)
        self.assertEqual(result["state"], "COMPLETED")
        record = disp.load_state(self.state)["missions"]["MISS-QA-001"]
        self.assertEqual(record["question_auto_answer"], "bounded")
        # Retomada reconstrói a missão a partir do registro sem perder
        # o opt-in por missão.
        rebuilt = disp._mission_for_resume(record)
        self.assertEqual(rebuilt["question_auto_answer"], "bounded")


if __name__ == "__main__":
    unittest.main()
