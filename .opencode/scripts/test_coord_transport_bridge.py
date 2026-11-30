#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.5 — enforcement com assinatura real, sem POST."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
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
from coord_transport_bridge import BridgeError, SupervisedTransportBridge
from test_communication import report as sample_report


class TransportBridgeTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="coord-transport-")
        self.store_dir = self.td.name
        ctx = cli._fixture_context(store_dir=self.store_dir)
        self.mission = ctx["mission"]
        self.target = ctx["auth"].target
        self.store = p14b.SignedOperationStore(
            mission=self.mission, store_dir=self.store_dir,
            model=cli.selected_model_for_dispatch(
                cli.fixture_model_recommendation()),
            now=cli.NOW, target=self.target,
            authorization_reference=self.mission.authorization_reference,
            authorization_canonical=self.mission.authorization_reference,
            clock=lambda: cli.NOW, cache_dir=self.store_dir)
        self.transport = cc.SimulatedTransport((self.target,))
        self.bridge = SupervisedTransportBridge(self.store, self.transport)
        self.bridge.approve(
            self.mission, envelope=self.store._envelope,
            signature=self.store._signature)

    def tearDown(self):
        self.td.cleanup()

    def _observation(self):
        return TargetObservation(
            project_id=self.target.project_id, agent_id=self.target.agent_id,
            session_id=self.target.session_id, instance_id=self.target.instance_id,
            location=self.target.location)

    def _sign(self, report, receipt_sha, lease_id, *, forged=False):
        signer = self.store._signer
        data = report_signing_material(
            report, receipt_sha256=receipt_sha, lease_id=lease_id)
        if forged:
            data = data + b"adulterado"
        return signer.sign(data, namespace="bt-coord-transport-report-v1",
                           directory=self.store_dir)

    def _authenticated(self, report=None, *, forged=False):
        rep = report or sample_report(self.mission)
        lease_id = self.store._lease_id or ""
        sig = self._sign(rep, "0" * 64, lease_id, forged=forged)
        return AuthenticatedReport(rep, sig, "0" * 64, lease_id)

    def _approver(self):
        return dict(approver_id=self.store._signer.approver_id,
                    approver_key_fingerprint=self.store._signer.fingerprint)

    def test_approval_required_and_target_observation(self):
        bridge = SupervisedTransportBridge(self.store, self.transport)
        with self.assertRaises(ApprovalError):
            bridge.claim(self.mission)
        bad = replace(self._observation(), session_id="ses-outra")
        with self.assertRaises(BridgeError):
            self.bridge.claim(self.mission, target_observation=bad)
        self.assertEqual(0, len(self.transport.transmit_calls))

    def test_forged_report_signature_is_rejected(self):
        rep = self._authenticated(forged=True)
        with self.assertRaises(ApprovalError):
            rep.validate(
                operation_id=self.mission.operation_id,
                mission_id=self.mission.mission_id,
                agent_id=self.mission.target_agent,
                session_id=self.mission.target_session_id,
                allowlist=self.store._allowlist, now=cli.NOW, **self._approver())

    def test_success_requires_authenticated_report(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        receipt = self.bridge.transmit(self.mission.mission_id)
        independent = IndependentReceipt(
            message_id=receipt.message_id, operation_id=receipt.operation_id,
            target_key=self.target.key(),
            payload_sha256=self.mission.payload_sha256)
        self.bridge.confirm_delivery(self.mission.mission_id, independent)
        self.transport.simulate_deliver(self.mission.operation_id)
        unauth = self.bridge.observe(self.mission.mission_id)
        self.assertEqual("DISPATCHING", self.store.db.get(self.mission.mission_id).state)
        auth = self._authenticated()
        self.transport.simulate_report(self.mission.operation_id, auth.report)
        self.bridge.observe(self.mission.mission_id, report=auth, **self._approver())
        self.assertEqual("COMPLETED", self.store.db.get(self.mission.mission_id).state)
        self.assertIsNotNone(unauth)

    def test_wrong_independent_receipt_is_rejected(self):
        self.bridge.claim(self.mission)
        receipt = self.bridge.transmit(self.mission.mission_id)
        bad = IndependentReceipt(
            message_id="msg-arbitrario", operation_id=receipt.operation_id,
            target_key=self.target.key(),
            payload_sha256=self.mission.payload_sha256)
        with self.assertRaises(BridgeError):
            self.bridge.confirm_delivery(self.mission.mission_id, bad)

    def test_restart_has_durable_no_resend_and_can_observe(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        reopened = SupervisedTransportBridge(self._store if False else self._fresh_store(), self.transport)
        claim = reopened.restore(self.mission)
        self.assertEqual(self.mission.mission_id, claim.mission_id)
        with self.assertRaises(BridgeError):
            reopened.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def _fresh_store(self):
        return p14b.SignedOperationStore(
            mission=self.mission, store_dir=self.store_dir,
            model=cli.selected_model_for_dispatch(
                cli.fixture_model_recommendation()),
            now=cli.NOW, target=self.target,
            authorization_reference=self.mission.authorization_reference,
            authorization_canonical=self.mission.authorization_reference,
            clock=lambda: cli.NOW, cache_dir=self.store_dir)

    def test_unknown_without_resend(self):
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

    def test_next_mission_stays_proposed_without_dispatch(self):
        nxt = replace(self.mission, mission_id="MISS-P10-5-NEXT",
                      operation_id="OP-P10-5-NEXT")
        store = p14b.SignedOperationStore(
            mission=nxt, store_dir=os.path.join(self.store_dir, "next"),
            model=cli.selected_model_for_dispatch(
                cli.fixture_model_recommendation()),
            now=cli.NOW, target=self.target,
            authorization_reference=nxt.authorization_reference,
            authorization_canonical=nxt.authorization_reference,
            clock=lambda: cli.NOW)
        self.assertIsNone(store.db.get(nxt.mission_id))
        self.assertEqual(0, len(self.transport.transmit_calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
