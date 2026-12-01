#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.9 — fail-first de aprovação, receipt, supervisor e unicidade."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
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
    report_signing_material,
)
from coord_transport_bridge import (
    BridgeError,
    SupervisedTransportBridge,
    propose_next_mission,
    supervisor_propose_next,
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
        """P10.17/F6 — leases distintos: caso válido 1 transmissão; inválido 0 com erro específico."""
        bridge2 = SupervisedTransportBridge(self._store(), self.transport)
        bridge2.approve(self.mission, envelope=self.store._envelope,
                        signature=self.store._signature)
        self.bridge.claim(self.mission, target_observation=self._observation())
        claim1 = self.bridge._claims[self.mission.mission_id]
        claim2 = replace(claim1, lease_id="lease-diferente",
                         request=replace(claim1.request, request_id="req-diferente"))
        bridge2._claims[self.mission.mission_id] = claim2

        # Disputa determinística no claim: exatamente um vencedor.
        winners = [
            self._try_acquire(self.bridge, claim1),
            self._try_acquire(bridge2, claim2),
        ]
        self.assertEqual(1, sum(winners))

        # Caso válido: titular transmite exatamente 1 vez pelo caminho produtivo.
        self.bridge.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

        # Caso inválido: lease divergente -> 0 transmissões adicionais, erro específico.
        with self.assertRaisesRegex(BridgeError, "claim não titular|sem reenvio"):
            bridge2.transmit(self.mission.mission_id)
        self.assertEqual(1, len(self.transport.transmit_calls))

    def test_lease_invalido_zero_transmissoes_erro_especifico(self):
        """P10.15/F6.2 — lease inválido: 0 transmissões e erro específico."""
        self.bridge.claim(self.mission, target_observation=self._observation())
        claim = self.bridge._claims[self.mission.mission_id]
        bad = replace(claim, lease_id="lease-invalido",
                      request=replace(claim.request, request_id="req-invalida"))
        self.bridge._claims[self.mission.mission_id] = bad
        with self.assertRaisesRegex(BridgeError, "reserva/lease divergente|sem reenvio"):
            self.bridge.transmit(self.mission.mission_id)
        self.assertEqual(0, len(self.transport.transmit_calls))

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


    # --- P10.11 -------------------------------------------------------
    def _reconcile(self):
        self.bridge.claim(self.mission, target_observation=self._observation())
        self.bridge.transmit(self.mission.mission_id)
        self.bridge.confirm_delivery(self.mission.mission_id)
        self.transport.simulate_deliver(self.mission.operation_id)
        auth = self._authenticated()
        self.transport.simulate_report(self.mission.operation_id, auth.report)
        self.bridge.observe(self.mission.mission_id, report=auth, **self._approver())
        return auth

    def test_aprovacao_expirada_falha_fechado(self):
        with self.store.db._write() as conn:
            row = conn.execute(
                "SELECT approval_json FROM transport_approvals WHERE mission_id=?",
                (self.mission.mission_id,)).fetchone()
            material = json.loads(row["approval_json"])
            material["expires_at"] = cc.iso(cli.NOW - timedelta(seconds=1))
            raw = cc.canonical_json(material)
            conn.execute(
                "UPDATE transport_approvals SET approval_json=?, approval_sha256=? "
                "WHERE mission_id=?",
                (raw, __import__("hashlib").sha256(raw.encode()).hexdigest(),
                 self.mission.mission_id))
        self.bridge.claim(self.mission)
        with self.assertRaises(ApprovalError):
            SupervisedTransportBridge(self._store(), self.transport).restore(self.mission)

    def test_aprovacao_revogada_efetiva_falha_fechado(self):
        digest = self.store._digest
        self.bridge.claim(self.mission)
        with self.store.db._write() as conn:
            conn.execute(
                "INSERT INTO authorization_revocations (authorization_digest, approver_id, "
                "approver_key_fingerprint, trust_policy_sha256, revoked_at, recorded_at, "
                "reason, nonce, signature, signature_sha256) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (digest, self.store._signer.approver_id, self.store._signer.fingerprint,
                 self.store._allowlist.digest(), cc.iso(cli.NOW), cc.iso(cli.NOW),
                 "revogacao", "nonce-rev", "sig", "sha"))
        with self.assertRaises(ApprovalError):
            SupervisedTransportBridge(self._store(), self.transport).restore(self.mission)

    def test_revogacao_futura_nao_invalida_aprovacao(self):
        digest = self.store._digest
        self.bridge.claim(self.mission)
        with self.store.db._write() as conn:
            conn.execute(
                "INSERT INTO authorization_revocations (authorization_digest, approver_id, "
                "approver_key_fingerprint, trust_policy_sha256, revoked_at, recorded_at, "
                "reason, nonce, signature, signature_sha256) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (digest, self.store._signer.approver_id, self.store._signer.fingerprint,
                 self.store._allowlist.digest(),
                 cc.iso(cli.NOW + timedelta(hours=1)), cc.iso(cli.NOW),
                 "revogacao futura", "nonce-future", "sig", "sha"))
        claim = SupervisedTransportBridge(self._store(), self.transport).restore(self.mission)
        self.assertEqual(self.mission.mission_id, claim.mission_id)

    def test_recuperacao_valida_e_reuso_de_aprovacao_consumida(self):
        self.bridge.claim(self.mission)
        claim = SupervisedTransportBridge(self._store(), self.transport).restore(self.mission)
        self.assertEqual(self.mission.mission_id, claim.mission_id)
        self.bridge.transmit(self.mission.mission_id)
        self.bridge.confirm_delivery(self.mission.mission_id)
        self.transport.simulate_deliver(self.mission.operation_id)
        auth = self._authenticated()
        self.transport.simulate_report(self.mission.operation_id, auth.report)
        self.bridge.observe(self.mission.mission_id, report=auth, **self._approver())
        with self.assertRaises(ApprovalError):
            self.bridge.approve(self.mission, envelope=self.store._envelope,
                                signature=self.store._signature)

    def test_supervisor_integrado_apos_conclusao_autenticada(self):
        with self.assertRaises(BridgeError):
            supervisor_propose_next(
                self.bridge, self.mission, mission_id="MISS-NEXT-I",
                operation_id="OP-NEXT-I", objective="próximo ponto")
        self._reconcile()
        nxt = supervisor_propose_next(
            self.bridge, self.mission, mission_id="MISS-NEXT-I",
            operation_id="OP-NEXT-I", objective="próximo ponto")
        self.assertIsNone(self.store.db.get(nxt.mission_id))
        self.assertEqual(1, len(self.transport.transmit_calls))

    def test_unicidade_banco_e_legado_duplicado(self):
        self.bridge.claim(self.mission)
        self.bridge._ensure_claims_table()
        with self.store.db._read() as conn:
            ddl = conn.execute(
                "SELECT sql FROM sqlite_master WHERE name='transport_claims'").fetchone()["sql"]
        self.assertIn("mission_id TEXT PRIMARY KEY", ddl.replace("\n", " "))
        with self.store.db._write() as conn:
            conn.execute("DROP TABLE transport_claims")
            conn.execute(
                "CREATE TABLE transport_claims (mission_id TEXT, lease_id TEXT, "
                "acquired_at TEXT, PRIMARY KEY (mission_id, lease_id))")
            conn.execute("INSERT INTO transport_claims VALUES (?,?,?)",
                         (self.mission.mission_id, "a", cc.iso(cli.NOW)))
            conn.execute("INSERT INTO transport_claims VALUES (?,?,?)",
                         (self.mission.mission_id, "b", cc.iso(cli.NOW)))
        with self.assertRaises(BridgeError):
            self.bridge._ensure_claims_table()

    def test_transmit_concorrente_com_barreira_deterministica(self):
        """P10.17/F6 — transmit() produtivo original, disputa efetiva entre 2
        instâncias. Sincronização por dependência sintética (start gate), sem
        sobrescrever bridge/transmit. Barreira NÃO depende de 2 chegarem ao
        transporte (só o vencedor chega)."""
        class CountingTransport(cc.SimulatedTransport):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self.transmit_entered = 0
                self._lock = threading.Lock()

            def transmit(self, request):
                with self._lock:
                    self.transmit_entered += 1
                return super().transmit(request)

        transport = CountingTransport((self.target,))
        b1 = SupervisedTransportBridge(self.store, transport)
        b2 = SupervisedTransportBridge(self._store(), transport)
        b1.approve(self.mission, envelope=self.store._envelope,
                   signature=self.store._signature)
        b2.approve(self.mission, envelope=self.store._envelope,
                   signature=self.store._signature)
        # Claim único no ledger; ambas as instâncias competem pelo mesmo claim.
        claim = b1.claim(self.mission, target_observation=self._observation())
        b1._claims[self.mission.mission_id] = claim
        b2._claims[self.mission.mission_id] = claim

        # Prova: transmit produtivo original, sem sobrescrita.
        self.assertIs(b1.transmit.__func__, SupervisedTransportBridge.transmit)
        self.assertIs(b2.transmit.__func__, SupervisedTransportBridge.transmit)

        start = threading.Barrier(2)

        def go(bridge):
            start.wait(timeout=5)
            try:
                bridge.transmit(self.mission.mission_id)
                return 1
            except BridgeError:
                return 0

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(go, (b1, b2)))
        self.assertEqual(1, sum(results))
        self.assertEqual(1, len(transport.transmit_calls))
        self.assertEqual(1, transport.transmit_entered)

    def _try(self, bridge, mission_id):
        try:
            bridge.transmit(mission_id)
            return 1
        except BridgeError:
            return 0

    def test_forja_de_hash_falha_fechado(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        stored_receipt = self.store.db.get(self.mission.mission_id).receipt_sha256 or "0" * 64
        stored_lease = self.store._lease_id or ""
        rep = sample_report(self.mission)
        sig = self.store._signer.sign(
            report_signing_material(rep, receipt_sha256="1" * 64, lease_id=stored_lease),
            namespace="bt-coord-transport-report-v1", directory=self.store_dir)
        bad_hash = AuthenticatedReport(rep, sig, "1" * 64, stored_lease)
        with self.assertRaises(ApprovalError):
            bad_hash.validate(
                operation_id=self.mission.operation_id, mission_id=self.mission.mission_id,
                agent_id=self.mission.target_agent,
                session_id=self.mission.target_session_id,
                allowlist=self.store._allowlist, now=cli.NOW,
                expected_receipt_sha256=stored_receipt,
                expected_lease_id=stored_lease, **self._approver())

    def test_forja_de_lease_falha_fechado(self):
        self.bridge.claim(self.mission)
        self.bridge.transmit(self.mission.mission_id)
        stored_receipt = self.store.db.get(self.mission.mission_id).receipt_sha256 or "0" * 64
        stored_lease = self.store._lease_id or ""
        rep = sample_report(self.mission)
        sig = self.store._signer.sign(
            report_signing_material(rep, receipt_sha256=stored_receipt, lease_id="lease-forjado"),
            namespace="bt-coord-transport-report-v1", directory=self.store_dir)
        bad_lease = AuthenticatedReport(rep, sig, stored_receipt, "lease-forjado")
        with self.assertRaises(ApprovalError):
            bad_lease.validate(
                operation_id=self.mission.operation_id, mission_id=self.mission.mission_id,
                agent_id=self.mission.target_agent,
                session_id=self.mission.target_session_id,
                allowlist=self.store._allowlist, now=cli.NOW,
                expected_receipt_sha256=stored_receipt,
                expected_lease_id=stored_lease, **self._approver())



if __name__ == "__main__":
    unittest.main(verbosity=2)
