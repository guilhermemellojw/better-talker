#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.3 — ponte mínima, host-only e sem POST real."""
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

    def test_success_single_send_and_associated_report(self):
        bridge = self._bridge()
        claim = bridge.claim(self.mission)
        self.assertEqual(self.mission.mission_id, claim.mission_id)
        bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))
        self.transport.simulate_deliver(self.mission.operation_id)
        self.transport.simulate_report(
            self.mission.operation_id, sample_report(self.mission))
        bridge.observe(self.mission.mission_id)
        self.assertEqual("COMPLETED", self.store.db.get(self.mission.mission_id).state)

    def test_timeout_after_transmit_becomes_unknown_without_resend(self):
        self.transport = self._transport(
            {self.mission.operation_id: "timeout_after_transmit"})
        bridge = self._bridge()
        bridge.claim(self.mission)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))
        self.assertTrue(self.store.db.is_reserved(self.mission.mission_id))

    def test_restart_cannot_reclaim_or_resend(self):
        bridge = self._bridge()
        bridge.claim(self.mission)
        bridge.transmit(self.mission.mission_id)
        reopened = SupervisedTransportBridge(self._store(), self.transport)
        with self.assertRaises(cc.AuthorizationError):
            reopened.claim(self.mission)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def test_wrong_target_fails_before_delivery(self):
        self.transport = self._transport(
            {self.mission.operation_id: "wrong_target"})
        bridge = self._bridge()
        bridge.claim(self.mission)
        with self.assertRaises(BridgeError):
            bridge.transmit(self.mission.mission_id)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def test_real_transport_is_disabled(self):
        bridge = self._bridge(cc.DisabledRealTransport())
        with self.assertRaises(BridgeError):
            bridge.claim(self.mission)
        self.assertEqual("UNKNOWN", self.store.db.get(self.mission.mission_id).state)

    def test_divergent_report_is_rejected_without_transition(self):
        bridge = self._bridge()
        bridge.claim(self.mission)
        bridge.transmit(self.mission.mission_id)
        self.transport.simulate_deliver(self.mission.operation_id)
        bad = replace(sample_report(self.mission),
                      mission_id="MISS-OUTRA")
        self.transport.simulate_report(self.mission.operation_id, bad)
        with self.assertRaises(BridgeError):
            bridge.observe(self.mission.mission_id)
        self.assertNotEqual(
            "COMPLETED", self.store.db.get(self.mission.mission_id).state)


if __name__ == "__main__":
    unittest.main(verbosity=2)
