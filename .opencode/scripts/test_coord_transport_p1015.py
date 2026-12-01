#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.15 — garantias semânticas (F3-A/F3-B/F4/F6)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import base64
import coord_communication as cc
import coord_ledger as ledger
import coord_ledger_authority as cla
import coord_p14b as p14b
import coord_pilot_cli as cli
from coord_transport_approval import (
    ApprovalError,
    AuthenticatedReport,
    TargetObservation,
    report_signing_material,
)
from coord_transport_bridge import BridgeError, SupervisedTransportBridge, supervisor_propose_next
from test_communication import report as sample_report


class P1015Tests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p1015-")
        self.store_dir = self.td.name
        ctx = cli._fixture_context(store_dir=self.store_dir)
        self.mission = ctx["mission"]
        self.target = ctx["auth"].target
        self.store = ctx["store"]
        self.transport = cc.SimulatedTransport((self.target,))

    def tearDown(self):
        self.td.cleanup()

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

    def _scalar(self, sql, args=()):
        with self.store.db._read() as conn:
            try:
                return conn.execute(sql, args).fetchone()[0]
            except Exception as e:
                if "no such table" in str(e).lower():
                    return 0
                raise

    # --- F3-A ----------------------------------------------------------
    def test_f3a_evidencia_forgada_campos_arbitrarios_falha_fechado(self):
        bridge = self._reconciled()
        with self.store.db._write() as conn:
            row = conn.execute(
                "SELECT evidence_json, evidence_sha256, seq FROM mission_evidence "
                "WHERE mission_id=? AND kind='RECONCILE' ORDER BY seq DESC LIMIT 1",
                (self.mission.mission_id,)).fetchone()
            payload = json.loads(row["evidence_json"])
            payload["attestation_signature_sha256"] = "a" * 64
            payload["authority_id"] = "forjado"
            raw = cc.canonical_json(payload)
            conn.execute(
                "UPDATE mission_evidence SET evidence_json=?, evidence_sha256=? WHERE seq=?",
                (raw, __import__("hashlib").sha256(raw.encode()).hexdigest(), row["seq"]))
        with self.assertRaises(BridgeError):
            supervisor_propose_next(
                bridge, self.mission, mission_id="MISS-NEXT-F3A",
                operation_id="OP-NEXT-F3A", objective="proximo")
        self.assertEqual(0, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))

    def test_f3a_envelope_chamador_divergente_rejeitado(self):
        bridge = self._reconciled()
        tampered = self.mission  # same id, but mutate a critical field via replace
        from dataclasses import replace
        tampered = replace(self.mission, objective="objetivo adulterado")
        with self.assertRaises(BridgeError):
            supervisor_propose_next(
                bridge, tampered, mission_id="MISS-NEXT-F3A2",
                operation_id="OP-NEXT-F3A2", objective="proximo")
        self.assertEqual(0, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))

    # --- F3-B ----------------------------------------------------------
    def test_f3b_mesmo_relatorio_ids_diferentes_uma_proposta(self):
        self._reconciled()
        r1 = cli.propose_next(self.store, self.mission,
                              mission_id="MISS-A", operation_id="OP-A", objective="mesmo")
        r2 = cli.propose_next(self.store, self.mission,
                              mission_id="MISS-B", operation_id="OP-B", objective="mesmo")
        self.assertEqual(r1["mission_id"], r2["mission_id"])
        self.assertEqual(1, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))
        self.assertIsNone(self.store.db.get(r1["mission_id"]))

    def test_f3b_reprocessamento_identico_recupera(self):
        self._reconciled()
        r1 = cli.propose_next(self.store, self.mission,
                              mission_id="MISS-R", operation_id="OP-R", objective="x")
        r2 = cli.propose_next(self.store, self.mission,
                              mission_id="MISS-R", operation_id="OP-R", objective="x")
        self.assertEqual(r1, r2)
        self.assertEqual(1, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))

    def test_f3b_concorrencia_ids_diferentes_restart_real(self):
        self._reconciled()
        barrier = threading.Barrier(2)

        def call(mid, oid):
            barrier.wait(timeout=5)
            return cli.propose_next(self.store, self.mission,
                                    mission_id=mid, operation_id=oid, objective="conc")

        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = [pool.submit(call, "MISS-C1", "OP-C1"), pool.submit(call, "MISS-C2", "OP-C2")]
            results = [f.result(timeout=30) for f in futs]
        self.assertEqual(1, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))
        self.assertEqual(results[0]["mission_id"], results[1]["mission_id"])
        # restart real em novo processo
        code = r'''
import os, sys, json
sys.path.insert(0, sys.argv[1])
import coord_communication as cc, coord_pilot_cli as cli
from coord_transport_bridge import SupervisedTransportBridge
store_dir, mission_id = sys.argv[2], sys.argv[3]
ctx = cli._fixture_context(store_dir=store_dir)
# reabrir store existente (ledger persistido no store_dir)
store = ctx["store"]
# Forçar leitura persistida: a fixture cria store; o ledger do mesmo dir tem estado.
# Usamos o ledger diretamente via bridge nova.
bridge = SupervisedTransportBridge(store, cc.DisabledRealTransport())
# Não há missão COMPLETED no novo contexto de fixture - então testamos a persistência
# via leitura direta da tabela.
with store.db._read() as conn:
    n = conn.execute("SELECT COUNT(*) FROM supervisor_proposals").fetchone()[0]
    row = conn.execute("SELECT mission_id FROM supervisor_proposals LIMIT 1").fetchone()
print(json.dumps({"n": n, "mission_id": row["mission_id"] if row else None}))
'''
        # Persistência real: consultar tabela no mesmo store_dir por outro processo.
        # O fixture store usa store_dir; abrimos o ledger do mesmo caminho.
        proc = subprocess.run(
            [sys.executable, "-c",
             "import json,sqlite3,sys; db=sys.argv[1];\n"
             "c=sqlite3.connect(db); c.row_factory=sqlite3.Row;\n"
             "n=c.execute('SELECT COUNT(*) FROM supervisor_proposals').fetchone()[0];\n"
             "row=c.execute('SELECT mission_id FROM supervisor_proposals LIMIT 1').fetchone();\n"
             "print(json.dumps({'n':n,'mission_id':row['mission_id'] if row else None}))",
             os.path.join(self.store_dir, "ledger.db")],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(0, proc.returncode, proc.stderr + proc.stdout)
        got = json.loads(proc.stdout.strip())
        self.assertEqual(1, got["n"])
        self.assertEqual(results[0]["mission_id"], got["mission_id"])

    def test_f3b_migracao_legada_inconsistente_falha_fechado(self):
        with self.store.db._write() as conn:
            conn.execute("DROP TABLE IF EXISTS supervisor_proposals")
            conn.execute(
                "CREATE TABLE supervisor_proposals ("
                "proposal_key TEXT PRIMARY KEY, completed_mission_id TEXT NOT NULL, "
                "mission_id TEXT NOT NULL, operation_id TEXT NOT NULL, "
                "objective TEXT NOT NULL, proposal_json TEXT NOT NULL, "
                "proposal_sha256 TEXT NOT NULL, created_at TEXT NOT NULL)")
            conn.execute("INSERT INTO supervisor_proposals VALUES (?,?,?,?,?,?,?,?)",
                         ("c\x1fm1", "c", "m1", "o1", "obj", "{}", "00", "2026-01-01T00:00:00Z"))
            conn.execute("INSERT INTO supervisor_proposals VALUES (?,?,?,?,?,?,?,?)",
                         ("c\x1fm2", "c", "m2", "o2", "obj", "{}", "00", "2026-01-01T00:00:00Z"))
        bridge = SupervisedTransportBridge(self.store, self.transport)
        with self.assertRaises(BridgeError):
            bridge._ensure_proposals_table()
        with self.store.db._read() as conn:
            self.assertEqual(2, conn.execute("SELECT COUNT(*) FROM supervisor_proposals").fetchone()[0])

    # --- F4 ------------------------------------------------------------
    def test_f4_pk_mission_id_valido_sem_rebuild(self):
        db = self.store.db
        b = SupervisedTransportBridge(self.store, self.transport)
        b._ensure_claims_table()
        with db._read() as conn:
            before = conn.execute("SELECT sql FROM sqlite_master WHERE name='transport_claims'").fetchone()["sql"]
        b._ensure_claims_table()  # não deve rebuild
        with db._read() as conn:
            after = conn.execute("SELECT sql FROM sqlite_master WHERE name='transport_claims'").fetchone()["sql"]
        self.assertEqual(before, after)

    def test_f4_indice_unique_integral_valido(self):
        db = self.store.db
        with db._write() as conn:
            conn.execute("DROP TABLE IF EXISTS transport_claims")
            conn.execute("CREATE TABLE transport_claims (mission_id TEXT NOT NULL, lease_id TEXT NOT NULL, acquired_at TEXT NOT NULL)")
            conn.execute("CREATE UNIQUE INDEX ux_claim_mission ON transport_claims(mission_id)")
        SupervisedTransportBridge(self.store, self.transport)._ensure_claims_table()
        # sem rebuild: tabela ainda tem o índice
        with db._read() as conn:
            idx = conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='ux_claim_mission'").fetchone()
        self.assertIsNotNone(idx)

    def test_f4_indice_parcial_ou_insuficiente_rejeitado(self):
        db = self.store.db
        # parcial
        with db._write() as conn:
            conn.execute("DROP TABLE IF EXISTS transport_claims")
            conn.execute("CREATE TABLE transport_claims (mission_id TEXT NOT NULL, lease_id TEXT NOT NULL, acquired_at TEXT NOT NULL)")
            conn.execute("CREATE UNIQUE INDEX ux_partial ON transport_claims(mission_id) WHERE mission_id != ''")
            conn.execute("INSERT INTO transport_claims VALUES ('M1','L1','T1')")
        SupervisedTransportBridge(self.store, self.transport)._ensure_claims_table()  # migra, parcial não é aceito
        with db._read() as conn:
            pk = [r["name"] for r in conn.execute("PRAGMA table_info(transport_claims)").fetchall() if r["pk"]]
        self.assertEqual(["mission_id"], pk)
        # insuficiente (composite)
        with db._write() as conn:
            conn.execute("DROP TABLE IF EXISTS transport_claims")
            conn.execute("CREATE TABLE transport_claims (mission_id TEXT NOT NULL, lease_id TEXT NOT NULL, acquired_at TEXT NOT NULL, PRIMARY KEY(mission_id, lease_id))")
            conn.execute("INSERT INTO transport_claims VALUES ('M1','L1','T1')")
            conn.execute("INSERT INTO transport_claims VALUES ('M1','L2','T2')")
        with self.assertRaises(BridgeError):
            SupervisedTransportBridge(self.store, self.transport)._ensure_claims_table()

    def test_f4_migracao_atomica_contagem_comparacao_sem_insert_or_ignore(self):
        db = self.store.db
        with db._write() as conn:
            conn.execute("DROP TABLE IF EXISTS transport_claims")
            conn.execute("CREATE TABLE transport_claims (mission_id TEXT, lease_id TEXT, acquired_at TEXT)")
            conn.execute("INSERT INTO transport_claims VALUES ('M1','L1','T1')")
            conn.execute("INSERT INTO transport_claims VALUES ('M2','L2','T2')")
        with db._read() as conn:
            before = [tuple(r) for r in conn.execute(
                "SELECT mission_id,lease_id,acquired_at FROM transport_claims ORDER BY mission_id")]
        SupervisedTransportBridge(self.store, self.transport)._ensure_claims_table()
        with db._read() as conn:
            after = [tuple(r) for r in conn.execute(
                "SELECT mission_id,lease_id,acquired_at FROM transport_claims ORDER BY mission_id")]
        self.assertEqual(before, after)


class P1017F3ATests(unittest.TestCase):
    """P10.17/F3-A — verificação assimétrica, sem segredo do assinante."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p1017f3a-")
        self.store_dir = self.td.name
        ctx = cli._fixture_context(store_dir=self.store_dir)
        self.mission = ctx["mission"]
        self.target = ctx["auth"].target
        self.store = ctx["store"]
        self.transport = cc.SimulatedTransport((self.target,))

    def tearDown(self):
        self.td.cleanup()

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

    def _scalar(self, sql, args=()):
        with self.store.db._read() as conn:
            try:
                return conn.execute(sql, args).fetchone()[0]
            except Exception as e:
                if "no such table" in str(e).lower():
                    return 0
                raise

    def _reconcile_row(self):
        with self.store.db._read() as conn:
            return conn.execute(
                "SELECT evidence_json, evidence_sha256, seq FROM mission_evidence "
                "WHERE mission_id=? AND kind='RECONCILE' ORDER BY seq DESC LIMIT 1",
                (self.mission.mission_id,)).fetchone()

    def _tamper_reconcile(self, mutate):
        with self.store.db._write() as conn:
            row = conn.execute(
                "SELECT evidence_json, seq FROM mission_evidence "
                "WHERE mission_id=? AND kind='RECONCILE' ORDER BY seq DESC LIMIT 1",
                (self.mission.mission_id,)).fetchone()
            payload = json.loads(row["evidence_json"])
            mutate(payload)
            raw = cc.canonical_json(payload)
            conn.execute(
                "UPDATE mission_evidence SET evidence_json=?, evidence_sha256=? WHERE seq=?",
                (raw, __import__("hashlib").sha256(raw.encode()).hexdigest(), row["seq"]))
            # Também atualiza reconciliation_sha256 da missão para ficar coerente com payload
            # quando o teste quer isolar só a assinatura; testes de forja ajustam conforme necessário.
            conn.execute(
                "UPDATE missions SET reconciliation_json=?, reconciliation_sha256=? WHERE mission_id=?",
                (raw, __import__("hashlib").sha256(raw.encode()).hexdigest(), self.mission.mission_id))

    def test_assinatura_valida_verificada_sem_chave_privada(self):
        bridge = self._reconciled()
        # Verificador de leitura: só chave pública, sem signer/private key.
        approver = self.store._signer.approver_key(cli.NOW)
        pub_only = p14b.ReconciliationPort(approver=approver)
        self.assertFalse(hasattr(pub_only, "key"))
        row = self._reconcile_row()
        evidence = json.loads(row["evidence_json"])
        sig = base64.b64decode(evidence["attestation_signature_b64"])
        expected = cla.ExpectedReconciliation(
            mission_id=self.mission.mission_id,
            authorization_digest=self.store.db.get(self.mission.mission_id).authorization_digest,
            payload_sha256=self.mission.payload_sha256,
            receipt_sha256=evidence["receipt_sha256"],
            report_sha256=evidence["report_sha256"],
            evidence_sha256=evidence["evidence_sha256"],
            outcome=evidence["target_state"],
        )
        verified = pub_only.verify_reconciliation(
            attestation=evidence["attestation"], signature=sig,
            expected=expected, now=cli.NOW)
        self.assertEqual(self.mission.mission_id, verified.mission_id)
        # Caminho produtivo também aceita.
        res = cli.propose_next(self.store, self.mission,
                               mission_id="MISS-P1017-OK", operation_id="OP-P1017-OK",
                               objective="ok")
        self.assertEqual("PROPOSED", res["state"])

    def test_assinatura_adulterada_falha_fechado(self):
        bridge = self._reconciled()
        def mutate(p):
            sig = bytearray(base64.b64decode(p["attestation_signature_b64"]))
            sig[0] ^= 0x01
            p["attestation_signature_b64"] = base64.b64encode(bytes(sig)).decode("ascii")
            p["attestation_signature_sha256"] = __import__("hashlib").sha256(bytes(sig)).hexdigest()
        self._tamper_reconcile(mutate)
        with self.assertRaises(BridgeError):
            cli.propose_next(self.store, self.mission,
                             mission_id="MISS-P1017-BAD", operation_id="OP-P1017-BAD",
                             objective="x")
        self.assertEqual(0, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))

    def test_autoridade_divergente_falha_fechado(self):
        bridge = self._reconciled()
        def mutate(p):
            p["attestation"]["authority_id"] = "outro-autor"
            p["authority_id"] = "outro-autor"
        self._tamper_reconcile(mutate)
        with self.assertRaises(BridgeError):
            cli.propose_next(self.store, self.mission,
                             mission_id="MISS-P1017-AUTH", operation_id="OP-P1017-AUTH",
                             objective="x")
        self.assertEqual(0, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))

    def test_chave_publica_incorreta_falha_fechado(self):
        self._reconciled()
        # Verificador com chave pública diferente (não tem privada).
        other = p14b.SyntheticSigner(tempfile.mkdtemp(prefix="p1017-other-"))
        wrong_port = p14b.ReconciliationPort(approver=other.approver_key(cli.NOW))
        self.store.db.reconciliation_verifier = wrong_port
        with self.assertRaises(BridgeError):
            cli.propose_next(self.store, self.mission,
                             mission_id="MISS-P1017-KEY", operation_id="OP-P1017-KEY",
                             objective="x")
        self.assertEqual(0, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))

    def test_recuperacao_apos_restart(self):
        self._reconciled()
        # Restart: novo bridge/store reaberto, verificador apenas com chave pública.
        approver_pub = self.store._signer.approver_key(cli.NOW)
        # Garante que verificador não tem segredo do assinante.
        pub_port = p14b.ReconciliationPort(approver=approver_pub)
        self.assertFalse(hasattr(pub_port, "key"))
        # Simula restart: novo store apontando mesmo store_dir/ledger.
        store2 = p14b.SignedOperationStore(
            mission=self.mission, store_dir=self.store_dir,
            model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation()),
            now=cli.NOW, target=self.target,
            authorization_reference=self.mission.authorization_reference,
            authorization_canonical=self.mission.authorization_reference,
            clock=lambda: cli.NOW, cache_dir=self.store_dir)
        store2.db.reconciliation_verifier = pub_port
        res = cli.propose_next(store2, self.mission,
                               mission_id="MISS-P1017-RESTART", operation_id="OP-P1017-RESTART",
                               objective="restart")
        self.assertEqual("PROPOSED", res["state"])
        self.assertTrue(res["authorization_reference"].startswith("PROPOSED-"))
        self.assertIsNone(store2.db.get(res["mission_id"]))

    def test_legado_sem_assinatura_original_falha_fechado(self):
        bridge = self._reconciled()
        def mutate(p):
            p.pop("attestation_signature_b64", None)
            p.pop("attestation", None)
            # mantém sha/hashes para isolar ausência de assinatura original
        self._tamper_reconcile(mutate)
        with self.assertRaises(BridgeError):
            cli.propose_next(self.store, self.mission,
                             mission_id="MISS-P1017-LEG", operation_id="OP-P1017-LEG",
                             objective="x")
        self.assertEqual(0, self._scalar("SELECT COUNT(*) FROM supervisor_proposals"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
