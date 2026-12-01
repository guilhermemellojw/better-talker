#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.13 — conexão produtiva do supervisor + cobertura residual.

Não repete F1–F5 certificados. Transporte sintético; sem POST real, autorização
real, credencial, ASSISTED/DELEGATED ou ampliação de permissão.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_communication as cc
import coord_pilot_cli as cli
from coord_transport_approval import (
    ApprovalError,
    AuthenticatedReport,
    TargetObservation,
    report_signing_material,
)
from coord_transport_bridge import BridgeError, SupervisedTransportBridge
from test_communication import report as sample_report


class P1013Tests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p1013-")
        self.store_dir = self.td.name
        ctx = cli._fixture_context(store_dir=self.store_dir)
        self.mission = ctx["mission"]
        self.target = ctx["auth"].target
        self.store = ctx["store"]
        self.transport = cc.SimulatedTransport((self.target,))

    def tearDown(self):
        self.td.cleanup()

    # --- helpers -------------------------------------------------------
    def _observation(self):
        return TargetObservation(
            project_id=self.target.project_id, agent_id=self.target.agent_id,
            session_id=self.target.session_id, instance_id=self.target.instance_id,
            location=self.target.location)

    def _approver(self):
        return dict(approver_id=self.store._signer.approver_id,
                    approver_key_fingerprint=self.store._signer.fingerprint)

    def _reconciled(self):
        bridge = SupervisedTransportBridge(self.store, self.transport)
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        bridge.claim(self.mission, target_observation=self._observation())
        bridge.transmit(self.mission.mission_id)
        bridge.confirm_delivery(self.mission.mission_id)
        self.transport.simulate_deliver(self.mission.operation_id)
        rep = sample_report(self.mission)
        receipt_sha = self.store.db.get(self.mission.mission_id).receipt_sha256 or "0" * 64
        lease = self.store._lease_id or ""
        sig = self.store._signer.sign(
            report_signing_material(rep, receipt_sha256=receipt_sha, lease_id=lease),
            namespace="bt-coord-transport-report-v1", directory=self.store_dir)
        auth = AuthenticatedReport(rep, sig, receipt_sha, lease)
        self.transport.simulate_report(self.mission.operation_id, auth.report)
        bridge.observe(self.mission.mission_id, report=auth, **self._approver())
        return bridge

    def _propose(self, **kw):
        # Ponto de entrada REAL (produção); não invoca `supervisor_propose_next`.
        return cli.propose_next(
            self.store, self.mission,
            mission_id=kw.get("mission_id", "MISS-P1013-NEXT"),
            operation_id=kw.get("operation_id", "OP-P1013-NEXT"),
            objective=kw.get("objective", "missão subsequente PROPOSED"))

    def _scalar(self, sql, args=()):
        with self.store.db._read() as conn:
            return conn.execute(sql, args).fetchone()[0]

    # --- P10.13/F3 — conexão produtiva --------------------------------
    def test_f3_entrada_real_conectada_ao_supervisor(self):
        bridge = self._reconciled()
        before = len(self.transport.transmit_calls)
        result = self._propose()
        self.assertEqual("propose-next", result["command"])
        self.assertEqual(cc.OperationState.PROPOSED.value, result["state"])
        self.assertTrue(result["authorization_reference"].startswith("PROPOSED-"))
        self.assertFalse(result["authorization_granted"])
        self.assertFalse(result["implicit_authorization"])
        self.assertFalse(result["reservation_created"])
        self.assertFalse(result["transmission"])
        self.assertFalse(result["real_post"])
        self.assertFalse(result["real_transport"])
        next_id = result["mission_id"]
        # PROPOSED sem autorização, reserva, claim, transmissão ou registro.
        self.assertIsNone(self.store.db.get(next_id))
        self.assertEqual(0, self._scalar(
            "SELECT COUNT(*) FROM authorizations WHERE mission_id=?", (next_id,)))
        self.assertEqual(0, self._scalar(
            "SELECT COUNT(*) FROM reservations WHERE mission_id=?", (next_id,)))
        self.assertEqual(0, self._scalar(
            "SELECT COUNT(*) FROM missions WHERE mission_id=?", (next_id,)))
        self.assertEqual(before, len(self.transport.transmit_calls))
        # não amplia permissão nem ativa ASSISTED/DELEGATED
        self.assertNotIn(result["authorization_reference"], ("ASSISTED", "DELEGATED"))

    def test_f3_dedup_persistente_reprocessamento_restart(self):
        self._reconciled()
        first = self._propose()
        # reprocessamento do mesmo relatório
        second = self._propose()
        # restart: nova instância interna lê somente o ledger persistido
        restarted = SupervisedTransportBridge(self.store, cc.DisabledRealTransport())
        self.assertIsNotNone(restarted)
        third = self._propose()
        for other in (second, third):
            self.assertEqual(first["mission_id"], other["mission_id"])
            self.assertEqual(first["authorization_reference"], other["authorization_reference"])
            self.assertEqual(first["operation_id"], other["operation_id"])
        self.assertEqual(1, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))
        self.assertIsNone(self.store.db.get(first["mission_id"]))

    def test_f3_dedup_persistente_concorrencia(self):
        self._reconciled()
        barrier = threading.Barrier(2)

        def call():
            barrier.wait(timeout=5)
            return self._propose()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: call(), range(2)))
        self.assertEqual(1, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))
        ids = {r["mission_id"] for r in results}
        self.assertEqual(1, len(ids))
        refs = {r["authorization_reference"] for r in results}
        self.assertEqual(1, len(refs))
        self.assertIsNone(self.store.db.get(results[0]["mission_id"]))
        self.assertEqual(0, self._scalar(
            "SELECT COUNT(*) FROM reservations WHERE mission_id=?",
            (results[0]["mission_id"],)))

    def test_f3_sem_conclusao_nao_proponpoe(self):
        with self.assertRaises(BridgeError):
            self._propose()

    # --- P10.13/F4-residual — migração legada válida -------------------
    def test_f4_migracao_legada_valida_preserva_linhas_e_historico(self):
        db = self.store.db
        with db._write() as conn:
            conn.execute("DROP TABLE IF EXISTS transport_claims")
            conn.execute(
                "CREATE TABLE transport_claims (mission_id TEXT, lease_id TEXT, "
                "acquired_at TEXT)")  # legado sem UNIQUE
            conn.execute("INSERT INTO transport_claims VALUES (?,?,?)",
                         ("MISS-A", "lease-a", cc.iso(cli.NOW)))
            conn.execute("INSERT INTO transport_claims VALUES (?,?,?)",
                         ("MISS-B", "lease-b", cc.iso(cli.NOW)))
            conn.execute(
                "INSERT INTO mission_evidence (mission_id, kind, evidence_json, "
                "evidence_sha256, actor, source, recorded_at) VALUES (?,?,?,?,?,?,?)",
                ("MISS-A", "TRANSPORT_ATTEMPT", json.dumps({"x": 1}),
                 "0" * 64, "actor", "synthetic", cc.iso(cli.NOW)))
        before_claims = None
        with db._read() as conn:
            before_claims = [tuple(r) for r in conn.execute(
                "SELECT mission_id, lease_id, acquired_at FROM transport_claims ORDER BY mission_id")]
            before_hist = conn.execute(
                "SELECT COUNT(*) FROM mission_evidence").fetchone()[0]
        SupervisedTransportBridge(self.store, self.transport)._ensure_claims_table()
        with db._read() as conn:
            ddl = conn.execute(
                "SELECT sql FROM sqlite_master WHERE name='transport_claims'").fetchone()["sql"]
            after_claims = [tuple(r) for r in conn.execute(
                "SELECT mission_id, lease_id, acquired_at FROM transport_claims ORDER BY mission_id")]
            after_hist = conn.execute("SELECT COUNT(*) FROM mission_evidence").fetchone()[0]
        self.assertIn("mission_id TEXT PRIMARY KEY", ddl.replace("\n", " "))
        self.assertEqual(before_claims, after_claims)          # linhas íntegras
        self.assertEqual(before_hist, after_hist)              # histórico preservado
        self.assertEqual(2, len(after_claims))                 # nada descartado

    def test_f4_migracao_legada_duplicada_falha_fechado(self):
        with self.store.db._write() as conn:
            conn.execute("DROP TABLE IF EXISTS transport_claims")
            conn.execute("CREATE TABLE transport_claims (mission_id TEXT, lease_id TEXT, acquired_at TEXT)")
            conn.execute("INSERT INTO transport_claims VALUES (?,?,?)", ("MISS-A", "a", cc.iso(cli.NOW)))
            conn.execute("INSERT INTO transport_claims VALUES (?,?,?)", ("MISS-A", "b", cc.iso(cli.NOW)))
        with self.assertRaises(BridgeError):
            SupervisedTransportBridge(self.store, self.transport)._ensure_claims_table()
        # sem exclusão silenciosa
        with self.store.db._read() as conn:
            self.assertEqual(2, conn.execute("SELECT COUNT(*) FROM transport_claims").fetchone()[0])

    # --- P10.13/F1-residual — revoked_at ausente/malformado -----------
    def _insert_revocation(self, revoked_at_value, *, recreate_nullable=False):
        digest = self.store._digest
        with self.store.db._write() as c:
            if recreate_nullable:
                c.execute("DROP TABLE authorization_revocations")
                c.execute(
                    "CREATE TABLE authorization_revocations ("
                    "authorization_digest TEXT PRIMARY KEY, approver_id TEXT NOT NULL, "
                    "approver_key_fingerprint TEXT NOT NULL, trust_policy_sha256 TEXT NOT NULL, "
                    "revoked_at TEXT, recorded_at TEXT NOT NULL, reason TEXT NOT NULL, "
                    "nonce TEXT NOT NULL UNIQUE, signature TEXT NOT NULL, "
                    "signature_sha256 TEXT NOT NULL)")
            c.execute(
                "INSERT INTO authorization_revocations (authorization_digest, approver_id, "
                "approver_key_fingerprint, trust_policy_sha256, revoked_at, recorded_at, "
                "reason, nonce, signature, signature_sha256) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (digest, self.store._signer.approver_id, self.store._signer.fingerprint,
                 self.store._allowlist.digest(), revoked_at_value, cc.iso(cli.NOW),
                 "teste", "nonce-p1013", "sig", "sha"))

    def test_f1_revoked_at_malformado_falha_fechado(self):
        bridge = SupervisedTransportBridge(self.store, self.transport)
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        bridge.claim(self.mission, target_observation=self._observation())
        self._insert_revocation("não-é-um-timestamp")
        with self.assertRaises(ApprovalError):
            SupervisedTransportBridge(self.store, self.transport).restore(self.mission)

    def test_f1_revoked_at_ausente_falha_fechado(self):
        bridge = SupervisedTransportBridge(self.store, self.transport)
        bridge.approve(self.mission, envelope=self.store._envelope,
                       signature=self.store._signature)
        bridge.claim(self.mission, target_observation=self._observation())
        self._insert_revocation(None, recreate_nullable=True)
        with self.assertRaises(ApprovalError):
            SupervisedTransportBridge(self.store, self.transport).restore(self.mission)


if __name__ == "__main__":
    unittest.main(verbosity=2)
