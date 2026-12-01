#!/usr/bin/env python3
"""COORD-REAL/P12.22 - M1-M5 integração mínima (SHADOW)."""
from __future__ import annotations
import hashlib, json, os, tempfile, unittest
from datetime import timedelta
from pathlib import Path
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coord_communication as cc, coord_p14b as p14b, coord_pilot as pilot, coord_pilot_cli as cli
from coord_real_pilot import (CountingHttpClient, HttpAttemptCounter, RealPilotBlocked, _RealBoundaryValidator,
    build_real_supervised_run, verify_real_execution_approval, _compute_artifact_manifest)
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
    def __init__(self, state, *, synthetic_only=True):
        self.state=state; self.base_url=state["endpoint"]; self.endpoint=state["endpoint"]
        self.source="in-process-sim"; self.allow_write=True
        self.synthetic_only=synthetic_only; self.real_transport_capable=not synthetic_only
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

def ok_provider(*, digest=None):
    def p(authorization_digest=None, mission_id=None):
        return {"authorization_digest": authorization_digest, "revoked": False, "blocked": False, "quarantined": False, "authorization_current": True, "historical": False, "anchor_state": "OPEN", "anchor_epoch": 1, "service_epoch": 1, "checked_at": NOW.isoformat()}
    return p

def good_attestation(manifest, reviewed, signer, base):
    files = manifest.get("files", {})
    msha = hashlib.sha256(cc.canonical_json(files).encode("utf-8")).hexdigest()
    att = {"schema":"bt-coord-manifest-attestation/v1","certified_sha": reviewed, "executed_head_sha": reviewed, "reviewed_head_sha": reviewed, "manifest_sha256": msha, "files": files, "approver_id": signer.approver_id, "approver_key_fingerprint": signer.fingerprint, "trust_policy_sha256": "tpsha", "issued_at": NOW.isoformat(), "expires_at": (NOW+timedelta(minutes=30)).isoformat()}
    import coord_real_pilot as crp, base64
    att_dir=os.path.join(base, "att-"+os.urandom(2).hex()); os.makedirs(att_dir, exist_ok=True)
    sig = signer.sign(crp._attestation_canonical(att), namespace="bt-coord-manifest-attestation-v1", directory=att_dir)
    att["signature"] = base64.b64encode(sig).decode("ascii")
    return att

