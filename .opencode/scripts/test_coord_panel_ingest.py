#!/usr/bin/env python3
"""Testes host-only da camada de ingest segura (S4)."""
from __future__ import annotations

import os
import sys
import unittest
from email.message import Message

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_panel_ingest as ing  # noqa: E402


class LoopbackTest(unittest.TestCase):
    def test_hosts_loopback_aceitos(self):
        for host in ("127.0.0.1:8765", "localhost:8765", "[::1]:8765"):
            result = ing.check_loopback_request({"Host": host}, port=8765)
            self.assertTrue(result.ok, (host, result))
            self.assertEqual(result.status, 200)

    def test_http_message_headers_de_basehttprequesthandler(self):
        headers = Message()
        headers["Host"] = "127.0.0.1:8765"
        headers["Origin"] = "http://127.0.0.1:8765"
        self.assertTrue(ing.check_loopback_request(headers, port=8765).ok)
        headers["x-bt-panel-token"] = "tok"
        self.assertTrue(ing.check_token(headers, "tok").ok)

    def test_host_ausente_e_invalido(self):
        missing = ing.check_loopback_request({}, port=8765)
        self.assertFalse(missing.ok)
        self.assertEqual(missing.status, 400)
        for host in ("example.com:8765", "127.0.0.1:9999",
                     "127.0.0.1:8765/evil", "user@127.0.0.1:8765"):
            result = ing.check_loopback_request({"Host": host}, port=8765)
            self.assertFalse(result.ok, host)
            self.assertEqual(result.status, 403)

    def test_origin_allow_list(self):
        base = {"Host": "127.0.0.1:8765"}
        self.assertTrue(ing.check_loopback_request(base, port=8765).ok)
        for origin in ("http://127.0.0.1:8765", "http://localhost:8765",
                       "http://[::1]:8765"):
            self.assertTrue(ing.check_loopback_request(
                {**base, "Origin": origin}, port=8765).ok, origin)
        for origin in ("null", "https://127.0.0.1:8765",
                       "http://evil.example:8765", "http://127.0.0.1:9999"):
            result = ing.check_loopback_request(
                {**base, "Origin": origin}, port=8765)
            self.assertFalse(result.ok, origin)
            self.assertEqual(result.status, 403)
        custom = ing.check_loopback_request(
            {**base, "Origin": "http://app.local"}, port=8765,
            allowed_origins={"http://app.local"})
        self.assertTrue(custom.ok)
        self.assertFalse(ing.check_loopback_request(
            {**base, "Origin": "http://127.0.0.1:8765"}, port=8765,
            allowed_origins={"http://app.local"}).ok)

    def test_sec_fetch_cross_site_recusado(self):
        result = ing.check_loopback_request(
            {"Host": "127.0.0.1:8765", "Sec-Fetch-Site": "cross-site"},
            port=8765)
        self.assertFalse(result.ok)
        self.assertEqual(result.status, 403)

    def test_port_invalido(self):
        with self.assertRaises(ValueError):
            ing.check_loopback_request({"Host": "127.0.0.1:0"}, port=0)
        with self.assertRaises(ValueError):
            ing.check_loopback_request({"Host": "127.0.0.1:8765"},
                                       port="8765")


class TokenTest(unittest.TestCase):
    def test_token_valido_e_invalido(self):
        expected = "segredo-de-teste"
        self.assertTrue(ing.check_token(
            {"x-bt-panel-token": expected}, expected).ok)
        bad = ing.check_token({"x-bt-panel-token": "errado"}, expected)
        self.assertFalse(bad.ok)
        self.assertEqual(bad.status, 403)
        missing = ing.check_token({}, expected)
        self.assertFalse(missing.ok)
        self.assertEqual(missing.status, 403)

    def test_fail_closed_sem_expected_token(self):
        for expected in (None, "", 123):
            result = ing.check_token({"x-bt-panel-token": "qualquer"},
                                     expected)
            self.assertFalse(result.ok)
            self.assertEqual(result.status, 403)
            self.assertIn("fail-closed", result.reason)


class BodySizeTest(unittest.TestCase):
    def test_limites(self):
        self.assertTrue(ing.check_body_size("100", 100).ok)
        self.assertTrue(ing.check_body_size(0, 100).ok)
        too_big = ing.check_body_size("101", 100)
        self.assertFalse(too_big.ok)
        self.assertEqual(too_big.status, 413)
        for value in (None, "", "abc", "-1"):
            result = ing.check_body_size(value, 100)
            self.assertFalse(result.ok, repr(value))
            self.assertEqual(result.status, 400)
        with self.assertRaises(ValueError):
            ing.check_body_size("10", 0)


