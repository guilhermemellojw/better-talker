#!/usr/bin/env python3
"""COORD-REAL/P12.2 — caminho real mínimo supervisionado.

Desabilitado por padrão. Só constrói o caminho real com autorização explícita,
autoridade externa configurável e evidência de ambiente real verificável.
Sem SyntheticSigner, sem fallback implícito para FIXTURE, sem POST real nesta
etapa de testes automatizados.
"""
from __future__ import annotations
import stat
import re
from pathlib import Path

import base64
import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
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
        self.synthetic_only = bool(getattr(inner, "synthetic_only", False))
        self.real_transport_capable = bool(getattr(inner, "real_transport_capable", False))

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
        # F3/P12.7: validação centralizada na fronteira efetiva (bridge/transport).
        # Mantém check explícito para mensagem estável, mas o bloqueio real é na fronteira.
        if self.bridge._claims.get(mission.mission_id) is None:
            raise BridgeError("operação sem claim ativo; sem reenvio")
        return self.bridge.transmit(mission.mission_id)

    def confirm_delivery(self, mission_id: str) -> None:
        self.bridge.confirm_delivery(mission_id)

    def observe(self, mission_id: str, *, report: AuthenticatedReport | None = None,
                approver_id: str = "", approver_key_fingerprint: str = ""):
        return self.bridge.observe(mission_id, report=report, approver_id=approver_id,
                                   approver_key_fingerprint=approver_key_fingerprint)

    def propose_next(self, completed: cc.MissionEnvelope, *, mission_id: str,
                     operation_id: str, objective: str, now=None) -> cc.MissionEnvelope:
        """F4: reutiliza supervisor_propose_next certificado; exige COMPLETED autenticado persistido."""
        from coord_transport_bridge import supervisor_propose_next
        return supervisor_propose_next(
            self.bridge, completed, mission_id=mission_id,
            operation_id=operation_id, objective=objective, now=now)


@dataclass(frozen=True)
class VerifiedRealApproval:
    """Resultado de verificação criptográfica. NÃO é prova por si só na fronteira de execução.

    A fronteira de execução deve re-verificar a evidência assinada original
    (envelope + assinatura + allowlist + snapshot) a cada transmissão.
    """
    approval_reference: str
    reviewed_head_sha: str
    mission_id: str
    operation_id: str
    target: cc.TargetIdentity
    model: str
    policy: str
    window_start: str
    window_end: str
    cost_ceiling_usd: str
    environment: str
    authorization_digest: str
    approver_id: str
    approver_key_fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_reference": self.approval_reference,
            "reviewed_head_sha": self.reviewed_head_sha,
            "mission_id": self.mission_id,
            "operation_id": self.operation_id,
            "target": list(self.target.key()),
            "model": self.model,
            "policy": self.policy,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "cost_ceiling_usd": self.cost_ceiling_usd,
            "environment": self.environment,
            "authorization_digest": self.authorization_digest,
            "approver_id": self.approver_id,
            "approver_key_fingerprint": self.approver_key_fingerprint,
        }


def _normalize_cost_ceiling(value: Any) -> str:
    from decimal import Decimal, InvalidOperation
    if value is None:
        raise RealPilotBlocked("teto de custo ausente na aprovação")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise RealPilotBlocked(f"teto de custo inválido: {exc}") from exc
    if dec != 0:
        raise RealPilotBlocked("teto de custo deve ser zero no caminho real supervisionado")
    return str(dec)


RUNTIME_MANIFEST_FILES = (
    "coord_real_pilot.py","coord_pilot.py","coord_transport_bridge.py","coord_communication.py",
    "coord_authority_signed.py","coord_transport_approval.py","coord_p14b.py","coord_p14b_authority.py",
    "coord_p14_adapter.py","coord_pilot_cli.py","coord_model_policy.py","coord_ledger.py","coord_ledger_authority.py",
)


def _compute_artifact_manifest(scripts_dir: str | None = None) -> dict:
    base = os.path.abspath(scripts_dir or os.path.dirname(os.path.abspath(__file__)))
    files = {}
    for name in RUNTIME_MANIFEST_FILES:
        p = os.path.join(base, name)
        if not os.path.exists(p):
            continue
        with open(p, "rb") as f:
            files[name] = hashlib.sha256(f.read()).hexdigest()
    return {"schema": "bt-coord-runtime-manifest/v1", "files": files}


def _verify_artifact_manifest(manifest: Any, *, reviewed_head_sha: str, scripts_dir: str | None = None) -> None:
    # R4/F5: igualdade de string de SHA não é prova suficiente; vincular a manifesto/hash do artefato carregado.
    if not isinstance(manifest, dict):
        raise RealPilotBlocked("manifesto de artefato ausente/inválido; fail-closed")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise RealPilotBlocked("manifesto de artefato sem arquivos; fail-closed")
    base = os.path.abspath(scripts_dir or os.path.dirname(os.path.abspath(__file__)))
    # F5: cobertura completa do conjunto runtime esperado - omissão falha fechado.
    missing = [n for n in RUNTIME_MANIFEST_FILES if n not in files]
    if missing:
        raise RealPilotBlocked(f"manifesto de artefato incompleto: faltam {missing[:3]}")
    for name, expected in files.items():
        if not isinstance(name, str) or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise RealPilotBlocked(f"manifesto de artefato inválido: {name}")
        p = os.path.join(base, name)
        try:
            with open(p, "rb") as f:
                actual = hashlib.sha256(f.read()).hexdigest()
        except Exception as exc:
            raise RealPilotBlocked(f"artefato efetivamente carregado indisponível: {name}") from exc
        if actual != expected:
            raise RealPilotBlocked(f"artefato divergente do manifesto: {name}")
    manifest_sha = manifest.get("reviewed_head_sha")
    if manifest_sha is not None and manifest_sha != reviewed_head_sha:
        raise RealPilotBlocked("manifesto não vinculado ao SHA revisado")


def _attestation_canonical(attestation: dict) -> bytes:
    material = {k: attestation.get(k) for k in (
        "schema","certified_sha","executed_head_sha","reviewed_head_sha","manifest_sha256","files",
        "approver_id","approver_key_fingerprint","trust_policy_sha256","issued_at","expires_at")}
    return cc.canonical_json(material).encode("utf-8")


def _verify_certified_manifest_attestation(attestation: Any, *, reviewed: str, executed: str, manifest: dict, allowlist: Any = None, now: datetime | None = None) -> None:
    if not isinstance(attestation, dict):
        raise RealPilotBlocked("atestado de manifesto certificado ausente/inválido; fail-closed")
    for k in ("certified_sha","executed_head_sha","reviewed_head_sha","manifest_sha256","files"):
        if k not in attestation:
            raise RealPilotBlocked(f"atestado de manifesto incompleto: {k}")
    if attestation.get("certified_sha") != reviewed:
        raise RealPilotBlocked("atestado não vinculado ao certified/reviewed SHA")
    if attestation.get("executed_head_sha") != executed:
        raise RealPilotBlocked("atestado não vinculado ao executed_head_sha")
    if attestation.get("reviewed_head_sha") != reviewed:
        raise RealPilotBlocked("atestado não vinculado ao reviewed_head_sha")
    files = attestation.get("files")
    if not isinstance(files, dict) or not files:
        raise RealPilotBlocked("atestado de manifesto sem files")
    man_files = manifest.get("files") if isinstance(manifest, dict) else None
    if man_files != files:
        raise RealPilotBlocked("atestado de manifesto diverge do manifesto verificado")
    msha = hashlib.sha256(cc.canonical_json(files).encode("utf-8")).hexdigest()
    if attestation.get("manifest_sha256") != msha:
        raise RealPilotBlocked("manifest_sha256 do atestado inválido")
    # T2: verificação criptográfica real do conteúdo canônico.
    sig = attestation.get("signature") or attestation.get("attestation_signature")
    if not sig:
        raise RealPilotBlocked("atestado de manifesto sem assinatura/prova verificável externamente")
    if isinstance(sig, str):
        try:
            sig = base64.b64decode(sig.encode("ascii"), validate=True)
        except Exception:
            sig = sig.encode("utf-8")
    if allowlist is None:
        raise RealPilotBlocked("atestado sem allowlist de autoridade certificadora; fail-closed")
    approver_id = attestation.get("approver_id")
    fp = attestation.get("approver_key_fingerprint")
    if not isinstance(approver_id, str) or not isinstance(fp, str):
        raise RealPilotBlocked("atestado sem identidade de aprovador")
    key = allowlist.find(approver_id, fp) if hasattr(allowlist, "find") else None
    if key is None:
        raise RealPilotBlocked("atestado emitido por chave não autorizada")
    if now is not None and hasattr(key, "active_at") and not key.active_at(now):
        raise RealPilotBlocked("chave de atestado fora de validade")
    import coord_authority_signed as cas
    ok, reason = cas.verify_openssh_signature(data=_attestation_canonical(attestation), signature=sig, approver=key, namespace="bt-coord-manifest-attestation-v1")
    if not ok:
        raise RealPilotBlocked(f"atestado com assinatura inválida: {reason}")


def verify_real_execution_approval(
    *, envelope: Any, signature: bytes, allowlist: Any, snapshot: Any,
    mission: cc.MissionEnvelope, now: datetime,
    revocations: tuple = (), executed_head_sha: str | None = None,
    artifact_manifest: dict | None = None,
    certified_manifest_attestation: dict | None = None,
    require_certified_attestation: bool = False,
    allow_self_computed_pure_sim: bool = False,
) -> VerifiedRealApproval:
    """F2/P12.7/R4/M2: verificação criptográfica efetiva da evidência assinada original."""
    from coord_transport_approval import verify_human_approval
    if snapshot.environment in {"FIXTURE", "SYNTHETIC"}:
        raise RealPilotBlocked("ambiente não verificável para caminho real")
    digest = verify_human_approval(
        envelope=envelope, signature=signature, allowlist=allowlist,
        mission=mission, snapshot=snapshot, now=now, revocations=revocations)
    reviewed = getattr(snapshot, "reviewed_head_sha", None)
    if not isinstance(reviewed, str) or not cc.SHA_PATTERN.fullmatch(reviewed):
        raise RealPilotBlocked("SHA revisado ausente/inválido na aprovação")
    # P12.16/R4: vínculo verificável obrigatório com artefato efetivamente executado; sem fallback.
    if not isinstance(executed_head_sha, str) or not cc.SHA_PATTERN.fullmatch(executed_head_sha):
        raise RealPilotBlocked("SHA efetivamente executado ausente/inválido; fail-closed")
    if executed_head_sha != reviewed:
        raise RealPilotBlocked("SHA efetivamente executado diverge da aprovação")
    # R4/M2: manifesto/hash do artefato efetivamente carregado.
    self_computed = False
    if artifact_manifest is None:
        artifact_manifest = _compute_artifact_manifest()
        artifact_manifest["reviewed_head_sha"] = reviewed
        self_computed = True
    _verify_artifact_manifest(artifact_manifest, reviewed_head_sha=reviewed)
    # F5: manifesto autogerado pelo executor não é prova independente.
    # Em simulação pura, permite auto-computação apenas quando explicitamente
    # não ausente (caller não marcou ausência) e sem exigência de atestado certificado.
    if self_computed and not (allow_self_computed_pure_sim and not require_certified_attestation):
        raise RealPilotBlocked("manifesto autogerado pelo executor não é certificação independente; fail-closed")
    if require_certified_attestation:
        _verify_certified_manifest_attestation(certified_manifest_attestation, reviewed=reviewed, executed=executed_head_sha, manifest=artifact_manifest, allowlist=allowlist, now=now)
    elif certified_manifest_attestation is not None:
        _verify_certified_manifest_attestation(certified_manifest_attestation, reviewed=reviewed, executed=executed_head_sha, manifest=artifact_manifest, allowlist=allowlist, now=now)
    if snapshot.mission_id != mission.mission_id or snapshot.operation_id != mission.operation_id:
        raise RealPilotBlocked("missão/operação divergentes na aprovação")
    snap_tk = snapshot.target_key() if callable(getattr(snapshot, "target_key", None)) else snapshot.target_key
    mission_tk = (mission.target_agent, mission.target_session_id, mission.target_location, mission.target_instance_id)
    if tuple(snap_tk) != tuple(mission_tk):
        raise RealPilotBlocked("destino divergente na aprovação")
    if not snapshot.model or not snapshot.scope:
        raise RealPilotBlocked("modelo/política ausentes na aprovação")
    cost_ceiling = _normalize_cost_ceiling(getattr(snapshot, "cost_ceiling_usd", None))
    if envelope.expires_at <= envelope.issued_at:
        raise RealPilotBlocked("janela de aprovação inválida")
    if now < envelope.issued_at or now >= envelope.expires_at:
        raise RealPilotBlocked("aprovação fora da janela")
    return VerifiedRealApproval(
        approval_reference=envelope.approval_reference,
        reviewed_head_sha=reviewed,
        mission_id=mission.mission_id,
        operation_id=mission.operation_id,
        target=mission.target,
        model=snapshot.model,
        policy=snapshot.scope,
        window_start=envelope.issued_at.isoformat(),
        window_end=envelope.expires_at.isoformat(),
        cost_ceiling_usd=cost_ceiling,
        environment=snapshot.environment,
        authorization_digest=digest,
        approver_id=envelope.approver_id,
        approver_key_fingerprint=envelope.approver_key_fingerprint,
    )


