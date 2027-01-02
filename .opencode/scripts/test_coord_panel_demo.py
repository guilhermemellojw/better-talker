#!/usr/bin/env python3
"""Testes host-only do modo demo (S5)."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys_path = str(Path(__file__).parent)
import sys
sys.path.insert(0, sys_path)

import coord_panel  # noqa: E402


class DemoModeTest(unittest.TestCase):
    def setUp(self):
        self.real_state = Path(tempfile.mkdtemp(prefix="bt-real-state-"))
        (self.real_state / "dispatcher").mkdir(parents=True, exist_ok=True)
        (self.real_state / "dispatcher" / "state.json").write_text(
            json.dumps({"missions": {}, "evaluations": [], "model_limits": {}}),
            encoding="utf-8")
        (self.real_state / "dispatcher" / "auto.json").write_text(
            json.dumps({"enabled": True, "watcher_auto_approve": False}),
            encoding="utf-8")
        self.before_hash_state = hashlib.sha256(
            (self.real_state / "dispatcher" / "state.json").read_bytes()).hexdigest()
        self.before_hash_auto = hashlib.sha256(
            (self.real_state / "dispatcher" / "auto.json").read_bytes()).hexdigest()
        self.before_files = sorted(str(p.relative_to(self.real_state))
                                   for p in self.real_state.rglob("*"))
        self.old_env_state = os.environ.get("BETTER_TALKER_STATE_DIR")
        os.environ["BETTER_TALKER_STATE_DIR"] = str(self.real_state)
        self.old_env_demo = os.environ.get("BETTER_TALKER_PANEL_DEMO")
        os.environ["BETTER_TALKER_PANEL_DEMO"] = "1"
        coord_panel._demo_prepare()
        self.demo_root = coord_panel.STATE_DIR
        # unix server
        self.tmp = Path(tempfile.mkdtemp())
        self.socket_path = self.tmp / "demo.sock"

        class _UnixHTTPServer(socketserver.UnixStreamServer):
            def get_request(self):
                request, _address = super().get_request()
                return request, ("unix", 0)

        self.server = _UnixHTTPServer(str(self.socket_path),
                                      coord_panel.Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        try:
            self.socket_path.unlink()
        except OSError:
            pass
        coord_panel.DEMO_MODE = False
        if self.old_env_state is None:
            os.environ.pop("BETTER_TALKER_STATE_DIR", None)
        else:
            os.environ["BETTER_TALKER_STATE_DIR"] = self.old_env_state
        if self.old_env_demo is None:
            os.environ.pop("BETTER_TALKER_PANEL_DEMO", None)
        else:
            os.environ["BETTER_TALKER_PANEL_DEMO"] = self.old_env_demo
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.real_state, ignore_errors=True)

    def _conn(self):
        import http.client
        socket_path = str(self.socket_path)

        class _U(http.client.HTTPConnection):
            def connect(self):
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(5)
                sock.connect(socket_path)
                self.sock = sock

        return _U("localhost", timeout=5)

    def get(self, path):
        conn = self._conn()
        try:
            conn.request("GET", path, headers={"Host": "localhost"})
            resp = conn.getresponse()
            return resp.status, resp.read().decode()
        finally:
            conn.close()

    def post(self, path, data=None):
        import urllib.parse
        conn = self._conn()
        try:
            body = urllib.parse.urlencode(data or {})
            conn.request("POST", path, body=body, headers={
                "Host": "localhost", "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded"})
            resp = conn.getresponse()
            return resp.status, resp.read().decode()
        finally:
            conn.close()

    def test_banner_all_routes(self):
        routes = ["/", "/chamados", "/missoes", "/arquivo", "/inteligencia",
                  "/central", "/offline"]
        for route in routes:
            status, body = self.get(route + "?project=better-talker")
            self.assertEqual(status, 200, route)
            self.assertIn("MODO DEMO — DADOS SIMULADOS", body, route)
            self.assertIn('data-demo="true"', body, route)

    def test_posts_blocked(self):
        for path in ["/pause", "/resume", "/approve", "/merge"]:
            status, body = self.post(path, {"project": "better-talker"})
            self.assertEqual(status, 403, path)
            payload = json.loads(body)
            self.assertFalse(payload["ok"])
            self.assertIn("demo", payload["error"])

    def test_events_503(self):
        status, body = self.get("/api/events")
        self.assertEqual(status, 503)
        payload = json.loads(body)
        self.assertFalse(payload["ok"])
        self.assertIn("demo", payload["reason"])

    def test_sw_partitioned(self):
        status, body = self.get("/sw.js")
        self.assertEqual(status, 200)
        self.assertIn("bt-panel-demo-", body)

    def test_real_state_untouched(self):
        after_hash_state = hashlib.sha256(
            (self.real_state / "dispatcher" / "state.json").read_bytes()).hexdigest()
        after_hash_auto = hashlib.sha256(
            (self.real_state / "dispatcher" / "auto.json").read_bytes()).hexdigest()
        after_files = sorted(str(p.relative_to(self.real_state))
                             for p in self.real_state.rglob("*"))
        self.assertEqual(after_hash_state, self.before_hash_state)
        self.assertEqual(after_hash_auto, self.before_hash_auto)
        self.assertEqual(after_files, self.before_files)

    def test_deterministic_digest(self):
        import subprocess
        env = dict(os.environ)
        env["BETTER_TALKER_PANEL_DEMO"] = "1"
        env.pop("BETTER_TALKER_STATE_DIR", None)
        out1 = subprocess.check_output(
            ["python3", str(Path(__file__).parent / "coord_panel.py"),
             "--demo", "--once"], env=env, text=True)
        out2 = subprocess.check_output(
            ["python3", str(Path(__file__).parent / "coord_panel.py"),
             "--demo", "--once"], env=env, text=True)
        self.assertEqual(
            hashlib.sha256(out1.encode()).hexdigest(),
            hashlib.sha256(out2.encode()).hexdigest())


if __name__ == "__main__":
    unittest.main()
