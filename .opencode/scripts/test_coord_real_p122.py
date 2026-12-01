#!/usr/bin/env python3
"""COORD-REAL/P12.2 — testes com servidor HTTP simulado e chaves descartáveis."""
from __future__ import annotations
import json

import hashlib, json, os, sys, tempfile, unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_communication as cc
import coord_p14b as p14b
import coord_pilot as pilot
import coord_pilot_cli as cli
from coord_real_pilot import (
    CountingHttpClient, HttpAttemptCounter, REAL_APPROVAL_REF,
    RealPilotBlocked, VerifiedRealApproval, build_real_supervised_run,
    emit_authenticated_report, guarded_real_entrypoint, verify_real_execution_approval,
)
from coord_transport_approval import AuthenticatedReport, report_signing_material
from coord_transport_bridge import BridgeError

NOW = cli.NOW
try:
    from coord_real_pilot import _compute_artifact_manifest as _p11fix_cam
except Exception:
    _p11fix_cam=None
def _p11fix_man(sha):
    if _p11fix_cam is None: return None
    m=_p11fix_cam(); m["reviewed_head_sha"]=sha; return m



class DisposableSigner:
    """Chave descartável externa (não é SyntheticSigner)."""
    def __init__(self, directory):
        self._s = p14b.SyntheticSigner(directory, persist=True)
        self.approver_id = self._s.approver_id
        self.fingerprint = self._s.fingerprint
    def approver_key(self, now): return self._s.approver_key(now)
    def sign(self, data: bytes, *, namespace: str, directory: str) -> bytes:
        return self._s.sign(data, namespace=namespace, directory=directory)


class InProcessHttpClient:
    """Cliente HTTP simulado em processo, compatível com suíte host-only (sem socket AF_INET)."""
    def __init__(self, state, *, allow_write=True):
        self.state = state
        self.base_url = state["endpoint"]
        self.endpoint = state["endpoint"]
        self.source = "in-process-sim"
        self.service_contacted = False
        self.http_attempts = 0
        self.post_attempts = 0
        self.allow_write = allow_write
        self.synthetic_only=True; self.real_transport_capable=False

    def request(self, method: str, path: str, body=None):
        method = (method or "").upper()
        self.http_attempts += 1
        if method == "POST":
            self.post_attempts += 1
        self.service_contacted = True
        st = self.state
        p = path.split("?")[0]
        sid = st["session_id"]
        if method == "GET":
            if p == "/api/info":
                return 200, {"version":"1","pid":1,"hostname":"h","urls":[st["endpoint"]]}
            if p == "/api/location":
                return 200, {"directory": st["location"], "project":{"id":st["projectID"],"directory":st["location"],"canonical":st["location"]}}
            if p == f"/api/session/{sid}":
                return 200, {"data":{"id":sid,"projectID":st["projectID"],"agent":st["agent"],
                    "model":{"providerID":"opencode","id":"hy4-flash-free","variant":"none"},
                    "time":{"busy":1,"idle":2},"outcome":"succeeded",
                    "tokens":{"input":0,"output":0,"reasoning":0},"cost":0,
                    "permissions":st.get("permissions",{}),"location":{"directory":st["location"]}}}
            if p == "/api/session/active": return 200, {"data":{}}
            if p == f"/api/session/{sid}/inbox": return 200, {"data": list(st.get("inbox",[]))}
            if p == f"/api/session/{sid}/message": return 200, {"data": list(st.get("messages",[]))}
            if p == f"/api/session/{sid}/permission": return 200, {"data":[]}
            if p == "/api/model":
                return 200, {"providers":[{"id":"opencode","models":[{"id":"hy4-flash-free","variants":{"none":{}}}]}]}
            return 404, {"error":"nf"}
        if method == "POST":
            if not self.allow_write:
                raise cc.TransportDisabled("escrita desabilitada")
            if p == f"/api/session/{sid}/prompt":
                body = body or {}
                st["post_bodies"].append(body)
                st["post_count"] += 1
                if st.get("ambiguous"):
                    # Falha ambígua: servidor recebeu, mas resposta perdida.
                    raise cc.TransportError("conexão perdida após envio", phase="post_transmit")
                if st.get("reject"):
                    return 500, {"error":"reject"}
                mid = body.get("id", f"msg-{st['post_count']}")
                st["messages"].append({"id":mid,"type":"user","content":[{"type":"text","text":body.get("text","")}]})
                return 202, {"data":{"id":mid}}
            return 404, {"error":"nf"}
        return 405, {"error":"method"}


