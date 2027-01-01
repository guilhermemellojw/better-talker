#!/usr/bin/env python3
"""Testes do AUTO-10: ponte de perguntas dos agentes (harness AF_UNIX, sem rede)."""
from __future__ import annotations

import datetime
import json
import os
import re
import socketserver
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_question_bridge as bridge  # noqa: E402

QUESTION_FIELDS = [
    {"id": "q0", "type": "multiselect", "question": "Escolha uma opção",
     "options": [{"label": "Opção A", "value": "opt_a"},
                 {"label": "Opção B", "value": "opt_b"}],
     "custom": True},
    {"id": "q1", "type": "string", "question": "Detalhe", "required": True},
]


class _FakeQuestionHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def _find(self, session_id: str, form_id: str):
        fake = self.server.fake
        for form in fake.forms.get(session_id, []):
            if form.get("id") == form_id:
                return form
        return None

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        match = re.match(r"^/api/session/([^/]+)/form(?:/([^/]+))?$", path)
        if not match:
            self._send(404, {"error": "not found"})
            return
        session_id = urllib.parse.unquote(match.group(1))
        form_id = urllib.parse.unquote(match.group(2)) if match.group(2) else None
        fake = self.server.fake
        if form_id is None:
            rows = []
            for form in fake.forms.get(session_id, []):
                rows.append({
                    "id": form["id"], "sessionID": session_id,
                    "title": form.get("title"),
                    "metadata": form.get("metadata"),
                    "fields": form.get("fields"),
                })
            self._send(200, {"data": rows})
            return
        form = self._find(session_id, form_id)
        if form is None:
            self._send(404, {"error": "form not found"})
            return
        detail = {
            "id": form["id"], "sessionID": session_id,
            "title": form.get("title"),
            "description": form.get("description"),
            "metadata": form.get("metadata"),
            "fields": form.get("fields"),
            "state": {"status": form.get("status", "pending")},
        }
        self._send(200, {"data": detail})

    def do_POST(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        match = re.match(
            r"^/api/session/([^/]+)/form/([^/]+)/reply$", path)
        if match:
            session_id = urllib.parse.unquote(match.group(1))
            form_id = urllib.parse.unquote(match.group(2))
            form = self._find(session_id, form_id)
            if form is None:
                self._send(404, {"error": "form not found"})
                return
            payload = self._body()
            self.server.fake.replies.append({
                "session_id": session_id, "form_id": form_id,
                "body": payload,
            })
            form["status"] = "answered"
            self._send(200, {"data": {"id": form_id,
                                      "state": {"status": "answered"}}})
            return
        match = re.match(r"^/api/session/([^/]+)/interrupt$", path)
        if match:
            self._body()  # consome o corpo antes de responder (evita EPIPE)
            session_id = urllib.parse.unquote(match.group(1))
            self.server.fake.interrupts.append(session_id)
            self._send(200, {"data": {"ok": True}})
            return
        self._send(404, {"error": "not found"})


class FakeQuestionAPI:
    """Instância OpenCode fake servida em socket AF_UNIX."""

    def __init__(self, tmp_root: Path | None = None):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.socket_path = self.root / "api.sock"
        self.forms: dict[str, list[dict]] = {}
        self.replies: list[dict] = []
        self.interrupts: list[str] = []
        self.server = None
        self.thread = None

    def add_form(self, session_id: str, form_id: str = "f1", *,
                 title: str = "Qual caminho seguir?",
                 description: str = "A missão pausou para perguntar.",
                 fields=None, status: str = "pending") -> dict:
        form = {
            "id": form_id, "session_id": session_id, "title": title,
            "description": description,
            "metadata": {"kind": "question"},
            "fields": fields if fields is not None else QUESTION_FIELDS,
            "status": status,
        }
        self.forms.setdefault(session_id, []).append(form)
        return form

    def set_status(self, session_id: str, form_id: str, status: str) -> None:
        for form in self.forms.get(session_id, []):
            if form.get("id") == form_id:
                form["status"] = status

    def start(self):
        api = self

        class _Server(socketserver.UnixStreamServer):
            def get_request(self):
                request, _address = super().get_request()
                return request, ("unix", 0)

        self.server = _Server(str(self.socket_path),
                              _FakeQuestionHandler)
        self.server.fake = api
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=2)
        self.tmp.cleanup()