class P1222(unittest.TestCase):
    def setUp(self):
        self.td=tempfile.TemporaryDirectory(prefix="p1222-"); self.base=self.td.name
        self.signer=DisposableSigner(os.path.join(self.base,"keys"))
        self.allowlist=p14b.cas.ApproverAllowlist((self.signer.approver_key(NOW),))
    def tearDown(self): self.td.cleanup()

    def _make(self, *, synthetic_only=True, allow_sim=True):
        endpoint="http://127.0.0.1:4096"; sid="ses-p1222"; loc="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow"
        state={"endpoint":endpoint,"post_bodies":[],"post_count":0,"messages":[],"inbox":[],"session_id":sid,"projectID":"better-talker","agent":"A","location":loc}
        info={"version":"1","pid":1,"hostname":"h","urls":[endpoint]}
        iid=hashlib.sha256(cc.canonical_json(info).encode()).hexdigest()
        payload={"prompt": pilot.PILOT_PROMPT}
        mission=cc.MissionEnvelope(schema_version=cc.MISSION_SCHEMA_VERSION, project_id="better-talker", repository_id="guilhermemellojw/better-talker", mission_id="MISS-P1222", operation_id="OP-P1222", coordinator_id="coord", target_agent="A", target_session_id=sid, target_instance_id=iid, target_location=loc, objective="piloto", payload=payload, payload_sha256=cc.payload_sha256(payload), scope="piloto real somente leitura", expected_deliverables=("r",), acceptance_criteria=("identidade da missão devolvida","status explícito","marcador v1"), ownership_constraints=("somente sessão experimental",), authorization_reference="AUTH-P1222", created_at=NOW, expires_at=NOW+timedelta(minutes=30), timeout=60)
        target=cc.TargetIdentity(mission.project_id,mission.repository_id,mission.target_agent,mission.target_session_id,mission.target_instance_id,mission.target_location)
        model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation())
        snap=p14b.build_snapshot(mission, model=model, now=NOW)
        snap=p14b.cla.MissionSnapshot(**{**snap.__dict__, "environment":"APPROVED"})
        sign_dir=os.path.join(self.base,"sign-"+os.urandom(2).hex()); os.makedirs(sign_dir, exist_ok=True)
        envlp,sig=p14b.build_envelope(snap, signer=self.signer, allowlist=self.allowlist, now=NOW, directory=sign_dir, approval_reference=mission.authorization_reference)
        sdir=os.path.join(self.base,"store-"+os.urandom(2).hex())
        store=p14b.SignedOperationStore(mission=mission, store_dir=sdir, model=model, now=NOW, target=target, authorization_reference=mission.authorization_reference, authorization_canonical=mission.authorization_reference, clock=lambda: NOW, cache_dir=sdir, signer=self.signer, allowlist=self.allowlist, envelope=envlp, signature=sig, snapshot=snap, authority_verifier=p14b.AuthorityPort(allowlist=self.allowlist), reconciliation_verifier=p14b.ReconciliationPort(approver=self.signer.approver_key(NOW)), allow_real_transport=True, environment="APPROVED")
        counter=HttpAttemptCounter(os.path.join(sdir,"http_attempts.json"))
        inner=InProcessHttpClient(state, synthetic_only=synthetic_only); client=CountingHttpClient(inner, counter)
        pa=pilot.PilotAuthorization(authorization_id=envlp.authorization_id, maintainer_id="m", approval_reference="P9-REAL-APPROVAL", project_id=mission.project_id, repository_id=mission.repository_id, instance_id=iid, target=target, mission_id=mission.mission_id, mission_identity=cc.canonical_mission_identity(mission), operation_id=mission.operation_id, prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT), scope=mission.scope, issued_at=NOW, expires_at=NOW+timedelta(hours=1), approved=True, environment="APPROVED", max_transmissions=1, expected_model=model, endpoint=endpoint)
        transport=pilot.OpenCodeTransport(client, expected_instance_id=iid, registered_targets=(target,), pilot_authorization=pa, allow_write=True, clock=lambda: NOW, mode="real")
        consumer_evidence={"consumer_id":"c","authorization_reference":pa.approval_reference,"session_id":sid,"endpoint":endpoint,"acquired_at":cc.iso(NOW),"expires_at":cc.iso(NOW+timedelta(hours=1)),"lock_scope":"test","verified":True}
        ce_sha=pilot.consumer_evidence_sha256(consumer_evidence); perm_sha=hashlib.sha256(b"perm").hexdigest()
        manifest=pilot.build_runtime_manifest(mission,pa,pilot.sha256_text(pilot.PILOT_PROMPT),endpoint,permission_policy_sha256=perm_sha,admission_basis="new_experimental_session",inbox_evidence="empty:0",repository_source="git-local",admission_authorized=True,exclusive_consumer=True,exclusive_consumer_evidence_sha256=ce_sha,session_cost=0.0)
        digest=manifest.canonical()
        approval=pilot.PilotApproval("APP",pa.maintainer_id,"human","APPROVED",manifest,approval_binding={"manifest_sha256":digest,"bound_material_sha256":digest,"approver_type":"human","approver_id":pa.maintainer_id,"approval_reference":pa.approval_reference})
        executor=pilot.PilotExecutor(transport,store,approval,endpoint=endpoint,allow_real=True,clock=lambda: NOW,
                                     observer=lambda: {"permission_policy_sha256":perm_sha,"session_model":model,"instance_id":iid,"target_key":list(target.key()),"tokens":{"input":0,"output":0,"reasoning":0},"cost":0.0,"model_catalog_evidence":{"confirmed":True},"target_in_active":False,"inbox_observed":True,"inbox_count":0,"messages_observed":True,"message_count":0,"part_count":0,"pending_observed":True,"pending_count":0,"exclusive_consumer_evidence":dict(consumer_evidence)})
        rev_path=os.path.join(sdir,"rev.json")
        with open(rev_path,"w",encoding="utf-8") as f: json.dump({"revocations":[]},f)
        return state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path

    # M1 - real-capaz sem provider => fail-closed
    def test_m1_real_capable_requires_trust_provider(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=False)
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocations=(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=_compute_artifact_manifest(), certified_manifest_attestation=good_attestation(_compute_artifact_manifest(), snap.reviewed_head_sha, self.signer, self.base), synthetic_transport=False, allow_euid_owned_sim=False)
        self.assertEqual(0, state["post_count"])

    # M1 - provider indisponível/divergente/quarentena => fail-closed
    def test_m1_provider_unavailable_or_stale_blocks(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=True)
        manifest=_compute_artifact_manifest(); att=good_attestation(manifest, snap.reviewed_head_sha, self.signer, self.base)
        def bad_provider(**kw): return {"revoked": None, "blocked": True, "quarantined": True, "anchor_state": "OPEN", "anchor_epoch": 1, "service_epoch": 1, "checked_at": NOW.isoformat(),}
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=bad_provider, executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=manifest, certified_manifest_attestation=att, synthetic_transport=True, allow_euid_owned_sim=True)
        self.assertEqual(0, state["post_count"])

    # M2 - atestado ausente/incompleto/autogerado no perfil real-capaz => fail-closed
    def test_m2_certified_attestation_required_real_capable(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=False)
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=ok_provider(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=_compute_artifact_manifest(), certified_manifest_attestation=None, synthetic_transport=False, allow_euid_owned_sim=False)
        self.assertEqual(0, state["post_count"])

    # M3 - simulação não pode acessar transporte real-capaz
    def test_m3_sim_cannot_use_real_capable_transport(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=False)
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=ok_provider(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=_compute_artifact_manifest(), certified_manifest_attestation=good_attestation(_compute_artifact_manifest(), snap.reviewed_head_sha, self.signer, self.base), synthetic_transport=False, allow_euid_owned_sim=True)
        self.assertEqual(0, state["post_count"])

    # M1 - revogação persistente/concorrente: consulta na fronteira bloqueia
    def test_m1_revocation_persists_across_executor_restart(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=True)
        manifest=_compute_artifact_manifest(); att=good_attestation(manifest, snap.reviewed_head_sha, self.signer, self.base)
        revoked={"value": False}
        def provider(**kw):
            return {"authorization_digest": kw.get("authorization_digest"), "revoked": revoked["value"], "blocked": False, "quarantined": False, "authorization_current": True, "historical": False, "anchor_state": "OPEN", "anchor_epoch": 1, "service_epoch": 1, "checked_at": NOW.isoformat(),}
        run=build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=provider, executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=manifest, certified_manifest_attestation=att, synthetic_transport=True, allow_euid_owned_sim=True)
        run.bridge.approve(mission, envelope=envlp, signature=sig); run.claim(mission)
        revoked["value"] = True  # revogação após aprovação/restart lógico
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual(0, state["post_count"])

    # M1 - metadados ausentes/removidos/divergentes e resposta antiga/adulterada => BLOCKED
    def test_m1_stale_divergent_or_missing_metadata_blocks(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=True)
        manifest=_compute_artifact_manifest(); att=good_attestation(manifest, snap.reviewed_head_sha, self.signer, self.base)
        cases=[
            {"revoked": False, "authorization_current": False, "historical": True, "anchor_state": "OPEN", "anchor_epoch": 1, "service_epoch": 1, "checked_at": NOW.isoformat(),},
            {"revoked": False, "blocked": True, "anchor_state": "OPEN", "anchor_epoch": 1, "service_epoch": 1, "checked_at": NOW.isoformat(),},
            {"revoked": False, "authorization_digest": "bad", "anchor_state": "OPEN", "anchor_epoch": 1, "service_epoch": 1, "checked_at": NOW.isoformat(),},
        ]
        for res in cases:
            def provider(**kw): return {**res, "authorization_digest": res.get("authorization_digest", kw.get("authorization_digest"))}
            with self.assertRaises(RealPilotBlocked):
                build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=provider, executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=manifest, certified_manifest_attestation=att, synthetic_transport=True, allow_euid_owned_sim=True)
        self.assertEqual(0, state["post_count"])

    # M2 - manifesto ausente/incompleto/autogerado e SHA declarado correto com artefato divergente
    def test_m2_manifest_missing_incomplete_or_self_generated_blocks(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=False)
        manifest=_compute_artifact_manifest(); att=good_attestation(manifest, snap.reviewed_head_sha, self.signer, self.base)
        # manifesto autogerado em perfil real-capaz
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=ok_provider(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=None, certified_manifest_attestation=att, synthetic_transport=False, allow_euid_owned_sim=False)
        # incompleto/divergente
        bad = dict(att); bad.pop("files")
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=ok_provider(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=manifest, certified_manifest_attestation=bad, synthetic_transport=False, allow_euid_owned_sim=False)
        # SHA declarado correto mas artefato divergente
        tampered=dict(manifest); tampered["files"]=dict(manifest["files"]); tampered["files"]["coord_real_pilot.py"]="0"*64
        bad_att=good_attestation(tampered, snap.reviewed_head_sha, self.signer, self.base)
        with self.assertRaises(RealPilotBlocked):
            build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=ok_provider(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=tampered, certified_manifest_attestation=bad_att, synthetic_transport=False, allow_euid_owned_sim=False)
        self.assertEqual(0, state["post_count"])

    # M4 - caminhos alternativos sem evidência completa bloqueados
    def test_m4_alternate_paths_without_complete_evidence_zero_post(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=True)
        manifest=_compute_artifact_manifest(); att=good_attestation(manifest, snap.reviewed_head_sha, self.signer, self.base)
        real_client=InProcessHttpClient(state, synthetic_only=False)
        real_transport=pilot.OpenCodeTransport(CountingHttpClient(real_client, counter), expected_instance_id=mission.target_instance_id, registered_targets=(mission.target,), pilot_authorization=pilot.PilotAuthorization(authorization_id="A", maintainer_id="m", approval_reference="P9-REAL-APPROVAL", project_id=mission.project_id, repository_id=mission.repository_id, instance_id=mission.target_instance_id, target=mission.target, mission_id=mission.mission_id, mission_identity=cc.canonical_mission_identity(mission), operation_id=mission.operation_id, prompt_sha256=pilot.sha256_text(pilot.PILOT_PROMPT), scope=mission.scope, issued_at=NOW, expires_at=NOW+timedelta(hours=1), approved=True, environment="APPROVED", max_transmissions=1, expected_model=cli.selected_model_for_dispatch(cli.fixture_model_recommendation()), endpoint=state["endpoint"]), allow_write=True, clock=lambda: NOW, mode="real")
        with self.assertRaises(Exception):
            build_real_supervised_run(mission=mission, store=store, transport=real_transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=None, executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=manifest, certified_manifest_attestation=att, synthetic_transport=False, allow_euid_owned_sim=False)
        self.assertEqual(0, state["post_count"])

    # M5 - positivo sintético: exatamente 1 POST simulado, UNKNOWN sem reenvio
    def test_m5_positive_synthetic_one_post_and_no_resend(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=True)
        manifest=_compute_artifact_manifest(); att=good_attestation(manifest, snap.reviewed_head_sha, self.signer, self.base)
        run=build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=ok_provider(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=manifest, certified_manifest_attestation=att, synthetic_transport=True, allow_euid_owned_sim=True)
        run.bridge.approve(mission, envelope=envlp, signature=sig)
        run.claim(mission); run.transmit(mission)
        self.assertEqual(1, state["post_count"])
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual(1, state["post_count"])

    # T1/T5 - integração E2E: Trust Service real (descartável) + check_revocation
    def test_t1_e2e_trust_service_check_revocation(self):
        import coord_trust_service as cts, coord_authority_signed as cas
        td=tempfile.mkdtemp(prefix="p1222-ts-")
        try:
            store_path=os.path.join(td,"trust.json")
            reg_path=os.path.join(td,"reg.json")
            ledger_path=os.path.join(td,"ledger.db")
            state_path=os.path.join(td,"state.json")
            anchor_parent=tempfile.mkdtemp(prefix="p1222-anchor-")
            anchor_path=os.path.join(anchor_parent,"anchor.json")
            sock=os.path.join(td,"svc.sock")
            # trust store
            key=self.signer.approver_key(NOW)
            with open(store_path,"w",encoding="utf-8") as f: json.dump({"schema":"BT-COORD-TRUST-STORE-V1","entries":[{"approver_id":key.approver_id,"fingerprint":key.fingerprint,"public_key":key.public_key,"valid_from":key.valid_from.isoformat(),"valid_until":key.valid_until.isoformat(),"revoked_at":None}]},f)
            os.chmod(store_path,0o600)
            with open(reg_path,"w",encoding="utf-8") as f: json.dump({"schema":"BT-COORD-CONSUMER-REGISTRY-V1","consumers":[{"consumer_id":"test","uid":os.getuid(),"gid":os.getgid(),"role":"test","allowed_actions":["check_revocation","revoke","status"]}]},f)
            os.chmod(reg_path,0o600)
            cfg=cts.ServiceConfig(service_uid=os.getuid(), service_gid=os.getgid(), socket_path=sock, state_dir=td, trust_store_path=store_path, consumer_registry_path=reg_path, project_id="better-talker", repository_id="guilhermemellojw/better-talker", real_transport=False, test_mode=True, allow_same_uid=True, anchor_path=anchor_path)
            # build service; may fail in constrained env - fail-closed skip is not desired, so assert behavior
            service=cts.build_service(cfg)
            server=cts.LocalService(service); server.start()
            try:
                client=cts.ServiceClient(sock, expected_service_uid=os.getuid(), expected_service_gid=os.getgid())
                # not revoked
                dig="a"*64
                resp=client.request("check_revocation", {"authorization_digest": dig})
                self.assertTrue(resp.get("ok"))
                self.assertEqual(resp["result"]["revoked"], False)
                self.assertEqual(resp["result"]["authorization_digest"], dig)
                # consulta E2E retorna estado autenticado do serviço
                self.assertEqual(resp["result"]["anchor_state"], "OPEN")
                self.assertIn("service_epoch", resp["result"])
            finally:
                server.stop()
        finally:
            import shutil; shutil.rmtree(td, ignore_errors=True)
            try: shutil.rmtree(anchor_parent, ignore_errors=True)
            except Exception: pass

    # T5 - caminho sintético positivo ainda 1 POST com provider
    def test_t5_synthetic_positive_one_post_with_provider(self):
        state, mission, store, transport, executor, counter, envlp, sig, snap, rev_path = self._make(synthetic_only=True)
        manifest=_compute_artifact_manifest(); att=good_attestation(manifest, snap.reviewed_head_sha, self.signer, self.base)
        run=build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor, counter=counter, allow_real=True, environment="APPROVED", revocation_provider=ok_provider(), executed_head_sha=snap.reviewed_head_sha, revocation_source_path=rev_path, artifact_manifest=manifest, certified_manifest_attestation=att, synthetic_transport=True, allow_euid_owned_sim=True)
        run.bridge.approve(mission, envelope=envlp, signature=sig)
        run.claim(mission); run.transmit(mission)
        self.assertEqual(1, state["post_count"])

if __name__ == "__main__":
    unittest.main(verbosity=2)

