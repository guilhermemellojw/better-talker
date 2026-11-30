#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.4 — aprovação verificável e identidade viva.

Somente leitura/síntese: nenhuma chave real é lida, nenhum POST é feito e
nenhuma sessão OpenCode é contatada. A aprovação usa o verificador certificado
do #77; a identidade do destinatário é uma observação fornecida pelo chamador.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import coord_authority as ca
import coord_authority_signed as cas
import coord_communication as cc


class ApprovalError(cc.ContractError):
    """Aprovação ausente, divergente ou não verificável."""


@dataclass(frozen=True)
class TargetObservation:
    """Identidade viva observada pelo transporte (sem POST de envio)."""

    project_id: str
    agent_id: str
    session_id: str
    instance_id: str
    location: str
    source: str = "synthetic-observation"

    def matches(self, target: cc.TargetIdentity) -> bool:
        return (self.project_id == target.project_id and
                self.agent_id == target.agent_id and
                self.session_id == target.session_id and
                self.instance_id == target.instance_id and
                self.location == target.location)


@dataclass(frozen=True)
class IndependentReceipt:
    """Receipt lido por canal independente do envio (GET, nunca POST)."""

    message_id: str
    operation_id: str
    target_key: tuple[str, ...]
    payload_sha256: str
    source: str = "synthetic-independent-read"

    def matches(self, receipt: cc.TransportReceipt) -> bool:
        return (self.message_id == receipt.message_id and
                self.operation_id == receipt.operation_id and
                self.payload_sha256 == receipt.evidence.get("payload_sha256"))


@dataclass(frozen=True)
class AuthenticatedReport:
    """Relatório autenticado por assinatura e vinculado ao receipt/lease."""

    report: cc.MissionReport
    signature: bytes
    receipt_sha256: str
    lease_id: str

    def validate(self, *, operation_id: str, mission_id: str,
                 agent_id: str, session_id: str) -> None:
        if self.report.operation_id != operation_id:
            raise ApprovalError("relatório de outra operação")
        if self.report.mission_id != mission_id:
            raise ApprovalError("relatório de outra missão")
        if self.report.agent_id != agent_id or self.report.session_id != session_id:
            raise ApprovalError("relatório de outro destinatário")
        # `message_id` do relatório identifica a mensagem do próprio relatório;
        # a ligação ao envio é feita por missão/operação/destinatário e pelo
        # ledger (receipt/lease), não por um campo inexistente no contrato v1.
        if not self.report.message_id:
            raise ApprovalError("relatório sem identificador")
        if not self.signature:
            raise ApprovalError("relatório sem autenticação")


def cas_target(target: cc.TargetIdentity) -> ca.Recipient:
    """Converte TargetIdentity para o destinatário do verificador assinado."""
    return ca.Recipient(
        target.agent_id, target.session_id, target.location, target.instance_id,
    )


def verify_human_approval(
    *,
    envelope: cas.SignedAuthorizationEnvelope,
    signature: bytes,
    allowlist: cas.ApproverAllowlist,
    mission: cc.MissionEnvelope,
    snapshot,
    now,
) -> str:
    """Valida assinatura e vinculação integral a missão/conteúdo/destinatário."""
    expected = cas.ExpectedOperation(
        mission_id=snapshot.mission_id,
        operation_id=snapshot.operation_id,
        project_id=snapshot.project_id,
        repository_id=snapshot.repository_id,
        coordinator_id=snapshot.coordinator_id,
        mission_identity=snapshot.mission_identity,
        payload=dict(snapshot.payload),
        target=cas_target(mission.target),
        model=snapshot.model,
        scope=snapshot.scope,
        reviewed_head_sha=snapshot.reviewed_head_sha,
        operational_digests=dict(snapshot.operational_digests),
        max_transmissions=snapshot.max_transmissions,
        cost_ceiling_usd=snapshot.cost_ceiling_usd,
        free_only=snapshot.free_only,
    )
    result = cas.verify_signed_envelope(
        envelope, signature, allowlist, now=now, expected=expected)
    if not result.accepted:
        raise ApprovalError(f"aprovação não verificável: {result.code}: {result.detail}")
    if (envelope.mission_id != mission.mission_id or
            envelope.operation_id != mission.operation_id):
        raise ApprovalError("aprovação não vincula missão/operação")
    if not envelope.approval_reference.strip():
        raise ApprovalError("referência de aprovação ausente")
    return result.authorization_digest or cas.authorization_digest(envelope)