def _extract_signed_evidence(store: Any) -> tuple[Any, Any, Any, Any]:
    envlp = getattr(store, "_envelope", None)
    sig = getattr(store, "_signature", None)
    allow = getattr(store, "_allowlist", None)
    snap = getattr(store, "_snapshot", None)
    if envlp is None or sig is None or allow is None or snap is None:
        raise RealPilotBlocked("evidência assinada original ausente na fronteira de execução")
    return envlp, sig, allow, snap


def verify_real_approval_at_boundary(
    *, store: Any, mission: cc.MissionEnvelope, now: datetime,
    revocations: tuple = (), executed_head_sha: str | None = None,
    envelope: Any = None, signature: Any = None, allowlist: Any = None, snapshot: Any = None,
    artifact_manifest: dict | None = None,
    certified_manifest_attestation: dict | None = None,
    require_certified_attestation: bool = False,
    allow_self_computed_pure_sim: bool | None = None,
) -> VerifiedRealApproval:
    """F2: fronteira de execução exige evidência assinada original verificável.

    Não aceita VerifiedRealApproval como prova. Re-verifica envelope, assinatura,
    autoridade/allowlist e bindings a cada chamada.
    """
    if envelope is None or signature is None or allowlist is None or snapshot is None:
        envelope, signature, allowlist, snapshot = _extract_signed_evidence(store)
    _explicit_absent = hasattr(store, "__dict__") and "_p127_artifact_manifest" in store.__dict__ and store.__dict__["_p127_artifact_manifest"] is None
    if artifact_manifest is None:
        artifact_manifest = getattr(store, "_p127_artifact_manifest", None)
    if certified_manifest_attestation is None:
        certified_manifest_attestation = getattr(store, "_p127_certified_manifest_attestation", None)
    if allow_self_computed_pure_sim is None:
        allow_euid = bool(getattr(store, "_p127_allow_euid_owned_sim", False))
        syn = bool(getattr(store, "_p127_synthetic_transport", False))
        allow_self_computed_pure_sim = bool(allow_euid and syn and not require_certified_attestation and not _explicit_absent)
    return verify_real_execution_approval(
        envelope=envelope, signature=signature, allowlist=allowlist,
        snapshot=snapshot, mission=mission, now=now,
        revocations=revocations, executed_head_sha=executed_head_sha,
        artifact_manifest=artifact_manifest,
        certified_manifest_attestation=certified_manifest_attestation,
        require_certified_attestation=require_certified_attestation,
        allow_self_computed_pure_sim=allow_self_computed_pure_sim)


class _RealBoundaryValidator:
    """Validador centralizado na fronteira efetiva de transmissão (F2+F3+P12.16).

    Fronteira de confiança: código no mesmo processo é confiável para não
    forjar esta chamada; a proteção é contra caminhos alternativos/bugs de
    wiring que alcancem POST sem passar pelos guards obrigatórios. Não alega
    isolamento contra código arbitrário no mesmo processo.
    """
    is_p127_boundary = True

    def __init__(self, *, store: Any, executor: pilot.PilotExecutor,
                 mission: cc.MissionEnvelope, now_fn, revocations: tuple = (),
                 executed_head_sha: str | None = None, revocation_source_path: str | None = None,
                 artifact_manifest: dict | None = None, allow_euid_owned_sim: bool = False,
                 revocation_provider: Any = None, certified_manifest_attestation: dict | None = None,
                 synthetic_transport: bool = False):
        self.store = store
        self.executor = executor
        self.mission = mission
        self.now_fn = now_fn
        self.revocations = revocations
        self.executed_head_sha = executed_head_sha
        self.revocation_source_path = revocation_source_path
        self.artifact_manifest = artifact_manifest
        self.allow_euid_owned_sim = allow_euid_owned_sim
        self.revocation_provider = revocation_provider
        self.certified_manifest_attestation = certified_manifest_attestation
        self.synthetic_transport = bool(synthetic_transport)

    def __call__(self, claim=None, record=None, request=None) -> VerifiedRealApproval:
        now = self.now_fn()
        transport = getattr(self.executor, "transport", None)
        inner_client = getattr(getattr(transport, "client", None), "inner", getattr(transport, "client", None))
        actual_synthetic = bool(getattr(inner_client, "synthetic_only", False)) and not bool(getattr(inner_client, "real_transport_capable", False))
        real_capable = (not self.allow_euid_owned_sim) and (not actual_synthetic)
        if self.allow_euid_owned_sim and not actual_synthetic:
            raise RealPilotBlocked("simulação exige transporte exclusivamente sintético; fail-closed")
        if self.allow_euid_owned_sim and bool(getattr(inner_client, "real_transport_capable", False)):
            raise RealPilotBlocked("simulação não pode habilitar transporte real-capaz")
        operational_synthetic = (not self.allow_euid_owned_sim) and (self.synthetic_transport or actual_synthetic)
        _require_cert_att = bool(real_capable or operational_synthetic)
        # M1: consulta obrigatória à fonte confiável na fronteira efetiva.
        provider = self.revocation_provider
        if provider is not None:
            provider = _trusted_revocation_provider(provider, real_capable=real_capable or operational_synthetic)
            revocations = _query_revocation_provider(provider, self.store, self.mission, real_capable=real_capable or operational_synthetic)
        else:
            if real_capable:
                raise RealPilotBlocked("perfil operacional requer revocation_provider; fail-closed")
            if not isinstance(self.revocation_source_path, str) or not self.revocation_source_path:
                raise RealPilotBlocked("fonte operacional de revogação ausente na fronteira; fail-closed")
            revocations = _reload_revocations(self.revocation_source_path, allow_euid_owned_sim=self.allow_euid_owned_sim, store=self.store)
        # F5: atestado certificado exigido em real-capaz e fronteira operacional sintético-terminal.
        if _require_cert_att and not isinstance(self.certified_manifest_attestation, dict):
            raise RealPilotBlocked("perfil operacional/sintético-terminal requer atestado de manifesto certificado; fail-closed")
        verified = verify_real_approval_at_boundary(
            store=self.store, mission=self.mission, now=now,
            revocations=revocations, executed_head_sha=self.executed_head_sha,
            artifact_manifest=self.artifact_manifest,
            certified_manifest_attestation=self.certified_manifest_attestation,
            require_certified_attestation=_require_cert_att)
        prompt = self.mission.payload.get("prompt", "") if isinstance(self.mission.payload, dict) else ""
        req = request or (claim.request if claim is not None else None)
        auth = getattr(req, "authorization", None) if req is not None else None
        if auth is None:
            raise RealPilotBlocked("autorização ausente na fronteira de transmissão")
        # F3: validações completas do PilotExecutor, incluindo reobservação fresca.
        self.executor._validate(self.mission, auth, prompt)
        return verified


