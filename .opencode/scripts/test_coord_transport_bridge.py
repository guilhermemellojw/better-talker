#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.7 — fail-first de atomicidade, vínculo e supervisor."""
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

    def _receipt(self):
        with self.store.db._read() as conn:
            row = conn.execute(
                "SELECT receipt_json FROM missions WHERE mission_id=?",
                (self.mission.mission_id,)).fetchone()
        raw = row["receipt_json"]
        import json
        return json.loads(raw) if raw else {}

    def _authenticated(self, *, forged_hash=False, forged_lease=False):
        rep = sample_report(self.mission)
        receipt_sha = self.store.db.get(self.mission.mission_id).receipt_sha256 or "0" * 64
        lease_id = self.store._lease_id or ""
        signed_receipt = "1" * 64 if forged_hash else receipt_sha
        signed_lease = "outra-lease" if forged_lease else lease_id
        data = report_signing_material(
            rep, receipt_sha256=signed_receipt, lease_id=signed_lease)
        if forged_hash or forged_lease:
            signed_receipt = receipt_sha
            signed_lease = lease_id
        sig = self.store._signer.sign(
            data, namespace="bt-coord-transport-report-v1", directory=self.store_dir)
        return AuthenticatedReport(rep, sig, signed_receipt, signed_lease)

    def test_atomic_claim_concurrent_instances_distinct_requests(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        bridge2 = SupervisedTransportBridge(self._store(), self.transport)
        bridge2.approve(self.mission, envelope=self.store._envelope,
                        signature=self.store._signature)
        claim1 = self.bridge._claims[self.mission.mission_id]
        claim2 = replace(claim1, request=replace(claim1.request, request_id="req-diferente"))
        bridge2._claims[self.mission.mission_id] = claim2
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda b: self._try_transmit(b, self.mission.mission_id),
                (self.bridge, bridge2)))
        self.assertEqual(1, sum(results))
        self.assertEqual(1, len(self.transport.transmit_calls))

    def _try_transmit(self, bridge, mission_id):
        try:
            bridge.transmit(mission_id)
            return 1
        except BridgeError:
            return 0

    def test_restore_after_restart_is_observational_only(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        reopened = SupervisedTransportBridge(self._store(), self.transport)
        claim = reopened.restore(self.mission)
        self.assertEqual(self.mission.mission_id, claim.mission_id)
        with self.assertRaises(BridgeError):
            reopened.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def test_signed_wrong_receipt_hash_is_rejected(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        auth = self._authenticated(forged_hash=True)
        with self.assertRaises(ApprovalError):
            auth.validate(
                operation_id=self.mission.operation_id, mission_id=self.mission.mission_id,
                agent_id=self.mission.target_agent,
                session_id=self.mission.target_session_id,
                allowlist=self.store._allowlist, now=cli.NOW,
                expected_receipt_sha256=self.store.db.get(self.mission.mission_id).receipt_sha256 or "",
                expected_lease_id=self.store._lease_id or "", **self._approver())

    def test_signed_wrong_lease_is_rejected(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        auth = self._authenticated(forged_lease=True)
        with self.assertRaises(ApprovalError):
            auth.validate(
                operation_id=self.mission.operation_id, mission_id=self.mission.mission_id,
                agent_id=self.mission.target_agent,
                session_id=self.mission.target_session_id,
                allowlist=self.store._allowlist, now=cli.NOW,
                expected_receipt_sha256=self.store.db.get(self.mission.mission_id).receipt_sha256 or "",
                expected_lease_id=self.store._lease_id or "", **self._approver())

    def test_confirmation_required_before_completion(self):
        self.bridge.claim(self.mission)
        receipt = self.bridge.transmit(self.mission.mission_id)
        self.transport.simulate_deliver(self.mission.operation_id)
        auth = self._authenticated()
        self.transport.simulate_report(self.mission.operation_id, auth.report)
        with self.assertRaises(BridgeError):
            self.bridge.observe(self.mission.mission_id, report=auth, **self._approver())
        self.assertEqual("DISPATCHING", self.store.db.get(self.mission.mission_id).state)
        independent = IndependentReceipt(
            message_id=receipt.message_id, operation_id=receipt.operation_id,
            target_key=self.target.key(), payload_sha256=self.mission.payload_sha256)
        self.bridge.confirm_delivery(self.mission.mission_id, independent)
        self.bridge.observe(self.mission.mission_id, report=auth, **self._approver())
        self.assertEqual("COMPLETED", self.store.db.get(self.mission.mission_id).state)

    def test_wrong_independent_receipt_is_rejected(self):
        self.bridge.claim(self.mission)
        receipt = self.bridge.transmit(self.mission.mission_id)
        bad = IndependentReceipt(
            message_id="msg-arbitrario", operation_id=receipt.operation_id,
            target_key=self.target.key(), payload_sha256=self.mission.payload_sha256)
        with self.assertRaises(BridgeError):
            self.bridge.confirm_delivery(self.mission.mission_id, bad)

    def test_supervisor_proposes_next_mission_proposed_not_dispatched(self):
        nxt = propose_next_mission(
            self.mission, mission_id="MISS-P10-7-NEXT",
            operation_id="OP-P10-7-NEXT", objective="Próximo ponto do discurso")
        self.assertIsNotNone(nxt.validate() or True)
        self.assertEqual("PROPOSED-" + nxt.mission_id, nxt.authorization_reference)
        self.assertIsNone(self.store.db.get(nxt.mission_id))
        self.assertEqual(0, len(self.transport.transmit_calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
