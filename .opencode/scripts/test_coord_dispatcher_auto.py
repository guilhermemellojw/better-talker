#!/usr/bin/env python3
"""Testes host-only da Fase 2 (fila autônoma, D-016), sem rede real.

Nenhum teste liga o serviço de verdade: cliente falso, configuração em
diretório temporário e despacho somente contra o ``FakeClient``.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_dispatcher_auto as auto  # noqa: E402
import coord_dispatcher_shadow as shadow  # noqa: E402
from test_coord_dispatcher import CATALOG, FakeClient  # noqa: E402

PAID_ONLY_CATALOG = {"data": [
    {"providerID": "opencode-go", "modelID": "deepseek-v4.1-flash",
     "cost": [{"input": 0.15, "output": 0.60}],
     "capabilities": {"toolcall": True}, "enabled": True,
     "status": "active", "limit": {"context": 1048576},
     "variants": [{"id": "none"}]},
]}


class AutoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(self.worktree, "docs", "operations"))
        with open(os.path.join(self.worktree, disp.KERNEL_REL),
                  "w") as fh:
            fh.write("# kernel de teste\n")
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        self.state = os.path.join(self.tmp.name, "dispatcher",
                                  "state.json")
        os.makedirs(os.path.dirname(self.state))
        self.cred = os.path.join(self.tmp.name, "cred")
        with open(self.cred, "w", encoding="utf-8") as handle:
            handle.write("senha-de-teste\n")
        os.chmod(self.cred, 0o600)
        self.clients = []
        self.catalog = CATALOG

    def enqueue(self, name="101.json", **overrides):
        mission = {
            "mission_id": "MISS-AUTO-001", "agent": "A",
            "worktree": self.worktree, "scope": "somente leitura",
            "instructions": "Leia o kernel.", "task_type": "docs",
            "paths": ["docs/operations/DISPATCHER.md"],
            "authorization_reference": "fase2-teste",
        }
        mission.update(overrides)
        with open(os.path.join(self.queue, name), "w",
                  encoding="utf-8") as handle:
            json.dump(mission, handle)
        return mission

    def write_config(self, **overrides):
        config = {"enabled": True}
        config.update(overrides)
        path = auto.config_path(self.state)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(config, handle)
        return path

    def factory(self, endpoint, password):
        self.assertEqual(password, "senha-de-teste")
        client = FakeClient(catalog=self.catalog)
        client.endpoint = endpoint
        self.clients.append(client)
        return client

    def cycle(self, **kwargs):
        kwargs.setdefault("queue_dir", self.queue)
        kwargs.setdefault("state_path", self.state)
        kwargs.setdefault("endpoint", "http://127.0.0.1:42623")
        kwargs.setdefault("credential_file", self.cred)
        kwargs.setdefault("client_factory", self.factory)
        kwargs.setdefault("dispatch_kwargs", {
            "sleep": lambda s: None, "poll_seconds": 0,
            "timeout_seconds": 5})
        return auto.auto_cycle(**kwargs)

    def seed_evaluation(self, **overrides):
        evaluation = {
            "mission_id": "MISS-ONTEM-001", "attempt": 1,
            "task_type": "docs", "agent": "A",
            "model_ref": "opencode/hy4-flash-free",
            "cost_category": "free", "outcome": "success",
            "cost": 0, "tokens": {"input": 10, "output": 5},
            "dispatched_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
        evaluation.update(overrides)
        state = disp.load_state(self.state)
        state["evaluations"].append(evaluation)
        disp._write_state(self.state, state)

    def test_coordinator_proposal_generated_not_enqueued(self):
        # Fase 3 em modo proposta: concluiu, propõe/escala, não
        # enfileira a próxima missão sozinha.
        backlog = os.path.join(self.worktree, "docs", "operations",
                               "BACKLOG.md")
        with open(backlog, "w", encoding="utf-8") as fh:
            fh.write("### BL-098 — Leitura (PR #98)\n\n"
                     "- **Paths prováveis:** "
                     "`docs/operations/DISPATCHER.md`.\n"
                     "- **Critério de aceite:** leitura sem provider.\n"
                     "- **Estado/próxima ação:** `pronto`.\n"
                     "- **Decisão de Guilherme:** só o merge.\n")
        with open(os.path.join(
                self.worktree, "docs", "operations",
                "DISPATCHER.md"), "w") as fh:
            fh.write("# dispatcher\n")
        self.enqueue(
            mission_id="MISS-BL098-DIAGNOSTICO-001",
            coordinator={"cycle_id": "BL-098-ciclo-1",
                         "item_id": "BL-098", "stage": "diagnostico",
                         "step": 1})
        self.write_config(coordinator_proposals=True)
        record = self.cycle()
        self.assertTrue(record["dispatched"])
        self.assertEqual(record["state"], "COMPLETED")
        self.assertTrue(os.path.isfile(record["result_file"]))
        self.assertIsNotNone(record["coordinator"])
        self.assertIn(record["coordinator"]["action"],
                      ("propose", "escalate"))
        # Só o arquivo da missão original continua na fila.
        self.assertEqual(os.listdir(self.queue), ["101.json"])

    # -- desligado por padrão ------------------------------------------

    def test_without_config_is_disabled_and_never_dispatches(self):
        self.enqueue()
        result = self.cycle()
        self.assertTrue(result["disabled"])
        self.assertEqual(result["posts"], 0)
        self.assertEqual(self.clients, [])

    def test_enabled_false_is_disabled(self):
        self.enqueue()
        self.write_config(enabled=False)
        result = self.cycle()
        self.assertTrue(result["disabled"])
        self.assertEqual(self.clients, [])

    def test_invalid_config_blocks_without_dispatch(self):
        self.enqueue()
        with open(auto.config_path(self.state), "w") as handle:
            handle.write("{invalido")
        with self.assertRaises(disp.DispatchError):
            self.cycle()
        self.assertEqual(self.clients, [])

    def test_negative_budget_blocks_without_dispatch(self):
        self.enqueue()
        self.write_config(max_missions_per_day=-1)
        with self.assertRaises(disp.DispatchError):
            self.cycle()
        self.assertEqual(self.clients, [])

    # -- kill switch -----------------------------------------------------

    def test_paused_file_prevents_dispatch_even_when_enabled(self):
        self.enqueue()
        self.write_config()
        with open(shadow.paused_path(self.state), "w") as handle:
            handle.write("pausado pelo mantenedor\n")
        result = self.cycle()
        self.assertTrue(result["paused"])
        self.assertEqual(result["posts"], 0)
        self.assertEqual(self.clients, [])

    # -- despacho sequencial --------------------------------------------

    def test_three_queued_missions_run_in_sequence(self):
        self.write_config()
        for index, agent in enumerate(("A", "B", "C"), start=1):
            self.enqueue(f"10{index}.json",
                         mission_id=f"MISS-AUTO-00{index}", agent=agent)
        logs = []
        auto.run_loop(
            interval_seconds=0.01, max_cycles=3,
            sleep=lambda s: None, log=logs.append,
            queue_dir=self.queue, state_path=self.state,
            endpoint="http://127.0.0.1:42623",
            credential_file=self.cred, client_factory=self.factory,
            dispatch_kwargs={"sleep": lambda s: None,
                             "poll_seconds": 0, "timeout_seconds": 5})
        self.assertEqual([entry["mission_id"] for entry in logs],
                         ["MISS-AUTO-001", "MISS-AUTO-002",
                          "MISS-AUTO-003"])
        self.assertTrue(all(entry["state"] == "COMPLETED"
                            for entry in logs))
        state = disp.load_state(self.state)
        self.assertEqual(len(state["evaluations"]), 3)

    def test_empty_queue_blocks_without_posts(self):
        self.write_config()
        result = self.cycle()
        self.assertTrue(result["blocked"])
        self.assertEqual(result["posts"], 0)

    def test_unknown_blocks_role_and_is_never_resent(self):
        self.write_config()
        self.enqueue()
        state = disp.load_state(self.state)
        state["missions"]["MISS-AUTO-001"] = {
            "mission_id": "MISS-AUTO-001", "agent": "A",
            "state": "UNKNOWN", "attempt": 1,
            "dispatched_at": datetime.now(timezone.utc).isoformat(),
        }
        disp._write_state(self.state, state)
        self.enqueue("102.json", mission_id="MISS-AUTO-002")
        result = self.cycle()
        self.assertTrue(result["blocked"])
        self.assertIn("WIP 1", result["reason"])
        for client in self.clients:
            self.assertEqual(client.posts(), [])
        state = disp.load_state(self.state)
        self.assertEqual(
            state["missions"]["MISS-AUTO-001"]["state"], "UNKNOWN")

    # -- orçamento --------------------------------------------------------

    def test_mission_budget_pauses_queue(self):
        self.enqueue()
        self.write_config(max_missions_per_day=1)
        self.seed_evaluation()
        result = self.cycle()
        self.assertTrue(result["budget_exceeded"])
        self.assertEqual(result["posts"], 0)
        self.assertEqual(self.clients, [])

    def test_token_budget_pauses_queue_cache_excluded(self):
        self.enqueue()
        self.write_config(max_tokens_per_day=100)
        self.seed_evaluation(tokens={
            "input": 60, "output": 40, "reasoning": 0,
            "cache": {"read": 10_000_000, "write": 0}})
        result = self.cycle()
        self.assertTrue(result["budget_exceeded"])
        self.assertIn("tokens", result["reason"])
        self.assertEqual(self.clients, [])

    def test_yesterday_usage_does_not_count(self):
        self.enqueue()
        self.write_config(max_missions_per_day=1)
        self.seed_evaluation(
            dispatched_at="2020-01-01T12:00:00+00:00",
            finished_at="2020-01-01T12:05:00+00:00")
        result = self.cycle()
        self.assertTrue(result["dispatched"])
        self.assertEqual(result["state"], "COMPLETED")

    def test_paid_cap_zero_blocks_pool_exhausted_fallback(self):
        self.enqueue()
        self.write_config()  # max_paid_cost_per_day default 0
        self.catalog = PAID_ONLY_CATALOG
        result = self.cycle()
        self.assertTrue(result["blocked"])
        self.assertIn("custo pago", result["reason"])
        self.assertFalse(result["allow_paid"])
        for client in self.clients:
            self.assertEqual(client.posts(), [])

    def test_paid_cap_zero_blocks_explicit_paid_mission(self):
        self.enqueue(model_ref="opencode-go/deepseek-v4.1-flash",
                     paid_criterion="qualidade",
                     paid_justification="teste")
        self.write_config()
        result = self.cycle()
        self.assertTrue(result["blocked"])
        self.assertIn("custo pago", result["reason"])
        for client in self.clients:
            self.assertEqual(client.posts(), [])

    def test_paid_cap_positive_allows_d014_fallback(self):
        self.enqueue()
        self.write_config(max_paid_cost_per_day=1.0)
        self.catalog = PAID_ONLY_CATALOG
        result = self.cycle()
        self.assertTrue(result["dispatched"])
        self.assertTrue(result["allow_paid"])
        self.assertEqual(result["model_ref"],
                         "opencode-go/deepseek-v4.1-flash")

    def test_paid_cap_reached_today_blocks_paid_again(self):
        self.enqueue()
        self.write_config(max_paid_cost_per_day=0.5)
        self.seed_evaluation(cost=0.5, cost_category="included",
                             model_ref="opencode-go/deepseek-v4.1-flash")
        self.catalog = PAID_ONLY_CATALOG
        result = self.cycle()
        self.assertTrue(result["blocked"])
        self.assertFalse(result["allow_paid"])
        for client in self.clients:
            self.assertEqual(client.posts(), [])

    # -- loop / log --------------------------------------------------------

    def test_loop_logs_repeated_block_once_without_password(self):
        self.enqueue()
        logs = []
        auto.run_loop(
            interval_seconds=0.01, max_cycles=3,
            sleep=lambda s: None, log=logs.append,
            queue_dir=self.queue, state_path=self.state,
            endpoint="http://127.0.0.1:42623",
            credential_file=self.cred, client_factory=self.factory)
        self.assertEqual(len(logs), 1)
        self.assertTrue(logs[0]["disabled"])
        self.assertNotIn("senha-de-teste", json.dumps(logs))

    def test_defaults_are_conservative_and_paid_zero(self):
        self.write_config()
        config = auto.load_config(self.state)
        # Default calibrado no ciclo BL-098 (27/12/2026): 12/dia,
        # a rever após mais ciclos; pago continua 0.
        self.assertEqual(auto.DEFAULT_MAX_MISSIONS_PER_DAY, 12)
        self.assertEqual(config["max_missions_per_day"],
                         auto.DEFAULT_MAX_MISSIONS_PER_DAY)
        self.assertEqual(config["max_tokens_per_day"],
                         auto.DEFAULT_MAX_TOKENS_PER_DAY)
        self.assertEqual(config["max_paid_cost_per_day"], 0.0)
        self.assertIsNone(config["default_model_ref"])
        self.assertEqual(config["question_timeout_seconds"], 900)
        self.assertEqual(config["no_progress_stall_seconds"],
                         disp.DEFAULT_NO_PROGRESS_STALL_SECONDS)
        self.assertEqual(config["repeat_threshold"],
                         disp.DEFAULT_REPEAT_THRESHOLD)

    # -- padrão global de modelo (Nível 2) --------------------------------

    def test_default_model_ref_free_pool_accepted(self):
        self.write_config(default_model_ref="opencode/hy4-flash-free")
        config = auto.load_config(self.state)
        self.assertEqual(config["default_model_ref"],
                         "opencode/hy4-flash-free")

    def test_default_model_ref_null_is_none(self):
        self.write_config(default_model_ref=None)
        self.assertIsNone(auto.load_config(self.state)["default_model_ref"])

    def test_default_model_ref_rejects_paid_and_malformed(self):
        for bad in ("opencode-go/deepseek-v4.1-flash",
                    "opencode-go/deepseek-v4.1-flash#high",
                    "sem-barra", "", " opencode/hy4-flash-free",
                    "opencode/hy4#", "opencode/hy4#a#b", 123):
            self.write_config(default_model_ref=bad)
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                auto.load_config(self.state)

    # -- AUTO-10: timeout de pergunta -------------------------------------

    def test_question_timeout_seconds_validation(self):
        self.write_config(question_timeout_seconds=30)
        self.assertEqual(auto.load_config(self.state)
                         ["question_timeout_seconds"], 30)
        for bad in (29, 0, -1, True, "900", 900.5):
            self.write_config(question_timeout_seconds=bad)
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                auto.load_config(self.state)

    # -- AUTO-8: no-progress/repetition config -----------------------------

    def test_no_progress_settings_validation(self):
        self.write_config(no_progress_stall_seconds=12.5,
                          repeat_threshold=4)
        config = auto.load_config(self.state)
        self.assertEqual(config["no_progress_stall_seconds"], 12.5)
        self.assertEqual(config["repeat_threshold"], 4)
        for bad in (0, -1, True, "60", None):
            self.write_config(no_progress_stall_seconds=bad)
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                auto.load_config(self.state)
        for bad in (1, 0, -1, True, "3", 3.5):
            self.write_config(repeat_threshold=bad)
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                auto.load_config(self.state)

    def test_auto_cycle_passes_no_progress_settings_to_dispatch(self):
        from unittest import mock
        self.enqueue()
        self.write_config(no_progress_stall_seconds=17,
                          repeat_threshold=5)
        captured = {}

        def fake_dispatch(client, **kwargs):
            captured.update(kwargs)
            return {
                "mode": "dispatch", "state": "COMPLETED",
                "mission_id": "MISS-AUTO-001", "agent": "A",
                "model": {"ref": "opencode/hy4-flash-free"},
                "attempts_used": 1,
            }

        with mock.patch.object(disp, "dispatch_next",
                               side_effect=fake_dispatch):
            result = self.cycle()
        self.assertTrue(result["dispatched"])
        self.assertEqual(captured["no_progress_stall_seconds"], 17.0)
        self.assertEqual(captured["repeat_threshold"], 5)

    def test_pool_calls_expire_questions_before_slots(self):
        from unittest import mock
        self.write_config(workers=3)
        calls = []

        def fake_expire(state_path, config):
            calls.append((state_path, config["question_timeout_seconds"]))
            return [{
                "mission_id": "MISS-EXP-001", "session_id": "ses_q1",
                "form_id": "f1", "close_result": {"state": "CLOSED_UNKNOWN"},
                "escalation_file": "question-timeout-x.json", "errors": [],
            }]

        logs = []
        with mock.patch.object(auto, "expire_questions_safe",
                               side_effect=fake_expire):
            auto.run_loop(
                interval_seconds=0.01, max_cycles=1,
                sleep=lambda s: None, log=logs.append,
                queue_dir=self.queue, state_path=self.state,
                endpoint="http://127.0.0.1:42623",
                credential_file=self.cred, client_factory=self.factory,
                dispatch_kwargs={"sleep": lambda s: None,
                                 "poll_seconds": 0, "timeout_seconds": 5})
        self.assertEqual(calls, [(self.state, 900)])
        expired = [entry for entry in logs if entry.get("question_expired")]
        self.assertEqual(len(expired), 1)
        self.assertEqual(expired[0]["mission_id"], "MISS-EXP-001")


if __name__ == "__main__":
    unittest.main()