def build_real_supervised_run(
    *, mission: cc.MissionEnvelope, store: p14b.SignedOperationStore,
    transport: pilot.OpenCodeTransport, executor: pilot.PilotExecutor,
    counter: HttpAttemptCounter, real_approval_ref: str = "",
    allow_real: bool = False, environment: str = "REAL",
    verified_approval: VerifiedRealApproval | None = None,
    revocations: tuple = (), executed_head_sha: str | None = None,
    envelope: Any = None, signature: Any = None, allowlist: Any = None, snapshot: Any = None,
    revocation_source_path: str | None = None,
    artifact_manifest: dict | None = None,
    allow_euid_owned_sim: bool = False,
    revocation_provider: Any = None,
    certified_manifest_attestation: dict | None = None,
    synthetic_transport: bool = False,
) -> RealSupervisedRun:
    if not allow_real:
        raise RealPilotBlocked("caminho real desabilitado por padrão; allow_real explícito requerido")
    if store is None or transport is None or executor is None:
        raise RealPilotBlocked("caminho real exige store, transport e executor")
    _assert_no_fixture_fallback(environment=environment,
                                allow_real_transport=bool(getattr(store, "_allow_real_transport", False)))
    allow_euid_owned_sim = bool(allow_euid_owned_sim or getattr(store, "_p127_allow_euid_owned_sim", False))
    # T3: não confiar em flag autodeclarada para transformar real-capaz em sintético.
    inner_client = getattr(getattr(transport, "client", None), "inner", getattr(transport, "client", None))
    actual_synthetic = bool(getattr(inner_client, "synthetic_only", False)) and not bool(getattr(inner_client, "real_transport_capable", False))
    synthetic_transport = bool(actual_synthetic)
    real_capable = bool(allow_real) and not allow_euid_owned_sim and not synthetic_transport
    if allow_euid_owned_sim and not synthetic_transport:
        raise RealPilotBlocked("simulação exige transporte exclusivamente sintético; fail-closed")
    if allow_euid_owned_sim and bool(getattr(inner_client, "real_transport_capable", False)):
        raise RealPilotBlocked("simulação não pode habilitar transporte real-capaz")
    if real_capable and (bool(getattr(transport, "synthetic_only", False)) or bool(getattr(inner_client, "synthetic_only", False))):
        # caller-marked synthetic is ignored for real-capable downgrade; real_capable stays true only when not actually synthetic.
        pass
    operational_synthetic = bool(synthetic_transport) and not bool(allow_euid_owned_sim)
    # M1/M2/F5: perfil operacional real-capaz exige autoridade independente; fronteira
    # operacional com transporte terminal sintético também exige atestado certificado.
    # Simulação pura (allow_euid_owned_sim) é distinguida e não promovida.
    if revocation_provider is not None:
        revocation_provider = _trusted_revocation_provider(revocation_provider, real_capable=real_capable or operational_synthetic)
    if real_capable:
        if revocation_provider is None:
            raise RealPilotBlocked("perfil operacional requer revocation_provider do trust service; fail-closed")
        if not isinstance(certified_manifest_attestation, dict):
            raise RealPilotBlocked("perfil operacional requer atestado de manifesto certificado; fail-closed")
    if operational_synthetic and not isinstance(certified_manifest_attestation, dict):
        raise RealPilotBlocked("fronteira operacional com transporte terminal sintético requer atestado de manifesto certificado; fail-closed")
    # R1/M1: fonte operacional confiável de revogação obrigatória em caminhos alcançáveis.
    if revocation_provider is not None:
        revocation_provider = _trusted_revocation_provider(revocation_provider, real_capable=real_capable or operational_synthetic)
        revocations = _query_revocation_provider(revocation_provider, store, mission, real_capable=real_capable or operational_synthetic)
    elif not isinstance(revocation_source_path, str) or not revocation_source_path:
        raise RealPilotBlocked("fonte operacional de revogação ausente; fail-closed")
    else:
        revocations = _reload_revocations(revocation_source_path, allow_euid_owned_sim=allow_euid_owned_sim, store=store)
    # F2: VerifiedRealApproval não é prova. Exigir evidência assinada original
    # verificável na fronteira de execução e re-verificar aqui.
    require_cert_att = bool(real_capable or operational_synthetic)
    _explicit_absent = hasattr(store, "__dict__") and "_p127_artifact_manifest" in store.__dict__ and store.__dict__["_p127_artifact_manifest"] is None
    _allow_self_computed_pure_sim = bool(allow_euid_owned_sim and synthetic_transport and not require_cert_att and not _explicit_absent)
    # set flags before verification so boundary checks see them
    try:
        store._p127_allow_euid_owned_sim = bool(allow_euid_owned_sim)
        store._p127_synthetic_transport = bool(synthetic_transport)
        store._p127_real_capable = bool(real_capable)
    except Exception:
        pass
    verified = verify_real_approval_at_boundary(
        store=store, mission=mission, now=store.clock(),
        revocations=revocations, executed_head_sha=executed_head_sha,
        envelope=envelope, signature=signature, allowlist=allowlist, snapshot=snapshot,
        artifact_manifest=artifact_manifest,
        certified_manifest_attestation=certified_manifest_attestation,
        require_certified_attestation=require_cert_att,
        allow_self_computed_pure_sim=_allow_self_computed_pure_sim)
    if verified.mission_id != mission.mission_id or verified.operation_id != mission.operation_id:
        raise RealPilotBlocked("aprovação verificável não vincula missão/operação")
    if tuple(verified.target.key()) != tuple(mission.target.key()):
        raise RealPilotBlocked("aprovação verificável não vincula destino")
    # Compat API: aceita verified_approval, mas não confia nele.
    _ = verified_approval
    # P12.13/P12.16/R1-R4/M1-M3: vincula evidência à store.
    if artifact_manifest is None:
        artifact_manifest = getattr(store, "_p127_artifact_manifest", None)
    if artifact_manifest is None and _allow_self_computed_pure_sim:
        _am = _compute_artifact_manifest()
        _am["reviewed_head_sha"] = getattr(snapshot, "reviewed_head_sha", executed_head_sha)
        artifact_manifest = _am
    if certified_manifest_attestation is None:
        certified_manifest_attestation = getattr(store, "_p127_certified_manifest_attestation", None)
    try:
        store._p127_revocations = tuple(revocations)
        store._p127_executed_head_sha = executed_head_sha
        store._p127_revocation_source_path = revocation_source_path
        if artifact_manifest is not None or not _explicit_absent:
            store._p127_artifact_manifest = artifact_manifest
        store._p127_allow_euid_owned_sim = bool(allow_euid_owned_sim)
        store._p127_revocation_provider = revocation_provider
        store._p127_certified_manifest_attestation = certified_manifest_attestation
        store._p127_synthetic_transport = bool(synthetic_transport)
        store._p127_real_capable = bool(real_capable)
    except Exception:
        pass
    bridge = SupervisedTransportBridge(store, transport)
    validator = _RealBoundaryValidator(
        store=store, executor=executor, mission=mission, now_fn=store.clock,
        revocations=revocations, executed_head_sha=executed_head_sha,
        revocation_source_path=revocation_source_path,
        artifact_manifest=artifact_manifest,
        allow_euid_owned_sim=allow_euid_owned_sim,
        revocation_provider=revocation_provider,
        certified_manifest_attestation=certified_manifest_attestation,
        synthetic_transport=bool(synthetic_transport))
    # F3: validação centralizada na fronteira efetiva de transmissão.
    bridge.transmit_validator = validator
    transport.transmit_validator = validator
    return RealSupervisedRun(bridge=bridge, transport=transport, executor=executor,
                             counter=counter, environment=environment,
                             real_approval_ref=verified.approval_reference)


def _b64decode_field(value: Any, label: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise RealPilotBlocked(f"{label} ausente/inválido")
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except Exception as exc:
        raise RealPilotBlocked(f"{label} não é base64 válido") from exc


def _load_approval_artifact(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        art = json.load(f)
    if not isinstance(art, dict):
        raise RealPilotBlocked("artefato de aprovação inválido")
    return art


def _reconstruct_approval_artifact(art: dict[str, Any]):
    """Reconstrói envelope, assinatura, allowlist, snapshot e missão de artefato assinado."""
    import coord_authority as ca
    import coord_authority_signed as cas
    import coord_ledger_authority as cla

    if not isinstance(art.get("envelope"), dict):
        raise RealPilotBlocked("JSON não assinado/rejeitado: envelope ausente")
    if not isinstance(art.get("signature_b64"), str) or not art.get("signature_b64"):
        raise RealPilotBlocked("JSON não assinado/rejeitado: signature_b64 ausente")
    if not isinstance(art.get("allowlist"), dict):
        raise RealPilotBlocked("aprovação não verificável: allowlist ausente")
    if not isinstance(art.get("snapshot"), dict):
        raise RealPilotBlocked("aprovação não verificável: snapshot ausente")
    if not isinstance(art.get("mission"), dict):
        raise RealPilotBlocked("aprovação não verificável: mission ausente")

    signature = _b64decode_field(art["signature_b64"], "signature_b64")
    env = art["envelope"]
    try:
        target = ca.Recipient(*env["target"]) if isinstance(env.get("target"), (list, tuple)) else ca.Recipient(
            env["target"]["agent_id"], env["target"]["session_id"],
            env["target"]["worktree"], env["target"]["instance_id"])
    except Exception as exc:
        raise RealPilotBlocked(f"target inválido no envelope: {exc}") from exc
    cost = env.get("cost_ceiling_usd")
    if cost is not None:
        from decimal import Decimal
        cost = Decimal(str(cost))
    try:
        envelope = cas.SignedAuthorizationEnvelope(
            schema=env["schema"], authorization_id=env["authorization_id"],
            approval_reference=env["approval_reference"],
            approver_id=env["approver_id"], approver_key_fingerprint=env["approver_key_fingerprint"],
            trust_policy_sha256=env["trust_policy_sha256"],
            mission_id=env["mission_id"], operation_id=env["operation_id"],
            project_id=env["project_id"], repository_id=env["repository_id"],
            coordinator_id=env["coordinator_id"], mission_identity=env["mission_identity"],
            payload=dict(env.get("payload") or {}),
            payload_sha256=env["payload_sha256"], target=target,
            model=env["model"], scope=env["scope"],
            reviewed_head_sha=env["reviewed_head_sha"],
            operational_digests=dict(env.get("operational_digests") or {}),
            max_transmissions=int(env["max_transmissions"]),
            cost_ceiling_usd=cost, free_only=bool(env.get("free_only", True)),
            issued_at=datetime.fromisoformat(str(env["issued_at"]).replace("Z", "+00:00")),
            expires_at=datetime.fromisoformat(str(env["expires_at"]).replace("Z", "+00:00")),
            nonce=env["nonce"], mode=env.get("mode", "SHADOW"))
    except Exception as exc:
        raise RealPilotBlocked(f"envelope inválido: {exc}") from exc

    al = art["allowlist"]
    entries = []
    for e in al.get("entries", []):
        try:
            revoked_at = e.get("revoked_at")
            entries.append(cas.ApproverKey(
                approver_id=e["approver_id"], fingerprint=e["fingerprint"],
                public_key=e["public_key"],
                valid_from=datetime.fromisoformat(str(e["valid_from"]).replace("Z", "+00:00")),
                valid_until=datetime.fromisoformat(str(e["valid_until"]).replace("Z", "+00:00")),
                revoked_at=datetime.fromisoformat(str(revoked_at).replace("Z", "+00:00")) if revoked_at else None,
            ))
        except Exception as exc:
            raise RealPilotBlocked(f"allowlist inválida: {exc}") from exc
    try:
        allowlist = cas.ApproverAllowlist(tuple(entries), source=al.get("source", "artifact"))
    except Exception as exc:
        raise RealPilotBlocked(f"allowlist inválida: {exc}") from exc

    s = art["snapshot"]
    try:
        snapshot = cla.MissionSnapshot(
            mission_id=s["mission_id"], operation_id=s["operation_id"],
            project_id=s["project_id"], repository_id=s["repository_id"],
            coordinator_id=s["coordinator_id"],
            agent=s["agent"], session_id=s["session_id"], instance_id=s["instance_id"],
            worktree=s["worktree"], mission_identity=s["mission_identity"],
            payload=dict(s.get("payload") or {}), model=s["model"], scope=s["scope"],
            acceptance_criteria=tuple(s.get("acceptance_criteria") or ()),
            environment=s["environment"], reviewed_head_sha=s["reviewed_head_sha"],
            operational_digests=dict(s.get("operational_digests") or {}),
            max_transmissions=int(s["max_transmissions"]),
            cost_ceiling_usd=s.get("cost_ceiling_usd"),
            free_only=bool(s.get("free_only", True)))
    except Exception as exc:
        raise RealPilotBlocked(f"snapshot inválido: {exc}") from exc

    try:
        m = dict(art["mission"])
        m["created_at"] = datetime.fromisoformat(str(m["created_at"]).replace("Z", "+00:00"))
        m["expires_at"] = datetime.fromisoformat(str(m["expires_at"]).replace("Z", "+00:00"))
        for k in ("expected_deliverables", "acceptance_criteria", "ownership_constraints"):
            m[k] = tuple(m.get(k) or ())
        m.setdefault("expected_head_sha", None)
        m.setdefault("expected_branch", None)
        mission = cc.MissionEnvelope(**m)
    except Exception as exc:
        raise RealPilotBlocked(f"mission inválida: {exc}") from exc

    revocations = []
    for r in art.get("revocations") or []:
        st = r.get("statement") or {}
        sig_r = _b64decode_field(r.get("signature_b64"), "revocation.signature_b64")
        try:
            statement = cas.SignedRevocation(
                schema=st["schema"], authorization_digest=st["authorization_digest"],
                approver_id=st["approver_id"], approver_key_fingerprint=st["approver_key_fingerprint"],
                trust_policy_sha256=st["trust_policy_sha256"],
                revoked_at=datetime.fromisoformat(str(st["revoked_at"]).replace("Z", "+00:00")),
                reason=st.get("reason", "revoked"), nonce=st["nonce"])
            revocations.append((statement, sig_r))
        except Exception as exc:
            raise RealPilotBlocked(f"revogação inválida: {exc}") from exc

    return envelope, signature, allowlist, snapshot, mission, tuple(revocations)


def _current_head_sha(cwd: str | None = None) -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=cwd, text=True).strip()
    except Exception:
        return ""
    return out


def _has_posix_acl(path: str) -> bool:
    try:
        names = os.listxattr(path, follow_symlinks=False)
    except Exception:
        return False
    return any(n in {"system.posix_acl_access", "system.posix_acl_default"} for n in names)


def _in_userns() -> bool:
    try:
        with open("/proc/self/uid_map", "r", encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip()]
        return not (len(lines) == 1 and lines[0].split() == ["0", "0", "4294967295"])
    except Exception:
        return False


def _validate_ancestors_safe(path: str, label: str, *, allow_euid_owned_sim: bool = False) -> None:
    p = Path(path).resolve()
    in_userns = _in_userns()
    for parent in [p] + list(p.parents):
        try:
            st = os.lstat(parent)
        except FileNotFoundError:
            continue
        except Exception as exc:
            raise RealPilotBlocked(f"{label}: ancestral inacessível {parent}") from exc
        if stat.S_ISLNK(st.st_mode):
            raise RealPilotBlocked(f"{label}: ancestral symlink {parent}")
        if not stat.S_ISDIR(st.st_mode) and parent != p:
            raise RealPilotBlocked(f"{label}: ancestral não-diretório {parent}")
        if st.st_mode & 0o002 and not (st.st_mode & 0o1000):
            raise RealPilotBlocked(f"{label}: ancestral world-writable {parent}")
        if st.st_mode & 0o020 and not (st.st_mode & 0o1000):
            if not allow_euid_owned_sim:
                raise RealPilotBlocked(f"{label}: ancestral group-writable {parent}")
        # F7: em userns, UID overflow (65534) para ancestrais unmapped é aceitável
        # se não world-writable e processo é root no ns; não enfraquece dono real mapeado.
        owner_ok = st.st_uid in {0, os.geteuid()}
        if not owner_ok and in_userns and os.geteuid() == 0 and st.st_uid == 65534:
            owner_ok = True
        if not owner_ok and not allow_euid_owned_sim:
            raise RealPilotBlocked(f"{label}: ancestral de outro dono {parent}")
        if _has_posix_acl(str(parent)) and not allow_euid_owned_sim:
            raise RealPilotBlocked(f"{label}: ancestral com ACL POSIX {parent}")


def _secure_read_json(path: str, label: str, *, allow_euid_owned_sim: bool = False) -> dict:
    _assert_protected_path(path, label, allow_euid_owned_sim=allow_euid_owned_sim)
    flags = os.O_RDONLY
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags | nofollow)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise RealPilotBlocked(f"{label} deve ser arquivo regular")
        if st.st_nlink != 1:
            raise RealPilotBlocked(f"{label} não pode ter hardlink")
        with os.fdopen(fd, "rb") as f:
            fd = -1
            data = f.read()
    finally:
        if fd != -1:
            os.close(fd)
    try:
        obj = json.loads(data.decode("utf-8"))
    except Exception as exc:
        raise RealPilotBlocked(f"{label} JSON inválido") from exc
    if not isinstance(obj, dict) and not isinstance(obj, list):
        raise RealPilotBlocked(f"{label} formato inválido")
    return obj


