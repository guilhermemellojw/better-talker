#!/usr/bin/env python3
"""Testes host-only da prova P1.2 com cliente falso (sem rede)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_prova_p12 as prova  # noqa: E402

LOCATION = "/repo"
CATALOG = {"data": [{
    "providerID": "opencode", "modelID": "hy4-flash-free",
    "cost": [{"input": 0, "output": 0, "cache": {"read": 0, "write": 0}}],
    "capabilities": {"toolcall": True}, "enabled": True, "status": "active",
    "limit": {"context": 1048576}, "variants": [{"id": "none"}],
}]}
SNAPSHOT = {"pool": [{"ref": "opencode/hy4-flash-free",
                      "context_window_tokens": 1048576}]}


class FakeClient:
    endpoint = "http://127.0.0.1:42623"

    def __init__(self, *, model_id="hy4-flash-free", cost=0,
                 prompt_status=202, fail_create=False):
        self.calls = []
        self.model_id = model_id
        self.cost = cost
        self.prompt_status = prompt_status
        self.fail_create = fail_create
        self.created = False
        self.prompted = False

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/info":
            return 200, {"version": "2.3.2", "pid": 7,
                         "urls": [self.endpoint], "hostname": "fedora"}
        if method == "GET" and path == "/api/model":
            return 200, CATALOG
        if method == "POST" and path == "/api/session":
            if self.fail_create:
                raise TimeoutError("simulado")
            self.created = True
            return 201, {"data": self._session()}
        if method == "GET" and path == "/api/session/ses_p12":
            return 200, {"data": self._session()}
        if method == "GET" and path.endswith("/permission"):
            return 200, {"data": []}
        if method == "POST" and path.endswith("/prompt"):
            self.prompted = True
            return self.prompt_status, {"data": {"id": body["id"]}}
        if method == "GET" and "/message" in path:
            if not self.prompted:
                return 200, {"data": []}
            return 200, {"data": [{
                "id": "msg_resp", "type": "assistant",
                "content": [{"type": "text",
                             "text": "P12-RESULTADO\n1. Autorização"}]}]}
        return 404, {"error": "not_found"}

    def _session(self):
        return {
            "id": "ses_p12", "agent": "build",
            "model": {"providerID": "opencode", "id": self.model_id,
                      "variant": "none"},
            "location": {"directory": LOCATION},
            "permissions": prova.permission_policy(LOCATION),
            "cost": self.cost, "tokens": {"input": 0, "output": 0},
            "time": {"created": 1, "updated": 1},
        }


class ProvaP12Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "prova.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _execute(self, client):
        return prova.execute(
            client, snapshot=SNAPSHOT, location=LOCATION,
            state_path=self.state, authorization_reference="P1.2-2026-12-26",
            sleep=lambda _: None, poll_seconds=0, timeout_seconds=10)

    def test_preflight_somente_leitura(self):
        client = FakeClient()
        result = prova.preflight(client, snapshot=SNAPSHOT)
        self.assertEqual(result["posts"], 0)
        self.assertTrue(all(m == "GET" for m, _, _ in client.calls))
        self.assertEqual(result["model"]["context_window_tokens"], 1048576)

    def test_fluxo_completo_uma_criacao_um_prompt(self):
        client = FakeClient()
        result = self._execute(client)
        self.assertEqual(result["state"], "COMPLETED")
        posts = [(m, p) for m, p, _ in client.calls if m == "POST"]
        self.assertEqual(posts, [("POST", "/api/session"),
                                 ("POST", "/api/session/ses_p12/prompt")])
        self.assertIn("P12-RESULTADO", result["result"]["text"])
        self.assertEqual(result["evidence_final"]["cost"], 0)
        with open(self.state, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(state["state"], "COMPLETED")
        self.assertEqual(oct(os.stat(self.state).st_mode)[-3:], "600")

    def test_estado_existente_bloqueia_reenvio(self):
        self._execute(FakeClient())
        client = FakeClient()
        with self.assertRaises(prova.ProvaError):
            self._execute(client)
        self.assertEqual(client.calls, [])

    def test_modelo_divergente_nao_envia_prompt(self):
        client = FakeClient(model_id="outro-free")
        with self.assertRaises(prova.ProvaError):
            self._execute(client)
        self.assertFalse(client.prompted)

    def test_custo_nao_zero_nao_envia_prompt(self):
        client = FakeClient(cost=0.5)
        with self.assertRaises(prova.ProvaError):
            self._execute(client)
        self.assertFalse(client.prompted)

    def test_criacao_indeterminada_vira_unknown(self):
        client = FakeClient(fail_create=True)
        with self.assertRaises(prova.ProvaError):
            self._execute(client)
        with open(self.state, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["state"], "UNKNOWN")

    def test_prompt_sem_confirmacao_vira_unknown(self):
        client = FakeClient(prompt_status=500)
        with self.assertRaises(prova.ProvaError):
            self._execute(client)
        with open(self.state, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(state["state"], "UNKNOWN")
        self.assertEqual(state["unknown_phase"], "prompt")

    def test_id_do_prompt_no_formato_da_api(self):
        import re
        for attempt in (1, 2):
            self.assertRegex(prova.prompt_request_id(attempt),
                             r"^msg_[0-9a-f]{32}$")
        self.assertNotEqual(prova.prompt_request_id(1),
                            prova.prompt_request_id(2))

    def test_erro_http_capturado_no_estado(self):
        client = FakeClient(prompt_status=400)
        orig = client.request
        def request(method, path, body=None):
            status, payload = orig(method, path, body)
            if path.endswith("/prompt"):
                return 400, {"_tag": "InvalidRequest",
                             "message": "id invalido"}
            return status, payload
        client.request = request
        with self.assertRaises(prova.ProvaError) as ctx:
            self._execute(client)
        self.assertIn("id invalido", str(ctx.exception))
        with open(self.state, encoding="utf-8") as handle:
            self.assertIn("InvalidRequest", json.load(handle)["http_error"])

    def _unknown_state(self):
        client = FakeClient(prompt_status=400)
        with self.assertRaises(prova.ProvaError):
            self._execute(client)
        return client

    def test_retomada_reusa_sessao_com_nova_autorizacao(self):
        self._unknown_state()
        client = FakeClient()
        client.created = True
        result = prova.resume(
            client, state_path=self.state,
            authorization_reference="P1.2-retomada-2026-12-26",
            sleep=lambda _: None, poll_seconds=0, timeout_seconds=10)
        self.assertEqual(result["state"], "COMPLETED")
        posts = [(m, p) for m, p, _ in client.calls if m == "POST"]
        self.assertEqual(posts, [("POST", "/api/session/ses_p12/prompt")])
        body = [b for m, _, b in client.calls if m == "POST"][0]
        self.assertEqual(body["id"], prova.prompt_request_id(2))

    def test_retomada_exige_autorizacao_nova_e_unica(self):
        self._unknown_state()
        with self.assertRaises(prova.ProvaError):
            prova.resume(FakeClient(), state_path=self.state,
                         authorization_reference="P1.2-2026-12-26")
        prova.resume(FakeClient(), state_path=self.state,
                     authorization_reference="nova-ref",
                     sleep=lambda _: None, poll_seconds=0,
                     timeout_seconds=10)
        with self.assertRaises(prova.ProvaError):
            prova.resume(FakeClient(), state_path=self.state,
                         authorization_reference="outra-ref")

    def test_modelo_ausente_do_snapshot_bloqueia(self):
        with self.assertRaises(prova.ProvaError):
            prova.preflight(FakeClient(), snapshot={"pool": []})

    def test_permissoes_negam_tudo_excepto_leitura_do_kernel(self):
        policy = prova.permission_policy(LOCATION)
        self.assertEqual(policy[0]["effect"], "deny")
        allows = {(r["action"], r["resource"]) for r in policy
                  if r["effect"] == "allow"}
        self.assertIn(("read", prova.KERNEL_REL), allows)
        self.assertNotIn(("read", "*"), allows)
        self.assertFalse(any(r["action"] in ("shell", "edit", "write")
                             and r["effect"] == "allow" for r in policy))


if __name__ == "__main__":
    unittest.main()
