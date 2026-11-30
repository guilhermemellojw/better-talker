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

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import coord_communication as cc
import coord_ledger as ledger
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
    """P10.11/F3 + P10.13 — conexão efetiva do supervisor ao ledger.

    O estado COMPLETED e a autenticação são LIDOS DO LEDGER (evidência
    persistida e assinada), nunca recebidos como argumento do chamador.

    P10.13/F3 — deduplicação persistente: uma única proposta por relatório
    autenticado terminal (`completed_mission_id` + `mission_id`), sobrevivendo
    a reprocessamento, concorrência e restart. A persistência da proposta
    (`supervisor_proposals`) NÃO é autorização, reserva nem transmissão: a
    missão proposta permanece sem registro em `missions`, `authorizations`,
    `reservations`, `transport_claims` e sem POST.
    """
    record = bridge.db.get(completed.mission_id)
    if record is None or record.state != cc.OperationState.COMPLETED.value:
        raise BridgeError("missão anterior não está COMPLETED no ledger")
    with bridge.db._read() as conn:
        row = conn.execute(
            "SELECT evidence_json FROM mission_evidence WHERE mission_id=? "
            "AND kind='RECONCILE' ORDER BY seq DESC LIMIT 1",
            (completed.mission_id,)).fetchone()
    if row is None:
        raise BridgeError("sem evidência de reconciliação autenticada no ledger")
    evidence = json.loads(row["evidence_json"])
    # A autenticidade é a atestação assinada verificada pelo ledger #80/#77,
    # persistida como `attestation_signature_sha256` + `authority_id`.
    verified = bool(evidence.get("attestation_signature_sha256")) and bool(
        evidence.get("authority_id"))
    if not verified:
        raise BridgeError("conclusão persistida sem autenticação verificável")

    key = _proposal_key(completed.mission_id, mission_id)
    bridge._ensure_proposals_table()
    # A próxima missão não pode ter registro/efeito implícito algum.
    _assert_next_clean(bridge.db, mission_id)
    with bridge.db._read() as conn:
        existing = conn.execute(
            "SELECT proposal_json, proposal_sha256 FROM supervisor_proposals "
            "WHERE proposal_key=?", (key,)).fetchone()
    if existing is not None:
        _verify_proposal_integrity(existing)
        return _mission_from_json(existing["proposal_json"])

    stamp = now or cc.utc_now()
    proposal = propose_next_mission(
        completed, mission_id=mission_id, operation_id=operation_id,
        objective=objective, now=stamp,
        previous_state=record.state, authenticated=True,
    )
    raw = _mission_to_json(proposal)
    sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    inserted = False
    row = None
    with bridge.db._write() as conn:
        before = conn.total_changes
        conn.execute(
            "INSERT OR IGNORE INTO supervisor_proposals "
            "(proposal_key, completed_mission_id, mission_id, operation_id, "
            "objective, proposal_json, proposal_sha256, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (key, completed.mission_id, mission_id, operation_id, objective,
             raw, sha, cc.iso(stamp)))
        inserted = conn.total_changes > before
        if not inserted:
            row = conn.execute(
                "SELECT proposal_json, proposal_sha256 FROM supervisor_proposals "
                "WHERE proposal_key=?", (key,)).fetchone()
    if not inserted:
        _verify_proposal_integrity(row)
        return _mission_from_json(row["proposal_json"])
    return proposal


def _proposal_key(completed_mission_id: str, mission_id: str) -> str:
    return completed_mission_id + "\x1f" + mission_id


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


