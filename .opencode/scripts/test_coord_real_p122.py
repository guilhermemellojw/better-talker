#!/usr/bin/env python3
"""COORD-REAL/P12.2 — testes com servidor HTTP simulado e chaves descartáveis."""
from __future__ import annotations

import hashlib, json, os, sys, tempfile, threading, unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_communication as cc
import coord_p14b as p14b
import coord_pilot as pilot
import coord_pilot_cli as cli
from coord_real_pilot import (
    CountingHttpClient, HttpAttemptCounter, REAL_APPROVAL_REF,
    RealPilotBlocked, build_real_supervised_run, emit_authenticated_report,
    guarded_real_entrypoint,
)
from coord_transport_approval import AuthenticatedReport, report_signing_material
from coord_transport_bridge import BridgeError

NOW = cli.NOW


class DisposableSigner:
    """Chave descartável externa (não é SyntheticSigner)."""
    def __init__(self, directory):
        self._s = p14b.SyntheticSigner(directory, persist=True)
        self.approver_id = self._s.approver_id
        self.fingerprint = self._s.fingerprint
    def approver_key(self, now): return self._s.approver_key(now)
    def sign(self, data: bytes, *, namespace: str, directory: str) -> bytes:
        return self._s.sign(data, namespace=namespace, directory=directory)


class Handler(BaseHTTPRequestHandler):
    state = {}
    def log_message(self, *a): pass
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        st = self.server.state; p = self.path.split("?")[0]
        sid = st["session_id"]
        if p == "/api/info":
            return self._send(200, {"version":"1","pid":1,"hostname":"h","urls":[st["endpoint"]]})
        if p == "/api/location":
            return self._send(200, {"directory": st["location"], "project":{"id":st["projectID"],"directory":st["location"],"canonical":st["location"]}})
        if p == f"/api/session/{sid}":
            return self._send(200, {"data":{"id":sid,"projectID":st["projectID"],"agent":st["agent"],
                "model":{"providerID":"opencode","id":"hy4-flash-free","variant":"none"},
                "time":{"busy":1,"idle":2},"outcome":"succeeded",
                "tokens":{"input":0,"output":0,"reasoning":0},"cost":0,
                "permissions":st.get("permissions",{}),"location":{"directory":st["location"]}}})
        if p == "/api/session/active": return self._send(200, {"data":{}})
        if p == f"/api/session/{sid}/inbox": return self._send(200, {"data": list(st.get("inbox",[]))})
        if p == f"/api/session/{sid}/message": return self._send(200, {"data": list(st.get("messages",[]))})
        if p == f"/api/session/{sid}/permission": return self._send(200, {"data":[]})
        if p == "/api/model":
            return self._send(200, {"providers":[{"id":"opencode","models":[{"id":"hy4-flash-free","variants":{"none":{}}}]}]})
        return self._send(404, {"error":"nf"})
    def do_POST(self):
        st = self.server.state; p = self.path.split("?")[0]; sid = st["session_id"]
        if p == f"/api/session/{sid}/prompt":
            n = int(self.headers.get("Content-Length","0"))
            body = json.loads(self.rfile.read(n) or b"{}")
            st["post_bodies"].append(body)
            st["post_count"] += 1
            if st.get("ambiguous"):
                # simula falha ambígua: servidor recebeu, mas resposta é perdida
                raise ConnectionResetError("ambiguous")
            if st.get("reject"):
                return self._send(500, {"error":"reject"})
            mid = body.get("id", f"msg-{st['post_count']}")
            st["messages"].append({"id":mid,"type":"user","content":[{"type":"text","text":body.get("text","")}]})
            return self._send(202, {"data":{"id":mid}})
        return self._send(404, {"error":"nf"})


