#!/usr/bin/env python3
"""COORD-TRANSPORT/P10.4 — aprovação verificável e identidade viva.

Somente leitura/síntese: nenhuma chave real é lida, nenhum POST é feito e
nenhuma sessão OpenCode é contatada. A aprovação usa o verificador certificado
do #77; a identidade do destinatário é uma observação fornecida pelo chamador.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Mapping

import coord_authority as ca
import coord_authority_signed as cas
import coord_communication as cc


class ApprovalError(cc.ContractError):
    """Aprovação ausente, divergente ou não verificável."""


_DIGEST = re.compile(r"^[0-9a-f]{64}$")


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


REPORT_SIGNATURE_DOMAIN = b"BT-COORD-TRANSPORT-REPORT-V1\n"


def report_signing_material(
    report: cc.MissionReport, *, receipt_sha256: str, lease_id: str,
) -> bytes:
    """Material canônico assinado; vincula relatório, receipt e lease."""
    return REPORT_SIGNATURE_DOMAIN + cc.canonical_json({
        "schema": report.schema_version,
        "project_id": report.project_id,
        "mission_id": report.mission_id,
        "operation_id": report.operation_id,
        "agent_id": report.agent_id,
        "session_id": report.session_id,
        "message_id": report.message_id,
        "status": report.status,
        "receipt_sha256": receipt_sha256,
        "lease_id": lease_id,
        "report_sha256": hashlib.sha256(
            cc.canonical_json(report.to_dict()).encode("utf-8")).hexdigest(),
    }).encode("utf-8")


@dataclass(frozen=True)
class AuthenticatedReport:
    """Relatório com assinatura verificável e vínculo a receipt/lease."""

    report: cc.MissionReport
    signature: bytes
    receipt_sha256: str
    lease_id: str

    def validate(
        self, *, operation_id: str, mission_id: str, agent_id: str, session_id: str,
        allowlist: cas.ApproverAllowlist, approver_id: str,
        approver_key_fingerprint: str, now,
        expected_receipt_sha256: str = "", expected_lease_id: str = "",
    ) -> None:
        if self.report.operation_id != operation_id:
            raise ApprovalError("relatório de outra operação")
        if self.report.mission_id != mission_id:
            raise ApprovalError("relatório de outra missão")
        if self.report.agent_id != agent_id or self.report.session_id != session_id:
            raise ApprovalError("relatório de outro destinatário")
        if not self.report.message_id:
            raise ApprovalError("relatório sem identificador")
        if not _DIGEST.fullmatch(self.receipt_sha256):
            raise ApprovalError("receipt_sha256 inválido")
        if not self.lease_id:
            raise ApprovalError("lease_id ausente")
        if self.receipt_sha256 != expected_receipt_sha256:
            raise ApprovalError("receipt_sha256 assinado diverge do persistido")
        if self.lease_id != expected_lease_id:
            raise ApprovalError("lease_id assinado diverge do persistido")
        approver = allowlist.find(approver_id, approver_key_fingerprint)
        if approver is None or not approver.active_at(now):
            raise ApprovalError("aprovador do relatório ausente/inativo")
        ok, reason = cas.verify_openssh_signature(
            data=report_signing_material(
                self.report, receipt_sha256=self.receipt_sha256,
                lease_id=self.lease_id),
            signature=self.signature, approver=approver,
            namespace="bt-coord-transport-report-v1",
        )
        if not ok:
            raise ApprovalError(f"assinatura do relatório inválida: {reason}")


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
    revocations: tuple = (),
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
        envelope, signature, allowlist, now=now, expected=expected,
        revocations=revocations)
    if not result.accepted:
        raise ApprovalError(f"aprovação não verificável: {result.code}: {result.detail}")
    if (envelope.mission_id != mission.mission_id or
            envelope.operation_id != mission.operation_id):
        raise ApprovalError("aprovação não vincula missão/operação")
    if not envelope.approval_reference.strip():
        raise ApprovalError("referência de aprovação ausente")
    return result.authorization_digest or cas.authorization_digest(envelope)
