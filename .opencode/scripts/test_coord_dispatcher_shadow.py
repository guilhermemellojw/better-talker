#!/usr/bin/env python3
"""Testes host-only do serviço sombra (Fase 1, D-016), sem rede real."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_dispatcher_shadow as shadow  # noqa: E402
from test_coord_dispatcher import CATALOG, FakeClient  # noqa: E402

MISSION = {
    "mission_id": "MISS-SOMBRA-001",
    "agent": "A",
    "worktree": "/tmp",
    "scope": "somente leitura",
    "instructions": "Leia o kernel.",
    "task_type": "docs",
    "paths": ["docs/operations/DISPATCHER.md"],
    "authorization_reference": "fase1-sombra-teste",
}


class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.queue = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.queue)
        with open(os.path.join(self.queue, "101.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(MISSION, handle)
        worktree = os.path.join(self.tmp.name, "wt")
        os.makedirs(os.path.join(worktree, "docs", "operations"))
        with open(os.path.join(worktree, disp.KERNEL_REL), "w") as fh:
            fh.write("# kernel de teste\n")
        mission = dict(MISSION, worktree=worktree)
        with open(os.path.join(self.queue, "101.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(mission, handle)
        self.state = os.path.join(self.tmp.name, "state.json")
        self.cred = os.path.join(self.tmp.name, "cred")
        with open(self.cred, "w", encoding="utf-8") as handle:
            handle.write("senha-de-teste\n")
        os.chmod(self.cred, 0o600)
        self.clients = []

    def factory(self, endpoint, password):
        self.assertEqual(password, "senha-de-teste")
        client = FakeClient(catalog=CATALOG)
        client.endpoint = endpoint
        self.clients.append(client)
        return client

    def cycle(self, **kwargs):
        kwargs.setdefault("queue_dir", self.queue)
        kwargs.setdefault("state_path", self.state)
        kwargs.setdefault("endpoint", "http://127.0.0.1:42623")
        kwargs.setdefault("credential_file", self.cred)
        kwargs.setdefault("client_factory", self.factory)
        return shadow.shadow_cycle(**kwargs)

    def test_cycle_is_dry_run_without_posts(self):
        result = self.cycle()
        self.assertEqual(result["mode"], "shadow")
        self.assertEqual(result["posts"], 0)
        self.assertFalse(result["paused"])
        self.assertEqual(result["mission"]["mission_id"],
                         "MISS-SOMBRA-001")
        self.assertEqual(self.clients[0].posts(), [])

    def test_paused_file_skips_cycle(self):
        with open(shadow.paused_path(self.state), "w") as handle:
            handle.write("pausado pelo mantenedor\n")
        result = self.cycle()
        self.assertTrue(result["paused"])
        self.assertEqual(self.clients, [])

    def test_credential_file_must_be_0600(self):
        os.chmod(self.cred, 0o644)
        with self.assertRaises(disp.DispatchError):
            shadow.read_credential(credential_file=self.cred)

    def test_credential_from_systemd_directory(self):
        cred_dir = os.path.join(self.tmp.name, "creds")
        os.makedirs(cred_dir)
        path = os.path.join(cred_dir, shadow.CREDENTIAL_NAME)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("do-systemd\n")
        os.chmod(path, stat.S_IRUSR)
        password = shadow.read_credential(
            environ={"CREDENTIALS_DIRECTORY": cred_dir})
        self.assertEqual(password, "do-systemd")

    def test_missing_credential_blocks(self):
        with self.assertRaises(disp.DispatchError):
            shadow.read_credential(environ={})

    def test_endpoint_file_json_and_plain_reread(self):
        path = os.path.join(self.tmp.name, "endpoint.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"endpoint": "http://127.0.0.1:11111"}, handle)
        self.assertEqual(shadow.read_endpoint(endpoint_file=path),
                         "http://127.0.0.1:11111")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("http://127.0.0.1:22222\n")
        self.assertEqual(shadow.read_endpoint(endpoint_file=path),
                         "http://127.0.0.1:22222")

    def test_endpoint_file_missing_blocks(self):
        with self.assertRaises(disp.DispatchError):
            shadow.read_endpoint(
                endpoint_file=os.path.join(self.tmp.name, "nada.json"))

    def test_loop_logs_only_on_change_and_never_posts(self):
        logs = []
        shadow.run_loop(
            interval_seconds=0.01, max_cycles=3,
            sleep=lambda seconds: None, log=logs.append,
            queue_dir=self.queue, state_path=self.state,
            endpoint="http://127.0.0.1:42623",
            credential_file=self.cred, client_factory=self.factory)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["posts"], 0)
        for client in self.clients:
            self.assertEqual(client.posts(), [])

    def test_loop_blocked_cycle_logs_reason_without_password(self):
        logs = []
        shadow.run_loop(
            interval_seconds=0.01, max_cycles=1,
            sleep=lambda seconds: None, log=logs.append,
            queue_dir=self.queue, state_path=self.state,
            endpoint_file=os.path.join(self.tmp.name, "nada.json"),
            credential_file=self.cred, client_factory=self.factory)
        self.assertTrue(logs[0]["blocked"])
        self.assertNotIn("senha-de-teste", json.dumps(logs))


if __name__ == "__main__":
    unittest.main()
