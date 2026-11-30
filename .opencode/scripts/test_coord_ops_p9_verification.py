#!/usr/bin/env python3
"""COORD-OPS/P9.19 — teste da sequência operacional completa de F4.

Não é certificação de runner real: reproduz, com /proc e arquivos falsos, a
ordem exata do job (sanitizar → publicar → limpar $OUT → pós-verificar →
classificar), executando o código real extraído do workflow e do handoff.
"""
from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WORKFLOW = os.path.join(REPO, ".github", "workflows", "coord-ops-p9.yml")
HANDOFF = os.path.join(REPO, "docs", "operations",
                       "coord-ops-p9-p99-final-preflight.md")
RUN_ID = "777-1"
MARK = b"COORD_P9_RUN_ID=777-1\x00"
VERIFIER = 9000
SUDO_PARENT = 8999
STEP_SHELL = 8998


def _sources() -> tuple[str, str]:
    with open(WORKFLOW, encoding="utf-8") as handle:
        workflow = yaml.safe_load(handle)
    step = next(s for s in workflow["jobs"]["p9-disposable"]["steps"]
                if "Pós-verificação" in s.get("name", ""))
    verify = re.search(r"<<'PY'\n(.*?)\nPY", step["run"], re.S).group(1)
    with open(HANDOFF, encoding="utf-8") as handle:
        handoff = handle.read()
    classify = next(s for s in re.findall(r"<<'PY'\n(.*?)\nPY", handoff, re.S)
                    if "paths_removed" in s)
    return verify, classify


def stat(pid: int, ppid: int = 0, pgrp: int = 0, session: int = 0,
         comm: bytes = b"x") -> bytes:
    return f"{pid} ({comm.decode()}) S {ppid} {pgrp} {session}".encode()


class SequenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.verify_src, self.classify_src = _sources()
        self.tmp = tempfile.TemporaryDirectory(prefix="p9-seq-")
        self.root = self.tmp.name
        self.out = os.path.join(self.root, "out")
        self.runner_temp = os.path.join(self.root, "runner-temp")
        self.work_root = "/tmp/coord-trust-p9-" + RUN_ID
        for path in (self.out, self.runner_temp, self.work_root):
            os.makedirs(path, exist_ok=True)
        self.identity_path = os.path.join(
            self.runner_temp, f"coord-ops-p9-identity-{RUN_ID}.json")
        self.table: dict[int, dict[str, object]] = {}
        self.identity: object = {
            "schema": "BT-COORD-P9-PROCESS-IDENTITY-V1",
            "run_id": RUN_ID, "pid": 700, "pgid": 900, "sid": 900,
        }
        self.cleanup_done = False

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add(self, pid: int, *, environ: object = b"", cmdline: object = b"",
            st: object = None) -> None:
        self.table[pid] = {
            "environ": environ,
            "cmdline": cmdline,
            "stat": st if st is not None else stat(pid),
        }

    def _proc(self, pid: int, kind: str) -> bytes:
        value = self.table.get(pid, {}).get(kind, b"")
        if isinstance(value, Exception):
            raise value
        return value

    def _run_verify(self) -> dict:
        fake_os = types.ModuleType("os")
        fake_os.getpid = lambda: VERIFIER
        fake_os.getppid = lambda: SUDO_PARENT
        fake_os.listdir = lambda p: (
            [str(p) for p in sorted(self.table)] if p == "/proc" else [])
        fake_os.lstat = lambda p: (_ for _ in ()).throw(FileNotFoundError(p))
        fake_os.path = types.SimpleNamespace(join=os.path.join,
                                             isfile=os.path.isfile)
        fake_os.chmod = lambda p, mode: None
        real_open = builtins.open
        self.add(SUDO_PARENT, st=stat(SUDO_PARENT, ppid=STEP_SHELL))

        def fake_open(path, mode="r", *args, **kwargs):
            match = re.match(r"/proc/(\d+)/(environ|cmdline|stat)$", str(path))
            if match:
                return io.BytesIO(self._proc(int(match.group(1)),
                                             match.group(2)))
            return real_open(path, mode, *args, **kwargs)

        old_os, old_open, old_argv = (sys.modules.get("os"), builtins.open,
                                      sys.argv)
        sys.modules["os"], builtins.open = fake_os, fake_open
        sys.argv = ["python3", RUN_ID, self.work_root, self.out,
                    self.runner_temp]
        try:
            with contextlib.redirect_stdout(io.StringIO()) as stream:
                exec(compile(self.verify_src, "<verify>", "exec"),
                     {"__name__": "__main__"})
            self.assertIn("P9-EXTERNAL-SURVIVORS=", stream.getvalue())
        finally:
            sys.argv, sys.modules["os"], builtins.open = (
                old_argv, old_os, old_open)
        with real_open(os.path.join(
                self.out, "p9-external-verify.json.sanitized"),
                encoding="utf-8") as handle:
            return json.load(handle)

    def _run_classify(self) -> tuple[str, str]:
        artifacts = {
            "p9-result.json.sanitized": {"result": "BLOCKED", "exit_code": 2},
            "p9-wrapper-summary.json.sanitized": {"overall": "BLOCKED"},
        }
        for name, value in artifacts.items():
            with open(os.path.join(self.out, name), "w", encoding="utf-8") as fh:
                json.dump(value, fh)
        old_argv = sys.argv
        sys.argv = ["classify", self.out, RUN_ID]
        stream = io.StringIO()
        outcome = ("OK", "")
        try:
            with contextlib.redirect_stdout(stream):
                exec(compile(self.classify_src, "<classify>", "exec"),
                     {"__name__": "__main__"})
        except SystemExit as exc:
            outcome = ("EXIT", str(exc))
        finally:
            sys.argv = old_argv
        return outcome[0], (stream.getvalue().strip() or outcome[1])

    def sequence(self) -> tuple[dict, str, str]:
        # 1) preparação + 2) identidade (fora de $OUT)
        if self.identity is not None:
            with open(self.identity_path, "w", encoding="utf-8") as handle:
                json.dump(self.identity, handle)
        # 3) execução: tabela de processos já preparada pelo caso de teste
        # 4) sanitização: artefatos de resultado/wrapper
        # 5) limpeza: $OUT é apagado; identidade sobrevive em runner_temp
        shutil.rmtree(self.out)
        os.makedirs(self.out)
        self.cleanup_done = True
        # 6) pós-verificação e 7) classificação
        evidence = self._run_verify()
        state, text = self._run_classify()
        return evidence, state, text

    def test_01_identity_survives_cleanup(self):
        self.add(10)
        evidence, state, text = self.sequence()
        self.assertTrue(evidence["process_scan"]["identity_observed"], evidence)
        self.assertEqual(state, "OK", text)
        self.assertIn("CLASS=BLOCKED", text)

    def test_02_reparented_descendant(self):
        self.add(200, environ=MARK, st=stat(200, pgrp=900, session=900))
        self.add(201, cmdline=b"python3 child-without-marker",
                 st=stat(201, ppid=1, pgrp=900, session=900))
        evidence, _, _ = self.sequence()
        self.assertIn(201, evidence["survivor_pids"], evidence)

    def test_03_process_changing_session(self):
        self.add(300, environ=MARK, st=stat(300, pgrp=111, session=111))
        self.add(301, cmdline=b"python3 coord_ops_p9_wrapper.py",
                 st=stat(301, pgrp=222, session=222))
        evidence, _, _ = self.sequence()
        self.assertIn(300, evidence["survivor_pids"])
        self.assertIn(301, evidence["survivor_pids"])

    def test_04_insufficient_evidence(self):
        self.add(400, environ=PermissionError(), cmdline=PermissionError(),
                 st=PermissionError())
        evidence, state, text = self.sequence()
        self.assertIn(400, evidence["process_scan"]["insufficient_evidence_pids"])
        self.assertEqual(evidence["process_scan"]["status"], "UNAVAILABLE")
        self.assertEqual(state, "EXIT", text)

    def test_05_verifier_excluded(self):
        self.add(10)
        evidence, state, text = self.sequence()
        for pid in (VERIFIER, SUDO_PARENT, STEP_SHELL):
            self.assertNotIn(pid, evidence["survivor_pids"])
        self.assertEqual(evidence["survivor_pids"], [], evidence)
        self.assertEqual(evidence["process_scan"]["status"], "OBSERVED")
        self.assertEqual(state, "OK", text)

    def test_06_real_survivor_detected(self):
        self.add(500, environ=MARK, st=stat(500, pgrp=10, session=10))
        evidence, state, text = self.sequence()
        self.assertIn(500, evidence["survivor_pids"])
        self.assertIn("INVALIDO survivor_pids", text)
        self.assertEqual(state, "EXIT")

    def test_07_legitimate_absence(self):
        self.add(10, cmdline=b"python3 /usr/bin/systemd",
                 st=stat(10, pgrp=10, session=10))
        self.add(2, cmdline=b"", st=stat(2, pgrp=0, session=0))
        evidence, state, text = self.sequence()
        self.assertEqual(evidence["survivor_pids"], [], evidence)
        self.assertEqual(evidence["process_scan"]["status"], "OBSERVED")
        self.assertEqual(state, "OK", text)

    def test_08_identity_missing(self):
        self.identity = None
        self.add(10)
        evidence, state, text = self.sequence()
        self.assertFalse(evidence["process_scan"]["identity_observed"])
        self.assertEqual(evidence["process_scan"]["identity_error"], "MISSING")
        self.assertEqual(evidence["process_scan"]["status"], "UNAVAILABLE")
        self.assertEqual(state, "EXIT", text)

    def test_09_identity_adulterated(self):
        self.identity = dict(self.identity, run_id="999-1")
        self.add(10)
        evidence, state, text = self.sequence()
        self.assertFalse(evidence["process_scan"]["identity_observed"])
        self.assertEqual(evidence["process_scan"]["identity_error"],
                         "RUN_ID_DIVERGENT")
        self.assertEqual(evidence["process_scan"]["status"], "UNAVAILABLE")
        self.assertEqual(state, "EXIT", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
