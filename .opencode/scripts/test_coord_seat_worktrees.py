#!/usr/bin/env python3
"""AUTO-11 corte 1: worktree por assento, repo principal intocado."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_coordinator as coord  # noqa: E402
import coord_dispatcher as disp  # noqa: E402
import coord_seat_worktrees as seats  # noqa: E402
from test_coord_dispatcher import FakeClient  # noqa: E402

BACKLOG = """# BACKLOG

### BL-098 — Leitura bíblica no assistente global (PR #98)

- **Tipo/prioridade:** correção · P1
- **Dependências:** nenhuma.
- **Paths prováveis:** `src/Leitura.kt`.
- **Critério de aceite:** leitura determinística sem provider.
- **Estado/próxima ação:** `pronto` — diagnóstico.
- **Decisão de Guilherme:** só o merge.
"""


def git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=True)
    return out.stdout.strip()


def make_repo(root: Path) -> Path:
    repo = root / "repo-main"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "teste@example.invalid")
    git(repo, "config", "user.name", "Teste")
    (repo / "docs" / "operations").mkdir(parents=True)
    (repo / "docs" / "operations" / "AGENT_KERNEL.md").write_text(
        "# Kernel\n## 2. Gates duros\n", encoding="utf-8")
    (repo / "docs" / "operations" / "BACKLOG.md").write_text(
        BACKLOG, encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "Leitura.kt").write_text("class Leitura\n",
                                             encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "baseline")
    return repo


class SeatWorktreeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = make_repo(self.root)
        self.state = self.root / "state" / "dispatcher" / "state.json"
        self.state.parent.mkdir(parents=True)
        self.queue = self.root / "state" / "queue"
        self.queue.mkdir(parents=True)
        self.results = self.root / "state" / "results"
        self.results.mkdir(parents=True)

    def clean_repo_status(self) -> str:
        return git(self.repo, "status", "--porcelain=v1", "-uall")

    def test_ensure_creates_clean_worktree_and_preserves_main_repo(self):
        path = Path(seats.ensure_cycle_worktree(
            self.repo, self.state, "A", fetch=False))
        self.assertEqual(path, self.root / "state" / "worktrees" / "worker-1")
        self.assertTrue(path.is_dir())
        self.assertEqual(self.clean_repo_status(), "")
        self.assertEqual(git(path, "rev-parse", "HEAD"),
                         git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(git(path, "status", "--porcelain=v1", "-uall"), "")
        # trabalho do agente fica na worktree do assento
        (path / "src" / "Leitura.kt").write_text("class LeituraEditada\n")
        self.assertEqual(self.clean_repo_status(), "")
        self.assertNotEqual(
            (self.repo / "src" / "Leitura.kt").read_text(),
            (path / "src" / "Leitura.kt").read_text())
        # worktree suja nunca é descartada
        with self.assertRaises(seats.SeatWorktreeError):
            seats.ensure_cycle_worktree(self.repo, self.state, "A",
                                        fetch=False)
        self.assertEqual(
            (path / "src" / "Leitura.kt").read_text(),
            "class LeituraEditada\n")
        # limpa e recoloca no base novo antes do próximo ciclo
        git(path, "checkout", "--", "src/Leitura.kt")
        (self.repo / "src" / "Leitura.kt").write_text("class LeituraBase2\n")
        git(self.repo, "add", "src/Leitura.kt")
        git(self.repo, "commit", "-m", "base 2")
        path2 = Path(seats.ensure_cycle_worktree(
            self.repo, self.state, "A", fetch=False))
        self.assertEqual(path2, path)
        self.assertEqual(git(path2, "rev-parse", "HEAD"),
                         git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(git(path2, "status", "--porcelain=v1", "-uall"), "")
        # depois de um ciclo publicado (branch com commit, worktree limpa),
        # o próximo ciclo recoloca a worktree no base
        git(path2, "checkout", "-b", "feat/ciclo-anterior")
        (path2 / "src" / "Leitura.kt").write_text("class CicloAnterior\n")
        git(path2, "add", "src/Leitura.kt")
        git(path2, "commit", "-m", "ciclo anterior")
        self.assertEqual(git(path2, "status", "--porcelain=v1", "-uall"), "")
        path3 = Path(seats.ensure_cycle_worktree(
            self.repo, self.state, "A", fetch=False))
        self.assertEqual(path3, path2)
        self.assertEqual(git(path3, "rev-parse", "HEAD"),
                         git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(git(path3, "branch", "--show-current"), "")
        self.assertEqual(git(path3, "status", "--porcelain=v1", "-uall"), "")
        # assento B tem worktree própria
        path_b = Path(seats.ensure_cycle_worktree(
            self.repo, self.state, "B", fetch=False))
        self.assertEqual(path_b, self.root / "state" / "worktrees" / "worker-2")
        self.assertNotEqual(path_b, path)
        self.assertEqual(self.clean_repo_status(), "")

    def test_worktree_of_other_repository_is_rejected(self):
        other = self.root / "outro"
        other.mkdir()
        git(other, "init", "-b", "main")
        git(other, "config", "user.email", "teste@example.invalid")
        git(other, "config", "user.name", "Teste")
        (other / "x.txt").write_text("x")
        git(other, "add", ".")
        git(other, "commit", "-m", "x")
        target = seats.worktree_path(self.state, "A")
        target.parent.mkdir(parents=True, exist_ok=True)
        git(other, "worktree", "add", "--detach", str(target), "HEAD")
        with self.assertRaises(seats.SeatWorktreeError):
            seats.ensure_cycle_worktree(self.repo, self.state, "A",
                                        fetch=False)

    def test_coordinator_new_cycle_uses_seat_worktree_and_reuses_on_handoff(self):
        proposal = coord.propose_next(
            backlog_path=str(self.repo / "docs/operations/BACKLOG.md"),
            state_path=str(self.state), queue_dir=str(self.queue),
            worktree=str(self.repo), seat_worktrees=True)
        self.assertEqual(proposal["action"], "propose")
        mission = proposal["mission"]
        expected = str(seats.worktree_path(self.state, "A").resolve())
        self.assertEqual(mission["worktree"], expected)
        self.assertEqual(mission["agent"], "A")
        self.assertEqual(self.clean_repo_status(), "")
        # permissões e validação apontam para a worktree do assento
        self.assertTrue(any(expected in str(rule.get("resource", ""))
                            for rule in mission["permissions"]))
        disp.validate_mission(dict(mission))
        # diagnóstico concluído na worktree do assento
        mission_id = mission["mission_id"]
        result_file = self.results / f"{mission_id}.md"
        result_file.write_text(
            f"RESULTADO {mission_id} — Defeito confirmado.\n\n"
            "Arquivo src/Leitura.kt linha 1.\n", encoding="utf-8")
        record = {
            **mission, "state": "COMPLETED", "attempt": 1,
            "model": {"ref": "opencode/hy4-flash-free"},
            "session_id": "ses_1",
            "coordinator": {**mission["coordinator"], "step": 1,
                            "stage": "diagnostico"},
        }
        state = disp.load_state(str(self.state))
        state["missions"][mission_id] = record
        disp._write_state(str(self.state), state)
        nxt = coord.propose_next(
            backlog_path=str(self.repo / "docs/operations/BACKLOG.md"),
            state_path=str(self.state), queue_dir=str(self.queue),
            source_mission_id=mission_id, worktree=str(self.repo),
            seat_worktrees=True)
        self.assertEqual(nxt["action"], "propose")
        self.assertEqual(nxt["stage"], "implementacao")
        self.assertEqual(nxt["agent"], "B")
        # handoff continua na MESMA worktree do ciclo (mudanças visíveis)
        self.assertEqual(nxt["mission"]["worktree"], expected)
        self.assertEqual(self.clean_repo_status(), "")
        # revisão aprovada aponta o publicador para a worktree do ciclo
        rev_id = "MISS-BL098-REVISAO-001"
        (self.results / f"{rev_id}.md").write_text(
            f"RESULTADO {rev_id} — Veredito: APROVADO\n", encoding="utf-8")
        state = disp.load_state(str(self.state))
        state["missions"][rev_id] = {
            "mission_id": rev_id, "agent": "B", "worktree": expected,
            "state": "COMPLETED", "attempt": 1, "paths": ["src/Leitura.kt"],
            "coordinator": {"cycle_id": "BL-098-ciclo-1",
                            "item_id": "BL-098", "stage": "revisao",
                            "step": 3, "author_agent": "B"},
            "result": {"text": "Veredito: APROVADO"},
        }
        disp._write_state(str(self.state), state)
        pr = coord.propose_next(
            backlog_path=str(self.repo / "docs/operations/BACKLOG.md"),
            state_path=str(self.state), queue_dir=str(self.queue),
            source_mission_id=rev_id, worktree=str(self.repo),
            seat_worktrees=True)
        self.assertEqual(pr["action"], "pronto_para_pr")
        self.assertEqual(pr["worktree"], expected)

    def test_legacy_cycle_in_main_repo_is_preserved(self):
        mission_id = "MISS-BL098-DIAGNOSTICO-001"
        (self.results / f"{mission_id}.md").write_text(
            f"RESULTADO {mission_id} — Defeito confirmado.\n",
            encoding="utf-8")
        state = {
            "missions": {
                mission_id: {
                    "mission_id": mission_id, "agent": "A",
                    "worktree": str(self.repo), "state": "COMPLETED",
                    "attempt": 1, "paths": ["src/Leitura.kt"],
                    "coordinator": {
                        "cycle_id": "BL-098-ciclo-1",
                        "item_id": "BL-098", "stage": "diagnostico",
                        "step": 1},
                    "result": {"text": "Defeito confirmado."},
                }
            },
            "evaluations": [], "model_limits": {},
        }
        disp._write_state(str(self.state), state)
        nxt = coord.propose_next(
            backlog_path=str(self.repo / "docs/operations/BACKLOG.md"),
            state_path=str(self.state), queue_dir=str(self.queue),
            source_mission_id=mission_id, worktree=str(self.repo),
            seat_worktrees=True)
        self.assertEqual(nxt["action"], "propose")
        self.assertEqual(nxt["mission"]["worktree"], str(self.repo))
        self.assertFalse(seats.worktree_path(self.state, "A").exists())

    def test_dispatch_runs_in_seat_worktree_not_main_repo(self):
        proposal = coord.propose_next(
            backlog_path=str(self.repo / "docs/operations/BACKLOG.md"),
            state_path=str(self.state), queue_dir=str(self.queue),
            worktree=str(self.repo), seat_worktrees=True)
        mission = proposal["mission"]
        queue_file = self.queue / "001.json"
        queue_file.write_text(json.dumps(mission), encoding="utf-8")
        client = FakeClient()
        result = disp.dispatch_next(
            client, queue_dir=str(self.queue), state_path=str(self.state),
            sleep=lambda s: None, poll_seconds=0, timeout_seconds=5)
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(client.location, mission["worktree"])
        self.assertNotEqual(client.location, str(self.repo))
        self.assertEqual(self.clean_repo_status(), "")


class SeatPoolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = make_repo(self.root)
        self.state = self.root / "state" / "dispatcher" / "state.json"
        self.state.parent.mkdir(parents=True)
        (self.state.parent / "auto.json").write_text(
            json.dumps({"enabled": True, "workers": 3}))

    def test_allocates_three_seats_and_releases_lease(self):
        paths = []
        for index in range(1, 4):
            path = seats.allocate_cycle_worktree(
                self.repo, self.state, f"BL-{index}-ciclo-1",
                fetch=False)
            paths.append(Path(path))
        self.assertEqual([p.name for p in paths],
                         ["worker-1", "worker-2", "worker-3"])
        with self.assertRaises(seats.SeatWorktreeError):
            seats.allocate_cycle_worktree(
                self.repo, self.state, "BL-4-ciclo-1", fetch=False)
        # ciclo existente reutiliza o mesmo assento
        again = seats.allocate_cycle_worktree(
            self.repo, self.state, "BL-2-ciclo-1", fetch=False)
        self.assertEqual(again, str(paths[1].resolve()))
        # liberar o assento 2 permite novo ciclo reutilizá-lo
        self.assertTrue(seats.release_cycle_seat(
            self.state, "BL-2-ciclo-1"))
        reused = seats.allocate_cycle_worktree(
            self.repo, self.state, "BL-5-ciclo-1", fetch=False)
        self.assertEqual(Path(reused), paths[1].resolve())
        self.assertEqual(git(self.repo, "status", "--porcelain=v1",
                             "-uall"), "")

    def test_coordinator_allocates_distinct_seats_for_two_cycles(self):
        backlog = self.repo / "docs" / "operations" / "BACKLOG.md"
        backlog.write_text("""# BACKLOG

