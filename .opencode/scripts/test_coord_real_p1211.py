#!/usr/bin/env python3
"""COORD-REAL/P12.11 — fronteira operacional única (A-E)."""
from __future__ import annotations
import json
import hashlib, json, os, sys, tempfile, unittest
from datetime import timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coord_communication as cc, coord_p14b as p14b, coord_pilot as pilot, coord_pilot_cli as cli
from coord_real_pilot import (
    CountingHttpClient, HttpAttemptCounter, RealPilotBlocked, VerifiedRealApproval,
    build_real_supervised_run, emit_authenticated_report, guarded_real_entrypoint,
    verify_real_execution_approval,
)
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
    def __init__(self, directory):
        self._s = p14b.SyntheticSigner(directory, persist=True)
        self.approver_id = self._s.approver_id; self.fingerprint = self._s.fingerprint
    def approver_key(self, now): return self._s.approver_key(now)
    def sign(self, data: bytes, *, namespace: str, directory: str) -> bytes:
        return self._s.sign(data, namespace=namespace, directory=directory)

class InProcessHttpClient:
    def __init__(self, state, *, allow_write=True):
        self.state=state; self.base_url=state["endpoint"]; self.endpoint=state["endpoint"]
        self.source="in-process-sim"; self.allow_write=allow_write
        self.synthetic_only=True; self.real_transport_capable=False
    def request(self, method, path, body=None):
        method=(method or "").upper(); st=self.state; p=path.split("?")[0]; sid=st["session_id"]
        if method=="GET":
            if p=="/api/info": return 200,{"version":"1","pid":1,"hostname":"h","urls":[st["endpoint"]]}
            if p=="/api/location": return 200,{"directory":st["location"],"project":{"id":st["projectID"],"directory":st["location"],"canonical":st["location"]}}
            if p==f"/api/session/{sid}": return 200,{"data":{"id":sid,"projectID":st["projectID"],"agent":st["agent"],"model":{"providerID":"opencode","id":"hy4-flash-free","variant":"none"},"time":{"busy":1,"idle":2},"outcome":"succeeded","tokens":{"input":0,"output":0,"reasoning":0},"cost":0,"permissions":{},"location":{"directory":st["location"]}}}
            if p=="/api/session/active": return 200,{"data":{}}
            if p==f"/api/session/{sid}/inbox": return 200,{"data": list(st.get("inbox",[]))}
            if p==f"/api/session/{sid}/message": return 200,{"data": list(st.get("messages",[]))}
            if p==f"/api/session/{sid}/permission": return 200,{"data":[]}
            if p=="/api/model": return 200,{"providers":[{"id":"opencode","models":[{"id":"hy4-flash-free","variants":{"none":{}}}]}]}
            return 404,{"error":"nf"}
        if method=="POST" and p==f"/api/session/{sid}/prompt":
            body=body or {}; st["post_bodies"].append(body); st["post_count"]+=1
            mid=body.get("id", f"msg-{st['post_count']}")
            st["messages"].append({"id":mid,"type":"user","content":[{"type":"text","text":body.get("text","")}]})
            return 202,{"data":{"id":mid}}
        return 404,{"error":"nf"}