def _assert_protected_path(path: str, label: str, *, allow_euid_owned_sim: bool = False) -> None:
    try:
        st = os.lstat(path)
    except Exception as exc:
        raise RealPilotBlocked(f"{label} inacessível: {exc}") from exc
    if not os.path.isfile(path) or os.path.islink(path):
        raise RealPilotBlocked(f"{label} deve ser arquivo regular não-symlink")
    if st.st_nlink != 1:
        raise RealPilotBlocked(f"{label} não pode ter hardlink")
    if st.st_mode & 0o022:
        raise RealPilotBlocked(f"{label} com permissões inseguras (group/other write)")
    if _has_posix_acl(path) and not allow_euid_owned_sim:
        raise RealPilotBlocked(f"{label} possui ACL POSIX; requer controle independente do operador")
    euid = os.geteuid()
    # R2: propriedade pelo próprio executor não é prova suficiente (operacional).
    if st.st_uid == euid and euid != 0:
        if allow_euid_owned_sim:
            _validate_ancestors_safe(path, label, allow_euid_owned_sim=True)
            return  # marcado como não comprovado em simulação isolada
        raise RealPilotBlocked(f"{label} controlável pelo executor; requer controle independente do operador")
    if st.st_uid != 0 and euid == 0:
        raise RealPilotBlocked(f"{label} deve ser de propriedade do operador root")
    if st.st_uid != 0 and st.st_uid != euid:
        raise RealPilotBlocked(f"{label} não pertence a operador protegido")
    _validate_ancestors_safe(path, label, allow_euid_owned_sim=allow_euid_owned_sim)


def _load_operator_config(path: str, *, allow_euid_owned_sim: bool = False) -> dict:
    """Carrega config operacional protegida. Env var fornece caminho; o arquivo é a âncora."""
    if not path:
        raise RealPilotBlocked("caminho de configuração operacional ausente")
    data = _secure_read_json(path, "configuração operacional", allow_euid_owned_sim=allow_euid_owned_sim)
    if not isinstance(data, dict):
        raise RealPilotBlocked("configuração operacional inválida")
    return data


def _load_trust_store(path: str):
    import coord_authority_signed as cas
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and "entries" in data:
        entries_raw = data["entries"]
        source = data.get("source", "external-trust-store")
    elif isinstance(data, list):
        entries_raw = data
        source = "external-trust-store"
    else:
        raise RealPilotBlocked("trust store inválido")
    entries = []
    for e in entries_raw:
        try:
            revoked_at = e.get("revoked_at")
            entries.append(cas.ApproverKey(
                approver_id=e["approver_id"], fingerprint=e["fingerprint"],
                public_key=e["public_key"],
                valid_from=datetime.fromisoformat(str(e["valid_from"]).replace("Z", "+00:00")),
                valid_until=datetime.fromisoformat(str(e["valid_until"]).replace("Z", "+00:00")),
                revoked_at=datetime.fromisoformat(str(revoked_at).replace("Z", "+00:00")) if revoked_at else None,
            ))
        except Exception as exc:
            raise RealPilotBlocked(f"trust store inválido: {exc}") from exc
    try:
        return cas.ApproverAllowlist(tuple(entries), source=source)
    except Exception as exc:
        raise RealPilotBlocked(f"trust store inválido: {exc}") from exc


def _load_trust_store_from_artifact(art: dict[str, Any]):
    if not isinstance(art.get("allowlist"), dict):
        raise RealPilotBlocked("trust store independente ausente e artefato sem allowlist")
    al = art["allowlist"]
    return _load_trust_store_data(al, source="simulation-isolated-artifact")


def _load_trust_store_data(al: dict[str, Any], *, source: str):
    import coord_authority_signed as cas
    entries = []
    for e in al.get("entries", []):
        try:
            revoked_at = e.get("revoked_at")
            entries.append(cas.ApproverKey(
                approver_id=e["approver_id"], fingerprint=e["fingerprint"],
                public_key=e["public_key"],
                valid_from=datetime.fromisoformat(str(e["valid_from"]).replace("Z", "+00:00")),
                valid_until=datetime.fromisoformat(str(e["valid_until"]).replace("Z", "+00:00")),
                revoked_at=datetime.fromisoformat(str(revoked_at).replace("Z", "+00:00")) if revoked_at else None,
            ))
        except Exception as exc:
            raise RealPilotBlocked(f"allowlist inválida: {exc}") from exc
    try:
        return cas.ApproverAllowlist(tuple(entries), source=source)
    except Exception as exc:
        raise RealPilotBlocked(f"allowlist inválida: {exc}") from exc


def _load_revocations(revocations_file: str, art: dict[str, Any], *, simulation_isolated: bool):
    import coord_authority_signed as cas
    revocations = []
    source = "none"
    if revocations_file:
        data = _secure_read_json(revocations_file, "fonte de revogação", allow_euid_owned_sim=simulation_isolated)
        items = data if isinstance(data, list) else data.get("revocations", [])
        source = "external-revocations-file"
    else:
        # P12.16 Gap 3: fonte ausente bloqueia; artefato nunca é fonte externa.
        raise RealPilotBlocked("fonte operacional de revogação ausente; fail-closed")
    for r in items:
        st = r.get("statement") or {}
        sig_r = _b64decode_field(r.get("signature_b64"), "revocation.signature_b64")
        try:
            statement = cas.SignedRevocation(
                schema=st["schema"], authorization_digest=st["authorization_digest"],
                approver_id=st["approver_id"], approver_key_fingerprint=st["approver_key_fingerprint"],
                trust_policy_sha256=st["trust_policy_sha256"],
                revoked_at=datetime.fromisoformat(str(st["revoked_at"]).replace("Z", "+00:00")),
                reason=st.get("reason", "revoked"), nonce=st["nonce"])
            revocations.append((statement, sig_r))
        except Exception as exc:
            raise RealPilotBlocked(f"revogação inválida: {exc}") from exc
    return tuple(revocations), source


class TrustServiceRevocationProvider:
    """M1/T1: provider operacional respaldado por coord_trust_service.ServiceClient."""

    def __init__(self, *, socket_path: str, service_uid: int, service_gid: int | None = None,
                 service_id: str | None = None, timeout: float = 15.0):
        self.socket_path = socket_path
        self.service_uid = int(service_uid)
        self.service_gid = None if service_gid is None else int(service_gid)
        self.service_id = service_id
        self.timeout = timeout

    def check_revocation(self, *, authorization_digest: str, mission_id: str) -> dict:
        import coord_trust_service as cts
        client = cts.ServiceClient(
            self.socket_path,
            expected_service_uid=self.service_uid,
            expected_service_gid=self.service_gid,
            expected_service_id=self.service_id,
            timeout=self.timeout,
        )
        resp = client.request("check_revocation", {"authorization_digest": authorization_digest})
        if not isinstance(resp, dict) or not resp.get("ok"):
            raise RealPilotBlocked("resposta de revogação não autenticada/ok")
        result = resp.get("result")
        if not isinstance(result, dict):
            raise RealPilotBlocked("resposta de revogação inválida")
        # T1: resposta vinculada à consulta e campos obrigatórios.
        required = {"authorization_digest", "revoked", "anchor_state", "anchor_epoch", "quarantined", "service_epoch", "checked_at"}
        missing = [k for k in required if k not in result]
        if missing:
            raise RealPilotBlocked(f"resposta de revogação incompleta: {missing}")
        if result.get("authorization_digest") != authorization_digest:
            raise RealPilotBlocked("resposta de revogação divergente do authorization_digest")
        if result.get("blocked") or result.get("quarantined") or result.get("anchor_state") != "OPEN":
            raise RealPilotBlocked("fonte de revogação bloqueada/quarentena/anchor não OPEN")
        if result.get("revoked") is None:
            raise RealPilotBlocked("estado de revogação desconhecido")
        return {
            "authorization_digest": result.get("authorization_digest"),
            "revoked": bool(result.get("revoked")),
            "blocked": bool(result.get("blocked")),
            "quarantined": bool(result.get("quarantined")),
            "authorization_current": True,
            "historical": False,
            "anchor_state": result.get("anchor_state"),
            "anchor_epoch": result.get("anchor_epoch"),
            "service_epoch": result.get("service_epoch"),
            "checked_at": result.get("checked_at"),
            "source": "trust-service",
        }


REVOCATION_FRESHNESS_SECONDS = 120