### BL-098 — Primeiro item (PR #98)

- **Tipo/prioridade:** correção · P1
- **Dependências:** nenhuma.
- **Paths prováveis:** `src/Leitura.kt`.
- **Critério de aceite:** primeiro.
- **Estado/próxima ação:** `pronto` — diagnóstico.
- **Decisão de Guilherme:** só o merge.

### BL-102 — Segundo item (PR #102)

- **Tipo/prioridade:** correção · P1
- **Dependências:** nenhuma.
- **Paths prováveis:** `src/Outro.kt`.
- **Critério de aceite:** segundo.
- **Estado/próxima ação:** `pronto` — diagnóstico.
- **Decisão de Guilherme:** só o merge.
""", encoding="utf-8")
        (self.repo / "src" / "Outro.kt").write_text("class Outro\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "segundo item")
        queue = self.root / "state" / "queue"
        queue.mkdir()
        first = coord.propose_next(
            backlog_path=str(backlog), state_path=str(self.state),
            queue_dir=str(queue), item_id="BL-098",
            worktree=str(self.repo), seat_worktrees=True)
        second = coord.propose_next(
            backlog_path=str(backlog), state_path=str(self.state),
            queue_dir=str(queue), item_id="BL-102",
            worktree=str(self.repo), seat_worktrees=True)
        self.assertEqual(first["action"], "propose")
        self.assertEqual(second["action"], "propose")
        wt1 = Path(first["mission"]["worktree"])
        wt2 = Path(second["mission"]["worktree"])
        self.assertEqual(wt1.name, "worker-1")
        self.assertEqual(wt2.name, "worker-2")
        self.assertNotEqual(wt1, wt2)
        self.assertEqual(git(self.repo, "status", "--porcelain=v1",
                             "-uall"), "")
        leases = seats.seat_leases(self.state)
        self.assertEqual(leases["worker-1"]["cycle_id"],
                         "BL-098-ciclo-1")
        self.assertEqual(leases["worker-2"]["cycle_id"],
                         "BL-102-ciclo-1")

    def test_escalation_releases_cycle_lease(self):
        queue = self.root / "state" / "queue"
        queue.mkdir()
        results = self.root / "state" / "results"
        results.mkdir()
        mission_id = "MISS-BL098-DIAGNOSTICO-001"
        wt = seats.allocate_cycle_worktree(
            self.repo, self.state, "BL-098-ciclo-1", fetch=False)
        (results / f"{mission_id}.md").write_text(
            f"RESULTADO {mission_id} — sem confirmação clara\n",
            encoding="utf-8")
        state = {
            "missions": {
                mission_id: {
                    "mission_id": mission_id, "agent": "A",
                    "worktree": wt, "state": "COMPLETED", "attempt": 1,
                    "paths": ["src/Leitura.kt"],
                    "coordinator": {"cycle_id": "BL-098-ciclo-1",
                                    "item_id": "BL-098",
                                    "stage": "diagnostico", "step": 1},
                    "result": {"text": "sem confirmação clara"},
                }
            },
            "evaluations": [], "model_limits": {},
        }
        disp._write_state(str(self.state), state)
        proposal = coord.propose_next(
            backlog_path=str(self.repo / "docs/operations/BACKLOG.md"),
            state_path=str(self.state), queue_dir=str(queue),
            source_mission_id=mission_id, worktree=str(self.repo),
            seat_worktrees=True)
        self.assertEqual(proposal["action"], "escalate")
        self.assertNotIn("worker-1", seats.seat_leases(self.state))

    def test_orphan_lease_is_reconciled(self):
        old_path = seats.allocate_cycle_worktree(
            self.repo, self.state, "CICLO-ORFAO", fetch=False)
        leases = seats.seat_leases(self.state)
        leases["worker-1"]["created_at"] = "2020-01-01T00:00:00Z"
        seats._write_leases(self.state, leases)
        report = seats.reconcile_orphan_leases(
            self.state, min_age_seconds=60, apply=True)
        self.assertEqual([o["cycle_id"] for o in report["orphans"]],
                         ["CICLO-ORFAO"])
        self.assertTrue(report["applied"])
        self.assertNotIn("worker-1", seats.seat_leases(self.state))
        self.assertTrue(Path(old_path).exists())


if __name__ == "__main__":
    unittest.main()