def _claims_mission_unique(conn, ddl: str) -> bool:
    """`mission_id` PRIMARY KEY ou UNIQUE; via PRAGMA, não só string de DDL."""
    norm = ddl.replace(" ", "").lower()
    if ("unique(mission_id)" in norm or "primarykey(mission_id)" in norm
            or "missionidtextprimarykey" in norm):
        return True
    info = conn.execute("PRAGMA table_info(transport_claims)").fetchall()
    pk_cols = [str(r["name"]) for r in sorted(
        (r for r in info if int(r["pk"] or 0) > 0),
        key=lambda r: int(r["pk"] or 0))]
    if pk_cols == ["mission_id"]:
        return True
    for idx in conn.execute("PRAGMA index_list(transport_claims)").fetchall():
        if int(idx["unique"] or 0) != 1:
            continue
        cols = conn.execute(f"PRAGMA index_info({idx['name']})").fetchall()
        if len(cols) == 1 and str(cols[0]["name"]) == "mission_id":
            return True
    return False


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
                 *, actor: str = "coordinator") -> None:
        self.store = store
        self.transport = transport
        self.db = store.db
        self.actor = actor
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
        """P10.13/F3 — dedup persistente de propostas; não é autorização/reserva."""
        with self.db._write() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS supervisor_proposals ("
                "proposal_key TEXT PRIMARY KEY, completed_mission_id TEXT NOT NULL, "
                "mission_id TEXT NOT NULL, operation_id TEXT NOT NULL, "
                "objective TEXT NOT NULL, proposal_json TEXT NOT NULL, "
                "proposal_sha256 TEXT NOT NULL, created_at TEXT NOT NULL)"
            )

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
        """UNIQUE por missão. Banco legado com duplicidades falha fechado."""
        with self.db._write() as conn:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name='transport_claims'").fetchone()
            if row is not None:
                ddl = str(row["sql"] or "")
                if not _claims_mission_unique(conn, ddl):
                    dup = conn.execute(
                        "SELECT mission_id FROM transport_claims "
                        "GROUP BY mission_id HAVING COUNT(*) > 1").fetchone()
                    if dup is not None:
                        raise BridgeError(
                            "banco legado com claims duplicados; sem exclusão silenciosa")
                    # P10.13/F4-residual — rebuild sem perder histórico: nova
                    # tabela, cópia INTEGRAL (nada descartado), troca atômica.
                    conn.execute(
                        "CREATE TABLE transport_claims_new ("
                        "mission_id TEXT PRIMARY KEY, lease_id TEXT NOT NULL, "
                        "acquired_at TEXT NOT NULL)")
                    conn.execute(
                        "INSERT OR IGNORE INTO transport_claims_new "
                        "SELECT mission_id, lease_id, acquired_at FROM transport_claims")
                    conn.execute("DROP TABLE transport_claims")
                    conn.execute("ALTER TABLE transport_claims_new RENAME TO transport_claims")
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

    def transmit(self, mission_id: str) -> cc.TransportReceipt:
        """Única transmissão permitida; revalida o gate e nunca reenvia."""
        claim = self._claims.get(mission_id)
        if claim is None:
            raise BridgeError("operação sem claim ativo; sem reenvio")
        record = self.db.get(mission_id)
        # P10.7/F1 — aquisição atômica por (missão, lease): independente do
        # request_id. Somente o vencedor do INSERT transmitir.
        if mission_id not in self._owned and not self._acquire_claim(claim):
            raise BridgeError("claim já adquirido por outra instância; sem reenvio")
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
        self._transmitted.add(mission_id)
        try:
            receipt = self.transport.transmit(claim.request)
        except cc.TransportError as exc:
            # Toda falha de transmissão vira UNKNOWN: a reserva permanece e
            # nenhuma nova chamada ao transporte é permitida.
            self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
            raise BridgeError(f"transmissão sem confirmação: {exc}") from exc
        if receipt.operation_id != claim.operation_id:
            self.db.recover_stale_dispatching(cause="process_loss", actor=self.actor)
            raise BridgeError("receipt de outra operação; sem reenvio")
        evidence = dict(receipt.evidence)
        # O transporte sintético roda em FIXTURE, o mesmo ambiente do snapshot
        # assinado; rótulo explícito, nunca inferido do chamador.
        evidence.setdefault("environment", "FIXTURE")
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