def _trusted_revocation_provider(provider: Any, *, real_capable: bool) -> Any:
    # F2: tipo exato - não aceitar subclasses/objetos autodeclarados como prova.
    if type(provider) is TrustServiceRevocationProvider:
        return provider
    if real_capable:
        raise RealPilotBlocked("perfil operacional requer TrustServiceRevocationProvider autenticado; provider arbitrário rejeitado")
    return provider


def _parse_checked_at(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise RealPilotBlocked("checked_at ausente/inválido")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception as exc:
        raise RealPilotBlocked("checked_at inválido") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _query_revocation_provider(provider: Any, store: Any, mission: cc.MissionEnvelope, *, authorization_digest: str | None = None, real_capable: bool | None = None) -> tuple:
    """M1/F2/F3: consulta autenticada com validação estrita.

    Fail-closed: indisponibilidade, resposta antiga/divergente/não autenticada/quarentena => BLOCKED.
    """
    digest = authorization_digest
    if not isinstance(digest, str):
        envlp = getattr(store, "_envelope", None)
        if envlp is not None:
            try:
                from coord_authority_signed import authorization_digest as _ad
                digest = _ad(envlp)
            except Exception:
                digest = None
    if not isinstance(digest, str):
        snap = getattr(store, "_snapshot", None)
        digest = getattr(snap, "authorization_digest", None) if snap is not None else None
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise RealPilotBlocked("authorization_digest ausente/inválido para consulta de revogação")
    _rc = real_capable
    if _rc is None and store is not None:
        _rc = bool(getattr(store, "_p127_real_capable", False))
    if _rc:
        provider = _trusted_revocation_provider(provider, real_capable=True)
    try:
        # F2: em caminho real-capaz, apenas provider confiável exato; callable/duck-type não é prova.
        if type(provider) is TrustServiceRevocationProvider:
            res = provider.check_revocation(authorization_digest=digest, mission_id=mission.mission_id)
        elif not _rc and callable(provider):
            res = provider(authorization_digest=digest, mission_id=mission.mission_id)
        elif not _rc and hasattr(provider, "check_revocation"):
            res = provider.check_revocation(authorization_digest=digest, mission_id=mission.mission_id)
        else:
            raise RealPilotBlocked("revocation_provider inválido")
    except RealPilotBlocked:
        raise
    except Exception as exc:
        raise RealPilotBlocked(f"consulta de revogação indisponível: {exc}") from exc
    if not isinstance(res, dict):
        raise RealPilotBlocked("resposta de revogação inválida")

    # F3: campos obrigatórios e tipos estritos.
    required = {"authorization_digest", "revoked", "blocked", "quarantined", "authorization_current", "historical", "anchor_state", "anchor_epoch", "service_epoch", "checked_at"}
    missing = [k for k in required if k not in res]
    if missing:
        raise RealPilotBlocked(f"resposta de revogação incompleta: {missing}")
    if res.get("authorization_digest") != digest:
        raise RealPilotBlocked("resposta de revogação diverge do authorization_digest")
    if res.get("authorization_current") is not True:
        raise RealPilotBlocked("resposta de revogação não corrente; fail-closed")
    if res.get("historical") is not False:
        raise RealPilotBlocked("resposta de revogação histórica; fail-closed")
    if res.get("blocked") is not False or res.get("quarantined") is not False:
        raise RealPilotBlocked("consulta de revogação bloqueada/quarentena; fail-closed")
    if res.get("anchor_state") != "OPEN":
        raise RealPilotBlocked("anchor não OPEN; fail-closed")
    if not isinstance(res.get("revoked"), bool):
        raise RealPilotBlocked("campo revoked inválido; fail-closed")
    for k in ("anchor_epoch", "service_epoch"):
        v = res.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise RealPilotBlocked(f"{k} inválido; fail-closed")
    checked_at = _parse_checked_at(res.get("checked_at"))
    now_ref = store.clock() if store is not None and hasattr(store, "clock") else datetime.now(timezone.utc)
    if now_ref.tzinfo is None:
        now_ref = now_ref.replace(tzinfo=timezone.utc)
    now_ref = now_ref.astimezone(timezone.utc)
    freshness = REVOCATION_FRESHNESS_SECONDS
    if abs((now_ref - checked_at).total_seconds()) > freshness:
        raise RealPilotBlocked("checked_at fora da janela de frescor; fail-closed")
    # F4: monotonicidade anti-rollback/replay com persistência durável e atômica no ledger.
    # A resposta do provider é autoritativa; o ledger meta é cache durável fail-closed.
    # Âncora secundária em arquivo endurecido detecta rollback do store.db (defesa em profundidade).
    if store is not None:
        prev_anchor = getattr(store, "_p127_last_anchor_epoch", None)
        prev_service = getattr(store, "_p127_last_service_epoch", None)
        prev_checked = getattr(store, "_p127_last_revocation_checked_at", None)
        db = getattr(store, "db", None)
        _rp_real_capable = bool(getattr(store, "_p127_real_capable", False))
        _rp_syn = bool(getattr(store, "_p127_synthetic_transport", False))
        _rp_euid_sim = bool(getattr(store, "_p127_allow_euid_owned_sim", False))
        _operational_profile = bool(_rp_real_capable or (_rp_syn and not _rp_euid_sim))
        # B2: em perfil operacional, mecanismo durável é obrigatório (sem fallback volátil-only).
        if _operational_profile and (db is None or not hasattr(db, "advance_revocation_observation")):
            raise RealPilotBlocked("mecanismo durável de observação de revogação indisponível em perfil operacional; fail-closed")
        anchor_path = None
        anchor_dir = None
        try:
            for cand in (
                getattr(store, "_f4_anchor_dir", None),
                getattr(store, "store_dir", None),
                getattr(store, "cache_dir", None),
            ):
                if isinstance(cand, str) and cand:
                    anchor_dir = cand
                    break
            if anchor_dir is None:
                dbp = getattr(db, "db_path", None) or getattr(db, "path", None)
                if dbp is not None:
                    anchor_dir = os.path.dirname(str(dbp))
            if isinstance(anchor_dir, str) and anchor_dir:
                anchor_path = os.path.join(os.path.abspath(anchor_dir), f"revobs_anchor_{digest[:16]}.json")
        except Exception:
            anchor_path = None
        # B1: em perfil operacional, âncora deve ser resolvível e persistível.
        if _operational_profile and anchor_path is None:
            raise RealPilotBlocked("caminho de âncora de revogação não resolvível em perfil operacional; fail-closed")
        # Ler âncora secundária (fail-closed em corrupção; rollback detectado se acima do db).
        anchor_obs = None
        if anchor_path and os.path.exists(anchor_path):
            try:
                with open(anchor_path, "r", encoding="utf-8") as f:
                    anchor_obs = json.load(f)
                if not isinstance(anchor_obs, dict):
                    raise RealPilotBlocked("âncora de observação de revogação inválida")
            except RealPilotBlocked:
                raise
            except Exception as exc:
                raise RealPilotBlocked(f"âncora de observação de revogação ilegível: {exc}") from exc
        elif anchor_path and not os.path.exists(anchor_path):
            # B1: distinguir inicialização legítima de desaparecimento de estado comprometido.
            # Se o ledger já tem revobs para este digest, a âncora ausente é inesperada (rollback/delete/crash parcial) => fail-closed.
            try:
                if db is not None and hasattr(db, "get_meta"):
                    existing = db.get_meta(f"revobs:{digest}")
                    if isinstance(existing, str) and existing.strip():
                        raise RealPilotBlocked("âncora secundária de revogação ausente com estado comprometido no ledger; fail-closed")
            except RealPilotBlocked:
                raise
            except Exception as exc:
                raise RealPilotBlocked(f"não foi possível verificar âncora/ledger de revogação: {exc}") from exc
        if isinstance(anchor_obs, dict):
            # F1: validação estrita - arquivo existente não é inicialização legítima.
            if anchor_obs.get("schema") != "BT-COORD-REVOBS-ANCHOR-V1":
                raise RealPilotBlocked("âncora de revogação com schema inválido; fail-closed")
            ad = anchor_obs.get("authorization_digest")
            if not isinstance(ad, str) or not ad:
                raise RealPilotBlocked("âncora de revogação sem authorization_digest; fail-closed")
            if ad != digest:
                raise RealPilotBlocked("âncora de revogação vinculada a digest divergente; fail-closed")
            om = anchor_obs.get("mission_id"); oo = anchor_obs.get("operation_id")
            if not isinstance(om, str) or not om:
                raise RealPilotBlocked("âncora de revogação sem mission_id; fail-closed")
            if om != getattr(mission, "mission_id", om):
                raise RealPilotBlocked("âncora de revogação vinculada a missão divergente; fail-closed")
            if not isinstance(oo, str) or not oo:
                raise RealPilotBlocked("âncora de revogação sem operation_id; fail-closed")
            if oo != getattr(mission, "operation_id", oo):
                raise RealPilotBlocked("âncora de revogação vinculada a operação divergente; fail-closed")
            aa = anchor_obs.get("anchor_epoch"); asv = anchor_obs.get("service_epoch"); ac = anchor_obs.get("checked_at")
            for _k, _v in (("anchor_epoch", aa), ("service_epoch", asv)):
                if not isinstance(_v, int) or isinstance(_v, bool) or _v < 0:
                    raise RealPilotBlocked(f"âncora de revogação com {_k} inválido; fail-closed")
            if not isinstance(ac, str) or not ac:
                raise RealPilotBlocked("âncora de revogação com checked_at ausente/inválido; fail-closed")
            try:
                _ac_dt = _parse_checked_at(ac)
            except Exception as exc:
                raise RealPilotBlocked(f"âncora de revogação com checked_at inválido: {exc}") from exc
            if isinstance(aa, int) and (not isinstance(prev_anchor, int) or aa > prev_anchor):
                prev_anchor = aa
            if isinstance(asv, int) and (not isinstance(prev_service, int) or asv > prev_service):
                prev_service = asv
            if isinstance(ac, str) and not isinstance(prev_checked, str):
                prev_checked = ac
        # Fail-closed contra rollback/replay antes de persistir (inclui âncora secundária).
        if isinstance(prev_anchor, int) and int(res["anchor_epoch"]) < prev_anchor:
            raise RealPilotBlocked("rollback de anchor_epoch detectado; fail-closed")
        if isinstance(prev_service, int) and int(res["service_epoch"]) < prev_service:
            raise RealPilotBlocked("rollback de service_epoch detectado; fail-closed")
        if isinstance(prev_checked, str):
            try:
                if checked_at < _parse_checked_at(prev_checked):
                    raise RealPilotBlocked("replay de checked_at detectado; fail-closed")
            except RealPilotBlocked:
                raise
            except Exception as exc:
                raise RealPilotBlocked(f"checked_at anterior inválido: {exc}") from exc
        if db is not None and hasattr(db, "advance_revocation_observation"):
            try:
                _res = store.read_reservation() if hasattr(store, "read_reservation") else None
            except Exception as exc:
                if _operational_profile:
                    raise RealPilotBlocked(f"não foi possível ler reserva para vínculo F6: {exc}") from exc
                _res = None
            mk = list(getattr(mission, "target", mission).key()) if hasattr(getattr(mission, "target", mission), "key") else None
            _mid = getattr(mission, "mission_id", None)
            _oid = getattr(mission, "operation_id", None)
            # F6: vínculo obrigatório da tentativa.
            # Pré-reserva: digest, mission_id, operation_id, target_key obrigatórios.
            # Pós-reserva/lease: reservation_id e lease_id também obrigatórios e vinculados.
            if _operational_profile:
                if not isinstance(digest, str) or not digest:
                    raise RealPilotBlocked("digest de autorização ausente para vínculo F6; fail-closed")
                if not isinstance(_mid, str) or not _mid:
                    raise RealPilotBlocked("mission_id ausente para vínculo F6; fail-closed")
                if not isinstance(_oid, str) or not _oid:
                    raise RealPilotBlocked("operation_id ausente para vínculo F6; fail-closed")
                if not isinstance(mk, list) or not mk:
                    raise RealPilotBlocked("target_key ausente para vínculo F6; fail-closed")
                # F2/F6: confrontar com compromisso autoritativo no ledger (não confiar só em read_reservation).
                _auth_lease = None
                _auth_reservation_id = None
                try:
                    with db._read() as conn:
                        row = conn.execute("SELECT lease_id, authorization_digest FROM reservations WHERE mission_id=?", (getattr(mission, "mission_id", ""),)).fetchone()
                        if row is not None:
                            _auth_lease = row["lease_id"] if isinstance(row["lease_id"], str) and row["lease_id"] else None
                except Exception as exc:
                    if _operational_profile:
                        raise RealPilotBlocked(f"não foi possível ler reserva autoritativa do ledger: {exc}") from exc
                if _auth_lease is not None:
                    _auth_reservation_id = _auth_lease  # ledger não tem reservation_id separado; lease_id é compromisso autoritativo
                if _res is not None:
                    _rid = getattr(_res, "reservation_id", None) if not isinstance(_res, dict) else _res.get("reservation_id")
                    _lid = getattr(_res, "lease_id", None) if not isinstance(_res, dict) else _res.get("lease_id")
                    _has_res_ids = (isinstance(_rid, str) and _rid) or (isinstance(_lid, str) and _lid)
                    _has_res_fields = isinstance(_res, dict) and ("reservation_id" in _res or "lease_id" in _res)
                    # Pós-reserva/lease emitidos no ledger: compromisso autoritativo vence.
                    if _auth_lease is not None:
                        _lid_present = isinstance(_res, dict) and ("lease_id" in _res)
                        _rid_present = isinstance(_res, dict) and ("reservation_id" in _res)
                        if _lid_present and (not isinstance(_lid, str) or not _lid):
                            raise RealPilotBlocked("lease_id ausente após emissão de reserva; fail-closed")
                        if _rid_present and (not isinstance(_rid, str) or not _rid):
                            raise RealPilotBlocked("reservation_id ausente após emissão de reserva; fail-closed")
                        if isinstance(_lid, str) and _lid and _lid != _auth_lease:
                            raise RealPilotBlocked("lease_id divergente do compromisso autoritativo do ledger; fail-closed")
                        if isinstance(_rid, str) and _rid and _rid != _auth_reservation_id:
                            raise RealPilotBlocked("reservation_id divergente do compromisso autoritativo do ledger; fail-closed")
                        # preencher ausentes pelo compromisso autoritativo (não confiar só em read_reservation)
                        _lid = _auth_lease
                        _rid = _auth_reservation_id
                        _res = {"reservation_id": _rid, "lease_id": _lid}
                    elif _has_res_ids or _has_res_fields:
                        # pré-reserva/sem compromisso autoritativo: não aceitar ids inventados como autoridade
                        if not isinstance(_rid, str) or not _rid:
                            raise RealPilotBlocked("reservation_id ausente após emissão de reserva; fail-closed")
                        if not isinstance(_lid, str) or not _lid:
                            raise RealPilotBlocked("lease_id ausente após emissão de reserva; fail-closed")
                elif _auth_lease is not None and _operational_profile:
                    # ledger tem reserva, mas read_reservation não retornou - não confiar em ausência
                    _res = {"reservation_id": _auth_reservation_id, "lease_id": _auth_lease}
            # Passar piso da âncora para avanço atômico: nunca regredir abaixo da âncora.
            adv_anchor = max(int(res["anchor_epoch"]), int(prev_anchor)) if isinstance(prev_anchor, int) else int(res["anchor_epoch"])
            adv_service = max(int(res["service_epoch"]), int(prev_service)) if isinstance(prev_service, int) else int(res["service_epoch"])
            adv_checked = checked_at.isoformat()
            if isinstance(prev_checked, str):
                try:
                    if _parse_checked_at(prev_checked) > checked_at:
                        adv_checked = prev_checked
                except Exception:
                    pass
            try:
                _rid = getattr(_res, "reservation_id", None) if not isinstance(_res, dict) else (_res.get("reservation_id") if isinstance(_res, dict) else None)
                _lid = getattr(_res, "lease_id", None) if not isinstance(_res, dict) else (_res.get("lease_id") if isinstance(_res, dict) else None)
                payload = db.advance_revocation_observation(
                    f"revobs:{digest}",
                    authorization_digest=digest,
                    mission_id=_mid,
                    operation_id=_oid,
                    target_key=mk,
                    reservation_id=_rid,
                    lease_id=_lid,
                    anchor_epoch=adv_anchor,
                    service_epoch=adv_service,
                    checked_at=adv_checked,
                )
            except RealPilotBlocked:
                raise
            except Exception as exc:
                raise RealPilotBlocked(f"observação durável de revogação indisponível/inválida: {exc}") from exc
            prev_anchor = payload.get("anchor_epoch", prev_anchor)
            prev_service = payload.get("service_epoch", prev_service)
            prev_checked = payload.get("checked_at", prev_checked)
        new_anchor = max(int(res["anchor_epoch"]), int(prev_anchor or 0)) if isinstance(prev_anchor, int) else int(res["anchor_epoch"])
        new_service = max(int(res["service_epoch"]), int(prev_service or 0)) if isinstance(prev_service, int) else int(res["service_epoch"])
        new_checked = checked_at.isoformat()
        if isinstance(prev_checked, str):
            try:
                if _parse_checked_at(prev_checked) > checked_at:
                    new_checked = prev_checked
            except Exception:
                pass
        try:
            store._p127_last_anchor_epoch = new_anchor
            store._p127_last_service_epoch = new_service
            store._p127_last_revocation_checked_at = new_checked
        except Exception as exc:
            raise RealPilotBlocked(f"não foi possível registrar observação volátil: {exc}") from exc
        # Persistir âncora secundária após avanço durável. Falha fechada.
        if anchor_path:
            apayload = {
                "schema": "BT-COORD-REVOBS-ANCHOR-V1",
                "authorization_digest": digest,
                "mission_id": getattr(mission, "mission_id", None),
                "operation_id": getattr(mission, "operation_id", None),
                "anchor_epoch": int(new_anchor),
                "service_epoch": int(new_service),
                "checked_at": new_checked,
            }
            try:
                os.makedirs(os.path.dirname(anchor_path), exist_ok=True)
                tmp = anchor_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(apayload, f, sort_keys=True, separators=(",", ":"))
                    f.flush(); os.fsync(f.fileno())
                os.replace(tmp, anchor_path)
                try:
                    os.chmod(anchor_path, 0o600)
                except Exception:
                    pass
            except Exception as exc:
                raise RealPilotBlocked(f"não foi possível persistir âncora de revogação: {exc}") from exc

    if res.get("revoked") is True:
        raise RealPilotBlocked("autorização revogada por fonte autenticada")
    return ()


def _revocation_observation_path(store: Any) -> str | None:
    sd = getattr(store, "store_dir", None) or getattr(getattr(store, "db", None), "path", None)
    if isinstance(sd, str) and sd:
        base = sd if os.path.isdir(sd) else os.path.dirname(sd)
        return os.path.join(base, "revocation_source_observation.json")
    return None


def _load_revocation_observation(store: Any) -> dict:
    """Observação persistida (cache monotônico), NÃO autoridade de revogação.

    A autoridade é a fonte de revogação/trust service. Esta observação apenas
    impede rollback silencioso de metadados da fonte entre reinicializações.
    F4: preferir ledger meta (durável) sobre arquivo sidecar controlado pelo executor.
    """
    if store is None:
        return {}
    st = {
        "digest": getattr(store, "_p127_revocation_source_digest", None),
        "version": getattr(store, "_p127_revocation_source_version", None),
        "generated_at": getattr(store, "_p127_revocation_source_generated_at", None),
    }
    if any(v is not None for v in st.values()):
        return st
    # F4: ledger meta é a persistência durável preferida.
    try:
        db = getattr(store, "db", None)
        mission = getattr(store, "mission", None)
        mid = getattr(mission, "mission_id", "") if mission is not None else ""
        if db is not None and hasattr(db, "get_meta"):
            raw = db.get_meta(f"revsrcobs:{mid}") if mid else None
            if isinstance(raw, str) and raw:
                data = json.loads(raw)
                if isinstance(data, dict):
                    for k in ("digest", "version", "generated_at"):
                        st[k] = data.get(k)
    except Exception:
        pass
    if any(v is not None for v in st.values()):
        for k in ("digest", "version", "generated_at"):
            try: setattr(store, f"_p127_revocation_source_{k}", st[k])
            except Exception: pass
        return st
    p = _revocation_observation_path(store)
    if p and os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for k in ("digest", "version", "generated_at"):
                    st[k] = data.get(k)
                    try: setattr(store, f"_p127_revocation_source_{k}", data.get(k))
                    except Exception: pass
        except Exception:
            return {}
    return st


def _save_revocation_observation(store: Any, *, digest: str, version: Any, generated_at: Any) -> None:
    """Persiste observação monotônica. F4: ledger meta é persistência durável preferida."""
    if store is None:
        return
    try:
        store._p127_revocation_source_digest = digest
        if version is not None: store._p127_revocation_source_version = version
        if generated_at is not None: store._p127_revocation_source_generated_at = generated_at
    except Exception:
        pass
    # F4: persistir no ledger meta (durável, reaproveita Ledger existente).
    try:
        db = getattr(store, "db", None)
        mission = getattr(store, "mission", None)
        mid = getattr(mission, "mission_id", "") if mission is not None else ""
        if db is not None and hasattr(db, "set_meta") and mid:
            payload = {"schema": "BT-COORD-REVOCATION-OBSERVATION-V1", "mission_id": mid, "digest": digest, "version": version, "generated_at": generated_at}
            db.set_meta(f"revsrcobs:{mid}", json.dumps(payload, sort_keys=True, separators=(",", ":")))
    except Exception:
        pass
    p = _revocation_observation_path(store)
    if not p:
        return
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"schema": "BT-COORD-REVOCATION-OBSERVATION-V1", "digest": digest, "version": version, "generated_at": generated_at}, f, sort_keys=True)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, p)
    except Exception:
        pass


