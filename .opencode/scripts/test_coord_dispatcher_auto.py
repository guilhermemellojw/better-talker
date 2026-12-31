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
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_dispatcher_auto as auto  # noqa: E402
import coord_question_bridge as bridge  # noqa: E402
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


class Auto12Test(unittest.TestCase):
    """AUTO-12: resposta automática limitada do coordenador (default off)."""

    SAFE_FIELDS = [{
        "id": "q0", "type": "multiselect",
        "question": "Como continuar a leitura?",
        "options": [
            {"label": "Continuar leitura", "value": "opt_a"},
            {"label": "Pausar leitura", "value": "opt_b"},
        ],
        "custom": False, "required": True,
    }]

    def setUp(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_coord_question_bridge import FakeQuestionAPI, write_endpoint
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.dispatcher = self.root / "dispatcher"
        self.dispatcher.mkdir()
        self.queue = self.root / "queue"
        self.queue.mkdir()
        self.state_path = str(self.dispatcher / "state.json")
        self.api = FakeQuestionAPI().start()
        self.addCleanup(self.api.stop)
        write_endpoint(self.root, self.api)
        self.worktree = str(self.root / "worktrees" / "worker-1")
        os.makedirs(self.worktree, exist_ok=True)

    def write_config(self, **overrides):
        config = {"enabled": True}
        config.update(overrides)
        path = auto.config_path(self.state_path)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(config, handle)

    def write_missions(self, missions):
        disp._write_state(self.state_path, {
            "missions": missions, "evaluations": [], "model_limits": {},
        })

    def mission(self, mission_id="MISS-Q-001", session_id="ses_q1", **extra):
        record = {
            "mission_id": mission_id, "agent": "A",
            "state": "RUNNING", "attempt": 1, "session_id": session_id,
            "worktree": self.worktree,
            "model": {"ref": "opencode/hy4-flash-free"},
            "question_policy": "allow",
            "question_auto_answer": "bounded",
            "coordinator": {
                "cycle_id": "C-AUTO12-1", "item_id": "BL-1",
                "stage": "implementacao", "step": 2,
            },
        }
        record.update(extra)
        return record

    def add_safe_form(self, session_id="ses_q1", form_id="f1", **kwargs):
        form = self.api.add_form(session_id, form_id,
                                 fields=self.SAFE_FIELDS)
        form.update(kwargs)
        return form

    def safe_question(self, mission_id="MISS-Q-001"):
        return {
            "mission_id": mission_id, "session_id": "ses_q1",
            "form_id": "f1", "title": "Qual caminho seguir?",
            "description": "Escolha uma opção oferecida pelo formulário.",
            "metadata": {"kind": "question"},
            "fields": [{
                "id": "q0", "type": "multiselect", "label": "Caminho",
                "description": "", "options": [
                    {"value": "opt_a", "label": "Opção A"},
                    {"value": "opt_b", "label": "Opção B"},
                ], "custom": False, "required": True, "metadata": {},
            }],
        }

    def test_config_defaults_and_validation(self):
        self.write_config()
        config = auto.load_config(self.state_path)
        self.assertIs(config["coordinator_auto_answer"], False)
        self.assertEqual(config["max_auto_answers_per_cycle"], 1)
        self.write_config(coordinator_auto_answer=True,
                          max_auto_answers_per_cycle=3)
        config = auto.load_config(self.state_path)
        self.assertIs(config["coordinator_auto_answer"], True)
        self.assertEqual(config["max_auto_answers_per_cycle"], 3)
        for bad in (1, "true", None):
            self.write_config(coordinator_auto_answer=bad)
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                auto.load_config(self.state_path)
        for bad in (-1, True, "1", 1.5, None):
            self.write_config(max_auto_answers_per_cycle=bad)
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                auto.load_config(self.state_path)

    def test_default_off_never_answers(self):
        self.write_config()
        self.write_missions({"MISS-Q-001": self.mission()})
        self.add_safe_form()
        config = auto.load_config(self.state_path)
        results = auto.auto_answer_questions(self.state_path, config)
        self.assertEqual(results, [])
        self.assertEqual(self.api.replies, [])
        self.assertEqual(len(self.api.interrupts), 0)
        self.assertFalse((self.root / "approvals.jsonl").exists())
        state = disp.load_state(self.state_path)
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"], "RUNNING")
        self.assertNotIn("auto_answer_counts", state)

    def test_evaluate_structural_whitelist(self):
        record = self.mission()
        question = self.safe_question()
        good = auto.evaluate_auto_answer(question, record)
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["rule_id"], auto.AUTO_ANSWER_RULE_ID)
        self.assertEqual(good["answer"], {"q0": ["opt_a"]})
        self.assertEqual(good["cycle_id"], "C-AUTO12-1")

        # custom=true no multiselect é aceito se a escolha é opção exata
        # oferecida; texto livre, termo de risco, política/etapa/cycle
        # inválidos continuam recusados.
        custom = self.safe_question()
        custom["fields"][0]["custom"] = True
        custom_result = auto.evaluate_auto_answer(custom, record)
        self.assertTrue(custom_result["ok"], custom_result)
        self.assertEqual(custom_result["answer"], {"q0": ["opt_a"]})
        free = self.safe_question()
        free["fields"][0]["type"] = "string"
        risky_title = self.safe_question()
        risky_title["title"] = "Confirmar merge do PR?"
        risky_option = self.safe_question()
        risky_option["fields"][0]["options"][1]["label"] = "Aprovar schema"
        accented = self.safe_question()
        accented["metadata"] = {"note": "decisão sobre orçamento"}
        no_options = self.safe_question()
        no_options["fields"][0]["options"] = []
        optional_only = self.safe_question()
        optional_only["fields"][0]["required"] = False
        bad_stage = self.safe_question()
        bad_stage["metadata"] = {"stage": "revisao"}
        cases = [
            (free, record),
            (risky_title, record),
            (risky_option, record),
            (accented, record),
            (no_options, record),
            (optional_only, record),
            (bad_stage, record),
            (question, self.mission(question_policy="forbid")),
            (question, self.mission(question_auto_answer="off")),
            (question, self.mission(coordinator={"cycle_id": "C",
                                                  "stage": "outra"})),
            (question, self.mission(coordinator={"stage": "revisao"})),
        ]
        for q, r in cases:
            result = auto.evaluate_auto_answer(q, r)
            self.assertFalse(result["ok"], (q, r, result))

    def test_unsafe_form_is_never_answered(self):
        self.write_config(coordinator_auto_answer=True,
                          max_auto_answers_per_cycle=2)
        self.write_missions({"MISS-Q-001": self.mission()})
        bad_fields = [{
            "id": "q0", "type": "multiselect",
            "question": "Revisar o merge do PR?",
            "options": [{"label": "Sim", "value": "sim"},
                        {"label": "Não", "value": "nao"}],
            "custom": False, "required": True,
        }]
        self.api.add_form("ses_q1", "f1", fields=bad_fields)
        free_fields = [{
            "id": "q0", "type": "string",
            "question": "Detalhe livre",
            "required": True,
        }]
        self.api.add_form("ses_q1", "f2", fields=free_fields)
        config = auto.load_config(self.state_path)
        results = auto.auto_answer_questions(self.state_path, config)
        self.assertEqual(results, [])
        self.assertEqual(self.api.replies, [])
        pending = bridge.collect_pending_questions(self.state_path)
        self.assertEqual(len(pending), 2)

    def test_custom_true_multiselect_with_offered_option_answered(self):
        self.write_config(coordinator_auto_answer=True,
                          max_auto_answers_per_cycle=1)
        self.write_missions({"MISS-Q-001": self.mission()})
        real_fields = [{
            "id": "q0", "type": "multiselect",
            "question": "Escolha uma opção",
            "options": [
                {"label": "Opção A", "value": "opt_a"},
                {"label": "Opção B", "value": "opt_b"},
            ],
            "custom": True, "required": True,
        }]
        self.api.add_form(
            "ses_q1", "f1", title="Qual caminho seguir?",
            description="Escolha uma opção oferecida pelo formulário.",
            fields=real_fields)
        config = auto.load_config(self.state_path)
        results = auto.auto_answer_questions(self.state_path, config)
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["ok"], results)
        self.assertEqual(results[0]["answer"], {"q0": ["opt_a"]})
        self.assertEqual(self.api.replies[-1]["body"],
                         {"answer": {"q0": ["opt_a"]}})
        self.assertEqual(self.api.interrupts, [])
        state = disp.load_state(self.state_path)
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"], "RUNNING")
        self.assertEqual(state["auto_answer_counts"]["C-AUTO12-1"], 1)
        audit_lines = (self.root / "approvals.jsonl").read_text().splitlines()
        entry = json.loads(audit_lines[-1])
        self.assertEqual(entry["action"], "auto_answer_question")
        self.assertEqual(entry["answer"], {"q0": ["opt_a"]})
        self.assertEqual(bridge.collect_pending_questions(self.state_path), [])

    def test_safe_answer_unblocks_continuation_and_audits(self):
        self.write_config(coordinator_auto_answer=True,
                          max_auto_answers_per_cycle=1)
        self.write_missions({"MISS-Q-001": self.mission()})
        self.add_safe_form()
        config = auto.load_config(self.state_path)
        results = auto.auto_answer_questions(self.state_path, config)
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["ok"])
        self.assertEqual(results[0]["rule_id"], auto.AUTO_ANSWER_RULE_ID)
        # Resposta usa exatamente a primeira opção oferecida pelo form.
        self.assertEqual(self.api.replies[-1]["body"],
                         {"answer": {"q0": ["opt_a"]}})
        self.assertEqual(self.api.interrupts, [])
        state = disp.load_state(self.state_path)
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"], "RUNNING")
        self.assertEqual(state["auto_answer_counts"]["C-AUTO12-1"], 1)
        audit_lines = (self.root / "approvals.jsonl").read_text().splitlines()
        [entry] = [json.loads(line) for line in audit_lines if line.strip()]
        self.assertEqual(entry["action"], "auto_answer_question")
        self.assertEqual(entry["authorized_by"], "coordenador")
        self.assertEqual(entry["rule_id"], auto.AUTO_ANSWER_RULE_ID)
        self.assertEqual(entry["mission_id"], "MISS-Q-001")
        self.assertEqual(entry["cycle_id"], "C-AUTO12-1")
        self.assertEqual(entry["answer"], {"q0": ["opt_a"]})
        self.assertEqual(entry["question"]["title"],
                         "Qual caminho seguir?")
        self.assertTrue(entry["at"])
        self.assertEqual(bridge.collect_pending_questions(self.state_path), [])

    def test_cycle_limit_escalates_to_existing_timeout(self):
        self.write_config(coordinator_auto_answer=True,
                          max_auto_answers_per_cycle=1)
        self.write_missions({"MISS-Q-001": self.mission()})
        self.api.add_form("ses_q1", "f1", fields=self.SAFE_FIELDS)
        self.api.add_form("ses_q1", "f2", fields=self.SAFE_FIELDS)
        now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
        config = auto.load_config(self.state_path)
        results = auto.auto_answer_questions(
            self.state_path, config, now=now)
        self.assertEqual(len(results), 1)
        self.assertEqual(len(self.api.replies), 1)
        pending = bridge.collect_pending_questions(self.state_path, now=now)
        self.assertEqual([q["form_id"] for q in pending], ["f2"])
        closed = []

        def close_mission(_root, mission_id, _reason):
            closed.append(mission_id)
            return {"state": "CLOSED_UNKNOWN"}

        expired = bridge.expire_questions(
            self.state_path, 30,
            now=now + timedelta(seconds=31),
            close_mission=close_mission,
        )
        self.assertEqual(len(expired), 1)
        self.assertEqual(expired[0]["form_id"], "f2")
        self.assertTrue(expired[0]["interrupted"])
        self.assertEqual(expired[0]["close_result"]["state"],
                         "CLOSED_UNKNOWN")
        self.assertEqual(closed, ["MISS-Q-001"])
        self.assertEqual(self.api.interrupts, ["ses_q1"])

    def test_paused_blocks_auto_answer(self):
        self.write_config(coordinator_auto_answer=True,
                          max_auto_answers_per_cycle=1)
        self.write_missions({"MISS-Q-001": self.mission()})
        self.add_safe_form()
        config = auto.load_config(self.state_path)
        (self.root / "PAUSED").write_text("pausado\n")
        self.assertEqual(
            auto.auto_answer_questions(self.state_path, config), [])
        (self.root / "PAUSED").unlink()
        (self.dispatcher / "PAUSED").write_text("pausado\n")
        self.assertEqual(
            auto.auto_answer_questions(self.state_path, config), [])
        self.assertEqual(self.api.replies, [])
        self.assertEqual(len(bridge.collect_pending_questions(self.state_path)),
                         1)

    def test_loop_answers_before_expiring_questions(self):
        from unittest import mock
        self.write_config()
        calls = []

        def fake_answer(state_path, config):
            calls.append("answer")
            return []

        def fake_expire(state_path, config):
            calls.append("expire")
            return []

        def fake_cycle(**kwargs):
            calls.append("cycle")
            return {"mode": "auto", "blocked": True, "posts": 0,
                    "reason": "teste"}

        with mock.patch.object(auto, "auto_answer_questions_safe",
                               side_effect=fake_answer) as answer_mock, \
                mock.patch.object(auto, "expire_questions_safe",
                                  side_effect=fake_expire), \
                mock.patch.object(auto, "auto_cycle",
                                  side_effect=fake_cycle):
            auto.run_loop(
                interval_seconds=0.01, max_cycles=1,
                sleep=lambda _s: None, log=lambda _r: None,
                queue_dir=str(self.queue), state_path=self.state_path,
                config_file=auto.config_path(self.state_path),
            )
        self.assertEqual(calls[:2], ["answer", "expire"])
        answer_mock.assert_called_once()


class MentorConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "dispatcher")
        os.makedirs(self.root)
        self.state = os.path.join(self.root, "state.json")
        self.path = auto.config_path(self.state)

    def write(self, **overrides):
        cfg = {"enabled": True}
        cfg.update(overrides)
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(cfg, handle)

    def test_mentor_defaults_validation_free_and_paid_d014(self):
        missing = auto.load_config(self.state)
        self.assertFalse(missing["mentor_enabled"])
        self.assertEqual(missing["mentor_max_messages_per_day"], 20)
        self.assertEqual(missing["mentor_max_tokens_per_day"], 200000)
        self.assertEqual(missing["mentor_timeout_seconds"], 120)
        self.assertEqual(missing["mentor_model_ref"],
                         "opencode/muse-ember-1.1-free#high")
        self.write(mentor_enabled=True,
                   mentor_max_messages_per_day=5,
                   mentor_max_tokens_per_day=1234,
                   mentor_timeout_seconds=42,
                   mentor_model_ref="opencode/hy4-flash-free#high")
        config = auto.load_config(self.state)
        self.assertTrue(config["mentor_enabled"])
        self.assertEqual(config["mentor_max_messages_per_day"], 5)
        self.assertEqual(config["mentor_max_tokens_per_day"], 1234)
        self.assertEqual(config["mentor_timeout_seconds"], 42)
        self.assertEqual(config["mentor_model_ref"],
                         "opencode/hy4-flash-free#high")
        for bad in (
                {"mentor_enabled": "sim"},
                {"mentor_max_messages_per_day": -1},
                {"mentor_max_tokens_per_day": True},
                {"mentor_timeout_seconds": 0},
                {"mentor_model_ref": "quebrado"},
                {"mentor_model_ref": "opencode-go/deepseek-v4.1-flash"}):
            self.write(**bad)
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                auto.load_config(self.state)
        self.write(
            mentor_model_ref="opencode-go/deepseek-v4.1-flash#high",
            mentor_paid_criterion="qualidade",
            mentor_paid_justification="mentoria pontual D-014")
        config = auto.load_config(self.state)
        self.assertEqual(config["mentor_model_ref"],
                         "opencode-go/deepseek-v4.1-flash#high")


if __name__ == "__main__":
    unittest.main()
