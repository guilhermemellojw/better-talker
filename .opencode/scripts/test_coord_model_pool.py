#!/usr/bin/env python3
"""Testes host-only do pool vivo (P1.1): catálogo sintético, sem rede."""
import base64
import copy
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import coord_model_pool as pool

OBSERVED = "2026-12-26T15:00:00Z"


def row(model_id, *, provider="opencode", cost=None, tools=True,
        context=1_048_576, active=True, variants=None):
    entry = {
        "providerID": provider,
        "id": model_id,
        "active": active,
        "enabled": True,
        "variants": variants if variants is not None else [{"id": "none"}],
        "cost": cost if cost is not None else [
            {"input": 0, "output": 0, "cache": {"read": 0, "write": 0}}],
        "limit": {"context": context},
    }
    if tools is not None:
        entry["capabilities"] = {"toolcall": tools}
    return entry


CATALOG = {"data": [
    row("zeta-free"),
    row("alfa-free"),
    row("curto-free", context=128_000),
    row("sem-contexto-free", context=None),
    row("pago", cost=[{"input": 1, "output": 2, "cache": {}}]),
    row("mega-free", cost=[{"input": 0.5, "output": 0, "cache": {}}]),
    row("sem-ferramentas-free", tools=False),
    row("ferramentas-desconhecidas-free", tools=None),
    row("custo-desconhecido-free", cost=[]),
    row("inativo-free", active=False),
]}


class PoolTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = pool.build_pool(copy.deepcopy(CATALOG),
                                        observed_at=OBSERVED)
        self.refs = [e["ref"] for e in self.snapshot["pool"]]
        self.excluded = {e["ref"]: e["reasons"]
                         for e in self.snapshot["excluded"]}

    def test_pool_only_free_with_tools_active(self):
        self.assertEqual(
            set(self.refs),
            {"opencode/alfa-free", "opencode/zeta-free",
             "opencode/curto-free", "opencode/sem-contexto-free"})

    def test_1m_preferred_not_required(self):
        # 1M+ primeiro (lexical), depois janela menor válida, depois
        # contexto desconhecido: preferência ordena, não exclui.
        self.assertEqual(self.refs, [
            "opencode/alfa-free", "opencode/zeta-free",
            "opencode/curto-free", "opencode/sem-contexto-free"])

    def test_excluded_with_reasons(self):
        self.assertEqual(self.excluded["opencode/pago"], ["cost_not_zero"])
        # Nome com "free" não é evidência de gratuidade.
        self.assertEqual(self.excluded["opencode/mega-free"], ["cost_not_zero"])
        self.assertEqual(self.excluded["opencode/sem-ferramentas-free"],
                         ["tools_unsupported"])
        self.assertEqual(
            self.excluded["opencode/ferramentas-desconhecidas-free"],
            ["tools_unknown"])
        self.assertEqual(self.excluded["opencode/custo-desconhecido-free"],
                         ["cost_unknown"])
        self.assertEqual(self.excluded["opencode/inativo-free"],
                         ["unavailable_in_catalog"])

    def test_repeat_is_stable(self):
        again = pool.build_pool(copy.deepcopy(CATALOG), observed_at=OBSERVED)
        self.assertEqual(self.snapshot, again)
        shuffled = {"data": list(reversed(copy.deepcopy(CATALOG["data"])))}
        self.assertEqual(
            [e["ref"] for e in pool.build_pool(shuffled, observed_at=OBSERVED)["pool"]],
            self.refs)

    def test_variants_expand_identity(self):
        catalog = {"data": [row("multi-free",
                                variants=[{"id": "high"}, {"id": "none"}])]}
        refs = [e["ref"] for e in
                pool.build_pool(catalog, observed_at=OBSERVED)["pool"]]
        self.assertEqual(refs, ["opencode/multi-free",
                                "opencode/multi-free#high"])

    def test_inventory_feeds_policy_engine(self):
        from coord_model_policy import Inventory
        inventory = Inventory.from_value(self.snapshot["inventory"])
        self.assertEqual(len(inventory.models), len(self.refs))

    def test_invalid_catalog_fails_closed(self):
        with self.assertRaises(ValueError):
            pool.build_pool({"sem": "data"}, observed_at=OBSERVED)

    def test_endpoint_must_be_local(self):
        with self.assertRaises(ValueError):
            pool.fetch_catalog("http://example.com:49999")