class RateLimiterTest(unittest.TestCase):
    def test_fixed_window_por_cliente(self):
        limiter = ing.RateLimiter(2, 10.0, clock=lambda: 100.0)
        self.assertTrue(limiter.check("a", now=100.0).ok)
        self.assertTrue(limiter.check("a", now=100.0).ok)
        blocked = limiter.check("a", now=100.0)
        self.assertFalse(blocked.ok)
        self.assertEqual(blocked.status, 429)
        # cliente diferente tem janela própria
        self.assertTrue(limiter.check("b", now=100.0).ok)
        # fora da janela, libera de novo
        self.assertTrue(limiter.check("a", now=111.0).ok)
        limiter.reset("a")
        self.assertTrue(limiter.check("a", now=111.0).ok)
        self.assertTrue(limiter.check("a", now=111.0).ok)

    def test_parametros_invalidos(self):
        with self.assertRaises(ValueError):
            ing.RateLimiter(0, 10.0)
        with self.assertRaises(ValueError):
            ing.RateLimiter(1, 0.0)


class SanitizeTest(unittest.TestCase):
    WHITELIST = ("mission_id", "text", "items", "q0", "note")

    def test_mantem_whitelist_e_remove_segredos(self):
        payload = {
            "mission_id": "MISS-1",
            "text": "ok",
            "password": "x",
            "api_token": "y",
            "client_secret": "z",
            "credential_file": "/tmp/cred",
            "nested": {"token": "abc", "text": "ok"},
        }
        clean, dropped = ing.sanitize_payload(payload, self.WHITELIST)
        self.assertEqual(clean, {"mission_id": "MISS-1", "text": "ok"})
        for key in ("password", "api_token", "client_secret",
                    "credential_file", "nested"):
            self.assertIn(key, dropped)
        # com o pai whitelisted, o segredo aninhado é removido pelo nome
        nested_clean, nested_dropped = ing.sanitize_payload(
            payload, (*self.WHITELIST, "nested"))
        self.assertEqual(nested_clean["nested"], {"text": "ok"})
        self.assertIn("nested.token", nested_dropped)

    def test_remove_paths_absolutos_mas_preserva_rotas_web(self):
        payload = {
            "note": "leia /api/scene e /static/v2/v2.js",
            "text": "/home/guilherme/.local/state/better-talker/auto.json",
            "q0": "C:\\Users\\guilherme\\secret.txt",
            "mission_id": "~/secret",
        }
        clean, dropped = ing.sanitize_payload(payload, self.WHITELIST)
        self.assertEqual(clean, {"note": "leia /api/scene e /static/v2/v2.js"})
        for key in ("text", "q0", "mission_id"):
            self.assertIn(key, dropped)

    def test_limita_profundidade_string_e_itens(self):
        payload = {"items": [{"q0": "a" * 40, "text": "ok"}] * 2}
        clean, dropped = ing.sanitize_payload(
            payload, self.WHITELIST, max_depth=4, max_string_len=10,
            max_items=2)
        self.assertEqual(clean["items"], [{"text": "ok"}, {"text": "ok"}])
        self.assertIn("items[0].q0", dropped)
        self.assertIn("items[1].q0", dropped)
        # profundidade: chaves fora da whitelist em qualquer nível são
        # descartadas; com chaves whitelisted recursivas o limite atua
        deep, deep_dropped = ing.sanitize_payload(
            {"note": {"note": {"note": {"note": "profundo"}}}},
            ("note",), max_depth=3)
        self.assertEqual(deep, {"note": {"note": {}}})
        self.assertIn("note.note.note", deep_dropped)
        # lista acima de max_items é descartada por inteiro
        big, big_dropped = ing.sanitize_payload(
            {"items": [1, 2, 3]}, self.WHITELIST, max_items=2)
        self.assertEqual(big, {})
        self.assertIn("items", big_dropped)

    def test_nao_vaza_numeros_nao_finitos(self):
        clean, dropped = ing.sanitize_payload(
            {"q0": float("nan"), "note": 12, "mission_id": True},
            self.WHITELIST)
        self.assertEqual(clean, {"note": 12, "mission_id": True})
        self.assertIn("q0", dropped)

    def test_parametros_invalidos(self):
        with self.assertRaises(ValueError):
            ing.sanitize_payload({}, self.WHITELIST, max_depth=0)


class IngestGuardTest(unittest.TestCase):
    def test_composicao_fail_closed(self):
        headers = {"Host": "127.0.0.1:8765", "x-bt-panel-token": "tok"}
        guard = ing.IngestGuard(expected_token="tok", max_body_bytes=10)
        self.assertTrue(guard.check_request(
            headers, content_length="10", client="127.0.0.1").ok)
        self.assertEqual(guard.check_request(
            headers, content_length="11").status, 413)
        no_token = ing.IngestGuard()
        self.assertEqual(no_token.check_request(headers).status, 403)
        self.assertEqual(guard.check_request(
            headers, client="127.0.0.1", now=1.0).as_dict()["ok"], True)
        # sem token no guard, ainda falha fechado
        closed = ing.IngestGuard(expected_token=None)
        self.assertEqual(closed.check_request(headers).status, 403)


if __name__ == "__main__":
    unittest.main()