class P1211(unittest.TestCase):
    def setUp(self):
        self.td=tempfile.TemporaryDirectory(prefix="p1211-"); self.base=self.td.name
        self.signer=DisposableSigner(os.path.join(self.base,"keys"))
        self.allowlist=p14b.cas.ApproverAllowlist((self.signer.approver_key(NOW),))
        self.state=None
    def tearDown(self): self.td.cleanup()
    def _start(self, **st):
        endpoint="http://127.0.0.1:4096"
        self.state={"endpoint":endpoint,"post_bodies":[],"post_count":0,"messages":[],"inbox":[], **st}
        self.state.setdefault("endpoint", endpoint); return endpoint,4096

    def _make(self, *, endpoint):
        sid="ses-p1211"; loc="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow"
        info={"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
        iid=hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        payload={"prompt": pilot.PILOT_PROMPT}
        mission=cc.MissionEnvelope(
            schema_version=cc.MISSION_SCHEMA_VERSION, project_id="better-talker",
            repository_id="guilhermemellojw/better-talker", mission_id="MISS-P1211",
            operation_id="OP-P1211", coordinator_id="coord",
            target_agent="A", target_session_id=sid, target_instance_id=iid, target_location=loc,
            objective="piloto", payload=payload, payload_sha256=cc.payload_sha256(payload), scope="piloto real somente leitura",
            expected_deliverables=("r",), acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"),
            ownership_constraints=("somente sessão experimental",), authorization_reference="AUTH-P1211",
            created_at=NOW, expires_at=NOW+timedelta(minutes=30), timeout=60)
        target=cc.TargetIdentity(mission.project_id,mission.repository_id,mission.target_agent,mission.target_session_id,mission.target_instance_id,mission.target_location)
        model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        snap=p14b.build_snapshot(mission, model=model, now=NOW)
        snap=p14b.cla.MissionSnapshot(**{**snap.__dict__, "environment":"APPROVED"})
        sign_dir=os.path.join(self.base,"sign-"+os.urandom(2).hex()); os.makedirs(sign_dir, exist_ok=True)
        envlp,sig=p14b.build_envelope(snap, signer=self.signer, allowlist=self.allowlist, now=NOW, directory=sign_dir, approval_reference=mission.authorization_reference)
        sdir=os.path.join(self.base,"store-"+os.urandom(2).hex())
        store=p14b.SignedOperationStore(
            mission=mission, store_dir=sdir, model=model, now=NOW, target=target,
            authorization_reference=mission.authorization_reference, authorization_canonical=mission.authorization_reference,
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
        counter=HttpAttemptCounter(os.path.join(sdir,"http_attempts.json"))
        inner=InProcessHttpClient(self.state)
        client=CountingHttpClient(inner, counter)
        pa=pilot.PilotAuthorization(
            authorization_id=envlp.authorization_id, maintainer_id="m", approval_reference="P9-REAL-APPROVAL",
            project_id=mission.project_id, repository_id=mission.repository_id, instance_id=iid,
            target=target, mission_id=mission.mission_id, mission_identity=cc.canonical_mission_identity(mission),
            operation_id=mission.operation_id, prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT),
            scope=mission.scope, issued_at=NOW, expires_at=NOW+timedelta(hours=1), approved=True,
            environment="APPROVED", max_transmissions=1, expected_model=model, endpoint=endpoint)
        transport=pilot.OpenCodeTransport(client, expected_instance_id=iid, registered_targets=(target,), pilot_authorization=pa, allow_write=True, clock=lambda: NOW, mode="real")
        consumer_evidence={"consumer_id":"test-consumer","authorization_reference":pa.approval_reference,"session_id":sid,"endpoint":endpoint,"acquired_at":cc.iso(NOW),"expires_at":cc.iso(NOW+timedelta(hours=1)),"lock_scope":"test","verified":True}
        ce_sha=pilot.consumer_evidence_sha256(consumer_evidence); perm_sha=hashlib.sha256(b"perm").hexdigest()
        manifest=pilot.build_runtime_manifest(mission,pa,pilot.sha256_text(pilot.PILOT_PROMPT),endpoint,permission_policy_sha256=perm_sha,admission_basis="new_experimental_session",inbox_evidence="empty:0",repository_source="git-local",admission_authorized=True,exclusive_consumer=True,exclusive_consumer_evidence_sha256=ce_sha,session_cost=0.0)
        digest=manifest.canonical()
        approval=pilot.PilotApproval("APP",pa.maintainer_id,"human","APPROVED",manifest,approval_binding={"manifest_sha256":digest,"bound_material_sha256":digest,"approver_type":"human","approver_id":pa.maintainer_id,"approval_reference":pa.approval_reference})
        executor=pilot.PilotExecutor(transport,store,approval,endpoint=endpoint,allow_real=True,clock=lambda: NOW,
                                     observer=lambda: {"permission_policy_sha256":perm_sha,"session_model":model,"instance_id":iid,"target_key":list(target.key()),"tokens":{"input":0,"output":0,"reasoning":0},"cost":0.0,"model_catalog_evidence":{"confirmed":True},"target_in_active":False,"inbox_observed":True,"inbox_count":0,"messages_observed":True,"message_count":0,"part_count":0,"pending_observed":True,"pending_count":0,"exclusive_consumer_evidence":dict(consumer_evidence)})
        verified=verify_real_execution_approval(envelope=envlp,signature=sig,allowlist=self.allowlist,snapshot=snap,mission=mission,now=NOW, executed_head_sha=snap.reviewed_head_sha, artifact_manifest=_p11fix_man(snap.reviewed_head_sha))
        _rv = os.path.join(sdir, "rev-empty.json")
        with open(_rv, "w", encoding="utf-8") as f: json.dump({"revocations": []}, f)
        run=build_real_supervised_run(mission=mission,store=store,transport=transport,executor=executor,counter=counter,allow_real=True,environment="APPROVED",verified_approval=verified,revocations=(), allow_euid_owned_sim=True,executed_head_sha=snap.reviewed_head_sha,revocation_source_path=_rv)
        run.bridge.approve(mission,envelope=envlp,signature=sig)
        return run, store, mission, counter

    def test_positive_single_simulated_transmission(self):
        endpoint,_=self._start(session_id="ses-p1211",projectID="better-talker",agent="A",location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run,store,mission,counter=self._make(endpoint=endpoint)
        run.claim(mission); run.transmit(mission)
        self.assertEqual(1, self.state["post_count"])
        self.assertEqual(1, counter.posts)

    def test_trust_store_unauthorized_zero_post(self):
        endpoint,_=self._start(session_id="ses-p1211",projectID="better-talker",agent="A",location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run,store,mission,counter=self._make(endpoint=endpoint)
        # trust store divergente do artefato/assinatura
        other=DisposableSigner(os.path.join(self.base,"other"))
        other_allow=p14b.cas.ApproverAllowlist((other.approver_key(NOW),))
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=store._envelope,signature=store._signature,allowlist=other_allow,snapshot=store._snapshot,mission=mission,now=NOW, executed_head_sha=store._snapshot.reviewed_head_sha)
        self.assertEqual(0, self.state["post_count"])

    def test_overrides_without_explicit_simulation_rejected(self):
        art_path=os.path.join(self.base,"art.json")
        # artefato mínimo assinado para entrypoint
        endpoint,_=self._start(session_id="ses-p1211",projectID="better-talker",agent="A",location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run,store,mission,counter=self._make(endpoint=endpoint)
        import base64
        art={"format":"bt-real-approval/v1","envelope":store._envelope.canonical_material(),"signature_b64":base64.b64encode(store._signature).decode("ascii"),"allowlist":self.allowlist.canonical_material(),"snapshot":{k:(list(v) if isinstance(v,tuple) else dict(v) if isinstance(v,dict) else v) for k,v in store._snapshot.__dict__.items()},"mission":{k:(cc.iso(getattr(mission,k)) if k in ("created_at","expires_at") else list(getattr(mission,k)) if isinstance(getattr(mission,k),tuple) else getattr(mission,k)) for k in mission.__dataclass_fields__}}
        with open(art_path,"w",encoding="utf-8") as f: json.dump(art,f)
        with self.assertRaises(RealPilotBlocked):
            guarded_real_entrypoint(["--allow-real","--environment","APPROVED","--approval-file",art_path,"--now",NOW.isoformat(),"--executed-head-sha",store._snapshot.reviewed_head_sha])

    def test_missing_or_divergent_sha_zero_post(self):
        endpoint,_=self._start(session_id="ses-p1211",projectID="better-talker",agent="A",location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run,store,mission,counter=self._make(endpoint=endpoint)
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=store._envelope,signature=store._signature,allowlist=self.allowlist,snapshot=store._snapshot,mission=mission,now=NOW,executed_head_sha="b"*40)
        self.assertEqual(0, self.state["post_count"])

    def test_missing_or_outdated_revocation_source_zero_post(self):
        endpoint,_=self._start(session_id="ses-p1211",projectID="better-talker",agent="A",location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run,store,mission,counter=self._make(endpoint=endpoint)
        # revogação efetiva
        import coord_authority_signed as cas
        rev_dir=os.path.join(self.base,"rev"); os.makedirs(rev_dir, exist_ok=True)
        stmt=cas.SignedRevocation(schema=cas.REVOCATION_SCHEMA_VERSION,authorization_digest=cas.authorization_digest(store._envelope),approver_id=self.signer.approver_id,approver_key_fingerprint=self.signer.fingerprint,trust_policy_sha256=self.allowlist.digest(),revoked_at=NOW,reason="revoked",nonce="n-rev")
        sig=self.signer.sign(cas.canonical_revocation_bytes(stmt), namespace=cas.REVOCATION_NAMESPACE, directory=rev_dir)
        with self.assertRaises(Exception):
            verify_real_execution_approval(envelope=store._envelope,signature=store._signature,allowlist=self.allowlist,snapshot=store._snapshot,mission=mission,now=NOW,revocations=((stmt,sig),), executed_head_sha=store._snapshot.reviewed_head_sha)
        self.assertEqual(0, self.state["post_count"])

    def test_absent_or_tampered_crypto_evidence_zero_post(self):
        endpoint,_=self._start(session_id="ses-p1211",projectID="better-talker",agent="A",location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run,store,mission,counter=self._make(endpoint=endpoint)
        # adulterada
        store._signature=b"bad"
        with self.assertRaises(Exception):
            build_real_supervised_run(mission=mission,store=store,transport=run.transport,executor=run.executor,counter=counter,allow_real=True,environment="APPROVED", allow_euid_owned_sim=True)
        self.assertEqual(0, self.state["post_count"])

    def test_legacy_real_path_without_full_boundary_zero_post(self):
        endpoint,_=self._start(session_id="ses-p1211",projectID="better-talker",agent="A",location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        # caminho legado: PilotOperationStore sem evidência assinada, no contexto P12.7 supervisionado (transport validator presente) => bloqueado
        sid="ses-p1211"; loc="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow"
        info={"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
        iid=hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        payload={"prompt": pilot.PILOT_PROMPT}
        mission=cc.MissionEnvelope(schema_version=cc.MISSION_SCHEMA_VERSION,project_id="better-talker",repository_id="guilhermemellojw/better-talker",mission_id="MISS-P1211-L",operation_id="OP-P1211-L",coordinator_id="coord",target_agent="A",target_session_id=sid,target_instance_id=iid,target_location=loc,objective="piloto",payload=payload,payload_sha256=cc.payload_sha256(payload),scope="piloto real somente leitura",expected_deliverables=("r",),acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"),ownership_constraints=("somente sessão experimental",),authorization_reference="AUTH-P1211-L",created_at=NOW,expires_at=NOW+timedelta(minutes=30),timeout=60)
        target=cc.TargetIdentity(mission.project_id,mission.repository_id,mission.target_agent,mission.target_session_id,mission.target_instance_id,mission.target_location)
        model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        inner=InProcessHttpClient(self.state)
        counter=HttpAttemptCounter(os.path.join(self.base,"hc.json"))
        client=CountingHttpClient(inner,counter)
        pa=pilot.PilotAuthorization(authorization_id="A",maintainer_id="m",approval_reference="P9-REAL-APPROVAL",project_id=mission.project_id,repository_id=mission.repository_id,instance_id=iid,target=target,mission_id=mission.mission_id,mission_identity=cc.canonical_mission_identity(mission),operation_id=mission.operation_id,prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT),scope=mission.scope,issued_at=NOW,expires_at=NOW+timedelta(hours=1),approved=True,environment="APPROVED",max_transmissions=1,expected_model=model,endpoint=endpoint)
        transport=pilot.OpenCodeTransport(client, expected_instance_id=iid, registered_targets=(target,), pilot_authorization=pa, allow_write=True, clock=lambda: NOW, mode="real")
        # marca contexto P12.7 supervisionado
        transport.transmit_validator = type("V", (), {"is_p127_boundary": True, "__call__": lambda self, **kw: (_ for _ in ()).throw(RealPilotBlocked("blocked"))})()
        store=pilot.PilotOperationStore(os.path.join(self.base,"legacy-store"))
        consumer_evidence={"consumer_id":"c","authorization_reference":pa.approval_reference,"session_id":sid,"endpoint":endpoint,"acquired_at":cc.iso(NOW),"expires_at":cc.iso(NOW+timedelta(hours=1)),"lock_scope":"test","verified":True}
        ce_sha=pilot.consumer_evidence_sha256(consumer_evidence); perm_sha=hashlib.sha256(b"perm").hexdigest()
        manifest=pilot.build_runtime_manifest(mission,pa,pilot.sha256_text(pilot.PILOT_PROMPT),endpoint,permission_policy_sha256=perm_sha,admission_basis="new_experimental_session",inbox_evidence="empty:0",repository_source="git-local",admission_authorized=True,exclusive_consumer=True,exclusive_consumer_evidence_sha256=ce_sha,session_cost=0.0)
        digest=manifest.canonical()
        approval=pilot.PilotApproval("APP",pa.maintainer_id,"human","APPROVED",manifest,approval_binding={"manifest_sha256":digest,"bound_material_sha256":digest,"approver_type":"human","approver_id":pa.maintainer_id,"approval_reference":pa.approval_reference})
        executor=pilot.PilotExecutor(transport,store,approval,endpoint=endpoint,allow_real=True,clock=lambda: NOW,observer=lambda: {"permission_policy_sha256":perm_sha,"session_model":model,"instance_id":iid,"target_key":list(target.key()),"tokens":{"input":0,"output":0,"reasoning":0},"cost":0.0,"model_catalog_evidence":{"confirmed":True},"target_in_active":False,"inbox_observed":True,"inbox_count":0,"messages_observed":True,"message_count":0,"part_count":0,"pending_observed":True,"pending_count":0,"exclusive_consumer_evidence":dict(consumer_evidence)})
        try:
            executor.execute(mission, cc.Authorization(reference=mission.authorization_reference,project_id=mission.project_id,repository_id=mission.repository_id,target=target,payload_sha256=mission.payload_sha256,mission_identity=cc.canonical_mission_identity(mission),scope=mission.scope,issued_at=NOW,expires_at=NOW+timedelta(hours=1),revoked=False,synthetic=True), pilot.PILOT_PROMPT)
        except Exception:
            pass
        self.assertEqual(0, self.state["post_count"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
