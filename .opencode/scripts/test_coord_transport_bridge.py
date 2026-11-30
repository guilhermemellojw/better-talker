#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.9 — fail-first de aprovação, receipt, supervisor e unicidade."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_communication as cc
import coord_p14b as p14b
import coord_pilot_cli as cli
from coord_transport_approval import (
    ApprovalError,
    AuthenticatedReport,
    IndependentReceipt,
    TargetObservation,
    report_signing_material,
)
from coord_transport_bridge import (
    BridgeError,
    SupervisedTransportBridge,
    propose_next_mission,
)
from test_communication import report as sample_report


class TransportBridgeTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="coord-transport-")
        self.store_dir = self.td.name
        ctx = cli._fixture_context(store_dir=self.store_dir)
        self.mission = ctx["mission"]
        self.target = ctx["auth"].target
        self.store = self._store()
        self.transport = cc.SimulatedTransport((self.target,))
        self.bridge = SupervisedTransportBridge(self.store, self.transport)
        self.bridge.approve(
            self.mission, envelope=self.store._envelope,
            signature=self.store._signature)

    def tearDown(self):
        self.td.cleanup()

    def _store(self):
        return p14b.SignedOperationStore(
            mission=self.mission, store_dir=self.store_dir,
            model=cli.selected_model_for_dispatch(
                cli.fixture_model_recommendation()),
            now=cli.NOW, target=self.target,
            authorization_reference=self.mission.authorization_reference,
            authorization_canonical=self.mission.authorization_reference,
            clock=lambda: cli.NOW, cache_dir=self.store_dir)

    def _observation(self):
        return TargetObservation(
            project_id=self.target.project_id, agent_id=self.target.agent_id,
            session_id=self.target.session_id, instance_id=self.target.instance_id,
            location=self.target.location)

    def _approver(self):
        return dict(approver_id=self.store._signer.approver_id,
                    approver_key_fingerprint=self.store._signer.fingerprint)

    def _authenticated(self, *, forged=False):
        rep = sample_report(self.mission)
        receipt_sha = self.store.db.get(self.mission.mission_id).receipt_sha256 or "0" * 64
        lease_id = self.store._lease_id or ""
        data = report_signing_material(
            rep, receipt_sha256=receipt_sha, lease_id=lease_id)
        if forged:
            data += b"adulterado"
        sig = self.store._signer.sign(
            data, namespace="bt-coord-transport-report-v1", directory=self.store_dir)
        return AuthenticatedReport(rep, sig, receipt_sha, lease_id)

    # --- seis regressões restauradas -----------------------------------
    def test_autorizacao_obrigatoria(self):
        bridge = SupervisedTransportBridge(self.store, self.transport)
        with self.assertRaises(ApprovalError):
            bridge.claim(self.mission)
        self.assertEqual(0, len(self.transport.transmit_calls))

    def test_alvo_invalido(self):
        bad = replace(self._observation(), session_id="ses-outra")
        with self.assertRaises(BridgeError):
            self.bridge.claim(self.mission, target_observation=bad)
        self.assertEqual(0, len(self.transport.transmit_calls))

    def test_timeout_e_unknown(self):
        transport = cc.SimulatedTransport(
            (self.target,), {self.mission.operation_id: "timeout_after_transmit"})
        bridge = SupervisedTransportBridge(self.store, transport)
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        bridge.claim(self.mission)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(transport.transmit_calls))

    def test_transporte_real_desabilitado(self):
        bridge = SupervisedTransportBridge(self.store, cc.DisabledRealTransport())
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        with self.assertRaises(BridgeError):
            bridge.claim(self.mission)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)

    def test_sucesso_com_receipt_independente(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        receipt = self.bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))
        self.bridge.confirm_delivery(self.mission.mission_id)
        self.transport.simulate_deliver(self.mission.operation_id)
        auth = self._authenticated()
        self.transport.simulate_report(self.mission.operation_id, auth.report)
        self.bridge.observe(self.mission.mission_id, report=auth, **self._approver())
        self.assertEqual("COMPLETED", self.store.db.get(self.mission.mission_id).state)

    def test_relatorio_divergente(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        self.bridge.confirm_delivery(self.mission.mission_id)
        auth = self._authenticated(forged=True)
        with self.assertRaises(ApprovalError):
            auth.validate(
                operation_id=self.mission.operation_id, mission_id=self.mission.mission_id,
                agent_id=self.mission.target_agent,
                session_id=self.mission.target_session_id,
                allowlist=self.store._allowlist, now=cli.NOW,
                expected_receipt_sha256=self.store.db.get(self.mission.mission_id).receipt_sha256 or "",
                expected_lease_id=self.store._lease_id or "", **self._approver())

    # --- lacunas P10.9 --------------------------------------------------
    def test_aprovacao_persistida_e_revalidada_no_restart(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        reopened = SupervisedTransportBridge(self._store(), self.transport)
        claim = reopened.restore(self.mission)
        self.assertEqual(self.mission.mission_id, claim.mission_id)
        with self.assertRaises(BridgeError):
            reopened.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))
        # adulteração da aprovação persistida falha fechado
        with self._store().db._write() as conn:
            conn.execute("UPDATE transport_approvals SET approval_sha256=? WHERE mission_id=?",
                         ("0" * 64, self.mission.mission_id))
        tampered = SupervisedTransportBridge(self._store(), self.transport)
        with self.assertRaises(ApprovalError):
            tampered.restore(self.mission)

    def test_leases_distintos_nao_permitem_duas_transmissoes(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        bridge2 = SupervisedTransportBridge(self._store(), self.transport)
        bridge2.approve(self.mission, envelope=self.store._envelope,
                        signature=self.store._signature)
        claim1 = self.bridge._claims[self.mission.mission_id]
        claim2 = replace(claim1, lease_id="lease-diferente",
                         request=replace(claim1.request, request_id="req-diferente"))
        bridge2._claims[self.mission.mission_id] = claim2
        # A propriedade testada é a titularidade atômica do claim: exatamente
        # um dos dois bridges pode adquirir. A subsequente transmissão é feita
        # somente pelo vencedor, em determinismo (sem disputa de inbox).
        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = list(pool.map(
                lambda b: self._try_acquire(b, claim1 if b is self.bridge else claim2),
                (self.bridge, bridge2)))
        self.assertEqual(1, sum(winners))
        winner = self.bridge if winners[0] else bridge2
        winner.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def _try_acquire(self, bridge, claim):
        try:
            return 1 if bridge._acquire_claim(claim) else 0
        except BridgeError:
            return 0

    def test_supervisor_exige_estado_e_autenticacao(self):
        with self.assertRaises(BridgeError):
            propose_next_mission(
                self.mission, mission_id="MISS-NEXT", operation_id="OP-NEXT",
                objective="próximo ponto", previous_state="DISPATCHING",
                authenticated=False)
        nxt = propose_next_mission(
            self.mission, mission_id="MISS-NEXT", operation_id="OP-NEXT",
            objective="próximo ponto", previous_state="COMPLETED",
            authenticated=True)
        self.assertEqual("PROPOSED-" + nxt.mission_id, nxt.authorization_reference)
        self.assertIsNone(self.store.db.get(nxt.mission_id))
        self.assertEqual(0, len(self.transport.transmit_calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
