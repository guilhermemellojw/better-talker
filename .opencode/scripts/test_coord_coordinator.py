#!/usr/bin/env python3
"""Testes host-only da Fase 3: resultado em arquivo + coordenador."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_coordinator as coord  # noqa: E402
import coord_dispatcher as disp  # noqa: E402

BACKLOG = """# BACKLOG

| # | Item | Tipo | Prio | Estado |
|---|---|---|---|---|
| 1 | BL-098 leitura (#98) | correção | P1 | pronto |
| 2 | BL-115 feedback (#115) | UX | P2 | bloqueado (#109) |

### BL-098 — Leitura bíblica no assistente global (PR #98)

- **Tipo/prioridade:** correção · P1
- **Valor:** leitura caía no chat genérico.
- **Dependências:** nenhuma.
- **Paths prováveis:** `src/Leitura.kt`, `ui/parcial.kt` e testes.
- **Critério de aceite:** leitura determinística sem provider.
- **Estado/próxima ação:** `pronto` — diagnóstico.
- **Decisão de Guilherme:** só o merge.

### BL-115 — Feedback do ensaio (PR #115)

- **Tipo/prioridade:** UX · P2
- **Dependências:** baseline do BL-109.
- **Paths prováveis:** `src/Leitura.kt`.
- **Critério de aceite:** blocos acionáveis.
- **Estado/próxima ação:** `bloqueado` — aguardando BL-109.
- **Decisão de Guilherme:** só o merge.
"""


class CoordinatorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(self.worktree, "docs", "operations"))
        os.makedirs(os.path.join(self.worktree, "src"))
        with open(os.path.join(self.worktree, disp.KERNEL_REL), "w") as fh:
            fh.write("# Kernel\n")
        with open(os.path.join(self.worktree, "src", "Leitura.kt"),
                  "w") as fh:
            fh.write("class Leitura\n")
        self.backlog = os.path.join(
            self.worktree, "docs", "operations", "BACKLOG.md")
        with open(self.backlog, "w", encoding="utf-8") as fh:
            fh.write(BACKLOG)
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        self.state_dir = os.path.join(self.tmp.name, "dispatcher")
        os.makedirs(self.state_dir)
        self.state = os.path.join(self.state_dir, "state.json")
        self.results = os.path.join(self.tmp.name, "results")

    def record(self, mission_id, *, stage, agent="A", state="COMPLETED",
               text=None, step=1, author=None):
        coordinator = {"cycle_id": "BL-098-ciclo-1", "item_id": "BL-098",
                       "stage": stage, "step": step}
        if author:
            coordinator["author_agent"] = author
        record = {
            "mission_id": mission_id, "agent": agent,
            "worktree": self.worktree, "task_type": f"{stage}-produto",
            "state": state, "attempt": 1, "paths": ["src/Leitura.kt"],
            "coordinator": coordinator,
            "result": {"message_id": "msg_1",
                       "text": text or f"RESULTADO {mission_id}\nok"},
            "model": {"ref": "opencode/hy4-flash-free"},
            "session_id": "ses_1",
        }
        current = disp.load_state(self.state) \
            if os.path.exists(self.state) else {
                "missions": {}, "evaluations": [], "model_limits": {}}
        current["missions"][mission_id] = record
        disp._write_state(self.state, current)
        return record

    def propose(self, **kw):
        return coord.propose_next(
            backlog_path=self.backlog, state_path=self.state,
            queue_dir=self.queue, **kw)

    # --- peça 1: arquivo de resultado ---

    def test_result_file_written_atomically_0600(self):
        record = self.record("MISS-BL098-DIAGNOSTICO-001",
                             stage="diagnostico")
        path = disp.write_result_file(
            self.state, record, record["result"])
        self.assertEqual(
            path, os.path.join(self.results,
                               "MISS-BL098-DIAGNOSTICO-001.md"))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("RESULTADO MISS-BL098-DIAGNOSTICO-001", content)
        self.assertIn("agente: A", content)
        self.assertTrue(record["result_sha256"])

    def test_export_results_backfill_skips_unknown(self):
        self.record("MISS-BL098-DIAGNOSTICO-001", stage="diagnostico")
        unknown = self.record("MISS-BL098-REVISAO-001", stage="revisao",
                              state="UNKNOWN")
        unknown["result"] = None
        state = disp.load_state(self.state)
        state["missions"][unknown["mission_id"]] = unknown
        disp._write_state(self.state, state)
        outcome = disp.export_results(self.state)
        self.assertEqual(len(outcome["written"]), 1)
        self.assertIn("MISS-BL098-REVISAO-001", outcome["skipped"])
        self.assertFalse(os.path.exists(os.path.join(
            self.results, "MISS-BL098-REVISAO-001.md")))

    def test_no_result_no_file(self):
        record = self.record("MISS-X-001", stage="diagnostico")
        self.assertIsNone(
            disp.write_result_file(self.state, record, None))

    # --- receita ---

    def test_new_cycle_increments_cycle_suffix(self):
        self.record("MISS-BL098-DIAGNOSTICO-001", stage="diagnostico")
        proposal = self.propose()
        self.assertEqual(proposal["action"], "propose")
        self.assertEqual(proposal["cycle_id"], "BL-098-ciclo-2")

    def test_first_mission_is_diagnosis_compile_without_edit(self):
        proposal = self.propose()
        self.assertEqual(proposal["action"], "propose")
        self.assertEqual(proposal["stage"], "diagnostico")
        mission = proposal["mission"]
        # diagnóstico pode compilar (bash/shell gradlew), mas não editar
        self.assertEqual(mission["permission_profile"], "declared")
        writes = [rule for rule in (mission.get("permissions") or [])
                  if rule.get("effect") == "allow"
                  and rule.get("action") in ("edit", "write")]
        self.assertEqual(writes, [])
        build_rules = [
            rule for rule in (mission.get("permissions") or [])
            if rule.get("action") in ("bash", "shell")]
        self.assertEqual(len(build_rules), 8)
        resources = [str(rule.get("resource")) for rule in build_rules]
        for resource in resources:
            self.assertIn("coord_build_gate.py", resource)
            self.assertIn(mission["worktree"], resource)
            self.assertNotIn("*", resource)
        for profile in ("test", "apk", "apk-test"):
            self.assertTrue(
                any(f"--profile {profile}" in r for r in resources),
                f"perfil {profile} ausente: {resources}")
        self.assertEqual(mission["paths"], ["src/Leitura.kt"])
        self.assertFalse(proposal["enqueued"])
        self.assertEqual(os.listdir(self.queue), [])

    def test_diagnosis_confirmed_proposes_implementation_other_agent(self):
        record = self.record(
            "MISS-BL098-DIAGNOSTICO-001", stage="diagnostico", agent="A",
            text="RESULTADO MISS-BL098-DIAGNOSTICO-001\n"
                 "Defeito confirmado. Leitura.kt linhas 10-12.")
        disp.write_result_file(self.state, record, record["result"])
        state = disp.load_state(self.state)
        state["missions"][record["mission_id"]] = record
        disp._write_state(self.state, state)
        proposal = self.propose(
            source_mission_id="MISS-BL098-DIAGNOSTICO-001")
        self.assertEqual(proposal["stage"], "implementacao")
        self.assertNotEqual(proposal["agent"], "A")
        mission = proposal["mission"]
        self.assertEqual(mission["permission_profile"], "declared")
        self.assertEqual(mission["permissions"][0],
                         {"action": "*", "resource": "*",
                          "effect": "deny"})
        self.assertIn("Defeito confirmado", mission["instructions"])
        self.assertIn("sem commit", mission["instructions"])

    def test_diagnosis_verdict_before_result_marker_counts(self):
        # Regressão BL-101 (28/12/2026): o agente pôs o veredito antes
        # do marcador RESULTADO e o coordenador o cortava, escalando
        # um diagnóstico válido como "ambíguo".
        record = self.record(
            "MISS-BL098-DIAGNOSTICO-001", stage="diagnostico", agent="A",
            text="Defeito confirmado com base no item.\n\n"
                 "Detalhe: o defeito não se reproduz nesta branch.\n\n"
                 "RESULTADO MISS-BL098-DIAGNOSTICO-001\n"
                 "Resumo sem repetir o veredito.")
        disp.write_result_file(self.state, record, record["result"])
        state = disp.load_state(self.state)
        state["missions"][record["mission_id"]] = record
        disp._write_state(self.state, state)
        proposal = self.propose(
            source_mission_id="MISS-BL098-DIAGNOSTICO-001")
        self.assertEqual(proposal["stage"], "implementacao")

    def test_diagnosis_instruction_demands_verdict_first_line(self):
        proposal = self.propose()
        instructions = proposal["mission"]["instructions"]
        self.assertIn(
            "RESULTADO MISS-BL098-DIAGNOSTICO-001 — Defeito confirmado",
            instructions)
        self.assertIn("já na primeira linha da resposta", instructions)

    def test_diagnosis_not_confirmed_escalates(self):
        self.record("MISS-BL098-DIAGNOSTICO-001", stage="diagnostico",
                    text="RESULTADO x\nDefeito não confirmado.")
        proposal = self.propose(
            source_mission_id="MISS-BL098-DIAGNOSTICO-001")
        self.assertEqual(proposal["action"], "escalate")
        self.assertIsNone(proposal["mission"])

    def test_implementation_proposes_review_author_ne_reviewer(self):
        self.record("MISS-BL098-IMPLEMENTACAO-001",
                    stage="implementacao", agent="B", step=2, author="B")
        proposal = self.propose(
            source_mission_id="MISS-BL098-IMPLEMENTACAO-001")
        self.assertEqual(proposal["stage"], "revisao")
        self.assertNotEqual(proposal["agent"], "B")
        self.assertEqual(
            proposal["mission"]["coordinator"]["author_agent"], "B")
        instructions = proposal["mission"]["instructions"]
        self.assertIn("já na primeira linha da resposta", instructions)
        self.assertIn(
            "RESULTADO MISS-BL098-REVISAO-001 — Veredito: REPROVADO",
            instructions)
        self.assertIn("nunca só no fim", instructions)

    def test_review_approved_escalates_ready_for_pr_no_merge(self):
        self.record("MISS-BL098-REVISAO-001", stage="revisao",
                    agent="C", step=3, author="B",
                    text="RESULTADO x\nVeredito: APROVADO")
        proposal = self.propose(
            source_mission_id="MISS-BL098-REVISAO-001")
        self.assertEqual(proposal["action"], "pronto_para_pr")
        self.assertIsNone(proposal["mission"])

    def test_review_rejected_proposes_correction_by_author(self):
        self.record("MISS-BL098-REVISAO-001", stage="revisao",
                    agent="C", step=3, author="B",
                    text="RESULTADO x\nVeredito: REPROVADO\nlinha 10")
        proposal = self.propose(
            source_mission_id="MISS-BL098-REVISAO-001")
        self.assertEqual(proposal["stage"], "correcao")
        self.assertEqual(proposal["agent"], "B")

    def test_verdict_on_first_line_survives_truncated_review(self):
        # Lição BL-098 (27/12/2026): revisão cortada no meio perdeu o
        # veredito que só viria no fim; na primeira linha, ele fica.
        text = ("RESULTADO MISS-BL098-REVISAO-002 — "
                "Veredito: REPROVADO\n| Critério | Evidência |\n"
                "| Negação | cortado no meio")
        self.assertEqual(coord.verdict_of(text), "reprovado")

    def test_review_without_verdict_escalates(self):
        self.record("MISS-BL098-REVISAO-001", stage="revisao",
                    agent="C", step=3, author="B",
                    text="RESULTADO x\nparece bom")
        proposal = self.propose(
            source_mission_id="MISS-BL098-REVISAO-001")
        self.assertEqual(proposal["action"], "escalate")

    def test_unknown_source_escalates_never_resends(self):
        self.record("MISS-BL098-DIAGNOSTICO-001", stage="diagnostico",
                    state="UNKNOWN")
        proposal = self.propose(
            source_mission_id="MISS-BL098-DIAGNOSTICO-001")
        self.assertEqual(proposal["action"], "escalate")
        self.assertIn("UNKNOWN", proposal["reason"])

    def test_blocked_item_escalates(self):
        proposal = self.propose(item_id="BL-115",
                                worktree=self.worktree)
        self.assertEqual(proposal["action"], "escalate")
        self.assertIn("bloqueado", proposal["reason"])

    def test_cycle_cap_escalates(self):
        # Default calibrado no ciclo BL-098: 10 missões/ciclo.
        self.assertEqual(coord.DEFAULT_MAX_MISSIONS_PER_CYCLE, 10)
        for number in range(1, 11):
            self.record(f"MISS-BL098-DIAGNOSTICO-{number:03d}",
                        stage="diagnostico", step=number,
                        text="RESULTADO x\nDefeito confirmado.")
        proposal = self.propose(
            source_mission_id="MISS-BL098-DIAGNOSTICO-010")
        self.assertEqual(proposal["action"], "escalate")
        self.assertIn("teto do ciclo", proposal["reason"])
        self.assertIn("10/10", proposal["reason"])

    # --- aprovação / kill switch / orçamento ---

    def enable_phase2(self):
        with open(os.path.join(self.state_dir, "auto.json"), "w") as fh:
            json.dump({"enabled": True, "max_missions_per_day": 6,
                       "max_tokens_per_day": 500000,
                       "max_paid_cost_per_day": 0}, fh)

    def test_approve_enqueues_once(self):
        self.enable_phase2()
        proposal = self.propose()
        path = coord.write_proposal(self.state, proposal)
        outcome = coord.approve_proposal(
            path, queue_dir=self.queue, state_path=self.state)
        self.assertTrue(outcome["enqueued"])
        self.assertEqual(len(os.listdir(self.queue)), 1)
        with self.assertRaises(disp.DispatchError):
            coord.approve_proposal(
                path, queue_dir=self.queue, state_path=self.state)

    def test_enqueue_blocked_by_paused_kill_switch(self):
        self.enable_phase2()
        with open(os.path.join(self.state_dir, "PAUSED"), "w") as fh:
            fh.write("")
        proposal = self.propose()
        with self.assertRaises(disp.DispatchError) as ctx:
            coord.enqueue_mission(proposal["mission"],
                                  queue_dir=self.queue,
                                  state_path=self.state)
        self.assertIn("PAUSED", str(ctx.exception))
        self.assertEqual(os.listdir(self.queue), [])

    def test_enqueue_blocked_when_phase2_disabled(self):
        proposal = self.propose()
        with self.assertRaises(disp.DispatchError) as ctx:
            coord.enqueue_mission(proposal["mission"],
                                  queue_dir=self.queue,
                                  state_path=self.state)
        self.assertIn("desligada", str(ctx.exception))

    def test_auto_enqueue_off_by_default(self):
        config = coord.load_config(self.state)
        self.assertFalse(config["auto_enqueue"])
        self.assertFalse(config["config_present"])

    # --- controle manual de modelos: padrão global (Nível 2) ---

    def write_auto_config(self, **extra):
        with open(os.path.join(self.state_dir, "auto.json"), "w") as fh:
            json.dump({"enabled": True, **extra}, fh)

    def test_default_model_ref_applied_by_build_mission(self):
        self.write_auto_config(
            default_model_ref="opencode/hy4-flash-free")
        proposal = self.propose()
        self.assertEqual(proposal["action"], "propose")
        mission = proposal["mission"]
        self.assertEqual(mission["model_ref"], "opencode/hy4-flash-free")
        self.assertEqual(mission["coordinator"]["default_model_ref"],
                         "opencode/hy4-flash-free")

    def test_without_default_model_mission_uses_automatic_rotation(self):
        proposal = self.propose()
        self.assertNotIn("model_ref", proposal["mission"])

    def test_paid_default_model_ref_is_rejected_at_config(self):
        self.write_auto_config(
            default_model_ref="opencode-go/deepseek-v4.1-flash")
        with self.assertRaises(disp.DispatchError):
            self.propose()

    # --- AUTO-10: política de perguntas ----------------------------------

    def test_question_policy_forbid_removes_allow_and_appends_deny(self):
        declared = coord._declared_permissions(
            self.worktree, ["src/Leitura.kt"], question_policy="forbid")
        self.assertFalse(any(rule["action"] == "question"
                             and rule["effect"] == "allow"
                             for rule in declared))
        self.assertEqual(declared[-1], {
            "action": "question", "resource": "*", "effect": "deny"})
        diagnosis = coord._diagnosis_permissions(
            self.worktree, ["src/Leitura.kt"], question_policy="forbid")
        self.assertFalse(any(rule["action"] == "question"
                             and rule["effect"] == "allow"
                             for rule in diagnosis))
        self.assertEqual(diagnosis[-1], {
            "action": "question", "resource": "*", "effect": "deny"})
        default = coord._declared_permissions(
            self.worktree, ["src/Leitura.kt"])
        self.assertTrue(any(rule["action"] == "question"
                            and rule["effect"] == "allow"
                            for rule in default))

    def test_build_mission_forbid_question_policy(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        mission = coord.build_mission(
            item=item, stage="diagnostico", agent="A",
            worktree=self.worktree, paths=["src/Leitura.kt"],
            source=None, result_text=None, cycle_id="BL-098-ciclo-1",
            step=1, state={"missions": {}}, queue_dir=self.queue,
            question_policy="forbid")
        self.assertEqual(mission["question_policy"], "forbid")
        self.assertIn("question_policy=forbid", mission["instructions"])
        self.assertIn("não use a ferramenta question",
                      mission["instructions"])
        permissions = mission["permissions"]
        self.assertFalse(any(rule["action"] == "question"
                             and rule["effect"] == "allow"
                             for rule in permissions))
        self.assertEqual(permissions[-1], {
            "action": "question", "resource": "*", "effect": "deny"})
        validated = disp.validate_mission(mission)
        self.assertEqual(validated["question_policy"], "forbid")


    def test_build_mission_question_auto_answer_default_and_bounded(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        default = coord.build_mission(
            item=item, stage="diagnostico", agent="A",
            worktree=self.worktree, paths=["src/Leitura.kt"],
            source=None, result_text=None, cycle_id="BL-098-ciclo-1",
            step=1, state={"missions": {}}, queue_dir=self.queue)
        self.assertEqual(default["question_policy"], "forbid")
        self.assertIn("question_policy=forbid", default["instructions"])
        self.assertEqual(default["question_auto_answer"], "off")
        self.assertEqual(disp.validate_mission(default)
                         ["question_auto_answer"], "off")
        bounded = coord.build_mission(
            item=item, stage="implementacao", agent="B",
            worktree=self.worktree, paths=["src/Leitura.kt"],
            source=None, result_text=None, cycle_id="BL-098-ciclo-1",
            step=2, state={"missions": {}}, queue_dir=self.queue,
            question_policy="allow", question_auto_answer="bounded")
        self.assertEqual(bounded["question_policy"], "allow")
        self.assertEqual(bounded["question_auto_answer"], "bounded")
        self.assertEqual(disp.validate_mission(bounded)
                         ["question_auto_answer"], "bounded")
        with self.assertRaises(disp.DispatchError):
            coord.build_mission(
                item=item, stage="diagnostico", agent="A",
                worktree=self.worktree, paths=["src/Leitura.kt"],
                source=None, result_text=None, cycle_id="BL-098-ciclo-1",
                step=1, state={"missions": {}}, queue_dir=self.queue,
                question_policy="forbid", question_auto_answer="bounded")
        with self.assertRaises(disp.DispatchError):
            coord.build_mission(
                item=item, stage="diagnostico", agent="A",
                worktree=self.worktree, paths=["src/Leitura.kt"],
                source=None, result_text=None, cycle_id="BL-098-ciclo-1",
                step=1, state={"missions": {}}, queue_dir=self.queue,
                question_auto_answer="talvez")

    def test_propose_next_defaults_question_policy_forbid_and_allow_opt_in(self):
        proposal = self.propose()
        self.assertEqual(proposal["action"], "propose", proposal)
        mission = proposal["mission"]
        self.assertEqual(mission["question_policy"], "forbid")
        self.assertIn("question_policy=forbid", mission["instructions"])
        self.assertFalse(any(rule["action"] == "question"
                             and rule["effect"] == "allow"
                             for rule in mission["permissions"]))
        self.assertEqual(disp.validate_mission(mission)["question_policy"],
                         "forbid")
        allowed = self.propose(question_policy="allow")
        self.assertEqual(allowed["action"], "propose", allowed)
        self.assertEqual(allowed["mission"]["question_policy"], "allow")
        self.assertTrue(any(rule["action"] == "question"
                            and rule["effect"] == "allow"
                            for rule in allowed["mission"]["permissions"]))
        bounded = self.propose(question_auto_answer="bounded")
        self.assertEqual(bounded["action"], "propose", bounded)
        self.assertEqual(bounded["mission"]["question_policy"], "allow")
        self.assertEqual(bounded["mission"]["question_auto_answer"],
                         "bounded")
        with self.assertRaises(disp.DispatchError):
            self.propose(question_policy="forbid",
                         question_auto_answer="bounded")

    def test_guided_mission_uses_device_gate_questions_and_no_edit(self):
        adir = os.path.join(self.worktree, "android", "app", "src",
                            "androidTest", "java", "com", "example")
        os.makedirs(adir, exist_ok=True)
        with open(os.path.join(adir, "FooTest.kt"), "w",
                  encoding="utf-8") as fh:
            fh.write("class FooTest\n")
        proposal = self.propose(guided=True)
        self.assertEqual(proposal["action"], "propose", proposal)
        self.assertEqual(proposal["stage"], "teste_guiado")
        mission = proposal["mission"]
        self.assertEqual(mission["interaction_mode"], "guided")
        self.assertEqual(mission["question_policy"], "allow")
        self.assertEqual(mission["question_auto_answer"], "off")
        self.assertEqual(mission["task_type"], "teste-guiado")
        self.assertIn("MISSÃO GUIADA", mission["instructions"])
        self.assertIn("question", mission["instructions"])
        perms = mission["permissions"]
        self.assertEqual(perms[0], {"action": "*", "resource": "*",
                                    "effect": "deny"})
        self.assertTrue(any(r["action"] == "question"
                            and r["effect"] == "allow" for r in perms))
        self.assertFalse(any(r["action"] in ("edit", "write")
                             and r["effect"] == "allow" for r in perms))
        resources = [r["resource"] for r in perms
                     if r["action"] in ("bash", "shell")]
        self.assertTrue(any("coord_device_gate.py" in r
                            and "--profile device-install" in r
                            for r in resources))
        self.assertTrue(any("coord_device_gate.py" in r
                            and "--profile device-observe" in r
                            for r in resources))
        self.assertTrue(any("coord_device_gate.py" in r
                            and "--class com.example.FooTest" in r
                            for r in resources))
        self.assertTrue(any("coord_build_gate.py" in r
                            and "--profile apk" in r for r in resources))
        for resource in resources:
            self.assertNotIn("*", resource)
        validated = disp.validate_mission(dict(mission))
        self.assertEqual(validated["interaction_mode"], "guided")
        self.assertEqual(validated["question_policy"], "allow")
        with self.assertRaises(disp.DispatchError):
            self.propose(guided=True, question_policy="forbid")
        with self.assertRaises(disp.DispatchError):
            self.propose(guided=True, question_auto_answer="bounded")

    def test_guided_proposal_approval_keeps_interaction_mode(self):
        self.enable_phase2()
        proposal = self.propose(guided=True)
        self.assertEqual(proposal["action"], "propose", proposal)
        path = coord.write_proposal(self.state, proposal)
        outcome = coord.approve_proposal(
            path, queue_dir=self.queue, state_path=self.state)
        self.assertTrue(outcome["enqueued"], outcome)
        with open(outcome["queue_file"], encoding="utf-8") as fh:
            queued = json.load(fh)
        self.assertEqual(queued["interaction_mode"], "guided")
        self.assertEqual(queued["question_policy"], "allow")
        self.assertEqual(queued["question_auto_answer"], "off")

    # --- Item 3: perfis de execução + sem BUILD para docs/review ------------

    def test_execution_profile_docs_is_read_only_without_build(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        mission = coord.build_mission(
            item=item, stage="diagnostico", agent="A",
            worktree=self.worktree,
            paths=["docs/operations/GUIA.md"],
            source=None, result_text=None, cycle_id="BL-098-ciclo-1",
            step=1, state={"missions": {}}, queue_dir=self.queue)
        self.assertEqual(mission["execution_profile"], "docs")
        self.assertEqual(mission["permission_profile"], "read_only")
        self.assertNotIn("permissions", mission)
        self.assertIn("sem BUILD", mission["instructions"])
        self.assertNotIn("coord_build_gate.py", mission["instructions"])
        validated = disp.validate_mission(mission)
        self.assertEqual(validated["execution_profile"], "docs")
        self.assertEqual(validated["permission_profile"], "read_only")
        self.assertEqual(validated["risk"], "low")

    def test_execution_profile_code_keeps_declared_and_build_gate(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        mission = coord.build_mission(
            item=item, stage="diagnostico", agent="A",
            worktree=self.worktree, paths=["src/Leitura.kt"],
            source=None, result_text=None, cycle_id="BL-098-ciclo-1",
            step=1, state={"missions": {}}, queue_dir=self.queue)
        self.assertEqual(mission["execution_profile"], "code")
        self.assertEqual(mission["permission_profile"], "declared")
        build_rules = [
            rule for rule in mission["permissions"]
            if rule.get("action") in ("bash", "shell")]
        self.assertEqual(len(build_rules), 8)
        for rule in build_rules:
            self.assertIn("coord_build_gate.py", rule["resource"])
            self.assertNotIn("*", rule["resource"])
        self.assertEqual(
            disp.validate_mission(mission)["execution_profile"], "code")

    def test_android_paths_require_test_apk_commands_and_non_android_do_not(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        android = coord.build_mission(
            item=item, stage="implementacao", agent="B",
            worktree=self.worktree,
            paths=["android/app/src/main/java/Foo.kt"],
            source=None, result_text="diagnóstico",
            cycle_id="BL-098-ciclo-1", step=2,
            state={"missions": {}}, queue_dir=self.queue)
        self.assertIn("Validação Android obrigatória",
                      android["instructions"])
        for profile in ("test", "apk", "apk-test"):
            self.assertIn(f"--profile {profile}", android["instructions"])
        resources = [r["resource"] for r in android["permissions"]
                     if r["action"] in ("bash", "shell")]
        self.assertEqual(len(resources), 8)
        self.assertTrue(any("--profile test" in r for r in resources))
        self.assertTrue(any("--profile apk" in r for r in resources))
        self.assertTrue(any("--profile apk-test" in r for r in resources))
        non_android = coord.build_mission(
            item=item, stage="implementacao", agent="B",
            worktree=self.worktree, paths=["src/Leitura.kt"],
            source=None, result_text="diagnóstico",
            cycle_id="BL-098-ciclo-1", step=2,
            state={"missions": {}}, queue_dir=self.queue)
        self.assertNotIn("Validação Android obrigatória",
                         non_android["instructions"])
        diagnostic = coord.build_mission(
            item=item, stage="diagnostico", agent="A",
            worktree=self.worktree,
            paths=["android/app/src/main/java/Foo.kt"],
            source=None, result_text=None, cycle_id="BL-098-ciclo-1",
            step=1, state={"missions": {}}, queue_dir=self.queue)
        self.assertIn("Diagnóstico com compilação", diagnostic["instructions"])
        self.assertIn("coord_build_gate.py", diagnostic["instructions"])

    def test_execution_profile_review_is_read_only_without_build(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        mission = coord.build_mission(
            item=item, stage="revisao", agent="B",
            worktree=self.worktree, paths=["src/Leitura.kt"],
            source=None, result_text=None, cycle_id="BL-098-ciclo-1",
            step=3, state={"missions": {}}, queue_dir=self.queue)
        self.assertEqual(mission["execution_profile"], "review")
        self.assertEqual(mission["permission_profile"], "read_only")
        self.assertNotIn("permissions", mission)
        self.assertIn("sem BUILD", mission["instructions"])
        self.assertNotIn("coord_build_gate.py", mission["instructions"])
        self.assertEqual(
            disp.validate_mission(mission)["execution_profile"], "review")

    def test_execution_profile_docs_implementation_stays_read_only(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        mission = coord.build_mission(
            item=item, stage="implementacao", agent="B",
            worktree=self.worktree,
            paths=["docs/operations/GUIA.md"],
            source=None, result_text="diagnóstico",
            cycle_id="BL-098-ciclo-1", step=2,
            state={"missions": {}}, queue_dir=self.queue)
        self.assertEqual(mission["execution_profile"], "docs")
        self.assertEqual(mission["permission_profile"], "read_only")
        self.assertNotIn("permissions", mission)
        self.assertIn("sem BUILD", mission["instructions"])
        writes = [rule for rule in (mission.get("permissions") or [])
                  if rule.get("action") in ("edit", "write")
                  and rule.get("effect") == "allow"]
        self.assertEqual(writes, [])

    def test_execution_profile_invalid_and_docs_path_rejected(self):
        item = coord.find_item(coord.load_backlog(self.backlog), "BL-098")
        for bad in ("read_only", "talvez", "", 1):
            with self.assertRaises(disp.DispatchError, msg=repr(bad)):
                coord.build_mission(
                    item=item, stage="diagnostico", agent="A",
                    worktree=self.worktree, paths=["src/Leitura.kt"],
                    source=None, result_text=None,
                    cycle_id="BL-098-ciclo-1", step=1,
                    state={"missions": {}}, queue_dir=self.queue,
                    execution_profile=bad)
        with self.assertRaises(disp.DispatchError):
            coord.build_mission(
                item=item, stage="diagnostico", agent="A",
                worktree=self.worktree, paths=["src/Leitura.kt"],
                source=None, result_text=None,
                cycle_id="BL-098-ciclo-1", step=1,
                state={"missions": {}}, queue_dir=self.queue,
                execution_profile="docs")

    def test_propose_next_derives_docs_profile_from_docs_item(self):
        os.makedirs(os.path.join(self.worktree, "docs", "operations"),
                    exist_ok=True)
        guia = os.path.join(self.worktree, "docs", "operations", "GUIA.md")
        with open(guia, "w", encoding="utf-8") as fh:
            fh.write("# guia\n")
        docs_backlog = os.path.join(
            self.worktree, "docs", "operations", "BACKLOG_DOCS.md")
        with open(docs_backlog, "w", encoding="utf-8") as fh:
            fh.write("""# BACKLOG

### BL-777 — Guia de operação

- **Tipo/prioridade:** docs · P2
- **Paths prováveis:** `docs/operations/GUIA.md`
- **Critério de aceite:** guia atualizado.
- **Estado/próxima ação:** `pronto` — diagnóstico.
- **Decisão de Guilherme:** só o merge.
""")
        proposal = coord.propose_next(
            backlog_path=docs_backlog, state_path=self.state,
            queue_dir=self.queue, worktree=self.worktree)
        self.assertEqual(proposal["action"], "propose", proposal)
        mission = proposal["mission"]
        self.assertEqual(mission["execution_profile"], "docs")
        self.assertEqual(mission["permission_profile"], "read_only")
        self.assertIn("sem BUILD", mission["instructions"])
        self.assertNotIn("coord_build_gate.py", mission["instructions"])

    def test_approve_proposal_queue_locked_writes_same_queue_format(self):
        self.enable_phase2()
        proposal = self.propose()
        path = coord.write_proposal(self.state, proposal)
        with coord._queue_lock(self.queue):
            outcome = coord.approve_proposal(
                path, queue_dir=self.queue, state_path=self.state,
                queue_locked=True)
        self.assertTrue(outcome["enqueued"])
        self.assertEqual(os.path.basename(outcome["queue_file"]),
                         "001.json")
        queue_file = os.path.join(self.queue, "001.json")
        self.assertEqual(stat.S_IMODE(os.stat(queue_file).st_mode), 0o600)
        with open(queue_file, encoding="utf-8") as fh:
            queued = json.load(fh)
        self.assertEqual(queued["mission_id"],
                         proposal["mission"]["mission_id"])
        self.assertEqual(queued["execution_profile"], "code")


class BacklogBoundaryTest(unittest.TestCase):
    def test_last_item_decision_stops_before_next_section(self):
        items = coord.parse_backlog(
            "# BACKLOG\n\n"
            "### BL-001 — Item final\n\n"
            "- **Decisão de Guilherme:** só o merge.\n\n"
            "---\n\n"
            "## Decisões aguardando Guilherme\n\n"
            "- **Decisão de Guilherme:** pendente.\n")
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["decision"].startswith("só o merge."),
                        items[0]["decision"])
        self.assertNotIn("pendente", items[0]["decision"])


class ExplainStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(self.worktree, "docs", "operations"))
        os.makedirs(os.path.join(self.worktree, "src"))
        with open(os.path.join(self.worktree, disp.KERNEL_REL), "w") as fh:
            fh.write("# Kernel\n")
        with open(os.path.join(self.worktree, "src", "Leitura.kt"),
                  "w") as fh:
            fh.write("class Leitura\n")
        self.backlog = os.path.join(
            self.worktree, "docs", "operations", "BACKLOG.md")
        with open(self.backlog, "w", encoding="utf-8") as fh:
            fh.write(BACKLOG)
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        self.state_dir = os.path.join(self.tmp.name, "dispatcher")
        os.makedirs(self.state_dir)
        self.state = os.path.join(self.state_dir, "state.json")
        self.results = os.path.join(self.tmp.name, "results")

    def enable_phase2(self):
        with open(os.path.join(self.state_dir, "auto.json"), "w") as fh:
            json.dump({"enabled": True, "max_missions_per_day": 6,
                       "max_tokens_per_day": 500000,
                       "max_paid_cost_per_day": 0}, fh)

    def propose(self, **kw):
        return coord.propose_next(
            backlog_path=self.backlog, state_path=self.state,
            queue_dir=self.queue, **kw)

    def record(self, mission_id, *, stage, agent="A", state="COMPLETED",
               text=None, step=1, author=None):
        coordinator = {"cycle_id": "BL-098-ciclo-1", "item_id": "BL-098",
                       "stage": stage, "step": step}
        if author:
            coordinator["author_agent"] = author
        record = {
            "mission_id": mission_id, "agent": agent,
            "worktree": self.worktree, "task_type": f"{stage}-produto",
            "state": state, "attempt": 1, "paths": ["src/Leitura.kt"],
            "coordinator": coordinator,
            "result": {"message_id": "msg_1",
                       "text": text or f"RESULTADO {mission_id}\nok"},
            "model": {"ref": "opencode/hy4-flash-free"},
            "session_id": "ses_1",
        }
        current = disp.load_state(self.state) \
            if os.path.exists(self.state) else {
                "missions": {}, "evaluations": [], "model_limits": {}}
        current["missions"][mission_id] = record
        disp._write_state(self.state, current)
        return record

    def test_explain_state_is_read_only_and_explains_pending_proposals(self):
        proposal = self.propose()
        self.assertEqual(proposal["action"], "propose", proposal)
        proposal_file = coord.write_proposal(self.state, proposal)
        ready_file = os.path.join(self.tmp.name, "proposals",
                                  "pronto-para-pr-BL-098.json")
        with open(ready_file, "w", encoding="utf-8") as fh:
            json.dump({"action": "pronto_para_pr", "item_id": "BL-098",
                       "cycle_id": "BL-098-ciclo-1",
                       "reason": "revisão aprovada"}, fh)
        state_before = open(self.state, "rb").read() if \
            os.path.exists(self.state) else b""
        entries_before = sorted(os.path.relpath(os.path.join(dp, fn),
                                                 self.tmp.name)
                                for dp, _dn, fns in os.walk(self.tmp.name)
                                for fn in fns)
        out = coord.explain_state(self.state, backlog_path=self.backlog)
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "coordinator_explain_state")
        self.assertTrue(out["read_only"])
        self.assertFalse(out["autonomy"])
        self.assertFalse(out["config"]["auto_enqueue"])
        self.assertEqual(out["counts"]["pending_proposals"], 1)
        self.assertEqual(out["counts"]["ready_for_pr"], 1)
        pending = [item for item in out["proposals"]
                   if item["status"] == "pending_approval"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["mission_id"],
                         proposal["mission"]["mission_id"])
        self.assertEqual(pending[0]["item_id"], "BL-098")
        self.assertIn("Proposta gerada pelo coordenador",
                      pending[0]["why"])
        self.assertIn("Aprovar", pending[0]["human_decision"])
        ready = [item for item in out["proposals"]
                 if item["status"] == "ready_for_pr"]
        self.assertEqual(len(ready), 1)
        self.assertIn("pronto_para_pr", ready[0]["why"])
        joined = " ".join(out["explanation"])
        self.assertIn("proposta aprovada", joined)
        self.assertIn("auto_enqueue desligado", joined)
        self.assertIn("Decisão humana", joined)
        # somente leitura: nenhum arquivo/dir novo e state.json intacto
        entries_after = sorted(os.path.relpath(os.path.join(dp, fn),
                                               self.tmp.name)
                               for dp, _dn, fns in os.walk(self.tmp.name)
                               for fn in fns)
        self.assertEqual(entries_after, entries_before)
        if os.path.exists(self.state):
            self.assertEqual(open(self.state, "rb").read(), state_before)
        self.assertEqual(os.path.basename(proposal_file),
                         pending[0]["file"])
        # caminho absoluto do host não vaza no payload
        blob = json.dumps(out, ensure_ascii=False)
        self.assertNotIn(self.tmp.name, blob)
        # depois de aprovada/enfileirada, explain_state mostra queued
        self.enable_phase2()
        coord.approve_proposal(proposal_file, queue_dir=self.queue,
                               state_path=self.state)
        out2 = coord.explain_state(self.state, backlog_path=self.backlog)
        queued = [item for item in out2["proposals"]
                  if item["mission_id"] ==
                  proposal["mission"]["mission_id"]]
        self.assertEqual(queued[0]["status"], "queued")
        self.assertEqual(out2["counts"]["pending_proposals"], 0)
        self.assertEqual(out2["counts"]["queued"], 1)
        self.assertEqual(out2["counts"]["queued_pending"], 1)
        self.assertIn("já está na fila", queued[0]["human_decision"])

    def test_explain_state_paused_active_cycles_and_no_dir_creation(self):
        self.enable_phase2()
        record = self.record("MISS-RUN-001", stage="diagnostico",
                             state="RUNNING")
        with open(os.path.join(self.state_dir, "PAUSED"), "w",
                  encoding="utf-8") as fh:
            fh.write("pausado\n")
        out = coord.explain_state(self.state, backlog_path=self.backlog)
        self.assertTrue(out["paused"])
        self.assertEqual(out["counts"]["active_missions"], 1)
        self.assertEqual(out["active_missions"][0]["mission_id"],
                         "MISS-RUN-001")
        self.assertIn("PAUSED presente", " ".join(out["explanation"]))
        self.assertEqual(len(out["cycles"]), 1)
        self.assertEqual(out["cycles"][0]["cycle_id"],
                         "BL-098-ciclo-1")
        self.assertIn("max_missions", out["cycles"][0])
        missing = os.path.join(self.tmp.name, "nao-existe", "dispatcher",
                               "state.json")
        empty = coord.explain_state(missing)
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["counts"]["missions"], 0)
        self.assertFalse(os.path.exists(os.path.dirname(missing)))


if __name__ == "__main__":
    unittest.main()