def real_row(model_id, *, provider="opencode", cost="zero", toolcall=True,
             context=1_048_576, enabled=True, status="active",
             variants=("none", "high")):
    """Item no formato real de GET /api/model (observado em 26/12/2026)."""
    entry = {
        "id": model_id, "modelID": model_id, "providerID": provider,
        "type": "model", "family": "synthetic", "name": model_id,
        "compatibility": {}, "package": "@ai-sdk/openai-compatible",
        "settings": {}, "headers": {}, "time": {},
        "status": status, "enabled": enabled,
        "variants": [{"id": v} for v in variants],
        "limit": {"context": context, "input": 983_040, "output": 65_536},
    }
    if cost == "zero":
        entry["cost"] = [{"input": 0, "output": 0,
                          "cache": {"read": 0, "write": 0}}]
    elif cost == "paid":
        entry["cost"] = [{"input": 0.15, "output": 0.6, "cache": {}}]
    elif cost == "dict-zero":
        entry["cost"] = {"input": 0, "output": 0}
    # cost == "absent": sem campo cost
    if toolcall is not None:
        entry["capabilities"] = {"toolcall": toolcall, "reasoning": True}
    return entry


REAL_CATALOG = {"location": {"directory": "/synthetic"}, "data": [
    real_row("hy4-flash-free"),
    real_row("curto-free", context=128_000, variants=("none",)),
    real_row("sem-limit-free", context=None, variants=("none",)),
    real_row("pago-free", cost="paid", variants=("none",)),
    real_row("sem-custo-free", cost="absent", variants=("none",)),
    real_row("custo-dict-free", cost="dict-zero", variants=("none",)),
    real_row("sem-tools-free", toolcall=False, variants=("none",)),
    real_row("tools-desconhecidas-free", toolcall=None, variants=("none",)),
    real_row("desabilitado-free", enabled=False, variants=("none",)),
    real_row("depreciado-free", status="deprecated", variants=("none",)),
    real_row("sem-enabled-free", enabled=None, variants=("none",)),
]}


class RealFormatTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = pool.build_pool(copy.deepcopy(REAL_CATALOG),
                                        observed_at=OBSERVED)
        self.refs = [e["ref"] for e in self.snapshot["pool"]]
        self.excluded = {e["ref"]: e["reasons"]
                         for e in self.snapshot["excluded"]}

    def test_envelope_data_unwrapped(self):
        self.assertIn("opencode/hy4-flash-free", self.refs)
        self.assertIn("opencode/hy4-flash-free#high", self.refs)
        # Grupo 1M+ primeiro, desempate lexical dentro dele.
        self.assertEqual(set(self.refs[:3]), {
            "opencode/hy4-flash-free", "opencode/hy4-flash-free#high",
            "opencode/custo-dict-free"})

    def test_direct_list_accepted(self):
        snapshot = pool.build_pool(copy.deepcopy(REAL_CATALOG["data"]),
                                   observed_at=OBSERVED)
        self.assertEqual([e["ref"] for e in snapshot["pool"]], self.refs)

    def test_real_cost_mapping(self):
        self.assertEqual(self.excluded["opencode/pago-free"],
                         ["cost_not_zero"])
        self.assertEqual(self.excluded["opencode/sem-custo-free"],
                         ["cost_unknown"])
        self.assertIn("opencode/custo-dict-free", self.refs)

    def test_real_capabilities_mapping(self):
        self.assertEqual(self.excluded["opencode/sem-tools-free"],
                         ["tools_unsupported"])
        self.assertEqual(self.excluded["opencode/tools-desconhecidas-free"],
                         ["tools_unknown"])

    def test_real_availability_mapping(self):
        self.assertEqual(self.excluded["opencode/desabilitado-free"],
                         ["unavailable_in_catalog"])
        self.assertEqual(self.excluded["opencode/depreciado-free"],
                         ["unavailable_in_catalog"])
        self.assertEqual(self.excluded["opencode/sem-enabled-free"],
                         ["availability_unknown"])

    def test_real_limit_mapping(self):
        by_ref = {e["ref"]: e for e in self.snapshot["pool"]}
        self.assertEqual(
            by_ref["opencode/hy4-flash-free"]["context_window_tokens"],
            1_048_576)
        self.assertIsNone(
            by_ref["opencode/sem-limit-free"]["context_window_tokens"])
        # 1M primeiro; janela menor e desconhecida entram depois.
        self.assertLess(self.refs.index("opencode/curto-free"),
                        self.refs.index("opencode/sem-limit-free"))

    def test_duplicate_ref_excluded_not_crash(self):
        catalog = {"data": [real_row("dup-free", variants=("none",)),
                            real_row("dup-free", variants=("none",))]}
        snapshot = pool.build_pool(catalog, observed_at=OBSERVED)
        self.assertEqual([e["ref"] for e in snapshot["pool"]],
                         ["opencode/dup-free"])
        self.assertEqual(snapshot["excluded"][0]["reasons"],
                         ["duplicate_catalog_ref"])


