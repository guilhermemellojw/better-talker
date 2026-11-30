#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.4 — ponte mínima, host-only e sem POST real."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_communication as cc
import coord_p14b as p14b
import coord_pilot_cli as cli
from coord_transport_approval import (
    ApprovalError,
    AuthenticatedReport,
    IndependentReceipt,
    TargetObservation,
)
from coord_transport_bridge import BridgeError, SupervisedTransportBridge
from test_communication import NOW, report as sample_report


class TransportBridgeTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="coord-transport-")
        self.store_dir = self.td.name
        ctx = cli._fixture_context(store_dir=self.store_dir)
        self.mission = ctx["mission"]
        self.target = ctx["auth"].target
        self.model = cli.selected_model_for_dispatch(
            cli.fixture_model_recommendation())
        self.store = self._store()
        self.transport = self._transport()
        self.bridge = self._bridge()
        self.bridge.approve(
            self.mission,
            envelope=self.store._envelope,
            signature=self.store._signature,
        )

    def tearDown(self):
        self.td.cleanup()

    def _store(self):
        return p14b.SignedOperationStore(
            mission=self.mission, store_dir=self.store_dir, model=self.model,
            now=cli.NOW, target=self.target,
            authorization_reference=self.mission.authorization_reference,
            authorization_canonical=self.mission.authorization_reference,
            clock=lambda: cli.NOW, cache_dir=self.store_dir)

    def _transport(self, script=None):
        return cc.SimulatedTransport((self.target,), script or {})

    def _bridge(self, transport=None):
        return SupervisedTransportBridge(self.store, transport or self.transport)

    def _observation(self):
        return TargetObservation(
            project_id=self.target.project_id, agent_id=self.target.agent_id,
            session_id=self.target.session_id, instance_id=self.target.instance_id,
            location=self.target.location,
        )

    def test_approval_is_required_before_claim(self):
        bridge = self._bridge()
        with self.assertRaises(ApprovalError):
            bridge.claim(self.mission)

    def test_invalid_target_observation_blocks_before_post(self):
        bad = replace(self._observation(), session_id="ses-outra")
        with self.assertRaises(BridgeError):
            self.bridge.claim(self.mission, target_observation=bad)
        self.assertEqual(0, len(self.transport.transmit_calls))

    def test_success_single_send_report_and_independent_receipt(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        receipt = self.bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))
        independent = IndependentReceipt(
            message_id=receipt.message_id, operation_id=receipt.operation_id,
            target_key=self.target.key(),
            payload_sha256=self.mission.payload_sha256,
        )
        self.bridge.confirm_delivery(self.mission.mission_id, independent)
        self.transport.simulate_deliver(self.mission.operation_id)
        authenticated = AuthenticatedReport(
            sample_report(self.mission), b"fake-signature",
            receipt_sha256="0" * 64, lease_id=self.store._lease_id or "",
        )
        self.transport.simulate_report(self.mission.operation_id, authenticated.report)
        self.bridge.observe(self.mission.mission_id, report=authenticated)
        self.assertEqual("COMPLETED", self.store.db.get(self.mission.mission_id).state)

    def test_timeout_unknown_and_no_resend(self):
        self.transport = self._transport(
            {self.mission.operation_id: "timeout_after_transmit"})
        bridge = self._bridge(self.transport)
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        bridge.claim(self.mission)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def test_restore_rehydrates_without_new_post(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        reopened = SupervisedTransportBridge(self._store(), self.transport)
        claim = reopened.restore(self.mission)
        reopened._transmitted.add(self.mission.mission_id)
        self.assertEqual(self.mission.mission_id, claim.mission_id)
        with self.assertRaises(BridgeError):
            reopened.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def test_real_transport_stays_disabled(self):
        bridge = self._bridge(cc.DisabledRealTransport())
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        with self.assertRaises(BridgeError):
            bridge.claim(self.mission)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)

    def test_divergent_report_is_rejected_without_transition(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        self.transport.simulate_deliver(self.mission.operation_id)
        from coord_transport_approval import ApprovalError as _AE
        bad = AuthenticatedReport(
            replace(sample_report(self.mission), agent_id="outro-agente"),
            b"fake", "0" * 64, self.store._lease_id or "",
        )

        with self.assertRaises(_AE):
            bad.validate(
                operation_id=self.mission.operation_id, mission_id=self.mission.mission_id,
                agent_id=self.mission.target_agent,
                session_id=self.mission.target_session_id,
            )
        self.assertNotEqual(
            "COMPLETED", self.store.db.get(self.mission.mission_id).state)


if __name__ == "__main__":
    unittest.main(verbosity=2)