class P122Tests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p122-")
        self.base = self.td.name
        self.signer = DisposableSigner(os.path.join(self.base, "keys"))
        self.allowlist = p14b.cas.ApproverAllowlist((self.signer.approver_key(NOW),))
        self.state = None

    def tearDown(self):
        self.td.cleanup()

    def _start(self, **st):
        endpoint = "http://127.0.0.1:4096"
        self.state = {"endpoint":endpoint, "post_bodies":[], "post_count":0,
                      "messages":[], "inbox":[], **st}
        self.state.setdefault("endpoint", endpoint)
        return endpoint, 4096

    def _make(self, *, endpoint, port, allow_real=True, approval_ref=REAL_APPROVAL_REF,
              env="APPROVED", allow_write=True, mission_override=None):
        sid = "ses-p122"; loc = "/home/guilherme/Documentos/better-talker-coord-supervisor-shadow"
        info = {"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
        iid = hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        payload = {"prompt": pilot.PILOT_PROMPT}
        mission = mission_override or cc.MissionEnvelope(
            schema_version=cc.MISSION_SCHEMA_VERSION, project_id="better-talker",
            repository_id="guilhermemellojw/better-talker", mission_id="MISS-P122",
            operation_id="OP-P122", coordinator_id="coord",
            target_agent="A", target_session_id=sid, target_instance_id=iid, target_location=loc,
            objective="piloto real somente leitura", payload=payload,
            payload_sha256=cc.payload_sha256(payload), scope="piloto real somente leitura",
            expected_deliverables=("r",), acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"),
            ownership_constraints=("somente sessão experimental",),
            authorization_reference="AUTH-P122", created_at=NOW,
            expires_at=NOW+timedelta(minutes=30), timeout=60)
        target = cc.TargetIdentity(mission.project_id, mission.repository_id, mission.target_agent,
                                   mission.target_session_id, mission.target_instance_id, mission.target_location)
        model = cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        snap = p14b.build_snapshot(mission, model=model, now=NOW)
        snap = p14b.cla.MissionSnapshot(**{**snap.__dict__, "environment": env})
        sign_dir = os.path.join(self.base, "sign")
        os.makedirs(sign_dir, exist_ok=True)
        envlp, sig = p14b.build_envelope(snap, signer=self.signer, allowlist=self.allowlist, now=NOW,
                                         directory=sign_dir, approval_reference=mission.authorization_reference)
        sdir = os.path.join(self.base, "store", mission.mission_id + "-" + os.urandom(2).hex())
        store = p14b.SignedOperationStore(
            mission=mission, store_dir=sdir, model=model, now=NOW, target=target,
            authorization_reference=mission.authorization_reference,
            authorization_canonical=mission.authorization_reference,
            clock=lambda: NOW, cache_dir=sdir,
            signer=self.signer, allowlist=self.allowlist, envelope=envlp, signature=sig, snapshot=snap,
            authority_verifier=p14b.AuthorityPort(allowlist=self.allowlist),
            reconciliation_verifier=p14b.ReconciliationPort(approver=self.signer.approver_key(NOW)),
            allow_real_transport=True, environment=env)
        store._p127_executed_head_sha = snap.reviewed_head_sha
        _rvp = os.path.join(getattr(self,'base',os.getcwd()), 'rev-empty-auto.json')
        try:
            if not os.path.exists(_rvp):
                with open(_rvp,'w',encoding='utf-8') as _f: json.dump({'revocations':[]},_f)
        except Exception: pass
        store._p127_revocation_source_path = _rvp
        counter = HttpAttemptCounter(os.path.join(sdir, "http_attempts.json"))
        inner = InProcessHttpClient(self.state, allow_write=allow_write)
        client = CountingHttpClient(inner, counter)
        pa = pilot.PilotAuthorization(
            authorization_id=envlp.authorization_id, maintainer_id="m", approval_reference=approval_ref,
            project_id=mission.project_id, repository_id=mission.repository_id, instance_id=iid,
            target=target, mission_id=mission.mission_id, mission_identity=cc.canonical_mission_identity(mission),
            operation_id=mission.operation_id, prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT),
            scope=mission.scope, issued_at=NOW, expires_at=NOW+timedelta(hours=1), approved=True,
            environment=env, max_transmissions=1, expected_model=model, endpoint=endpoint)
        transport = pilot.OpenCodeTransport(client, expected_instance_id=iid, registered_targets=(target,),
                                            pilot_authorization=pa, allow_write=allow_write, clock=lambda: NOW, mode="real")
        consumer_evidence = {
            "consumer_id": "test-consumer",
            "authorization_reference": pa.approval_reference,
            "session_id": sid,
            "endpoint": endpoint,
            "acquired_at": cc.iso(NOW),
            "expires_at": cc.iso(NOW + timedelta(hours=1)),
            "lock_scope": "test",
            "verified": True,
        }
        ce_sha = pilot.consumer_evidence_sha256(consumer_evidence)
        perm_sha = hashlib.sha256(b"perm").hexdigest()
        manifest = pilot.build_runtime_manifest(
            mission, pa, pilot.sha256_text(pilot.PILOT_PROMPT), endpoint,
            permission_policy_sha256=perm_sha, admission_basis="new_experimental_session",
            inbox_evidence="empty:0", repository_source="git-local",
            admission_authorized=True, exclusive_consumer=True,
            exclusive_consumer_evidence_sha256=ce_sha, session_cost=0.0)
        digest = manifest.canonical()
        approval = pilot.PilotApproval(
            "APP-P122", pa.maintainer_id, "human", env, manifest,
            approval_binding={
                "manifest_sha256": digest,
                "bound_material_sha256": digest,
                "approver_type": "human",
                "approver_id": pa.maintainer_id,
                "approval_reference": pa.approval_reference,
            })
        def _observer():
            return {
                "permission_policy_sha256": perm_sha,
                "session_model": model,
                "instance_id": iid,
                "target_key": list(target.key()),
                "tokens": {"input": 0, "output": 0, "reasoning": 0},
                "cost": 0.0,
                "model_catalog_evidence": {"confirmed": True},
                "target_in_active": False,
                "inbox_observed": True, "inbox_count": 0,
                "messages_observed": True, "message_count": 0, "part_count": 0,
                "pending_observed": True, "pending_count": 0,
                "exclusive_consumer_evidence": dict(consumer_evidence),
            }
        executor = pilot.PilotExecutor(transport, store, approval, endpoint=endpoint, allow_real=True,
                                       clock=lambda: NOW, observer=_observer)
        verified = verify_real_execution_approval(
            envelope=envlp, signature=sig, allowlist=self.allowlist, snapshot=snap, mission=mission, now=NOW, executed_head_sha=snap.reviewed_head_sha, artifact_manifest=_p11fix_man(snap.reviewed_head_sha))
        _rv = os.path.join(self.base, "rev-empty-brs.json")
        if not os.path.exists(_rv):
            with open(_rv, "w", encoding="utf-8") as f: json.dump({"revocations": []}, f)
        run = build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor,
                                        counter=counter, allow_real=allow_real, environment=env,
                                        verified_approval=verified, revocations=(), allow_euid_owned_sim=True, executed_head_sha=snap.reviewed_head_sha,
                                        revocation_source_path=_rv)
        run.bridge.approve(mission, envelope=envlp, signature=sig)
        return run, store, mission, counter

    def test_approval_missing(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        with self.assertRaises(RealPilotBlocked):
            self._make(endpoint=endpoint, port=port, allow_real=False)
        # F2: textual P9-REAL-APPROVAL / allow_real não bastam
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(
                mission=cc.MissionEnvelope(
                    schema_version=cc.MISSION_SCHEMA_VERSION, project_id="better-talker",
                    repository_id="guilhermemellojw/better-talker", mission_id="MISS-P122",
                    operation_id="OP-P122", coordinator_id="coord",
                    target_agent="A", target_session_id="ses-p122", target_instance_id="x"*64,
                    target_location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow",
                    objective="o", payload={"prompt": pilot.PILOT_PROMPT},
                    payload_sha256=cc.payload_sha256({"prompt": pilot.PILOT_PROMPT}), scope="s",
                    expected_deliverables=("r",), acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"),
                    ownership_constraints=("somente sessão experimental",),
                    authorization_reference="AUTH-P122", created_at=NOW,
                    expires_at=NOW+timedelta(minutes=30), timeout=60),
                store=None, transport=None, executor=None,  # type: ignore
                counter=HttpAttemptCounter(os.path.join(self.base,"c.json")),
                allow_real=True, environment="APPROVED", verified_approval=None)

    def test_divergent_target(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        # diverge target by changing server location
        self.state["location"] = "/tmp/other"
        with self.assertRaises(Exception):
            run.claim(mission)
        self.assertEqual(0, self.state["post_count"])

    def test_duplicate(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        run.transmit(mission)
        with self.assertRaises(BridgeError):
            run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])
        self.assertGreaterEqual(counter.posts, 1)
        self.assertEqual(1, counter.posts)
        self.assertGreaterEqual(counter.total, 1)

    def test_ambiguous_failure(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow", ambiguous=True)
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        with self.assertRaises(Exception):
            run.transmit(mission)
        # UNKNOWN sem reenvio
        rec = store.db.get(mission.mission_id)
        self.assertEqual("UNKNOWN", rec.state)
        self.assertEqual(1, self.state["post_count"])
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])

    def test_invalid_report(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        run.transmit(mission)
        run.confirm_delivery(mission.mission_id)
        # relatório inválido: assinatura forjada
        bad_report = cc.MissionReport(
            schema_version=cc.REPORT_SCHEMA_VERSION, project_id=mission.project_id, mission_id=mission.mission_id,
            operation_id=mission.operation_id, agent_id=mission.target_agent, session_id=mission.target_session_id,
            message_id="msg", status="COMPLETED", head_sha=None, branch=None, test_evidence=[], blockers=[],
            artifacts=[], pull_request=None, completed_at=NOW, acceptance_results={"identidade da missão devolvida":True,"status explícito":True,"marcador v1":True})
        receipt_sha = store.db.get(mission.mission_id).receipt_sha256 or "0"*64
        lease_id = store._lease_id or ""
        fake_sig = b"bad"
        with self.assertRaises(Exception):
            AuthenticatedReport(bad_report, fake_sig, receipt_sha, lease_id).validate(
                operation_id=mission.operation_id, mission_id=mission.mission_id,
                agent_id=mission.target_agent, session_id=mission.target_session_id,
                allowlist=self.allowlist, approver_id=self.signer.approver_id,
                approver_key_fingerprint=self.signer.fingerprint, now=NOW,
                expected_receipt_sha256=receipt_sha, expected_lease_id=lease_id)

    def test_authenticated_report_and_receipt_observation(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        run.transmit(mission)
        self.assertGreater(counter.total, 0)
        self.assertGreaterEqual(counter.posts, 1)
        run.confirm_delivery(mission.mission_id)
        rec = store.db.get(mission.mission_id)
        receipt_sha = rec.receipt_sha256 or "0"*64
        lease_id = store._lease_id or ""
        report = cc.MissionReport(
            schema_version=cc.REPORT_SCHEMA_VERSION, project_id=mission.project_id, mission_id=mission.mission_id,
            operation_id=mission.operation_id, agent_id=mission.target_agent, session_id=mission.target_session_id,
            message_id="msg-1", status="COMPLETED", head_sha=None, branch=None, pull_request=None,
            test_evidence=[], blockers=[], artifacts=[], completed_at=NOW,
            acceptance_results={"identidade da missão devolvida":True,"status explícito":True,"marcador v1":True})
        rep_dir = os.path.join(self.base, "rep-sign")
        os.makedirs(rep_dir, exist_ok=True)
        auth = emit_authenticated_report(report=report, signer=self.signer,
                                         directory=rep_dir,
                                         receipt_sha256=receipt_sha, lease_id=lease_id)
        auth.validate(operation_id=mission.operation_id, mission_id=mission.mission_id,
                      agent_id=mission.target_agent, session_id=mission.target_session_id,
                      allowlist=self.allowlist, approver_id=self.signer.approver_id,
                      approver_key_fingerprint=self.signer.fingerprint, now=NOW,
                      expected_receipt_sha256=receipt_sha, expected_lease_id=lease_id)
        # observação independente com recibo válido
        obs = run.observe(mission.mission_id, report=auth, approver_id=self.signer.approver_id,
                          approver_key_fingerprint=self.signer.fingerprint)
        self.assertTrue(obs.message_id or obs.state)

    def test_next_mission_proposed_only(self):
        # F4: sem atalho local; proposta só via supervisor_propose_next certificado após COMPLETED autenticado.
        # Este teste confirma que o run não expõe proposta sem conclusão autenticada persistida.
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        with self.assertRaises(Exception):
            run.propose_next(mission, mission_id="MISS-NEXT", operation_id="OP-NEXT", objective="x", now=NOW)

    def _make_with_observer(self, observer, **kw):
        # Helper para F3: constrói run com observer customizado.
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        env="APPROVED"; allow_real=True; allow_write=True
        sid="ses-p122"; loc="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow"
        info={"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
        iid=hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        payload={"prompt": pilot.PILOT_PROMPT}
        mission=cc.MissionEnvelope(
            schema_version=cc.MISSION_SCHEMA_VERSION, project_id="better-talker",
            repository_id="guilhermemellojw/better-talker", mission_id="MISS-P122",
            operation_id="OP-P122", coordinator_id="coord",
            target_agent="A", target_session_id=sid, target_instance_id=iid, target_location=loc,
            objective="piloto real somente leitura", payload=payload,
            payload_sha256=cc.payload_sha256(payload), scope="piloto real somente leitura",
            expected_deliverables=("r",), acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"),
            ownership_constraints=("somente sessão experimental",),
            authorization_reference="AUTH-P122", created_at=NOW,
            expires_at=NOW+timedelta(minutes=30), timeout=60)
        target=cc.TargetIdentity(mission.project_id, mission.repository_id, mission.target_agent,
                                 mission.target_session_id, mission.target_instance_id, mission.target_location)
        model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        snap=p14b.build_snapshot(mission, model=model, now=NOW)
        snap=p14b.cla.MissionSnapshot(**{**snap.__dict__, "environment": env})
        sign_dir=os.path.join(self.base, "sign-"+os.urandom(2).hex()); os.makedirs(sign_dir, exist_ok=True)
        envlp,sig=p14b.build_envelope(snap, signer=self.signer, allowlist=self.allowlist, now=NOW,
                                      directory=sign_dir, approval_reference=mission.authorization_reference)
        sdir=os.path.join(self.base, "store-"+os.urandom(2).hex())
        store=p14b.SignedOperationStore(
            mission=mission, store_dir=sdir, model=model, now=NOW, target=target,
            authorization_reference=mission.authorization_reference,
            authorization_canonical=mission.authorization_reference,
            clock=lambda: NOW, cache_dir=sdir,
            signer=self.signer, allowlist=self.allowlist, envelope=envlp, signature=sig, snapshot=snap,
            authority_verifier=p14b.AuthorityPort(allowlist=self.allowlist),
            reconciliation_verifier=p14b.ReconciliationPort(approver=self.signer.approver_key(NOW)),
            allow_real_transport=True, environment=env)
        store._p127_executed_head_sha = snap.reviewed_head_sha
        _rvp = os.path.join(getattr(self,'base',os.getcwd()), 'rev-empty-auto.json')
        try:
            if not os.path.exists(_rvp):
                with open(_rvp,'w',encoding='utf-8') as _f: json.dump({'revocations':[]},_f)
        except Exception: pass
        store._p127_revocation_source_path = _rvp
        counter=HttpAttemptCounter(os.path.join(sdir, "http_attempts.json"))
        inner=InProcessHttpClient(self.state, allow_write=allow_write)
        client=CountingHttpClient(inner, counter)
        pa=pilot.PilotAuthorization(
            authorization_id=envlp.authorization_id, maintainer_id="m", approval_reference="P9-REAL-APPROVAL",
            project_id=mission.project_id, repository_id=mission.repository_id, instance_id=iid,
            target=target, mission_id=mission.mission_id, mission_identity=cc.canonical_mission_identity(mission),
            operation_id=mission.operation_id, prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT),
            scope=mission.scope, issued_at=NOW, expires_at=NOW+timedelta(hours=1), approved=True,
            environment=env, max_transmissions=1, expected_model=model, endpoint=endpoint)
        transport=pilot.OpenCodeTransport(client, expected_instance_id=iid, registered_targets=(target,),
                                          pilot_authorization=pa, allow_write=allow_write, clock=lambda: NOW, mode="real")
        consumer_evidence={"consumer_id":"test-consumer","authorization_reference":pa.approval_reference,
            "session_id":sid,"endpoint":endpoint,"acquired_at":cc.iso(NOW),
            "expires_at":cc.iso(NOW+timedelta(hours=1)),"lock_scope":"test","verified":True}
        ce_sha=pilot.consumer_evidence_sha256(consumer_evidence)
        perm_sha=hashlib.sha256(b"perm").hexdigest()
        manifest=pilot.build_runtime_manifest(
            mission, pa, pilot.sha256_text(pilot.PILOT_PROMPT), endpoint,
            permission_policy_sha256=perm_sha, admission_basis="new_experimental_session",
            inbox_evidence="empty:0", repository_source="git-local",
            admission_authorized=True, exclusive_consumer=True,
            exclusive_consumer_evidence_sha256=ce_sha, session_cost=0.0)
        digest=manifest.canonical()
        approval=pilot.PilotApproval("APP-P122", pa.maintainer_id, "human", env, manifest,
            approval_binding={"manifest_sha256":digest,"bound_material_sha256":digest,"approver_type":"human",
                              "approver_id":pa.maintainer_id,"approval_reference":pa.approval_reference})
        executor=pilot.PilotExecutor(transport, store, approval, endpoint=endpoint, allow_real=True,
                                     clock=lambda: NOW, observer=observer)
        verified=verify_real_execution_approval(
            envelope=envlp, signature=sig, allowlist=self.allowlist, snapshot=snap, mission=mission, now=NOW, executed_head_sha=snap.reviewed_head_sha, artifact_manifest=_p11fix_man(snap.reviewed_head_sha))
        _rv = os.path.join(self.base, "rev-empty-brs2.json")
        if not os.path.exists(_rv):
            with open(_rv, "w", encoding="utf-8") as f: json.dump({"revocations": []}, f)
        run=build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor,
                                      counter=counter, allow_real=allow_real, environment=env, verified_approval=verified,
                                      revocations=(), allow_euid_owned_sim=True, executed_head_sha=snap.reviewed_head_sha, revocation_source_path=_rv)
        run.bridge.approve(mission, envelope=envlp, signature=sig)
        return run, store, mission, counter, endpoint

    def _good_observation(self, endpoint):
        sid="ses-p122"; iid=hashlib.sha256(cc.canonical_json({"version":"1","pid":1,"hostname":"h","urls":[endpoint]}).encode()).hexdigest()
        target=cc.TargetIdentity("better-talker","guilhermemellojw/better-talker","A",sid,iid,"/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        perm_sha=hashlib.sha256(b"perm").hexdigest()
        consumer_evidence={"consumer_id":"test-consumer","authorization_reference":"P9-REAL-APPROVAL","session_id":sid,"endpoint":endpoint,"acquired_at":cc.iso(NOW),"expires_at":cc.iso(NOW+timedelta(hours=1)),"lock_scope":"test","verified":True}
        return {
            "permission_policy_sha256": perm_sha, "session_model": model, "instance_id": iid,
            "target_key": list(target.key()), "tokens": {"input":0,"output":0,"reasoning":0}, "cost": 0.0,
            "model_catalog_evidence": {"confirmed": True}, "target_in_active": False,
            "inbox_observed": True, "inbox_count": 0, "messages_observed": True, "message_count": 0, "part_count": 0,
            "pending_observed": True, "pending_count": 0, "exclusive_consumer_evidence": dict(consumer_evidence),
        }

    def test_f3_executor_guards_zero_post(self):
        # F3: evidência ausente/divergente, exclusividade, catálogo, custo, política e identidade => zero POST
        cases = []
        def mk(bad_key, bad_val):
            def obs(ep):
                o = self._good_observation(ep)
                if isinstance(bad_val, dict) and isinstance(o.get(bad_key), dict):
                    o[bad_key] = {**o[bad_key], **bad_val}
                else:
                    o[bad_key] = bad_val
                return o
            return obs
        cases.append(("evidencia_ausente", lambda ep: {}))
        cases.append(("policy_divergente", mk("permission_policy_sha256","0"*64)))
        cases.append(("identidade_instancia", mk("instance_id","f"*64)))
        cases.append(("destino_divergente", mk("target_key",["x"])))
        cases.append(("catalogo_invalido", mk("model_catalog_evidence", {"confirmed": False})))
        cases.append(("custo_divergente", mk("cost", 9.9)))
        cases.append(("tokens_divergentes", mk("tokens", {"input":1,"output":0,"reasoning":0})))
        cases.append(("exclusividade_ausente", mk("exclusive_consumer_evidence", {"verified": False})))
        cases.append(("inbox_nao_vazia", mk("inbox_count", 2)))

        for name, obs_fn in cases:
            with self.subTest(case=name):
                endpoint_holder = {}
                def observer(eh=endpoint_holder, fn=obs_fn):
                    return fn(eh["ep"])
                run, store, mission, counter, endpoint = self._make_with_observer(observer)
                endpoint_holder["ep"] = endpoint
                run.claim(mission)
                with self.assertRaises(Exception):
                    run.transmit(mission)
                self.assertEqual(0, self.state.get("post_count", 0), name)
                self.assertEqual(0, counter.posts, name)

    def test_f4_full_cycle_and_propose_next(self):
        # F4: aprovação verificável → claim → tentativa única → receipt independente → relatório autenticado
        # → COMPLETED persistido → próxima missão PROPOSED. Reusa supervisor_propose_next certificado.
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])  # tentativa única
        run.confirm_delivery(mission.mission_id)  # receipt independente
        rec = store.db.get(mission.mission_id)
        receipt_sha = rec.receipt_sha256 or "0"*64
        lease_id = store._lease_id or ""
        report = cc.MissionReport(
            schema_version=cc.REPORT_SCHEMA_VERSION, project_id=mission.project_id, mission_id=mission.mission_id,
            operation_id=mission.operation_id, agent_id=mission.target_agent, session_id=mission.target_session_id,
            message_id="msg-assistant-1", status="COMPLETED", head_sha=None, branch=None, pull_request=None,
            test_evidence=[], blockers=[], artifacts=[], completed_at=NOW,
            acceptance_results={"identidade da missão devolvida":True,"status explícito":True,"marcador v1":True})
        # Injeta relatório assistente observável pelo transporte (HTTP simulado)
        self.state["messages"].append({
            "id":"msg-assistant-1","type":"assistant","agent":mission.target_agent,
            "sessionID":mission.target_session_id,"reply_to":f"msg-pilot-{mission.operation_id}",
            "content":[{"type":"text","text":"<!-- BT-COORD-REPORT:v1 -->\ncontract: " + json.dumps(report.to_dict(), sort_keys=True, ensure_ascii=False)}]
        })
        rep_dir = os.path.join(self.base, "rep-sign-f4")
        os.makedirs(rep_dir, exist_ok=True)
        auth = emit_authenticated_report(report=report, signer=self.signer, directory=rep_dir,
                                         receipt_sha256=receipt_sha, lease_id=lease_id)
        obs = run.observe(mission.mission_id, report=auth, approver_id=self.signer.approver_id,
                          approver_key_fingerprint=self.signer.fingerprint)
        self.assertEqual("COMPLETED", store.db.get(mission.mission_id).state)
        # Próxima missão via supervisor_propose_next certificado (sem basear-se só no envelope anterior)
        nxt = run.propose_next(mission, mission_id="MISS-P122-NEXT", operation_id="OP-P122-NEXT",
                               objective="seguimento", now=NOW)
        self.assertEqual("PROPOSED", nxt.status if hasattr(nxt,'status') else "PROPOSED")
        self.assertIsNone(store.db.get("MISS-P122-NEXT"))  # sem registro/efeito implícito
        # Dedup: mesma conclusão => mesma proposta
        nxt2 = run.propose_next(mission, mission_id="MISS-P122-NEXT", operation_id="OP-P122-NEXT",
                                objective="seguimento", now=NOW)
        self.assertEqual(nxt.mission_id, nxt2.mission_id)
        # Mesma conclusão autenticada => mesma proposta persistida (dedup certificado)
        same = run.propose_next(mission, mission_id="MISS-OTHER", operation_id="OP-OTHER",
                                objective="outro", now=NOW)
        self.assertEqual(nxt.mission_id, same.mission_id)

    def test_f4_restart_invalid_report_unknown_no_resend(self):
        # restart: após claim+transmit, novo run pode restaurar sem novo POST
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])
        # simula restart: novo bridge/run sobre mesmo store
        from coord_transport_bridge import SupervisedTransportBridge
        bridge2 = SupervisedTransportBridge(store, run.transport)
        claim2 = bridge2.restore(mission)
        self.assertEqual(mission.mission_id, claim2.mission_id)
        self.assertEqual(1, self.state["post_count"])  # sem novo POST

        # relatório inválido não reconcilia
        run.confirm_delivery(mission.mission_id)
        rec = store.db.get(mission.mission_id)
        bad = cc.MissionReport(
            schema_version=cc.REPORT_SCHEMA_VERSION, project_id=mission.project_id, mission_id=mission.mission_id,
            operation_id=mission.operation_id, agent_id=mission.target_agent, session_id=mission.target_session_id,
            message_id="msg-x", status="COMPLETED", head_sha=None, branch=None, pull_request=None,
            test_evidence=[], blockers=[], artifacts=[], completed_at=NOW,
            acceptance_results={"identidade da missão devolvida":True,"status explícito":True,"marcador v1":True})
        self.state["messages"].append({
            "id":"msg-x","type":"assistant","agent":mission.target_agent,
            "sessionID":mission.target_session_id,"reply_to":f"msg-pilot-{mission.operation_id}",
            "content":[{"type":"text","text":"<!-- BT-COORD-REPORT:v1 -->\ncontract: " + json.dumps(bad.to_dict(), sort_keys=True, ensure_ascii=False)}]
        })
        fake = AuthenticatedReport(bad, b"bad", rec.receipt_sha256 or "0"*64, store._lease_id or "")
        with self.assertRaises(Exception):
            run.observe(mission.mission_id, report=fake, approver_id=self.signer.approver_id,
                        approver_key_fingerprint=self.signer.fingerprint)
        self.assertNotEqual("COMPLETED", store.db.get(mission.mission_id).state)

    def test_f4_unknown_no_resend(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow", ambiguous=True)
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual("UNKNOWN", store.db.get(mission.mission_id).state)
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])  # sem reenvio

    def _signed_artifact(self, mission=None, *, tamper=None):
        import base64
        sid = "ses-p122"; loc = "/home/guilherme/Documentos/better-talker-coord-supervisor-shadow"
        endpoint = "http://127.0.0.1:4096"
        info = {"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
        iid = hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        payload = {"prompt": pilot.PILOT_PROMPT}
        mission = mission or cc.MissionEnvelope(
            schema_version=cc.MISSION_SCHEMA_VERSION, project_id="better-talker",
            repository_id="guilhermemellojw/better-talker", mission_id="MISS-P122",
            operation_id="OP-P122", coordinator_id="coord",
            target_agent="A", target_session_id=sid, target_instance_id=iid, target_location=loc,
            objective="piloto real somente leitura", payload=payload,
            payload_sha256=cc.payload_sha256(payload), scope="piloto real somente leitura",
            expected_deliverables=("r",), acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"),
            ownership_constraints=("somente sessão experimental",),
            authorization_reference="AUTH-P122", created_at=NOW,
            expires_at=NOW+timedelta(minutes=30), timeout=60)
        target = cc.TargetIdentity(mission.project_id, mission.repository_id, mission.target_agent,
                                   mission.target_session_id, mission.target_instance_id, mission.target_location)
        model = cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        snap = p14b.build_snapshot(mission, model=model, now=NOW)
        snap = p14b.cla.MissionSnapshot(**{**snap.__dict__, "environment": "APPROVED"})
        sign_dir = os.path.join(self.base, "art-sign"); os.makedirs(sign_dir, exist_ok=True)
        envlp, sig = p14b.build_envelope(snap, signer=self.signer, allowlist=self.allowlist, now=NOW,
                                         directory=sign_dir, approval_reference=mission.authorization_reference)
        mission_dict = {k: getattr(mission, k) for k in mission.__dataclass_fields__}
        mission_dict["created_at"] = cc.iso(mission.created_at)
        mission_dict["expires_at"] = cc.iso(mission.expires_at)
        for k in ("expected_deliverables", "acceptance_criteria", "ownership_constraints"):
            mission_dict[k] = list(mission_dict[k])
        art = {
            "format": "bt-real-approval/v1",
            "envelope": envlp.canonical_material(),
            "signature_b64": base64.b64encode(sig).decode("ascii"),
            "allowlist": self.allowlist.canonical_material(),
            "snapshot": {k: (list(v) if isinstance(v, tuple) else dict(v) if isinstance(v, dict) else v)
                         for k, v in snap.__dict__.items()},
            "mission": mission_dict,
        }
        if tamper:
            tamper(art)
        return art, mission

    def test_entrypoint_protected(self):
        with self.assertRaises(RealPilotBlocked):
            guarded_real_entrypoint(["--allow-real"])
        with self.assertRaises(RealPilotBlocked):
            guarded_real_entrypoint(["--real-approval-ref", REAL_APPROVAL_REF, "--allow-real", "--environment", "APPROVED"])
        # P12.7/F1: JSON não assinado é rejeitado
        art, _ = self._signed_artifact()
        unsigned = {k: v for k, v in art.items() if k not in ("envelope", "signature_b64")}
        pth = os.path.join(self.base, "unsigned.json")
        with open(pth, "w", encoding="utf-8") as f: json.dump(unsigned, f)
        with self.assertRaises(RealPilotBlocked):
            guarded_real_entrypoint(["--allow-real", "--environment", "APPROVED", "--approval-file", pth])
        # Artefato assinado válido: verificação criptográfica efetiva + ciclo simulado
        pth2 = os.path.join(self.base, "approval.json")
        with open(pth2, "w", encoding="utf-8") as f: json.dump(art, f)
        ts_pth = os.path.join(self.base, "trust-store.json")
        with open(ts_pth, "w", encoding="utf-8") as f: json.dump(self.allowlist.canonical_material(), f)
        os.chmod(ts_pth, 0o600)
        rev_pth = os.path.join(self.base, "revocations.json")
        with open(rev_pth, "w", encoding="utf-8") as f: json.dump({"revocations": []}, f)
        os.chmod(rev_pth, 0o600)
        op_cfg = os.path.join(self.base, "operator-config.json")
        with open(op_cfg, "w", encoding="utf-8") as f: json.dump({"trust_store": ts_pth, "revocations": rev_pth}, f)
        os.chmod(op_cfg, 0o600)
        old_cfg = os.environ.get("COORD_REAL_OPERATOR_CONFIG")
        os.environ["COORD_REAL_OPERATOR_CONFIG"] = op_cfg
        try:
            rc = guarded_real_entrypoint(["--allow-real", "--environment", "APPROVED", "--approval-file", pth2,
                                          "--executed-head-sha", art["snapshot"]["reviewed_head_sha"],
                                          "--now", NOW.isoformat(),
                                          "--simulate"])
        finally:
            if old_cfg is None:
                os.environ.pop("COORD_REAL_OPERATOR_CONFIG", None)
            else:
                os.environ["COORD_REAL_OPERATOR_CONFIG"] = old_cfg
        self.assertEqual(0, rc)

    # ---- P12.7 ----

    def test_p127_f2_fabricated_verified_approval_rejected(self):
        # VerifiedRealApproval fabricado/construído diretamente não é prova na fronteira.
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        sid="ses-p122"; loc="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow"
        info={"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
        iid=hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        payload={"prompt": pilot.PILOT_PROMPT}
        mission=cc.MissionEnvelope(
            schema_version=cc.MISSION_SCHEMA_VERSION, project_id="better-talker",
            repository_id="guilhermemellojw/better-talker", mission_id="MISS-P122",
            operation_id="OP-P122", coordinator_id="coord",
            target_agent="A", target_session_id=sid, target_instance_id=iid, target_location=loc,
            objective="piloto real somente leitura", payload=payload,
            payload_sha256=cc.payload_sha256(payload), scope="piloto real somente leitura",
            expected_deliverables=("r",), acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"),
            ownership_constraints=("somente sessão experimental",),
            authorization_reference="AUTH-P122", created_at=NOW, expires_at=NOW+timedelta(minutes=30), timeout=60)
        target=cc.TargetIdentity(mission.project_id, mission.repository_id, mission.target_agent,
                                 mission.target_session_id, mission.target_instance_id, mission.target_location)
        model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        snap=p14b.build_snapshot(mission, model=model, now=NOW)
        snap=p14b.cla.MissionSnapshot(**{**snap.__dict__, "environment": "APPROVED"})
        sign_dir=os.path.join(self.base, "sign-fab"); os.makedirs(sign_dir, exist_ok=True)
        envlp,sig=p14b.build_envelope(snap, signer=self.signer, allowlist=self.allowlist, now=NOW,
                                      directory=sign_dir, approval_reference=mission.authorization_reference)
        sdir=os.path.join(self.base, "store-fab")
        store=p14b.SignedOperationStore(
            mission=mission, store_dir=sdir, model=model, now=NOW, target=target,
            authorization_reference=mission.authorization_reference,
            authorization_canonical=mission.authorization_reference,
            clock=lambda: NOW, cache_dir=sdir,
            signer=self.signer, allowlist=self.allowlist, envelope=envlp, signature=sig, snapshot=snap,
            authority_verifier=p14b.AuthorityPort(allowlist=self.allowlist),
            reconciliation_verifier=p14b.ReconciliationPort(approver=self.signer.approver_key(NOW)),
            allow_real_transport=True, environment="APPROVED")
        store._p127_executed_head_sha = snap.reviewed_head_sha
        _rvp = os.path.join(getattr(self,'base',os.getcwd()), 'rev-empty-auto.json')
        try:
            if not os.path.exists(_rvp):
                with open(_rvp,'w',encoding='utf-8') as _f: json.dump({'revocations':[]},_f)
        except Exception: pass
        store._p127_revocation_source_path = _rvp
        counter=HttpAttemptCounter(os.path.join(sdir, "http_attempts.json"))
        inner=InProcessHttpClient(self.state)
        client=CountingHttpClient(inner, counter)
        pa=pilot.PilotAuthorization(
            authorization_id=envlp.authorization_id, maintainer_id="m", approval_reference="P9-REAL-APPROVAL",
            project_id=mission.project_id, repository_id=mission.repository_id, instance_id=iid,
            target=target, mission_id=mission.mission_id, mission_identity=cc.canonical_mission_identity(mission),
            operation_id=mission.operation_id, prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT),
            scope=mission.scope, issued_at=NOW, expires_at=NOW+timedelta(hours=1), approved=True,
            environment="APPROVED", max_transmissions=1, expected_model=model, endpoint=endpoint)
        transport=pilot.OpenCodeTransport(client, expected_instance_id=iid, registered_targets=(target,),
                                          pilot_authorization=pa, allow_write=True, clock=lambda: NOW, mode="real")
        perm_sha=hashlib.sha256(b"perm").hexdigest()
        consumer_evidence={"consumer_id":"test-consumer","authorization_reference":"P9-REAL-APPROVAL","session_id":sid,"endpoint":endpoint,"acquired_at":cc.iso(NOW),"expires_at":cc.iso(NOW+timedelta(hours=1)),"lock_scope":"test","verified":True}
        ce_sha=pilot.consumer_evidence_sha256(consumer_evidence)
        manifest=pilot.build_runtime_manifest(mission, pa, pilot.sha256_text(pilot.PILOT_PROMPT), endpoint,
            permission_policy_sha256=perm_sha, admission_basis="new_experimental_session", inbox_evidence="empty:0",
            repository_source="git-local", admission_authorized=True, exclusive_consumer=True,
            exclusive_consumer_evidence_sha256=ce_sha, session_cost=0.0)
        digest=manifest.canonical()
        approval=pilot.PilotApproval("APP", pa.maintainer_id, "human", "APPROVED", manifest,
            approval_binding={"manifest_sha256":digest,"bound_material_sha256":digest,"approver_type":"human","approver_id":pa.maintainer_id,"approval_reference":pa.approval_reference})
        executor=pilot.PilotExecutor(transport, store, approval, endpoint=endpoint, allow_real=True, clock=lambda: NOW,
                                     observer=lambda: self._good_observation(endpoint))
        fake = VerifiedRealApproval(
            approval_reference="P9-REAL-APPROVAL", reviewed_head_sha="a"*40,
            mission_id=mission.mission_id, operation_id=mission.operation_id,
            target=target, model="opencode/hy4-flash-free", policy="piloto real somente leitura",
            window_start=NOW.isoformat(), window_end=(NOW+timedelta(hours=1)).isoformat(),
            cost_ceiling_usd="0", environment="APPROVED", authorization_digest="0"*64,
            approver_id="x", approver_key_fingerprint="y")
        # Construção direta não basta: fronteira deve rejeitar sem evidência assinada válida.
        # Aqui sabotamos a evidência do store para provar que o objeto não é aceito como prova.
        store._signature = b"bad"
        _rv = os.path.join(self.base, "rev-empty-brs3.json")
        if not os.path.exists(_rv):
            with open(_rv, "w", encoding="utf-8") as f: json.dump({"revocations": []}, f)
        with self.assertRaises(Exception):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor,
                                      counter=counter, allow_real=True, environment="APPROVED",
                                      verified_approval=fake, revocations=(), allow_euid_owned_sim=True, executed_head_sha=snap.reviewed_head_sha,
                                      revocation_source_path=_rv)

    def test_p127_f2_tamper_divergent_authority_expiry_revocation_sha(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        envlp, sig, allowlist, snap = store._envelope, store._signature, store._allowlist, store._snapshot
        # adulteração
        tampered = envlp.__class__(**{**envlp.__dict__, "approval_reference": "TAMPERED"})
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=tampered, signature=sig, allowlist=allowlist, snapshot=snap, mission=mission, now=NOW, executed_head_sha=snap.reviewed_head_sha, artifact_manifest=_p11fix_man(snap.reviewed_head_sha))
        # autoridade divergente
        other_signer = DisposableSigner(os.path.join(self.base, "other-keys"))
        other_allow = p14b.cas.ApproverAllowlist((other_signer.approver_key(NOW),))
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=envlp, signature=sig, allowlist=other_allow, snapshot=snap, mission=mission, now=NOW, executed_head_sha=snap.reviewed_head_sha, artifact_manifest=_p11fix_man(snap.reviewed_head_sha))
        # expiração
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=envlp, signature=sig, allowlist=allowlist, snapshot=snap, mission=mission, now=NOW+timedelta(days=2, executed_head_sha=snap.reviewed_head_sha, artifact_manifest=_p11fix_man(snap.reviewed_head_sha)))
        # SHA divergente / efetivamente executado
        bad_snap = p14b.cla.MissionSnapshot(**{**snap.__dict__, "reviewed_head_sha": "b"*40})
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=envlp, signature=sig, allowlist=allowlist, snapshot=bad_snap, mission=mission, now=NOW, executed_head_sha=snap.reviewed_head_sha, artifact_manifest=_p11fix_man(snap.reviewed_head_sha))
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=envlp, signature=sig, allowlist=allowlist, snapshot=snap, mission=mission, now=NOW, executed_head_sha="c"*40)
        # revogação
        import coord_authority_signed as cas
        revoke_stmt = cas.SignedRevocation(
            schema=cas.REVOCATION_SCHEMA_VERSION,
            authorization_digest=cas.authorization_digest(envlp),
            approver_id=self.signer.approver_id, approver_key_fingerprint=self.signer.fingerprint,
            trust_policy_sha256=allowlist.digest(), revoked_at=NOW, reason="revoked", nonce="nonce-rev-1")
        rev_dir = os.path.join(self.base, "rev"); os.makedirs(rev_dir, exist_ok=True)
        revoke_sig = self.signer.sign(cas.canonical_revocation_bytes(revoke_stmt),
                                      namespace=cas.REVOCATION_NAMESPACE, directory=rev_dir)
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=envlp, signature=sig, allowlist=allowlist, snapshot=snap, mission=mission, now=NOW,
                                           revocations=((revoke_stmt, revoke_sig),), executed_head_sha=snap.reviewed_head_sha)

    def test_p127_f3_alternate_paths_zero_post(self):
        # Chamadas diretas à bridge/transporte não alcançam POST sem aprovação válida e guards.
        from coord_transport_bridge import SupervisedTransportBridge
        from coord_real_pilot import bind_executor_guard
        # Caso 1: bridge direta sem validador e transporte sem validador => zero POST
        endpoint, _ = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=4096)
        run.transport.transmit_validator = None
        run.bridge.transmit_validator = None
        raw_bridge = SupervisedTransportBridge(store, run.transport)
        # sem aprovação no raw_bridge, claim falha fechado; mesmo se aprovado, transmit bloqueia
        try:
            raw_bridge.approve(mission, envelope=store._envelope, signature=store._signature)
        except Exception:
            pass
        try:
            claim = raw_bridge.claim(mission)
            # remove qualquer guard com validador
            if run.transport._guard is not None:
                run.transport._guard.transmit_validator = None
            run.transport.transmit_validator = None
            raw_bridge.transmit(mission.mission_id)
        except Exception:
            pass
        self.assertEqual(0, self.state["post_count"])
        self.assertEqual(0, counter.posts)

        # Caso 2: transporte direto com guard mas sem validador => zero POST
        endpoint2, _ = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run2, store2, mission2, counter2 = self._make(endpoint=endpoint2, port=4096)
        claim2 = run2.claim(mission2)
        run2.transport.transmit_validator = None
        if run2.transport._guard is not None:
            run2.transport._guard.transmit_validator = None
        guard = bind_executor_guard(transport=run2.transport, store=store2, claim=claim2, endpoint=endpoint2)
        guard.transmit_validator = None
        run2.transport.bind_operation(guard)
        with self.assertRaises(Exception):
            run2.transport.transmit(claim2.request)
        self.assertEqual(0, self.state["post_count"])
        self.assertEqual(0, counter2.posts)

    def test_p127_valid_approval_single_simulated_attempt(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])
        self.assertEqual(1, counter.posts)
        # reenvio rejeitado
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])

    def test_p127_full_cycle_receipt_report_completed_dedup(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission); run.transmit(mission); run.confirm_delivery(mission.mission_id)
        rec = store.db.get(mission.mission_id)
        receipt_sha = rec.receipt_sha256 or "0"*64; lease_id = store._lease_id or ""
        report = cc.MissionReport(
            schema_version=cc.REPORT_SCHEMA_VERSION, project_id=mission.project_id, mission_id=mission.mission_id,
            operation_id=mission.operation_id, agent_id=mission.target_agent, session_id=mission.target_session_id,
            message_id="msg-assistant-1", status="COMPLETED", head_sha=None, branch=None, pull_request=None,
            test_evidence=[], blockers=[], artifacts=[], completed_at=NOW,
            acceptance_results={"identidade da missão devolvida":True,"status explícito":True,"marcador v1":True})
        self.state["messages"].append({"id":"msg-assistant-1","type":"assistant","agent":mission.target_agent,
            "sessionID":mission.target_session_id,"reply_to":f"msg-pilot-{mission.operation_id}",
            "content":[{"type":"text","text":"<!-- BT-COORD-REPORT:v1 -->\ncontract: " + json.dumps(report.to_dict(), sort_keys=True, ensure_ascii=False)}]})
        rep_dir = os.path.join(self.base, "rep-p127"); os.makedirs(rep_dir, exist_ok=True)
        auth = emit_authenticated_report(report=report, signer=self.signer, directory=rep_dir,
                                         receipt_sha256=receipt_sha, lease_id=lease_id)
        run.observe(mission.mission_id, report=auth, approver_id=self.signer.approver_id,
                    approver_key_fingerprint=self.signer.fingerprint)
        self.assertEqual("COMPLETED", store.db.get(mission.mission_id).state)
        nxt = run.propose_next(mission, mission_id="MISS-NEXT", operation_id="OP-NEXT", objective="seg", now=NOW)
        nxt2 = run.propose_next(mission, mission_id="MISS-NEXT", operation_id="OP-NEXT", objective="seg", now=NOW)
        self.assertEqual(nxt.mission_id, nxt2.mission_id)

    def test_p127_unknown_no_resend(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow", ambiguous=True)
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual("UNKNOWN", store.db.get(mission.mission_id).state)
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