def write_state(root: Path, missions: dict, **extra) -> None:
    (root / "dispatcher").mkdir(parents=True, exist_ok=True)
    state = {"missions": missions, "evaluations": [], "model_limits": {}}
    state.update(extra)
    (root / "dispatcher" / "state.json").write_text(
        json.dumps(state), encoding="utf-8")


def write_endpoint(root: Path, api: FakeQuestionAPI) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "endpoint.json").write_text(
        json.dumps({"endpoint": f"unix://{api.socket_path}"}),
        encoding="utf-8")


class QuestionBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "state"
        self.api = FakeQuestionAPI().start()
        self.addCleanup(self.api.stop)
        write_endpoint(self.root, self.api)

    def active_mission(self, mission_id="MISS-Q-001",
                       session_id="ses_q1", worktree=None,
                       cycle_id="BL-096-ciclo-1", state="RUNNING"):
        return {
            "mission_id": mission_id, "agent": "B",
            "state": state, "attempt": 1, "session_id": session_id,
            "worktree": worktree or str(self.root / "worktrees" / "worker-1"),
            "coordinator": {"cycle_id": cycle_id, "item_id": "BL-096",
                            "stage": "correcao", "step": 1},
            "model": {"ref": "opencode/hy4-flash-free"},
            "task_type": "correcao-produto",
        }

    def test_collect_pending_questions_and_first_seen_and_reply(self):
        self.api.add_form("ses_q1")
        write_state(self.root, {"MISS-Q-001": self.active_mission()})
        now = datetime.datetime(2026, 12, 30, 12, 0,
                                tzinfo=datetime.timezone.utc)
        pending = bridge.collect_pending_questions(self.root, now=now)
        self.assertEqual(len(pending), 1)
        question = pending[0]
        self.assertEqual(question["mission_id"], "MISS-Q-001")
        self.assertEqual(question["session_id"], "ses_q1")
        self.assertEqual(question["form_id"], "f1")
        self.assertEqual(question["title"], "Qual caminho seguir?")
        self.assertEqual(question["fields"][0]["id"], "q0")
        self.assertEqual(question["fields"][0]["type"], "multiselect")
        self.assertEqual(question["fields"][0]["options"][0]["value"], "opt_a")
        waits_path = self.root / "question-waits.json"
        self.assertTrue(waits_path.is_file())
        self.assertEqual(waits_path.stat().st_mode & 0o777, 0o600)
        stored = json.loads(waits_path.read_text())
        self.assertIn("ses_q1:f1", stored)
        first_seen = stored["ses_q1:f1"]["first_seen"]
        later = bridge.collect_pending_questions(
            self.root, now=now + datetime.timedelta(seconds=120))
        self.assertEqual(later[0]["first_seen"], first_seen)
        self.assertEqual(later[0]["age_seconds"], 120.0)
        # Repetição na listagem não duplica.
        self.assertEqual(len(bridge.collect_pending_questions(self.root)), 1)

        detail = bridge.session_form_detail(self.root, "ses_q1", "f1")
        validation = bridge.validate_answer(
            detail, {"q0": ["opt_a", "Outra"], "q1": "detalhe"})
        self.assertTrue(validation["ok"], validation)
        self.assertEqual(validation["answer"]["q0"], ["opt_a", "Outra"])
        response = bridge.reply_form(
            self.root, "ses_q1", "f1", validation["answer"])
        self.assertIn("data", response)
        self.assertEqual(self.api.replies[-1]["body"],
                         {"answer": {"q0": ["opt_a", "Outra"],
                                     "q1": "detalhe"}})
        self.assertEqual(
            bridge.collect_pending_questions(self.root), [])
        self.assertNotIn("ses_q1:f1",
                         json.loads(waits_path.read_text()),
                         ) if waits_path.exists() else None

    def test_validate_answer_enforces_keys_and_types(self):
        detail = {"fields": [
            {"id": "q0", "type": "multiselect",
             "options": ["a", "b"]},
            {"id": "q1", "type": "string"},
            {"id": "q2", "type": "number"},
            {"id": "q3", "type": "boolean"},
        ]}
        ok = bridge.validate_answer(
            detail, {"q0": ["a"], "q1": "texto",
                     "q2": 3, "q3": True})
        self.assertTrue(ok["ok"], ok)
        self.assertFalse(bridge.validate_answer(
            detail, {"q0": ["c"], "q1": "x", "q2": 1, "q3": False})["ok"])
        self.assertFalse(bridge.validate_answer(
            detail, {"q0": "a", "q1": "x", "q2": 1, "q3": False})["ok"])
        self.assertFalse(bridge.validate_answer(
            detail, {"q0": ["a"], "q2": 1, "q3": False})["ok"])
        self.assertFalse(bridge.validate_answer(
            detail, {"q0": ["a"], "q1": "x", "q2": "1",
                     "q3": False})["ok"])
        self.assertFalse(bridge.validate_answer(
            detail, {"q0": ["a"], "q1": "x", "q2": 1, "q3": 1})["ok"])
        self.assertFalse(bridge.validate_answer(
            detail, {"q0": ["a"], "q1": "x", "q2": 1, "q3": False,
                     "q9": "extra"})["ok"])

    def test_timeout_interrupts_and_closes_only_mission_seat(self):
        self.api.add_form("ses_q1")
        mission1 = self.active_mission(
            worktree=str(self.root / "worktrees" / "worker-1"),
            cycle_id="C1")
        mission2 = self.active_mission(
            mission_id="MISS-Q-002", session_id="ses_q2",
            worktree=str(self.root / "worktrees" / "worker-2"),
            cycle_id="C2")
        write_state(self.root, {"MISS-Q-001": mission1,
                                "MISS-Q-002": mission2})
        leases_dir = self.root / "worktrees"
        leases_dir.mkdir(parents=True)
        leases_path = leases_dir / "seat-leases.json"
        leases_path.write_text(json.dumps({
            "worker-1": {"cycle_id": "C1", "worktree": mission1["worktree"]},
            "worker-2": {"cycle_id": "C2", "worktree": mission2["worktree"]},
        }))
        t0 = datetime.datetime(2026, 12, 30, 12, 0,
                               tzinfo=datetime.timezone.utc)
        bridge.collect_pending_questions(self.root, now=t0)
        before = bridge.expire_questions(
            self.root, 900, now=t0 + datetime.timedelta(seconds=10))
        self.assertEqual(before, [])
        self.assertEqual(self.api.interrupts, [])

        class _CloseClient:
            def request(self, method, path, body=None):
                if path == "/api/session/ses_q1":
                    return 200, {"data": {
                        "id": "ses_q1",
                        "model": {"providerID": "opencode",
                                  "id": "hy4-flash-free"},
                        "permissions": [], "time": {}, "tokens": {}}}
                if path.startswith("/api/session/ses_q1/permission"):
                    return 200, {"data": []}
                if path.startswith("/api/session/ses_q1/message"):
                    return 200, {"data": []}
                return 404, {"error": "not found"}

        def close_mission(root, mission_id, reason):
            return disp.close_unknown(
                _CloseClient(),
                state_path=str(Path(root) / "dispatcher" / "state.json"),
                mission_id=mission_id, reason=reason)

        expired = bridge.expire_questions(
            self.root, 900, now=t0 + datetime.timedelta(seconds=901),
            close_mission=close_mission)
        self.assertEqual(len(expired), 1, expired)
        outcome = expired[0]
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(outcome["interrupted"])
        self.assertEqual(self.api.interrupts, ["ses_q1"])
        self.assertIn("question-timeout-", outcome["escalation_file"])
        escalation = json.loads(Path(outcome["escalation_file"]).read_text())
        self.assertEqual(escalation["action"], "question_timeout")
        self.assertEqual(escalation["mission_id"], "MISS-Q-001")
        self.assertEqual(escalation["form_id"], "f1")
        state = json.loads(
            (self.root / "dispatcher" / "state.json").read_text())
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"],
                         "CLOSED_UNKNOWN")
        self.assertEqual(state["missions"]["MISS-Q-002"]["state"], "RUNNING")
        self.assertTrue(any(e.get("mission_id") == "MISS-Q-001"
                            for e in state.get("evaluations", [])))
        leases = json.loads(leases_path.read_text())
        self.assertNotIn("worker-1", leases)
        self.assertIn("worker-2", leases)
        waits = json.loads(
            (self.root / "question-waits.json").read_text())
        self.assertNotIn("ses_q1:f1", waits)
        self.assertEqual(self.api.replies, [])

    def test_timeout_close_failure_preserves_first_seen_and_retries(self):
        self.api.add_form("ses_q1")
        mission = self.active_mission(
            worktree=str(self.root / "worktrees" / "worker-1"),
            cycle_id="C1")
        write_state(self.root, {"MISS-Q-001": mission})
        t0 = datetime.datetime(2026, 12, 30, 12, 0,
                               tzinfo=datetime.timezone.utc)
        bridge.collect_pending_questions(self.root, now=t0)
        waits_path = self.root / "question-waits.json"
        first_seen = json.loads(waits_path.read_text())[
            "ses_q1:f1"]["first_seen"]

        def failing_close(root, mission_id, reason):
            raise RuntimeError("falha simulada no close-unknown")

        failed = bridge.expire_questions(
            self.root, 900, now=t0 + datetime.timedelta(seconds=901),
            close_mission=failing_close)
        self.assertEqual(len(failed), 1)
        self.assertFalse(failed[0]["ok"])
        self.assertTrue(any("close_unknown" in err
                            for err in failed[0]["errors"]))
        # first_seen preservado para o próximo ciclo retentar o timeout.
        stored = json.loads(waits_path.read_text())
        self.assertIn("ses_q1:f1", stored)
        self.assertEqual(stored["ses_q1:f1"]["first_seen"], first_seen)
        state = json.loads(
            (self.root / "dispatcher" / "state.json").read_text())
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"], "RUNNING")

        class _CloseClient:
            def request(self, method, path, body=None):
                if path == "/api/session/ses_q1":
                    return 200, {"data": {
                        "id": "ses_q1",
                        "model": {"providerID": "opencode",
                                  "id": "hy4-flash-free"},
                        "permissions": [], "time": {}, "tokens": {}}}
                if path.startswith("/api/session/ses_q1/permission"):
                    return 200, {"data": []}
                if path.startswith("/api/session/ses_q1/message"):
                    return 200, {"data": []}
                return 404, {"error": "not found"}

        def close_mission(root, mission_id, reason):
            return disp.close_unknown(
                _CloseClient(),
                state_path=str(Path(root) / "dispatcher" / "state.json"),
                mission_id=mission_id, reason=reason)

        # Segunda tentativa não espera uma nova janela: o first_seen
        # original foi preservado.
        retried = bridge.expire_questions(
            self.root, 900, now=t0 + datetime.timedelta(seconds=902),
            close_mission=close_mission)
        self.assertEqual(len(retried), 1, retried)
        self.assertTrue(retried[0]["ok"], retried)
        self.assertEqual(
            json.loads(waits_path.read_text()).get("ses_q1:f1"), None)
        state = json.loads(
            (self.root / "dispatcher" / "state.json").read_text())
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"],
                         "CLOSED_UNKNOWN")

    def test_answered_or_inactive_missions_do_not_escalate(self):
        self.api.add_form("ses_q1")
        write_state(self.root, {"MISS-Q-001": self.active_mission()})
        self.api.set_status("ses_q1", "f1", "answered")
        self.assertEqual(bridge.collect_pending_questions(self.root), [])
        self.api.set_status("ses_q1", "f1", "pending")
        write_state(self.root, {"MISS-Q-001": self.active_mission(
            state="CLOSED_UNKNOWN")})
        self.assertEqual(bridge.collect_pending_questions(self.root), [])
        # Form ausente na instância também remove a pendência.
        write_state(self.root, {"MISS-Q-001": self.active_mission()})
        self.api.forms["ses_q1"] = []
        self.assertEqual(bridge.collect_pending_questions(self.root), [])

    def test_question_forbid_policy_in_dispatcher(self):
        worktree = self.root / "wt"
        (worktree / "docs" / "operations").mkdir(parents=True, exist_ok=True)
        (worktree / disp.KERNEL_REL).write_text("# Kernel\n",
                                                encoding="utf-8")
        mission = disp.validate_mission({
            "mission_id": "MISS-Q-002", "agent": "A",
            "worktree": str(worktree),
            "scope": "somente leitura", "instructions": "Leia.",
            "task_type": "docs", "authorization_reference": "auto10",
            "paths": ["docs/operations/DISPATCHER.md"],
            "question_policy": "forbid",
        })
        self.assertEqual(mission["question_policy"], "forbid")
        policy = disp.permission_policy(mission)
        self.assertFalse(any(rule["action"] == "question"
                             and rule["effect"] == "allow"
                             for rule in policy))
        self.assertEqual(policy[-1], {"action": "question",
                                      "resource": "*", "effect": "deny"})
        declared = disp.validate_mission({
            "mission_id": "MISS-Q-004", "agent": "A",
            "worktree": str(worktree),
            "scope": "declarado", "instructions": "Leia.",
            "task_type": "docs", "authorization_reference": "auto10",
            "paths": ["docs/operations/DISPATCHER.md"],
            "question_policy": "forbid",
            "permission_profile": "declared",
            "permissions": [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "question", "resource": "*", "effect": "allow"},
                {"action": "read", "resource": "docs/operations/DISPATCHER.md",
                 "effect": "allow"},
            ],
        })
        declared_policy = disp.permission_policy(declared)
        self.assertFalse(any(rule["action"] == "question"
                             and rule["effect"] == "allow"
                             for rule in declared_policy))
        self.assertEqual(declared_policy[-1], {
            "action": "question", "resource": "*", "effect": "deny"})
        defaulted = disp.validate_mission({
            "mission_id": "MISS-Q-005", "agent": "A",
            "worktree": str(worktree),
            "scope": "somente leitura", "instructions": "Leia.",
            "task_type": "docs", "authorization_reference": "auto10",
            "paths": ["docs/operations/DISPATCHER.md"],
        })
        self.assertEqual(defaulted["question_policy"], "forbid")
        default_policy = disp.permission_policy(defaulted)
        self.assertFalse(any(rule["action"] == "question"
                             and rule["effect"] == "allow"
                             for rule in default_policy))
        self.assertEqual(default_policy[-1], {
            "action": "question", "resource": "*", "effect": "deny"})
        with self.assertRaises(disp.DispatchError):
            disp.validate_mission({
                "mission_id": "MISS-Q-006", "agent": "A",
                "worktree": str(worktree),
                "scope": "x", "instructions": "x", "task_type": "docs",
                "authorization_reference": "auto10",
                "question_policy": "forbid",
                "question_auto_answer": "bounded",
            })
        with self.assertRaises(disp.DispatchError):
            disp.validate_mission({
                "mission_id": "MISS-Q-003", "agent": "A",
                "worktree": str(self.root),
                "scope": "x", "instructions": "x", "task_type": "docs",
                "authorization_reference": "auto10",
                "question_policy": "talvez",
            })


if __name__ == "__main__":
    unittest.main()