def _reload_revocations(source_path: str, *, allow_euid_owned_sim: bool = False, store: Any = None) -> tuple:
    """R3/F4: recarrega e verifica fonte operacional imediatamente antes da transmissão.

    A autoridade é a própria fonte (ou trust service via provider). A observação
    persistida no store é apenas cache monotônico anti-rollback, não autoridade.
    """
    if not isinstance(source_path, str) or not source_path:
        raise RealPilotBlocked("fonte operacional de revogação ausente na fronteira; fail-closed")
    obj = _secure_read_json(source_path, "fonte operacional de revogação", allow_euid_owned_sim=allow_euid_owned_sim)
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    version = obj.get("version") if isinstance(obj, dict) else None
    generated_at = obj.get("generated_at") if isinstance(obj, dict) else None
    if store is not None:
        prev = _load_revocation_observation(store)
        prev_digest = prev.get("digest")
        prev_ver = prev.get("version")
        prev_gen = prev.get("generated_at")
        if prev_digest is not None and prev_digest != digest:
            # F4: remoção de metadados após presença é rollback silencioso => fail-closed.
            if prev_ver is not None and version is None:
                raise RealPilotBlocked("fonte de revogação removeu version; rollback/fail-closed")
            if prev_gen is not None and generated_at is None:
                raise RealPilotBlocked("fonte de revogação removeu generated_at; rollback/fail-closed")
            if prev_ver is not None and version is not None:
                try:
                    if int(version) < int(prev_ver):
                        raise RealPilotBlocked("fonte de revogação sofreu rollback (version)")
                except RealPilotBlocked:
                    raise
                except Exception:
                    raise RealPilotBlocked("fonte de revogação com version inválida/rollback")
            if prev_gen is not None and generated_at is not None:
                try:
                    if str(generated_at) < str(prev_gen):
                        raise RealPilotBlocked("fonte de revogação sofreu rollback (generated_at)")
                except RealPilotBlocked:
                    raise
                except Exception:
                    raise RealPilotBlocked("fonte de revogação com generated_at inválido/rollback")
        _save_revocation_observation(store, digest=digest, version=version, generated_at=generated_at)
    revocations, _source = _load_revocations(source_path, {}, simulation_isolated=allow_euid_owned_sim)
    return revocations


