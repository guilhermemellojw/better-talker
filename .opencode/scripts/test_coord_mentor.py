#!/usr/bin/env python3
"""Testes do mentor LLM read_only (AUTO-6 / Frente 3), host-only/AF_UNIX."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import socketserver
import stat
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_mentor as mentor  # noqa: E402


class FakeMentorAPI:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.socket_path = self.root / "mentor.sock"
        self.calls = []
        self.session = None
        self.messages = []
        self.prompts = []
        self.tokens_total = 0
        self.prompt_fail = False
        self.no_answer = False
        self.divergence = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, payload, status=200):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self):
                length = int(self.headers.get("Content-Length") or 0)
                if not length:
                    return {}
                try:
                    return json.loads(self.rfile.read(length).decode("utf-8"))
                except ValueError:
                    return {}

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                outer.calls.append(("GET", self.path, None))
                if outer.session and path == f"/api/session/{outer.session['id']}":
                    session = outer.session
                    model = {
                        "providerID": outer.divergence.get(
                            "provider", session["model"]["providerID"]),
                        "id": outer.divergence.get(
                            "model", session["model"]["id"]),
                        "variant": outer.divergence.get(
                            "variant", session["model"]["variant"]),
                    }
                    tokens_in = outer.tokens_total // 2
                    tokens_out = outer.tokens_total - tokens_in
                    self._json({"data": {
                        "id": session["id"],
                        "agent": outer.divergence.get(
                            "agent", session["agent"]),
                        "model": model,
                        "location": {"directory": outer.divergence.get(
                            "location", session["location"]["directory"])},
                        "permissions": outer.divergence.get(
                            "permissions", session["permissions"]),
                        "cost": 0,
                        "tokens": {"input": tokens_in,
                                   "output": tokens_out,
                                   "reasoning": 0},
                        "time": {"created": 1, "updated": 2, "idle": 2},
                    }})
                    return
                if outer.session and path == \
                        f"/api/session/{outer.session['id']}/permission":
                    self._json({"data": []})
                    return
                if outer.session and path == \
                        f"/api/session/{outer.session['id']}/message":
                    rows = []
                    for item in reversed(outer.messages):
                        rows.append({"id": item["id"], "type": "assistant",
                                     "content": [{"type": "text",
                                                  "text": item["text"]}]})
                    self._json({"data": rows})
                    return
                self._json({"error": "not_found"}, 404)

            def do_POST(self):
                path = self.path.split("?", 1)[0]
                body = self._body()
                outer.calls.append(("POST", path, body))
                if path == "/api/session":
                    outer.session = {
                        "id": "ses_mentor_1",
                        "agent": body.get("agent") or "build",
                        "model": body.get("model") or {},
                        "location": body.get("location") or {},
                        "permissions": body.get("permissions") or [],
                    }
                    self._json({"data": {"id": outer.session["id"]}}, 201)
                    return
                if outer.session and path == \
                        f"/api/session/{outer.session['id']}/prompt":
                    outer.prompts.append(body.get("text") or "")
                    if outer.prompt_fail:
                        self._json({"error": "falha simulada"}, 500)
                        return
                    if not outer.no_answer:
                        outer.messages.append({
                            "id": f"msg_resp_{len(outer.messages) + 1}",
                            "text": "Explicação do mentor: opção A ou B; "
                                    "sem evidência para o resto.",
                        })
                        outer.tokens_total += 100
                    self._json({"data": {"id": body.get("id")}}, 202)
                    return
                self._json({"error": "not_found"}, 404)

        class UnixServer(socketserver.ThreadingUnixStreamServer):
            pass
        # ThreadingUnixStreamServer existe em Python 3.7+? fallback abaixo.
        try:
            self.server = UnixServer(str(self.socket_path), Handler)
        except AttributeError:
            class UnixServer(socketserver.UnixStreamServer):
                pass
            self.server = UnixServer(str(self.socket_path), Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def write_endpoint(self, state_dir):
        state_dir = pathlib.Path(state_dir)
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "endpoint.json").write_text(json.dumps(
            {"endpoint": f"unix://{self.socket_path}"}), encoding="utf-8")


class MentorTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "state"
        (self.root / "dispatcher").mkdir(parents=True)
        self.worktree = pathlib.Path(self.tmp.name) / "wt"
        self.worktree.mkdir()
        self.api = FakeMentorAPI()
        self.addCleanup(self.api.close)
        self.api.write_endpoint(self.root)
        self.old_pw = os.environ.get("PW")
        os.environ["PW"] = "senha-teste"
        self.addCleanup(self._restore_env)
        self.state_file = self.root / "dispatcher" / "state.json"
        self.state_file.write_text(json.dumps({
            "missions": {"MISS-REAL-001": {"state": "COMPLETED"}},
            "evaluations": [],
        }), encoding="utf-8")
        self.write_auto(mentor_enabled=True)

    def _restore_env(self):
        if self.old_pw is None:
            os.environ.pop("PW", None)
        else:
            os.environ["PW"] = self.old_pw

    def write_auto(self, **overrides):
        cfg = {
            "enabled": True,
            "mentor_enabled": True,
            "mentor_max_messages_per_day": 20,
            "mentor_max_tokens_per_day": 200000,
            "mentor_timeout_seconds": 120,
        }
        cfg.update(overrides)
        path = self.root / "dispatcher" / "auto.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return cfg

    def context(self):
        return {
            "result": {
                "verdict": "defeito_confirmado",
                "mission_id": "MISS-REAL-001",
                "paths": ["docs/operations/X.md"],
                "diff_stat": "sem diff nos paths declarados",
            },
            "pending_decisions": [{"kind": "proposal"}],
            "config": {"mentor_enabled": True},
            "ops_status": {"queue": 0},
        }


class SanitizeAndConfigTest(MentorTestBase):
    def test_sanitize_removes_secrets_and_absolute_host_paths(self):
        raw = {
            "password": "segredo",
            "nested": {
                "token": "tok-123",
                "credential": "cred",
                "api_key": "key",
                "safe": "ok",
                "worktree": "/home/alguem/repo/file.kt",
                "text": "password=hunter2 Bearer abc123",
                "tokens": 123,
                "result": {
                    "mission_id": "M1",
                    "paths": ["/tmp/state/worktree/x.kt",
                              "docs/relative.md"],
                    "tokens": 42,
                },
            },
            "list": [{"secret": "s"}, "valor"],
        }
        clean = mentor.sanitize_context(raw)
        blob = json.dumps(clean, ensure_ascii=False)
        self.assertNotIn("password", blob)
        self.assertNotIn("segredo", blob)
        self.assertNotIn("tok-123", blob)
        self.assertNotIn("cred", blob)
        self.assertNotIn("hunter2", blob)
        self.assertNotIn("abc123", blob)
        self.assertNotIn("alguem", blob)
        self.assertNotIn("/tmp/state", blob)
        self.assertEqual(clean["nested"]["safe"], "ok")
        self.assertEqual(clean["nested"]["tokens"], 123)
        self.assertEqual(clean["nested"]["result"]["tokens"], 42)
        self.assertIn("docs/relative.md",
                      json.dumps(clean["nested"]["result"]["paths"]))
        self.assertEqual(len(mentor.context_sha256(clean)), 64)
        self.assertEqual(
            mentor.context_sha256({"b": 1, "a": 2, "context_sha256": "x"}),
            mentor.context_sha256({"a": 2, "b": 1}))

    def test_status_read_is_non_mutating_and_does_not_create_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "state"
            (root / "dispatcher").mkdir(parents=True)
            st = mentor.status(root, "bt")
            self.assertTrue(st["ok"])
            self.assertFalse(st["enabled"])
            self.assertFalse((root / "mentor").exists())
            self.assertEqual(mentor.read_history(root, "bt"), [])
            self.assertFalse((root / "mentor").exists())

    def test_config_defaults_validation_and_paid_d014(self):
        path = self.root / "dispatcher" / "auto.json"
        path.unlink()
        cfg = mentor.load_config(self.root)
        self.assertFalse(cfg["mentor_enabled"])
        self.assertEqual(cfg["mentor_max_messages_per_day"], 20)
        self.assertEqual(cfg["mentor_max_tokens_per_day"], 200000)
        self.assertEqual(cfg["mentor_timeout_seconds"], 120)
        self.assertEqual(cfg["mentor_model_ref"],
                         "opencode/muse-ember-1.1-free#high")
        self.write_auto(mentor_enabled=True,
                        mentor_model_ref="opencode/hy4-flash-free#high",
                        mentor_max_messages_per_day=3,
                        mentor_max_tokens_per_day=500,
                        mentor_timeout_seconds=9)
        cfg = mentor.load_config(self.root)
        self.assertTrue(cfg["mentor_enabled"])
        self.assertEqual(cfg["mentor_max_messages_per_day"], 3)
        self.assertEqual(cfg["mentor_max_tokens_per_day"], 500)
        self.assertEqual(cfg["mentor_timeout_seconds"], 9)
        for bad in (
                {"mentor_enabled": "sim"},
                {"mentor_max_messages_per_day": -1},
                {"mentor_max_tokens_per_day": True},
                {"mentor_timeout_seconds": 0},
                {"mentor_model_ref": "invalido"},
                {"mentor_model_ref": "opencode-go/deepseek-v4.1-flash"}):
            self.write_auto(**bad)
            with self.assertRaises(mentor.MentorError, msg=repr(bad)):
                mentor.load_config(self.root)
        self.write_auto(
            mentor_model_ref="opencode-go/deepseek-v4.1-flash#high",
            mentor_paid_criterion="qualidade",
            mentor_paid_justification="mentoria pontual")
        cfg = mentor.load_config(self.root)
        self.assertEqual(cfg["mentor_model_ref"],
                         "opencode-go/deepseek-v4.1-flash#high")


class SessionTest(MentorTestBase):
    def test_permission_policy_is_read_only_and_no_edit_bash(self):
        policy = mentor.MENTOR_PERMISSION_POLICY
        self.assertEqual(policy[0], {"action": "*", "resource": "*",
                                     "effect": "deny"})
        allowed = {(rule["action"]) for rule in policy
                   if rule.get("effect") == "allow"}
        self.assertEqual(allowed, {"question", "read", "glob", "grep"})
        for action in ("edit", "write", "bash", "shell", "subagent"):
            self.assertFalse(any(rule.get("action") == action
                                 and rule.get("effect") == "allow"
                                 for rule in policy), action)
        info = mentor.ensure_session(
            self.root, "bt", worktree=str(self.worktree))
        self.assertTrue(info["created"])
        self.assertEqual(info["agent_id"], "build")
        session_post = [call for call in self.api.calls
                        if call[0] == "POST" and call[1] == "/api/session"][0]
        payload = session_post[2]
        self.assertEqual(payload["location"]["directory"],
                         str(self.worktree))
        self.assertEqual(payload["permissions"], policy)
        self.assertEqual(payload["model"], {
            "id": "muse-ember-1.1-free", "providerID": "opencode",
            "variant": "high"})
        path = mentor.session_path(self.root, "bt")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(json.loads(path.read_text())["session_id"],
                         "ses_mentor_1")
        # reutiliza sessão existente sem novo POST
        again = mentor.ensure_session(
            self.root, "bt", worktree=str(self.worktree))
        self.assertFalse(again["created"])
        self.assertEqual(len([c for c in self.api.calls
                              if c[0] == "POST"
                              and c[1] == "/api/session"]), 1)

    def test_session_divergence_blocks_without_prompt(self):
        for divergence in (
                {"model": "outro-modelo"},
                {"provider": "openrouter"},
                {"agent": "outro-agente"},
                {"location": str(self.worktree / "outro")},
                {"permissions": [
                    {"action": "*", "resource": "*", "effect": "deny"},
                    {"action": "edit", "resource": "*", "effect": "allow"},
                ]}):
            self.api.divergence.clear()
            self.api.divergence.update(divergence)
            if mentor.session_path(self.root, "bt").exists():
                mentor.session_path(self.root, "bt").unlink()
            with self.assertRaises(mentor.MentorError, msg=repr(divergence)):
                mentor.ensure_session(
                    self.root, "bt", worktree=str(self.worktree))
            self.assertFalse(any(
                c[0] == "POST" and c[2] and "/prompt" in c[1]
                for c in self.api.calls))
        # divergência em sessão já salva também bloqueia reuso
        self.api.divergence.clear()
        info = mentor.ensure_session(
            self.root, "bt", worktree=str(self.worktree))
        self.assertEqual(info["session_id"], "ses_mentor_1")
        self.api.divergence["model"] = "outro"
        with self.assertRaises(mentor.MentorError):
            mentor.ensure_session(
                self.root, "bt", worktree=str(self.worktree))
        self.assertFalse(any(
            c[0] == "POST" and c[2] and "/prompt" in c[1]
            for c in self.api.calls))


class AskTest(MentorTestBase):
    def ask(self, question="O que aconteceu?", context=None, **kwargs):
        kwargs.setdefault("worktree", str(self.worktree))
        kwargs.setdefault("poll_seconds", 0)
        kwargs.setdefault("sleep", lambda _s: None)
        return mentor.ask(
            self.root, "bt", question,
            context if context is not None else self.context(), **kwargs)

    def test_ask_success_audit_history_context_sha_and_state_untouched(self):
        before_state = hashlib.sha256(self.state_file.read_bytes()).hexdigest()
        ctx = self.context()
        ctx["password"] = "nao-pode-vazar"
        ctx["nested"] = {"token": "tok", "abs": "/home/alguem/x"}
        result = self.ask("Explique a decisão", context=ctx)
        self.assertTrue(result["ok"])
        self.assertIn("Explicação do mentor", result["answer"])
        self.assertEqual(result["tokens"], 100)
        self.assertEqual(result["model_ref"],
                         "opencode/muse-ember-1.1-free#high")
        digest = mentor.context_sha256(ctx)
        self.assertEqual(result["context_sha256"], digest)
        self.assertEqual(result["usage"]["messages"], 1)
        self.assertEqual(result["usage"]["tokens"], 100)
        # prompt contém system prompt + contexto sanitizado + pergunta
        prompt = self.api.prompts[-1]
        self.assertIn("SOMENTE LEITURA", prompt)
        self.assertIn("NUNCA decida", prompt)
        self.assertIn("sem evidência", prompt)
        self.assertIn("Explique a decisão", prompt)
        self.assertNotIn("nao-pode-vazar", prompt)
        self.assertNotIn("/home/alguem", prompt)
        self.assertIn(digest, prompt)
        # auditoria e histórico
        audit = [json.loads(line) for line in
                 (self.root / "approvals.jsonl").read_text().splitlines()]
        last = audit[-1]
        self.assertEqual(last["action"], "mentor_ask")
        self.assertEqual(last["authorized_by"], "painel")
        self.assertEqual(last["session_id"], "ses_mentor_1")
        self.assertEqual(last["model_ref"],
                         "opencode/muse-ember-1.1-free#high")
        self.assertEqual(last["context_sha256"], digest)
        self.assertEqual(last["tokens"], 100)
        history = mentor.read_history(self.root, "bt")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["answer"], result["answer"])
        self.assertEqual(history[0]["context_sha256"], digest)
        self.assertEqual(history[0]["tokens"], 100)
        # usage e sessão 0600; state.json de missões intocado
        self.assertEqual(stat.S_IMODE(
            mentor.usage_path(self.root).stat().st_mode), 0o600)
        self.assertEqual(
            hashlib.sha256(self.state_file.read_bytes()).hexdigest(),
            before_state)
        # segunda pergunta reutiliza sessão e soma tokens/mensagens
        second = self.ask("E agora?")
        self.assertEqual(second["tokens"], 100)
        self.assertEqual(second["usage"]["messages"], 2)
        self.assertEqual(second["usage"]["tokens"], 200)
        self.assertEqual(len(mentor.read_history(self.root, "bt")), 2)

    def test_prompt_id_requires_msg_prefix_and_normalizes_legacy(self):
        result = self.ask("Pergunta com id legado",
                          request_id="mentor-legado-123")
        self.assertTrue(result["ok"])
        posts = [call for call in self.api.calls
                 if call[0] == "POST" and call[1].endswith("/prompt")]
        self.assertEqual(len(posts), 1)
        prompt_id = posts[0][2]["id"]
        self.assertTrue(prompt_id.startswith("msg_"), prompt_id)
        self.assertEqual(result["request_id"], prompt_id)
        # submit_request também gera request_id no formato aceito
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "state"
            (root / "dispatcher").mkdir(parents=True)
            api = FakeMentorAPI()
            try:
                api.write_endpoint(root)
                (root / "dispatcher" / "state.json").write_text(json.dumps({
                    "missions": {}, "evaluations": []}))
                (root / "dispatcher" / "auto.json").write_text(json.dumps({
                    "enabled": True, "mentor_enabled": True,
                    "mentor_max_messages_per_day": 20,
                    "mentor_max_tokens_per_day": 200000,
                    "mentor_timeout_seconds": 120}))
                submitted = mentor.submit_request(
                    root, "bt", "Oi", self.context(),
                    worktree=str(self.worktree))
                self.assertTrue(submitted["request_id"].startswith("msg_"))
                stored = json.loads(
                    mentor.request_path(root, "bt").read_text())
                self.assertEqual(stored["request_id"],
                                 submitted["request_id"])
            finally:
                api.close()

    def test_disabled_paused_and_tetos_block_without_api(self):
        before_calls = len(self.api.calls)
        self.write_auto(mentor_enabled=False)
        with self.assertRaises(mentor.MentorError):
            self.ask()
        self.assertEqual(len(self.api.calls), before_calls)
        self.write_auto(mentor_enabled=True)
        (self.root / "PAUSED").write_text("pausado\n")
        with self.assertRaises(mentor.MentorError):
            self.ask()
        (self.root / "PAUSED").unlink()
        (self.root / "dispatcher" / "PAUSED").write_text("pausado\n")
        with self.assertRaises(mentor.MentorError):
            self.ask()
        (self.root / "dispatcher" / "PAUSED").unlink()
        self.assertEqual(len(self.api.calls), before_calls)
        # teto de mensagens
        self.write_auto(mentor_enabled=True,
                        mentor_max_messages_per_day=1)
        first = self.ask()
        self.assertTrue(first["ok"])
        with self.assertRaises(mentor.MentorError) as ctx:
            self.ask()
        self.assertIn("mensagens", str(ctx.exception))
        self.assertEqual(len(mentor.read_history(self.root, "bt")), 1)
        # teto de tokens (usage atual 100; limite 150 bloqueia próxima)
        usage_file = mentor.usage_path(self.root)
        usage = json.loads(usage_file.read_text())
        usage["messages"] = 0
        usage["tokens"] = 150
        usage_file.write_text(json.dumps(usage))
        self.write_auto(mentor_enabled=True,
                        mentor_max_messages_per_day=5,
                        mentor_max_tokens_per_day=150)
        with self.assertRaises(mentor.MentorError) as ctx:
            self.ask()
        self.assertIn("tokens", str(ctx.exception))

    def test_failure_rolls_back_message_reservation(self):
        # falha HTTP no prompt
        self.write_auto(mentor_enabled=True,
                        mentor_max_messages_per_day=1)
        self.api.prompt_fail = True
        with self.assertRaises(mentor.MentorError):
            self.ask()
        usage = json.loads(mentor.usage_path(self.root).read_text())
        self.assertEqual(usage["messages"], 0)
        self.assertEqual(usage["tokens"], 0)
        self.assertEqual(mentor.read_history(self.root, "bt"), [])
        self.assertFalse((self.root / "approvals.jsonl").exists())
        # timeout/ausência de resposta também devolve a reserva
        self.api.prompt_fail = False
        self.api.no_answer = True
        with self.assertRaises(mentor.MentorError):
            self.ask(timeout_seconds=0.15, poll_seconds=0.01,
                     sleep=time.sleep)
        usage = json.loads(mentor.usage_path(self.root).read_text())
        self.assertEqual(usage["messages"], 0)
        # depois do rollback, o teto permite nova tentativa
        self.api.no_answer = False
        result = self.ask()
        self.assertTrue(result["ok"])

    def test_clear_session_archives_history_without_deleting_evidence(self):
        self.ask("Primeira pergunta")
        self.ask("Segunda pergunta")
        history_before = mentor.read_history(self.root, "bt")
        self.assertEqual(len(history_before), 2)
        result = mentor.clear_session(self.root, "bt")
        self.assertTrue(result["ok"])
        self.assertTrue(result["archived"])
        archived = pathlib.Path(result["archived"])
        self.assertTrue(archived.is_file())
        self.assertEqual(stat.S_IMODE(archived.stat().st_mode), 0o600)
        archived_data = json.loads(archived.read_text())
        self.assertEqual(archived_data[0]["question"],
                         "Primeira pergunta")
        self.assertEqual(archived_data[1]["question"],
                         "Segunda pergunta")
        self.assertIn("cleared_session", archived_data[-1])
        self.assertEqual(mentor.read_history(self.root, "bt"), [])
        self.assertFalse(mentor.session_path(self.root, "bt").exists())


class IntentTest(MentorTestBase):
    def test_create_intent_sanitized_0600_dedup_and_read_non_mutating(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh = pathlib.Path(tmp) / "state"
            self.assertEqual(mentor.read_intents(fresh, "bt"), [])
            self.assertFalse((fresh / "mentor").exists())
            self.assertIsNone(mentor.load_intent(fresh, "bt", "mi-inexistente"))
            self.assertFalse((fresh / "mentor").exists())
        state_before = hashlib.sha256(self.state_file.read_bytes()).hexdigest()
        view = mentor.create_intent(
            self.root, "bt",
            "Quero avaliar a proposta password=hunter2 em /home/alguem/x",
            item_id="BL-115",
            paths="docs/operations/X.md /tmp/state/worktree/y.kt",
            worktree=str(self.worktree),
            source={"question": "token=tok-123 /home/alguem/q",
                    "answer": "Bearer abc123 resposta",
                    "asked_at": "2026-12-31T10:00:00Z",
                    "model_ref": "opencode/muse-ember-1.1-free#high",
                    "context_sha256": "c" * 64,
                    "password": "drop"})
        self.assertEqual(view["kind"], "mentor_intent")
        self.assertEqual(view["status"], "pending")
        self.assertEqual(view["project_id"], "bt")
        self.assertEqual(view["item_id"], "BL-115")
        self.assertFalse(view["dedup"])
        path = mentor.intents_dir(self.root) / view["file"]
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.root / "mentor" / "intents")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        blob = path.read_text()
        self.assertNotIn("hunter2", blob)
        self.assertNotIn("tok-123", blob)
        self.assertNotIn("abc123", blob)
        self.assertNotIn("/home/alguem", blob)
        self.assertNotIn("/tmp/state", blob)
        self.assertNotIn("password", blob)
        loaded = mentor.load_intent(self.root, "bt", view["intent_id"])
        self.assertEqual(loaded["intent_id"], view["intent_id"])
        by_file = mentor.load_intent(self.root, "bt", view["file"])
        self.assertEqual(by_file["intent_id"], view["intent_id"])
        rows = mentor.read_intents(self.root, "bt", status="pending")
        self.assertEqual(len(rows), 1)
        # dedup: mesma intenção pendente não cria segundo arquivo
        again = mentor.create_intent(
            self.root, "bt",
            "Quero avaliar a proposta password=hunter2 em /home/alguem/x",
            item_id="BL-115",
            paths="docs/operations/X.md /tmp/state/worktree/y.kt",
            worktree=str(self.worktree))
        self.assertTrue(again["dedup"])
        self.assertEqual(again["intent_id"], view["intent_id"])
        self.assertEqual(len(list((self.root / "mentor" / "intents")
                                  .glob("*.json"))), 1)
        self.assertEqual(
            hashlib.sha256(self.state_file.read_bytes()).hexdigest(),
            state_before)
        # arquivo de estado/usage não são tocados ao criar intenção
        self.assertFalse((self.root / "mentor" / "usage.json").exists())

    def test_mark_intent_preserves_evidence_and_rejects_bad_ids(self):
        view = mentor.create_intent(
            self.root, "bt", "Encaminhar ideia", item_id="BL-115")
        updated = mentor.mark_intent(
            self.root, "bt", view["intent_id"], status="forwarded",
            mission_id="MISS-X-001", proposal_file="proposal.json")
        self.assertEqual(updated["status"], "forwarded")
        self.assertEqual(updated["mission_id"], "MISS-X-001")
        self.assertTrue((mentor.intents_dir(self.root) / view["file"]).is_file())
        self.assertEqual(mentor.read_intents(self.root, "bt",
                                             status="pending"), [])
        all_rows = mentor.read_intents(self.root, "bt")
        self.assertEqual(len(all_rows), 1)
        self.assertEqual(all_rows[0]["status"], "forwarded")
        with self.assertRaises(mentor.MentorError):
            mentor.create_intent(self.root, "../fora", "x")
        with self.assertRaises(mentor.MentorError):
            mentor.create_intent(self.root, "bt", "x", item_id="../ruim")
        with self.assertRaises(mentor.MentorError):
            mentor.create_intent(self.root, "bt", "   ")
        with self.assertRaises(mentor.MentorError):
            mentor.mark_intent(self.root, "bt", "mi-nao-existe",
                               status="forwarded")
        # clear_session não apaga intenções (evidência permanece)
        archived = mentor.clear_session(self.root, "bt")
        self.assertTrue(archived["ok"])
        self.assertTrue((mentor.intents_dir(self.root) / view["file"]).is_file())


if __name__ == "__main__":
    unittest.main()
