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

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional

import coord_communication as cc
import coord_p14_adapter as p14a
import coord_p14b as p14b
import coord_pilot as pilot


class BridgeError(cc.ContractError):
    """Falha controlada da ponte; nunca vira traceback operacional."""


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
        self._transmitted: set[str] = set()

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

    def claim(self, mission: cc.MissionEnvelope) -> Claim:
        """Registra, autoriza, reserva e prepara — sem transmitir."""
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

    def transmit(self, mission_id: str) -> cc.TransportReceipt:
        """Única transmissão permitida; revalida o gate e nunca reenvia."""
        claim = self._claims.get(mission_id)
        if claim is None:
            raise BridgeError("operação sem claim ativo; sem reenvio")
        if mission_id in self._transmitted:
            raise BridgeError("transmissão já tentada; sem reenvio")
        record = self.db.get(mission_id)
        if record is None or record.state != cc.OperationState.DISPATCHING.value:
            raise BridgeError("estado não despachável; sem reenvio")
        self.db.assert_dispatchable(
            mission_id, authorization_digest=claim.authorization_digest,
            lease_id=claim.lease_id, actor=self.actor,
        )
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

    def observe(self, mission_id: str) -> cc.OperationObservation:
        """Observa sem transmitir; só reconcilia com evidência associada."""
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
        report = reports[0]
        if report.operation_id != claim.operation_id or report.mission_id != mission_id:
            raise BridgeError("relatório não associado à missão")
        target_state = (cc.OperationState.COMPLETED.value
                        if report.status == "COMPLETED"
                        else cc.OperationState.FAILED.value)
        self.store._reconcile_terminal(target_state, {
            "source": "synthetic-bridge",
            "report": cc.canonical_json(report.to_dict() if hasattr(report, "to_dict") else {}),
            "mission_id": mission_id,
            "operation_id": claim.operation_id,
        })
        return observation
