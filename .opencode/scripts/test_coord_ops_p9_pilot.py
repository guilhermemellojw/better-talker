#!/usr/bin/env python3
"""COORD-OPS/P9.2 — testes host-only do driver sintético.

Cliente do serviço é falso/in-process; nenhum teste aqui é certificação do
socket AF_UNIX real. O teste do helper do signer usa subprocesso OpenSSH
sintético apenas para validar o protocolo público, sem serviço e sem rede.
"""
from __future__ import annotations

import base64
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional
from unittest.mock import patch

import coord_authority_signed as cas
import coord_communication as cc
import coord_p14b as p14b
import coord_p14b_authority as p14ba
import coord_trust_crossuid_common as common
import coord_trust_service as svc
import coord_ops_p9_pilot as p9
import coord_ops_p9_wrapper as p9w

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "coord_ops_p9_pilot.py")


class TestSigner:
    """Signer separado do driver; o driver só recebe os mappings públicos."""

    def __init__(self, root: str) -> None:
        self.directory = os.path.join(root, "signer")
        os.makedirs(self.directory, mode=0o700, exist_ok=True)
        self.signer = p14b.SyntheticSigner(self.directory, persist=True)
        self.allowlist = cas.ApproverAllowlist(
            (self.signer.approver_key(NOW),))

    def authorization(self, *, mission: cc.MissionEnvelope, model: str,
                      environment: str, now: datetime) -> Mapping[str, Any]:
        envelope = common.make_envelope(
            mission, self.signer, self.allowlist, now,
            tag=mission.operation_id)
        signature = self.signer.sign(
            p14ba.canonical_authorization_bytes(envelope),
            namespace=p14ba.AUTHORIZATION_NAMESPACE,
            directory=self.directory)
        return {
            "envelope": envelope.to_mapping(),
            "signature": common.b64(signature),
            "authorization_digest": p14ba.authorization_digest(envelope),
            "approver_id": self.signer.approver_id,
            "fingerprint": self.signer.fingerprint,
            "trust_policy_sha256": self.allowlist.digest(),
        }

    def attestation(self, *, mission: cc.MissionEnvelope,
                    authorization_digest: str, receipt: Mapping[str, Any],
                    report: Mapping[str, Any], evidence: Mapping[str, Any],
                    outcome: str, now: datetime) -> Mapping[str, Any]:
        attestation = p14ba.SignedReconciliation(
            schema=p14ba.RECONCILIATION_SCHEMA,
            authority_id=self.signer.approver_id,
            approver_id=self.signer.approver_id,
            approver_key_fingerprint=self.signer.fingerprint,
            trust_policy_sha256=self.allowlist.digest(),
            mission_id=mission.mission_id,
            authorization_digest=authorization_digest,
            payload_sha256=mission.payload_sha256,
            receipt_sha256=common.digest(receipt),
            report_sha256=common.digest(report),
            evidence_sha256=common.digest(evidence),
            outcome=outcome, environment="SHADOW",
            issued_at=now, expires_at=now + timedelta(minutes=10),
            nonce="nonce-p9-test-" + mission.operation_id,
            mode="SHADOW")
        signature = self.signer.sign(
            p14ba.canonical_reconciliation_bytes(attestation),
            namespace=p14ba.RECONCILIATION_NAMESPACE,
            directory=self.directory)
        return {"attestation": attestation.to_mapping(),
                "signature": common.b64(signature),
                "approver_id": self.signer.approver_id,
                "fingerprint": self.signer.fingerprint,
                "trust_policy_sha256": self.allowlist.digest()}


ALLOWED = {
    "all": frozenset({
        "propose", "authorize", "reserve", "assert", "record_evidence",
        "reconcile", "interrupt", "status", "revoke", "recover",
    }),
    "coordinator": frozenset({"propose", "authorize", "status"}),
    "executor": frozenset({
        "reserve", "assert", "record_evidence", "reconcile", "interrupt",
        "status",
    }),
    "observer": frozenset({"status"}),
    "maintainer": frozenset({"revoke", "recover", "status"}),
}


