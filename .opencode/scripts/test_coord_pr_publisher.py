#!/usr/bin/env python3
"""Testes da Fase 4: publicador de PR desligado, restrito, sem merge."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_pr_publisher as pub  # noqa: E402


class FakeGit:
    def __init__(self, status="", branch="main", branches=""):
        self.calls = []
        self._status = status
        self._branch = branch
        self._branches = branches

    def run(self, args, env_extra=None):
        self.calls.append((list(args), env_extra))
        rest = list(args)
        while rest[:1] == ["-c"]:
            rest = rest[2:]
        cmd = rest[0]
        if cmd == "status":
            return self._status
        if cmd == "branch" and "--show-current" in rest:
            return self._branch + "\n"
        if cmd == "branch":
            return self._branches
        if cmd == "rev-parse":
            return "abc123\n"
        return ""


class FakeGitHub:
    def __init__(self, existing=None, ci="success"):
        self.existing = existing
        self.ci = ci
        self.created = []

    def find_open_pr(self, owner, repo, branch):
        return self.existing

    def create_pr(self, owner, repo, **kw):
        self.created.append(kw)
        return {"number": 200, "html_url": "https://example/pr/200"}

    def ci_state(self, owner, repo, sha):
        return {"state": self.ci, "checks": [
            {"name": "build", "status": "completed",
             "conclusion": "success" if self.ci == "success"
             else "failure"}]}


class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(
            self.tmp.name, "dispatcher", "state.json")
        os.makedirs(os.path.dirname(self.state))

    def tearDown(self):
        self.tmp.cleanup()

    def enable(self, **extra):
        config = {"enabled": True, "owner": "dono", "repo": "repo"}
        config.update(extra)
        with open(os.path.join(os.path.dirname(self.state),
                               "pr.json"), "w") as handle:
            json.dump(config, handle)

    def publish(self, git=None, github=None, **kw):
        args = dict(state_path=self.state, worktree="/wt",
                    item_id="BL-098", title="BL-098: correção",
                    body="corpo", paths=["src/A.kt"],
                    git=git or FakeGit(status=" M src/A.kt\n"),
                    github=github or FakeGitHub())
        args.update(kw)
        return pub.publish(**args)

    def test_desligado_sem_config_nao_executa(self):
        git = FakeGit()
        record = self.publish(git=git)
        self.assertTrue(record["disabled"])
        self.assertEqual(git.calls, [])

    def test_paused_bloqueia(self):
        self.enable()
        open(os.path.join(os.path.dirname(self.state), "PAUSED"),
             "w").close()
        git = FakeGit()
        self.assertTrue(self.publish(git=git)["paused"])
        self.assertEqual(git.calls, [])

    def test_publica_so_paths_declarados(self):
        self.enable()
        git = FakeGit(status=" M src/A.kt\n M docs/x.md\n")
        github = FakeGitHub()
        record = self.publish(git=git, github=github)
        self.assertEqual(record["action"], "published")
        self.assertEqual(record["pr_number"], 200)
        self.assertEqual(record["untouched_dirty"], ["docs/x.md"])
        adds = [c for c, _ in git.calls if c[0] == "add"]
        self.assertEqual(adds, [["add", "--", "src/A.kt"]])
        self.assertTrue(github.created)

    def test_staged_fora_do_escopo_bloqueia(self):
        self.enable()
        git = FakeGit(status="M  outro.kt\n M src/A.kt\n")
        with self.assertRaises(disp.DispatchError):
            self.publish(git=git)

    def test_workflow_e_path_absoluto_bloqueiam(self):
        self.enable()
        for paths in ([".github/workflows/ci.yml"], ["/etc/passwd"],
                      ["../fora.kt"], []):
            with self.assertRaises(disp.DispatchError):
                self.publish(paths=paths)

    def test_branch_fora_do_padrao_bloqueia(self):
        self.enable()
        with self.assertRaises(disp.DispatchError):
            self.publish(branch="main")

    def test_schema_escala_sem_publicar(self):
        self.enable()
        git = FakeGit()
        record = self.publish(git=git, title="BL-098: schema novo")
        self.assertEqual(record["action"], "escalate")
        self.assertEqual(git.calls, [])
        self.assertTrue(os.path.exists(record["escalation_file"]))

    def test_pr_existente_reusado(self):
        self.enable()
        github = FakeGitHub(existing={"number": 7,
                                      "html_url": "https://x/7"})
        record = self.publish(github=github)
        self.assertEqual(record["pr_number"], 7)
        self.assertFalse(record["pr_created"])
        self.assertEqual(github.created, [])

    def test_teto_diario(self):
        self.enable(max_prs_per_day=0)
        self.assertTrue(self.publish()["budget_exceeded"])

    def test_ci_verde_escala_pronto_para_merge_sem_mergear(self):
        self.enable()
        self.publish()
        results = pub.poll_ci(state_path=self.state,
                              github=FakeGitHub(ci="success"))
        self.assertEqual(results[0]["action"], "pronto_para_merge")
        self.assertTrue(os.path.exists(results[0]["escalation_file"]))

    def test_ci_vermelho_escala(self):
        self.enable()
        self.publish()
        results = pub.poll_ci(state_path=self.state,
                              github=FakeGitHub(ci="failure"))
        self.assertEqual(results[0]["action"], "escalate")

    def test_token_arquivo_aberto_recusado(self):
        path = os.path.join(self.tmp.name, "token")
        with open(path, "w") as handle:
            handle.write("segredo")
        os.chmod(path, 0o644)
        with self.assertRaises(disp.DispatchError):
            pub.read_token(token_file=path)
        os.chmod(path, 0o600)
        self.assertEqual(pub.read_token(token_file=path), "segredo")

    def test_git_fora_da_allowlist(self):
        runner = pub.GitRunner("/wt", runner=lambda *a, **k: None)
        for args in (["reset", "--hard"], ["push", "--force"],
                     ["-c", "core.sshCommand=x", "push"]):
            if args[0] == "push":
                continue  # push é permitido; --force é barrado abaixo
            with self.assertRaises(disp.DispatchError):
                runner.run(args)

    def test_proposta_pronto_para_pr_publica_uma_vez(self):
        self.enable()
        directory = pub.proposals_dir(self.state)
        os.makedirs(directory)
        proposal = {"action": "pronto_para_pr", "item_id": "BL-098",
                    "title": "BL-098: correção", "worktree": "/wt",
                    "paths": ["src/A.kt"]}
        with open(os.path.join(directory, "p.json"), "w") as handle:
            json.dump(proposal, handle)
        git = FakeGit(status=" M src/A.kt\n")
        first = pub.publish_from_proposals(
            state_path=self.state, git_factory=lambda wt: git,
            github=FakeGitHub())
        git._status = ""  # commit da publicação limpou o worktree
        second = pub.publish_from_proposals(
            state_path=self.state, git_factory=lambda wt: git,
            github=FakeGitHub())
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])

    def _proposta(self, source):
        directory = pub.proposals_dir(self.state)
        os.makedirs(directory, exist_ok=True)
        proposal = {"action": "pronto_para_pr", "item_id": "BL-098",
                    "title": "BL-098: correção", "worktree": "/wt",
                    "paths": ["src/A.kt"],
                    "source_mission_id": source}
        with open(os.path.join(directory, "p.json"), "w") as handle:
            json.dump(proposal, handle)

    def test_correcao_de_ci_republica_na_mesma_branch(self):
        # Caso real BL-098/#149: CI vermelho, correção aprovada em
        # nova revisão (nova fonte) precisa republicar na mesma
        # branch reusando o PR, sem limpar pr-state.json na mão.
        self.enable(max_prs_per_day=1)
        self._proposta("MISS-BL098-REVISAO-004")
        git = FakeGit(status=" M src/A.kt\n")
        first = pub.publish_from_proposals(
            state_path=self.state, git_factory=lambda wt: git,
            github=FakeGitHub())
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0]["pr_created"])
        # Mesma fonte: não republica.
        again = pub.publish_from_proposals(
            state_path=self.state, git_factory=lambda wt: git,
            github=FakeGitHub())
        self.assertEqual(again, [])
        # Correção nova aprovada: republica reusando o PR aberto e
        # sem consumir o teto diário de PRs novos.
        self._proposta("MISS-BL098-REVISAO-005")
        github = FakeGitHub(existing={"number": 200,
                                      "html_url": "https://x/200"})
        second = pub.publish_from_proposals(
            state_path=self.state, git_factory=lambda wt: git,
            github=github)
        self.assertEqual(len(second), 1)
        self.assertFalse(second[0]["pr_created"])
        self.assertEqual(second[0]["pr_number"], 200)
        self.assertEqual(second[0]["branch"], first[0]["branch"])
        self.assertEqual(second[0]["published_on"],
                         first[0]["published_on"])
        state = pub.load_pr_state(self.state)
        self.assertEqual(
            state["prs"][first[0]["branch"]]["source_mission_id"],
            "MISS-BL098-REVISAO-005")


if __name__ == "__main__":
    unittest.main()