SECRET = "segredo-sintetico-do-teste"
ENDPOINT = "http://127.0.0.1:42623"


class _FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(CATALOG).encode("utf-8")


class _FakeOpener:
    def __init__(self):
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        return _FakeResponse()


class AuthEnvTests(unittest.TestCase):
    def test_auth_header_sent_when_env_present(self):
        opener = _FakeOpener()
        with mock.patch.dict(os.environ, {"COORD_TEST_AUTH": SECRET}), \
                mock.patch.object(pool.urllib.request, "build_opener",
                                  return_value=opener):
            catalog = pool.fetch_catalog(ENDPOINT, auth_env="COORD_TEST_AUTH")
        self.assertEqual(catalog, CATALOG)
        self.assertEqual(len(opener.requests), 1)
        request = opener.requests[0]
        self.assertEqual(request.full_url, ENDPOINT + "/api/model")
        self.assertEqual(request.get_method(), "GET")
        expected = "Basic " + base64.b64encode(
            f"opencode:{SECRET}".encode("utf-8")).decode("ascii")
        self.assertEqual(request.get_header("Authorization"), expected)

    def test_secret_absent_from_output_snapshot_and_repr(self):
        opener = _FakeOpener()
        with tempfile.TemporaryDirectory() as tmp:
            snapshot_path = str(Path(tmp) / "pool-snapshot.json")
            stdout, stderr = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"COORD_TEST_AUTH": SECRET}), \
                    mock.patch.object(pool.urllib.request, "build_opener",
                                      return_value=opener), \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                code = pool.main(["--endpoint", ENDPOINT,
                                  "--auth-env", "COORD_TEST_AUTH",
                                  "--snapshot", snapshot_path, "--json"])
            self.assertEqual(code, 0)
            snapshot_text = Path(snapshot_path).read_text(encoding="utf-8")
        token = base64.b64encode(
            f"opencode:{SECRET}".encode("utf-8")).decode("ascii")
        for text in (stdout.getvalue(), stderr.getvalue(), snapshot_text):
            self.assertNotIn(SECRET, text)
            self.assertNotIn(token, text)
            self.assertNotIn("Authorization", text)
        from coord_pilot import ExperimentalAuth
        auth = ExperimentalAuth(ENDPOINT, password_provider=lambda: SECRET)
        self.assertNotIn(SECRET, repr(auth))
        self.assertNotIn(SECRET, repr(vars(auth)))

    def test_missing_env_fails_closed_without_request(self):
        opener = _FakeOpener()
        env = {k: v for k, v in os.environ.items() if k != "COORD_TEST_AUTH"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(pool.urllib.request, "build_opener",
                                  return_value=opener), \
                mock.patch.object(pool.urllib.request, "urlopen") as urlopen:
            with self.assertRaises(ValueError) as ctx:
                pool.fetch_catalog(ENDPOINT, auth_env="COORD_TEST_AUTH")
        self.assertIn("COORD_TEST_AUTH", str(ctx.exception))
        self.assertEqual(opener.requests, [])
        urlopen.assert_not_called()

    def test_empty_env_and_invalid_name_fail_closed(self):
        with mock.patch.dict(os.environ, {"COORD_TEST_AUTH": ""}):
            with self.assertRaises(ValueError):
                pool.fetch_catalog(ENDPOINT, auth_env="COORD_TEST_AUTH")
        with self.assertRaises(ValueError):
            pool.fetch_catalog(ENDPOINT, auth_env="nome-invalido")

    def test_without_auth_env_behavior_preserved(self):
        with mock.patch.object(pool.urllib.request, "urlopen",
                               return_value=_FakeResponse()) as urlopen:
            catalog = pool.fetch_catalog(ENDPOINT)
        self.assertEqual(catalog, CATALOG)
        request = urlopen.call_args.args[0]
        self.assertIsNone(request.get_header("Authorization"))


if __name__ == "__main__":
    unittest.main()
