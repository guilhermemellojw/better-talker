#!/usr/bin/env python3
"""Testes host-only do watcher de estado e SSE (S1).

Usa ``socket.socketpair()`` (AF_UNIX) para exercitar o Handler real sem
abrir nenhum socket TCP: compatível com a guarda de rede host-only do CI
(`ci_netguard/sitecustomize.py`).
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_panel  # noqa: E402
import coord_panel_stream as stream  # noqa: E402

HOST = "127.0.0.1:8765"
CSP = ("default-src 'self'; connect-src 'self'; script-src 'self'; "
       "style-src 'self'; img-src 'self' data:; frame-ancestors 'none'")


class _FakeServer:
    server_address = ("127.0.0.1", 8765)
    server_name = "127.0.0.1"
    server_port = 8765


class _PairHandler(coord_panel.Handler):
    """Instancia o Handler sem disparar handle() no construtor."""

    def __init__(self, request, client_address, server):
        self.request = request
        self.client_address = client_address
        self.server = server
        self.setup()


def read_headers(sock: socket.socket, buf: bytes = b""
                 ) -> tuple[str, bytes]:
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise AssertionError("conexão fechada antes dos headers")
        buf += chunk
    head, rest = buf.split(b"\r\n\r\n", 1)
    return head.decode("latin1"), rest


def parse_events(data: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in data.split("\n\n"):
        if not block.strip() or block.startswith(":"):
            continue
        name = ""
        payload = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:].strip()
            elif line.startswith("data: "):
                payload = line[6:]
        if name and payload:
            events.append((name, json.loads(payload)))
    return events


def read_chunk(buf: bytes, sock: socket.socket
               ) -> tuple[str | None, bytes]:
    while b"\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise AssertionError("conexão fechada antes do tamanho do chunk")
        buf += chunk
    size_line, buf = buf.split(b"\r\n", 1)
    size = int(size_line.split(b";", 1)[0].strip(), 16)
    if size == 0:
        return None, buf
    while len(buf) < size + 2:
        chunk = sock.recv(4096)
        if not chunk:
            raise AssertionError("conexão fechada no meio do chunk")
        buf += chunk
    return buf[:size].decode("utf-8"), buf[size + 2:]


class StateWatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "dispatcher").mkdir()
        (self.root / "queue").mkdir()
        self.watcher = stream.StateWatcher(
            self.root, interval_seconds=0.05, ping_seconds=0.15)
        self.addCleanup(self.watcher.stop)

    def test_digest_changes_on_state_file_and_broadcasts(self):
        q = self.watcher.subscribe()
        hello_digest = self.watcher.hello_payload()["digest"]
        self.assertEqual(len(hello_digest), 64)
        (self.root / "dispatcher" / "state.json").write_text(
            '{"missions": {}}', encoding="utf-8")
        frames = []
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not frames:
            try:
                frames.append(q.get(timeout=0.2))
            except Exception:
                pass
        self.assertTrue(frames, "nenhum evento state recebido")
        name, payload = parse_events(frames[0])[0]
        self.assertEqual(name, "state")
        self.assertNotEqual(payload["digest"], hello_digest)
        self.assertIn("dispatcher/state.json", payload["changed"])
        self.watcher.unsubscribe(q)

    def test_ping_event(self):
        q = self.watcher.subscribe()
        got = []
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                frame = q.get(timeout=0.2)
            except Exception:
                continue
            if frame and "event: ping" in frame:
                got = parse_events(frame)
                break
        self.assertTrue(got)
        self.assertEqual(got[0][0], "ping")
        self.watcher.unsubscribe(q)

    def test_slow_subscriber_is_disconnected(self):
        q = self.watcher.subscribe()
        for i in range(5):
            self.watcher.broadcast("state", {"digest": str(i),
                                             "changed": [], "at": "now"})
        sentinel = q.get_nowait()
        self.assertIsNone(sentinel)
        self.assertEqual(self.watcher.subscriber_count(), 0)


class PanelSSETest(unittest.TestCase):
    @staticmethod
    def _invariant_hash(state_dir: Path, name: str) -> str | None:
        """Hash do estado real quando existir; None em CI isolado/limpo."""
        path = state_dir / "dispatcher" / name
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            return None

    @classmethod
    def setUpClass(cls):
        cls.real_state_dir = coord_panel.STATE_DIR
        cls.auto_sha = cls._invariant_hash(cls.real_state_dir, "auto.json")
        cls.state_sha = cls._invariant_hash(cls.real_state_dir, "state.json")

    @classmethod
    def tearDownClass(cls):
        coord_panel.STATE_DIR = cls.real_state_dir
        coord_panel._reset_state_watcher()
        for name, before in (("auto.json", cls.auto_sha),
                             ("state.json", cls.state_sha)):
            if before is None:
                continue
            after = cls._invariant_hash(cls.real_state_dir, name)
            assert after == before, f"{name} mutado por teste S1"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "dispatcher").mkdir()
        (self.root / "queue").mkdir()
        (self.root / "results").mkdir()
        (self.root / "proposals").mkdir()
        (self.root / "approvals.jsonl").write_text("", encoding="utf-8")
        coord_panel.STATE_DIR = self.root
        coord_panel._reset_state_watcher()
        self.peers: list[socket.socket] = []
        self.handlers: list[tuple[threading.Thread, socket.socket]] = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for peer in self.peers:
            try:
                peer.close()
            except OSError:
                pass
        for thread, handler_sock in self.handlers:
            try:
                handler_sock.close()
            except OSError:
                pass
            thread.join(timeout=1.0)
        coord_panel._reset_state_watcher()
        coord_panel.STATE_DIR = self.real_state_dir

    def _raw(self, method: str, path: str, *,
             host: str = HOST, origin: str | None = None,
             body: str = "") -> tuple[socket.socket, str, bytes]:
        handler_sock, peer = socket.socketpair()
        self.peers.append(peer)
        handler = _PairHandler(
            handler_sock, ("127.0.0.1", 8765), _FakeServer())

        def run():
            try:
                handler.handle()
            finally:
                try:
                    handler.finish()
                except OSError:
                    pass

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.handlers.append((thread, handler_sock))
        req = f"{method} {path} HTTP/1.1\r\nHost: {host}\r\n"
        if origin:
            req += f"Origin: {origin}\r\n"
        if body:
            req += f"Content-Length: {len(body.encode())}\r\n"
        req += "\r\n" + body
        peer.sendall(req.encode())
        head, buf = read_headers(peer)
        return peer, head, buf

    def _read_body(self, peer: socket.socket, head: str, buf: bytes) -> bytes:
        length = 0
        for line in head.splitlines()[1:]:
            if line.lower().startswith("content-length:"):
                length = int(line.split(":", 1)[1].strip())
        while len(buf) < length:
            chunk = peer.recv(4096)
            if not chunk:
                break
            buf += chunk
        return buf[:length]

    def test_sse_handshake_headers_hello_and_state(self):
        peer, head, buf = self._raw("GET", "/api/events")
        status = head.splitlines()[0]
        self.assertIn("200", status)
        lowered = head.lower()
        for expected in (
                "content-type: text/event-stream; charset=utf-8",
                "cache-control: no-store",
                "connection: keep-alive",
                "x-accel-buffering: no",
                "x-content-type-options: nosniff",
                "transfer-encoding: chunked"):
            self.assertIn(expected, lowered, head)
        self.assertNotIn("content-length:", lowered)
        self.assertIn(CSP, head)
        frame, buf = read_chunk(buf, peer)
        events = parse_events(frame or "")
        self.assertEqual(events[0][0], "hello")
        self.assertEqual(len(events[0][1]["digest"]), 64)
        self.assertEqual(set(events[0][1]), {"digest", "changed", "at"})
        self.assertEqual(events[0][1]["changed"], [])
        (self.root / "dispatcher" / "state.json").write_text(
            '{"missions": {"M": {"state": "RUNNING"}}}', encoding="utf-8")
        deadline = time.monotonic() + 3.0
        state_event = None
        while time.monotonic() < deadline:
            frame, buf = read_chunk(buf, peer)
            if frame is None:
                break
            found = parse_events(frame)
            if found and found[0][0] == "state":
                state_event = found[0][1]
                break
        self.assertIsNotNone(state_event, "sem event: state")
        self.assertNotEqual(state_event["digest"], events[0][1]["digest"])
        self.assertIn("dispatcher/state.json", state_event["changed"])
        peer.close()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and (
                coord_panel._SSE_ACTIVE or
                coord_panel._get_state_watcher().subscriber_count()):
            time.sleep(0.05)
        self.assertEqual(coord_panel._SSE_ACTIVE, 0)
        self.assertEqual(
            coord_panel._get_state_watcher().subscriber_count(), 0)

    def test_host_and_origin_negative(self):
        peer, head, buf = self._raw(
            "GET", "/api/events", host="evil.example:8765")
        self.assertIn("403", head.splitlines()[0])
        body = self._read_body(peer, head, buf)
        self.assertEqual(json.loads(body)["ok"], False)
        peer, head, buf = self._raw("GET", "/api/events", origin="null")
        self.assertIn("403", head.splitlines()[0])
        self.assertEqual(json.loads(self._read_body(peer, head, buf))["ok"],
                         False)

    def test_client_cap_and_non_blocking_scene(self):
        streams = []
        for _ in range(4):
            peer, head, buf = self._raw("GET", "/api/events")
            self.assertIn("200", head.splitlines()[0])
            read_chunk(buf, peer)  # hello
            streams.append(peer)
        self.assertEqual(coord_panel._SSE_ACTIVE, 4)
        peer503, head, buf = self._raw("GET", "/api/events")
        self.assertIn("503", head.splitlines()[0])
        self.assertIn("retry-after: 5", head.lower())
        body = json.loads(self._read_body(peer503, head, buf))
        self.assertFalse(body["ok"])
        # um cliente SSE aberto não bloqueia /api/scene
        scene_peer, scene_head, scene_buf = self._raw(
            "GET", "/api/scene?project=better-talker")
        self.assertIn("200", scene_head.splitlines()[0])
        scene = json.loads(
            self._read_body(scene_peer, scene_head, scene_buf))
        self.assertIn("ok", scene)
        streams[0].close()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and coord_panel._SSE_ACTIVE > 3:
            time.sleep(0.05)
        new_peer, head, buf = self._raw("GET", "/api/events")
        self.assertIn("200", head.splitlines()[0])
        read_chunk(buf, new_peer)

    def test_http11_content_length_on_non_sse_routes(self):
        for path in ("/api/scene?project=better-talker",
                     "/static/v2/v2.js", "/central", "/hoje", "/agentes",
                     "/pagina-inexistente"):
            peer, head, buf = self._raw("GET", path)
            self.assertIn("HTTP/1.1", head.splitlines()[0], path)
            self.assertIn("content-length:", head.lower(), path)
            body = self._read_body(peer, head, buf)
            if " 302 " in head.splitlines()[0]:
                self.assertEqual(body, b"")
            else:
                self.assertEqual(len(body),
                                 int([ln for ln in head.splitlines()[1:]
                                      if ln.lower().startswith(
                                          "content-length:")][0]
                                     .split(":", 1)[1].strip()), path)
        peer, head, buf = self._raw("POST", "/rota-inexistente")
        self.assertIn("404", head.splitlines()[0])
        self.assertIn("content-length: 0", head.lower())
        self.assertEqual(self._read_body(peer, head, buf), b"")


if __name__ == "__main__":
    unittest.main()
