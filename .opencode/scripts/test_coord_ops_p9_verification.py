#!/usr/bin/env python3
"""Offline tests for the dedicated P9 runner cgroup boundary.

These tests exercise the observation/classification code with a fake cgroup
filesystem. They do not provision a real cgroup or certify a GitHub runner.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

import coord_ops_p9_runner_boundary as runner_boundary
from coord_ops_p9_runner_boundary import (
    BoundaryError,
    IDENTITY_SCHEMA,
    RunnerBoundary,
    boundary_name,
    classify_membership,
    has_cgroup2_mount,
)

RUN_ID = "777-1"


class BoundaryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="p9-cgroup-")
        self.root = Path(self.tmp.name)
        self.name = boundary_name(RUN_ID)
        self.group = self.root / self.name
        self.group.mkdir(mode=0o700)
        for name, value in (
            ("cgroup.procs", ""),
            ("cgroup.events", "populated 0\nfrozen 0\n"),
            ("cgroup.kill", ""),
        ):
            (self.group / name).write_text(value, encoding="ascii")
        self.identity_path = self.root / "identity.json"
        self.identity_path.write_text(json.dumps({
            "schema": IDENTITY_SCHEMA,
            "run_id": RUN_ID,
            "pid": 700,
            "pgid": 900,
            "sid": 900,
        }), encoding="utf-8")
        self.boundary = RunnerBoundary(
            RUN_ID, cgroup_root=str(self.root),
            require_root=False, verify_mount=False)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def inspect(self) -> dict:
        return self.boundary.inspect(str(self.identity_path))

    def test_01_empty_cgroup_is_proven_absence(self):
        evidence = self.inspect()
        self.assertTrue(evidence["identity_observed"], evidence)
        self.assertEqual("OBSERVED", evidence["boundary"]["status"])
        self.assertEqual("OBSERVED", evidence["process_scan"]["status"])
        self.assertEqual("ABSENCE_PROVEN",
                         evidence["process_scan"]["finding"])
        self.assertEqual([], evidence["survivor_pids"])
        self.assertEqual([], evidence["process_scan"]["insufficient_evidence"])

    def test_02_any_member_is_reported_as_survivor(self):
        (self.group / "cgroup.procs").write_text("1234\n1235\n",
                                                  encoding="ascii")
        (self.group / "cgroup.events").write_text("populated 1\nfrozen 0\n",
                                                   encoding="ascii")
        evidence = self.inspect()
        self.assertEqual("OBSERVED", evidence["process_scan"]["status"])
        self.assertEqual("PROCESS_SURVIVOR",
                         evidence["process_scan"]["finding"])
        self.assertEqual([1234, 1235], evidence["survivor_pids"])

    def test_03_missing_boundary_is_unavailable(self):
        self.group.rename(self.root / "removed")
        evidence = self.inspect()
        self.assertEqual("UNAVAILABLE", evidence["boundary"]["status"])
        self.assertEqual("UNAVAILABLE", evidence["process_scan"]["status"])
        self.assertEqual("BOUNDARY_UNAVAILABLE",
                         evidence["process_scan"]["finding"])
        self.assertIsNone(evidence["survivor_pids"])

    def test_04_malformed_cgroup_event_is_insufficient(self):
        (self.group / "cgroup.events").write_text("frozen 0\n",
                                                   encoding="ascii")
        evidence = self.inspect()
        self.assertEqual("UNAVAILABLE", evidence["process_scan"]["status"])
        self.assertEqual("INVALID_POPULATED_EVENT",
                         evidence["process_scan"]["insufficient_evidence"][0])

    def test_05_missing_identity_is_not_absence(self):
        self.identity_path.unlink()
        evidence = self.inspect()
        self.assertFalse(evidence["identity_observed"])
        self.assertEqual("MISSING", evidence["identity_error"])
        self.assertEqual("UNAVAILABLE", evidence["process_scan"]["status"])
        self.assertEqual("IDENTITY_UNAVAILABLE",
                         evidence["process_scan"]["finding"])

    def test_06_divergent_identity_is_not_absence(self):
        identity = json.loads(self.identity_path.read_text(encoding="utf-8"))
        identity["run_id"] = "999-1"
        self.identity_path.write_text(json.dumps(identity), encoding="utf-8")
        evidence = self.inspect()
        self.assertFalse(evidence["identity_observed"])
        self.assertEqual("RUN_ID_DIVERGENT", evidence["identity_error"])
        self.assertEqual("UNAVAILABLE", evidence["process_scan"]["status"])

    def test_07_population_pid_divergence_fails_closed(self):
        (self.group / "cgroup.events").write_text("populated 1\n",
                                                   encoding="ascii")
        evidence = self.inspect()
        self.assertEqual("UNAVAILABLE", evidence["process_scan"]["status"])
        self.assertEqual("CGROUP_MEMBERSHIP_DIVERGENT",
                         evidence["process_scan"]["finding"])
        self.assertEqual([], evidence["survivor_pids"])

    def test_08_cgroup_mount_detection_is_exact(self):
        mountinfo = (
            "31 20 0:27 / /sys/fs/cgroup rw,nosuid,nodev - "
            "cgroup2 cgroup rw\n"
            "32 20 0:28 / /sys/fs/cgroup2 rw - cgroup cgroup rw\n")
        self.assertTrue(has_cgroup2_mount(mountinfo))
        self.assertFalse(has_cgroup2_mount(
            mountinfo, mountpoint="/sys/fs/cgroup2"))
        self.assertFalse(has_cgroup2_mount("not mountinfo"))

    def test_09_run_id_is_a_path_component_not_path_input(self):
        self.assertEqual("coord-ops-p9-777-1", boundary_name(RUN_ID))
        for invalid in ("../777-1", "777/1", "777-0", ""):
            with self.subTest(invalid=invalid):
                with self.assertRaises(BoundaryError):
                    boundary_name(invalid)

    def test_10_workflow_uses_dedicated_boundary_without_global_scan(self):
        workflow_path = (Path(__file__).resolve().parents[2] /
                         ".github/workflows/coord-ops-p9.yml")
        workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["p9-disposable"]["steps"]
        names = [step.get("name", "") for step in steps]
        prepare = names.index("Preflight cgroup v2 dedicada (runner somente)")
        probe_preflight = names.index(
            "Preflight unshare, mount e UID efetivo (sem piloto)")
        execute = names.index(
            "Executar wrapper na árvore isolada (opt-in)")
        cleanup = names.index("Limpeza independente da árvore")
        verify = names.index("Pós-verificação externa no runner (H13 BLOCKED)")
        upload = names.index("Publicar pós-verificação externa")
        result = names.index("Resultado final (PASS/BLOCKED/FAIL)")
        self.assertLess(prepare, execute)
        self.assertLess(prepare, probe_preflight)
        self.assertLess(probe_preflight, execute)
        self.assertLess(execute, cleanup)
        self.assertLess(cleanup, verify)
        self.assertLess(verify, upload)
        self.assertLess(upload, result)
        run_text = "\n".join(step.get("run", "") for step in steps)
        self.assertIn("coord_ops_p9_runner_boundary.py", run_text)
        self.assertIn("attach --", run_text)
        self.assertIn("probe-preflight", run_text)
        self.assertNotIn('os.listdir("/proc")', run_text)
        self.assertNotIn('open(f"/proc/{entry}/environ"', run_text)
        handoff_path = (Path(__file__).resolve().parents[2] /
                        "docs/operations/coord-ops-p9-p99-final-preflight.md")
        handoff = handoff_path.read_text(encoding="utf-8")
        self.assertIn('scan.get("finding") == "ABSENCE_PROVEN"', handoff)
        self.assertIn('boundary.get("backend") == "cgroup-v2"', handoff)
        with tempfile.TemporaryDirectory(prefix="p9-probe-preflight-") as td:
            fake_run = unittest.mock.Mock(return_value=unittest.mock.Mock(
                returncode=32, stdout="",
                stderr=("P9_PROBE_STAGE=mount_passwd\n"
                        "mount: " + td + "/passwd: permission denied\n")))
            with patch.object(runner_boundary.subprocess, "run", fake_run):
                preflight = runner_boundary.probe_preflight(
                    td, RUN_ID, require_root=False)
            self.assertEqual("UNAVAILABLE", preflight["status"])
            self.assertEqual(32, preflight["returncode"])
            self.assertEqual("mount_passwd", preflight["stage"])
            self.assertNotIn(td, preflight["stderr_sanitized"])
            command = fake_run.call_args.args[0]
            inner_script = command[command.index("-c") + 1]
            self.assertLess(inner_script.index("mount_passwd"),
                            inner_script.index("mount_group"))
            self.assertLess(inner_script.index("mount_group"),
                            inner_script.index("uid_transition"))
            self.assertLess(inner_script.index("uid_transition"),
                            inner_script.index("identity_probe_execution"))
            shell_check = subprocess.run(
                ["/bin/sh", "-n", "-c", inner_script],
                capture_output=True, text=True, check=False)
            self.assertEqual(0, shell_check.returncode, shell_check.stderr)
            denied = unittest.mock.Mock(return_value=unittest.mock.Mock(
                returncode=1, stdout="",
                stderr="unshare: unshare failed: Operation not permitted\n"))
            with patch.object(runner_boundary.subprocess, "run", denied):
                unavailable = runner_boundary.probe_preflight(
                    td, RUN_ID, require_root=False)
            self.assertEqual("UNAVAILABLE", unavailable["status"])
            self.assertEqual("unshare_mount_namespace",
                             unavailable["stage"])
            self.assertEqual(1, unavailable["returncode"])
            self.assertIn("Operation not permitted",
                          unavailable["stderr_sanitized"])

    def test_11_membership_does_not_depend_on_markers_or_sid_pgid(self):
        evidence = classify_membership(
            pids=[55, 91], populated=1, identity_error=None)
        self.assertEqual("PROCESS_SURVIVOR", evidence["finding"])
        self.assertEqual([55, 91], evidence["survivor_pids"])
        self.assertEqual([], evidence["insufficient_evidence"])

    def test_12_prepare_creates_only_private_cgroup_without_controllers(self):
        boundary = RunnerBoundary(
            "888-1", cgroup_root=str(self.root),
            require_root=False, verify_mount=False)

        def virtual_files():
            paths = (
                boundary.path / "cgroup.procs",
                boundary.path / "cgroup.events",
                boundary.path / "cgroup.kill",
            )
            for path, value in (
                (paths[0], ""), (paths[1], "populated 0\nfrozen 0\n"),
                (paths[2], ""),
            ):
                path.write_text(value, encoding="ascii")
            return paths

        with patch.object(boundary, "_files", side_effect=virtual_files), \
                patch.object(boundary, "_preflight_attach") as attach:
            result = boundary.prepare()
        self.assertEqual("OBSERVED", result["status"])
        self.assertEqual("EMPTY_PRIVATE_CGROUP_READY", result["finding"])
        self.assertEqual("0o700", result["mode"])
        self.assertFalse(result["controllers_enabled"])
        self.assertFalse(result["role_privileges_changed"])
        attach.assert_called_once()

    def test_13_launcher_attaches_before_exec_without_running_command(self):
        class ExecSentinel(Exception):
            pass

        with patch.object(runner_boundary.os, "execvpe",
                          side_effect=ExecSentinel) as execvpe:
            with self.assertRaises(ExecSentinel):
                self.boundary.attach_and_exec(["/usr/bin/true"])
        self.assertEqual(
            str(os.getpid()),
            (self.group / "cgroup.procs").read_text(encoding="ascii"))
        execvpe.assert_called_once()
        self.assertEqual("/usr/bin/true", execvpe.call_args.args[0])

    def test_14_termination_reports_survivor_and_refuses_removal(self):
        (self.group / "cgroup.procs").write_text("99\n", encoding="ascii")
        (self.group / "cgroup.events").write_text("populated 1\n",
                                                   encoding="ascii")
        result = self.boundary.terminate(timeout=0)
        self.assertEqual("PROCESS_SURVIVOR", result["finding"])
        self.assertEqual([99], result["survivor_pids"])
        removal = self.boundary.remove()
        self.assertEqual("UNAVAILABLE", removal["status"])
        self.assertEqual("BOUNDARY_NOT_REMOVED", removal["finding"])
        self.assertTrue(self.group.is_dir())

    def test_15_handoff_classifier_requires_observed_cgroup_absence(self):
        handoff_path = (Path(__file__).resolve().parents[2] /
                        "docs/operations/coord-ops-p9-p99-final-preflight.md")
        handoff = handoff_path.read_text(encoding="utf-8")
        sources = re.findall(r"<<'PY'\n(.*?)\nPY", handoff, re.DOTALL)
        classifier = next(
            source for source in sources
            if "dedicated_cgroup_boundary" in source)
        evidence_dir = self.root / "classifier"
        evidence_dir.mkdir()
        common = {
            "p9-result.json.sanitized": {
                "result": "BLOCKED", "exit_code": 2,
            },
            "p9-wrapper-summary.json.sanitized": {"overall": "BLOCKED"},
        }
        for filename, value in common.items():
            (evidence_dir / filename).write_text(
                json.dumps(value), encoding="utf-8")
        verify = {
            "run_id": RUN_ID,
            "work_root_matches_run_id": True,
            "h13": "BLOCKED",
            "identity_observed": True,
            "boundary": {"backend": "cgroup-v2", "status": "OBSERVED"},
            "survivor_pids": [],
            "process_scan": {
                "backend": "cgroup-v2", "status": "OBSERVED",
                "finding": "ABSENCE_PROVEN",
                "insufficient_evidence": [],
            },
            "paths_removed": {
                "work_root": True, "home": True, "tmp": True,
            },
        }
        verify_path = evidence_dir / "p9-external-verify.json.sanitized"
        verify_path.write_text(json.dumps(verify), encoding="utf-8")

        def classify() -> subprocess.CompletedProcess:
            return subprocess.run(
                [sys.executable, "-c", classifier, str(evidence_dir), RUN_ID],
                capture_output=True, text=True, check=False)

        accepted = classify()
        self.assertEqual(0, accepted.returncode, accepted.stderr)
        self.assertIn("CLASS=BLOCKED", accepted.stdout)
        verify["boundary"]["status"] = "UNAVAILABLE"
        verify_path.write_text(json.dumps(verify), encoding="utf-8")
        rejected = classify()
        self.assertNotEqual(0, rejected.returncode)
        self.assertIn("INVALIDO dedicated_cgroup_boundary",
                      rejected.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
