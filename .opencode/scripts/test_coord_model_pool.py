#!/usr/bin/env python3
"""Testes host-only do pool vivo (P1.1): catálogo sintético, sem rede."""
import copy
import unittest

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


if __name__ == "__main__":
    unittest.main()
