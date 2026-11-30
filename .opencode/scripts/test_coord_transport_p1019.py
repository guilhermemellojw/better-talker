#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.19 — reentrância de transmit() na mesma instância.

Testes obrigatórios: sequencial, concorrente, instâncias distintas, restart
após consumo, falha ambígua, interrupção após consumo persistido antes do
transporte, e rejeição da segunda chamada sem alterar a primeira em voo.

Conta entradas efetivas no transporte, inclusive tentativas rejeitadas pelo
próprio transporte. Exercita transmit() produtivo sem sobrescrita.
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_communication as cc
import coord_p14b as p14b
import coord_pilot_cli as cli
from coord_transport_approval import TargetObservation
from coord_transport_bridge import BridgeError, SupervisedTransportBridge


class CountingTransport(cc.SimulatedTransport):
    """Conta entradas efetivas no transporte, inclusive rejeições do transporte."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.transmit_entered = 0
        self._lock = threading.Lock()

    def transmit(self, request):
        with self._lock:
            self.transmit_entered += 1
        return super().transmit(request)


class P1019ReentrancyTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p1019-")
        self.store_dir = self.td.name
        ctx = cli._fixture_context(store_dir=self.store_dir)
        self.mission = ctx["mission"]
        self.target = ctx["auth"].target
        self.store = self._store()
        self.transport = CountingTransport((self.target,))
        self.bridge = SupervisedTransportBridge(self.store, self.transport)
        self.bridge.approve(
            self.mission, envelope=self.store._envelope,
            signature=self.store._signature)

    def tearDown(self):
        self.td.cleanup()

    def _store(self, *, clock=None):
        return p14b.SignedOperationStore(
            mission=self.mission, store_dir=self.store_dir,
            model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation()),
            now=cli.NOW, target=self.target,
            authorization_reference=self.mission.authorization_reference,
            authorization_canonical=self.mission.authorization_reference,
            clock=clock or (lambda: cli.NOW), cache_dir=self.store_dir)

    def _observation(self):
        return TargetObservation(
            project_id=self.target.project_id, agent_id=self.target.agent_id,
            session_id=self.target.session_id, instance_id=self.target.instance_id,
            location=self.target.location)

    def _assert_productive_transmit(self, bridge):
        self.assertIs(bridge.transmit.__func__, SupervisedTransportBridge.transmit)

    def test_sequencial_mesma_instancia_uma_entrada(self):
        self._assert_productive_transmit(self.bridge)
        self.bridge.claim(self.mission, target_observation=self._observation())
        r1 = self.bridge.transmit(self.mission.mission_id)
        self.assertIsNotNone(r1)
        with self.assertRaises(BridgeError) as ctx:
            self.bridge.transmit(self.mission.mission_id)
        self.assertIn("sem reenvio", str(ctx.exception))
        self.assertEqual(1, len(self.transport.transmit_calls))
        self.assertEqual(1, self.transport.transmit_entered)

    def test_concorrente_mesma_instancia_uma_entrada(self):
        self._assert_productive_transmit(self.bridge)
        self.bridge.claim(self.mission, target_observation=self._observation())
        start = threading.Barrier(2)
        errors = []
        lock = threading.Lock()

        def go():
            start.wait(timeout=5)
            try:
                self.bridge.transmit(self.mission.mission_id)
                return "ok"
            except BridgeError as exc:
                with lock:
                    errors.append(str(exc))
                return "err"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: go(), range(2)))
        self.assertEqual(1, results.count("ok"))
        self.assertEqual(1, results.count("err"))
        self.assertTrue(errors)
        self.assertTrue(all("sem reenvio" in e for e in errors))
        self.assertEqual(1, len(self.transport.transmit_calls))
        self.assertEqual(1, self.transport.transmit_entered)

    def test_instancias_distintas_uma_entrada(self):
        store2 = self._store()
        b1 = self.bridge
        b2 = SupervisedTransportBridge(store2, self.transport)
        self._assert_productive_transmit(b1)
        self._assert_productive_transmit(b2)
        b1.approve(self.mission, envelope=self.store._envelope,
                   signature=self.store._signature)
        b2.approve(self.mission, envelope=store2._envelope,
                   signature=store2._signature)
        claim = b1.claim(self.mission, target_observation=self._observation())
        b1._claims[self.mission.mission_id] = claim
        b2._claims[self.mission.mission_id] = claim
        start = threading.Barrier(2)

        def go(b):
            start.wait(timeout=5)
            try:
                b.transmit(self.mission.mission_id)
                return "ok"
            except BridgeError:
                return "err"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(go, (b1, b2)))
        self.assertEqual(1, results.count("ok"))
        self.assertEqual(1, results.count("err"))
        self.assertEqual(1, len(self.transport.transmit_calls))
        self.assertEqual(1, self.transport.transmit_entered)

    def test_restart_apos_consumo_zero_entradas_adicionais(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        self._assert_productive_transmit(self.bridge)
        self.bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, self.transport.transmit_entered)
        # Restart: novas instâncias, mesmo store_dir/ledger e novo transporte.
        transport2 = CountingTransport((self.target,))
        store2 = self._store()
        bridge2 = SupervisedTransportBridge(store2, transport2)
        bridge2.restore(self.mission, target_observation=self._observation())
        with self.assertRaises(BridgeError):
            bridge2.transmit(self.mission.mission_id)
        self.assertEqual(0, len(transport2.transmit_calls))
        self.assertEqual(0, transport2.transmit_entered)

    def test_falha_ambigua_primeira_chamada_unknown_zero_reenvios(self):
        transport = CountingTransport(
            (self.target,), {self.mission.operation_id: "timeout_after_transmit"})
        bridge = SupervisedTransportBridge(self.store, transport)
        self._assert_productive_transmit(bridge)
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        bridge.claim(self.mission, target_observation=self._observation())
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)
        self.assertEqual(1, transport.transmit_entered)
        self.assertEqual(1, len(transport.transmit_calls))
        # Reenvio explícito também não entra no transporte.
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)
        self.assertEqual(1, transport.transmit_entered)
        self.assertEqual(1, len(transport.transmit_calls))

    def test_interrupcao_apos_consumo_persistido_antes_do_transporte(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        self._assert_productive_transmit(self.bridge)
        original_insert = self.store.db._insert_evidence

        def crash_after_consume(*args, **kwargs):
            # Consumo já persistido; interrupção antes do transporte.
            with self.store.db._read() as conn:
                consumed = conn.execute(
                    "SELECT 1 FROM transport_transmit_consumed WHERE mission_id=?",
                    (self.mission.mission_id,)).fetchone()
            if consumed is not None:
                raise RuntimeError("interrupcao simulada apos consumo")
            return original_insert(*args, **kwargs)

        self.store.db._insert_evidence = crash_after_consume
        try:
            with self.assertRaises(RuntimeError):
                self.bridge.transmit(self.mission.mission_id)
        finally:
            self.store.db._insert_evidence = original_insert
        self.assertEqual(0, self.transport.transmit_entered)
        self.assertEqual(0, len(self.transport.transmit_calls))
        # Restart: consumo persistido impede retomada automática.
        transport2 = CountingTransport((self.target,))
        store2 = self._store()
        bridge2 = SupervisedTransportBridge(store2, transport2)
        bridge2.restore(self.mission, target_observation=self._observation())
        with self.assertRaises(BridgeError):
            bridge2.transmit(self.mission.mission_id)
        self.assertEqual(0, transport2.transmit_entered)
        self.assertEqual(0, len(transport2.transmit_calls))

    def test_segunda_chamada_rejeitada_sem_alterar_primeira_em_voo(self):
        # Primeira chamada fica em voo no transporte; segunda deve ser rejeitada
        # sem alterar a operação em voo.
        entered = threading.Event()
        release = threading.Event()

        class BlockingTransport(CountingTransport):
            def transmit(self, request):
                with self._lock:
                    self.transmit_entered += 1
                self.transmit_calls.append(request.envelope.operation_id)
                entered.set()
                if not release.wait(timeout=10):
                    raise RuntimeError("release timeout")
                return cc.SimulatedTransport.transmit(self, request)

        transport = BlockingTransport((self.target,))
        bridge = SupervisedTransportBridge(self.store, transport)
        self._assert_productive_transmit(bridge)
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        bridge.claim(self.mission, target_observation=self._observation())

        results = {}

        def first():
            try:
                results["first"] = bridge.transmit(self.mission.mission_id)
            except Exception as exc:  # pragma: no cover
                results["first"] = exc

        t = threading.Thread(target=first)
        t.start()
        self.assertTrue(entered.wait(timeout=10))
        # Primeira está em voo: estado ainda DISPATCHING, consumo persistido.
        state_during = self.store.db.get(self.mission.mission_id).state
        self.assertEqual("DISPATCHING", state_during)
        with self.store.db._read() as conn:
            consumed = conn.execute(
                "SELECT 1 FROM transport_transmit_consumed WHERE mission_id=?",
                (self.mission.mission_id,)).fetchone()
        self.assertIsNotNone(consumed)

        with self.assertRaises(BridgeError) as ctx:
            bridge.transmit(self.mission.mission_id)
        self.assertIn("sem reenvio", str(ctx.exception))
        # Não alterou indevidamente a primeira em voo.
        self.assertEqual("DISPATCHING", self.store.db.get(self.mission.mission_id).state)
        self.assertEqual(1, transport.transmit_entered)
        self.assertEqual(1, len(transport.transmit_calls))

        release.set()
        t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertNotIsInstance(results.get("first"), Exception)
        self.assertEqual("DISPATCHING", self.store.db.get(self.mission.mission_id).state)
        self.assertEqual(1, transport.transmit_entered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