class FakeCore:
    def __init__(self, scenario: str = "normal") -> None:
        self.scenario = scenario
        self.missions: dict[str, dict[str, Any]] = {}
        self.active: dict[tuple[str, str], str] = {}
        self.calls: list[tuple[str, str, Optional[str], str]] = []

    @staticmethod
    def _error(code: str, reason: Optional[str] = None) -> dict[str, Any]:
        error = {"code": code, "message": "synthetic"}
        if reason:
            error["reason"] = reason
        return {"ok": False, "error": error}

    @staticmethod
    def _ok(**result: Any) -> dict[str, Any]:
        return {"ok": True, "result": result}

    def handle(self, role: str, action: str, payload: Mapping[str, Any],
               request_id: Optional[str]) -> dict[str, Any]:
        self.calls.append((role, action, request_id, self.scenario))
        if action not in ALLOWED[role]:
            return self._error("PERMISSION_DENIED")
        mission_id = payload.get("mission_id")
        if action == "propose":
            mission = payload.get("mission") or {}
            mid = mission.get("mission_id")
            if not isinstance(mid, str):
                return self._error("BAD_REQUEST")
            if mid in self.missions:
                if self.missions[mid].get("propose_request") == request_id:
                    return self._ok(state=self.missions[mid]["state"])
                return self._error("REQUEST_REPLAY")
            self.missions[mid] = {
                "mission": mission, "state": "PROPOSED",
                "auth": None, "lease": None, "asserted": False,
                "evidence": None, "propose_request": request_id,
            }
            return self._ok(state="PROPOSED")
        if not isinstance(mission_id, str) or mission_id not in self.missions:
            return self._error("CONFLICT")
        record = self.missions[mission_id]
        if action == "authorize":
            if self.scenario == "invalid_auth":
                return self._error("SERVICE_REJECTED", "SIGNATURE_INVALID")
            if record["auth"] is not None:
                if record["auth"] == request_id:
                    return self._ok(state=record["state"])
                return self._error("REQUEST_REPLAY")
            if not payload.get("envelope") or not payload.get("signature"):
                return self._error("BAD_REQUEST")
            record["auth"] = request_id
            record["state"] = "AUTHORIZED"
            return self._ok(state="AUTHORIZED")
        if action == "reserve":
            if record["auth"] is None:
                return self._error("REPLAY_STALE")
            if record["lease"] is not None:
                if record["lease"][0] == request_id:
                    return self._ok(state=record["state"],
                                    lease_id=record["lease"][1])
                return self._error("REQUEST_REPLAY")
            target = (str(payload.get("agent")), str(payload.get("session_id")))
            if target in self.active and self.active[target] != mission_id:
                return self._error("CONFLICT")
            lease_id = "lease-" + mission_id
            record["lease"] = (request_id, lease_id)
            record["state"] = "DISPATCHING"
            self.active[target] = mission_id
            return self._ok(state="DISPATCHING", lease_id=lease_id)
        if action == "assert":
            lease = payload.get("lease_id")
            if record["lease"] is None or lease != record["lease"][1]:
                return self._error("REPLAY_STALE")
            if record["state"] == "UNKNOWN":
                return self._error("REPLAY_STALE")
            record["asserted"] = True
            return self._ok(state=record["state"])
        if action == "record_evidence":
            if not record["asserted"] or record["lease"] is None:
                return self._error("CONFLICT")
            if self.scenario == "internal":
                raise RuntimeError("/private/path audit-failure")
            record["evidence"] = {
                "receipt": payload.get("receipt"),
                "evidence": payload.get("evidence"),
            }
            return self._ok(state=record["state"])
        if action == "reconcile":
            if self.scenario == "divergent_attestation":
                return self._error("SERVICE_REJECTED", "SIGNATURE_INVALID")
            if record["evidence"] is None:
                return self._error("CONFLICT")
            record["state"] = "COMPLETED"
            return self._ok(state="COMPLETED")
        if action == "interrupt":
            record["state"] = "UNKNOWN"
            return self._ok(state="UNKNOWN", interrupted=True)
        if action == "status":
            if self.scenario == "internal":
                raise RuntimeError("/private/path status-failure")
            return self._ok(state=record["state"], quarantined=False,
                            real_transport=False)
        if action in {"revoke", "recover"}:
            return self._ok(state=record["state"])
        return self._error("BAD_REQUEST")


class FakeClient:
    def __init__(self, core: FakeCore, role: str = "all") -> None:
        self.core = core
        self.role = role

    def request(self, action: str, payload: Mapping[str, Any], *,
                request_id: Optional[str] = None) -> dict[str, Any]:
        return self.core.handle(self.role, action, payload, request_id)


