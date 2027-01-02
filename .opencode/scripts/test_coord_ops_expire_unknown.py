#!/usr/bin/env python3
"""Testes host-only da expiração segura de UNKNOWN (S2)."""
from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_ops as ops  # noqa: E402

NOW = datetime.datetime(2027, 1, 2, 15, 0, tzinfo=datetime.timezone.utc)
OLD = (NOW - datetime.timedelta(hours=5)).isoformat().replace("+00:00", "Z")
RECENT = (NOW - datetime.timedelta(minutes=5)).isoformat().replace("+00:00", "Z")


class FakeClient:
    def __init__(self, messages=None, status=200):
        self.messages = messages if messages is not None else []
        self.status = status
        self.paths = []

    def request(self, method, path, body=None):
        self.paths.append((method, path))
        if "/permission" in path:
            return self.status, {"data": []}
        if "/message" in path:
            return self.status, {"data": self.messages}
        return self.status, {"data": {
            "id": "ses_x", "agent": "A",
            "model": {"providerID": "opencode", "id": "hy4-flash-free"},
            "permissions": [], "time": {"updated": OLD},
        }}


def make_state(root: Path, *, state="UNKNOWN", updated=OLD,
               known=True, changed=None, permissions=0, session="ses_x"
               ) -> dict:
    (root / "dispatcher").mkdir(parents=True, exist_ok=True)
    (root / "results").mkdir(exist_ok=True)
    (root / "worktrees").mkdir(exist_ok=True)
    (root / "approvals.jsonl").write_text("", encoding="utf-8")
    (root / "worktrees" / "seat-leases.json").write_text(json.dumps({
        "worker-1": {"cycle_id": "C-STALE", "worktree": str(root),
                     "created_at": OLD}}), encoding="utf-8")
    mission = {
        "mission_id": "M-STALE", "agent": "A", "state": state,
        "task_type": "diagnostico-produto", "scope": "teste S2",
        "instructions": "teste S2", "authorization_reference": "s2-test",
        "attempt": 1, "session_id": session, "worktree": str(root),
        "dispatched_at": OLD, "updated_at": updated,
        "worktree_status_known": known,
        "changed_files": [] if changed is None else changed,
        "pending_permissions": permissions,
        "coordinator": {"cycle_id": "C-STALE", "item_id": "AUTO-16"},
    }
    data = {"missions": {"M-STALE": mission}, "evaluations": [],
            "model_limits": {}}
    (root / "dispatcher" / "state.json").write_text(
        json.dumps(data), encoding="utf-8")
    return data


def read_state(root: Path) -> dict:
    return json.loads((root / "dispatcher" / "state.json").read_text(
        encoding="utf-8"))


class TimestampTest(unittest.TestCase):
    def test_fontes_de_timestamp_e_limiar(self):
        rec = {"state": "UNKNOWN", "evidence_final": {
            "time": {"updated": RECENT}}, "dispatched_at": OLD}
        self.assertIsNone(ops.stale_seconds_for_record(
            rec, now=NOW.timestamp(), stale_after_seconds=10800))
        self.assertIsNone(ops.stale_seconds_for_record(
            rec, now=NOW.timestamp(), stale_after_seconds=0))
        rec["evidence_final"]["time"]["updated"] = OLD
        self.assertEqual(ops.stale_seconds_for_record(
            rec, now=NOW.timestamp(), stale_after_seconds=10800), 18000)
        rec["evidence_final"] = {}
        self.assertIsNone(ops.stale_seconds_for_record(
            {"state": "UNKNOWN"}, now=NOW.timestamp()))
        self.assertIsNone(ops.stale_seconds_for_record(
            {"state": "RUNNING", "dispatched_at": OLD},
            now=NOW.timestamp()))


class ExpireUnknownTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        make_state(self.root)

    def test_dry_run_nao_muta_estado(self):
        before = (self.root / "dispatcher" / "state.json").read_bytes()
        result = ops.expire_unknown_safe(
            self.root, "M-STALE", dry_run=True, client=FakeClient(),
            now=NOW.timestamp())
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["action"], "close")
        self.assertEqual(result["posts"], 0)
        self.assertEqual(result["stale_seconds"], 18000)
        self.assertEqual(
            (self.root / "dispatcher" / "state.json").read_bytes(), before)
        self.assertEqual((self.root / "approvals.jsonl").read_text(), "")

    def test_apply_sem_resultado_fecha_closed_unknown_e_libera_wip(self):
        result = ops.expire_unknown_safe(
            self.root, "M-STALE", dry_run=False,
            authorized_by="Guilherme", client=FakeClient(),
            now=NOW.timestamp())
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "CLOSED_UNKNOWN")
        self.assertEqual(result["posts"], 0)
        record = read_state(self.root)["missions"]["M-STALE"]
        self.assertEqual(record["state"], "CLOSED_UNKNOWN")
        self.assertEqual(
            record["closure"]["reason"],
            "expiração segura: sem resultado após reconciliação")
        self.assertTrue(record["closure"]["read_only_reconciliation"])
        leases = json.loads((self.root / "worktrees" / "seat-leases.json")
                            .read_text())
        self.assertEqual(leases, {})
        audit = [json.loads(ln) for ln in (self.root / "approvals.jsonl")
                 .read_text().splitlines() if ln.strip()]
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["action"], "expire_unknown_safe")
        self.assertEqual(audit[0]["authorized_by"], "Guilherme")
        self.assertEqual(audit[0]["posts"], 0)
        # idempotente: segunda chamada não duplica auditoria nem muta estado
        again = ops.expire_unknown_safe(
            self.root, "M-STALE", dry_run=False,
            authorized_by="Guilherme", client=FakeClient(),
            now=NOW.timestamp())
        self.assertTrue(again["ok"])
        self.assertEqual(
            len([ln for ln in (self.root / "approvals.jsonl")
                 .read_text().splitlines() if ln.strip()]), 1)

    def test_resultado_encontrado_fecha_completed(self):
        messages = [{"id": "msg_1", "type": "assistant", "content": [
            {"type": "text",
             "text": "RESULTADO M-STALE — Veredito: APROVADO\nok"}]}]
        result = ops.expire_unknown_safe(
            self.root, "M-STALE", dry_run=False,
            authorized_by="Guilherme", client=FakeClient(messages),
            now=NOW.timestamp())
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "COMPLETED")
        record = read_state(self.root)["missions"]["M-STALE"]
        self.assertEqual(record["state"], "COMPLETED")
        self.assertTrue(record.get("result_file"))
        self.assertTrue(record.get("result_sha256"))
        self.assertEqual(result["posts"], 0)

    def test_worktree_suja_ou_desconhecida_mantem_unknown(self):
        for kwargs in ({"known": False}, {"changed": ["src/A.kt"]},
                       {"permissions": 1}):
            root = Path(self.tmp.name) / f"case-{kwargs}"
            make_state(root, **kwargs)
            before = (root / "dispatcher" / "state.json").read_bytes()
            result = ops.expire_unknown_safe(
                root, "M-STALE", dry_run=False,
                authorized_by="Guilherme", client=FakeClient(),
                now=NOW.timestamp())
            self.assertFalse(result["ok"], kwargs)
            self.assertTrue(result.get("keep_unknown"), kwargs)
            self.assertEqual(
                (root / "dispatcher" / "state.json").read_bytes(), before)

    def test_sem_cliente_com_sessao_falha_fechado(self):
        result = ops.expire_unknown_safe(
            self.root, "M-STALE", dry_run=False,
            authorized_by="Guilherme", client=None, now=NOW.timestamp())
        self.assertFalse(result["ok"])
        self.assertIn("reconciliação", result["reason"])
        self.assertEqual(read_state(self.root)["missions"]["M-STALE"]
                         ["state"], "UNKNOWN")

    def test_invariantes_active_states_e_archive(self):
        self.assertIn("UNKNOWN", disp.ACTIVE_STATES)
        self.assertIn("RESULT_NOT_OBSERVED", disp.ACTIVE_STATES)
        # archive continua recusando UNKNOWN com sessão
        (self.root / "queue").mkdir(exist_ok=True)
        (self.root / "queue-arquivo").mkdir(exist_ok=True)
        (self.root / "queue" / "001.json").write_text(json.dumps(
            {"mission_id": "M-STALE", "instructions": "x"}),
            encoding="utf-8")
        outcome = ops.archive_artifacts(self.root, dry_run=True)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["candidates"], [])

    def test_cli_dry_run_padrao(self):
        import subprocess
        proc = subprocess.run(
            [sys.executable, str(Path(ops.__file__).resolve()),
             "--state", str(self.root), "expire-unknown",
             "--mission", "M-STALE"],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["action"], "close")
        self.assertEqual(read_state(self.root)["missions"]["M-STALE"]
                         ["state"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