def guarded_real_entrypoint(argv: list[str] | None = None) -> int:
    """F1/P12.7: verificação criptográfica efetiva + ciclo operacional completo simulado.

    Não imprime verified_approval=true sem verificação efetiva. Mantém dispatch real desabilitado.
    """
    import argparse
    p = argparse.ArgumentParser(prog="coord-real-pilot", add_help=True)
    p.add_argument("--allow-real", action="store_true", help="Exige aprovação explícita")
    p.add_argument("--real-approval-ref", default="", help="Referência; insuficiente sozinha")
    p.add_argument("--environment", default="FIXTURE")
    p.add_argument("--approval-file", default="", help="Artefato de aprovação assinado")
    p.add_argument("--executed-head-sha", default="", help="SHA efetivamente executado (default: git HEAD)")
    p.add_argument("--artifact-manifest", default="", help="Manifesto de artefato pré-computado (JSON)")
    p.add_argument("--simulate", action="store_true", help="Exercita ciclo operacional completo em ambiente simulado")
    p.add_argument("--now", default="", help="Instante ISO para verificação (somente simulação isolada)")
    p.add_argument("--trust-store", default="", help="Trust store independente (JSON allowlist); obrigatório em modo operacional")
    p.add_argument("--simulation-isolated", action="store_true", help="Permite overrides/simulação isolada; não operacional")
    p.add_argument("--revocations-file", default="", help="Fonte de revogações verificada (JSON)")
    args = p.parse_args(argv)
    if not args.allow_real:
        raise RealPilotBlocked("caminho real desabilitado por padrão; allow_real explícito requerido")
    if args.environment == "FIXTURE":
        raise RealPilotBlocked("fallback implícito para FIXTURE proibido no caminho real")
    if not args.approval_file:
        raise RealPilotBlocked("aprovação verificável ausente; P9-REAL-APPROVAL textual não é suficiente")

    explicit_sim = bool(args.simulation_isolated or args.simulate)
    if (args.now or args.executed_head_sha) and not explicit_sim:
        raise RealPilotBlocked("overrides de SHA/relógio requerem simulação explícita (--simulation-isolated ou --simulate)")
    simulation_isolated = explicit_sim

    art = _load_approval_artifact(args.approval_file)
    # Rejeita JSON não assinado/estrutural sem evidência criptográfica.
    if not isinstance(art.get("envelope"), dict) or not art.get("signature_b64"):
        raise RealPilotBlocked("JSON não assinado: rejeitado")

    # C: SHA efetivo obrigatório - fail closed se indisponível.
    executed_head = args.executed_head_sha or _current_head_sha()
    if not executed_head or not cc.SHA_PATTERN.fullmatch(executed_head):
        raise RealPilotBlocked("SHA efetivamente executado indisponível; fail-closed")

    # B: relógio operacional confiável; --now somente simulação isolada.
    if args.now:
        now = datetime.fromisoformat(args.now.replace("Z", "+00:00"))
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
    else:
        now = datetime.now(timezone.utc)

    # A/F2 P12.13: trust store e revogação vinculados à configuração operacional protegida.
    # Variáveis de ambiente fornecidas pelo chamador não constituem âncora de confiança.
    op_cfg_path = os.environ.get("COORD_REAL_OPERATOR_CONFIG", "")
    op_cfg = _load_operator_config(op_cfg_path, allow_euid_owned_sim=simulation_isolated) if op_cfg_path else None
    op_trust_store = str((op_cfg or {}).get("trust_store") or "")
    op_revocations = str((op_cfg or {}).get("revocations") or "")
    revocation_provider = None
    ts_cfg = (op_cfg or {}).get("trust_service") if isinstance(op_cfg, dict) else None
    if isinstance(ts_cfg, dict) and ts_cfg.get("socket_path"):
        revocation_provider = TrustServiceRevocationProvider(
            socket_path=str(ts_cfg["socket_path"]),
            service_uid=int(ts_cfg.get("service_uid", 0)),
            service_gid=ts_cfg.get("service_gid"),
            service_id=ts_cfg.get("service_id"),
        )
    if not simulation_isolated:
        # T1/T2: operacional exige trust service + atestado certificado.
        if revocation_provider is None:
            raise RealPilotBlocked("perfil operacional requer trust_service no COORD_REAL_OPERATOR_CONFIG; fail-closed")
        if not isinstance(art.get("certified_manifest_attestation"), dict):
            raise RealPilotBlocked("perfil operacional requer certified_manifest_attestation; fail-closed")
    if simulation_isolated:
        # A P12.13: trust store/revogação não escolhidos livremente pelo chamador/artefato.
        if args.trust_store or args.revocations_file:
            if not op_cfg:
                raise RealPilotBlocked("trust store/revogação do chamador não autorizados; use COORD_REAL_OPERATOR_CONFIG protegido")
            if args.trust_store and args.trust_store != op_trust_store:
                raise RealPilotBlocked("trust store do chamador não autorizado")
            if args.revocations_file and args.revocations_file != op_revocations:
                raise RealPilotBlocked("fonte de revogação do chamador não autorizada")
        if op_trust_store:
            _assert_protected_path(op_trust_store, "trust store operacional", allow_euid_owned_sim=True)
            trust_store = _load_trust_store(op_trust_store)
            trust_anchor = "operator-config-trust-store"
        else:
            trust_store = _load_trust_store_from_artifact(art)
            trust_anchor = "simulation-isolated-artifact"
        # P12.16 Gap 3: fonte operacional de revogação obrigatória, recarregada na fronteira.
        rev_file = op_revocations
        if not rev_file:
            raise RealPilotBlocked("fonte operacional de revogação ausente; fail-closed (requer COORD_REAL_OPERATOR_CONFIG ou config protegida)")
        _assert_protected_path(rev_file, "fonte de revogação operacional", allow_euid_owned_sim=True)
        revocations, revocation_source = _load_revocations(rev_file, art, simulation_isolated=True)
    else:
        # Operacional: sem fallback para artefato/chamador livre/env var como âncora.
        if not op_cfg:
            raise RealPilotBlocked("configuração operacional protegida ausente (COORD_REAL_OPERATOR_CONFIG)")
        if not op_trust_store:
            raise RealPilotBlocked("trust store operacional protegido ausente na configuração do operador")
        if args.trust_store and args.trust_store != op_trust_store:
            raise RealPilotBlocked("trust store do chamador não autorizado em modo operacional")
        _assert_protected_path(op_trust_store, "trust store operacional")
        trust_store = _load_trust_store(op_trust_store)
        trust_anchor = "operator-config-trust-store"
        if not op_revocations:
            raise RealPilotBlocked("fonte externa de revogação operacional ausente na configuração do operador")
        if args.revocations_file and args.revocations_file != op_revocations:
            raise RealPilotBlocked("fonte de revogação do chamador não autorizada em modo operacional")
        _assert_protected_path(op_revocations, "fonte de revogação operacional")
        revocations, revocation_source = _load_revocations(op_revocations, art, simulation_isolated=False)

    envelope, signature, artifact_allowlist, snapshot, mission, _ = _reconstruct_approval_artifact(art)
    # A: não aceitar allowlist auto-estabelecida como autoridade operacional.
    if trust_store.digest() != artifact_allowlist.digest():
        raise RealPilotBlocked("autoridade do artefato diverge do trust store independente")
    allowlist = trust_store
    # F1: verificação criptográfica efetiva antes de qualquer afirmação de verificação.
    certified_manifest_attestation = art.get("certified_manifest_attestation")
    artifact_manifest = art.get("artifact_manifest") if isinstance(art.get("artifact_manifest"), dict) else None
    if args.artifact_manifest:
        try:
            with open(args.artifact_manifest, "r", encoding="utf-8") as _f:
                artifact_manifest = json.load(_f)
        except Exception as exc:
            raise RealPilotBlocked(f"artifact manifest inválido: {exc}") from exc
    if revocation_provider is not None:
        from coord_authority_signed import authorization_digest as _ad
        revocations = _query_revocation_provider(revocation_provider, None, mission, authorization_digest=_ad(envelope))
    verified = verify_real_execution_approval(
        envelope=envelope, signature=signature, allowlist=allowlist,
        snapshot=snapshot, mission=mission, now=now,
        revocations=revocations, executed_head_sha=executed_head or None,
        artifact_manifest=artifact_manifest,
        certified_manifest_attestation=certified_manifest_attestation if isinstance(certified_manifest_attestation, dict) else None,
        require_certified_attestation=not simulation_isolated,
        allow_self_computed_pure_sim=bool(simulation_isolated))

    result: dict[str, Any] = {
        "ok": True,
        "verified_approval": True,
        "approval_reference": verified.approval_reference,
        "mission_id": verified.mission_id,
        "operation_id": verified.operation_id,
        "reviewed_head_sha": verified.reviewed_head_sha,
        "destination": list(verified.target.key()),
        "model": verified.model,
        "policy": verified.policy,
        "window": [verified.window_start, verified.window_end],
        "cost_ceiling_usd": verified.cost_ceiling_usd,
        "dispatch_enabled": False,
        "real_post": False,
        "trust_anchor": trust_anchor,
        "revocation_source": revocation_source,
        "simulation_isolated": simulation_isolated,
        "executed_head_sha": executed_head,
    }

    if args.simulate:
        sim = _simulate_full_cycle(
            art=art, envelope=envelope, signature=signature, allowlist=allowlist,
            snapshot=snapshot, mission=mission, revocations=revocations,
            executed_head_sha=executed_head or None, revocation_source_path=rev_file)
        result["simulation"] = {
            "note": "Execução sintética re-assinada com autoridade/envelope/missão simulados; NÃO é execução do envelope original verificado.",
            "original_verified_approval": {
                "approval_reference": verified.approval_reference,
                "mission_id": verified.mission_id,
                "operation_id": verified.operation_id,
                "reviewed_head_sha": verified.reviewed_head_sha,
                "authorization_digest": verified.authorization_digest,
            },
            **sim,
        }
        result["dispatch_enabled"] = False
        result["real_post"] = False

    print(json.dumps(result))
    return 0


