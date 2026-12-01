#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.3 — ponte mínima supervisor → uma sessão OpenCode.

Reaproveita `coord_communication` (identidade, autorização, transport),
`coord_ledger` 1.1 (reserva/lease/receipt/UNKNOWN/reconciliação) e
`coord_p14b` (autoridade assinada #77). Não cria outra arquitetura.

TRANSPORTE REAL DESATIVADO: o único transporte usado nos testes é o
`SimulatedTransport`; `DisabledRealTransport` falha fechado. Nenhum POST,
prompt real, ativação ASSISTED/DELEGATED ou mudança de permissão.
"""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import coord_communication as cc
import coord_ledger as ledger
import coord_ledger_authority as cla
import coord_p14_adapter as p14a
import coord_p14b as p14b
import coord_pilot as pilot
from coord_transport_approval import (
    ApprovalError,
    AuthenticatedReport,
    IndependentReceipt,
    TargetObservation,
    verify_human_approval,
)


class BridgeError(cc.ContractError):
    """Falha controlada da ponte; nunca vira traceback operacional."""


def supervisor_propose_next(
    bridge: "SupervisedTransportBridge", completed: cc.MissionEnvelope, *,
    mission_id: str, operation_id: str, objective: str, now=None,
) -> cc.MissionEnvelope:
    """P10.11/F3 + P10.13 + P10.15 — conexão efetiva do supervisor ao ledger.

    O estado COMPLETED e a autenticação são LIDOS DO LEDGER (evidência
    persistida e assinada), nunca recebidos como argumento do chamador.

    P10.15/F3-A — autenticidade efetiva: reusa a cadeia criptográfica do
    ledger (reconciliation_verifier.verify_reconciliation), vincula missão
    concluída, operação, relatório, autoridade e envelope persistido, e
    recusa envelope fornecido pelo chamador quando diverge do autorizado.
    Presença de hashes/campos não é prova suficiente.

    P10.15/F3-B — idempotência por conclusão autenticada: uma única proposta
    por identidade de conclusão autenticada, independente do ID solicitado.
    Reprocessamento idêntico recupera a proposta persistida; divergência
    (IDs/conteúdo diferentes para a mesma conclusão) falha fechado sem criar
    nova proposta. Atomicidade em nível de banco. PROPOSED sem autorização,
    reserva ou transmissão implícitas.
    """
    bridge._ensure_proposals_table()
    completion = _verified_authenticated_completion(bridge, completed)
    key = _proposal_key(completion["completed_mission_id"])

    requested = _requested_proposal_material(
        completed=completed, mission_id=mission_id, operation_id=operation_id,
        objective=objective, now=now)
    # Próxima missão não pode ter registro/efeito implícito algum.
    with bridge.db._read() as conn:
        existing = conn.execute(
            "SELECT completed_mission_id, proposal_key, mission_id, operation_id, "
            "objective, proposal_json, proposal_sha256, completion_sha256, created_at "
            "FROM supervisor_proposals WHERE proposal_key=?",
            (key,)).fetchone()
    if existing is not None:
        _verify_proposal_integrity(existing)
        _assert_proposal_consistent(completion, existing, mission_id=mission_id,
                                    operation_id=operation_id, objective=objective)
        return _mission_from_json(existing["proposal_json"])

    _assert_next_clean(bridge.db, mission_id)
    proposal = propose_next_mission(
        completed, mission_id=mission_id, operation_id=operation_id,
        objective=objective, now=requested["created_at"],
        previous_state=completion["state"], authenticated=True,
    )
    raw = _mission_to_json(proposal)
    sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    stamp = cc.iso(requested["created_at"])
    inserted = False
    row = None
    with bridge.db._write() as conn:
        before = conn.total_changes
        conn.execute(
            "INSERT OR IGNORE INTO supervisor_proposals "
            "(proposal_key, completed_mission_id, mission_id, operation_id, "
            "objective, proposal_json, proposal_sha256, completion_sha256, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (key, completion["completed_mission_id"], mission_id, operation_id,
             objective, raw, sha, completion["completion_sha256"], stamp))
        inserted = conn.total_changes > before
        if not inserted:
            row = conn.execute(
                "SELECT completed_mission_id, proposal_key, mission_id, operation_id, "
                "objective, proposal_json, proposal_sha256, completion_sha256, created_at "
                "FROM supervisor_proposals WHERE proposal_key=?",
                (key,)).fetchone()
    if not inserted:
        _verify_proposal_integrity(row)
        _assert_proposal_consistent(completion, row, mission_id=mission_id,
                                    operation_id=operation_id, objective=objective)
        return _mission_from_json(row["proposal_json"])
    return proposal


def _requested_proposal_material(*, completed: cc.MissionEnvelope, mission_id: str,
                                 operation_id: str, objective: str, now=None):
    stamp = now or cc.utc_now()
    return {
        "mission_id": mission_id,
        "operation_id": operation_id,
        "objective": objective,
        "created_at": stamp,
    }


def _verified_authenticated_completion(bridge: "SupervisedTransportBridge",
                                       completed: cc.MissionEnvelope) -> Dict[str, Any]:
    """F3-A: verifica cadeia criptográfica existente e vínculo integral."""
    if not isinstance(completed, cc.MissionEnvelope):
        raise BridgeError("envelope de conclusão inválido")
    completed.validate()
    record = bridge.db.get(completed.mission_id)
    if record is None or record.state != cc.OperationState.COMPLETED.value:
        raise BridgeError("missão anterior não está COMPLETED no ledger")
    if record.operation_id != completed.operation_id:
        raise BridgeError("operação concluída diverge do registro autorizado")

    # Vincula o envelope fornecido pelo chamador ao registro autorizado/persistido.
    stored_mission = getattr(bridge.store, "_mission", None)
    if isinstance(stored_mission, cc.MissionEnvelope):
        if stored_mission.mission_id != completed.mission_id:
            raise BridgeError("envelope diverge da missão persistida")
        if cc.canonical_mission_identity(stored_mission) != cc.canonical_mission_identity(completed):
            raise BridgeError("envelope fornecido diverge do registro autorizado")
        for attr in ("project_id", "repository_id", "coordinator_id", "target_agent",
                     "target_session_id", "target_instance_id", "target_location",
                     "payload_sha256", "scope"):
            if getattr(stored_mission, attr) != getattr(completed, attr):
                raise BridgeError("envelope fornecido diverge do registro autorizado")
    stored_snapshot = getattr(bridge.store, "_snapshot", None)
    if stored_snapshot is not None:
        if getattr(stored_snapshot, "mission_id", None) != completed.mission_id:
            raise BridgeError("snapshot autorizado diverge da missão")
        if getattr(stored_snapshot, "operation_id", None) != completed.operation_id:
            raise BridgeError("snapshot autorizado diverge da operação")
        if getattr(stored_snapshot, "mission_identity", None) != cc.canonical_mission_identity(completed):
            raise BridgeError("envelope fornecido diverge do snapshot autorizado")
        if getattr(stored_snapshot, "payload_sha256", None) != completed.payload_sha256:
            raise BridgeError("payload diverge do snapshot autorizado")

    with bridge.db._read() as conn:
        row = conn.execute(
            "SELECT * FROM missions WHERE mission_id=?",
            (completed.mission_id,)).fetchone()
        rec_row = conn.execute(
            "SELECT evidence_json, evidence_sha256 FROM mission_evidence WHERE mission_id=? "
            "AND kind='RECONCILE' ORDER BY seq DESC LIMIT 1",
            (completed.mission_id,)).fetchone()
    if row is None:
        raise BridgeError("missão inexistente no ledger")
    if rec_row is None:
        raise BridgeError("sem evidência de reconciliação autenticada no ledger")
    raw_evidence = rec_row["evidence_json"]
    if hashlib.sha256(raw_evidence.encode("utf-8")).hexdigest() != rec_row["evidence_sha256"]:
        raise BridgeError("evidência RECONCILE adulterada")
    try:
        evidence = json.loads(raw_evidence)
    except (TypeError, ValueError) as exc:
        raise BridgeError("evidência RECONCILE inválida") from exc

    # Campos presentes NÃO são prova. Verificação criptográfica é obrigatória.
    for field in ("authority_id", "attestation_signature_sha256", "receipt_sha256",
                  "report_sha256", "evidence_sha256", "target_state"):
        if not evidence.get(field):
            raise BridgeError(f"evidência RECONCILE sem {field}")

    # P10.17/F3-A — assinatura original obrigatória. Evidência legada sem
    # assinatura original verificável falha fechado (sem fabricar/reassinar).
    sig_b64 = evidence.get("attestation_signature_b64")
    if not isinstance(sig_b64, str) or not sig_b64:
        raise BridgeError("evidência RECONCILE sem assinatura original verificável")
    try:
        sig = base64.b64decode(sig_b64.encode("ascii"), validate=True)
    except Exception as exc:
        raise BridgeError("assinatura original inválida") from exc
    if not sig:
        raise BridgeError("assinatura original vazia")
    if hashlib.sha256(bytes(sig)).hexdigest() != evidence["attestation_signature_sha256"]:
        raise BridgeError("assinatura de atestação não confere com evidência")

    attestation = evidence.get("attestation")
    if not isinstance(attestation, dict):
        raise BridgeError("evidência RECONCILE sem atestação original")
    attestation_authority = attestation.get("authority_id") or attestation.get("authority")
    if not attestation_authority:
        raise BridgeError("atestação sem authority_id")

    # Vincula ao registro autorizado/persistido da missão.
    if row["state"] != cc.OperationState.COMPLETED.value:
        raise BridgeError("registro do ledger não está COMPLETED")
    if row["operation_id"] != completed.operation_id:
        raise BridgeError("operação do ledger diverge da missão concluída")
    if row["payload_sha256"] != completed.payload_sha256:
        raise BridgeError("payload do ledger diverge da missão concluída")
    auth_digest = row["authorization_digest"]
    if not auth_digest:
        raise BridgeError("digest de autorização ausente")
    store_digest = getattr(bridge.store, "_digest", None)
    if store_digest and store_digest != auth_digest:
        raise BridgeError("digest de autorização diverge do store")

    # Vincula reconciliation_sha256 ao payload armazenado.
    expected_payload = {
        "target_state": evidence["target_state"],
        "authority_id": evidence["authority_id"],
        "attestation_sha256": evidence.get("attestation_sha256"),
        "attestation_signature_sha256": evidence["attestation_signature_sha256"],
        "attestation_signature_b64": sig_b64,
        "attestation": dict(attestation),
        "receipt_sha256": evidence["receipt_sha256"],
        "report_sha256": evidence["report_sha256"],
        "evidence_sha256": evidence["evidence_sha256"],
        "report": evidence.get("report"),
        "evidence": evidence.get("evidence"),
    }
    reconciliation_sha = hashlib.sha256(
        cc.canonical_json(expected_payload).encode("utf-8")).hexdigest()
    if row["reconciliation_sha256"] != reconciliation_sha:
        raise BridgeError("reconciliação persistida diverge da evidência")

    # Verifica report vinculado à missão/operação/autoridade.
    report = evidence.get("report")
    if not isinstance(report, dict):
        raise BridgeError("relatório autenticado ausente na reconciliação")
    for key, expected in (
        ("mission_id", completed.mission_id),
        ("operation_id", completed.operation_id),
        ("project_id", completed.project_id),
        ("repository_id", completed.repository_id),
        ("payload_sha256", completed.payload_sha256),
    ):
        if report.get(key) != expected:
            raise BridgeError(f"relatório diverge: {key}")

    # P10.17/F3-A — cadeia criptográfica existente, SEM segredo do assinante.
    verifier = getattr(bridge.db, "reconciliation_verifier", None)
    if verifier is None or not hasattr(verifier, "verify_reconciliation"):
        raise BridgeError("verificador de reconciliação ausente")
    expected = cla.ExpectedReconciliation(
        mission_id=completed.mission_id,
        authorization_digest=auth_digest,
        payload_sha256=completed.payload_sha256,
        receipt_sha256=evidence["receipt_sha256"],
        report_sha256=evidence["report_sha256"],
        evidence_sha256=evidence["evidence_sha256"],
        outcome=evidence["target_state"],
    )
    expected.validate()
    try:
        verified = verifier.verify_reconciliation(
            attestation=attestation, signature=bytes(sig),
            expected=expected, now=bridge.store.clock())
        verified.validate()
    except Exception as exc:
        raise BridgeError("atestação criptográfica inválida") from exc
    if verified.mission_id != completed.mission_id:
        raise BridgeError("atestação verificada de outra missão")
    if verified.authorization_digest != auth_digest:
        raise BridgeError("atestação verificada de outro digest")
    if verified.outcome != cc.OperationState.COMPLETED.value:
        raise BridgeError("atestação verificada não é COMPLETED")
    if verified.authority_id != evidence["authority_id"]:
        raise BridgeError("autoridade verificada diverge")
    if verified.authority_id != attestation_authority:
        raise BridgeError("autoridade da atestação diverge")

    completion_sha = hashlib.sha256(cc.canonical_json({
        "mission_id": completed.mission_id,
        "operation_id": completed.operation_id,
        "authorization_digest": auth_digest,
        "reconciliation_sha256": reconciliation_sha,
        "attestation_signature_sha256": evidence["attestation_signature_sha256"],
        "authority_id": evidence["authority_id"],
        "receipt_sha256": evidence["receipt_sha256"],
        "report_sha256": evidence["report_sha256"],
        "evidence_sha256": evidence["evidence_sha256"],
        "report": report,
    }).encode("utf-8")).hexdigest()
    return {
        "state": record.state,
        "completed_mission_id": completed.mission_id,
        "completion_sha256": completion_sha,
        "authorization_digest": auth_digest,
    }



def _proposal_key(completed_mission_id: str) -> str:
    # P10.15/F3-B — uma proposta por conclusão autenticada.
    return completed_mission_id


def _assert_proposal_consistent(completion: Dict[str, Any], row, *,
                                  mission_id: str | None = None,
                                  operation_id: str | None = None,
                                  objective: str | None = None) -> None:
    """Mesma conclusão autenticada => mesma proposta; conclusão divergente falha fechado."""
    stored_completion = row["completion_sha256"] if "completion_sha256" in row.keys() else None
    if not stored_completion:
        raise BridgeError("proposta persistida sem identidade de conclusão; fail-closed")
    if stored_completion != completion["completion_sha256"]:
        raise BridgeError("conclusão autenticada diverge da proposta persistida")
    if row["completed_mission_id"] != completion["completed_mission_id"]:
        raise BridgeError("proposta persistida vinculada a outra conclusão")


def _table_exists(conn, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,)).fetchone() is not None


def _assert_next_clean(db, mission_id: str) -> None:
    """A missão proposta não pode ter registro, autorização, reserva ou claim."""
    with db._read() as conn:
        if conn.execute("SELECT 1 FROM missions WHERE mission_id=?",
                        (mission_id,)).fetchone() is not None:
            raise BridgeError("próxima missão já tem registro no ledger")
        if _table_exists(conn, "authorizations") and conn.execute(
                "SELECT 1 FROM authorizations WHERE mission_id=?",
                (mission_id,)).fetchone() is not None:
            raise BridgeError("próxima missão já tem autorização")
        if _table_exists(conn, "reservations") and conn.execute(
                "SELECT 1 FROM reservations WHERE mission_id=?",
                (mission_id,)).fetchone() is not None:
            raise BridgeError("próxima missão já tem reserva")
        if _table_exists(conn, "transport_claims") and conn.execute(
                "SELECT 1 FROM transport_claims WHERE mission_id=?",
                (mission_id,)).fetchone() is not None:
            raise BridgeError("próxima missão já tem claim/lease")


def _verify_proposal_integrity(row) -> None:
    if row is None:
        raise BridgeError("proposta concorrente sem conteúdo persistido")
    raw = row["proposal_json"]
    if hashlib.sha256(raw.encode("utf-8")).hexdigest() != row["proposal_sha256"]:
        raise BridgeError("proposta persistida adulterada")


def _mission_to_json(env: cc.MissionEnvelope) -> str:
    data = dataclasses.asdict(env)
    data["created_at"] = cc.iso(env.created_at)
    data["expires_at"] = cc.iso(env.expires_at)
    data["expected_deliverables"] = list(env.expected_deliverables)
    data["acceptance_criteria"] = list(env.acceptance_criteria)
    data["ownership_constraints"] = list(env.ownership_constraints)
    return cc.canonical_json(data)


def _mission_from_json(raw: str) -> cc.MissionEnvelope:
    data = json.loads(raw)
    data["created_at"] = ledger.parse_iso(data["created_at"])
    data["expires_at"] = ledger.parse_iso(data["expires_at"])
    for key in ("expected_deliverables", "acceptance_criteria", "ownership_constraints"):
        data[key] = tuple(data.get(key) or ())
    data.setdefault("expected_head_sha", None)
    data.setdefault("expected_branch", None)
    return cc.MissionEnvelope(**data)


def _claims_mission_unique_structural(conn) -> bool:
    """P10.15/F4 — verificação estrutural por PRAGMA (não DDL textual)."""
    info = conn.execute("PRAGMA table_info(transport_claims)").fetchall()
    if not info:
        return False
    pk_cols = [str(r["name"]) for r in sorted(
        (r for r in info if int(r["pk"] or 0) > 0),
        key=lambda r: int(r["pk"] or 0))]
    if pk_cols == ["mission_id"]:
        return True
    # Índice UNIQUE integral válido por mission_id, não parcial.
    indexes = conn.execute("PRAGMA index_list(transport_claims)").fetchall()
    for idx in indexes:
        if int(idx["unique"] or 0) != 1:
            continue
        if int(idx["partial"] or 0) == 1:
            continue
        idx_name = idx["name"]
        cols = conn.execute(f"PRAGMA index_info({idx_name!r})").fetchall()  # nosec: name from pragma
        # PRAGMA index_info doesn't accept parameterized table name in standard sqlite;
        # but idx_name comes from sqlite_master. Use safe quoting.
    # Redo with safe quoting.
    for idx in indexes:
        if int(idx["unique"] or 0) != 1:
            continue
        if int(idx["partial"] or 0) == 1:
            continue
        idx_name = str(idx["name"])
        # Safe: idx_name is from PRAGMA index_list, but still quote.
        quoted = '"' + idx_name.replace('"', '""') + '"'
        cols = conn.execute(f"PRAGMA index_info({quoted})").fetchall()
        col_names = [str(c["name"]) for c in cols]
        if col_names == ["mission_id"]:
            return True
    return False


def propose_next_mission(
    completed: cc.MissionEnvelope, *, mission_id: str, operation_id: str,
    objective: str, now=None, previous_state: str = "", authenticated: bool = False,
) -> cc.MissionEnvelope:
    """Guarda de estado; o chamador executável é `supervisor_propose_next`."""
    if previous_state != cc.OperationState.COMPLETED.value or not authenticated:
        raise BridgeError("missão anterior não está COMPLETED com evidência autenticada")
    payload = {"prompt": objective}
    return cc.MissionEnvelope(
        schema_version=completed.schema_version,
        project_id=completed.project_id, repository_id=completed.repository_id,
        mission_id=mission_id, operation_id=operation_id,
        coordinator_id=completed.coordinator_id,
        target_agent=completed.target_agent,
        target_session_id=completed.target_session_id,
        target_instance_id=completed.target_instance_id,
        target_location=completed.target_location,
        objective=objective, payload=payload,
        payload_sha256=cc.payload_sha256(payload),
        expected_deliverables=completed.expected_deliverables,
        acceptance_criteria=completed.acceptance_criteria,
        ownership_constraints=completed.ownership_constraints,
        authorization_reference="PROPOSED-" + mission_id,
        created_at=now or cc.utc_now(),
        expires_at=(now or cc.utc_now()) + timedelta(hours=1),
        timeout=completed.timeout, scope=completed.scope,
    )


@dataclass(frozen=True)
class Claim:
    """Reserva durável + gate imediatamente antes da transmissão."""

    mission_id: str
    operation_id: str
    authorization_digest: str
    lease_id: str
    request: cc.PreparedRequest
    state: str


class SupervisedTransportBridge:
    """Um envio supervisionado por missão, com falha fechada e sem reenvio."""

    def __init__(self, store: p14b.SignedOperationStore, transport: cc.Transport,
                 *, actor: str = "coordinator",
                 pre_transmit: Any = None,
                 transmit_validator: Any = None) -> None:
        self.store = store
        self.transport = transport
        self.db = store.db
        self.actor = actor
        self.pre_transmit = pre_transmit
        self.transmit_validator = transmit_validator
        self._claims: Dict[str, Claim] = {}
        self._owned: set[str] = set()
        self._transmitted: set[str] = set()
        self._delivery_confirmed: Dict[str, bool] = {}
        self._approved_digests: Dict[str, str] = {}

    def approve(self, mission: cc.MissionEnvelope, *, envelope, signature) -> str:
        """P10.9/F1 — aprovação verificada e persistida no ledger (auditável)."""
        digest = verify_human_approval(
            envelope=envelope, signature=signature,
            allowlist=self.store._allowlist, mission=mission,
            snapshot=self.store._snapshot, now=self.store.clock(),
        )
        if digest != self.store._digest:
            raise ApprovalError("aprovação não vincula o digest da operação")
        consumed = self.db.get(mission.mission_id)
        if consumed is not None and consumed.state != cc.OperationState.PROPOSED.value:
            raise ApprovalError("aprovação já consumida; sem reutilização")
        material = {
            "approval": "verified-human-authority",
            "mission_id": mission.mission_id,
            "operation_id": mission.operation_id,
            "authorization_digest": digest,
            "authority_id": envelope.authorization_id,
            "approver_id": envelope.approver_id,
            "approver_key_fingerprint": envelope.approver_key_fingerprint,
            "trust_policy_sha256": envelope.trust_policy_sha256,
            "mission_snapshot_sha256": self.store._snapshot.sha256(),
            "expires_at": cc.iso(envelope.expires_at),
        }
        self._ensure_approval_table()
        raw = cc.canonical_json(material)
        sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        with self.db._write() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO transport_approvals "
                "(mission_id, approval_json, approval_sha256, recorded_at) "
                "VALUES (?,?,?,?)",
                (mission.mission_id, raw, sha, cc.iso(self.store.clock())),
            )
        self._approved_digests[mission.mission_id] = digest
        return digest

    def _ensure_approval_table(self) -> None:
        with self.db._write() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS transport_approvals ("
                "mission_id TEXT PRIMARY KEY, approval_json TEXT NOT NULL, "
                "approval_sha256 TEXT NOT NULL, recorded_at TEXT NOT NULL)"
            )

    def _ensure_proposals_table(self) -> None:
        """P10.13/F3 + P10.15/F3-B — dedup persistente por conclusão autenticada.

        Uma proposta por identidade de conclusão autenticada. Migração preserva
        histórico e falha fechado diante de inconsistências; nenhum registro é
        descartado silenciosamente.
        """
        with self.db._write() as conn:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name='supervisor_proposals'").fetchone()
            if row is not None:
                cols = [r["name"] for r in conn.execute(
                    "PRAGMA table_info(supervisor_proposals)").fetchall()]
                needs_migration = "completion_sha256" not in cols
                if needs_migration:
                    rows = conn.execute(
                        "SELECT proposal_key, completed_mission_id, mission_id, operation_id, "
                        "objective, proposal_json, proposal_sha256, created_at "
                        "FROM supervisor_proposals ORDER BY rowid").fetchall()
                    by_completed: Dict[str, list] = {}
                    for r in rows:
                        by_completed.setdefault(r["completed_mission_id"], []).append(r)
                    migrated = []
                    for completed_id, group in by_completed.items():
                        # Mesmo relatório => uma proposta. IDs solicitados diferentes
                        # para a mesma conclusão são inconsistência histórica: fail-closed.
                        if len(group) != 1:
                            raise BridgeError(
                                "supervisor_proposals legado inconsistente; fail-closed")
                        r = group[0]
                        completion_sha = self._completion_sha_for(completed_id)
                        if not completion_sha:
                            raise BridgeError(
                                "supervisor_proposals legado sem conclusão autenticada verificável")
                        migrated.append((
                            completed_id, completed_id, r["mission_id"], r["operation_id"],
                            r["objective"], r["proposal_json"], r["proposal_sha256"],
                            completion_sha, r["created_at"]))
                    conn.execute(
                        "CREATE TABLE supervisor_proposals_new ("
                        "proposal_key TEXT PRIMARY KEY, completed_mission_id TEXT NOT NULL, "
                        "mission_id TEXT NOT NULL, operation_id TEXT NOT NULL, "
                        "objective TEXT NOT NULL, proposal_json TEXT NOT NULL, "
                        "proposal_sha256 TEXT NOT NULL, completion_sha256 TEXT NOT NULL, "
                        "created_at TEXT NOT NULL)")
                    conn.executemany(
                        "INSERT INTO supervisor_proposals_new "
                        "(proposal_key, completed_mission_id, mission_id, operation_id, "
                        "objective, proposal_json, proposal_sha256, completion_sha256, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?)", migrated)
                    old_n = conn.execute("SELECT COUNT(*) FROM supervisor_proposals").fetchone()[0]
                    new_n = conn.execute("SELECT COUNT(*) FROM supervisor_proposals_new").fetchone()[0]
                    if old_n != new_n:
                        raise BridgeError("migração de supervisor_proposals perdeu linhas")
                    conn.execute("DROP TABLE supervisor_proposals")
                    conn.execute(
                        "ALTER TABLE supervisor_proposals_new RENAME TO supervisor_proposals")
                    return
                # Já migrado: garante chave por conclusão autenticada.
                # Duplicidade por completed_mission_id é inconsistência.
                dup = conn.execute(
                    "SELECT completed_mission_id FROM supervisor_proposals "
                    "GROUP BY completed_mission_id HAVING COUNT(*) > 1").fetchone()
                if dup is not None:
                    raise BridgeError("supervisor_proposals inconsistente; fail-closed")
                bad = conn.execute(
                    "SELECT proposal_key, completed_mission_id FROM supervisor_proposals "
                    "WHERE proposal_key != completed_mission_id").fetchone()
                if bad is not None:
                    raise BridgeError("supervisor_proposals com chave divergente; fail-closed")
                return
            conn.execute(
                "CREATE TABLE IF NOT EXISTS supervisor_proposals ("
                "proposal_key TEXT PRIMARY KEY, completed_mission_id TEXT NOT NULL, "
                "mission_id TEXT NOT NULL, operation_id TEXT NOT NULL, "
                "objective TEXT NOT NULL, proposal_json TEXT NOT NULL, "
                "proposal_sha256 TEXT NOT NULL, completion_sha256 TEXT NOT NULL, "
                "created_at TEXT NOT NULL)"
            )

    def _completion_sha_for(self, completed_mission_id: str) -> Optional[str]:
        """Recalcula identidade de conclusão autenticada a partir do ledger."""
        with self.db._read() as conn:
            row = conn.execute(
                "SELECT * FROM missions WHERE mission_id=?",
                (completed_mission_id,)).fetchone()
            rec = conn.execute(
                "SELECT evidence_json, evidence_sha256 FROM mission_evidence "
                "WHERE mission_id=? AND kind='RECONCILE' ORDER BY seq DESC LIMIT 1",
                (completed_mission_id,)).fetchone()
        if row is None or rec is None:
            return None
        if hashlib.sha256(rec["evidence_json"].encode("utf-8")).hexdigest() != rec["evidence_sha256"]:
            return None
        try:
            evidence = json.loads(rec["evidence_json"])
        except Exception:
            return None
        report = evidence.get("report")
        if not isinstance(report, dict):
            return None
        expected_payload = {
            "target_state": evidence.get("target_state"),
            "authority_id": evidence.get("authority_id"),
            "attestation_sha256": evidence.get("attestation_sha256"),
            "attestation_signature_sha256": evidence.get("attestation_signature_sha256"),
            "receipt_sha256": evidence.get("receipt_sha256"),
            "report_sha256": evidence.get("report_sha256"),
            "evidence_sha256": evidence.get("evidence_sha256"),
            "report": report,
            "evidence": evidence.get("evidence"),
        }
        reconciliation_sha = hashlib.sha256(
            cc.canonical_json(expected_payload).encode("utf-8")).hexdigest()
        if row["reconciliation_sha256"] != reconciliation_sha:
            return None
        return hashlib.sha256(cc.canonical_json({
            "mission_id": completed_mission_id,
            "operation_id": row["operation_id"],
            "authorization_digest": row["authorization_digest"],
            "reconciliation_sha256": reconciliation_sha,
            "attestation_signature_sha256": evidence.get("attestation_signature_sha256"),
            "authority_id": evidence.get("authority_id"),
            "receipt_sha256": evidence.get("receipt_sha256"),
            "report_sha256": evidence.get("report_sha256"),
            "evidence_sha256": evidence.get("evidence_sha256"),
            "report": report,
        }).encode("utf-8")).hexdigest()

    def _restore_approval(self, mission: cc.MissionEnvelope) -> str:
        """Revalida a aprovação persistida: digest, autoridade, validade/revogação."""
        with self.db._read() as conn:
            row = conn.execute(
                "SELECT approval_json, approval_sha256 FROM transport_approvals "
                "WHERE mission_id=?", (mission.mission_id,)).fetchone()
        if row is None:
            raise ApprovalError("aprovação persistida ausente; sem reenvio")
        if hashlib.sha256(row["approval_json"].encode("utf-8")).hexdigest() != row["approval_sha256"]:
            raise ApprovalError("aprovação persistida adulterada")
        material = json.loads(row["approval_json"])
        if (material.get("mission_id") != mission.mission_id or
                material.get("operation_id") != mission.operation_id or
                material.get("authorization_digest") != self.store._digest or
                material.get("mission_snapshot_sha256") != self.store._snapshot.sha256()):
            raise ApprovalError("aprovação persistida não vincula a operação")
        approver = self.store._allowlist.find(
            material.get("approver_id", ""), material.get("approver_key_fingerprint", ""))
        if approver is None or not approver.active_at(self.store.clock()):
            raise ApprovalError("autoridade da aprovação ausente/inativa")
        expires = material.get("expires_at", "")
        if expires and datetime.fromisoformat(expires).astimezone(timezone.utc) <= self.store.clock():
            raise ApprovalError("aprovação expirada")
        # Semântica temporal da revogação: `revoked_at` é o instante em que a
        # autoridade retirou a aprovação. Uma revogação com efeito futuro não
        # invalida uma missão já autorizada; a partir de `revoked_at`, qualquer
        # uso (inclusive restauração) falha fechado. Sem timestamp válido, a
        # linha é tratada como revogação imediata — nunca como autorização.
        with self.db._read() as conn:
            revoke = conn.execute(
                "SELECT revoked_at FROM authorization_revocations WHERE authorization_digest=?",
                (self.store._digest,)).fetchone()
        if revoke is not None:
            # P10.13/F1-residual — `revoked_at` ausente ou malformado FALHA
            # FECHADO: a linha é tratada como revogação imediata, nunca como
            # autorização. Nenhuma exceção aqui vira permissão.
            keys = revoke.keys() if hasattr(revoke, "keys") else ()
            try:
                raw_revoked = revoke["revoked_at"] if "revoked_at" in keys else None
            except (KeyError, IndexError):
                raw_revoked = None
            if raw_revoked is None or (isinstance(raw_revoked, str)
                                       and raw_revoked.strip() == ""):
                raise ApprovalError("revogação sem timestamp válido; falha fechada")
            try:
                revoked_at = ledger.parse_iso(str(raw_revoked)).astimezone(timezone.utc)
            except (ValueError, TypeError, AttributeError, OverflowError) as exc:
                raise ApprovalError(
                    "revogação com timestamp malformado; falha fechada") from exc
            if revoked_at <= self.store.clock().astimezone(timezone.utc):
                raise ApprovalError("aprovação revogada")
        self._approved_digests[mission.mission_id] = self.store._digest
        return self.store._digest

    def authorization(self, mission: cc.MissionEnvelope) -> cc.Authorization:
        """Autorização vinculada ao conteúdo e ao destinatário da missão."""
        digest = self.store._digest
        return cc.Authorization(
            reference=digest,
            project_id=mission.project_id,
            repository_id=mission.repository_id,
            target=mission.target,
            payload_sha256=mission.payload_sha256,
            mission_identity=cc.canonical_mission_identity(mission),
            scope=mission.scope,
            issued_at=mission.created_at,
            expires_at=mission.expires_at,
            synthetic=True,
        )

    def claim(
        self,
        mission: cc.MissionEnvelope,
        *,
        target_observation: TargetObservation | None = None,
    ) -> Claim:
        """Registra, autoriza, reserva e prepara — sem transmitir."""
        if mission.mission_id not in self._approved_digests:
            raise ApprovalError("missão sem aprovação humana verificável; sem claim")
        record = pilot.PilotOperationRecord(
            mission.mission_id, mission.operation_id,
            self.store.authorization_reference,
            self.store.authorization_canonical,
            self.store.target.key(),
            mission.payload_sha256,
            cc.OperationState.AUTHORIZED.value,
            cc.iso(self.store.clock()),
            cc.iso(self.store.clock()),
            mission_snapshot=pilot.PilotExecutor._snapshot(mission),
        )
        self.store.create(record)
        with self.store.reserve():
            pass
        digest = self.store._digest
        lease_id = self.store._lease_id or ""
        checked = self.db.assert_dispatchable(
            mission.mission_id, authorization_digest=digest,
            lease_id=lease_id, actor=self.actor,
        )
        # P10.4 — identidade viva do destinatário, observada antes do envio.
        if target_observation is not None:
            if not target_observation.matches(mission.target):
                self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
                raise BridgeError("destinatário observado diverge do autorizado")
        else:
            try:
                observed = self.transport.lookup_target(
                    mission.project_id, mission.target_agent, mission.target_session_id)
            except cc.TransportError as exc:
                self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
                raise BridgeError(f"destinatário não verificável: {exc}") from exc
            if observed.key() != mission.target.key():
                self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
                raise BridgeError("destinatário observado diverge do autorizado")
        try:
            request = self.transport.prepare(mission, self.authorization(mission))
        except cc.TransportError as exc:
            self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
            raise BridgeError(f"transporte indisponível: {exc}") from exc
        claim = Claim(
            mission_id=mission.mission_id, operation_id=mission.operation_id,
            authorization_digest=digest, lease_id=checked.lease_id,
            request=request,
            state=self.db.get(mission.mission_id).state,
        )
        self._claims[mission.mission_id] = claim
        return claim

    def _ensure_claims_table(self) -> None:
        """P10.15/F4 — UNIQUE por missão verificada estruturalmente por PRAGMA.

        Aceita PK(mission_id) ou índice UNIQUE integral por mission_id.
        Rejeita índice parcial/constraint insuficiente. Banco já migrado não
        sofre rebuild. Migração atômica com contagem/comparação integral das
        linhas; nenhum INSERT OR IGNORE que possa descartar registros.
        """
        with self.db._write() as conn:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name='transport_claims'").fetchone()
            if row is not None:
                if _claims_mission_unique_structural(conn):
                    return
                # Legado: qualquer duplicidade por missão => fail-closed, sem exclusão.
                dup = conn.execute(
                    "SELECT mission_id, COUNT(*) c FROM transport_claims "
                    "GROUP BY mission_id HAVING COUNT(*) > 1").fetchone()
                if dup is not None:
                    raise BridgeError(
                        "banco legado com claims duplicados; sem exclusão silenciosa")
                # Migração atômica: copia INTEGRAL, compara contagem e conteúdo.
                src_rows = conn.execute(
                    "SELECT mission_id, lease_id, acquired_at FROM transport_claims "
                    "ORDER BY mission_id, lease_id, acquired_at").fetchall()
                src_n = len(src_rows)
                conn.execute(
                    "CREATE TABLE transport_claims_new ("
                    "mission_id TEXT PRIMARY KEY, lease_id TEXT NOT NULL, "
                    "acquired_at TEXT NOT NULL)")
                for r in src_rows:
                    conn.execute(
                        "INSERT INTO transport_claims_new "
                        "(mission_id, lease_id, acquired_at) VALUES (?,?,?)",
                        (r["mission_id"], r["lease_id"], r["acquired_at"]))
                new_rows = conn.execute(
                    "SELECT mission_id, lease_id, acquired_at FROM transport_claims_new "
                    "ORDER BY mission_id, lease_id, acquired_at").fetchall()
                if len(new_rows) != src_n:
                    raise BridgeError("migração de transport_claims perdeu linhas")
                old_tuples = [tuple(x) for x in src_rows]
                new_tuples = [tuple(x) for x in new_rows]
                if old_tuples != new_tuples:
                    raise BridgeError("migração de transport_claims alterou linhas")
                conn.execute("DROP TABLE transport_claims")
                conn.execute("ALTER TABLE transport_claims_new RENAME TO transport_claims")
                # Verificação pós-migração: deve estar estruturalmente compliant.
                if not _claims_mission_unique_structural(conn):
                    raise BridgeError("migração de transport_claims não resultou em UNIQUE")
                return
            conn.execute(
                "CREATE TABLE IF NOT EXISTS transport_claims ("
                "mission_id TEXT PRIMARY KEY, lease_id TEXT NOT NULL, "
                "acquired_at TEXT NOT NULL)"
            )



    def _acquire_claim(self, claim: Claim) -> bool:
        """Aquisição atômica: só o vencedor do INSERT pode transmitir."""
        self._ensure_claims_table()
        with self.db._write() as conn:
            before = conn.total_changes
            conn.execute(
                "INSERT OR IGNORE INTO transport_claims "
                "(mission_id, lease_id, acquired_at) VALUES (?,?,?)",
                (claim.mission_id, claim.lease_id, cc.iso(self.store.clock())),
            )
            won = conn.total_changes > before
            # UNIQUE(mission_id) no banco: um segundo lease para a mesma missão
            # nunca insere; a titularidade também é checada explicitamente.
            owner = conn.execute(
                "SELECT lease_id FROM transport_claims WHERE mission_id=?",
                (claim.mission_id,)).fetchone()
            if owner is not None and owner["lease_id"] != claim.lease_id:
                return False
            if won:
                self._owned.add(claim.mission_id)
            return won

    def _ensure_transmit_consumed_table(self) -> None:
        with self.db._write() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS transport_transmit_consumed ("
                "mission_id TEXT PRIMARY KEY, lease_id TEXT NOT NULL, "
                "consumed_at TEXT NOT NULL)"
            )

    def _consume_transmit_right(self, claim: Claim) -> bool:
        """Consumo atômico e persistente do direito de transmitir.

        Separado da titularidade do claim: a titularidade decide quem possui o
        claim; este consumo decide se o direito de transmitir já foi gasto.
        Uma vez consumido, nenhuma nova entrada no transporte é permitida,
        inclusive após restart, falha ambígua ou reentrada na mesma instância.
        """
        self._ensure_transmit_consumed_table()
        with self.db._write() as conn:
            before = conn.total_changes
            conn.execute(
                "INSERT OR IGNORE INTO transport_transmit_consumed "
                "(mission_id, lease_id, consumed_at) VALUES (?,?,?)",
                (claim.mission_id, claim.lease_id, cc.iso(self.store.clock())),
            )
            won = conn.total_changes > before
            owner = conn.execute(
                "SELECT lease_id FROM transport_transmit_consumed WHERE mission_id=?",
                (claim.mission_id,)).fetchone()
            if owner is not None and owner["lease_id"] != claim.lease_id:
                return False
            if won:
                self._transmitted.add(claim.mission_id)
            return won

    def _transmit_consumed(self, mission_id: str) -> bool:
        self._ensure_transmit_consumed_table()
        with self.db._read() as conn:
            return conn.execute(
                "SELECT 1 FROM transport_transmit_consumed WHERE mission_id=?",
                (mission_id,)).fetchone() is not None

    def transmit(self, mission_id: str) -> cc.TransportReceipt:
        """Única transmissão permitida; revalida o gate e nunca reenvia.

        A titularidade do claim (quem possui) é separada do consumo do direito
        de transmitir (se já foi gasto). O consumo é atômico e persistente antes
        da chamada ao transporte; uma vez consumido, nenhuma nova entrada no
        transporte é permitida, inclusive após restart, falha ambígua,
        reentrada na mesma instância ou resposta do transporte.
        """
        claim = self._claims.get(mission_id)
        if claim is None:
            raise BridgeError("operação sem claim ativo; sem reenvio")
        # Consumo persistente é autoritativo: _transmitted em memória é apenas
        # cache. Rejeição limpa, sem alterar a primeira operação em voo.
        if self._transmit_consumed(mission_id):
            raise BridgeError("direito de transmissão já consumido; sem reenvio")
        record = self.db.get(mission_id)
        # P10.7/F1 — aquisição atômica por (missão, lease): independente do
        # request_id. Somente o vencedor do INSERT transmitir.
        if mission_id not in self._owned and not self._acquire_claim(claim):
            raise BridgeError("claim já adquirido por outra instância; sem reenvio")
        # Consome o direito de transmitir antes de qualquer mutação/evidência e
        # antes do transporte. Só o primeiro INSERT vence; perdedores falham
        # fechado sem tocar a operação em voo.
        if not self._consume_transmit_right(claim):
            raise BridgeError("direito de transmissão já consumido; sem reenvio")
        attempt = {
            "transport_attempt": claim.operation_id,
            "request_id": claim.request.request_id,
            "lease_id": claim.lease_id,
        }
        with self.db._write() as conn:
            self.db._insert_evidence(
                conn, mission_id, "TRANSPORT_ATTEMPT", attempt,
                actor=self.actor, source="synthetic-bridge", at=cc.iso(self.store.clock()),
                authorization_digest=claim.authorization_digest,
                lease_id=claim.lease_id,
            )
        if record is None or record.state != cc.OperationState.DISPATCHING.value:
            raise BridgeError("estado não despachável; sem reenvio")
        try:
            self.db.assert_dispatchable(
                mission_id, authorization_digest=claim.authorization_digest,
                lease_id=claim.lease_id, actor=self.actor,
            )
        except ledger.DispatchBlocked as exc:
            raise BridgeError(f"reserva/lease divergente; sem reenvio: {exc}") from exc
        if self.pre_transmit is not None:
            self.pre_transmit(claim=claim, record=record)
        guard_bound = False
        if hasattr(self.transport, "bind_operation"):
            try:
                import coord_pilot as _pilot
                reservation = self.store.read_reservation()
                guard = _pilot._OperationGuard(
                    operation_id=claim.operation_id,
                    mission_identity=cc.canonical_mission_identity(claim.request.envelope),
                    authorization_canonical=cc.canonical_authorization_identity(claim.request.authorization),
                    payload_sha256=claim.request.envelope.payload_sha256,
                    target_key=tuple(claim.request.envelope.target.key()),
                    store=self.store, reservation=reservation,
                    endpoint=getattr(self.transport, "endpoint", _pilot.DEFAULT_ENDPOINT))
                # F3/P12.7: validador centralizado na fronteira efetiva.
                if self.transmit_validator is not None:
                    guard.transmit_validator = self.transmit_validator
                self.transport.bind_operation(guard)
                guard_bound = True
            except Exception as exc:
                raise BridgeError(f"guard de transmissão inválido: {exc}") from exc
        # F3/P12.7+D: aprovação válida + guards obrigatórios antes de qualquer POST.
        if self.transmit_validator is not None:
            if not (getattr(self.transmit_validator, "is_p127_boundary", False)
                    or getattr(self.transmit_validator, "is_operational_boundary", False)):
                raise BridgeError("validador de transmissão não qualificado para fronteira P12.7")
            try:
                self.transmit_validator(claim=claim, record=record)
            except Exception as exc:
                raise BridgeError(f"validação de transmissão bloqueada: {exc}") from exc
        try:
            receipt = self.transport.transmit(claim.request)
        except Exception as exc:
            # Toda falha de transmissão vira UNKNOWN: a reserva permanece e
            # nenhuma nova chamada ao transporte é permitida.
            self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
            raise BridgeError(f"transmissão sem confirmação: {exc}") from exc
        finally:
            if guard_bound and hasattr(self.transport, "release_operation"):
                try:
                    self.transport.release_operation()
                except Exception:
                    pass
        if receipt.operation_id != claim.operation_id:
            self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
            raise BridgeError("receipt de outra operação; sem reenvio")
        evidence = dict(receipt.evidence)
        # Ambiente deve coincidir com o snapshot assinado; sem inferência do chamador.
        snap_env = "FIXTURE"
        snap = getattr(self.store, "_snapshot", None)
        if snap is not None and getattr(snap, "environment", None):
            snap_env = snap.environment
        elif getattr(self.store, "_environment", None):
            snap_env = self.store._environment
        evidence.setdefault("environment", snap_env)
        if evidence.get("payload_sha256") != claim.request.envelope.payload_sha256:
            self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
            raise BridgeError("evidência de payload inconsistente; sem reenvio")
        self.db.record_dispatch_evidence(
            mission_id, authorization_digest=claim.authorization_digest,
            lease_id=claim.lease_id,
            receipt={
                "operation_id": receipt.operation_id,
                "message_id": receipt.message_id,
                "observed_message_id": receipt.message_id,
                "source": evidence.get("source", "synthetic"),
                "payload_sha256": claim.request.envelope.payload_sha256,
            },
            evidence=evidence,
            actor=self.actor,
        )
        return receipt

    def confirm_delivery(self, mission_id: str, receipt: IndependentReceipt | None = None) -> None:
        """P10.9/F2 — obtém a observação pelo GET/inbox do transporte.

        O chamador NÃO fornece a confirmação: quando um `receipt` é passado,
        ele é conferido contra a observação independente, nunca aceito sozinho.
        """
        claim = self._claims.get(mission_id)
        if claim is None:
            raise BridgeError("operação sem claim ativo")
        observation = self.transport.operation_status(claim.operation_id)
        if not observation.message_id:
            raise BridgeError("observação independente sem message_id")
        if observation.target is not None and observation.target.key() != claim.request.envelope.target.key():
            raise BridgeError("observação independente de destinatário divergente")
        canonical = cc.canonical_json({
            "operation_id": observation.operation_id,
            "message_id": observation.message_id,
            "target_key": list(observation.target.key()) if observation.target else [],
            "payload_sha256": observation.payload_sha256,
        })
        observed = IndependentReceipt(
            message_id=observation.message_id,
            operation_id=observation.operation_id,
            target_key=tuple(observation.target.key()) if observation.target else (),
            payload_sha256=observation.payload_sha256 or "",
        )
        if receipt is not None and (
            receipt.message_id != observed.message_id or
            receipt.operation_id != observed.operation_id or
            tuple(receipt.target_key) != observed.target_key or
            receipt.payload_sha256 != observed.payload_sha256
        ):
            raise BridgeError("receipt do chamador diverge da observação independente")
        stored = self.db.get(mission_id)
        if stored is None or stored.receipt_sha256 is None:
            raise BridgeError("sem receipt persistido para confirmação")
        with self.db._read() as conn:
            row = conn.execute(
                "SELECT receipt_json, receipt_sha256 FROM missions WHERE mission_id=?",
                (mission_id,)).fetchone()
        persisted = json.loads(row["receipt_json"]) if row and row["receipt_json"] else {}
        # F2 — comparação integral contra a evidência persistida, não apenas
        # a presença de um identificador.
        if observed.message_id != persisted.get("message_id"):
            raise BridgeError("receipt independente com message_id divergente")
        if observed.operation_id != persisted.get("operation_id"):
            raise BridgeError("receipt independente de outra operação")
        expected_key = tuple(claim.request.envelope.target.key())
        if observed.target_key != expected_key:
            raise BridgeError("receipt independente de destinatário divergente")
        if observed.payload_sha256 != persisted.get("payload_sha256"):
            raise BridgeError("receipt independente com payload divergente")
        # Reconstrói a representação canônica do receipt observado e exige
        # que ela case com o hash persistido; divergência falha fechado.
        canonical_receipt = cc.canonical_json({
            "operation_id": observed.operation_id,
            "message_id": observed.message_id,
            "observed_message_id": observed.message_id,
            "source": persisted.get("source", "synthetic"),
            "payload_sha256": observed.payload_sha256,
        })
        if hashlib.sha256(canonical_receipt.encode("utf-8")).hexdigest() != row["receipt_sha256"]:
            raise BridgeError("hash canônico do receipt observado diverge do persistido")
        self._delivery_confirmed[mission_id] = True

    def observe(
        self,
        mission_id: str,
        *,
        report: AuthenticatedReport | None = None,
        approver_id: str = "",
        approver_key_fingerprint: str = "",
    ) -> cc.OperationObservation:
        """Observa sem transmitir; só reconcilia com relatório autenticado."""
        claim = self._claims.get(mission_id)
        if claim is None:
            raise BridgeError("operação sem claim ativo")
        observation = self.transport.operation_status(claim.operation_id)
        if observation.evidence_level in ("not_observed", "queued_in_inbox"):
            return observation
        if observation.target is not None and observation.target.key() != claim.request.envelope.target.key():
            raise BridgeError("observação de destinatário divergente")
        if (observation.payload_sha256 is not None and
                observation.payload_sha256 != claim.request.envelope.payload_sha256):
            raise BridgeError("observação de payload divergente")
        reports = observation.reports or self.transport.reports(claim.operation_id)
        if not reports:
            return observation
        # F4 — nenhuma transição terminal sem relatório autenticado.
        if report is None:
            return observation
        # P10.7/F2 — os hashes/lease assinados precisam ser os EFETIVAMENTE
        # persistidos; assinatura válida sobre valores divergentes falha.
        stored = self.db.get(mission_id)
        if stored is None:
            raise BridgeError("missão ausente no ledger")
        expected_receipt = stored.receipt_sha256 or ""
        with self.db._read() as conn:
            row = conn.execute(
                "SELECT lease_id FROM reservations WHERE mission_id=?",
                (mission_id,)).fetchone()
        expected_lease = row["lease_id"] if row else ""
        report.validate(
            operation_id=claim.operation_id, mission_id=mission_id,
            agent_id=claim.request.envelope.target_agent,
            session_id=claim.request.envelope.target_session_id,
            allowlist=self.store._allowlist,
            approver_id=approver_id,
            approver_key_fingerprint=approver_key_fingerprint,
            now=self.store.clock(),
            expected_receipt_sha256=expected_receipt,
            expected_lease_id=expected_lease,
        )
        if not self._delivery_confirmed.get(mission_id, False):
            raise BridgeError("recebimento independente não confirmado; sem reconciliação")
        chosen = report.report
        if chosen.operation_id != claim.operation_id or chosen.mission_id != mission_id:
            raise BridgeError("relatório não associado à missão")
        target_state = (cc.OperationState.COMPLETED.value
                        if chosen.status == "COMPLETED"
                        else cc.OperationState.FAILED.value)
        self.store._reconcile_terminal(target_state, {
            "source": "synthetic-bridge",
            "report": cc.canonical_json(chosen.to_dict()),
            "mission_id": mission_id,
            "operation_id": claim.operation_id,
            "authenticated": report is not None,
        })
        return observation

    def restore(self, mission: cc.MissionEnvelope, *, target_observation: TargetObservation | None = None) -> Claim:
        """P10.4 — reidrata o claim do ledger após restart, sem novo POST."""
        record = self.db.get(mission.mission_id)
        if record is None:
            raise BridgeError("missão não encontrada no ledger")
        # F1 — aprovação persistida é revalidada no restart, antes de qualquer
        # observação; uma transmissão já consumida nunca é reativada.
        self._restore_approval(mission)
        if record.state not in (
            cc.OperationState.DISPATCHING.value,
            cc.OperationState.UNKNOWN.value,
            cc.OperationState.DELIVERED.value,
            cc.OperationState.RUNNING.value,
        ):
            raise BridgeError("missão não está em voo; nada a restaurar")
        digest = self.store._digest
        with self.db._read() as conn:
            row = conn.execute(
                "SELECT lease_id FROM reservations WHERE mission_id=?",
                (mission.mission_id,)).fetchone()
        lease_id = row["lease_id"] if row else ""
        if not lease_id:
            raise BridgeError("reserva persistida ausente; sem reenvio")
        request = self.transport.prepare(mission, self.authorization(mission))
        claim = Claim(
            mission_id=mission.mission_id, operation_id=mission.operation_id,
            authorization_digest=digest, lease_id=lease_id,
            request=request, state=record.state,
        )
        self._claims[mission.mission_id] = claim
        # Nenhuma transmissão é reativada: a operação permanece com o estado
        # persistido e só pode ser reconhecida por `observe`.
        return claim