class P9PilotTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.signer = TestSigner(self.root)
        self.work = os.path.join(self.root, "work")
        self.artifacts = os.path.join(self.root, "artifacts")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def driver(self, *, core: Optional[FakeCore] = None,
               role_clients: Optional[Mapping[str, Any]] = None,
               scenario: str = "positive") -> p9.PilotDriver:
        core = core or FakeCore()
        return p9.PilotDriver(
            client=None if role_clients else FakeClient(core),
            role_clients=role_clients, signer=self.signer,
            work_dir=self.work, artifacts_dir=self.artifacts,
            source_head="a" * 40, clock=lambda: NOW, scenario=scenario)

    def test_positive_journey_matrix_and_next_proposal(self):
        core = FakeCore()
        summary = self.driver(core=core).run(("H3",))
        self.assertEqual("PASS", summary["matrix"]["H3"]["status"])
        self.assertEqual("PASS", summary["execution_status"])
        self.assertEqual("BLOCKED", summary["overall"])
        self.assertEqual(set(p9.GATES), set(summary["matrix"]))
        self.assertEqual(8, len([c for c in summary["trace"]
                                 if c["ok"] and c["action"] in {
                                     "propose", "authorize", "reserve",
                                     "assert", "record_evidence",
                                     "reconcile", "status"}]))
        self.assertEqual("MISS-P9-SYNTH-001",
                         summary["matrix"]["H3"]["evidence"]["mission_id"])
        self.assertEqual("PROPOSED",
                         summary["matrix"]["H3"]["evidence"]["next_state"])
        for name in ("real_transport", "http_posts", "llm_calls",
                     "open_code_calls", "signer_separate",
                     "private_key_accessed", "socket_real"):
            self.assertEqual("UNAVAILABLE",
                             summary["properties"][name]["status"])
        self.assertTrue(summary["cleanup"]["removed"])
        self.assertTrue(os.path.isfile(
            os.path.join(self.artifacts, "summary.json")))
        self.assertFalse(os.path.exists(self.work))
        self.assertFalse(any(
            c[1] in {"transmit"} for c in core.calls))

    def test_summary_is_sanitized_and_runtime_is_zero(self):
        summary = self.driver().run(("H3",))
        text = common.canonical_json(summary)
        self.assertNotIn("/private/path", text)
        self.assertNotIn("BEGIN OPENSSH PRIVATE KEY", text)
        self.assertNotIn("Traceback", text)
        for name in ("real_transport", "http_posts", "llm_calls",
                     "open_code_calls", "open_code_calls"):
            self.assertEqual("UNAVAILABLE",
                             summary["properties"][name]["status"])

    def test_invalid_authorization_blocks_reserve(self):
        summary = self.driver(core=FakeCore("invalid_auth")).run(("H4",))
        self.assertEqual("PASS", summary["matrix"]["H4"]["status"])
        self.assertEqual("SERVICE_REJECTED",
                         summary["matrix"]["H4"]["evidence"]["authorize"])
        self.assertNotIn("COMPLETED", json.dumps(summary["trace"]))

    def test_duplicate_reserve_is_idempotent_or_rejected(self):
        summary = self.driver().run(("H5",))
        self.assertEqual("PASS", summary["matrix"]["H5"]["status"])
        self.assertIn("lease_id", summary["matrix"]["H5"]["evidence"])
        self.assertIn(summary["matrix"]["H5"]["code"],
                      {None, "REQUEST_REPLAY", "CONFLICT", "REPLAY_STALE",
                       "OUTCOME_UNKNOWN"})

    def test_missing_authorization_is_blocked(self):
        summary = self.driver().run(("H6",))
        self.assertEqual("PASS", summary["matrix"]["H6"]["status"])
        self.assertEqual("REPLAY_STALE", summary["matrix"]["H6"]["code"])

    def test_interrupt_marks_unknown_without_resend(self):
        summary = self.driver().run(("H7",))
        self.assertEqual("PASS", summary["matrix"]["H7"]["status"])
        self.assertEqual("UNKNOWN",
                         summary["matrix"]["H7"]["evidence"]["state"])
        self.assertNotEqual("PASS", summary["matrix"]["H7"]["evidence"].get(
            "resend"))

    def test_unknown_transport_does_not_complete(self):
        summary = self.driver().run(("H8",))
        self.assertEqual("PASS", summary["matrix"]["H8"]["status"])
        self.assertEqual("UNKNOWN",
                         summary["matrix"]["H8"]["evidence"]["state"])

    def test_ownership_conflict_blocks_second_reservation(self):
        summary = self.driver().run(("H9",))
        self.assertEqual("PASS", summary["matrix"]["H9"]["status"])
        self.assertEqual("CONFLICT", summary["matrix"]["H9"]["code"])

    def test_divergent_attestation_is_rejected(self):
        summary = self.driver(core=FakeCore("divergent_attestation")).run(("H10",))
        self.assertEqual("PASS", summary["matrix"]["H10"]["status"])
        self.assertEqual("SERVICE_REJECTED",
                         summary["matrix"]["H10"]["code"])

    def test_internal_failure_is_sanitized(self):
        summary = self.driver(core=FakeCore("internal")).run(("H12",))
        self.assertEqual("PASS", summary["matrix"]["H12"]["status"])
        self.assertEqual("SERVICE_ERROR", summary["matrix"]["H12"]["code"])
        self.assertEqual("INTERNAL",
                         summary["matrix"]["H12"]["evidence"]["reason"])
        text = common.canonical_json(summary)
        self.assertNotIn("/private/path", text)
        self.assertNotIn("Traceback", text)

    def test_role_separation_allows_and_denies_actions(self):
        core = FakeCore()
        roles = {
            "coordinator": FakeClient(core, "coordinator"),
            "executor": FakeClient(core, "executor"),
            "observer": FakeClient(core, "observer"),
            "maintainer": FakeClient(core, "maintainer"),
        }
        summary = self.driver(core=core, role_clients=roles).run(("H3b",))
        self.assertEqual("PASS", summary["matrix"]["H3b"]["status"])
        self.assertEqual("PERMISSION_DENIED",
                         summary["matrix"]["H3b"]["evidence"]["denied"][
                             "coordinator"])
        self.assertEqual("PERMISSION_DENIED",
                         summary["matrix"]["H3b"]["evidence"]["denied"][
                             "observer"])
        self.assertEqual("PERMISSION_DENIED",
                         summary["matrix"]["H3b"]["evidence"]["denied"][
                             "maintainer"])

    def test_h14_is_not_promoted_without_measurements(self):
        summary = self.driver().run(("H3",))
        self.assertEqual("BLOCKED", summary["matrix"]["H14"]["status"])
        self.assertEqual("UNAVAILABLE",
                         summary["properties"]["real_transport"]["status"])

    def test_h3_and_h3b_use_distinct_missions(self):
        core = FakeCore()
        summary = self.driver(core=core).run(("H3",))
        self.assertEqual("MISS-P9-SYNTH-001",
                         summary["matrix"]["H3"]["evidence"]["mission_id"])
        roles = {
            "coordinator": FakeClient(core, "coordinator"),
            "executor": FakeClient(core, "executor"),
            "observer": FakeClient(core, "observer"),
            "maintainer": FakeClient(core, "maintainer"),
        }
        summary_roles = self.driver(
            core=core, role_clients=roles).run(("H3b",))
        self.assertEqual("PASS", summary_roles["matrix"]["H3b"]["status"])
        self.assertIn("MISS-P9-SYNTH-ROLE001",
                      json.dumps(summary_roles["matrix"]["H3b"]))
        self.assertNotEqual(
            summary["matrix"]["H3"]["evidence"]["mission_id"],
            "MISS-P9-SYNTH-ROLE001")

    def test_safe_cleanup_rejects_external_and_overlap(self):
        root = os.path.join(self.root, "disposable")
        os.makedirs(root)
        work = os.path.join(root, "work")
        os.makedirs(work)
        protected = os.path.join(root, "protected")
        os.makedirs(protected)
        self.assertFalse(p9.safe_remove_disposable(
            work, created_by_driver=False, cleanup_root=root,
            protected_paths=(protected,))["removed"])
        self.assertFalse(p9.safe_remove_disposable(
            "/tmp", created_by_driver=True, cleanup_root=root,
            protected_paths=(protected,))["removed"])
        link = os.path.join(root, "link")
        os.symlink(work, link)
        self.assertFalse(p9.safe_remove_disposable(
            link, created_by_driver=True, cleanup_root=root,
            protected_paths=(protected,))["removed"])
        self.assertFalse(p9.safe_remove_disposable(
            protected, created_by_driver=True, cleanup_root=root,
            protected_paths=(protected,))["removed"])
        self.assertTrue(p9.safe_remove_disposable(
            work, created_by_driver=True, cleanup_root=root,
            protected_paths=(protected,))["removed"])
        self.assertFalse(os.path.exists(work))
        self.assertTrue(os.path.isdir(protected))

    def test_h14_promoted_only_with_measured_properties(self):
        summary = self.driver().run(("H3",))
        self.assertEqual("BLOCKED", summary["matrix"]["H14"]["status"])
        measured = {
            "real_transport": {"observed": False, "status": "OBSERVED",
                               "evidence": {}},
            "mode_synthetic": {"observed": True, "status": "OBSERVED",
                               "evidence": {}},
        }
        driver = p9.PilotDriver(
            client=FakeClient(FakeCore()), signer=self.signer,
            work_dir=self.work, artifacts_dir=self.artifacts,
            source_head="a" * 40, clock=lambda: NOW,
            measurements=measured)
        promoted = driver.run(("H3",))
        self.assertEqual("PASS", promoted["matrix"]["H14"]["status"])

    def test_wrapper_plan_roles_are_distinct(self):
        with tempfile.TemporaryDirectory() as root:
            wrapper = p9w.P9Wrapper(
                repo=str(ROOT), output=os.path.join(root, "out"),
                work_root=os.path.join(root, "work"), run_id="p9-test",
                certified_sha="a" * 40)
            plan = wrapper.plan()
            self.assertEqual(
                {"executor", "observer", "coordinator", "maintainer",
                 "signer"}, set(plan.roles))
            self.assertEqual(6, len({
                plan.uid, plan.roles["executor"][0],
                plan.roles["observer"][0], plan.roles["coordinator"][0],
                plan.roles["maintainer"][0], plan.signer_uid}))
            self.assertIn("PLANO", plan.mapping()["notice"])

    def test_role_client_command_uses_setpriv_not_sudo(self):
        command = p9w.role_command(
            "executor", socket_path="/tmp/p9.sock", service_id="sid")
        joined = " ".join(command)
        self.assertIn("setpriv", joined)
        self.assertIn("--reuid", joined)
        self.assertNotIn("sudo", joined)
        self.assertNotIn(";", joined)

    def test_wrapper_properties_require_observation(self):
        props = p9w.P9Wrapper._properties({
            "status": {"real_transport": False},
            "socket": {"is_socket": True},
            "key": {"executor_denied": True, "signer_readable": True},
            "network": {"observed": True, "status": "OBSERVED"},
            "traffic": {"audit_available": True, "http_events": 0,
                        "imports": []},
            "probes": {
                "executor": {
                    "status": "OBSERVED", "identity_status": "OBSERVED",
                    "uid_effective": p9w.EXECUTOR_UID,
                },
                "signer": {
                    "status": "OBSERVED", "identity_status": "OBSERVED",
                    "uid_effective": p9w.SIGNER_UID,
                },
            },
            "signer_uid": 65528, "executor_uid": 65534,
        })
        for name in ("real_transport", "http_posts", "signer_separate",
                     "private_key_accessed", "socket_real"):
            self.assertEqual("OBSERVED", props[name]["status"])
        for name in ("llm_calls", "open_code_calls"):
            self.assertEqual("UNAVAILABLE", props[name]["status"])
        unavailable = p9w.P9Wrapper._properties({})
        self.assertEqual("FAIL", unavailable["real_transport"]["status"])
        self.assertEqual("UNAVAILABLE",
                         unavailable["network_blocked"]["status"])
        self.assertEqual("UNAVAILABLE",
                         unavailable["signer_separate"]["status"])
        mismatch = p9w.P9Wrapper._properties({
            "probes": {
                "executor": {
                    "status": "OBSERVED", "identity_status": "FAIL",
                    "uid_effective": 0,
                },
                "signer": {
                    "status": "OBSERVED", "identity_status": "OBSERVED",
                    "uid_effective": p9w.SIGNER_UID,
                },
            },
        })
        self.assertEqual("FAIL", mismatch["signer_separate"]["status"])
        self.assertEqual("FAIL", mismatch["private_key_accessed"]["status"])
        self.assertEqual(
            "mount_passwd",
            p9w._probe_stage(
                "P9_PROBE_STAGE=mount_passwd\nmount: denied\n",
                default="unshare_mount_namespace"))
        self.assertEqual(
            "unshare_mount_namespace",
            p9w._probe_stage(
                "unshare: Operation not permitted\n",
                default="unshare_mount_namespace"))
        sanitized = p9w._sanitize_probe_stderr(
            "mount: /tmp/private-run/etc: permission denied\n"
            "-----BEGIN OPENSSH PRIVATE KEY-----secret"
            "-----END OPENSSH PRIVATE KEY-----\n",
            ("/tmp/private-run",))
        self.assertNotIn("/tmp/private-run", sanitized)
        self.assertNotIn("secret", sanitized)
        self.assertIn("<redacted-private-key>", sanitized)
        probe = p9w.Probe(
            p9w.EXECUTOR_UID, p9w.SERVICE_GID,
            ["/tmp/p9-state"], wrapper_path="/tmp/p9-wrapper.py",
            runtime_dir="/tmp/p9-runtime",
            identity_files=("/tmp/p9-passwd", "/tmp/p9-group"))
        probe_inner = probe.command[-1]
        for stage in (
                "P9_PROBE_STAGE=mount_passwd",
                "P9_PROBE_STAGE=mount_group",
                "P9_PROBE_STAGE=uid_transition",
                "P9_PROBE_STAGE=identity_probe_execution"):
            self.assertIn(stage, probe_inner)
        self.assertLess(probe_inner.index("mount_passwd"),
                        probe_inner.index("mount_group"))
        self.assertLess(probe_inner.index("mount_group"),
                        probe_inner.index("uid_transition"))
        self.assertLess(probe_inner.index("uid_transition"),
                        probe_inner.index("identity_probe_execution"))
        probe_shell = subprocess.run(
            ["/bin/sh", "-n", "-c", probe_inner],
            capture_output=True, text=True, check=False)
        self.assertEqual(0, probe_shell.returncode, probe_shell.stderr)
        probe_result = subprocess.CompletedProcess(
            probe.command, 0,
            json.dumps({
                "uid": p9w.EXECUTOR_UID,
                "uid_effective": p9w.EXECUTOR_UID,
                "gid": p9w.SERVICE_GID,
                "gid_effective": p9w.SERVICE_GID,
                "no_new_privs": "1",
                "cap_eff": "0000000000000000",
            }),
            ("P9_PROBE_STAGE=mount_passwd\n"
             "P9_PROBE_STAGE=mount_group\n"
             "P9_PROBE_STAGE=uid_transition\n"
             "P9_PROBE_STAGE=identity_probe_execution\n"))
        with patch.object(p9w.subprocess, "run", return_value=probe_result):
            observed_probe = probe.run()
        self.assertEqual("OBSERVED", observed_probe["status"])
        self.assertEqual("OBSERVED", observed_probe["identity_status"])
        self.assertEqual(p9w.EXECUTOR_UID,
                         observed_probe["uid_effective"])
        self.assertEqual(0, observed_probe["returncode"])
        self.assertEqual("completed", observed_probe["stage"])
        self.assertIn("P9_PROBE_STAGE=uid_transition",
                      observed_probe["stderr_sanitized"])
        probe_failure = p9w.ProbeFailure(
            reason="probe_process_failed", stage="mount_group",
            returncode=1,
            stderr=("P9_PROBE_STAGE=mount_group\n"
                    "mount: /tmp/private-run/group: permission denied\n"),
            redactions=("/tmp/private-run",))
        failure_evidence = probe_failure.evidence()
        self.assertEqual("UNAVAILABLE", failure_evidence["status"])
        self.assertEqual(1, failure_evidence["returncode"])
        self.assertEqual("mount_group", failure_evidence["stage"])
        self.assertNotIn("/tmp/private-run",
                         failure_evidence["stderr_sanitized"])

    def test_probe_path_arguments_cover_productive_parser_and_roles(self):
        with tempfile.TemporaryDirectory() as root:
            readable = os.path.join(root, "readable.txt")
            spaced = os.path.join(root, "space name.txt")
            missing = os.path.join(root, "missing file.txt")
            for path in (readable, spaced):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write("ok")
            cases = [
                [],
                [readable],
                [readable, spaced, missing],
            ]
            wrapper_path = os.path.join(HERE, "coord_ops_p9_wrapper.py")
            for role, (uid, gid) in p9w.ROLES.items():
                for case_paths in cases:
                    for identity_files in (
                            None,
                            (os.path.join(root, "passwd"),
                             os.path.join(root, "group"))):
                        probe = p9w.Probe(
                            uid, gid, case_paths,
                            wrapper_path=wrapper_path,
                            run_id="p926", runtime_dir=HERE,
                            identity_files=identity_files)
                        if identity_files is None:
                            command = probe.command
                        else:
                            inner = probe.command[-1]
                            self.assertIn("unshare", probe.command[0])
                            command = shlex.split(inner.rsplit("\nexec ", 1)[1])
                        idx = command.index(wrapper_path)
                        probe_args = command[idx + 1:]
                        parsed = p9w._parser().parse_args(probe_args)
                        self.assertEqual("identity-probe", parsed.role)
                        self.assertEqual(case_paths, parsed.path)
                        expected_pairs = []
                        for case_path in case_paths:
                            expected_pairs.extend(["--path", case_path])
                        self.assertEqual(
                            expected_pairs,
                            probe_args[probe_args.index("--path"):]
                            if case_paths else [])
                        result = subprocess.run(
                            [sys.executable, wrapper_path, *probe_args],
                            capture_output=True, text=True, check=True)
                        observed = json.loads(result.stdout)
                        for case_path in case_paths:
                            expected = ("readable"
                                        if os.path.exists(case_path)
                                        else "FileNotFoundError")
                            self.assertEqual(expected,
                                             observed["paths"][case_path])

        with self.assertRaises(SystemExit):
            p9w._parser().parse_args([
                "--role", "identity-probe",
                "--path", "/tmp/a", "/tmp/b with space",
            ])

    def test_runtime_bundle_includes_new_p9_modules(self):
        import coord_trust_crossuid_harness as harness_module

        required = {
            "coord_trust_crossuid_harness.py",
            "coord_ops_p9_pilot.py",
            "coord_ops_p9_wrapper.py",
            "coord_p14b.py",
            "coord_p14_adapter.py",
            "coord_pilot.py",
            "coord_pilot_cli.py",
            "coord_model_policy.py",
            "coord_checkpoint.py",
        }
        self.assertTrue(required <= set(harness_module.RUNTIME_FILES))

    def test_exit_code_distinguishes_pass_blocked_fail(self):
        self.assertEqual(0, p9w.exit_code_for_summary({"overall": "PASS"}))
        self.assertEqual(2, p9w.exit_code_for_summary(
            {"overall": "BLOCKED"}))
        self.assertEqual(1, p9w.exit_code_for_summary({"overall": "FAIL"}))

    def test_signer_helper_protocol_has_no_private_key_in_output(self):
        trust_store = os.path.join(self.root, "trust-store.json")
        svc.write_trust_store(trust_store, self.signer.allowlist)
        command = [
            sys.executable, SCRIPT, "--mode", "synthetic",
            "--role", "signer-helper", "--key-dir", self.signer.directory,
            "--trust-store", trust_store,
        ]
        signer = p9.SubprocessSigner(command)
        mission = self.driver()._mission("SIGNER")
        artifact = signer.authorization(
            mission=mission, model=p9.MODEL, environment="SHADOW", now=NOW)
        self.assertIn("envelope", artifact)
        self.assertIn("signature", artifact)
        self.assertNotIn("private", json.dumps(artifact).lower())
        self.assertNotIn("BEGIN OPENSSH", json.dumps(artifact))
        self.assertEqual(64, len(artifact["authorization_digest"]))

    def test_cli_rejects_non_synthetic_mode(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, "--mode", "real"],
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(0, result.returncode)

    def test_matrix_marks_environment_and_real_gates_blocked(self):
        summary = self.driver().run(("H3",))
        for gate in ("H0", "H1", "H2", "H11", "H13", "H15"):
            self.assertEqual("BLOCKED", summary["matrix"][gate]["status"])
        self.assertEqual("BLOCKED", summary["matrix"]["H14"]["status"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