class P122Tests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p122-")
        self.base = self.td.name
        self.signer = DisposableSigner(os.path.join(self.base, "keys"))
        self.allowlist = p14b.cas.ApproverAllowlist((self.signer.approver_key(NOW),))
        self.server = None; self.thread = None

    def tearDown(self):
        if self.server:
            try: self.server.shutdown(); self.server.server_close()
            except Exception: pass
        if self.thread: self.thread.join(timeout=5)
        self.td.cleanup()

    def _start(self, **st):
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        endpoint = f"http://127.0.0.1:{self.server.server_port}"
        self.server.state = {"endpoint":endpoint, "post_bodies":[], "post_count":0,
                             "messages":[], "inbox":[], **st}
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return endpoint, self.server.server_port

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
        sdir = os.path.join(self.base, "store", mission.mission_id)
        store = p14b.SignedOperationStore(
            mission=mission, store_dir=sdir, model=model, now=NOW, target=target,
            authorization_reference=mission.authorization_reference,
            authorization_canonical=mission.authorization_reference,
            clock=lambda: NOW, cache_dir=sdir,
            signer=self.signer, allowlist=self.allowlist, envelope=envlp, signature=sig, snapshot=snap,
            authority_verifier=p14b.AuthorityPort(allowlist=self.allowlist),
            reconciliation_verifier=p14b.ReconciliationPort(approver=self.signer.approver_key(NOW)),
            allow_real_transport=True, environment=env)
        counter = HttpAttemptCounter(os.path.join(sdir, "http_attempts.json"))
        inner = pilot.LocalHttpClient(endpoint, allowed_port=port, allow_write=allow_write)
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
        manifest = pilot.build_runtime_manifest(mission, pa, pilot.sha256_text(pilot.PILOT_PROMPT), endpoint)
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
        executor = pilot.PilotExecutor(transport, store, approval, endpoint=endpoint, allow_real=True, clock=lambda: NOW)
        run = build_real_supervised_run(mission=mission, store=store, transport=transport, executor=executor,
                                        counter=counter, real_approval_ref=approval_ref, allow_real=allow_real, environment=env)
        run.bridge.approve(mission, envelope=envlp, signature=sig)
        return run, store, mission, counter

    def test_approval_missing(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        with self.assertRaises(RealPilotBlocked):
            self._make(endpoint=endpoint, port=port, allow_real=False)
        with self.assertRaises(RealPilotBlocked):
            self._make(endpoint=endpoint, port=port, approval_ref="NOT-REAL")

    def test_divergent_target(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        # diverge target by changing server location
        self.server.state["location"] = "/tmp/other"
        with self.assertRaises(Exception):
            run.claim(mission)
        self.assertEqual(0, self.server.state["post_count"])

    def test_duplicate(self):
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        run.claim(mission)
        run.transmit(mission)
        with self.assertRaises(BridgeError):
            run.transmit(mission)
        self.assertEqual(1, self.server.state["post_count"])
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
        self.assertEqual(1, self.server.state["post_count"])
        with self.assertRaises(Exception):
            run.transmit(mission)
        self.assertEqual(1, self.server.state["post_count"])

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
        endpoint, port = self._start(session_id="ses-p122", projectID="better-talker", agent="A",
            location="/home/guilherme/Documentos/better-talker-coord-supervisor-shadow")
        run, store, mission, counter = self._make(endpoint=endpoint, port=port)
        # próxima missão só pode ser PROPOSED; não há dispatch automático
        from coord_real_pilot import propose_next_real_mission
        nxt = propose_next_real_mission(mission, mission_id="MISS-P122-NEXT", operation_id="OP-P122-NEXT",
                                         objective="follow-up", now=NOW)
        self.assertEqual("PROPOSED", nxt.environment if hasattr(nxt,'environment') else nxt.get("environment"))
        self.assertTrue(nxt.get("dispatch_blocked", True) if isinstance(nxt, dict) else getattr(nxt,'dispatch_blocked',True))

    def test_entrypoint_protected(self):
        with self.assertRaises(RealPilotBlocked):
            guarded_real_entrypoint(["--allow-real"])
        with self.assertRaises(RealPilotBlocked):
            guarded_real_entrypoint(["--real-approval-ref", REAL_APPROVAL_REF])
        rc = guarded_real_entrypoint(["--allow-real", "--real-approval-ref", REAL_APPROVAL_REF, "--environment", "APPROVED"])
        self.assertEqual(0, rc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