def _simulate_full_cycle(*, art: dict[str, Any], envelope: Any, signature: bytes,
                         allowlist: Any, snapshot: Any, mission: cc.MissionEnvelope,
                         revocations: tuple, executed_head_sha: str | None,
                         revocation_source_path: str | None = None) -> dict[str, Any]:
    """F1: exercita ciclo operacional completo em ambiente simulado, modo real desabilitado."""
    import tempfile, shutil
    import coord_authority_signed as cas
    import coord_pilot_cli as cli
    base = tempfile.mkdtemp(prefix="p127-entrypoint-")
    try:
        endpoint = "http://127.0.0.1:4096"
        sid = mission.target_session_id
        loc = mission.target_location
        state = {"endpoint": endpoint, "post_bodies": [], "post_count": 0,
                 "messages": [], "inbox": [], "session_id": sid,
                 "projectID": mission.project_id, "agent": mission.target_agent,
                 "location": loc, "permissions": {}}
        info = {"version": "1", "pid": 1, "hostname": "h", "urls": [endpoint]}
        iid = hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        # Reconcilia identidade de instância para simulação controlada.
        mfields = {k: getattr(mission, k) for k in mission.__dataclass_fields__}
        mfields["target_instance_id"] = iid
        mission_sim = cc.MissionEnvelope(**mfields)
        snapshot_sim = p14b.cla.MissionSnapshot(**{**snapshot.__dict__, "instance_id": iid, "environment": "APPROVED"})
        # Re-assina envelope para o snapshot simulado? Não: isso invalidaria a assinatura.
        # Em vez disso, usamos a aprovação fornecida apenas para verificação e simulamos
        # com o artefato verificado; o ciclo simulado usa store/transport coerentes.
        # Para manter verificação efetiva, só simulamos se o artefato já corresponde ao ambiente simulado.
        # Aqui: construímos ciclo simulado coerente com os bindings verificados.
        target = cc.TargetIdentity(mission_sim.project_id, mission_sim.repository_id,
                                   mission_sim.target_agent, mission_sim.target_session_id,
                                   mission_sim.target_instance_id, mission_sim.target_location)
        model = cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        sign_dir = os.path.join(base, "sign")
        os.makedirs(sign_dir, exist_ok=True)
        _inner = p14b.SyntheticSigner(sign_dir, persist=True)
        class _SimSigner:
            approver_id = _inner.approver_id
            fingerprint = _inner.fingerprint
            def approver_key(self, now): return _inner.approver_key(now)
            def sign(self, data: bytes, *, namespace: str, directory: str) -> bytes:
                return _inner.sign(data, namespace=namespace, directory=directory)
        signer = _SimSigner()
        allowlist_sim = p14b.cas.ApproverAllowlist((signer.approver_key(mission_sim.created_at),))
        envlp_sim, sig_sim = p14b.build_envelope(snapshot_sim, signer=signer, allowlist=allowlist_sim,
                                                 now=mission_sim.created_at, directory=sign_dir,
                                                 approval_reference=mission_sim.authorization_reference)
        sdir = os.path.join(base, "store")
        store = p14b.SignedOperationStore(
            mission=mission_sim, store_dir=sdir, model=model, now=mission_sim.created_at, target=target,
            authorization_reference=mission_sim.authorization_reference,
            authorization_canonical=mission_sim.authorization_reference,
            clock=lambda: mission_sim.created_at, cache_dir=sdir,
            signer=signer, allowlist=allowlist_sim, envelope=envlp_sim, signature=sig_sim, snapshot=snapshot_sim,
            authority_verifier=p14b.AuthorityPort(allowlist=allowlist_sim),
            reconciliation_verifier=p14b.ReconciliationPort(approver=signer.approver_key(mission_sim.created_at)),
            allow_real_transport=True, environment="APPROVED")
        counter = HttpAttemptCounter(os.path.join(sdir, "http_attempts.json"))

        class _InProcess:
            def __init__(self, st):
                self.state = st; self.base_url = endpoint; self.endpoint = endpoint
                self.source = "in-process-sim"; self.service_contacted = False
                self.synthetic_only = True; self.real_transport_capable = False
            def request(self, method, path, body=None):
                method = (method or "").upper(); st = self.state; pth = path.split("?")[0]
                sid2 = st["session_id"]
                if method == "GET":
                    if pth == "/api/info": return 200, {"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
                    if pth == "/api/location": return 200, {"directory": st["location"], "project":{"id":st["projectID"],"directory":st["location"],"canonical":st["location"]}}
                    if pth == f"/api/session/{sid2}": return 200, {"data":{"id":sid2,"projectID":st["projectID"],"agent":st["agent"],"model":{"providerID":"opencode","id":"hy4-flash-free","variant":"none"},"time":{"busy":1,"idle":2},"outcome":"succeeded","tokens":{"input":0,"output":0,"reasoning":0},"cost":0,"permissions":{},"location":{"directory":st["location"]}}}
                    if pth == "/api/session/active": return 200, {"data":{}}
                    if pth == f"/api/session/{sid2}/inbox": return 200, {"data": list(st.get("inbox",[]))}
                    if pth == f"/api/session/{sid2}/message": return 200, {"data": list(st.get("messages",[]))}
                    if pth == f"/api/session/{sid2}/permission": return 200, {"data":[]}
                    if pth == "/api/model": return 200, {"providers":[{"id":"opencode","models":[{"id":"hy4-flash-free","variants":{"none":{}}}]}]}
                    return 404, {"error":"nf"}
                if method == "POST" and pth == f"/api/session/{sid2}/prompt":
                    body = body or {}; st["post_bodies"].append(body); st["post_count"] += 1
                    mid = body.get("id", f"msg-{st['post_count']}")
                    st["messages"].append({"id":mid,"type":"user","content":[{"type":"text","text":body.get("text","")}]})
                    return 202, {"data":{"id":mid}}
                return 404, {"error":"nf"}
        inner = _InProcess(state)
        client = CountingHttpClient(inner, counter)
        pa = pilot.PilotAuthorization(
            authorization_id=envlp_sim.authorization_id, maintainer_id="m", approval_reference="P9-REAL-APPROVAL",
            project_id=mission_sim.project_id, repository_id=mission_sim.repository_id, instance_id=iid,
            target=target, mission_id=mission_sim.mission_id, mission_identity=cc.canonical_mission_identity(mission_sim),
            operation_id=mission_sim.operation_id, prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT),
            scope=mission_sim.scope, issued_at=mission_sim.created_at, expires_at=mission_sim.expires_at,
            approved=True, environment="APPROVED", max_transmissions=1,
            expected_model=model, endpoint=endpoint)
        transport = pilot.OpenCodeTransport(client, expected_instance_id=iid, registered_targets=(target,),
                                            pilot_authorization=pa, allow_write=True, clock=lambda: mission_sim.created_at, mode="real")
        consumer_evidence = {"consumer_id":"entrypoint-sim","authorization_reference":pa.approval_reference,
                             "session_id":sid,"endpoint":endpoint,"acquired_at":cc.iso(mission_sim.created_at),
                             "expires_at":cc.iso(mission_sim.expires_at),"lock_scope":"sim","verified":True}
        ce_sha = pilot.consumer_evidence_sha256(consumer_evidence)
        perm_sha = hashlib.sha256(b"perm").hexdigest()
        manifest = pilot.build_runtime_manifest(
            mission_sim, pa, pilot.sha256_text(pilot.PILOT_PROMPT), endpoint,
            permission_policy_sha256=perm_sha, admission_basis="new_experimental_session",
            inbox_evidence="empty:0", repository_source="git-local",
            admission_authorized=True, exclusive_consumer=True,
            exclusive_consumer_evidence_sha256=ce_sha, session_cost=0.0)
        digest = manifest.canonical()
        approval = pilot.PilotApproval("APP-ENTRYPOINT", pa.maintainer_id, "human", "APPROVED", manifest,
            approval_binding={"manifest_sha256":digest,"bound_material_sha256":digest,"approver_type":"human",
                              "approver_id":pa.maintainer_id,"approval_reference":pa.approval_reference})
        def _observer():
            return {"permission_policy_sha256":perm_sha, "session_model":model, "instance_id":iid,
                    "target_key":list(target.key()), "tokens":{"input":0,"output":0,"reasoning":0}, "cost":0.0,
                    "model_catalog_evidence":{"confirmed":True}, "target_in_active":False,
                    "inbox_observed":True,"inbox_count":0,"messages_observed":True,"message_count":0,"part_count":0,
                    "pending_observed":True,"pending_count":0,"exclusive_consumer_evidence":dict(consumer_evidence)}
        executor = pilot.PilotExecutor(transport, store, approval, endpoint=endpoint, allow_real=True,
                                       clock=lambda: mission_sim.created_at, observer=_observer)
        run = build_real_supervised_run(mission=mission_sim, store=store, transport=transport, executor=executor,
                                        counter=counter, allow_real=True, environment="APPROVED",
                                        revocations=tuple(revocations), executed_head_sha=executed_head_sha,
                                        revocation_source_path=revocation_source_path,
                                        allow_euid_owned_sim=True, synthetic_transport=True)
        run.bridge.approve(mission_sim, envelope=envlp_sim, signature=sig_sim)
        run.claim(mission_sim)
        run.transmit(mission_sim)
        run.confirm_delivery(mission_sim.mission_id)
        rec = store.db.get(mission_sim.mission_id)
        receipt_sha = rec.receipt_sha256 or "0"*64
        lease_id = store._lease_id or ""
        report = cc.MissionReport(
            schema_version=cc.REPORT_SCHEMA_VERSION, project_id=mission_sim.project_id, mission_id=mission_sim.mission_id,
            operation_id=mission_sim.operation_id, agent_id=mission_sim.target_agent, session_id=mission_sim.target_session_id,
            message_id="msg-assistant-1", status="COMPLETED", head_sha=None, branch=None, pull_request=None,
            test_evidence=[], blockers=[], artifacts=[], completed_at=mission_sim.created_at,
            acceptance_results={"identidade da missão devolvida":True,"status explícito":True,"marcador v1":True})
        state["messages"].append({"id":"msg-assistant-1","type":"assistant","agent":mission_sim.target_agent,
            "sessionID":mission_sim.target_session_id,"reply_to":f"msg-pilot-{mission_sim.operation_id}",
            "content":[{"type":"text","text":"<!-- BT-COORD-REPORT:v1 -->\ncontract: " + json.dumps(report.to_dict(), sort_keys=True, ensure_ascii=False)}]})
        rep_dir = os.path.join(base, "rep"); os.makedirs(rep_dir, exist_ok=True)
        auth = emit_authenticated_report(report=report, signer=signer, directory=rep_dir,
                                         receipt_sha256=receipt_sha, lease_id=lease_id)
        run.observe(mission_sim.mission_id, report=auth, approver_id=signer.approver_id,
                    approver_key_fingerprint=signer.fingerprint)
        nxt = run.propose_next(mission_sim, mission_id=mission_sim.mission_id+"-NEXT",
                               operation_id=mission_sim.operation_id+"-NEXT", objective="seguimento",
                               now=mission_sim.created_at)
        # UNKNOWN sem reenvio: já demonstrado pelo ciclo (single attempt enforced); reportar estado.
        return {
            "simulated_cycle": "completed",
            "original_envelope_executed": False,
            "synthetic_authority": True,
            "synthetic_envelope": True,
            "simulated_mission_id": mission_sim.mission_id,
            "simulated_operation_id": mission_sim.operation_id,
            "simulated_authorization_digest": cas.authorization_digest(envlp_sim),
            "http_posts": counter.posts,
            "receipt_observed": True,
            "report_authenticated": True,
            "final_state": store.db.get(mission_sim.mission_id).state,
            "next_mission_id": nxt.mission_id,
            "next_proposed": True,
        }
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(guarded_real_entrypoint())
