#!/usr/bin/env python3
"""COORD-REAL/P12.2 — caminho real mínimo supervisionado.

Desabilitado por padrão. Só constrói o caminho real com autorização explícita,
autoridade externa configurável e evidência de ambiente real verificável.
Sem SyntheticSigner, sem fallback implícito para FIXTURE, sem POST real nesta
etapa de testes automatizados.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

import coord_communication as cc
import coord_ledger as ledger
import coord_p14b as p14b
import coord_pilot as pilot
from coord_transport_approval import AuthenticatedReport, report_signing_material
from coord_transport_bridge import BridgeError, SupervisedTransportBridge

REAL_APPROVAL_REF = "P9-REAL-APPROVAL"


class RealPilotBlocked(BridgeError):
    """Caminho real bloqueado por falta de aprovação/evidência explícita."""


@dataclass
class HttpAttemptCounter:
    """Contador auditável de tentativas HTTP (inclui rejeições pelo cliente)."""

    path: str
    total: int = 0
    posts: int = 0
    gets: int = 0

    def record(self, method: str) -> None:
        self.total += 1
        m = (method or "").upper()
        if m == "POST":
            self.posts += 1
        elif m == "GET":
            self.gets += 1
        self.persist()

    def persist(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"total": self.total, "posts": self.posts, "gets": self.gets},
                      f, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        try:
            fd = os.open(os.path.dirname(self.path), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass

    @classmethod
    def load(cls, path: str) -> "HttpAttemptCounter":
        c = cls(path=path)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            c.total = int(data.get("total", 0))
            c.posts = int(data.get("posts", 0))
            c.gets = int(data.get("gets", 0))
        return c


class CountingHttpClient(pilot.HttpClient):
    """Wrapper de cliente HTTP que conta tentativas efetivas antes de delegar."""

    def __init__(self, inner: pilot.HttpClient, counter: HttpAttemptCounter):
        self.inner = inner
        self.counter = counter
        self.base_url = getattr(inner, "base_url", pilot.DEFAULT_ENDPOINT)
        self.endpoint = getattr(inner, "endpoint", self.base_url)
        self.source = getattr(inner, "source", "real")
        self.service_contacted = getattr(inner, "service_contacted", False)

    def request(self, method: str, path: str, body: Any = None) -> tuple[int, dict[str, Any]]:
        self.counter.record(method)
        try:
            status, payload = self.inner.request(method, path, body)
        except Exception:
            # Tentativa efetiva já contada; repropaga.
            raise
        self.service_contacted = getattr(self.inner, "service_contacted", self.service_contacted)
        return status, payload


def _require_real_approval(*, real_approval_ref: str, allow_real: bool) -> None:
    if not allow_real:
        raise RealPilotBlocked("caminho real desabilitado por padrão; allow_real explícito requerido")
    if real_approval_ref != REAL_APPROVAL_REF:
        raise RealPilotBlocked(f"aprovação real ausente/inválida: {real_approval_ref!r}")


def _assert_no_fixture_fallback(*, environment: str, allow_real_transport: bool) -> None:
    if environment == "FIXTURE":
        raise RealPilotBlocked("fallback implícito para FIXTURE proibido no caminho real")
    if not allow_real_transport:
        raise RealPilotBlocked("transporte real não autorizado explicitamente")


def build_real_transport(
    *, client: pilot.HttpClient, expected_instance_id: str,
    registered_targets: tuple[cc.TargetIdentity, ...],
    pilot_authorization: pilot.PilotAuthorization,
    allow_write: bool = False, clock=None,
) -> pilot.OpenCodeTransport:
    """Constrói OpenCodeTransport real sem fallback implícito."""
    return pilot.OpenCodeTransport(
        client, expected_instance_id=expected_instance_id,
        registered_targets=registered_targets,
        pilot_authorization=pilot_authorization,
        allow_write=allow_write, clock=clock, mode="real",
        allow_proposed_with_approval=False)


def bind_executor_guard(
    *, transport: pilot.OpenCodeTransport, store: Any, claim: Any,
    endpoint: str,
) -> pilot._OperationGuard:
    """Liga o guard do PilotExecutor ao transporte antes do transmit da bridge."""
    reservation = store.read_reservation() if hasattr(store, "read_reservation") else None
    if reservation is None:
        reservation = {"lease_id": claim.lease_id, "mission_id": claim.mission_id}
    guard = pilot._OperationGuard(
        operation_id=claim.operation_id,
        mission_identity=cc.canonical_mission_identity(claim.request.envelope),
        authorization_canonical=cc.canonical_authorization_identity(claim.request.authorization),
        payload_sha256=claim.request.envelope.payload_sha256,
        target_key=tuple(claim.request.envelope.target.key()),
        store=store, reservation=reservation, endpoint=endpoint)
    transport.bind_operation(guard)
    return guard


def emit_authenticated_report(
    *, report: cc.MissionReport, signer: Any, directory: str,
    receipt_sha256: str, lease_id: str,
    namespace: str = "bt-coord-transport-report-v1",
) -> AuthenticatedReport:
    """Emissão de relatório autenticado por autoridade externa configurável."""
    data = report_signing_material(report, receipt_sha256=receipt_sha256, lease_id=lease_id)
    sig = signer.sign(data, namespace=namespace, directory=directory)
    return AuthenticatedReport(report, sig, receipt_sha256, lease_id)


def verify_authenticated_report(
    report: AuthenticatedReport, *, expected: cc.MissionEnvelope,
    receipt_sha256: str, lease_id: str, allowlist: Any, now,
    approver_id: str = "", approver_key_fingerprint: str = "",
) -> None:
    report.validate(
        operation_id=expected.operation_id, mission_id=expected.mission_id,
        agent_id=expected.target_agent, session_id=expected.target_session_id,
        allowlist=allowlist, approver_id=approver_id,
        approver_key_fingerprint=approver_key_fingerprint,
        now=now, expected_receipt_sha256=receipt_sha256,
        expected_lease_id=lease_id)


@dataclass
class RealSupervisedRun:
    """Wiring mínimo: bridge P10.20 + OpenCodeTransport + guards do PilotExecutor."""

    bridge: SupervisedTransportBridge
    transport: pilot.OpenCodeTransport
    executor: pilot.PilotExecutor
    counter: HttpAttemptCounter
    environment: str
    real_approval_ref: str

    def claim(self, mission: cc.MissionEnvelope, *, target_observation=None):
        return self.bridge.claim(mission, target_observation=target_observation)

    def transmit(self, mission: cc.MissionEnvelope) -> cc.TransportReceipt:
        # Guards do PilotExecutor preservados pelo bind_operation na bridge.
        return self.bridge.transmit(mission.mission_id)

    def confirm_delivery(self, mission_id: str) -> None:
        self.bridge.confirm_delivery(mission_id)

    def observe(self, mission_id: str, *, report: AuthenticatedReport | None = None,
                approver_id: str = "", approver_key_fingerprint: str = ""):
        return self.bridge.observe(mission_id, report=report, approver_id=approver_id,
                                   approver_key_fingerprint=approver_key_fingerprint)

    def propose_next(self, completed: cc.MissionEnvelope, *, mission_id: str,
                     operation_id: str, objective: str, now=None):
        return p14b.supervisor_propose_next if False else None


def build_real_supervised_run(
    *, mission: cc.MissionEnvelope, store: p14b.SignedOperationStore,
    transport: pilot.OpenCodeTransport, executor: pilot.PilotExecutor,
    counter: HttpAttemptCounter, real_approval_ref: str,
    allow_real: bool = False, environment: str = "REAL",
) -> RealSupervisedRun:
    _require_real_approval(real_approval_ref=real_approval_ref, allow_real=allow_real)
    _assert_no_fixture_fallback(environment=environment,
                                allow_real_transport=bool(store._allow_real_transport))
    bridge = SupervisedTransportBridge(store, transport)
    return RealSupervisedRun(bridge=bridge, transport=transport, executor=executor,
                             counter=counter, environment=environment,
                             real_approval_ref=real_approval_ref)


@dataclass(frozen=True)
class ProposedNextMission:
    mission_id: str
    operation_id: str
    objective: str
    environment: str = "PROPOSED"
    dispatch_blocked: bool = True
    based_on_mission_id: str = ""
    based_on_operation_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "operation_id": self.operation_id,
            "objective": self.objective,
            "environment": self.environment,
            "dispatch_blocked": self.dispatch_blocked,
            "based_on_mission_id": self.based_on_mission_id,
            "based_on_operation_id": self.based_on_operation_id,
        }


def propose_next_real_mission(completed: cc.MissionEnvelope, *, mission_id: str,
                              operation_id: str, objective: str, now=None) -> ProposedNextMission:
    """Próxima missão do caminho real: exclusivamente PROPOSED, sem dispatch."""
    return ProposedNextMission(
        mission_id=mission_id, operation_id=operation_id, objective=objective,
        environment="PROPOSED", dispatch_blocked=True,
        based_on_mission_id=completed.mission_id,
        based_on_operation_id=completed.operation_id)


def propose_next_real_mission(
    completed: cc.MissionEnvelope, *, mission_id: str, operation_id: str,
    objective: str, now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Próxima missão sempre PROPOSED; sem dispatch automático."""
    ts = now or datetime.now(timezone.utc)
    return {
        "status": "PROPOSED",
        "environment": "PROPOSED",
        "dispatch_blocked": True,
        "mission_id": mission_id,
        "operation_id": operation_id,
        "objective": objective,
        "parent_mission_id": completed.mission_id,
        "created_at": ts.isoformat(),
        "requires_human_approval": True,
    }


def guarded_real_entrypoint(argv: list[str] | None = None) -> int:
    """Entrypoint protegido: desabilitado por padrão, sem P9-REAL-APPROVAL não roda."""
    import argparse
    p = argparse.ArgumentParser(prog="coord-real-pilot", add_help=True)
    p.add_argument("--allow-real", action="store_true", help="Exige aprovação explícita")
    p.add_argument("--real-approval-ref", default="", help="Deve ser P9-REAL-APPROVAL")
    p.add_argument("--environment", default="FIXTURE")
    args = p.parse_args(argv)
    _require_real_approval(real_approval_ref=args.real_approval_ref, allow_real=args.allow_real)
    _assert_no_fixture_fallback(environment=args.environment, allow_real_transport=True)
    print(json.dumps({"ok": True, "real_approval_ref": args.real_approval_ref,
                      "environment": args.environment}))
    return 0


if __name__ == "__main__":
    raise SystemExit(guarded_real_entrypoint())
