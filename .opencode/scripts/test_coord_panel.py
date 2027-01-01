#!/usr/bin/env python3
"""Testes do painel somente leitura (Fase 5, corte 1)."""
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import coord_panel  # noqa: E402


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        (self.root / "dispatcher").mkdir()
        (self.root / "queue").mkdir()
        (self.root / "proposals").mkdir()
        (self.root / "escalations").mkdir()
        (self.root / "results").mkdir()
        (self.root / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-X-001": {
                    "state": "MODEL_LIMITED", "agent": "A", "attempt": 3,
                    "model": {"ref": "openrouter/exemplo:free"},
                    "block_reason": "teto de tentativas",
                    "result_file": None,
                },
            },
            "evaluations": [{
                "mission_id": "MISS-X-001", "cost": 0,
                "cost_category": "free", "tokens": {"input": 700, "output": 300},
                "finished_at": __import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc).isoformat(),
            }],
        }))
        (self.root / "dispatcher" / "auto.json").write_text(
            json.dumps({"max_missions_per_day": 20}))
        (self.root / "proposals" / "pronto-para-pr-X.json").write_text(
            json.dumps({"action": "pronto_para_pr"}))
        (self.root / "escalations" / "escalate-1.json").write_text(
            json.dumps({"reason": "pronto_para_merge",
                        "pr_url": "https://example.invalid/pr/1"}))
        (self.root / "results" / "MISS-X-001.md").write_text(
            "# Resultado\n\nRESULTADO MISS-X-001 — Veredito: APROVADO\n")
        from unittest import mock
        self._pr_patch = mock.patch.object(
            coord_panel, "_pr_state", return_value="open")
        self._pr_patch.start()
        self.addCleanup(self._pr_patch.stop)
        # hermético: não consulta gh/rede para PRs abertos reais
        self._open_prs_patch = mock.patch.object(
            coord_panel, "_open_prs", return_value=[])
        self._open_prs_patch.start()
        self.addCleanup(self._open_prs_patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_reads_existing_state(self):
        snap = coord_panel.snapshot(self.root)
        self.assertFalse(snap["paused"])
        self.assertEqual(snap["missions"][0]["state"], "MODEL_LIMITED")
        self.assertEqual(snap["missions"][0]["model"],
                         "openrouter/exemplo:free")
        self.assertEqual(snap["usage"]["missions"], 1)
        self.assertEqual(snap["usage"]["tokens"], 1000)
        self.assertEqual(snap["auto_config"]["max_missions_per_day"], 20)
        self.assertEqual(len(snap["proposals"]), 1)
        self.assertEqual(len(snap["escalations"]), 1)
        self.assertIn("APROVADO", snap["results"][0]["verdict_line"])

    def test_snapshot_empty_state_dir(self):
        snap = coord_panel.snapshot(self.root / "inexistente")
        self.assertEqual(snap["missions"], [])
        self.assertEqual(snap["queue"], [])

    def test_render_escapes_and_shows_sections(self):
        page = coord_panel.render(coord_panel.snapshot(self.root))
        self.assertIn("painel de aprovação", page)
        self.assertIn("MODEL_LIMITED", page)
        # plurais padronizados no painel; sem seção "PRs abertos" solta
        self.assertNotIn('<h2 id="prs-title">PRs abertos', page)
        self.assertIn('data-region="prs"', page)




class ControlsTest(unittest.TestCase):
    def test_pause_resume_queue_and_resume_mission_uses_dispatcher(self):
        import tempfile, pathlib, json
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "queue").mkdir()
            (root / "queue" / "1.json").write_text(json.dumps(
                {"mission_id": "MISS-X-001", "instructions": "x"}))
            self.assertTrue(coord_panel.set_paused(True, root)["paused"])
            self.assertTrue((root / "PAUSED").exists())
            self.assertFalse(coord_panel.set_paused(False, root)["paused"])
            (root / "dispatcher").mkdir(exist_ok=True)
            (root / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {
                    "MISS-X-001": {"mission_id": "MISS-X-001",
                                   "state": "MODEL_LIMITED",
                                   "attempt": 3, "agent": "A"},
                    "MISS-BLK-001": {"mission_id": "MISS-BLK-001",
                                     "state": "BLOCKED_LIMIT",
                                     "attempt": 3, "agent": "B"},
                    "MISS-RUN-001": {"mission_id": "MISS-RUN-001",
                                     "state": "RUNNING", "attempt": 1},
                    "MISS-DISC-001": {"mission_id": "MISS-DISC-001",
                                      "state": "DISCARDED", "attempt": 1},
                },
                "evaluations": [], "model_limits": {},
            }))
            repo_root = pathlib.Path(__file__).resolve().parents[2]
            with mock.patch.object(coord_panel.subprocess, "Popen") as popen:
                proc = mock.MagicMock()
                proc.pid = 4321
                popen.return_value = proc
                result = coord_panel.resume_mission(
                    "MISS-X-001", root, repo=repo_root)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["state"], "RESUME_STARTED")
            self.assertFalse(result["queued"])
            self.assertEqual(result["pid"], 4321)
            # Não reenfileira -R1 cego: a fila continua só com a original.
            self.assertEqual(sorted(p.name for p in (root / "queue").glob("*")),
                             ["1.json"])
            cmd = popen.call_args.args[0]
            self.assertIn("--resume-limited", cmd)
            self.assertIn("MISS-X-001", cmd)
            self.assertIn("--resume-authorized-by", cmd)
            self.assertIn("painel", cmd)
            self.assertIn(str(root / "dispatcher" / "state.json"), cmd)
            audit = [json.loads(line) for line in
                     (root / "approvals.jsonl").read_text().splitlines()
                     if line.strip()]
            self.assertEqual(audit[-1]["action"], "resume_mission")
            self.assertEqual(audit[-1]["authorized_by"], "painel")
            self.assertEqual(audit[-1]["mission_id"], "MISS-X-001")
            self.assertEqual(audit[-1]["previous_state"], "MODEL_LIMITED")
            # BLOCKED_LIMIT também é retomável pelo mesmo caminho.
            with mock.patch.object(coord_panel.subprocess, "Popen") as popen:
                popen.return_value.pid = 4322
                blocked = coord_panel.resume_mission(
                    "MISS-BLK-001", root, repo=repo_root)
            self.assertTrue(blocked["ok"])
            self.assertEqual(blocked["state"], "RESUME_STARTED")
            # PAUSED e estados não retomáveis são recusados sem spawn.
            (root / "PAUSED").write_text("pausado\n")
            with mock.patch.object(coord_panel.subprocess, "Popen") as popen:
                paused = coord_panel.resume_mission("MISS-X-001", root)
                popen.assert_not_called()
            self.assertFalse(paused["ok"])
            self.assertIn("PAUSED", paused["error"])
            (root / "PAUSED").unlink()
            for mid, state in (("MISS-RUN-001", "RUNNING"),
                               ("MISS-DISC-001", "DISCARDED")):
                with mock.patch.object(coord_panel.subprocess, "Popen") as popen:
                    refused = coord_panel.resume_mission(mid, root)
                    popen.assert_not_called()
                self.assertFalse(refused["ok"])
                self.assertIn(state, refused["error"])


class QuestionAutoAnswerPanelTest(unittest.TestCase):
    def test_snapshot_exposes_question_auto_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "dispatcher").mkdir()
            (root / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {
                    "M-OFF": {"state": "RUNNING", "agent": "A"},
                    "M-BOUND": {"state": "RUNNING", "agent": "B",
                                "question_auto_answer": "bounded"},
                },
                "evaluations": [],
            }))
            snap = coord_panel.snapshot(root)
            by_id = {m["mission_id"]: m for m in snap["missions"]}
            self.assertEqual(by_id["M-OFF"]["question_auto_answer"], "off")
            self.assertEqual(by_id["M-BOUND"]["question_auto_answer"],
                             "bounded")


class VisualPanelTest(unittest.TestCase):
    def test_scene_shows_working_and_sleeping_agents(self):
        snap = {
            "paused": False, "usage": {"missions": 3, "tokens": 10},
            "pending_queue": [], "pending_proposals": [{"file": "p.json", "data": {"mission": {"mission_id": "M3"}}}],
            "auto_config": {"workers": 2}, "coordinator_config": {},
            "escalations": [], "results": [],
            "missions": [
                {"mission_id": "M1", "state": "RUNNING", "agent": "A",
                 "attempt": 1, "model": "x", "block_reason": None,
                 "worktree": "/tmp/state/worktrees/worker-1"},
                {"mission_id": "M2", "state": "MODEL_LIMITED",
                 "agent": "B", "attempt": 3, "model": "y",
                 "block_reason": "limite",
                 "worktree": "/tmp/state/worktrees/worker-2"},
            ],
        }
        page = coord_panel.render(snap)
        self.assertIn("desk working", page)
        self.assertIn("desk sleeping", page)
        self.assertIn('data-seat="worker-1"', page)
        self.assertIn('data-seat="worker-2"', page)
        self.assertIn('id="seat-status"', page)
        self.assertIn('data-area="stations"', page)
        self.assertIn("manifest.webmanifest", page)
        self.assertIn("/api/session?mission=", coord_panel.PAGE_JS)
        self.assertIn('href="/static/panel.css?v=', page)
        self.assertIn('src="/static/panel.js?v=', page)

    def test_session_without_session_id_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = coord_panel.session_messages("X", pathlib.Path(tmp))
        self.assertFalse(result["ok"])

class PanelUxTest(unittest.TestCase):
    def _snap(self):
        return {
            "paused": False,
            "usage": {"missions": 22, "tokens": 1487395, "paid_cost": 0.0},
            "pending_queue": [],
            "pending_proposals": [{
                "file": "proposta.json",
                "data": {
                    "action": "propose",
                    "mission": {
                        "mission_id": "MISS-X-002", "agent": "A",
                        "instructions": "fazer algo", "paths": ["a.py"],
                        "scope": "somente leitura",
                    },
                    "coordinator": {"item_id": "BL-1", "stage": "revisao"},
                },
            }],
            "auto_config": {"max_missions_per_day": 80,
                            "max_tokens_per_day": 5000000,
                            "max_paid_cost_per_day": 0.5},
            "coordinator_config": {"max_missions_per_cycle": 30},
            "escalations": [],
            "open_prs": [{
                "number": 115, "title": "titulo", "url": "https://x/115",
                "ci": "🟢 verde",
            }],
            "results": [{"file": "r.md", "verdict_line": "RESULTADO APROVADO"}],
            "missions": [
                {"mission_id": f"M{i}", "state": "MODEL_LIMITED",
                 "agent": "A" if i % 2 else "B", "attempt": 1,
                 "model": "m", "block_reason": "limite do modelo",
                 "when": "2026-12-30T12:00:00+00:00", "session_id": "s"}
                for i in range(7)
            ],
        }

    def test_render_uses_new_layout_and_accessibility(self):
        page = coord_panel.render(self._snap())
        for needle in (
            'data-region="attention"', 'data-region="budget"',
            'data-region="prs"', 'aria-live="polite"',
            'role="dialog"', 'href="/static/panel.css?v=',
            'src="/static/panel.js?v=',
            '<label for="start-item">', '<label for="start-paths">',
            'Fechar PR', 'Fazer merge', 'Confirmar ação',
            'Ver outras 5 missões limitadas', 'Descartar',
            'action="/discard-mission"',
        ):
            self.assertIn(needle, page)
        self.assertIn("prefers-reduced-motion", coord_panel.PAGE_CSS)
        self.assertNotIn("location.reload", page)
        self.assertNotIn("location.reload", coord_panel.PAGE_JS)
        self.assertNotIn(">Excluir<", page)

    def test_render_escapes_untrusted_values(self):
        snap = self._snap()
        snap["missions"][0]["mission_id"] = "<script>alert(1)</script>"
        snap["missions"][0]["block_reason"] = "<img src=x onerror=1>"
        page = coord_panel.render(snap)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn("<img src=x onerror=1>", page)

    def test_render_retomar_for_blocked_limit_uses_confirm_and_toast(self):
        snap = self._snap()
        snap["missions"] = [
            {"mission_id": "M-LIM", "state": "MODEL_LIMITED",
             "agent": "A", "attempt": 3, "model": "m",
             "block_reason": "limite do modelo"},
            {"mission_id": "M-BLK", "state": "BLOCKED_LIMIT",
             "agent": "B", "attempt": 4, "model": "m",
             "block_reason": "falha zero-token repetida; retomar pelo painel"},
        ]
        page = coord_panel.render(snap)
        self.assertIn("BLOCKED_LIMIT", page)
        self.assertIn("Limite do modelo (bloqueada)", page)
        self.assertGreaterEqual(page.count('action="/resume-mission"'), 2)
        self.assertIn("reconciliar a sessão (somente leitura)", page)
        self.assertIn("reaproveitar o checkpoint", page)
        self.assertIn("renovar o teto de tentativas", page)
        self.assertIn("data-confirm=", page)
        self.assertIn("askConfirm(", coord_panel.PAGE_JS)
        self.assertIn("showToast(", coord_panel.PAGE_JS)

    def test_pt_br_formatting_helpers(self):
        self.assertEqual(coord_panel._compact_tokens(1_487_395), "1,49 mi")
        self.assertEqual(coord_panel._fmt_brl(0.5), "US$ 0,50")
        self.assertEqual(coord_panel._state_label("MODEL_LIMITED"),
                         "Limite do modelo")

    def test_result_content_reads_and_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "results").mkdir()
            (root / "results" / "M1.md").write_text(
                "RESULTADO M1 — Veredito: APROVADO\n", encoding="utf-8")
            ok = coord_panel.result_content("M1.md", root)
            self.assertTrue(ok["ok"])
            self.assertIn("APROVADO", ok["text"])
            self.assertFalse(coord_panel.result_content("../state.json", root)["ok"])
            self.assertFalse(coord_panel.result_content("/etc/passwd", root)["ok"])
            self.assertFalse(coord_panel.result_content("nao-existe.md", root)["ok"])

    def test_render_result_viewer_actions(self):
        snap = self._snap()
        snap["missions"][0]["result_file"] = "/tmp/resultados/M1.md"
        snap["escalations"] = [{
            "file": "esc.json",
            "data": {"reason": "pronto_para_merge",
                     "pr_url": "https://example.invalid/pr/9"},
        }]
        page = coord_panel.render(snap)
        self.assertIn('id="result-panel"', page)
        self.assertIn('/api/result?file=', coord_panel.PAGE_JS)
        self.assertIn("Escalações pendentes", page)
        self.assertIn("Fazer merge", page)
        self.assertIn('data-lazy-fragment="ops"', page)
        ops_body = coord_panel._ops_drawer_body_html(snap, project={
            "id": "better-talker", "name": "Better Talker",
            "repo_path": str(coord_panel.REPO), "state_dir": str(coord_panel.STATE_DIR)})
        self.assertIn('data-result-file="r.md"', ops_body)
        self.assertIn('data-result-file="M1.md"', ops_body)

    def test_agent_animation_idle_render_after_completed(self):
        old_limited = {"mission_id": "MISS-OLD-LIM", "state": "MODEL_LIMITED",
                       "agent": "A", "attempt": 3, "model": "m"}
        completed = {"mission_id": "MISS-NEW-OK", "state": "COMPLETED",
                     "agent": "A", "attempt": 1, "model": "m"}
        page = coord_panel.render({
            "paused": False, "usage": {}, "pending_queue": [],
            "pending_proposals": [], "auto_config": {"workers": 2},
            "coordinator_config": {}, "escalations": [],
            "open_prs": [], "results": [],
            "missions": [completed, old_limited],
        })
        self.assertIn('data-seat="worker-1"', page)
        self.assertIn("avatar worker-doll idle", page)
        self.assertIn("Ocioso", page)
        self.assertNotIn('data-agent="A"', page)

    def test_scene_state_endpoint_uses_current_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "dispatcher").mkdir()
            (root / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "workers": 2,
                "max_missions_per_day": 10, "max_tokens_per_day": 5000,
                "max_paid_cost_per_day": 0,
            }))
            (root / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {
                    "MISS-OLD-LIM": {
                        "state": "MODEL_LIMITED", "agent": "A",
                        "worktree": str(root / "worktrees" / "worker-1"),
                        "dispatched_at": "2026-12-29T10:00:00+00:00",
                    },
                    "MISS-NEW-OK": {
                        "state": "COMPLETED", "agent": "A",
                        "worktree": str(root / "worktrees" / "worker-1"),
                        "finished_at": "2026-12-30T10:00:00+00:00",
                    },
                    "MISS-RUN-B": {
                        "state": "RUNNING", "agent": "B",
                        "worktree": str(root / "worktrees" / "worker-2"),
                        "dispatched_at": "2026-12-30T10:05:00+00:00",
                    },
                },
            }))
            scene = coord_panel._scene_state(root)
            by_id = {seat["id"]: seat for seat in scene["seats"]}
            self.assertEqual(set(by_id), {"worker-1", "worker-2"})
            self.assertEqual(by_id["worker-1"]["state"], "idle")
            self.assertEqual(by_id["worker-2"]["state"], "working")
            self.assertEqual(scene["lighting"], "on")
            self.assertEqual(
                [area["id"] for area in scene["areas"]],
                ["stations", "decisions", "infra", "archive"])
            self.assertIn("/api/scene?project=", coord_panel.PAGE_JS)

    def test_seat_key_requires_worktrees_root(self):
        self.assertEqual(coord_panel._seat_key(
            "/tmp/state/worktrees/worker-1"), "worker-1")
        self.assertIsNone(coord_panel._seat_key(
            "/tmp/fake/worker-1"))
        self.assertIsNone(coord_panel._seat_key(
            "/tmp/state/worktrees/other"))

    def test_action_messages_are_specific(self):
        self.assertEqual(coord_panel.action_message(
            "/pause", {"ok": True}, {}), "Fila pausada.")
        self.assertEqual(coord_panel.action_message(
            "/merge", {"ok": True, "merged": 115}, {}),
            "PR #115 mergeado.")
        msg = coord_panel.action_message(
            "/merge", {"ok": False, "error": "checks não estão verdes"}, {})
        self.assertIn("checks não estão verdes", msg)
        self.assertIn("merge", msg)
        resume_msg = coord_panel.action_message(
            "/resume-mission", {"ok": True, "mission_id": "M-LIM"}, {})
        self.assertIn("Retomada da missão M-LIM iniciada", resume_msg)
        self.assertIn("reconciliação", resume_msg)
        self.assertIn("checkpoint", resume_msg)


class MultiProjectTest(unittest.TestCase):
    def _make_config(self, root):
        state = root / "state-bt"
        (state / "dispatcher").mkdir(parents=True)
        (state / "dispatcher" / "auto.json").write_text(
            json.dumps({"enabled": True, "workers": 2}))
        (state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-RUN": {"state": "RUNNING", "agent": "A", "attempt": 1,
                             "model": {"ref": "m#high"},
                             "worktree": str(root / "state" / "worktrees" / "worker-1"),
                             "dispatched_at": "2026-12-30T12:00:00+00:00",
                             "session_id": "ses_x"},
                "MISS-LIM": {"state": "MODEL_LIMITED", "agent": "B",
                             "attempt": 2, "block_reason": "limite",
                             "worktree": str(root / "state" / "worktrees" / "worker-2"),
                             "finished_at": "2026-12-29T12:00:00+00:00"},
            },
            "evaluations": [],
        }))
        (state / "results").mkdir()
        (state / "results" / "R1.md").write_text("RESULTADO R1 — APROVADO\n")
        repo_bt = root / "repo-bt"
        repo_bt.mkdir()
        repo_ha = root / "repo-ha"
        repo_ha.mkdir()
        config = {
            "version": 1,
            "default_project": "bt",
            "projects": [
                {"id": "bt", "name": "Better Talker", "monogram": "BT",
                 "color": "#3b82f6", "repo_path": str(repo_bt),
                 "github": "", "state_dir": str(state),
                 "backlog_path": "docs/operations/BACKLOG.md",
                 "capabilities": {"automation": True, "actions": True,
                                  "budget": True}},
                {"id": "ha", "name": "HealthAgentForms", "monogram": "HA",
                 "color": "#10b981", "repo_path": str(repo_ha),
                 "github": "", "state_dir": None, "backlog_path": None,
                 "capabilities": {"automation": False, "actions": False,
                                  "budget": False},
                 "unavailable_reason": "automação ainda não configurada"},
            ],
        }
        path = root / "projects.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    def test_registry_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            path = self._make_config(root)
            registry = coord_panel.load_projects(path)
            self.assertEqual(registry["default_project"], "bt")
            self.assertEqual(len(registry["projects"]), 2)
            bad = json.loads(path.read_text())
            bad["projects"].append(dict(bad["projects"][0]))
            path.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                coord_panel.load_projects(path)
            bad = json.loads(path.read_text())
            bad["default_project"] = "nao-existe"
            path.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                coord_panel.load_projects(path)

    def test_overview_aggregates_and_read_only_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            registry = coord_panel.load_projects(self._make_config(root))
            overview = coord_panel.collect_overview(registry, include_github=False)
            self.assertEqual(len(overview["projects"]), 2)
            by_id = {p["id"]: p for p in overview["projects"]}
            self.assertTrue(by_id["bt"]["automation"]["configured"])
            self.assertEqual(by_id["bt"]["automation"]["active_seats"], 1)
            self.assertFalse(by_id["ha"]["automation"]["configured"])
            self.assertIn("automação", by_id["ha"]["availability"]["reason"])
            self.assertEqual(len(overview["seats"]), 2)
            self.assertEqual(len(overview["attention"]), 1)
            item = overview["attention"][0]
            self.assertEqual(item["project_id"], "bt")
            self.assertIn("resume", item["actions"])
            self.assertIn("discard", item["actions"])
            # projeto sem automação não gera atenção nem assento
            self.assertFalse(any(s["project_id"] == "ha"
                                 for s in overview["seats"]))

    def test_pages_render_and_project_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            registry = coord_panel.load_projects(self._make_config(root))
            overview = coord_panel.collect_overview(registry, include_github=False)
            pages = [
                coord_panel._render_overview_page(registry, overview),
                coord_panel._render_projects_page(registry, overview),
                coord_panel._render_agents_page(registry, overview),
                coord_panel._render_attention_page(registry, overview),
                coord_panel._render_history_page(registry, overview),
            ]
            for page in pages:
                self.assertIn("Central", page)
                self.assertIn('class="bottom-nav"', page)
            self.assertIn("HealthAgentForms", pages[0])
            self.assertIn('data-seat-id="worker-1"', pages[2])
            self.assertIn("MISS-LIM", pages[3])
            self.assertIn('data-result-project="bt"', pages[4])
            bt = coord_panel.get_project(registry, "bt")
            ha = coord_panel.get_project(registry, "ha")
            bt_entry = next(e for e in overview["entries"]
                            if e["project"]["id"] == "bt")
            bt_page = coord_panel._render_project_page(
                registry, bt, bt_entry["snapshot"], bt_entry["summary"])
            self.assertIn('data-project="bt"', bt_page)
            self.assertNotIn("&lt;span class=", bt_page)
            ha_entry = next(e for e in overview["entries"]
                            if e["project"]["id"] == "ha")
            ha_page = coord_panel._render_project_page(
                registry, ha, None, ha_entry["summary"])
            self.assertIn("Automação não configurada", ha_page)
            self.assertIn("somente leitura", ha_page)

    def test_agents_api_includes_all_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            registry = coord_panel.load_projects(self._make_config(root))
            data = coord_panel.agents_api("bt", registry)
            self.assertEqual(data["project_id"], "bt")
            self.assertEqual(len(data["seats"]), 2)
            self.assertEqual(len(data["all_seats"]), 2)
            states = {s["id"]: s["state"] for s in data["seats"]}
            self.assertEqual(states["worker-1"], "working")
            self.assertEqual(states["worker-2"], "limited")
            ha = coord_panel.agents_api("ha", registry)
            self.assertEqual(ha["seats"], [])
            self.assertEqual(len(ha["all_seats"]), 2)


MODEL_CATALOG = {"data": [
    {"providerID": "opencode", "modelID": "hy4-flash-free",
     "cost": [{"input": 0, "output": 0, "cache": {"read": 0, "write": 0}}],
     "capabilities": {"toolcall": True}, "enabled": True,
     "status": "active", "limit": {"context": 1048576},
     "variants": [{"id": "none"}]},
    {"providerID": "opencode", "modelID": "outro-free",
     "cost": [{"input": 0, "output": 0}],
     "capabilities": {"toolcall": True}, "enabled": True,
     "status": "active", "limit": {"context": 1048576},
     "variants": [{"id": "none"}]},
    {"providerID": "opencode-go", "modelID": "deepseek-v4.1-flash",
     "cost": [{"input": 0.15, "output": 0.60}],
     "capabilities": {"toolcall": True}, "enabled": True,
     "status": "active", "limit": {"context": 1048576},
     "variants": [{"id": "none"}, {"id": "high"}]},
]}


class ModelControlTest(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.state = self.root / "state"
        (self.state / "dispatcher").mkdir(parents=True)
        (self.state / "queue").mkdir()
        (self.state / "proposals").mkdir()
        (self.state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {}, "evaluations": [], "model_limits": {},
        }))
        (self.state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "max_paid_cost_per_day": 0.5,
        }))
        (self.state / "endpoint.json").write_text(json.dumps({
            "endpoint": "http://127.0.0.1:42623"}))
        coord_panel._MODEL_CATALOG_CACHE.clear()
        patcher = mock.patch.object(
            coord_panel, "_fetch_model_catalog",
            return_value=MODEL_CATALOG)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(coord_panel._MODEL_CATALOG_CACHE.clear)

    def queue_mission(self, **overrides):
        mission = {
            "mission_id": "MISS-X-001", "agent": "A",
            "worktree": str(self.root / "worker-1"), "scope": "somente leitura",
            "instructions": "Leia.", "paths": ["a.py"], "task_type": "docs",
        }
        mission.update(overrides)
        (self.state / "queue" / "1.json").write_text(
            json.dumps(mission), encoding="utf-8")
        return mission

    def write_proposal(self, mission_id="MISS-P-001"):
        proposal = {
            "action": "propose",
            "coordinator": {"item_id": "BL-1", "stage": "diagnostico"},
            "mission": {
                "mission_id": mission_id, "agent": "A",
                "worktree": str(self.root / "worker-2"), "scope": "ler",
                "instructions": "Leia.", "paths": ["a.py"],
                "task_type": "docs",
            },
        }
        path = self.state / "proposals" / f"{mission_id}-abc.json"
        path.write_text(json.dumps(proposal), encoding="utf-8")
        return path

    def test_sets_free_override_atomically_with_audit(self):
        self.queue_mission()
        result = coord_panel.set_mission_model(
            "MISS-X-001", "opencode/outro-free", state_dir=self.state)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["model_ref"], "opencode/outro-free")
        stored = json.loads((self.state / "queue" / "1.json").read_text())
        self.assertEqual(stored["model_ref"], "opencode/outro-free")
        self.assertEqual(stored["model_override"]["source"], "painel")
        self.assertNotIn("paid_criterion", stored)
        self.assertEqual(
            list((self.state / "queue").glob("*.tmp")), [])
        audit = (self.state / "approvals.jsonl").read_text().splitlines()
        record = json.loads(audit[-1])
        self.assertEqual(record["action"], "set_mission_model")
        self.assertEqual(record["model_ref"], "opencode/outro-free")
        self.assertEqual(record["authorized_by"], "painel")

    def test_paid_override_requires_d014_and_paid_cap(self):
        self.queue_mission()
        missing = coord_panel.set_mission_model(
            "MISS-X-001", "opencode-go/deepseek-v4.1-flash#high",
            state_dir=self.state)
        self.assertFalse(missing["ok"])
        self.assertIn("D-014", missing["error"])
        no_just = coord_panel.set_mission_model(
            "MISS-X-001", "opencode-go/deepseek-v4.1-flash#high",
            criterion="qualidade", state_dir=self.state)
        self.assertFalse(no_just["ok"])
        self.assertIn("justificativa", no_just["error"])
        ok = coord_panel.set_mission_model(
            "MISS-X-001", "opencode-go/deepseek-v4.1-flash#high",
            criterion="qualidade",
            justification="revisão final mais estável", state_dir=self.state)
        self.assertTrue(ok["ok"], ok)
        stored = json.loads((self.state / "queue" / "1.json").read_text())
        self.assertEqual(stored["model_ref"],
                         "opencode-go/deepseek-v4.1-flash#high")
        self.assertEqual(stored["paid_criterion"], "qualidade")
        self.assertEqual(stored["paid_justification"],
                         "revisão final mais estável")

    def test_paid_override_blocked_by_zero_cap_or_cap_reached(self):
        self.queue_mission()
        (self.state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "max_paid_cost_per_day": 0}))
        zero = coord_panel.set_mission_model(
            "MISS-X-001", "opencode-go/deepseek-v4.1-flash#high",
            criterion="qualidade", justification="teste",
            state_dir=self.state)
        self.assertFalse(zero["ok"])
        self.assertIn("teto de custo pago", zero["error"])
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        state = json.loads(
            (self.state / "dispatcher" / "state.json").read_text())
        state["evaluations"] = [{
            "mission_id": "MISS-Y-001", "cost": 0.5,
            "cost_category": "included", "finished_at": now,
        }]
        (self.state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "max_paid_cost_per_day": 0.5}))
        (self.state / "dispatcher" / "state.json").write_text(
            json.dumps(state))
        capped = coord_panel.set_mission_model(
            "MISS-X-001", "opencode-go/deepseek-v4.1-flash#high",
            criterion="qualidade", justification="teste",
            state_dir=self.state)
        self.assertFalse(capped["ok"])
        self.assertIn("teto de custo pago", capped["error"])

    def test_cooldown_and_unknown_model_rejected(self):
        import datetime
        self.queue_mission()
        future = (datetime.datetime.now(datetime.timezone.utc)
                  + datetime.timedelta(hours=2)).isoformat()
        state = json.loads(
            (self.state / "dispatcher" / "state.json").read_text())
        state["model_limits"] = {
            "opencode/outro-free": {"cooldown_until": future}}
        (self.state / "dispatcher" / "state.json").write_text(
            json.dumps(state))
        cooling = coord_panel.set_mission_model(
            "MISS-X-001", "opencode/outro-free", state_dir=self.state)
        self.assertFalse(cooling["ok"])
        self.assertIn("cooldown", cooling["error"])
        unknown = coord_panel.set_mission_model(
            "MISS-X-001", "opencode/nao-existe", state_dir=self.state)
        self.assertFalse(unknown["ok"])
        self.assertIn("não está no pool gratuito", unknown["error"])

    def test_only_pending_or_proposed_missions(self):
        state = json.loads(
            (self.state / "dispatcher" / "state.json").read_text())
        state["missions"]["MISS-RUN-001"] = {
            "mission_id": "MISS-RUN-001", "state": "RUNNING"}
        (self.state / "dispatcher" / "state.json").write_text(
            json.dumps(state))
        blocked = coord_panel.set_mission_model(
            "MISS-RUN-001", "opencode/outro-free", state_dir=self.state)
        self.assertFalse(blocked["ok"])
        self.assertIn("só missão pendente/proposta", blocked["error"])
        missing = coord_panel.set_mission_model(
            "MISS-NAO-001", "opencode/outro-free", state_dir=self.state)
        self.assertFalse(missing["ok"])
        self.assertIn("não encontrada", missing["error"])
        proposal = self.write_proposal()
        result = coord_panel.set_mission_model(
            "MISS-P-001", "opencode/outro-free", state_dir=self.state)
        self.assertTrue(result["ok"], result)
        stored = json.loads(proposal.read_text())
        self.assertEqual(stored["mission"]["model_ref"],
                         "opencode/outro-free")

    def test_reset_restores_previous_default_or_removes(self):
        self.queue_mission(model_ref="opencode/hy4-flash-free")
        set_result = coord_panel.set_mission_model(
            "MISS-X-001", "opencode/outro-free", state_dir=self.state)
        self.assertTrue(set_result["ok"], set_result)
        reset = coord_panel.set_mission_model(
            "MISS-X-001", "", state_dir=self.state)
        self.assertTrue(reset["ok"], reset)
        self.assertTrue(reset["reset"])
        stored = json.loads((self.state / "queue" / "1.json").read_text())
        self.assertEqual(stored["model_ref"], "opencode/hy4-flash-free")
        self.assertNotIn("model_override", stored)
        # Sem modelo anterior, reset volta para a rotação automática.
        (self.state / "queue" / "1.json").write_text(json.dumps({
            "mission_id": "MISS-X-002", "agent": "A",
            "worktree": str(self.root / "worker-1"), "scope": "x",
            "instructions": "x", "paths": ["a.py"], "task_type": "docs",
        }))
        coord_panel.set_mission_model(
            "MISS-X-002", "opencode/outro-free", state_dir=self.state)
        coord_panel.set_mission_model(
            "MISS-X-002", "__auto__", state_dir=self.state)
        stored = json.loads((self.state / "queue" / "1.json").read_text())
        self.assertNotIn("model_ref", stored)
        self.assertNotIn("model_override", stored)
        # Padrão global aplicado no build_mission sobrevive ao reset.
        (self.state / "queue" / "1.json").write_text(json.dumps({
            "mission_id": "MISS-X-003", "agent": "A",
            "worktree": str(self.root / "worker-1"), "scope": "x",
            "instructions": "x", "paths": ["a.py"], "task_type": "docs",
            "model_ref": "opencode/hy4-flash-free",
            "coordinator": {"default_model_ref": "opencode/hy4-flash-free"},
        }))
        coord_panel.set_mission_model(
            "MISS-X-003", "", state_dir=self.state)
        stored = json.loads((self.state / "queue" / "1.json").read_text())
        self.assertEqual(stored["model_ref"], "opencode/hy4-flash-free")

    def test_curated_catalog_separates_free_and_paid(self):
        curated = coord_panel._curate_model_catalog(MODEL_CATALOG)
        free_refs = [entry["ref"] for entry in curated["free"]]
        paid_refs = [entry["ref"] for entry in curated["paid"]]
        self.assertIn("opencode/hy4-flash-free", free_refs)
        self.assertIn("opencode/outro-free", free_refs)
        self.assertIn("opencode-go/deepseek-v4.1-flash#high", paid_refs)
        self.assertNotIn("opencode-go/deepseek-v4.1-flash", free_refs)

    def test_set_default_model_accepts_free_and_preserves_auto_json(self):
        auto = self.state / "dispatcher" / "auto.json"
        before = json.loads(auto.read_text())
        result = coord_panel.set_default_model(
            "opencode/outro-free", state_dir=self.state)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["model_ref"], "opencode/outro-free")
        stored = json.loads(auto.read_text())
        self.assertEqual(stored["default_model_ref"], "opencode/outro-free")
        self.assertEqual(stored["enabled"], before["enabled"])
        self.assertEqual(stored["max_paid_cost_per_day"],
                         before["max_paid_cost_per_day"])
        self.assertEqual(list(auto.parent.glob("*.tmp")), [])
        self.assertEqual(auto.stat().st_mode & 0o777, 0o600)
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        last = audit[-1]
        self.assertEqual(last["action"], "set_default_model")
        self.assertEqual(last["model_ref"], "opencode/outro-free")
        self.assertIsNone(last["previous_model_ref"])
        self.assertEqual(last["authorized_by"], "painel")

    def test_set_default_model_rejects_paid_malformed_and_unknown(self):
        auto = self.state / "dispatcher" / "auto.json"
        before = auto.read_text()
        for bad in ("opencode-go/deepseek-v4.1-flash",
                    "opencode-go/deepseek-v4.1-flash#high",
                    "sem-barra", "opencode/hy4-flash-free#",
                    "opencode/nao-existe",
                    " opencode/outro-free"):
            result = coord_panel.set_default_model(bad, state_dir=self.state)
            self.assertFalse(result["ok"], bad)
        self.assertEqual(auto.read_text(), before)
        # Mesmo gratuito no catálogo, opencode-go é bloqueado no padrão.
        catalog = {"data": MODEL_CATALOG["data"] + [{
            "providerID": "opencode-go", "modelID": "beam-contributor",
            "cost": [{"input": 0, "output": 0}],
            "capabilities": {"toolcall": True}, "enabled": True,
            "status": "active", "limit": {"context": 1048576},
            "variants": [{"id": "high"}]}]}
        coord_panel._MODEL_CATALOG_CACHE.clear()
        from unittest import mock
        with mock.patch.object(coord_panel, "_fetch_model_catalog",
                               return_value=catalog):
            result = coord_panel.set_default_model(
                "opencode-go/beam-contributor#high", state_dir=self.state)
        self.assertFalse(result["ok"])
        self.assertIn("opencode-go", result["error"])
        self.assertEqual(auto.read_text(), before)
        coord_panel._MODEL_CATALOG_CACHE.clear()

    def test_set_default_model_reset_clears_key_and_audits(self):
        auto = self.state / "dispatcher" / "auto.json"
        self.assertTrue(coord_panel.set_default_model(
            "opencode/outro-free", state_dir=self.state)["ok"])
        result = coord_panel.set_default_model("", state_dir=self.state)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["reset"])
        self.assertIsNone(result["model_ref"])
        stored = json.loads(auto.read_text())
        self.assertNotIn("default_model_ref", stored)
        self.assertTrue(stored["enabled"])
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        last = audit[-1]
        self.assertEqual(last["action"], "set_default_model")
        self.assertIsNone(last["model_ref"])
        self.assertEqual(last["previous_model_ref"], "opencode/outro-free")

    def test_set_default_model_respects_paused(self):
        auto = self.state / "dispatcher" / "auto.json"
        before = auto.read_text()
        (self.state / "PAUSED").write_text("pausado\n", encoding="utf-8")
        result = coord_panel.set_default_model(
            "opencode/outro-free", state_dir=self.state)
        self.assertFalse(result["ok"])
        self.assertIn("pausada", result["error"])
        self.assertEqual(auto.read_text(), before)
        (self.state / "PAUSED").unlink()
        (self.state / "dispatcher" / "PAUSED").write_text(
            "pausado\n", encoding="utf-8")
        result = coord_panel.set_default_model(
            "opencode/outro-free", state_dir=self.state)
        self.assertFalse(result["ok"])
        self.assertEqual(auto.read_text(), before)

    def test_agent_avatars_have_model_action_and_dialog(self):
        snap = {
            "paused": False, "usage": {},
            "pending_queue": [{
                "file": "1.json",
                "data": {"mission_id": "MISS-Q-001", "agent": "A",
                         "worktree": "/tmp/state/worktrees/worker-1",
                         "model_ref": "opencode/outro-free"},
            }],
            "pending_proposals": [{
                "file": "p.json",
                "data": {"action": "propose",
                         "mission": {"mission_id": "MISS-P-001",
                                     "agent": "B",
                                     "worktree": "/tmp/state/worktrees/worker-2"}},
            }],
            "auto_config": {"workers": 2,
                            "default_model_ref": "opencode/hy4-flash-free"},
            "coordinator_config": {}, "escalations": [],
            "open_prs": [], "results": [],
            "missions": [{
                "mission_id": "MISS-RUN-B", "state": "RUNNING",
                "agent": "B", "attempt": 1,
                "worktree": "/tmp/state/worktrees/worker-2",
                "model": "opencode/hy4-flash-free",
            }],
        }
        scene = coord_panel._agent_scene(snap)
        self.assertIn('data-model-action="seat"', scene)
        self.assertIn('aria-label="Modelo do assento worker-1"', scene)
        self.assertIn('aria-label="Modelo do assento worker-2"', scene)
        self.assertNotIn('data-model-action="seat" disabled', scene)
        self.assertIn('data-seat="worker-1"', scene)
        self.assertIn('data-seat="worker-2"', scene)
        self.assertIn('data-state="working"', scene)
        self.assertIn('data-model="opencode/hy4-flash-free"', scene)
        self.assertIn('data-mission="MISS-RUN-B"', scene)
        self.assertIn('id="seat-status"', scene)
        self.assertIn('aria-live="polite"', scene)
        dialog = coord_panel._model_dialog_html(snap)
        self.assertIn('id="model-dialog"', dialog)
        self.assertIn('Modelo do assento', dialog)
        self.assertIn('action="/set-default-model"', dialog)
        self.assertIn('data-default-picker', dialog)
        self.assertIn('data-current="opencode/hy4-flash-free"', dialog)
        self.assertIn('data-model-seat="worker-1"', dialog)
        self.assertIn('data-model-seat="worker-2"', dialog)
        self.assertIn('action="/set-mission-model"', dialog)
        self.assertIn('MISS-Q-001', dialog)
        self.assertIn('MISS-P-001', dialog)
        self.assertIn('MISS-RUN-B', dialog)
        self.assertIn('Missão em voo não é alterada', dialog)
        self.assertIn('data-model-open-live', dialog)
        self.assertIn('/set-default-model', coord_panel.PAGE_JS)
        self.assertIn('openModelDialog', coord_panel.PAGE_JS)
        self.assertIn("data-model-action=\"seat\"", coord_panel.PAGE_JS)
        self.assertIn("data-model-seat", coord_panel.PAGE_JS)
        self.assertIn('dialog#model-dialog', coord_panel.PAGE_CSS)

    def test_model_control_html_has_picker_badge_and_reset(self):
        mission = {
            "mission_id": "MISS-X-001",
            "model_ref": "opencode/outro-free",
            "model_override": {"source": "painel",
                               "previous": {"model_ref": None}},
        }
        html = coord_panel._model_control_html(mission, "MISS-X-001")
        self.assertIn('action="/set-mission-model"', html)
        self.assertIn('data-model-picker', html)
        self.assertIn('badge manual', html)
        self.assertIn('Voltar ao automático', html)
        self.assertIn('data-paid-fields', html)
        self.assertIn("/api/model", coord_panel.PAGE_JS)
        self.assertIn("/set-mission-model", coord_panel.PAGE_JS)
        self.assertIn("data-model-picker", coord_panel.PAGE_JS)
        self.assertIn(".badge.manual", coord_panel.PAGE_CSS)
        block = coord_panel._proposal_block({
            "pending_proposals": [{
                "file": "p.json",
                "data": {"action": "propose",
                         "coordinator": {"item_id": "BL-1",
                                         "stage": "diagnostico"},
                         "mission": mission},
            }]})
        self.assertIn("badge manual", block)
        self.assertIn("Voltar ao automático", block)
        queue_block = coord_panel._queue_block({
            "pending_queue": [{"file": "1.json", "data": mission}]
        })
        self.assertIn("Fila aguardando", queue_block)
        self.assertIn("Salvar modelo", queue_block)


class QuestionPanelTest(unittest.TestCase):
    def setUp(self):
        from test_coord_question_bridge import (
            FakeQuestionAPI, write_endpoint, write_state)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.state = self.root / "state"
        self.api = FakeQuestionAPI().start()
        self.addCleanup(self.api.stop)
        write_endpoint(self.state, self.api)
        self.mission = {
            "mission_id": "MISS-Q-001", "agent": "B",
            "state": "RUNNING", "attempt": 1, "session_id": "ses_q1",
            "worktree": str(self.state / "worktrees" / "worker-1"),
            "coordinator": {"cycle_id": "BL-096-ciclo-1",
                            "item_id": "BL-096", "stage": "correcao",
                            "step": 1},
            "model": {"ref": "opencode/hy4-flash-free"},
            "task_type": "correcao-produto",
            "question_policy": "allow",
            "question_auto_answer": "off",
        }
        write_state(self.state, {"MISS-Q-001": self.mission})
        coord_panel._QUESTIONS_CACHE.clear()
        self.addCleanup(coord_panel._QUESTIONS_CACHE.clear)

    def wait_pending(self, timeout=3.0):
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            pending = coord_panel.pending_questions(self.state)
            if pending:
                return pending
            time.sleep(0.01)
        return coord_panel.pending_questions(self.state)

    def test_question_appears_as_escalation_with_options_and_actions(self):
        self.api.add_form("ses_q1")
        pending = self.wait_pending()
        self.assertEqual(len(pending), 1)
        snap = coord_panel.snapshot(self.state)
        self.assertEqual(len(snap["pending_questions"]), 1)
        question = snap["pending_questions"][0]
        self.assertEqual(question["form_id"], "f1")
        project = {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6",
            "capabilities": {"automation": True, "actions": True},
            "state_dir": str(self.state), "repo_path": str(self.root),
        }
        items = coord_panel._project_attention_items(project, snap)
        qitems = [item for item in items if item["kind"] == "question"]
        self.assertEqual(len(qitems), 1)
        self.assertIn("ses_q1:f1", qitems[0]["id"])
        self.assertEqual(qitems[0]["actions"],
                         ["reply_question", "interrupt_question"])
        self.assertEqual(qitems[0]["target"]["session_id"], "ses_q1")
        self.assertEqual(qitems[0]["target"]["form_id"], "f1")
        self.assertEqual(qitems[0]["target"]["fields"][0]["id"], "q0")
        attention = coord_panel._attention_html(snap)
        self.assertIn("O que precisa de mim agora", attention)
        self.assertIn('action="/reply-question"', attention)
        self.assertIn('action="/interrupt-question"', attention)
        self.assertIn("Responder", attention)
        self.assertEqual(attention.count('action="/reply-question"'), 1)
        self.assertIn('action="/archive-artifacts"', attention)
        self.assertEqual(coord_panel._attention_count_snap(snap), 1)

    def test_reply_question_validates_sends_audits_and_clears_pending(self):
        self.api.add_form("ses_q1")
        pending = self.wait_pending()
        self.assertEqual(len(pending), 1)
        bad = coord_panel.reply_question(
            "MISS-Q-001", "ses_q1", "f1", {"q0": ["opt_a"]},
            state_dir=self.state)
        self.assertFalse(bad["ok"])
        self.assertEqual(self.api.replies, [])
        result = coord_panel.reply_question(
            "MISS-Q-001", "ses_q1", "f1",
            {"q0": ["opt_a", "Outra"], "q1": ["detalhe"]},
            state_dir=self.state)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.api.replies[-1]["body"], {
            "answer": {"q0": ["opt_a", "Outra"], "q1": "detalhe"}})
        state = json.loads(
            (self.state / "dispatcher" / "state.json").read_text())
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"], "RUNNING")
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "reply_question")
        self.assertEqual(audit[-1]["mission_id"], "MISS-Q-001")
        self.assertEqual(audit[-1]["form_id"], "f1")
        self.assertEqual(audit[-1]["answer"],
                         {"q0": ["opt_a", "Outra"], "q1": "detalhe"})
        waits = json.loads(
            (self.state / "question-waits.json").read_text())
        self.assertNotIn("ses_q1:f1", waits)
        self.assertEqual(coord_panel.pending_questions(self.state), [])

    def test_interrupt_question_interrupts_closes_and_audits(self):
        import coord_dispatcher as disp
        self.api.add_form("ses_q1")
        self.wait_pending()

        class _CloseClient:
            def request(self, method, path, body=None):
                if path == "/api/session/ses_q1":
                    return 200, {"data": {
                        "id": "ses_q1",
                        "model": {"providerID": "opencode",
                                  "id": "hy4-flash-free"},
                        "permissions": [], "time": {}, "tokens": {}}}
                if path.startswith("/api/session/ses_q1/permission"):
                    return 200, {"data": []}
                if path.startswith("/api/session/ses_q1/message"):
                    return 200, {"data": []}
                return 404, {"error": "not found"}

        def close_mission(root, mission_id, reason):
            return disp.close_unknown(
                _CloseClient(),
                state_path=str(pathlib.Path(root) / "dispatcher"
                               / "state.json"),
                mission_id=mission_id, reason=reason)

        result = coord_panel.interrupt_question(
            "MISS-Q-001", "ses_q1", "f1", state_dir=self.state,
            close_mission=close_mission)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["interrupted"])
        self.assertEqual(self.api.interrupts, ["ses_q1"])
        self.assertEqual(result["state"], "CLOSED_UNKNOWN")
        self.assertIn("question-interrupt-", result["escalation_file"])
        state = json.loads(
            (self.state / "dispatcher" / "state.json").read_text())
        self.assertEqual(state["missions"]["MISS-Q-001"]["state"],
                         "CLOSED_UNKNOWN")
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "interrupt_question")
        self.assertEqual(audit[-1]["state"], "CLOSED_UNKNOWN")
        self.assertEqual(coord_panel.pending_questions(self.state), [])

    def test_forbid_mission_hides_question_and_rejects_reply(self):
        self.api.add_form("ses_q1")
        pending = self.wait_pending()
        self.assertEqual(len(pending), 1)
        state_path = self.state / "dispatcher" / "state.json"
        state = json.loads(state_path.read_text())
        state["missions"]["MISS-Q-001"]["question_policy"] = "forbid"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        snap = coord_panel.snapshot(self.state)
        self.assertEqual(snap["pending_questions"], [])
        mission = next(m for m in snap["missions"]
                       if m["mission_id"] == "MISS-Q-001")
        self.assertEqual(mission["question_policy"], "forbid")
        reply = coord_panel.reply_question(
            "MISS-Q-001", "ses_q1", "f1",
            {"q0": ["opt_a"], "q1": ["x"]}, state_dir=self.state)
        self.assertFalse(reply["ok"])
        self.assertIn("forbid", reply["error"])
        self.assertEqual(self.api.replies, [])

    def test_paused_blocks_reply_and_interrupt(self):
        self.api.add_form("ses_q1")
        (self.state / "PAUSED").write_text("pausado\n", encoding="utf-8")
        reply = coord_panel.reply_question(
            "MISS-Q-001", "ses_q1", "f1",
            {"q0": ["opt_a"], "q1": ["x"]}, state_dir=self.state)
        self.assertFalse(reply["ok"])
        self.assertIn("pausada", reply["error"])
        interrupt = coord_panel.interrupt_question(
            "MISS-Q-001", "ses_q1", "f1", state_dir=self.state)
        self.assertFalse(interrupt["ok"])
        self.assertIn("pausada", interrupt["error"])
        self.assertEqual(self.api.replies, [])
        self.assertEqual(self.api.interrupts, [])


def _git_init_with_files(path, files):
    import subprocess
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)],
                   check=True)
    for key, value in (("user.email", "teste@local"),
                       ("user.name", "Teste")):
        subprocess.run(["git", "-C", str(path), "config", key, value],
                       check=True)
    for rel, content in files.items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "init"],
                   check=True, capture_output=True)
    return path


class DecisionsTest(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "state"
        for name in ("queue", "proposals", "escalations", "dispatcher",
                     "worktrees", "results"):
            (self.root / name).mkdir(parents=True)
        (self.root / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 2,
            "max_missions_per_day": 10, "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 0.5,
        }))
        (self.root / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {"MISS-Q-001": {
                "mission_id": "MISS-Q-001", "state": "RUNNING",
                "agent": "B", "attempt": 1, "session_id": "ses_q1",
                "question_policy": "allow"},
            },
            "evaluations": [],
        }))
        self.patchers = [
            mock.patch.object(coord_panel, "_open_prs", return_value=[]),
            mock.patch.object(coord_panel, "_pr_state", return_value="OPEN"),
            mock.patch.object(coord_panel, "pending_questions",
                              return_value=[]),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        coord_panel._QUESTIONS_CACHE.clear()
        self.addCleanup(coord_panel._QUESTIONS_CACHE.clear)

    def test_pending_decisions_aggregates_with_stable_keys_and_one_action(self):
        from unittest import mock
        (self.root / "proposals" / "prop.json").write_text(json.dumps({
            "action": "propose",
            "coordinator": {"item_id": "BL-1", "stage": "diagnostico"},
            "mission": {"mission_id": "MISS-P-001",
                        "instructions": "Atualizar docs",
                        "scope": "docs"},
        }))
        (self.root / "escalations" / "e1.json").write_text(json.dumps({
            "pr_url": "https://example.invalid/pull/9",
            "reason": "CI verde; pronto para merge",
        }))
        question = {
            "mission_id": "MISS-Q-001", "session_id": "ses_q1",
            "form_id": "f1", "agent": "B", "seat": "worker-1",
            "title": "Qual caminho?", "description": "Escolha",
            "fields": [{"id": "q0", "type": "string", "label": "Opção"}],
            "age_seconds": 10,
        }
        with mock.patch.object(coord_panel, "pending_questions",
                               return_value=[question]):
            decisions = coord_panel.pending_decisions(
                self.root, project_id="bt")
            again = coord_panel.pending_decisions(
                self.root, project_id="bt")
            snap = coord_panel.snapshot(self.root)
        self.assertEqual([d["id"] for d in decisions],
                         [d["id"] for d in again])
        by_kind = {}
        for item in decisions:
            by_kind.setdefault(item["kind"], []).append(item)
        self.assertEqual(len(by_kind["proposal"]), 1)
        proposal = by_kind["proposal"][0]
        self.assertEqual(proposal["id"], "proposal:prop.json")
        self.assertEqual(proposal["actions"], ["approve"])
        self.assertEqual(proposal["action"], "approve")
        self.assertEqual(proposal["target"]["file"], "prop.json")
        self.assertEqual(len(by_kind["question"]), 1)
        q = by_kind["question"][0]
        self.assertEqual(q["id"], "question:ses_q1:f1")
        self.assertEqual(q["actions"],
                         ["reply_question", "interrupt_question"])
        self.assertEqual(q["target"]["fields"][0]["id"], "q0")
        self.assertEqual(q["question"]["form_id"], "f1")
        self.assertEqual(len(by_kind["merge_pr"]), 1)
        merge = by_kind["merge_pr"][0]
        self.assertEqual(merge["id"],
                         "merge_pr:https://example.invalid/pull/9")
        self.assertEqual(merge["actions"], ["merge"])
        self.assertEqual(merge["target"]["pr_url"],
                         "https://example.invalid/pull/9")
        # render: decisões no topo, pergunta dobrada sem duplicidade
        page = coord_panel._project_body_content(snap, {
            "id": "bt", "name": "BT", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(self.tmp.name),
            "capabilities": {"automation": True, "actions": True},
        })
        self.assertIn("O que precisa de mim agora", page)
        self.assertIn('action="/approve"', page)
        self.assertIn('action="/merge"', page)
        self.assertIn('action="/reply-question"', page)
        self.assertEqual(page.count('action="/reply-question"'), 1)
        self.assertIn("Arquivar concluídos", page)
        self.assertIn('action="/approve-batch"', page)
        self.assertIn("Aprovar em lote", page)
        self.assertIn('name="max_items"', page)
        self.assertIn('data-region="config"', page)

    def test_forbid_question_is_excluded_from_decisions(self):
        from unittest import mock
        state_path = self.root / "dispatcher" / "state.json"
        state = json.loads(state_path.read_text())
        state["missions"]["MISS-Q-001"]["question_policy"] = "forbid"
        state_path.write_text(json.dumps(state))
        question = {
            "mission_id": "MISS-Q-001", "session_id": "ses_q1",
            "form_id": "f1", "title": "Proibida",
            "fields": [], "age_seconds": 1,
        }
        with mock.patch.object(coord_panel, "pending_questions",
                               return_value=[question]):
            decisions = coord_panel.pending_decisions(self.root)
        self.assertFalse(any(d["kind"] == "question" for d in decisions))

    def test_dirty_worktree_decision_and_seat_inactive(self):
        wt = _git_init_with_files(
            self.root / "worktrees" / "worker-1", {
                "docs/operations/AGENT_KERNEL.md": "# Kernel\n",
                "a.txt": "base\n",
            })
        (wt / "a.txt").write_text("sujo\n")
        decisions = coord_panel.pending_decisions(self.root)
        dirty = [d for d in decisions if d["kind"] == "dirty_worktree"]
        self.assertEqual(len(dirty), 1)
        self.assertEqual(dirty[0]["id"], "dirty_worktree:worker-1")
        self.assertEqual(dirty[0]["actions"], ["reconcile"])
        self.assertEqual(dirty[0]["action"], "reconcile")
        self.assertEqual(dirty[0]["target"]["dirty_files"], ["a.txt"])
        self.assertIn("coord_ops.py reconcile",
                      dirty[0]["target"]["reconcile_command"])
        snap = coord_panel.snapshot(self.root)
        project = {
            "id": "bt", "name": "BT", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(self.tmp.name),
            "state_dir": str(self.root),
            "capabilities": {"automation": True, "actions": True},
        }
        seats = coord_panel._project_seats(project, snap)
        seat = next(s for s in seats if s["id"] == "worker-1")
        self.assertEqual(seat["state"], "dirty")
        self.assertTrue(seat["dirty"])
        self.assertTrue(seat["inactive"])
        self.assertIn("Worktree suja", seat["text"])
        page = coord_panel._project_body_content(snap, project)
        self.assertIn("Worktree suja", page)
        self.assertIn("Reconciliar", page)
        # com missão ativa na mesma worktree não vira decisão de reconciliar
        (self.root / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-RUN": {
                    "mission_id": "MISS-RUN", "state": "RUNNING",
                    "agent": "A", "attempt": 1,
                    "worktree": str(wt),
                    "session_id": "ses_r",
                },
            },
            "evaluations": [],
        }))
        decisions = coord_panel.pending_decisions(self.root)
        self.assertFalse(any(d["kind"] == "dirty_worktree"
                             for d in decisions))
        snap = coord_panel.snapshot(self.root)
        seats = coord_panel._project_seats(project, snap)
        seat = next(s for s in seats if s["id"] == "worker-1")
        self.assertEqual(seat["state"], "working")
        self.assertTrue(seat["dirty"])
        self.assertFalse(seat["inactive"])

    def test_config_alerts_for_dev_window_default_model_paused_and_auto12(self):
        (self.root / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 2,
            "default_model_ref": "opencode/muse-ember-1.1-free#high",
            "coordinator_auto_answer": True,
            "max_auto_answers_per_cycle": 1,
            "question_timeout_seconds": 300,
        }))
        (self.root / "DEV-WINDOW").write_text(json.dumps({
            "until": "2027-01-01T00:00:00Z"}))
        (self.root / "PAUSED").write_text("pausado\n")
        decisions = coord_panel.pending_decisions(self.root, allowed=True)
        alerts = {d["config_key"]: d for d in decisions
                  if d["kind"] == "config_alert"}
        self.assertEqual(set(alerts), {
            "dev_window", "default_model_ref", "paused",
            "coordinator_auto_answer"})
        self.assertIn("2027-01-01T00:00:00Z",
                      alerts["dev_window"]["summary"])
        self.assertIn("rotação auto-9 desligada",
                      alerts["default_model_ref"]["summary"].lower())
        self.assertIn("PAUSED", alerts["paused"]["summary"])
        self.assertEqual(alerts["paused"]["actions"], ["resume"])
        self.assertIn("AUTO-12", alerts["coordinator_auto_answer"]["title"])
        # projeto somente leitura não oferece ações
        read_only = coord_panel.pending_decisions(
            self.root, allowed=False)
        for item in read_only:
            self.assertEqual(item["actions"], [])
            self.assertIsNone(item["action"])
        # `allowed=False` não deve expor resume
        paused_ro = next(d for d in read_only
                         if d.get("config_key") == "paused")
        self.assertEqual(paused_ro["actions"], [])


class ConfigStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "state"
        (self.root / "dispatcher").mkdir(parents=True)
        (self.root / "results").mkdir()
        import datetime
        today = datetime.datetime.now(
            datetime.timezone.utc).isoformat()
        (self.root / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {},
            "evaluations": [{
                "mission_id": "MISS-USED",
                "dispatched_at": today,
                "finished_at": today,
                "tokens": {"input": 700, "output": 300},
                "cost": 0.1, "cost_category": "included",
            }],
        }))

    def test_config_status_exposes_rotation_dev_window_budget_and_timeout(self):
        (self.root / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True,
            "default_model_ref": "opencode/muse-ember-1.1-free#high",
            "max_missions_per_day": 10, "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 0.5,
            "coordinator_auto_answer": False,
            "question_timeout_seconds": 123,
        }))
        (self.root / "DEV-WINDOW").write_text(json.dumps({
            "until": "2027-01-01T00:00:00Z"}))
        cfg = coord_panel.config_status(self.root)
        self.assertFalse(cfg["rotation_active"])
        self.assertEqual(cfg["default_model_ref"],
                         "opencode/muse-ember-1.1-free#high")
        self.assertIn("rotação", cfg["rotation_warning"].lower())
        self.assertFalse(cfg["coordinator_auto_answer"])
        self.assertEqual(cfg["question_timeout_seconds"], 123)
        self.assertFalse(cfg["paused"])
        self.assertTrue(cfg["dev_window"]["active"])
        self.assertEqual(cfg["dev_window"]["until"],
                         "2027-01-01T00:00:00Z")
        self.assertEqual(cfg["budget"]["remaining"]["missions"], 9)
        self.assertEqual(cfg["budget"]["remaining"]["tokens"], 4000.0)
        self.assertEqual(cfg["budget"]["remaining"]["paid_cost"], 0.4)
        snap = coord_panel.snapshot(self.root)
        self.assertEqual(snap["config_status"]["default_model_ref"],
                         "opencode/muse-ember-1.1-free#high")
        page = coord_panel._config_badges_html(snap)
        self.assertIn("Modelo fixo", page)
        self.assertIn("rotação AUTO-9 desligada", page)
        self.assertIn("DEV-WINDOW ativa até 2027-01-01T00:00:00Z", page)
        self.assertIn("AUTO-12 desligado", page)
        self.assertIn("Timeout pergunta: 123s", page)
        self.assertIn("Restam", page)

    def test_rotation_active_when_no_default_model_ref(self):
        (self.root / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "max_missions_per_day": 10,
            "max_tokens_per_day": 5000,
        }))
        cfg = coord_panel.config_status(self.root)
        self.assertTrue(cfg["rotation_active"])
        self.assertIsNone(cfg["default_model_ref"])
        self.assertIsNone(cfg["rotation_warning"])
        self.assertEqual(cfg["question_timeout_seconds"], 900)
        (self.root / "PAUSED").write_text("pausado\n")
        cfg = coord_panel.config_status(self.root)
        self.assertTrue(cfg["paused"])
        page = coord_panel._config_badges_html(
            {"config_status": cfg})
        self.assertIn("Rotação AUTO-9 ativa", page)
        self.assertIn("Fila pausada", page)

    def test_invalid_auto_json_is_reported_not_crash(self):
        (self.root / "dispatcher" / "auto.json").write_text("{quebrado")
        cfg = coord_panel.config_status(self.root)
        self.assertIn("inválido", cfg["config_error"])
        self.assertTrue(cfg["rotation_active"])


class ApproveBatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = pathlib.Path(self.tmp.name)
        self.root = self.base / "state"
        for name in ("queue", "proposals", "escalations", "dispatcher",
                     "worktrees", "results"):
            (self.root / name).mkdir(parents=True)
        (self.root / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 5,
            "max_missions_per_day": 10, "max_tokens_per_day": 500000,
            "max_paid_cost_per_day": 0,
        }))
        (self.root / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {}, "evaluations": [], "model_limits": {},
        }))
        self.workers = {}
        for index in range(1, 6):
            self.workers[index] = _git_init_with_files(
                self.root / "worktrees" / f"worker-{index}", {
                    "docs/operations/AGENT_KERNEL.md": "# Kernel\n",
                })

    def _mission(self, mission_id, worker=1, **overrides):
        mission = {
            "mission_id": mission_id, "agent": "A",
            "worktree": str(self.workers.get(worker, worker)),
            "scope": "docs", "instructions": "Atualizar guia.",
            "task_type": "docs", "authorization_reference": "batch-teste",
            "paths": ["docs/operations/GUIA.md"],
            "execution_profile": "docs",
            "permission_profile": "read_only",
            "question_policy": "allow", "question_auto_answer": "off",
        }
        mission.update(overrides)
        return mission

    def _proposal(self, name, mission_id, worker=1, *,
                  mission_overrides=None, proposal_extra=None):
        mission = self._mission(
            mission_id, worker, **(mission_overrides or {}))
        data = {"action": "propose", "proposal_id": name,
                "mission": mission}
        data.update(proposal_extra or {})
        path = self.root / "proposals" / f"{name}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def _writer_mission(self, mission_id, worker, path):
        return {
            "mission_id": mission_id, "agent": "A",
            "worktree": str(self.workers[worker]),
            "scope": "teste", "instructions": "Ajustar teste.",
            "task_type": "teste", "authorization_reference": "batch-teste",
            "paths": [path], "execution_profile": "code",
            "permission_profile": "declared",
            "permissions": [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "edit", "resource": path, "effect": "allow"},
            ],
            "question_policy": "allow", "question_auto_answer": "off",
        }

    def _write_proposal_raw(self, name, data):
        path = self.root / "proposals" / f"{name}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_approve_batch_default_limit_and_audit(self):
        for index in range(1, 6):
            self._proposal(f"prop-{index}", f"MISS-BATCH-{index}",
                           worker=index)
        result = coord_panel.approve_batch(self.root)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["mission_ids"],
                         ["MISS-BATCH-1", "MISS-BATCH-2",
                          "MISS-BATCH-3"])
        queue_files = sorted(p.name for p in (self.root / "queue").glob("*"))
        self.assertEqual(queue_files, ["001.json", "002.json", "003.json"])
        import stat
        for name in queue_files:
            mode = stat.S_IMODE(
                (self.root / "queue" / name).stat().st_mode)
            self.assertEqual(mode, 0o600)
        audit = [json.loads(line) for line in
                 (self.root / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "approve_batch")
        self.assertEqual(audit[-1]["authorized_by"], "painel")
        self.assertEqual(audit[-1]["mission_ids"],
                         ["MISS-BATCH-1", "MISS-BATCH-2",
                          "MISS-BATCH-3"])
        self.assertEqual(len(audit[-1]["queue_files"]), 3)
        self.assertEqual(result["max_items"], 3)
        skipped = {s["file"]: s["reason"] for s in result["skipped"]}
        self.assertIn("limite do lote", skipped["prop-4.json"])
        self.assertIn("limite do lote", skipped["prop-5.json"])

    def test_approve_batch_caps_max_items_at_five(self):
        for index in range(1, 6):
            self._proposal(f"prop-{index}", f"MISS-CAP-{index}",
                           worker=index)
        result = coord_panel.approve_batch(self.root, max_items=99)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["max_items"], 5)
        self.assertEqual(result["count"], 5)
        self.assertEqual(len(list((self.root / "queue").glob("*.json"))), 5)

    def test_batch_rejects_high_risk_keyword_outside_path_paid_dirty_pool(self):
        # safe base para garantir que só o seguro é aprovado
        self._proposal("safe", "MISS-SAFE-1", worker=1)
        self._proposal(
            "high", "MISS-HIGH-1", worker=2,
            mission_overrides={"paths": ["src/Foo.kt"],
                               "execution_profile": "code",
                               "permission_profile": "read_only"})
        self._proposal(
            "keyword", "MISS-KW-1", worker=3,
            mission_overrides={
                "instructions": "Isso precisa de merge depois."})
        self._proposal(
            "title", "MISS-TITLE-1", worker=4,
            proposal_extra={"title": "Decisão de produto pendente"})
        self._proposal(
            "outside-path", "MISS-OUTP-1", worker=5,
            mission_overrides={"paths": ["../fora.md"],
                               "execution_profile": "code"})
        self._proposal(
            "paid", "MISS-PAID-1", worker=1,
            mission_overrides={
                "model_ref": "opencode-go/deepseek-v4.1-flash",
                "paid_criterion": "qualidade",
                "paid_justification": "teste"})
        self._proposal(
            "dirty", "MISS-DIRTY-1", worker=2)
        (self.workers[2] / "sujo.txt").write_text("sujo\n")
        outside = self.base / "fora-worktree"
        outside.mkdir()
        (outside / "docs/operations").mkdir(parents=True)
        (outside / "docs/operations/AGENT_KERNEL.md").write_text("# K\n")
        self._proposal(
            "outside-pool", "MISS-OUTPOOL-1", worker=outside)
        result = coord_panel.approve_batch(self.root, max_items=5)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mission_ids"], ["MISS-SAFE-1"])
        reasons = {s["file"]: s["reason"] for s in result["skipped"]}
        self.assertIn("classify_risk", reasons["high.json"])
        self.assertIn("termo de escalação", reasons["keyword.json"])
        self.assertIn("termo de escalação", reasons["title.json"])
        self.assertIn("path fora da worktree", reasons["outside-path.json"])
        self.assertIn("pago/override", reasons["paid.json"])
        self.assertIn("worktree suja", reasons["dirty.json"])
        self.assertIn("fora de <state>/worktrees/worker-N",
                      reasons["outside-pool.json"])
        self.assertEqual(len(list((self.root / "queue").glob("*.json"))), 1)

    def test_batch_rejects_path_overlap_and_wip_in_batch(self):
        test_path = "android/app/src/test/java/FooTest.kt"
        for index, worker in ((1, 1), (2, 2)):
            data = {
                "action": "propose",
                "mission": self._writer_mission(
                    f"MISS-OVL-{index}", worker, test_path),
            }
            self._write_proposal_raw(f"ovl-{index}", data)
        result = coord_panel.approve_batch(self.root, max_items=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mission_ids"], ["MISS-OVL-1"])
        skipped = {s["file"]: s["reason"] for s in result["skipped"]}
        self.assertIn("trava por paths", skipped["ovl-2.json"])
        # WIP 1 no mesmo assento com paths disjuntos
        for path in (self.root / "proposals").glob("*.json"):
            path.unlink()
        for path in (self.root / "queue").glob("*.json"):
            path.unlink()
        (self.root / "approvals.jsonl").unlink(missing_ok=True)
        first = "android/app/src/test/java/FooTest.kt"
        second = "android/app/src/test/java/BarTest.kt"
        self._write_proposal_raw("w1", {
            "action": "propose",
            "mission": self._writer_mission("MISS-WIP-1", 1, first)})
        self._write_proposal_raw("w2", {
            "action": "propose",
            "mission": self._writer_mission("MISS-WIP-2", 1, second)})
        result = coord_panel.approve_batch(self.root, max_items=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mission_ids"], ["MISS-WIP-1"])
        skipped = {s["file"]: s["reason"] for s in result["skipped"]}
        self.assertIn("WIP 1: assento worker-1", skipped["w2.json"])

    def test_batch_rejects_overlap_with_active_mission(self):
        test_path = "android/app/src/test/java/FooTest.kt"
        self._write_proposal_raw("active-overlap", {
            "action": "propose",
            "mission": self._writer_mission("MISS-NEW-1", 1, test_path)})
        state_path = self.root / "dispatcher" / "state.json"
        state = json.loads(state_path.read_text())
        state["missions"]["MISS-ACTIVE"] = {
            "mission_id": "MISS-ACTIVE", "agent": "B",
            "state": "RUNNING", "attempt": 1,
            "worktree": str(self.workers[2]),
            "paths": [test_path],
            "permission_profile": "declared",
            "permissions": [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "edit", "resource": test_path,
                 "effect": "allow"},
            ],
        }
        state_path.write_text(json.dumps(state))
        result = coord_panel.approve_batch(self.root)
        self.assertFalse(result["ok"])
        self.assertIn("trava por paths", result["skipped"][0]["reason"])

    def test_batch_budget_blocks_whole_or_extra_items(self):
        import datetime
        state_path = self.root / "dispatcher" / "state.json"
        state = json.loads(state_path.read_text())
        state["evaluations"] = [{
            "mission_id": "MISS-USED",
            "dispatched_at": datetime.datetime.now()
            .astimezone().isoformat(),
            "tokens": {"input": 0, "output": 0},
            "cost": 0,
        }]
        state_path.write_text(json.dumps(state))
        auto_path = self.root / "dispatcher" / "auto.json"
        config = json.loads(auto_path.read_text())
        config["max_missions_per_day"] = 1
        auto_path.write_text(json.dumps(config))
        self._proposal("b1", "MISS-BUDGET-1", worker=1)
        blocked = coord_panel.approve_batch(self.root)
        self.assertFalse(blocked["ok"])
        self.assertIn("orçamento diário", blocked["error"])
        self.assertEqual(list((self.root / "queue").glob("*.json")), [])
        # com 2 missões/dia e 1 já usada, só cabe 1 no lote
        config["max_missions_per_day"] = 2
        auto_path.write_text(json.dumps(config))
        self._proposal("b2", "MISS-BUDGET-2", worker=2)
        result = coord_panel.approve_batch(self.root, max_items=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mission_ids"], ["MISS-BUDGET-1"])
        skipped = {s["file"]: s["reason"] for s in result["skipped"]}
        self.assertIn("orçamento do lote", skipped["b2.json"])

    def test_batch_blocked_by_paused_disabled_and_invalid_input(self):
        self._proposal("p1", "MISS-PAUSE-1", worker=1)
        (self.root / "PAUSED").write_text("pausado\n")
        paused = coord_panel.approve_batch(self.root)
        self.assertFalse(paused["ok"])
        self.assertIn("PAUSED", paused["error"])
        (self.root / "PAUSED").unlink()
        auto_path = self.root / "dispatcher" / "auto.json"
        config = json.loads(auto_path.read_text())
        config["enabled"] = False
        auto_path.write_text(json.dumps(config))
        disabled = coord_panel.approve_batch(self.root)
        self.assertFalse(disabled["ok"])
        self.assertIn("desligada", disabled["error"])
        config["enabled"] = True
        auto_path.write_text(json.dumps(config))
        for bad in (0, -1, "abc", True):
            result = coord_panel.approve_batch(self.root,
                                               max_items=bad)
            self.assertFalse(result["ok"])
            self.assertIn("max_items", result["error"])

    def test_batch_skips_duplicate_and_non_propose(self):
        self._proposal("ok", "MISS-OK-1", worker=1)
        self._proposal("dup", "MISS-OK-1", worker=2)
        self._write_proposal_raw("pronto", {
            "action": "pronto_para_pr", "item_id": "BL-1"})
        result = coord_panel.approve_batch(self.root, max_items=3)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mission_ids"], ["MISS-OK-1"])
        self.assertEqual(len(list((self.root / "queue").glob("*.json"))), 1)
        audit = [json.loads(line) for line in
                 (self.root / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "approve_batch")
        self.assertEqual(len(audit[-1]["mission_ids"]), 1)


    def test_batch_accepts_real_coordinator_boilerplate_but_rejects_positive_term(self):
        import coord_coordinator as coord
        base_mission = {
            "worktree": str(self.workers[1]),
            "paths": ["docs/operations/GUIA.md"],
            "source": None,
            "result_text": None,
            "state": {"missions": {}},
            "queue_dir": str(self.root / "queue"),
            "default_model_ref": None,
        }
        safe_item = {
            "id": "PROOF-DOCS1",
            "title": "Conferir clareza da documentação sem BUILD",
            "acceptance": "Apontar melhoria objetiva no doc.",
            "decision": "",
        }
        safe = coord.build_mission(
            item=safe_item, stage="diagnostico", agent="A",
            worktree=str(self.workers[1]),
            paths=["docs/operations/GUIA.md"], source=None,
            result_text=None, cycle_id="PROOF-DOCS1-ciclo-1", step=1,
            state={"missions": {}}, queue_dir=str(self.root / "queue"))
        self.assertIn("sem commit, sem push, sem PR, sem merge, "
                      "sem schema/TRUST/release", safe["instructions"])
        self._write_proposal_raw("real-safe", {
            "action": "propose", "proposal_id": "real-safe",
            "item_id": "PROOF-DOCS1", "stage": "diagnostico",
            "agent": "A", "cycle_id": "PROOF-DOCS1-ciclo-1", "step": 1,
            "mission": safe,
        })
        positive_item = dict(safe_item, id="PROOF-DOCS2")
        positive = coord.build_mission(
            item=positive_item, stage="diagnostico", agent="B",
            worktree=str(self.workers[2]),
            paths=["docs/operations/GUIA.md"], source=None,
            result_text=None, cycle_id="PROOF-DOCS2-ciclo-1", step=1,
            state={"missions": {}}, queue_dir=str(self.root / "queue"))
        positive["instructions"] += (
            "\nObservação: o ajuste também precisa de merge manual.")
        self._write_proposal_raw("real-positive", {
            "action": "propose", "proposal_id": "real-positive",
            "item_id": "PROOF-DOCS2", "stage": "diagnostico",
            "agent": "B", "cycle_id": "PROOF-DOCS2-ciclo-1", "step": 1,
            "mission": positive,
        })
        result = coord_panel.approve_batch(self.root, max_items=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mission_ids"], [safe["mission_id"]])
        skipped = {s["file"]: s["reason"] for s in result["skipped"]}
        self.assertIn("termo de escalação", skipped["real-positive.json"])
        self.assertIn("merge", skipped["real-positive.json"])


class OfficeRoomsTest(unittest.TestCase):
    def _project(self, root, pid="bt", name="Better Talker"):
        state = root / "state"
        (state / "dispatcher").mkdir(parents=True, exist_ok=True)
        (state / "worktrees").mkdir(exist_ok=True)
        return {
            "id": pid, "name": name, "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(root),
            "state_dir": str(state),
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def test_corte3_three_worker_dolls_status_and_per_seat_dialog(self):
        snap = {
            "paused": False, "usage": {},
            "auto_config": {"workers": 3,
                            "max_missions_per_day": 10,
                            "max_tokens_per_day": 5000,
                            "max_paid_cost_per_day": 0},
            "coordinator_config": {},
            "pending_queue": [{
                "file": "q.json",
                "data": {"mission_id": "MISS-QUEUE-3", "agent": "C",
                         "worktree": "/tmp/state/worktrees/worker-3",
                         "model_ref": "opencode/outro-free"},
            }],
            "pending_proposals": [{
                "file": "p.json",
                "data": {"action": "propose",
                         "mission": {"mission_id": "MISS-PROP-1",
                                     "agent": "A",
                                     "worktree": "/tmp/state/worktrees/worker-1"}},
            }],
            "escalations": [], "results": [], "pending_decisions": [],
            "missions": [
                {"mission_id": "MISS-RUN-1", "state": "RUNNING",
                 "agent": "A", "attempt": 1, "model": "m1",
                 "worktree": "/tmp/state/worktrees/worker-1"},
                {"mission_id": "MISS-LIM-2", "state": "MODEL_LIMITED",
                 "agent": "B", "attempt": 2, "model": "m2",
                 "worktree": "/tmp/state/worktrees/worker-2"},
                {"mission_id": "MISS-OK-3", "state": "COMPLETED",
                 "agent": "C", "attempt": 1, "model": "m3",
                 "worktree": "/tmp/state/worktrees/worker-3"},
            ],
        }
        project = {"id": "bt", "name": "Better Talker", "color": "#3b82f6",
                   "capabilities": {"automation": True, "actions": True}}
        scene = coord_panel._agent_scene(snap, project)
        self.assertEqual(scene.count('data-doll="rich"'), 3)
        self.assertGreaterEqual(scene.count('data-model-action="seat"'), 3)
        for index in range(1, 4):
            seat = f"worker-{index}"
            self.assertIn(f'data-seat="{seat}"', scene)
            self.assertIn(f'aria-label="Modelo do assento {seat}"', scene)
            self.assertIn(f'data-seat-row="{seat}"', scene)
            self.assertIn(f'data-seat-status="{seat}"', scene)
        self.assertIn('data-state="working"', scene)
        self.assertIn('data-state="limited"', scene)
        self.assertIn('data-state="idle"', scene)
        self.assertIn('data-model="m1"', scene)
        self.assertIn('data-mission="MISS-RUN-1"', scene)
        self.assertIn('id="seat-status"', scene)
        self.assertIn('aria-live="polite"', scene)
        self.assertNotIn('data-agent=', scene)
        self.assertNotIn('Modelo do agente', scene)
        dialog = coord_panel._model_dialog_html(snap)
        self.assertIn('Modelo do assento', dialog)
        for index in range(1, 4):
            self.assertIn(f'data-model-seat="worker-{index}"', dialog)
        self.assertIn('MISS-RUN-1', dialog)
        self.assertIn('MISS-QUEUE-3', dialog)
        self.assertIn('MISS-PROP-1', dialog)
        self.assertIn('data-seat-running', dialog)
        self.assertIn("data-model-action=\"seat\"", coord_panel.PAGE_JS)
        self.assertIn("data-model-seat", coord_panel.PAGE_JS)
        self.assertIn("openModelDialog(modelTarget.dataset.seat",
                      coord_panel.PAGE_JS)

    def test_room_four_zones_mesa_decisoes_infra_archive_and_legend(self):
        snap = {
            "paused": False, "usage": {"missions": 1, "tokens": 100},
            "auto_config": {"workers": 2,
                            "default_model_ref": "opencode/hy4-flash-free",
                            "max_missions_per_day": 10,
                            "max_tokens_per_day": 5000,
                            "max_paid_cost_per_day": 0},
            "coordinator_config": {},
            "pending_queue": [], "escalations": [], "results": [],
            "pending_proposals": [{
                "file": "p.json", "mtime": None,
                "data": {"action": "propose",
                         "coordinator": {"item_id": "BL-1",
                                         "stage": "diagnostico"},
                         "mission": {"mission_id": "MISS-P-001",
                                     "worktree": "/tmp/state/worktrees/worker-1",
                                     "instructions": "docs"}},
            }],
            "pending_decisions": [{
                "id": "proposal:p.json", "kind": "proposal",
                "kind_label": "Proposta", "severity": "warn",
                "title": "BL-1 · diagnostico", "summary": "docs",
                "mission_id": "MISS-P-001", "age_seconds": None,
                "actions": ["approve"], "action": "approve",
                "target": {"file": "p.json"},
            }],
            "missions": [],
        }
        project = {"id": "bt", "name": "Better Talker", "monogram": "BT",
                   "color": "#3b82f6",
                   "capabilities": {"automation": True, "actions": True}}
        room = coord_panel._agent_scene(snap, project)
        for area in ("stations", "decisions", "infra", "archive"):
            self.assertIn(f'data-area="{area}"', room)
        self.assertIn("Mesa de Decisões", room)
        self.assertIn("O que precisa de mim agora", room)
        self.assertIn("action=\"/approve\"", room)
        self.assertIn("data-config-status", room)
        self.assertIn("data-config-rotation", room)
        self.assertIn("coord_build_gate.py", room)
        self.assertIn("data-build-slot", room)
        self.assertIn("data-ops-status", room)
        self.assertIn("coord_ops.py", room)
        self.assertIn("/api/ops-status?project=bt", room)
        # home limpa: legenda visual sai da sala principal; drawers/zonas permanecem
        self.assertNotIn('class="scene-legend"', room)
        for drawer in ("decisions", "infra", "archive", "ops"):
            self.assertIn(f'data-zone-drawer="{drawer}"', room)
        self.assertIn('class="panel scene-panel project-room hrm-floor lighting-warn"',
                      room)
        self.assertIn('data-lighting="warn"', room)

    def test_lighting_levels_all_states_and_paused_off(self):
        base_seats = [{"id": "worker-1", "state": "idle"}]
        cfg = {"budget": {"remaining": {"missions": 5, "tokens": 100}},
               "dev_window": {"active": False},
               "coordinator_auto_answer": False}
        levels = coord_panel._lighting_levels(
            seats=base_seats, decisions_count=0, config=cfg,
            ops_counts={}, paused=False)
        self.assertEqual(levels["areas"]["stations"], "dim")
        self.assertEqual(levels["areas"]["decisions"], "dim")
        self.assertEqual(levels["areas"]["infra"], "on")
        self.assertEqual(levels["areas"]["archive"], "dim")
        self.assertEqual(levels["overall"], "on")
        levels = coord_panel._lighting_levels(
            seats=base_seats, decisions_count=1, config=cfg,
            ops_counts={"queue": 1}, paused=False)
        self.assertEqual(levels["areas"]["decisions"], "warn")
        self.assertEqual(levels["areas"]["archive"], "on")
        self.assertEqual(levels["overall"], "warn")
        levels = coord_panel._lighting_levels(
            seats=[{"id": "worker-1", "state": "dirty"}],
            decisions_count=0, config=cfg, ops_counts={}, paused=False)
        self.assertEqual(levels["areas"]["stations"], "locked")
        self.assertEqual(levels["overall"], "locked")
        levels = coord_panel._lighting_levels(
            seats=base_seats, decisions_count=0,
            config=dict(cfg, config_error="auto.json inválido"),
            ops_counts={}, paused=False)
        self.assertEqual(levels["areas"]["infra"], "locked")
        exhausted = dict(cfg, budget={"remaining": {"missions": 0,
                                                    "tokens": 100}})
        levels = coord_panel._lighting_levels(
            seats=base_seats, decisions_count=0, config=exhausted,
            ops_counts={}, paused=False)
        self.assertEqual(levels["areas"]["infra"], "locked")
        levels = coord_panel._lighting_levels(
            seats=[{"id": "worker-1", "state": "limited"}],
            decisions_count=0, config=cfg, ops_counts={}, paused=False)
        self.assertEqual(levels["areas"]["stations"], "warn")
        levels = coord_panel._lighting_levels(
            seats=[{"id": "worker-1", "state": "working"}],
            decisions_count=0, config=cfg, ops_counts={}, paused=False)
        self.assertEqual(levels["areas"]["stations"], "on")
        levels = coord_panel._lighting_levels(
            seats=[{"id": "worker-1", "state": "working"}],
            decisions_count=2, config=cfg, ops_counts={"queue": 1},
            paused=True)
        self.assertEqual(levels["overall"], "off")
        self.assertEqual(set(levels["areas"].values()), {"off"})
        # PAUSED apaga as luzes da sala renderizada
        snap = {
            "paused": True, "usage": {}, "auto_config": {"workers": 1},
            "coordinator_config": {}, "pending_queue": [],
            "pending_proposals": [], "pending_decisions": [],
            "escalations": [], "results": [], "missions": [],
            "config_status": coord_panel.config_status(None, snap={
                "paused": True, "auto_config": {"workers": 1},
                "coordinator_config": {}, "usage": {}}),
        }
        room = coord_panel._agent_scene(snap, {
            "id": "bt", "name": "BT", "monogram": "BT",
            "color": "#3b82f6",
            "capabilities": {"automation": True, "actions": True}})
        self.assertIn('data-lighting="off"', room)
        self.assertIn("project-room hrm-floor lighting-off", room)

    def test_building_html_lobby_rooms_paused_lights_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            repo_bt = root / "repo-bt"
            repo_ha = root / "repo-ha"
            repo_bt.mkdir()
            repo_ha.mkdir()
            state = root / "state-bt"
            (state / "dispatcher").mkdir(parents=True)
            (state / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "workers": 2,
                "max_missions_per_day": 10, "max_tokens_per_day": 5000,
                "max_paid_cost_per_day": 0,
            }))
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {
                    "MISS-RUN": {
                        "mission_id": "MISS-RUN", "state": "RUNNING",
                        "agent": "A", "attempt": 1,
                        "worktree": str(state / "worktrees" / "worker-1"),
                        "dispatched_at": "2026-12-30T12:00:00+00:00",
                    },
                },
                "evaluations": [],
            }))
            (state / "PAUSED").write_text("pausado\n")
            config = root / "projects.json"
            config.write_text(json.dumps({
                "version": 1, "default_project": "bt",
                "projects": [
                    {"id": "bt", "name": "Better Talker",
                     "monogram": "BT", "color": "#3b82f6",
                     "repo_path": str(repo_bt), "github": "",
                     "state_dir": str(state),
                     "backlog_path": "docs/operations/BACKLOG.md",
                     "capabilities": {"automation": True, "actions": True,
                                      "budget": True}},
                    {"id": "ha", "name": "HealthAgentForms",
                     "monogram": "HA", "color": "#10b981",
                     "repo_path": str(repo_ha), "github": "",
                     "state_dir": None, "backlog_path": None,
                     "capabilities": {"automation": False, "actions": False,
                                      "budget": False},
                     "unavailable_reason": "automação ainda não configurada"},
                ],
            }))
            registry = coord_panel.load_projects(config)
            overview = coord_panel.collect_overview(
                registry, include_github=False)
            data = coord_panel.building_api(registry, overview)
            self.assertTrue(data["ok"])
            self.assertEqual(data["lobby"]["projects"], 2)
            self.assertEqual(data["lobby"]["configured"], 1)
            self.assertEqual(data["lobby"]["paused"], 1)
            by_id = {room["id"]: room for room in data["projects"]}
            self.assertEqual(by_id["bt"]["lighting"], "off")
            self.assertTrue(by_id["bt"]["paused"])
            self.assertEqual(by_id["bt"]["href"], "/?project=bt")
            self.assertEqual(by_id["ha"]["href"], "/?project=ha")
            self.assertFalse(by_id["ha"]["configured"])
            html = coord_panel._building_html(registry, overview)
            self.assertIn("Prédio", html)
            self.assertIn("data-lobby", html)
            self.assertIn("data-lobby-projects", html)
            self.assertIn("data-lobby-active", html)
            self.assertIn("data-lobby-paused", html)
            self.assertIn("class=\"building-room lighting-off\"", html)
            self.assertIn('data-project-id="bt"', html)
            self.assertIn('data-project-id="ha"', html)
            self.assertIn('href="/?project=bt"', html)
            self.assertIn('href="/?project=ha"', html)
            self.assertIn("Luzes apagadas", html)
            # sem PAUSED a sala deixa de ficar apagada
            (state / "PAUSED").unlink()
            overview = coord_panel.collect_overview(
                registry, include_github=False)
            data = coord_panel.building_api(registry, overview)
            by_id = {room["id"]: room for room in data["projects"]}
            self.assertNotEqual(by_id["bt"]["lighting"], "off")
            self.assertFalse(by_id["bt"]["paused"])

    def test_room_responsive_and_reduced_motion_css(self):
        css = coord_panel.PAGE_CSS
        self.assertIn("@media(max-width:720px)", css)
        self.assertIn("grid-template-areas:\"stations\" \"decisions\" "
                      "\"infra\" \"archive\"", css)
        combined = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
        self.assertIn(".hrm-rails.room-open .hrm-floor-grid.hrm-stage", combined)
        self.assertIn("display:block", combined)
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn(".scene-legend", css)
        self.assertIn(".building-room.lighting-off", css)
        self.assertIn(".project-room .room-zones", css)


class ResultSummaryTest(unittest.TestCase):
    SUMMARY_KEYS = {
        "verdict", "mission_id", "agent", "execution_profile", "state",
        "attempt", "model", "cost", "tokens", "paths", "diff_stat",
        "risk", "decision_hint", "result_file", "truncated",
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "state"
        (self.root / "dispatcher").mkdir(parents=True)
        (self.root / "results").mkdir()
        self.result_path = self.root / "results" / "MISS-REV-001.md"
        self.result_path.write_text(
            "# Resultado — MISS-REV-001\n\n"
            "- agente: A\n"
            "- task_type: revisao-produto\n"
            "- modelo: opencode/hy4-flash-free\n"
            "- sessão: ses_1\n"
            "- tentativa: 2\n"
            "- gravado_em: 2026-12-31T12:00:00Z\n\n"
            "---\n"
            "RESULTADO MISS-REV-001 — Veredito: APROVADO\n"
            "Critérios conferidos com evidência.\n",
            encoding="utf-8")
        (self.root / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-REV-001": {
                    "mission_id": "MISS-REV-001", "agent": "A",
                    "execution_profile": "code", "state": "COMPLETED",
                    "attempt": 2,
                    "model": {"ref": "opencode/hy4-flash-free"},
                    "paths": ["docs/operations/BACKLOG.md"],
                    "risk": "low", "qa_required": "one_reviewer",
                    "risk_reason": "só docs e testes",
                    "worktree": str(self.root / "worktrees" / "worker-1"),
                    "result_file": str(self.result_path),
                },
            },
            "evaluations": [{
                "mission_id": "MISS-REV-001", "attempt": 2,
                "cost": 0.25,
                "tokens": {"input": 700, "output": 300, "reasoning": 50},
            }],
        }), encoding="utf-8")

    def test_result_summary_contract_verdict_and_fields(self):
        summary = coord_panel.result_summary(
            "MISS-REV-001.md", state_dir=self.root)
        self.assertEqual(set(summary), self.SUMMARY_KEYS)
        self.assertEqual(list(summary), list(coord_panel.RESULT_SUMMARY_KEYS))
        self.assertEqual(summary["verdict"], "aprovado")
        self.assertEqual(summary["mission_id"], "MISS-REV-001")
        self.assertEqual(summary["agent"], "A")
        self.assertEqual(summary["execution_profile"], "code")
        self.assertEqual(summary["state"], "COMPLETED")
        self.assertEqual(summary["attempt"], 2)
        self.assertEqual(summary["model"], "opencode/hy4-flash-free")
        self.assertEqual(summary["cost"], 0.25)
        self.assertEqual(summary["tokens"], 1050.0)
        self.assertEqual(summary["paths"],
                         ["docs/operations/BACKLOG.md"])
        self.assertIn("sem diff: worktree ausente", summary["diff_stat"])
        self.assertEqual(summary["risk"], "low")
        self.assertIn("merge", summary["decision_hint"])
        self.assertEqual(summary["result_file"], "MISS-REV-001.md")
        self.assertFalse(summary["truncated"])
        # ordem alternativa (state_dir, filename) também funciona
        swapped = coord_panel.result_summary(self.root, "MISS-REV-001.md")
        self.assertEqual(swapped, summary)

    def test_verdict_parser_matches_coordinator_patterns(self):
        for text, expected in (
            ("RESULTADO M — Veredito: APROVADO COM RESSALVAS\nok",
             "aprovado_com_ressalvas"),
            ("RESULTADO M — Veredito: **REPROVADO**\n",
             "reprovado"),
            ("RESULTADO M — Veredito: APROVADO\n",
             "aprovado"),
            ("RESULTADO M — Defeito confirmado\nação",
             "defeito_confirmado"),
            ("RESULTADO M — Defeito não confirmado\n",
             "defeito_nao_confirmado"),
            ("RESULTADO M — Defeito não reproduz\n",
             "defeito_nao_confirmado"),
            ("RESULTADO M — Descoberta concluída\n",
             None),
        ):
            summary = coord_panel.result_summary(
                "MISS-REV-001.md", state_dir=self.root, text=text)
            self.assertEqual(summary["verdict"], expected, text)
            self.assertEqual(set(summary), self.SUMMARY_KEYS)
        # veredito explícito de revisão vence diagnóstico citado depois
        both = coord_panel.result_summary(
            "MISS-REV-001.md", state_dir=self.root,
            text="RESULTADO M — Veredito: REPROVADO\n"
                 "O relatório dizia defeito confirmado, mas não.")
        self.assertEqual(both["verdict"], "reprovado")

    def test_diff_compact_only_declared_paths_readonly(self):
        import subprocess
        from unittest import mock
        repo = pathlib.Path(self.tmp.name) / "worker-diff"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)],
                       check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email",
                        "t@local"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name",
                        "Teste"], check=True)
        (repo / "a.txt").write_text("um\n", encoding="utf-8")
        (repo / "untracked.txt").write_text("novo\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"],
                       check=True)
        (repo / "a.txt").write_text("um\ndois\n", encoding="utf-8")
        (repo / "fora.txt").write_text("ignorado\n", encoding="utf-8")
        state_path = self.root / "dispatcher" / "state.json"
        state = json.loads(state_path.read_text())
        record = state["missions"]["MISS-REV-001"]
        record["worktree"] = str(repo)
        record["paths"] = ["a.txt", "untracked.txt"]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        head_before = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True).stdout
        status_before = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain=v1", "-uall"],
            capture_output=True, text=True, check=True).stdout
        real_run = coord_panel.subprocess.run
        calls = []
        def spy(*args, **kwargs):
            self.assertFalse(kwargs.get("shell", False))
            calls.append(list(args[0]))
            return real_run(*args, **kwargs)
        with mock.patch.object(coord_panel.subprocess, "run",
                               side_effect=spy):
            summary = coord_panel.result_summary(
                "MISS-REV-001.md", state_dir=self.root)
        self.assertIn("a.txt", summary["diff_stat"])
        self.assertIn("1 file changed", summary["diff_stat"])
        self.assertIn("untracked.txt", summary["diff_stat"])
        self.assertNotIn("fora.txt", summary["diff_stat"])
        self.assertTrue(any("--stat" in c and "--" in c for c in calls))
        self.assertTrue(any("--numstat" in c and "--" in c for c in calls))
        self.assertTrue(any("status" in c and "-uall" in c for c in calls))
        for command in calls:
            self.assertEqual(command[0], "git")
            self.assertIn("-C", command)
            self.assertIn("--", command)
        # nunca checkout/reset/clean e worktree intacta
        for command in calls:
            for forbidden in ("checkout", "reset", "clean"):
                self.assertNotIn(forbidden, command)
        self.assertEqual((repo / "a.txt").read_text(), "um\ndois\n")
        self.assertEqual(subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True).stdout, head_before)
        self.assertEqual(subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain=v1", "-uall"],
            capture_output=True, text=True, check=True).stdout, status_before)

    def test_diff_fallbacks_limits_and_no_mutations(self):
        from unittest import mock
        state_path = self.root / "dispatcher" / "state.json"
        state_before = state_path.read_text()
        base = coord_panel.result_summary(
            "MISS-REV-001.md", state_dir=self.root)
        self.assertEqual(state_path.read_text(), state_before)
        state = json.loads(state_path.read_text())
        record = state["missions"]["MISS-REV-001"]
        record["paths"] = []
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.assertIn("paths não declarados", coord_panel.result_summary(
            "MISS-REV-001.md", state_dir=self.root)["diff_stat"])
        record["paths"] = ["a.txt"]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        missing = coord_panel.result_summary(
            "MISS-REV-001.md", state_dir=self.root)
        self.assertIn("worktree ausente", missing["diff_stat"])
        existing_wt = pathlib.Path(self.tmp.name) / "wt-existing"
        existing_wt.mkdir()
        record["worktree"] = str(existing_wt)
        state_path.write_text(json.dumps(state), encoding="utf-8")
        with mock.patch.object(coord_panel.subprocess, "run",
                               side_effect=FileNotFoundError("git")):
            unavailable = coord_panel.result_summary(
                "MISS-REV-001.md", state_dir=self.root)
        self.assertIn("git não encontrado", unavailable["diff_stat"])
        with mock.patch.object(coord_panel.subprocess, "run",
                               side_effect=coord_panel.subprocess.TimeoutExpired(
                                   "git", 5)):
            timeout = coord_panel.result_summary(
                "MISS-REV-001.md", state_dir=self.root)
        self.assertIn("timeout", timeout["diff_stat"])
        bounded, truncated = coord_panel._bounded_diff_text(
            ["\n".join(f"linha {i}" for i in range(100))],
            max_lines=5, max_chars=200)
        self.assertTrue(truncated)
        self.assertIn("truncado", bounded)
        self.assertLessEqual(len(bounded.splitlines()), 6)
        self.assertEqual(set(base), self.SUMMARY_KEYS)
        # path traversal e resultado ausente não escapam
        bad = coord_panel.result_summary("../state.json", state_dir=self.root)
        self.assertEqual(set(bad), self.SUMMARY_KEYS)
        self.assertIsNone(bad["result_file"])
        self.assertIn("inválido", bad["decision_hint"])
        self.assertFalse(coord_panel.result_content(
            "../state.json", state_dir=self.root)["ok"])
        self.assertFalse(coord_panel.result_summary(
            "nao-existe.md", state_dir=self.root)["result_file"])

    def test_error_and_blocked_decision_hints(self):
        for state_name, needle in (
                ("UNKNOWN", "reconciliar"),
                ("MODEL_LIMITED", "retomada"),
                ("BLOCKED", "bloqueio")):
            text = "RESULTADO MISS-REV-001\nsem veredito"
            summary = coord_panel.result_summary(
                "MISS-REV-001.md", state_dir=self.root, text=text,
                mission={"mission_id": "MISS-REV-001", "state": state_name,
                         "paths": [], "risk": "high", "agent": "B",
                         "execution_profile": "docs", "attempt": 3})
            self.assertEqual(summary["verdict"], None)
            self.assertIn(needle, summary["decision_hint"])
            self.assertEqual(summary["risk"], "high")
            self.assertIn("sem diff", summary["diff_stat"])
        approved_high = coord_panel.result_summary(
            "MISS-REV-001.md", state_dir=self.root,
            text="RESULTADO MISS-REV-001 — Veredito: APROVADO",
            mission={"mission_id": "MISS-REV-001", "state": "COMPLETED",
                     "paths": [], "risk": "high"})
        self.assertIn("risco alto", approved_high["decision_hint"])


class PolishObservabilityTest(unittest.TestCase):
    def _snap(self, **overrides):
        snap = {
            "paused": False,
            "usage": {"missions": 5, "tokens": 2500, "paid_cost": 0.0},
            "auto_config": {"workers": 1,
                            "max_missions_per_day": 10,
                            "max_tokens_per_day": 5000,
                            "max_paid_cost_per_day": 0.5},
            "coordinator_config": {},
            "pending_queue": [], "pending_proposals": [],
            "pending_decisions": [], "escalations": [], "results": [],
            "missions": [],
        }
        snap.update(overrides)
        return snap

    def test_default_model_ref_is_info_not_warn(self):
        cfg = coord_panel.config_status(None, snap=self._snap(
            auto_config={"workers": 1,
                         "default_model_ref": "opencode/hy4-flash-free",
                         "max_missions_per_day": 10,
                         "max_tokens_per_day": 5000,
                         "max_paid_cost_per_day": 0.5}))
        decisions = coord_panel._decisions_from_snap(
            self._snap(auto_config={"workers": 1,
                                    "default_model_ref": "opencode/hy4-flash-free"}),
            allowed=True, config=cfg, dirty=[])
        alert = next(d for d in decisions
                     if d.get("config_key") == "default_model_ref")
        self.assertEqual(alert["severity"], "info")
        self.assertEqual(coord_panel._decision_attention_count(decisions), 0)
        self.assertTrue(coord_panel._decision_is_attention({
            "severity": "warn"}))
        self.assertFalse(coord_panel._decision_is_attention({
            "severity": "info"}))
        levels = coord_panel._lighting_levels(
            seats=[{"id": "worker-1", "state": "idle"}],
            decisions_count=coord_panel._decision_attention_count(decisions),
            config=cfg, ops_counts={}, paused=False)
        self.assertEqual(levels["areas"]["infra"], "on")
        self.assertEqual(levels["areas"]["decisions"], "dim")
        self.assertNotIn("warn", levels["areas"].values())
        self.assertEqual(levels["overall"], "on")
        badges = coord_panel._config_badges_html({"config_status": cfg})
        self.assertIn('class="badge info"', badges)
        self.assertIn("informativo", badges)
        block = coord_panel._decisions_block(
            self._snap(), decisions, allowed=True)
        self.assertIn("severity-info", block)
        self.assertIn("badge info", block)
        self.assertTrue("aviso" in block.lower())
        self.assertNotIn("decision(ões)", block.replace("decisão(ões)", ""))
        # prédio não fica em warn por causa apenas desse aviso
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            state = root / "state"
            (state / "dispatcher").mkdir(parents=True)
            (state / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "workers": 1,
                "default_model_ref": "opencode/hy4-flash-free",
                "max_missions_per_day": 10, "max_tokens_per_day": 5000,
                "max_paid_cost_per_day": 0.5,
            }))
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {}, "evaluations": [],
            }))
            config = root / "projects.json"
            config.write_text(json.dumps({
                "version": 1, "default_project": "bt",
                "projects": [{
                    "id": "bt", "name": "Better Talker",
                    "monogram": "BT", "color": "#3b82f6",
                    "repo_path": str(repo), "github": "",
                    "state_dir": str(state),
                    "capabilities": {"automation": True, "actions": True,
                                     "budget": True},
                }],
            }))
            registry = coord_panel.load_projects(config)
            overview = coord_panel.collect_overview(
                registry, include_github=False)
            data = coord_panel._building_data(registry, overview)
            room = data["projects"][0]
            self.assertNotEqual(room["lighting"], "warn")
            self.assertEqual(room["pending"], 0)
            self.assertEqual(data["lobby"]["pending"], 0)

    def test_dialog_a11y_contrast_and_pt_br(self):
        snap = self._snap(
            pending_proposals=[{
                "file": "p.json",
                "data": {"action": "propose",
                         "mission": {"mission_id": "MISS-1",
                                     "worktree": "/tmp/state/worktrees/worker-1"}},
            }],
            missions=[{
                "mission_id": "MISS-RUN", "state": "RUNNING",
                "agent": "A", "attempt": 1, "model": "m",
                "worktree": "/tmp/state/worktrees/worker-1",
            }],
        )
        dialog = coord_panel._model_dialog_html(snap)
        self.assertIn('aria-modal="true"', dialog)
        self.assertIn("Padrão global", dialog)
        self.assertNotIn("Nível 2", dialog)
        self.assertIn("Modelo do assento", dialog)
        drawers = coord_panel._drawers_html()
        self.assertIn('id="confirm-dialog" aria-modal="true"', drawers)
        self.assertIn('aria-describedby="confirm-text"', drawers)
        self.assertIn('id="result-panel" role="dialog" aria-modal="true"',
                      drawers)
        js = coord_panel.PAGE_JS
        self.assertIn("const opener = document.activeElement", js)
        self.assertIn("opener.focus()", js)
        self.assertIn("Abrir sessão ao vivo", dialog)
        css = coord_panel.PAGE_CSS
        self.assertIn(":focus-visible", css)
        self.assertIn("prefers-contrast:more", css)
        self.assertIn(".badge.info", css)
        self.assertIn(".pill.info", css)
        self.assertIn(".decision-card.severity-info", css)
        self.assertIn("--muted:#b8c6d6", css)
        room = coord_panel._agent_scene(snap, {
            "id": "bt", "name": "BT", "monogram": "BT", "color": "#3b82f6",
            "capabilities": {"automation": True, "actions": True}})
        self.assertIn("Espaço do build gate", room)
        self.assertIn("Ver status de operações", room)
        self.assertNotIn("Slot do build gate", room)
        self.assertNotIn("Ver ops status", room)

    def test_per_seat_timeline_in_seats_room_and_scene_api(self):
        missions = [
            {"mission_id": "MISS-A", "state": "COMPLETED", "agent": "A",
             "attempt": 2, "model": {"ref": "opencode/a"},
             "worktree": "/tmp/state/worktrees/worker-1",
             "dispatched_at": "2026-12-30T10:00:00+00:00",
             "finished_at": "2026-12-30T10:05:00+00:00",
             "result_file": "/tmp/results/MISS-A.md"},
            {"mission_id": "MISS-B", "state": "MODEL_LIMITED", "agent": "A",
             "attempt": 1, "model": {"ref": "opencode/b"},
             "worktree": "/tmp/state/worktrees/worker-1",
             "dispatched_at": "2026-12-29T10:00:00+00:00"},
            {"mission_id": "MISS-C", "state": "RUNNING", "agent": "B",
             "attempt": 1, "model": {"ref": "opencode/c"},
             "worktree": "/tmp/state/worktrees/worker-2",
             "dispatched_at": "2026-12-31T10:00:00+00:00"},
        ]
        snap = self._snap(missions=missions, auto_config={"workers": 2})
        project = {"id": "bt", "name": "BT", "monogram": "BT",
                   "color": "#3b82f6",
                   "capabilities": {"automation": True, "actions": True}}
        seats = coord_panel._scene_seats_from_snap(snap, project)
        by_id = {seat["id"]: seat for seat in seats}
        self.assertEqual([e["mission_id"] for e in
                          by_id["worker-1"]["timeline"]],
                         ["MISS-A", "MISS-B"])
        self.assertEqual(by_id["worker-1"]["timeline"][0]["state"],
                         "COMPLETED")
        self.assertEqual(by_id["worker-2"]["timeline"][0]["mission_id"],
                         "MISS-C")
        entries = coord_panel._timeline_entries(
            [{"mission_id": f"M{i}", "state": "COMPLETED"}
             for i in range(20)])
        self.assertEqual(len(entries), 8)
        room = coord_panel._agent_scene(snap, project)
        self.assertIn('data-seat-timeline="worker-1"', room)
        self.assertIn('data-seat-timeline="worker-2"', room)
        self.assertIn("Linha do tempo · Assento 1", room)
        self.assertIn("MISS-A", room)
        self.assertIn('data-result-file="MISS-A.md"', room)
        self.assertIn("data-timeline-event", room)
        # timeline com mission_id malicioso é escapada
        bad = self._snap(missions=[{
            "mission_id": "<script>x</script>", "state": "COMPLETED",
            "worktree": "/tmp/state/worktrees/worker-1",
            "dispatched_at": "2026-12-30T10:00:00+00:00",
        }], auto_config={"workers": 1})
        bad_room = coord_panel._agent_scene(bad, project)
        self.assertNotIn("<script>x</script>", bad_room)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", bad_room)
        # /api/scene expõe timeline nos assentos
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state = root / "dispatcher"
            state.mkdir(parents=True)
            (state / "auto.json").write_text(json.dumps({
                "enabled": True, "workers": 1,
                "default_model_ref": "opencode/hy4-flash-free",
                "max_missions_per_day": 10, "max_tokens_per_day": 5000,
                "max_paid_cost_per_day": 0,
            }))
            (root / "queue").mkdir()
            (root / "queue" / "001.json").write_text(json.dumps({
                "mission_id": "MISS-TL"}))
            (root / "proposals").mkdir()
            (root / "proposals" / "p.json").write_text(json.dumps({
                "action": "propose",
                "mission": {"mission_id": "MISS-TL"}}))
            (root / "escalations").mkdir()
            (root / "escalations" / "e.json").write_text(json.dumps({
                "pr_url": "https://example.invalid/pull/1",
                "reason": "CI vermelho"}))
            (state / "state.json").write_text(json.dumps({
                "missions": {
                    "MISS-TL": {
                        "mission_id": "MISS-TL", "state": "COMPLETED",
                        "agent": "A", "attempt": 1,
                        "worktree": str(root / "worktrees" / "worker-1"),
                        "dispatched_at": "2026-12-30T10:00:00+00:00",
                        "finished_at": "2026-12-30T10:01:00+00:00",
                        "model": {"ref": "opencode/x"},
                    },
                },
                "evaluations": [],
            }))
            project_cfg = {
                "id": "bt", "name": "BT", "monogram": "BT",
                "color": "#3b82f6", "state_dir": str(root),
                "capabilities": {"automation": True, "actions": True},
            }
            registry = {
                "version": 1, "default_project": "bt",
                "projects": [project_cfg], "source": "test",
            }
            scene = coord_panel.scene_api("bt", registry)
            self.assertTrue(scene["ok"])
            timeline = scene["seats"][0]["timeline"]
            self.assertEqual(timeline[0]["mission_id"], "MISS-TL")
            self.assertEqual(timeline[0]["state"], "COMPLETED")
            areas = {a["id"]: a["lighting"] for a in scene["areas"]}
            self.assertEqual(areas["decisions"], "dim")
            self.assertEqual(areas["infra"], "on")
            self.assertNotEqual(scene["lighting"], "warn")

    def test_daily_usage_bar_and_summary_thresholds(self):
        normal = coord_panel._daily_usage_summary(
            {"missions": 5, "tokens": 2500, "paid_cost": 0.0},
            {"missions": 10, "tokens": 5000, "paid_cost": 0.5})
        self.assertEqual(normal["percent"], 50.0)
        self.assertEqual(normal["level"], "normal")
        warn = coord_panel._daily_usage_summary(
            {"missions": 9, "tokens": 100, "paid_cost": 0.0},
            {"missions": 10, "tokens": 5000, "paid_cost": 0.5})
        self.assertEqual(warn["level"], "warn")
        over = coord_panel._daily_usage_summary(
            {"missions": 11, "tokens": 100, "paid_cost": 0.0},
            {"missions": 10, "tokens": 5000, "paid_cost": 0.5})
        self.assertEqual(over["percent"], 100.0)
        self.assertEqual(over["level"], "over")
        zero = coord_panel._daily_usage_summary(
            {"missions": 0, "tokens": 0, "paid_cost": 0.0},
            {"missions": 0, "tokens": 0, "paid_cost": 0})
        self.assertEqual(zero["percent"], 0.0)
        zero_used = coord_panel._daily_usage_summary(
            {"missions": 1, "tokens": 0, "paid_cost": 0.0},
            {"missions": 0, "tokens": 5000, "paid_cost": 0})
        self.assertEqual(zero_used["percent"], 100.0)
        snap = self._snap(auto_config={
            "workers": 1, "max_missions_per_day": 10,
            "max_tokens_per_day": 5000, "max_paid_cost_per_day": 0.5})
        bar = coord_panel._daily_usage_bar_html(snap)
        self.assertIn('data-daily-usage-bar', bar)
        self.assertIn('data-usage-percent="50.0"', bar)
        self.assertIn('data-usage-level="normal"', bar)
        self.assertIn('role="progressbar"', bar)
        self.assertIn('aria-valuenow="50"', bar)
        self.assertIn('width:50.0%', bar)
        self.assertIn("Uso do dia", bar)
        self.assertIn("5 / 10 missões", bar)
        cfg = coord_panel.config_status(None, snap=snap)
        self.assertEqual(cfg["daily_usage"]["percent"], 50.0)
        page = coord_panel.render(snap)
        self.assertIn('id="usage-region" data-region="usage"', page)
        self.assertIn('data-daily-usage-bar', page)
        self.assertIn('/api/result-summary', coord_panel.PAGE_JS)
        self.assertNotIn("agentsUrl()", coord_panel.PAGE_JS)
        self.assertGreaterEqual(coord_panel.PAGE_JS.count("fetch(sceneUrl()"), 2)


class MentorLlmPanelTest(unittest.TestCase):
    def _result(self):
        return {
            "verdict": "aprovado", "mission_id": "MISS-R-001",
            "agent": "A", "execution_profile": "code",
            "state": "COMPLETED", "attempt": 1,
            "model": "opencode/hy4-flash-free", "cost": 0.0,
            "tokens": 100.0, "paths": ["a.kt"],
            "diff_stat": "a.kt | 2 +-", "risk": "low",
            "decision_hint": "pronto para merge (exige autorização expressa)",
            "result_file": "MISS-R-001.md", "truncated": False,
        }

    def _decisions(self):
        return [
            {"id": "proposal:p.json", "kind": "proposal",
             "severity": "warn", "title": "BL-1 · diagnostico",
             "summary": "docs", "mission_id": "MISS-P-001",
             "action": "approve", "actions": ["approve"],
             "target": {"file": "p.json"}},
            {"id": "config:default_model_ref", "kind": "config_alert",
             "config_key": "default_model_ref", "severity": "info",
             "title": "Modelo padrão fixo (informativo)",
             "summary": "rotação AUTO-9 desligada",
             "actions": [], "action": None,
             "target": {"default_model_ref": "opencode/hy4-flash-free"}},
        ]

    def _config(self):
        return {
            "rotation_active": False,
            "default_model_ref": "opencode/hy4-flash-free",
            "dev_window": {"active": False},
            "coordinator_auto_answer": False,
            "question_timeout_seconds": 900,
            "paused": False,
            "daily_usage": {"percent": 10.0, "level": "normal"},
            "mentor": {"enabled": True,
                       "max_messages_per_day": 20,
                       "max_tokens_per_day": 200000,
                       "timeout_seconds": 120,
                       "model_ref": "opencode/muse-ember-1.1-free#high"},
        }

    def _project(self, root):
        state = root / "state"
        (state / "dispatcher").mkdir(parents=True, exist_ok=True)
        return {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(root),
            "state_dir": str(state),
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def test_mentor_brief_is_sanitized_context_with_sha(self):
        import coord_mentor
        decisions = self._decisions()
        result = self._result()
        result["paths"] = ["/home/alguem/segredo/x.kt", "docs/ok.md"]
        ctx = {
            "result": result,
            "password": "hunter2",
            "credential": "cred",
            "nested": {"token": "tok", "path": "/tmp/state/a"},
        }
        brief = coord_panel.mentor_brief(
            {"pending_decisions": decisions, "results": []},
            result=ctx["result"], decisions=decisions,
            config=self._config(),
            ops_counts={"queue": 1, "proposals": 1, "escalations": 0,
                        "dirty": 1})
        for key in ("headline", "what_happened", "why", "options",
                    "decisions", "info_notes", "result", "config",
                    "ops_status", "coordinator", "context_sha256"):
            self.assertIn(key, brief)
        self.assertEqual(brief["coordinator"]["mode"],
                         "coordinator_explain_state")
        self.assertTrue(brief["coordinator"]["read_only"])
        for old in ("mode", "read_only", "llm", "autonomy"):
            self.assertNotIn(old, brief)
        self.assertEqual(len(brief["context_sha256"]), 64)
        self.assertEqual(brief["context_sha256"],
                         coord_mentor.context_sha256(brief))
        blob = json.dumps(brief, ensure_ascii=False)
        self.assertNotIn("/home/alguem", blob)
        self.assertNotIn("/tmp/state", blob)
        self.assertIn("<caminho-absoluto>", blob)
        self.assertIn("docs/ok.md", blob)
        self.assertEqual(set(brief["result"]),
                         set(coord_panel.RESULT_SUMMARY_KEYS))
        self.assertIn("MISS-R-001", brief["what_happened"])
        self.assertIn("cartão da proposta", " ".join(brief["options"]))
        self.assertIn("pronto para merge", brief["why"])

    def test_mentor_html_llm_read_only_and_conversation_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            state = pathlib.Path(project["state_dir"])
            (state / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "mentor_enabled": True,
                "mentor_max_messages_per_day": 20,
                "mentor_max_tokens_per_day": 200000,
                "mentor_timeout_seconds": 120,
                "mentor_model_ref": "opencode/muse-ember-1.1-free#high",
            }))
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {}, "evaluations": []}))
            history = [{
                "question": "<script>alert(1)</script> pergunta",
                "answer": "Resposta <img src=x onerror=2> segura",
                "asked_at": "2026-12-31T10:00:00Z",
                "model_ref": "opencode/muse-ember-1.1-free#high",
                "tokens": 100,
                "context_sha256": "a" * 64,
            }]
            import coord_mentor
            coord_mentor._write_json_atomic(
                coord_mentor.history_path(state, "bt"), history)
            snap = {"pending_decisions": self._decisions(),
                    "results": []}
            html = coord_panel._mentor_html(
                snap, project, result=self._result(),
                decisions=self._decisions(), config=self._config())
            for needle in (
                    "data-mentor-panel",
                    'data-mentor-mode="llm_read_only"',
                    "somente leitura",
                    "LLM ligado", "data-mentor-status",
                    "data-mentor-badge", "data-mentor-usage",
                    "data-mentor-history", "data-mentor-entry",
                    'aria-live="polite"', 'action="/mentor-ask"',
                    'name="question"', '<label for="mentor-question">',
                    'action="/mentor-clear"', "data-mentor-facts",
                    "Fatos consultados", "context_sha256",
                    'action="/mentor-intent"',
                    'data-mentor-bridge="coordinator"',
                    "Salvar intenção na Mesa de Decisões",
                    "Perguntar ao mentor", "Limpar conversa"):
                self.assertIn(needle, html, needle)
            self.assertNotIn("<script>alert(1)</script>", html)
            self.assertNotIn("<img src=x onerror=2>", html)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
            self.assertNotIn("leitura determinística", html)
            self.assertNotIn("deterministic_read_only", html)
            # o bloco mentor não traz ações de decisão/execução
            panel_part = html.split("data-mentor-panel", 1)[1]
            for forbidden in ('action="/approve', 'action="/merge',
                              'action="/resume', 'action="/set-',
                              'action="/archive', 'data-result-file'):
                self.assertNotIn(forbidden, panel_part)
            self.assertEqual(panel_part.count("<form"), 3)
            room = coord_panel._agent_scene(
                snap, project, decisions=self._decisions())
            self.assertIn("data-mentor-panel", room)
            self.assertIn('data-mentor-mode="llm_read_only"', room)
            self.assertLess(room.find('data-area="decisions"'),
                            room.find("data-mentor-panel"))
            # mentor em drawer próprio (FAB)
            self.assertIn('data-zone-drawer="mentor"', room)
            self.assertIn('data-mentor-fab', room)
            self.assertNotIn('data-drawer-section="mentor"', room.split('id="zone-decisions"')[1].split('</section>')[0])

    def test_mentor_html_disabled_info_badge_pending_and_last_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            state = pathlib.Path(project["state_dir"])
            (state / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "mentor_enabled": False}))
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {}, "evaluations": []}))
            html = coord_panel._mentor_html(
                {"pending_decisions": []}, project, decisions=[])
            self.assertIn("badge info", html)
            self.assertIn("LLM desligado (opt-in)", html)
            self.assertIn("mentor_enabled", html)
            self.assertIn(" disabled", html)
            self.assertNotIn('badge warn" data-mentor-badge', html)
            cfg = coord_panel.config_status(state)
            self.assertFalse(cfg["mentor"]["enabled"])
            badges = coord_panel._config_badges_html({"config_status": cfg})
            self.assertIn("Mentor LLM desligado (opt-in)", badges)
            self.assertIn('class="badge info"', badges)
            decisions = coord_panel._decisions_from_snap(
                {"pending_decisions": [],
                 "config_status": cfg}, allowed=True, config=cfg)
            self.assertFalse(any(d.get("config_key") == "mentor"
                                 for d in decisions))
            # habilitado + pending + last_error + histórico
            (state / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "mentor_enabled": True,
                "mentor_max_messages_per_day": 2,
                "mentor_max_tokens_per_day": 20000,
                "mentor_timeout_seconds": 120}))
            (state / "mentor").mkdir(mode=0o700, exist_ok=True)
            (state / "mentor" / "bt.request.json").write_text(json.dumps({
                "request_id": "r1", "question": "Pergunta em andamento",
                "started_at": "2026-12-31T10:00:00Z",
                "context_sha256": "b" * 64}))
            (state / "mentor" / "bt.last_error.json").write_text(json.dumps({
                "error": "timeout simulado", "at": "2026-12-31T10:00:00Z"}))
            html = coord_panel._mentor_html(
                {"pending_decisions": []}, project, decisions=[])
            self.assertIn("data-mentor-pending", html)
            self.assertIn("Mentor está pensando", html)
            self.assertIn("data-mentor-error", html)
            self.assertIn("timeout simulado", html)
            self.assertIn("LLM ligado", html)
            self.assertIn("mensagens hoje 0/2", html)
            self.assertIn("tokens 0/20 mil", html)

    def test_mentor_brief_includes_coordinator_explain_state(self):
        import coord_mentor
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            state = pathlib.Path(project["state_dir"])
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {}, "evaluations": []}))
            (state / "proposals").mkdir(parents=True, exist_ok=True)
            (state / "proposals" / "p.json").write_text(json.dumps({
                "action": "propose",
                "mission": {
                    "mission_id": "MISS-PROP-001", "agent": "A",
                    "paths": ["docs/operations/X.md"], "risk": "low",
                    "task_type": "diagnostico-docs",
                    "coordinator": {
                        "item_id": "BL-115", "stage": "diagnostico",
                        "cycle_id": "BL-115-ciclo-1", "step": 1},
                },
                "reason": "proposta de teste",
            }))
            brief = coord_panel.mentor_brief(
                {"pending_decisions": [], "results": []}, project=project,
                result=None, decisions=[], config=self._config())
            coord = brief["coordinator"]
            self.assertTrue(coord["ok"])
            self.assertEqual(coord["mode"], "coordinator_explain_state")
            self.assertTrue(coord["read_only"])
            self.assertEqual(coord["counts"]["pending_proposals"], 1)
            self.assertEqual(coord["proposals"][0]["mission_id"],
                             "MISS-PROP-001")
            self.assertIn("Proposta gerada pelo coordenador",
                          coord["proposals"][0]["why"])
            self.assertIn("Proposta gerada pelo coordenador", brief["why"])
            self.assertEqual(brief["context_sha256"],
                             coord_mentor.context_sha256(brief))
            blob = json.dumps(brief, ensure_ascii=False)
            self.assertNotIn(str(root), blob)

    def test_mentor_async_popen_and_clear_helpers(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            state = pathlib.Path(project["state_dir"])
            (state / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "mentor_enabled": True,
                "mentor_max_messages_per_day": 20,
                "mentor_max_tokens_per_day": 200000}))
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {}, "evaluations": []}))
            before = (state / "dispatcher" / "state.json").read_text()
            fake_proc = mock.Mock()
            fake_proc.pid = 4321
            fake_proc.wait.return_value = 0
            with mock.patch.object(coord_panel.subprocess, "Popen",
                                   return_value=fake_proc) as popen:
                result = coord_panel.mentor_ask_async(
                    state_dir=state, project_id="bt",
                    question="O que fazer?",
                    project=project, repo=root)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["state"], "THINKING")
            self.assertEqual(result["pid"], 4321)
            self.assertIn("context_sha256", result)
            cmd = popen.call_args.args[0]
            self.assertIn("coord_mentor.py", cmd[1])
            self.assertIn("--request-file", cmd)
            self.assertIn("--authorized-by", cmd)
            self.assertIn("painel", cmd)
            import coord_mentor
            request_file = coord_mentor.request_path(state, "bt")
            self.assertTrue(request_file.is_file())
            request_file.unlink()
            self.assertEqual((state / "dispatcher" / "state.json").read_text(),
                             before)
            # desligado bloqueia sem Popen
            (state / "dispatcher" / "auto.json").write_text(json.dumps({
                "enabled": True, "mentor_enabled": False}))
            with mock.patch.object(coord_panel.subprocess, "Popen") as popen2:
                disabled = coord_panel.mentor_ask_async(
                    state_dir=state, project_id="bt",
                    question="Oi", project=project, repo=root)
            self.assertFalse(disabled["ok"])
            self.assertIn("desligado", disabled["error"])
            popen2.assert_not_called()
            # clear arquiva histórico
            coord_mentor._write_json_atomic(
                coord_mentor.history_path(state, "bt"),
                [{"question": "q", "answer": "a"}])
            cleared = coord_panel.mentor_clear(state, "bt")
            self.assertTrue(cleared["ok"], cleared)
            self.assertTrue(pathlib.Path(cleared["archived"]).is_file())
            self.assertEqual(coord_mentor.read_history(state, "bt"), [])
            audit = [json.loads(line) for line in
                     (state / "approvals.jsonl").read_text().splitlines()]
            self.assertEqual(audit[-1]["action"], "mentor_clear")



class MentorBridgeTest(unittest.TestCase):
    def setUp(self):
        import coord_mentor
        self.coord_mentor = coord_mentor
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.repo = self.root / "repo"
        (self.repo / "docs" / "operations").mkdir(parents=True)
        (self.repo / "docs" / "operations" / "AGENT_KERNEL.md").write_text(
            "# Kernel\n", encoding="utf-8")
        (self.repo / "docs" / "operations" / "X.md").write_text(
            "# X\n", encoding="utf-8")
        (self.repo / "app" / "src").mkdir(parents=True)
        (self.repo / "app" / "src" / "Foo.kt").write_text(
            "class Foo\n", encoding="utf-8")
        self.state = self.root / "state-bt"
        (self.state / "dispatcher").mkdir(parents=True)
        (self.state / "proposals").mkdir()
        (self.state / "queue").mkdir()
        self.state_file = self.state / "dispatcher" / "state.json"
        self.auto_file = self.state / "dispatcher" / "auto.json"
        self.write_auto()
        self.state_file.write_text(json.dumps({
            "missions": {}, "evaluations": [], "model_limits": {}}))
        self.project = {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(self.repo),
            "state_dir": str(self.state), "github": "",
            "backlog_path": "docs/operations/BACKLOG.md",
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def write_auto(self, **overrides):
        cfg = {
            "enabled": True, "workers": 2,
            "max_missions_per_day": 10,
            "max_tokens_per_day": 500_000,
            "max_paid_cost_per_day": 0.5,
            "mentor_enabled": True,
        }
        cfg.update(overrides)
        self.auto_file.write_text(json.dumps(cfg), encoding="utf-8")
        return cfg

    def mission(self, mission_id="MISS-INT-001", *,
                paths=None, agent="A", instructions=None,
                execution_profile="docs", model_ref=None,
                paid_criterion=None, paid_justification=None):
        mission = {
            "mission_id": mission_id,
            "agent": agent,
            "worktree": str(self.repo),
            "scope": "Atualizar a documentação de teste",
            "instructions": instructions or (
                "Atualize docs/operations/X.md com cuidado; sem commit, "
                "sem push, sem PR, sem merge, sem schema/TRUST/release."),
            "task_type": "diagnostico-docs",
            "authorization_reference": "autorizacao-teste",
            "question_policy": "allow",
            "question_auto_answer": "off",
            "execution_profile": execution_profile,
            "permission_profile": "read_only",
            "paths": list(paths or ["docs/operations/X.md"]),
            "coordinator": {
                "cycle_id": "BL-777-ciclo-1", "item_id": "BL-777",
                "stage": "diagnostico", "step": 1},
        }
        if model_ref:
            mission["model_ref"] = model_ref
        if paid_criterion:
            mission["paid_criterion"] = paid_criterion
        if paid_justification:
            mission["paid_justification"] = paid_justification
        return mission

    def write_proposal(self, mission, name="p-intent.json"):
        data = {
            "action": "propose", "proposal_id": "prop-" + mission["mission_id"],
            "mission": mission, "reason": "proposta de teste",
            "item_id": "BL-777", "stage": "diagnostico",
            "cycle_id": "BL-777-ciclo-1",
        }
        path = self.state / "proposals" / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def create_intent(self, mission=None, *, text="Intenção de teste",
                      proposal_file="", item_id="", paths=""):
        result = coord_panel.mentor_intent_create(
            state_dir=self.state, project_id="bt", text=text,
            proposal_file=proposal_file, item_id=item_id, paths=paths,
            mission=mission, project=self.project, repo=self.repo)
        self.assertTrue(result.get("ok"), result)
        return result

    def test_intent_decision_forward_proposal_dedup_and_audit(self):
        import hashlib
        mission = self.mission()
        intent = self.create_intent(mission)
        intent_file = (self.coord_mentor.intents_dir(self.state) /
                       intent["file"])
        self.assertTrue(intent_file.is_file())
        self.assertEqual(intent_file.stat().st_mode & 0o777, 0o600)
        decisions = coord_panel.pending_decisions(
            self.state, allowed=True, project_id="bt")
        cards = [d for d in decisions if d.get("kind") == "mentor_intent"]
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual(card["action"], "forward")
        self.assertIn("forward", card["actions"])
        self.assertEqual(card["target"]["intent_id"], intent["intent_id"])
        self.assertEqual(card["severity"], "warn")
        html = coord_panel._decisions_block(
            {"paused": False}, decisions, allowed=True)
        self.assertIn('action="/mentor-forward"', html)
        self.assertIn('data-confirm="', html)
        self.assertIn("Encaminhar ao coordenador", html)
        self.assertIn(intent["intent_id"], html)
        self.assertIn("askConfirm", coord_panel.PAGE_JS)
        # não muta state.json; nada na fila
        state_before = hashlib.sha256(self.state_file.read_bytes()).hexdigest()
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "PROPOSAL_CREATED")
        self.assertFalse(result["enqueued"])
        self.assertEqual(result["mission_id"], "MISS-INT-001")
        proposal_path = pathlib.Path(result["proposal_file"])
        self.assertTrue(proposal_path.is_file())
        self.assertEqual(proposal_path.parent, self.state / "proposals")
        proposal = json.loads(proposal_path.read_text())
        self.assertEqual(proposal["action"], "propose")
        self.assertEqual(proposal["mission"]["mission_id"], "MISS-INT-001")
        self.assertEqual(proposal["mission"]["risk"], "low")
        self.assertEqual(list((self.state / "queue").glob("*.json")), [])
        self.assertEqual(
            hashlib.sha256(self.state_file.read_bytes()).hexdigest(),
            state_before)
        stored_intent = json.loads(intent_file.read_text())
        self.assertEqual(stored_intent["status"], "forwarded")
        self.assertEqual(stored_intent["mission_id"], "MISS-INT-001")
        self.assertEqual(stored_intent["proposal_name"],
                         proposal_path.name)
        self.assertEqual(coord_panel._mentor_intents_for_project(
            self.state, "bt"), [])
        decisions = coord_panel.pending_decisions(
            self.state, allowed=True, project_id="bt")
        self.assertFalse(any(d.get("kind") == "mentor_intent"
                             for d in decisions))
        self.assertTrue(any(d.get("kind") == "proposal"
                            for d in decisions))
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        records = [row for row in audit
                   if row.get("action") == "mentor_forward"]
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["authorized_by"], "painel")
        self.assertEqual(record["intent_id"], intent["intent_id"])
        self.assertEqual(record["mission_id"], "MISS-INT-001")
        self.assertEqual(record["proposal_name"], proposal_path.name)
        self.assertFalse(record["enqueued"])
        self.assertEqual(record["risk"], "low")
        # reencaminhar dedup: não cria segunda proposta nem auditoria
        again = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertFalse(again["ok"])
        self.assertIn("dedup", again["error"])
        self.assertEqual(len(list((self.state / "proposals").glob("*.json"))),
                         1)
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(len([r for r in audit
                              if r.get("action") == "mentor_forward"]), 1)
        # nova intenção para a mesma missão também deduplica
        second = self.create_intent(mission, text="Outra redação")
        dedup = coord_panel.mentor_forward(
            self.state, "bt", second["intent_id"], repo=self.repo)
        self.assertFalse(dedup["ok"])
        self.assertIn("dedup", dedup["error"])
        self.assertEqual(len(list((self.state / "proposals").glob("*.json"))),
                         1)
        # intenção existente (proposta já registrada) é validada e marcada
        mission2 = self.mission("MISS-INT-002")
        proposal_file = self.write_proposal(mission2, "p-intent2.json")
        third = self.create_intent(text="Encaminhar proposta existente",
                                   proposal_file=proposal_file.name)
        before_files = sorted(p.name for p in (self.state / "proposals")
                              .glob("*.json"))
        forwarded3 = coord_panel.mentor_forward(
            self.state, "bt", third["intent_id"], repo=self.repo)
        self.assertTrue(forwarded3["ok"], forwarded3)
        self.assertEqual(forwarded3["proposal_name"], proposal_file.name)
        self.assertEqual(sorted(p.name for p in (self.state / "proposals")
                                .glob("*.json")), before_files)
        self.assertEqual(list((self.state / "queue").glob("*.json")), [])

    def test_forward_validations_gates_leave_intent_pending(self):
        import hashlib
        self.write_auto()
        intent = self.create_intent(self.mission("MISS-GATE-001"))
        # PAUSED raiz e dispatcher
        (self.state / "PAUSED").write_text("pausado\n")
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("PAUSED", result["error"])
        (self.state / "PAUSED").unlink()
        (self.state / "dispatcher" / "PAUSED").write_text("pausado\n")
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("PAUSED", result["error"])
        (self.state / "dispatcher" / "PAUSED").unlink()
        # Fase 2 desligada e orçamento diário
        self.write_auto(enabled=False)
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("Fase 2 desligada", result["error"])
        self.write_auto(max_missions_per_day=0)
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("orçamento diário", result["error"])
        self.write_auto()
        # validate_mission
        bad = self.create_intent({"mission_id": "MISS-BAD-001"},
                                 text="missão inválida")
        result = coord_panel.mentor_forward(
            self.state, "bt", bad["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("validate_mission", result["error"])
        # classify_risk high
        high = self.create_intent(
            self.mission("MISS-HIGH-001", paths=["app/src/Foo.kt"],
                         execution_profile="code"), text="risco alto")
        result = coord_panel.mentor_forward(
            self.state, "bt", high["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("classify_risk", result["error"])
        # ESCALATION_KEYWORDS no texto da intenção
        escalation = self.create_intent(
            self.mission("MISS-ESC-001"), text="Quero decidir o merge")
        result = coord_panel.mentor_forward(
            self.state, "bt", escalation["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("escalação", result["error"])
        # D-014 modelo pago
        paid = self.create_intent(
            self.mission("MISS-PAID-001",
                         model_ref="opencode-go/deepseek-v4.1-flash#high",
                         paid_criterion="qualidade",
                         paid_justification="teste"),
            text="modelo pago")
        result = coord_panel.mentor_forward(
            self.state, "bt", paid["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("pago/override D-014", result["error"])
        # WIP: agente ativo igual em outra missão
        (self.state_file).write_text(json.dumps({
            "missions": {
                "MISS-ACT-001": {
                    "mission_id": "MISS-ACT-001", "state": "RUNNING",
                    "agent": "A", "paths": ["docs/operations/OTHER.md"],
                    "worktree": str(self.repo / "worktrees" / "worker-1"),
                },
            },
            "evaluations": [], "model_limits": {}}))
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("WIP", result["error"])
        # trava por paths: missão ativa escritora no mesmo path
        (self.state_file).write_text(json.dumps({
            "missions": {
                "MISS-ACT-002": {
                    "mission_id": "MISS-ACT-002", "state": "RUNNING",
                    "agent": "B", "permission_profile": "declared",
                    "permissions": [
                        {"action": "*", "resource": "*",
                         "effect": "deny"},
                        {"action": "edit",
                         "resource": "docs/operations/X.md",
                         "effect": "allow"}],
                    "paths": ["docs/operations/X.md"],
                    "worktree": str(self.repo / "worktrees" / "worker-2"),
                },
            },
            "evaluations": [], "model_limits": {}}))
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertFalse(result["ok"])
        self.assertIn("trava por paths", result["error"])
        # todas as recusas preservam a intenção pendente, sem proposta,
        # sem fila e sem auditoria mentor_forward
        pending = coord_panel._mentor_intents_for_project(self.state, "bt")
        ids = {item["intent_id"] for item in pending}
        for item in (intent, bad, high, escalation, paid):
            self.assertIn(item["intent_id"], ids)
        self.assertEqual(list((self.state / "proposals").glob("*.json")), [])
        self.assertEqual(list((self.state / "queue").glob("*.json")), [])
        self.assertFalse((self.state / "approvals.jsonl").exists())
        # limpa o estado ativo; agora o caminho feliz funciona
        self.state_file.write_text(json.dumps({
            "missions": {}, "evaluations": [], "model_limits": {}}))
        before_success = hashlib.sha256(
            self.state_file.read_bytes()).hexdigest()
        ok = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(len(list((self.state / "proposals").glob("*.json"))),
                         1)
        self.assertEqual(list((self.state / "queue").glob("*.json")), [])
        self.assertEqual(
            hashlib.sha256(self.state_file.read_bytes()).hexdigest(),
            before_success)


    def test_forward_by_backlog_item_uses_coordinator_proposal(self):
        backlog = self.repo / "docs" / "operations" / "BACKLOG.md"
        backlog.write_text(
            "# BACKLOG\n\n"
            "### BL-777 — Guia de operação\n\n"
            "- **Tipo/prioridade:** docs · P2\n"
            "- **Paths prováveis:** `docs/operations/X.md`\n"
            "- **Critério de aceite:** guia atualizado.\n"
            "- **Estado/próxima ação:** `pronto` — diagnóstico.\n"
            "- **Decisão de Guilherme:** só o merge.\n",
            encoding="utf-8")
        intent = self.create_intent(
            text="Quero que o coordenador proponha a próxima etapa do "
                 "guia de operação",
            item_id="BL-777")
        result = coord_panel.mentor_forward(
            self.state, "bt", intent["intent_id"], repo=self.repo,
            backlog_path=str(backlog))
        self.assertTrue(result["ok"], result)
        proposal_path = pathlib.Path(result["proposal_file"])
        self.assertTrue(proposal_path.is_file())
        proposal = json.loads(proposal_path.read_text())
        self.assertEqual(proposal["action"], "propose")
        self.assertEqual(proposal["mission"]["coordinator"]["item_id"],
                         "BL-777")
        self.assertEqual(proposal["mission"]["execution_profile"], "docs")
        self.assertEqual(proposal["mission"]["risk"], "low")
        self.assertEqual(proposal["mission"]["paths"],
                         ["docs/operations/X.md"])
        self.assertEqual(list((self.state / "queue").glob("*.json")), [])
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        record = [r for r in audit
                  if r.get("action") == "mentor_forward"][-1]
        self.assertEqual(record["item_id"], "BL-777")
        self.assertEqual(record["mission_id"], result["mission_id"])
        self.assertFalse(record["enqueued"])


class OfficeFirstLandingTest(unittest.TestCase):
    def _setup(self, tmp):
        import coord_mentor
        root = pathlib.Path(tmp)
        repo_bt = root / "repo-bt"
        repo_ha = root / "repo-ha"
        repo_bt.mkdir()
        repo_ha.mkdir()
        state = root / "state-bt"
        (state / "dispatcher").mkdir(parents=True)
        (state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 2,
            "max_missions_per_day": 10, "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 0,
        }))
        (state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-RUN": {
                    "mission_id": "MISS-RUN", "state": "RUNNING",
                    "agent": "A", "attempt": 1,
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "dispatched_at": "2026-12-30T12:00:00+00:00",
                },
            },
            "evaluations": [],
        }))
        intent = coord_mentor.create_intent(
            state, "bt", "Encaminhar a ideia discutida com o mentor",
            item_id="BL-115")
        config = root / "projects.json"
        config.write_text(json.dumps({
            "version": 1, "default_project": "bt",
            "projects": [
                {"id": "bt", "name": "Better Talker", "monogram": "BT",
                 "color": "#3b82f6", "repo_path": str(repo_bt),
                 "github": "", "state_dir": str(state),
                 "backlog_path": "docs/operations/BACKLOG.md",
                 "capabilities": {"automation": True, "actions": True,
                                  "budget": True}},
                {"id": "ha", "name": "HealthAgentForms", "monogram": "HA",
                 "color": "#10b981", "repo_path": str(repo_ha),
                 "github": "", "state_dir": None, "backlog_path": None,
                 "capabilities": {"automation": False, "actions": False,
                                  "budget": False},
                 "unavailable_reason": "automação ainda não configurada"},
            ],
        }), encoding="utf-8")
        registry = coord_panel.load_projects(config)
        overview = coord_panel.collect_overview(
            registry, include_github=False)
        return root, state, registry, overview, intent

    def test_office_first_landing_room_minimap_strip_and_drawers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, state, registry, overview, intent = self._setup(tmp)
            bt = coord_panel.get_project(registry, "bt")
            entry = next(e for e in overview["entries"]
                         if e["project"]["id"] == "bt")
            attention = coord_panel._project_attention_items(
                bt, entry["snapshot"])
            mentor_items = [item for item in attention
                            if item.get("kind") == "mentor_intent"]
            self.assertEqual(len(mentor_items), 1)
            self.assertEqual(mentor_items[0]["project_id"], "bt")
            self.assertEqual(mentor_items[0]["target"]["intent_id"],
                             intent["intent_id"])
            self.assertEqual(mentor_items[0]["actions"], ["forward"])
            self.assertFalse(mentor_items[0]["read_only"])
            self.assertTrue(any(item.get("kind") == "mentor_intent"
                                for item in overview["attention"]))
            strip = coord_panel._attention_strip_html(
                entry["snapshot"], bt, attention_items=attention)
            self.assertIn("data-attention-strip", strip)
            self.assertIn('data-mentor-intents="1"', strip)
            self.assertIn('data-attention-kind="mentor_intent"', strip)
            self.assertIn("Intenção do mentor", strip)
            self.assertIn("Encaminhar a ideia discutida com o mentor", strip)
            self.assertIn('data-drawer-open="decisions"', strip)
            self.assertIn("askConfirm", coord_panel.PAGE_JS)
            minimap = coord_panel._building_minimap_html(
                coord_panel._building_data(registry, overview),
                "bt", registry=registry)
            self.assertIn("data-building-minimap", minimap)
            self.assertIn('data-minimap-project="bt"', minimap)
            self.assertIn('data-minimap-project="ha"', minimap)
            self.assertIn('aria-current="page"', minimap)
            self.assertIn("minimap-badge", minimap)
            page = coord_panel._render_project_page(
                registry, bt, entry["snapshot"], entry["summary"],
                seats=entry["seats"],
                building=coord_panel._building_data(registry, overview))
            for needle in (
                    'data-page="project"', 'data-office-first="1"',
                    'data-zone-drawers="decisions,mentor,infra,archive,timeline,ops"',
                    "data-attention-strip", "data-attention-kind=",
                    'data-region="attention-strip"',
                    'data-drawer-open="decisions"',
                    'data-drawer-open="infra"',
                    'data-drawer-open="archive"',
                    'aria-controls="zone-decisions"',
                    'aria-expanded="false"',
                    'id="zone-decisions"',
                    'data-zone-drawer="decisions"',
                    'data-zone-drawer="infra"',
                    'data-zone-drawer="archive"',
                    'data-drawer-close',
                    'id="zone-drawer-backdrop"'):
                self.assertIn(needle, page, needle)
            # landing não traz o painel completo do prédio
            self.assertNotIn('class="panel building-panel"', page)
            self.assertNotIn('class="building-grid"', page)
            # intenção do mentor nasceu no HUD/attention global
            self.assertIn("Intenção do mentor", page)
            self.assertIn("Mentor / Supervisor", page)
            # palco HRM único; HUD compacto no topo e Operação como drawer
            self.assertIn('data-hrm-floor="1"', page)
            self.assertIn('data-hrm-hud', page)
            self.assertIn('data-hrm-rails', page)
            self.assertIn('data-hrm-program', page)
            self.assertIn('data-drawer-open="ops"', page)
            self.assertLess(page.find('data-hrm-hud'), page.find('data-hrm-rails'))
            # home limpa: sem periféricos/rodapé/usage no HUD
            self.assertNotIn('data-hrm-peripherals', page)
            self.assertNotIn('data-hrm-footer', page)
            # drawers começam fechados (atributo hidden)
            decision_part = page.split('id="zone-decisions"', 1)[1]                 .split(">", 1)[0]
            self.assertIn("hidden", decision_part)
            self.assertIn(".building-minimap", coord_panel.PAGE_CSS)
            self.assertIn(".attention-strip", coord_panel.PAGE_CSS)
            self.assertIn(".zone-drawer", coord_panel.PAGE_CSS)
            self.assertIn("body.zone-drawer-open", coord_panel.PAGE_CSS)
            js = coord_panel.PAGE_JS
            for marker in ("syncZoneDrawer", "openZoneDrawerByName",
                           "closeZoneDrawer", "data-drawer-open",
                           "data-drawer-close", "zone-drawer-backdrop"):
                self.assertIn(marker, js, marker)
            self.assertIn("Escape", js)

    def test_global_attention_mentor_intent_and_strip_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, state, registry, overview, intent = self._setup(tmp)
            bt = coord_panel.get_project(registry, "bt")
            item = next(i for i in overview["attention"]
                        if i.get("kind") == "mentor_intent")
            card = coord_panel._attention_global_card(item)
            self.assertIn('action="/mentor-forward"', card)
            self.assertIn("Encaminhar", card)
            self.assertIn("data-confirm=", card)
            self.assertIn("Intenção do mentor", card)
            empty = coord_panel._attention_strip_html(
                {"paused": False}, bt, attention_items=[])
            self.assertIn("Nada precisa de você", empty)
            self.assertIn('data-mentor-intents="0"', empty)
            self.assertIn("data-attention-count", empty)


class OfficeCorteDTest(unittest.TestCase):
    def _fixture(self, tmp):
        root = pathlib.Path(tmp)
        repo = root / "repo"
        repo.mkdir()
        state = root / "state"
        for sub in ("dispatcher", "results", "proposals", "queue",
                    "worktrees/worker-1", "worktrees/worker-2"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        (state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 2,
            "max_missions_per_day": 10, "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 0,
        }))
        diag_file = state / "results" / "MISS-DIAG-001.md"
        diag_file.write_text(
            "# Resultado — MISS-DIAG-001\n\n---\n"
            "RESULTADO MISS-DIAG-001 — Veredito: APROVADO\n",
            encoding="utf-8")
        (state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-REV-001": {
                    "mission_id": "MISS-REV-001", "state": "RUNNING",
                    "agent": "B", "attempt": 1,
                    "task_type": "revisao-produto",
                    "execution_profile": "review",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md"],
                    "coordinator": {"stage": "revisao",
                                    "item_id": "BL-901",
                                    "cycle_id": "BL-901-ciclo-1"},
                    "dispatched_at": "2026-12-31T10:00:00+00:00",
                    "model": {"ref": "opencode/revisor-free"},
                },
                "MISS-DIAG-001": {
                    "mission_id": "MISS-DIAG-001", "state": "COMPLETED",
                    "agent": "A", "attempt": 1,
                    "task_type": "diagnostico-produto",
                    "execution_profile": "docs",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md",
                              "/home/alguem/segredo/segredo.md"],
                    "coordinator": {"stage": "diagnostico",
                                    "item_id": "BL-900",
                                    "cycle_id": "BL-900-ciclo-1"},
                    "result_file": str(diag_file),
                    "finished_at": "2026-12-30T10:00:00+00:00",
                    "model": {"ref": "opencode/diag-free"},
                },
                "MISS-IMP-001": {
                    "mission_id": "MISS-IMP-001", "state": "COMPLETED",
                    "agent": "C", "attempt": 1,
                    "task_type": "implementacao-produto",
                    "execution_profile": "code",
                    "worktree": str(state / "worktrees" / "worker-2"),
                    "paths": ["app/src/Foo.kt"],
                    "coordinator": {"stage": "implementacao",
                                    "item_id": "BL-902",
                                    "cycle_id": "BL-902-ciclo-1"},
                    "finished_at": "2026-12-30T11:00:00+00:00",
                    "model": {"ref": "opencode/impl-free"},
                },
            },
            "evaluations": [],
        }), encoding="utf-8")
        (state / "proposals" / "p.json").write_text(json.dumps({
            "action": "propose", "proposal_id": "prop-cd",
            "mission": {
                "mission_id": "MISS-PROP-CD-001", "agent": "C",
                "worktree": str(state / "worktrees" / "worker-1"),
                "task_type": "implementacao-produto",
                "paths": ["app/src/Foo.kt"],
                "coordinator": {"stage": "implementacao",
                                "item_id": "BL-903"},
            },
        }), encoding="utf-8")
        (state / "approvals.jsonl").write_text(
            json.dumps({"action": "approve_batch",
                        "mission_ids": ["MISS-DIAG-001"],
                        "authorized_by": "painel", "risk": "low",
                        "at": "2026-12-31T09:00:00+00:00",
                        "password": "hunter2", "token": "tok-xyz-segredo",
                        "path": "/home/alguem/segredo/arquivo"})
            + "\n"
            + json.dumps({"action": "resume_mission",
                          "mission_id": "MISS-IMP-001",
                          "authorized_by": "painel",
                          "at": "2026-12-31T09:10:00+00:00"})
            + "\n"
            + json.dumps({"action": "mentor_ask", "tokens": 12,
                          "at": "2026-12-31T09:20:00+00:00"})
            + "\n", encoding="utf-8")
        project = {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(state), "github": "",
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }
        registry = {"version": 1, "default_project": "bt",
                    "projects": [project], "source": "test"}
        return state, project, registry

    def test_roles_and_dossier_are_derived_readonly_sanitized(self):
        self.assertEqual(coord_panel._mission_role({
            "coordinator": {"stage": "revisao"}, "task_type": "x",
            "agent": "B"})["role_label"], "Revisão")
        self.assertEqual(coord_panel._mission_role({
            "task_type": "diagnostico-produto", "agent": "A"})["role"],
            "diagnostico")
        self.assertEqual(coord_panel._mission_role({"agent": "coordenador"})[
            "role"], "coordenacao")
        self.assertEqual(coord_panel._mission_role({})["role_label"],
                         "Sem missão")
        with tempfile.TemporaryDirectory() as tmp:
            state, project, registry = self._fixture(tmp)
            state_before = (state / "dispatcher" / "state.json").read_bytes()
            files_before = sorted(str(p.relative_to(state))
                                  for p in state.rglob("*") if p.is_file())
            dossier = coord_panel.seat_dossier(
                state, "worker-1", project_id="bt")
            self.assertTrue(dossier["ok"])
            self.assertEqual(dossier["mode"], "seat_dossier_read_only")
            self.assertTrue(dossier["read_only"])
            self.assertFalse(dossier["persisted"])
            self.assertEqual(dossier["project_id"], "bt")
            self.assertEqual(dossier["seat"], "worker-1")
            self.assertIn("state.json", dossier["sources"])
            self.assertEqual(dossier["counts"]["missions"], 2)
            self.assertEqual(dossier["counts"]["results"], 1)
            self.assertEqual(dossier["counts"]["proposals"], 1)
            self.assertEqual(dossier["counts"]["approvals"], 1)
            self.assertEqual(dossier["counts"]["verdicts"], {"aprovado": 1})
            kinds = {item.get("kind") for item in dossier["items"]}
            self.assertTrue({"mission", "result", "proposal",
                             "approval"}.issubset(kinds), kinds)
            roles = {item.get("role_label") for item in dossier["items"]}
            self.assertIn("Revisão", roles)
            self.assertIn("Diagnóstico", roles)
            self.assertEqual(len(dossier["digest"]), 64)
            repeat = coord_panel.seat_dossier(
                state, "worker-1", project_id="bt")
            self.assertEqual(repeat["digest"], dossier["digest"])
            self.assertEqual(repeat["items"], dossier["items"])
            blob = json.dumps(dossier, ensure_ascii=False)
            for forbidden in ("hunter2", "tok-xyz-segredo",
                              "/home/alguem", '"password"', '"token"'):
                self.assertNotIn(forbidden, blob)
            self.assertIn("<caminho-absoluto>", blob)
            other = coord_panel.seat_dossier(
                state, "worker-2", project_id="bt")
            self.assertEqual(other["counts"]["missions"], 1)
            self.assertEqual(other["counts"]["approvals"], 1)
            other_blob = json.dumps(other, ensure_ascii=False)
            self.assertNotIn("MISS-REV-001", other_blob)
            self.assertNotIn("MISS-DIAG-001", other_blob)
            self.assertIn("Implementação", other_blob)
            # somente leitura: nenhum arquivo novo, sem <state>/memory
            files_after = sorted(str(p.relative_to(state))
                                 for p in state.rglob("*") if p.is_file())
            self.assertEqual(files_after, files_before)
            self.assertFalse((state / "memory").exists())
            self.assertEqual(
                (state / "dispatcher" / "state.json").read_bytes(),
                state_before)
            api = coord_panel.seat_dossier_api("bt", "worker-1", registry)
            self.assertTrue(api["ok"])
            self.assertEqual(api["digest"], dossier["digest"])
            self.assertFalse(coord_panel.seat_dossier_api(
                "bt", "invalido", registry)["ok"])

    def test_dossier_is_bounded_in_items_and_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state = root / "state"
            for sub in ("dispatcher", "results", "proposals", "approvals"):
                (state / sub).mkdir(parents=True, exist_ok=True)
            (state / "queue").mkdir()
            missions = {}
            results = []
            for index in range(20):
                mid = f"MISS-CAP-{index:03d}"
                result_name = f"{mid}.md"
                rpath = state / "results" / result_name
                rpath.write_text(
                    f"RESULTADO {mid} — Veredito: APROVADO\n",
                    encoding="utf-8")
                missions[mid] = {
                    "mission_id": mid, "state": "COMPLETED", "agent": "A",
                    "task_type": "revisao-produto",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md"],
                    "coordinator": {"stage": "revisao",
                                    "item_id": f"BL-{index}"},
                    "result_file": str(rpath),
                    "finished_at": f"2026-12-31T10:{index:02d}:00+00:00",
                }
                results.append(mid)
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": missions, "evaluations": []}))
            for index in range(10):
                (state / "proposals" / f"p{index}.json").write_text(
                    json.dumps({"action": "propose",
                                "mission": {
                                    "mission_id": f"MISS-PROP-{index:03d}",
                                    "worktree": str(state / "worktrees" /
                                                    "worker-1"),
                                    "task_type": "implementacao-produto",
                                    "coordinator": {"stage": "implementacao",
                                                    "item_id": f"BL-{index}"}}}))
            lines = []
            for index in range(10):
                lines.append(json.dumps({
                    "action": "approve_batch",
                    "mission_ids": [results[index]],
                    "authorized_by": "painel",
                    "at": f"2026-12-31T09:{index:02d}:00+00:00"}))
            (state / "approvals.jsonl").write_text(
                "\n".join(lines) + "\n", encoding="utf-8")
            dossier = coord_panel.seat_dossier(state, "worker-1",
                                               project_id="bt")
            self.assertTrue(dossier["ok"])
            self.assertTrue(dossier["truncated"])
            self.assertLessEqual(len(dossier["items"]),
                                 coord_panel.SEAT_DOSSIER_MAX_ITEMS)
            self.assertLessEqual(
                len(json.dumps(dossier, ensure_ascii=False)),
                coord_panel.SEAT_DOSSIER_MAX_CHARS)
            self.assertEqual(dossier["counts"]["missions"], 20)
            self.assertEqual(dossier["counts"]["results"], 20)
            self.assertEqual(dossier["counts"]["proposals"], 10)
            self.assertEqual(dossier["counts"]["approvals"], 10)

    def test_scene_and_agents_expose_coordination_roles_arrow_and_dossier(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, project, registry = self._fixture(tmp)
            scene = coord_panel.scene_api("bt", registry)
            self.assertTrue(scene["ok"])
            seats = {seat["id"]: seat for seat in scene["seats"]}
            self.assertEqual(seats["worker-1"]["role"], "revisao")
            self.assertEqual(seats["worker-1"]["role_label"], "Revisão")
            self.assertEqual(seats["worker-2"]["role"], "implementacao")
            self.assertEqual(seats["worker-2"]["role_label"],
                             "Implementação")
            self.assertTrue(seats["worker-1"]["dossier"]["ok"])
            self.assertTrue(seats["worker-1"]["dossier"]["read_only"])
            coord = scene["coordination"]
            self.assertTrue(coord["not_a_seat"])
            self.assertTrue(coord["read_only"])
            self.assertEqual(coord["role"], "coordenacao")
            self.assertEqual(coord["role_label"], "Coordenação")
            self.assertEqual(coord["state"], "waiting")
            self.assertIn("Aguardando decisão humana",
                          coord["state_label"])
            self.assertEqual(coord["drawer"], "decisions")
            self.assertTrue(coord["explain_ok"])
            self.assertNotIn("coordination", seats)
            agents = coord_panel.agents_api("bt", registry)
            self.assertEqual(agents["coordination"]["state"], "waiting")
            self.assertEqual({seat["id"]: seat["role"]
                              for seat in agents["seats"]},
                             {"worker-1": "revisao",
                              "worker-2": "implementacao"})
            with tempfile.TemporaryDirectory() as tmp2:
                state2, project2, registry2 = self._fixture(tmp2)
                (state2 / "PAUSED").write_text("pausado\n")
                paused_scene = coord_panel.scene_api("bt", registry2)
                self.assertEqual(paused_scene["coordination"]["state"],
                                 "paused")
                self.assertIn("pausada",
                              paused_scene["coordination"]["state_label"])
            snap = coord_panel.snapshot(state)
            room = coord_panel._agent_scene(snap, project)
            self.assertIn('data-coordination-character="center"', room)
            self.assertIn('data-coord-state="waiting"', room)
            self.assertIn('data-drawer-open="decisions"', room)
            self.assertIn("Coordenação — Aguardando decisão humana",
                          room)
            self.assertIn("data-coordination-explain", room)
            self.assertIn("Coordenação:", room)
            coord_part = room.split('class="coordination-doll"', 1)[1]                 .split("</button>", 1)[0]
            self.assertNotIn("data-seat=", coord_part)
            self.assertNotIn("<form", coord_part)
            self.assertIn('data-seat="worker-1"', room)
            self.assertIn('data-role="revisao"', room)
            self.assertIn('data-role-label="Revisão"', room)
            self.assertIn('aria-describedby="seat-role-worker-1"', room)
            self.assertIn('id="seat-role-worker-1"', room)
            self.assertIn("papel Revisão", room)
            self.assertIn('data-seat-row="worker-1"', room)
            self.assertNotIn('data-seat-row="coordination"', room)
            self.assertIn("data-delegation-arrows", room)
            self.assertIn('role="img"', room)
            self.assertIn("data-delegation-arrow", room)
            self.assertIn('data-to-seat="worker-1"', room)
            self.assertIn('data-mission-id="MISS-REV-001"', room)
            self.assertIn("Delegação da coordenação para worker-1",
                          room)
            self.assertIn('data-seat-dossier="worker-1"', room)
            self.assertIn("Dossiê de memória", room)
            self.assertIn("aprovado", room)
            self.assertIn(
                'href="/api/seat-dossier?project=bt&amp;seat=worker-1"',
                room)
            self.assertNotIn("hunter2", room)
            self.assertNotIn("/home/alguem", room)
            self.assertIn(".coordination-doll", coord_panel.PAGE_CSS)
            self.assertIn(".delegation-arrows", coord_panel.PAGE_CSS)
            self.assertIn(".seat-dossier", coord_panel.PAGE_CSS)
            self.assertIn("pointer-events:none", coord_panel.PAGE_CSS)
            js = coord_panel.PAGE_JS
            for marker in ("updateCoordination", "updateDelegation",
                           "data-delegation-arrow",
                           "role_label", "data-coordination-character"):
                self.assertIn(marker, js, marker)
            self.assertNotIn("/seat-note", js)
            self.assertNotIn("/seat-note", coord_panel.PAGE_CSS)


class OfficeCorteBTest(unittest.TestCase):
    def _fixture(self, tmp):
        import datetime
        root = pathlib.Path(tmp)
        repo = root / "repo"
        repo.mkdir()
        state = root / "state"
        for sub in ("dispatcher", "results", "proposals", "queue",
                    "worktrees/worker-1", "worktrees/worker-2"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        (state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 2,
            "max_missions_per_day": 10, "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 0,
        }))
        local_now = datetime.datetime.now().astimezone().replace(
            hour=12, minute=0, second=0, microsecond=0)
        iso = local_now.isoformat()
        today = local_now.date().isoformat()
        result_path = state / "results" / "MISS-TV-002.md"
        result_path.write_text(
            "RESULTADO MISS-TV-002 — Veredito: APROVADO\n",
            encoding="utf-8")
        (state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-TV-001": {
                    "mission_id": "MISS-TV-001", "state": "RUNNING",
                    "agent": "B", "attempt": 1,
                    "task_type": "revisao-produto",
                    "execution_profile": "review",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md"],
                    "coordinator": {"stage": "revisao",
                                    "item_id": "BL-951",
                                    "cycle_id": "BL-951-ciclo-1"},
                    "dispatched_at": iso,
                    "model": {"ref": "opencode/revisor-free"},
                },
                "MISS-TV-002": {
                    "mission_id": "MISS-TV-002", "state": "COMPLETED",
                    "agent": "A", "attempt": 1,
                    "task_type": "diagnostico-produto",
                    "execution_profile": "docs",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md"],
                    "coordinator": {"stage": "diagnostico",
                                    "item_id": "BL-952",
                                    "cycle_id": "BL-952-ciclo-1"},
                    "result_file": str(result_path),
                    "finished_at": iso,
                    "model": {"ref": "opencode/diag-free"},
                },
                "MISS-TV-003": {
                    "mission_id": "MISS-TV-003", "state": "MODEL_LIMITED",
                    "agent": "C", "attempt": 2,
                    "task_type": "implementacao-produto",
                    "execution_profile": "code",
                    "worktree": str(state / "worktrees" / "worker-2"),
                    "paths": ["app/src/Foo.kt"],
                    "coordinator": {"stage": "implementacao",
                                    "item_id": "BL-953",
                                    "cycle_id": "BL-953-ciclo-1"},
                    "finished_at": iso,
                    "block_reason": "limite do modelo",
                    "model": {"ref": "opencode/impl-free"},
                },
                "MISS-OLD-001": {
                    "mission_id": "MISS-OLD-001", "state": "COMPLETED",
                    "agent": "A", "attempt": 1,
                    "task_type": "diagnostico-produto",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md"],
                    "finished_at": "2020-01-01T12:00:00+00:00",
                },
            },
            "evaluations": [],
        }), encoding="utf-8")
        (state / "queue" / "001.json").write_text(json.dumps({
            "mission_id": "MISS-QUEUE-TV", "agent": "A",
            "task_type": "diagnostico-produto",
            "worktree": str(state / "worktrees" / "worker-2"),
            "paths": ["docs/operations/X.md"],
            "coordinator": {"stage": "diagnostico", "item_id": "BL-954"},
        }), encoding="utf-8")
        project = {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(state), "github": "",
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }
        registry = {"version": 1, "default_project": "bt",
                    "projects": [project], "source": "test"}
        return state, project, registry, today

    def test_today_tasks_tasks_tv_and_board_are_readonly_and_derived(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            state, project, registry, today = self._fixture(tmp)
            state_file = state / "dispatcher" / "state.json"
            before = hashlib.sha256(state_file.read_bytes()).hexdigest()
            snap = coord_panel.snapshot(state)
            today_data = coord_panel._tasks_today_from_snap(
                snap, project, today=today)
            self.assertEqual(today_data["today"], today)
            self.assertEqual(today_data["counts"]["total"], 3)
            self.assertEqual(today_data["counts"]["running"], 1)
            self.assertEqual(today_data["counts"]["done"], 1)
            self.assertEqual(today_data["counts"]["attention"], 1)
            self.assertEqual(today_data["counts"]["queued"], 1)
            by_id = {row["mission_id"]: row
                     for row in today_data["all"]}
            self.assertNotIn("MISS-OLD-001", by_id)
            self.assertEqual(by_id["MISS-TV-001"]["role_label"], "Revisão")
            self.assertEqual(by_id["MISS-TV-002"]["verdict"], "aprovado")
            self.assertEqual(by_id["MISS-QUEUE-TV"]["state"], "QUEUED")
            self.assertEqual(by_id["MISS-QUEUE-TV"]["state_label"],
                             "Na fila")
            scene = coord_panel.scene_api("bt", registry)
            self.assertTrue(scene["ok"])
            tv = scene["tasks_tv"]
            self.assertTrue(tv["read_only"])
            self.assertEqual(len(tv["active"]), 1)
            self.assertEqual(tv["active"][0]["mission_id"],
                             "MISS-TV-001")
            self.assertEqual(tv["active"][0]["role_label"], "Revisão")
            self.assertEqual(tv["active"][0]["seat"], "worker-1")
            self.assertEqual(tv["queued"], 1)
            self.assertEqual(tv["today"]["total"], 3)
            self.assertIn("tasks_today", scene)
            self.assertEqual(scene["tasks_today"]["counts"]["queued"], 1)
            agents = coord_panel.agents_api("bt", registry)
            self.assertEqual(agents["tasks_tv"]["active"][0]["mission_id"],
                             "MISS-TV-001")
            self.assertIn("today", agents["tasks_today"])
            body = coord_panel._project_body_content(snap, project)
            for needle in (
                    'data-region="scene"', 'data-region="tasks-board"',
                    "Tarefas de hoje", "data-tasks-board",
                    'data-task-column="running"',
                    'data-task-column="queued"',
                    'data-task-column="done"',
                    'data-task-column="attention"',
                    'data-task-mission-id="MISS-TV-001"',
                    'data-task-mission-id="MISS-TV-002"',
                    'data-task-mission-id="MISS-QUEUE-TV"',
                    'data-task-state="QUEUED"',
                    'data-task-state="MODEL_LIMITED"',
                    "aprovado",
                    'data-task-mission-id="MISS-TV-001"'):
                self.assertIn(needle, body, needle)
            self.assertIn('data-hrm-rails', body)
            self.assertIn('data-hrm-program', body)
            self.assertIn('id="zone-ops"', body)
            self.assertLess(body.find('data-tasks-tv'),
                            body.find('id="zone-ops"'))
            self.assertEqual(
                hashlib.sha256(state_file.read_bytes()).hexdigest(), before)
            self.assertFalse((state / "memory").exists())
            # escaping de mission_id malicioso no quadro e na TV
            row = dict(today_data["items"][0])
            row["mission_id"] = "<img src=x onerror=1>"
            dirty = {"today": today, "items": [row], "queued": [],
                     "all": [row],
                     "counts": {"total": 1, "running": 1, "done": 0,
                                "attention": 0, "queued": 0}}
            board = coord_panel._tasks_board_html(dirty, project)
            self.assertNotIn("<img src=x onerror=1>", board)
            self.assertIn("&lt;img src=x onerror=1&gt;", board)
            tv_html = coord_panel._tasks_tv_html({
                "active": [{"mission_id": "<img src=x onerror=1>",
                            "role_label": "Revisão", "seat": "worker-1",
                            "state_label": "Executando"}],
                "queued": 0,
                "today": {"total": 1, "done": 0, "running": 1},
            })
            self.assertNotIn("<img src=x onerror=1>", tv_html)
            self.assertIn("&lt;img src=x onerror=1&gt;", tv_html)

    def test_rich_doll_markup_css_and_js(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, project, registry, today = self._fixture(tmp)
            snap = coord_panel.snapshot(state)
            room = coord_panel._agent_scene(snap, project)
            self.assertIn('data-doll="rich"', room)
            self.assertIn('data-doll-state="working"', room)
            self.assertIn('data-doll-state="limited"', room)
            for marker in ('class="hair"', 'class="face"',
                           'class="eyes"', 'class="mouth"',
                           'class="arms"', 'class="arm left"',
                           'class="collar"', 'data-doll-prop'):
                self.assertIn(marker, room, marker)
            self.assertIn(">⌨<", room)
            self.assertIn(">⚠<", room)
            # home limpa: Tasks TV não fica na sala principal; dados seguem em API
            self.assertNotIn('data-tasks-tv', room)
            css = coord_panel.PAGE_CSS
            for marker in (".avatar .hair", ".avatar .face",
                           ".avatar .arms", "@keyframes type",
                           ".tasks-tv", ".tv-frame", ".tasks-board",
                           ".task-card"):
                self.assertIn(marker, css, marker)
            js = coord_panel.PAGE_JS
            for marker in ("DOLL_PROPS", "data-doll-prop",
                           "updateTasksTv", "tasks_tv",
                           "data-tasks-tv-feed"):
                self.assertIn(marker, js, marker)


class OfficeCorteCTest(unittest.TestCase):
    def _fixture(self, tmp):
        root = pathlib.Path(tmp)
        repo = root / "repo"
        repo.mkdir()
        state = root / "state"
        for sub in ("dispatcher", "results", "proposals", "queue",
                    "worktrees/worker-1"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        (state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 1,
            "max_missions_per_day": 10, "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 0,
        }))
        result_path = state / "results" / "MISS-C-002.md"
        result_path.write_text(
            "RESULTADO MISS-C-002 — Veredito: APROVADO\n",
            encoding="utf-8")
        (state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-C-001": {
                    "mission_id": "MISS-C-001", "state": "RUNNING",
                    "agent": "B", "attempt": 1,
                    "task_type": "revisao-produto",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md"],
                    "coordinator": {"stage": "revisao",
                                    "item_id": "BL-971"},
                    "dispatched_at": "2026-12-31T09:00:00+00:00",
                    "updated_at": "2026-12-31T09:05:00+00:00",
                    "model": {"ref": "opencode/revisor-free"},
                },
                "MISS-C-002": {
                    "mission_id": "MISS-C-002", "state": "COMPLETED",
                    "agent": "A", "attempt": 1,
                    "task_type": "diagnostico-produto",
                    "worktree": str(state / "worktrees" / "worker-1"),
                    "paths": ["docs/operations/X.md"],
                    "coordinator": {"stage": "diagnostico",
                                    "item_id": "BL-972"},
                    "dispatched_at": "2026-12-31T08:00:00+00:00",
                    "finished_at": "2026-12-31T08:30:00+00:00",
                    "result_file": str(result_path),
                    "model": {"ref": "opencode/diag-free"},
                },
            },
            "evaluations": [],
        }), encoding="utf-8")
        (state / "proposals" / "p-c.json").write_text(json.dumps({
            "action": "propose", "proposal_id": "prop-c",
            "mission": {
                "mission_id": "MISS-C-PROP-001", "agent": "C",
                "worktree": str(state / "worktrees" / "worker-1"),
                "task_type": "implementacao-produto",
                "coordinator": {"stage": "implementacao",
                                "item_id": "BL-973"},
            },
        }), encoding="utf-8")
        (state / "approvals.jsonl").write_text(
            json.dumps({"action": "approve_batch",
                        "mission_ids": ["MISS-C-002"],
                        "authorized_by": "painel",
                        "at": "2026-12-31T08:40:00+00:00",
                        "password": "hunter2", "token": "tok-c-segredo",
                        "path": "/home/alguem/segredo"}) + "\n"
            + json.dumps({"action": "mentor_forward",
                          "mission_id": "MISS-C-PROP-001",
                          "authorized_by": "painel",
                          "intent_id": "mi-abc",
                          "proposal_name": "/home/alguem/p.json",
                          "enqueued": False,
                          "at": "2026-12-31T08:45:00+00:00"}) + "\n",
            encoding="utf-8")
        project = {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(state), "github": "",
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }
        registry = {"version": 1, "default_project": "bt",
                    "projects": [project], "source": "test"}
        return state, project, registry

    def test_timeline_events_readonly_deterministic_sanitized_and_bounded(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            state, project, registry = self._fixture(tmp)
            state_file = state / "dispatcher" / "state.json"
            before = hashlib.sha256(state_file.read_bytes()).hexdigest()
            files_before = sorted(str(p.relative_to(state))
                                  for p in state.rglob("*") if p.is_file())
            timeline = coord_panel._timeline_events(state,
                                                    project_id="bt")
            self.assertTrue(timeline["ok"])
            self.assertEqual(timeline["mode"], "timeline_read_only")
            self.assertTrue(timeline["read_only"])
            self.assertFalse(timeline["persisted"])
            self.assertEqual(timeline["project_id"], "bt")
            self.assertIn("state.json", timeline["sources"])
            self.assertIn("results/", timeline["sources"])
            self.assertIn("proposals/", timeline["sources"])
            self.assertIn("approvals.jsonl", timeline["sources"])
            events = timeline["events"]
            self.assertGreaterEqual(len(events), 6)
            whens = [event.get("when") or "" for event in events]
            self.assertEqual(whens, sorted(whens))
            kinds = {event["kind"] for event in events}
            self.assertIn("mission_dispatched", kinds)
            self.assertIn("mission_running", kinds)
            self.assertIn("mission_completed", kinds)
            self.assertIn("proposal", kinds)
            self.assertIn("audit_approve_batch", kinds)
            self.assertIn("audit_mentor_forward", kinds)
            completed = next(event for event in events
                             if event["kind"] == "mission_completed")
            self.assertEqual(completed["mission_id"], "MISS-C-002")
            self.assertEqual(completed["verdict"], "aprovado")
            self.assertEqual(completed["role_label"], "Diagnóstico")
            forward = next(event for event in events
                           if event["kind"] == "audit_mentor_forward")
            self.assertIn("enqueued=false", forward["detail"])
            self.assertEqual(forward["mission_id"], "MISS-C-PROP-001")
            blob = json.dumps(timeline, ensure_ascii=False)
            for forbidden in ("hunter2", "tok-c-segredo", "/home/alguem"):
                self.assertNotIn(forbidden, blob)
            self.assertNotIn("/home/", blob)
            repeat = coord_panel._timeline_events(state, project_id="bt")
            self.assertEqual(repeat["events"], timeline["events"])
            self.assertEqual(repeat["digest"], timeline["digest"])
            self.assertEqual(len(timeline["digest"]), 64)
            files_after = sorted(str(p.relative_to(state))
                                 for p in state.rglob("*") if p.is_file())
            self.assertEqual(files_after, files_before)
            self.assertEqual(
                hashlib.sha256(state_file.read_bytes()).hexdigest(), before)
            self.assertFalse((state / "memory").exists())
            api = coord_panel.timeline_events_api("bt", registry)
            self.assertTrue(api["ok"])
            self.assertEqual(api["digest"], timeline["digest"])
            # limite seguro de eventos (últimos 80, truncado)
            with tempfile.TemporaryDirectory() as tmp2:
                root = pathlib.Path(tmp2)
                st = root / "state"
                (st / "dispatcher").mkdir(parents=True)
                missions = {}
                for index in range(100):
                    missions[f"MISS-TL-{index:03d}"] = {
                        "mission_id": f"MISS-TL-{index:03d}",
                        "state": "COMPLETED", "agent": "A",
                        "worktree": str(st / "worktrees" / "worker-1"),
                        "dispatched_at": f"2026-12-31T{index % 24:02d}:"
                                         f"{index % 60:02d}:00+00:00",
                        "finished_at": f"2026-12-31T{index % 24:02d}:"
                                       f"{(index + 1) % 60:02d}:00+00:00",
                    }
                (st / "dispatcher" / "state.json").write_text(json.dumps({
                    "missions": missions, "evaluations": []}))
                capped = coord_panel._timeline_events(st, project_id="bt")
                self.assertTrue(capped["truncated"])
                self.assertEqual(capped["limit"],
                                 coord_panel.TIMELINE_EVENT_LIMIT)
                self.assertLessEqual(capped["count"],
                                     coord_panel.TIMELINE_EVENT_LIMIT)
                self.assertEqual(len(capped["events"]),
                                 coord_panel.TIMELINE_EVENT_LIMIT)
                self.assertGreater(capped["total"], capped["count"])

    def test_decisions_mentor_tabs_timeline_drawer_and_replay_markup(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, project, registry = self._fixture(tmp)
            snap = coord_panel.snapshot(state)
            room = coord_panel._agent_scene(snap, project)
            for needle in (
                    "data-zone-drawers=\"decisions,mentor,infra,archive,timeline,ops\"",
                    'data-drawer-open="decisions"',
                    'data-drawer-open="mentor"',
                    'aria-controls="zone-mentor"',
                    'data-drawer-open="timeline"',
                    'aria-controls="zone-timeline"',
                    'id="zone-timeline"',
                    'data-zone-drawer="timeline"',
                    'data-drawer-section="decisions"',
                    'id="zone-decisions"',
                    'id="zone-mentor"',
                    'data-zone-drawer="mentor"',
                    'data-mentor-fab',
                    'data-mentor-panel tabindex="-1"',
                    'id="decisions-block"',
                    'id="timeline-lazy-body"',
                    'data-lazy-fragment="timeline"',
                    'Linha do tempo / Replay leve'):
                self.assertIn(needle, room, needle)
            # padrão aprovado: seções recolhíveis, sem tabs extras
            self.assertNotIn('data-drawer-tabs', room)
            self.assertNotIn('data-drawer-section-switch=', room)
            decisions = room.split('id="zone-decisions"')[1].split('id="zone-infra"')[0]
            self.assertNotIn('data-drawer-section="mentor"', decisions)
            timeline_html = coord_panel._timeline_drawer_body_html(snap, project)
            for needle in (
                    'data-timeline-replay',
                    'data-timeline-count="',
                    'data-replay-controls',
                    'data-replay-prev',
                    'data-replay-play',
                    'data-replay-next',
                    'data-replay-counter',
                    'data-replay-detail',
                    'data-timeline-list',
                    'data-timeline-event-index="0"',
                    'data-event-title='):
                self.assertIn(needle, timeline_html, needle)
            self.assertNotIn("<form", timeline_html)
            self.assertNotIn("action=\"/", timeline_html)
            self.assertIn("Missão MISS-C-002", timeline_html)
            self.assertIn("data-timeline-event-index", timeline_html)
            # drawers continuam sobre a sala, sem filtro que os apague
            css = coord_panel.PAGE_CSS
            for marker in (".timeline-replay-list",
                           ".timeline-replay-event.current",
                           ".zone-drawer.lighting-off",
                           ".project-room.lighting-off .room-zones"):
                self.assertIn(marker, css, marker)
            js = coord_panel.PAGE_JS
            for marker in ("focusDrawerSection", "timelineSelect",
                           "timelinePlayToggle", "stopTimelineReplay",
                           "data-replay-prev", "data-replay-next",
                           "data-replay-play", "data-timeline-event-index",
                           "data-drawer-section-switch",
                           "openZoneDrawerSection", "ArrowLeft",
                           "ArrowRight"):
                self.assertIn(marker, js, marker)
            self.assertNotIn("/api/timeline", coord_panel.PAGE_JS)


class HandlerHttpTest(unittest.TestCase):
    def setUp(self):
        import os, socketserver, threading
        from unittest import mock
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.state = self.root / "state-bt"
        (self.state / "dispatcher").mkdir(parents=True)
        (self.state / "dispatcher" / "auto.json").write_text(
            json.dumps({"enabled": True, "workers": 2}))
        (self.state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-RUN": {"state": "RUNNING", "agent": "A", "attempt": 1,
                             "model": {"ref": "m#high"},
                             "worktree": str(self.state / "worktrees" / "worker-1"),
                             "dispatched_at": "2026-12-30T12:00:00+00:00"},
                "MISS-LIM": {"state": "MODEL_LIMITED", "agent": "B",
                             "attempt": 2, "block_reason": "limite",
                             "worktree": str(self.state / "worktrees" / "worker-2"),
                             "finished_at": "2026-12-29T12:00:00+00:00"},
            },
            "evaluations": [],
        }))
        (self.state / "results").mkdir()
        (self.state / "results" / "R1.md").write_text("RESULTADO R1 — APROVADO\n")
        (self.state / "proposals").mkdir()
        repo_bt = self.root / "repo-bt"
        repo_bt.mkdir()
        repo_ha = self.root / "repo-ha"
        repo_ha.mkdir()
        self.config = self.root / "projects.json"
        self.config.write_text(json.dumps({
            "version": 1, "default_project": "bt",
            "projects": [
                {"id": "bt", "name": "Better Talker", "monogram": "BT",
                 "color": "#3b82f6", "repo_path": str(repo_bt),
                 "github": "o/bt", "state_dir": str(self.state),
                 "backlog_path": "docs/operations/BACKLOG.md",
                 "capabilities": {"automation": True, "actions": True,
                                  "budget": True}},
                {"id": "ha", "name": "HealthAgentForms", "monogram": "HA",
                 "color": "#10b981", "repo_path": str(repo_ha),
                 "github": "", "state_dir": None, "backlog_path": None,
                 "capabilities": {"automation": False, "actions": False,
                                  "budget": False},
                 "unavailable_reason": "automação ainda não configurada"},
            ],
        }))
        self.old_env = os.environ.get("BETTER_TALKER_PANEL_CONFIG")
        os.environ["BETTER_TALKER_PANEL_CONFIG"] = str(self.config)
        self.patchers = [
            mock.patch.object(coord_panel, "_open_prs", return_value=[]),
            mock.patch.object(coord_panel, "_pr_state", return_value=None),
        ]
        for patcher in self.patchers:
            patcher.start()
        # O CI roda com network namespace sem rede e ci_netguard bloqueando
        # AF_INET/AF_INET6; AF_UNIX continua permitido e exige o mesmo Handler.
        self.socket_path = self.root / "panel.sock"

        class _UnixHTTPServer(socketserver.UnixStreamServer):
            def get_request(self):
                request, _address = super().get_request()
                return request, ("unix", 0)

        self.server = _UnixHTTPServer(str(self.socket_path),
                                      coord_panel.Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        import os
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        try:
            self.socket_path.unlink()
        except OSError:
            pass
        for patcher in reversed(self.patchers):
            patcher.stop()
        if self.old_env is None:
            os.environ.pop("BETTER_TALKER_PANEL_CONFIG", None)
        else:
            os.environ["BETTER_TALKER_PANEL_CONFIG"] = self.old_env
        self.tmp.cleanup()

    def _unix_connection(self):
        import http.client, socket
        socket_path = str(self.socket_path)

        class _UnixHTTPConnection(http.client.HTTPConnection):
            def connect(self):
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(self.timeout)
                sock.connect(socket_path)
                self.sock = sock

        return _UnixHTTPConnection("localhost", timeout=5)

    def get(self, path):
        conn = self._unix_connection()
        try:
            conn.request("GET", path, headers={"Host": "localhost"})
            resp = conn.getresponse()
            return resp.status, resp.read().decode()
        finally:
            conn.close()

    def post_json(self, path, data):
        import urllib.parse
        conn = self._unix_connection()
        try:
            body = urllib.parse.urlencode(data)
            conn.request("POST", path, body=body, headers={
                "Host": "localhost", "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded"})
            resp = conn.getresponse()
            raw = resp.read().decode()
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = raw
            return resp.status, parsed
        finally:
            conn.close()

    def test_post_resume_mission_route_uses_dispatcher_action(self):
        from unittest import mock
        with mock.patch.object(
                coord_panel, "resume_mission",
                return_value={"ok": True, "mission_id": "MISS-LIM",
                              "state": "RESUME_STARTED",
                              "previous_state": "MODEL_LIMITED"}) as mocked:
            status, data = self.post_json(
                "/resume-mission", {"project": "bt",
                                    "mission_id": "MISS-LIM"})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("Retomada da missão MISS-LIM iniciada",
                          data["message"])
            mocked.assert_called_once()
            kwargs = mocked.call_args.kwargs
            self.assertEqual(kwargs["state_dir"], self.state)
            self.assertEqual(kwargs["repo"], self.root / "repo-bt")
        with mock.patch.object(coord_panel, "resume_mission") as mocked:
            status, data = self.post_json(
                "/resume-mission", {"project": "ha",
                                    "mission_id": "MISS-LIM"})
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            mocked.assert_not_called()

    def test_get_routes_and_apis(self):
        # F6 cutover: / e /central(alias) e /projetos/<id> servem Central v2; redirects temporários preservados.
        for path in ("/", "/central", "/projetos", "/projetos/bt", "/projetos/ha"):
            status, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertIn("Central", body, path)
        for path, loc in (("/atencao", "/chamados"), ("/historico", "/arquivo"), ("/agentes", "/projetos")):
            status, body = self.get(path)
            self.assertEqual(status, 302, path)
        status, body = self.get("/legado?project=bt")
        self.assertIn('data-page="project"', body)
        self.assertIn('data-project="bt"', body)
        self.assertIn('name="project" value="bt"', body)
        status, body = self.get("/legado?project=ha")
        self.assertIn("Automação não configurada", body)
        status, body = self.get("/api/projects")
        data = json.loads(body)
        self.assertEqual(data["default_project"], "bt")
        self.assertEqual([p["id"] for p in data["projects"]], ["bt", "ha"])
        status, body = self.get("/api/projects/bt/snapshot")
        data = json.loads(body)
        self.assertTrue(data["configured"])
        self.assertEqual(len(data["snapshot"]["missions"]), 2)
        status, body = self.get("/api/projects/ha/snapshot")
        data = json.loads(body)
        self.assertFalse(data["configured"])
        self.assertIsNone(data["snapshot"])
        self.assertEqual(self.get("/api/projects/nope/snapshot")[0], 404)
        status, body = self.get("/api/agents?all=1&project=bt")
        data = json.loads(body)
        self.assertEqual(data["project_id"], "bt")
        self.assertEqual({s["id"]: s["state"] for s in data["seats"]},
                         {"worker-1": "working", "worker-2": "limited"})
        self.assertEqual(len(data["all_seats"]), 2)
        self.assertEqual(self.get("/api/agents?project=nope")[0], 404)
        status, body = self.get("/api/scene?project=bt")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["project_id"], "bt")
        self.assertEqual({s["id"]: s["state"] for s in data["seats"]},
                         {"worker-1": "working", "worker-2": "limited"})
        for seat in data["seats"]:
            self.assertIn("timeline", seat)
        self.assertEqual(data["seats"][0]["timeline"][0]["mission_id"],
                         "MISS-RUN")
        self.assertEqual([a["id"] for a in data["areas"]],
                         ["stations", "decisions", "infra", "archive"])
        self.assertIn(data["lighting"], ("on", "dim", "warn", "locked", "off"))
        self.assertEqual(self.get("/api/scene?project=nope")[0], 404)
        status, body = self.get("/api/building")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["lobby"]["projects"], 2)
        self.assertEqual(len(data["projects"]), 2)
        self.assertTrue(data["projects"][0]["href"].endswith("project=bt") or "/projetos/bt" in data["projects"][0]["href"])
        status, body = self.get("/legado")
        self.assertIn('data-page="project"', body)
        self.assertIn('data-office-first="1"', body)
        self.assertNotIn('data-region="building"', body)
        status, body = self.get("/projetos")
        self.assertEqual(status, 200)
        status, body = self.get("/legado?project=bt")
        self.assertEqual(status, 200)
        self.assertIn('data-project="bt"', body)
        self.assertIn('data-area="stations"', body)
        self.assertEqual(self.get("/?project=nope")[0], 404)
        status, body = self.get("/api/attention")
        data = json.loads(body)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["items"][0]["kind"], "model_limited")
        self.assertEqual(data["items"][0]["actions"], ["resume", "discard"])
        status, body = self.get("/api/result?project=bt&file=R1.md")
        self.assertTrue(json.loads(body)["ok"])
        status, body = self.get("/api/result?project=ha&file=R1.md")
        self.assertFalse(json.loads(body)["ok"])
        status, body = self.get(
            "/api/result?project=bt&file=../dispatcher/state.json")
        self.assertFalse(json.loads(body)["ok"])
        status, body = self.get("/api/snapshot?project=bt")
        self.assertIn("missions", json.loads(body))
        self.assertFalse(json.loads(self.get("/api/snapshot?project=ha")[1])["ok"])
        self.assertEqual(self.get("/api/snapshot?project=nope")[0], 404)
        status, body = self.get("/api/session?project=bt&mission=MISS-RUN")
        self.assertFalse(json.loads(body)["ok"])
        status, body = self.get("/api/session?project=ha&mission=X")
        self.assertFalse(json.loads(body)["ok"])
        # PWA: casca offline, assets estáticos, service worker e manifest
        status, body = self.get("/offline")
        self.assertEqual(status, 200)
        self.assertIn("Sem conexão", body)
        self.assertIn("bt-panel-last-sync", body)
        status, body = self.get("/static/panel.css")
        self.assertEqual(status, 200)
        self.assertIn("prefers-reduced-motion", body)
        status, body = self.get("/static/panel.js")
        self.assertEqual(status, 200)
        self.assertIn("/api/session?mission=", body)
        self.assertIn("serviceWorker.register('/sw.js')", body)
        status, body = self.get("/sw.js")
        self.assertEqual(status, 200)
        self.assertIn("bt-panel-v2-", body)
        self.assertIn("/offline", body)
        self.assertIn("url.pathname.startsWith('/api/')", body)
        status, body = self.get("/manifest.webmanifest")
        manifest = json.loads(body)
        # C.3: /agentes removido da nav/manifest (redirect para /projetos); shortcuts = 3
        self.assertEqual(len(manifest["shortcuts"]), 4)
        self.assertIn("maskable", manifest["icons"][0]["purpose"])
        status, body = self.get("/legado")
        self.assertIn('href="/static/panel.css?v=', body)
        self.assertIn('src="/static/panel.js?v=', body)
        self.assertEqual(self.get("/rota-inexistente")[0], 404)

    def test_post_read_only_default_actions_and_mocked_merge(self):
        from unittest import mock
        status, data = self.post_json("/pause", {"project": "ha"})
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("somente leitura", data["message"])
        self.assertFalse((self.state / "PAUSED").exists())
        status, data = self.post_json("/pause", {"project": "bt"})
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"], "Fila pausada.")
        self.assertTrue((self.state / "PAUSED").exists())
        status, data = self.post_json("/resume", {"project": "bt"})
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"], "Fila retomada.")
        self.assertFalse((self.state / "PAUSED").exists())
        status, data = self.post_json("/approve", {
            "project": "bt", "file": "nao-existe.json"})
        self.assertFalse(data["ok"])
        self.assertIn("proposta não encontrada", data["message"])
        with mock.patch.object(
                coord_panel, "merge_pr",
                return_value={"ok": True, "merged": 9}) as mocked:
            status, data = self.post_json("/merge", {
                "project": "bt", "pr_url": "https://x/pull/9"})
            self.assertTrue(data["ok"])
            self.assertEqual(data["message"], "PR #9 mergeado.")
            mocked.assert_called_once()
            kwargs = mocked.call_args.kwargs
            self.assertEqual(kwargs["repo_slug"], "o/bt")
            self.assertEqual(kwargs["state_dir"], self.state)
        with mock.patch.object(coord_panel, "merge_pr") as mocked:
            status, data = self.post_json("/merge", {
                "project": "ha", "pr_url": "https://x/pull/9"})
            self.assertFalse(data["ok"])
            mocked.assert_not_called()
        with mock.patch.object(
                coord_panel, "discard_mission",
                return_value={"ok": True, "mission_id": "MISS-LIM",
                              "state": "DISCARDED"}) as mocked:
            status, data = self.post_json("/discard-mission", {
                "project": "bt", "mission_id": "MISS-LIM"})
            self.assertTrue(data["ok"])
            self.assertEqual(data["message"], "Missão MISS-LIM descartada.")
            mocked.assert_called_once()
        with mock.patch.object(coord_panel, "discard_mission") as mocked:
            status, data = self.post_json("/discard-mission", {
                "project": "ha", "mission_id": "MISS-LIM"})
            self.assertFalse(data["ok"])
            mocked.assert_not_called()
        with mock.patch.object(
                coord_panel, "model_catalog",
                return_value={"ok": True, "loading": False,
                              "free": [{"ref": "opencode/hy4-flash-free"}],
                              "paid": []}) as mocked:
            status, body = self.get("/api/model?project=bt")
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["ok"])
            mocked.assert_called_once()
        status, body = self.get("/api/model?project=ha")
        self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(self.get("/api/model?project=nope")[0], 404)
        with mock.patch.object(
                coord_panel, "set_mission_model",
                return_value={"ok": True, "mission_id": "MISS-X-001",
                              "model_ref": "opencode/outro-free",
                              "reset": False}) as mocked:
            status, data = self.post_json("/set-mission-model", {
                "project": "bt", "mission_id": "MISS-X-001",
                "model_ref": "opencode/outro-free"})
            self.assertTrue(data["ok"])
            self.assertIn("opencode/outro-free", data["message"])
            mocked.assert_called_once()
        with mock.patch.object(coord_panel, "set_mission_model") as mocked:
            status, data = self.post_json("/set-mission-model", {
                "project": "ha", "mission_id": "MISS-X-001",
                "model_ref": "opencode/outro-free"})
            self.assertFalse(data["ok"])
            mocked.assert_not_called()
        with mock.patch.object(
                coord_panel, "set_default_model",
                return_value={"ok": True, "model_ref": "opencode/outro-free",
                              "reset": False}) as mocked:
            status, data = self.post_json("/set-default-model", {
                "project": "bt", "model_ref": "opencode/outro-free"})
            self.assertTrue(data["ok"])
            self.assertIn("opencode/outro-free", data["message"])
            mocked.assert_called_once()
        with mock.patch.object(
                coord_panel, "set_default_model",
                return_value={"ok": True, "model_ref": None,
                              "reset": True}) as mocked:
            status, data = self.post_json("/set-default-model", {
                "project": "bt", "model_ref": ""})
            self.assertTrue(data["ok"])
            self.assertIn("rotação automática", data["message"])
        with mock.patch.object(coord_panel, "set_default_model") as mocked:
            status, data = self.post_json("/set-default-model", {
                "project": "ha", "model_ref": "opencode/outro-free"})
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            mocked.assert_not_called()
        with mock.patch.object(
                coord_panel, "reply_question",
                return_value={"ok": True, "form_id": "f1"}) as mocked:
            status, data = self.post_json("/reply-question", {
                "project": "bt", "mission_id": "MISS-Q-001",
                "session_id": "ses_q1", "form_id": "f1",
                "q0": "opt_a", "q1": "detalhe"})
            self.assertTrue(data["ok"])
            self.assertIn("Resposta enviada", data["message"])
            mocked.assert_called_once()
        with mock.patch.object(
                coord_panel, "interrupt_question",
                return_value={"ok": True, "mission_id": "MISS-Q-001"}) as mocked:
            status, data = self.post_json("/interrupt-question", {
                "project": "bt", "mission_id": "MISS-Q-001",
                "session_id": "ses_q1", "form_id": "f1"})
            self.assertTrue(data["ok"])
            self.assertIn("Sessão interrompida", data["message"])
            mocked.assert_called_once()
        with mock.patch.object(coord_panel, "reply_question") as mocked:
            status, data = self.post_json("/reply-question", {
                "project": "ha", "mission_id": "MISS-Q-001",
                "session_id": "ses_q1", "form_id": "f1"})
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            mocked.assert_not_called()
        self.assertEqual(self.post_json("/nao-existe", {})[0], 404)


    def test_get_decisions_config_and_ops_status_routes(self):
        status, body = self.get("/api/decisions?project=bt")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["project_id"], "bt")
        self.assertEqual(data["items"], [])
        self.assertEqual(data["count"], 0)
        status, body = self.get("/api/decisions?project=ha")
        data = json.loads(body)
        self.assertFalse(data["ok"])
        self.assertEqual(data["count"], 0)
        self.assertEqual(self.get("/api/decisions?project=nope")[0], 404)
        status, body = self.get("/api/config-status?project=bt")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["status"]["rotation_active"])
        self.assertEqual(data["status"]["question_timeout_seconds"], 900)
        self.assertIn("daily_usage", data["status"])
        self.assertIn(data["status"]["daily_usage"]["level"],
                      ("normal", "warn", "over"))
        self.assertFalse(json.loads(
            self.get("/api/config-status?project=ha")[1])["ok"])
        self.assertEqual(
            self.get("/api/config-status?project=nope")[0], 404)
        status, body = self.get("/api/ops-status?project=bt")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["status"]["ok"])
        self.assertIn("queue", data["status"])
        self.assertIn("dirty_worktrees", data["status"])
        self.assertFalse(json.loads(
            self.get("/api/ops-status?project=ha")[1])["ok"])
        self.assertEqual(self.get("/api/ops-status?project=nope")[0], 404)


    def test_api_decisions_merge_pr_only_when_pr_is_open(self):
        from unittest import mock
        (self.state / "escalations").mkdir(exist_ok=True)
        (self.state / "escalations" / "e1.json").write_text(json.dumps({
            "pr_url": "https://example.invalid/pull/9",
            "reason": "CI verde; pronto para merge",
        }))
        for state_value in ("unknown", "closed", None):
            with mock.patch.object(coord_panel, "_pr_state",
                                   return_value=state_value):
                status, body = self.get("/api/decisions?project=bt")
                data = json.loads(body)
                self.assertEqual(status, 200)
                self.assertFalse([item for item in data["items"]
                                  if item.get("kind") == "merge_pr"])
                self.assertEqual(data["attention_count"], 0)
        with mock.patch.object(coord_panel, "_pr_state", return_value="open"):
            status, body = self.get("/api/decisions?project=bt")
            data = json.loads(body)
            self.assertEqual(status, 200)
            merges = [item for item in data["items"]
                      if item.get("kind") == "merge_pr"]
            self.assertEqual(len(merges), 1)
            self.assertEqual(merges[0]["id"],
                             "merge_pr:https://example.invalid/pull/9")
            self.assertEqual(merges[0]["actions"], ["merge"])

    def test_post_approve_batch_and_archive_routes(self):
        from unittest import mock
        with mock.patch.object(
                coord_panel, "approve_batch",
                return_value={"ok": True, "count": 2,
                              "mission_ids": ["M-A", "M-B"],
                              "approved": [{}, {}]}) as mocked:
            status, data = self.post_json("/approve-batch", {
                "project": "bt", "max_items": "2"})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("2 proposta(s) aprovada(s) em lote", data["message"])
            self.assertIn("M-A", data["message"])
            mocked.assert_called_once()
            self.assertEqual(mocked.call_args.kwargs["state_dir"],
                             self.state)
            self.assertEqual(mocked.call_args.kwargs["max_items"], "2")
        with mock.patch.object(coord_panel, "approve_batch") as mocked:
            status, data = self.post_json("/approve-batch", {
                "project": "ha", "max_items": "2"})
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            mocked.assert_not_called()
        with mock.patch.object(
                coord_panel, "archive_artifacts",
                return_value={"ok": True, "count": 3,
                              "moved": [{}, {}, {}]}) as mocked:
            status, data = self.post_json("/archive-artifacts", {
                "project": "bt", "older_than_hours": "24"})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("3 artefato(s) arquivado(s)", data["message"])
            mocked.assert_called_once()
            kwargs = mocked.call_args.kwargs
            self.assertEqual(kwargs["state_dir"], self.state)
            self.assertEqual(kwargs["older_than_hours"], 24.0)
            self.assertFalse(kwargs["dry_run"])
            self.assertEqual(kwargs["authorized_by"], "painel")
        with mock.patch.object(coord_panel, "archive_artifacts") as mocked:
            status, data = self.post_json("/archive-artifacts", {
                "project": "ha"})
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            mocked.assert_not_called()
        with mock.patch.object(coord_panel, "archive_artifacts") as mocked:
            status, data = self.post_json("/archive-artifacts", {
                "project": "bt", "older_than_hours": "abc"})
            self.assertFalse(data["ok"])
            self.assertIn("Não foi possível arquivar", data["message"])
            mocked.assert_not_called()


    def test_result_summary_endpoint_and_render_contract(self):
        import pathlib
        result_file = self.state / "results" / "MISS-REV-001.md"
        result_file.write_text(
            "# Resultado — MISS-REV-001\n\n"
            "- agente: A\n- task_type: revisao-produto\n"
            "- modelo: opencode/hy4-flash-free\n- tentativa: 1\n\n"
            "---\nRESULTADO MISS-REV-001 — Veredito: APROVADO\n",
            encoding="utf-8")
        status, body = self.get(
            "/api/result-summary?project=bt&file=MISS-REV-001.md")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["summary"]["verdict"], "aprovado")
        self.assertEqual(data["summary"]["mission_id"], "MISS-REV-001")
        self.assertEqual(data["summary"]["agent"], "A")
        for key in coord_panel.RESULT_SUMMARY_KEYS:
            self.assertIn(key, data["summary"])
            self.assertIn(key, data)
        # traversal e inexistente recusados sem vazar conteúdo
        status, body = self.get(
            "/api/result-summary?project=bt&file=../dispatcher/state.json")
        data = json.loads(body)
        self.assertFalse(data["ok"])
        self.assertIn("inválido", data["error"])
        status, body = self.get(
            "/api/result-summary?project=bt&file=nao-existe.md")
        self.assertFalse(json.loads(body)["ok"])
        self.assertFalse(json.loads(self.get(
            "/api/result-summary?project=ha&file=R1.md")[1])["ok"])
        self.assertEqual(self.get(
            "/api/result-summary?project=nope&file=R1.md")[0], 404)
        self.assertIn("/api/result-summary", coord_panel.PAGE_JS)
        self.assertIn("resultSummaryHtml", coord_panel.PAGE_JS)
        self.assertIn("Resumo executivo", coord_panel.PAGE_JS)
        self.assertIn("data-result-summary", coord_panel.PAGE_JS)
        self.assertIn("data-result-decision", coord_panel.PAGE_JS)
        self.assertIn(".result-summary", coord_panel.PAGE_CSS)
        self.assertIn(".result-diff-pre", coord_panel.PAGE_CSS)


    def test_decisions_info_vs_warn_and_scene_consistency(self):
        auto_path = self.state / "dispatcher" / "auto.json"
        auto_path.write_text(json.dumps({
            "enabled": True, "workers": 2,
            "default_model_ref": "opencode/hy4-flash-free",
            "max_missions_per_day": 10, "max_tokens_per_day": 5000,
            "max_paid_cost_per_day": 0,
        }))
        (self.state / "queue").mkdir(exist_ok=True)
        (self.state / "queue" / "001.json").write_text(json.dumps({
            "mission_id": "MISS-RUN"}))
        status, body = self.get("/api/decisions?project=bt")
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["attention_count"], 0)
        self.assertEqual(data["info_count"], 1)
        self.assertEqual(data["items"][0]["severity"], "info")
        self.assertEqual(data["items"][0]["config_key"],
                         "default_model_ref")
        status, body = self.get("/api/scene?project=bt")
        scene = json.loads(body)
        areas = {a["id"]: a["lighting"] for a in scene["areas"]}
        self.assertEqual(areas["decisions"], "dim")
        self.assertEqual(areas["infra"], "on")


    def test_mentor_api_read_only_and_no_state_mutation(self):
        state_path = self.state / "dispatcher" / "state.json"
        before = state_path.read_text()
        status, body = self.get("/api/mentor?project=bt")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["project_id"], "bt")
        mentor = data["mentor"]
        self.assertEqual(mentor["mode"], "llm_read_only")
        self.assertTrue(mentor["read_only"])
        self.assertFalse(mentor["autonomy"])
        self.assertFalse(mentor["enabled"])
        self.assertIn("mentor_enabled", mentor["blocked_reason"])
        self.assertEqual(mentor["limits"]["messages"], 20)
        self.assertEqual(mentor["limits"]["tokens"], 200000)
        self.assertEqual(mentor["limits"]["timeout_seconds"], 120)
        self.assertEqual(mentor["history"], [])
        self.assertEqual(len(mentor["context"]["context_sha256"]), 64)
        self.assertEqual(mentor["context_sha256"],
                         mentor["context"]["context_sha256"])
        self.assertEqual(state_path.read_text(), before)
        status, body = self.get("/api/mentor")
        self.assertTrue(json.loads(body)["ok"])
        status, body = self.get("/api/mentor?project=ha")
        self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(self.get("/api/mentor?project=nope")[0], 404)
        status, body = self.get("/legado?project=bt")
        self.assertIn("data-mentor-panel", body)
        self.assertIn('data-mentor-mode="llm_read_only"', body)
        self.assertIn("Mentor / Supervisor", body)
        self.assertIn("LLM desligado (opt-in)", body)
        self.assertNotIn("leitura determinística", body)

    def test_mentor_ask_clear_endpoints_async_and_readonly_project(self):
        from unittest import mock
        import pathlib
        auto_path = self.state / "dispatcher" / "auto.json"
        auto_path.write_text(json.dumps({
            "enabled": True, "workers": 2,
            "mentor_enabled": True,
            "mentor_max_messages_per_day": 3,
            "mentor_max_tokens_per_day": 1000,
            "mentor_timeout_seconds": 60,
        }))
        (self.state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {}, "evaluations": []}))
        state_before = (self.state / "dispatcher" / "state.json").read_text()
        fake = mock.Mock()
        fake.pid = 9876
        fake.wait.return_value = 0
        with mock.patch.object(coord_panel.subprocess, "Popen",
                               return_value=fake) as popen:
            status, data = self.post_json("/mentor-ask", {
                "project": "bt", "question": "Explique a decisão"})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("pensando", data["message"])
            popen.assert_called_once()
            cmd = popen.call_args.args[0]
            self.assertIn("coord_mentor.py", cmd[1])
            self.assertIn("--request-file", cmd)
        import coord_mentor
        request_file = coord_mentor.request_path(self.state, "bt")
        self.assertTrue(request_file.is_file())
        request_file.unlink()
        self.assertEqual((self.state / "dispatcher" / "state.json").read_text(),
                         state_before)
        # pergunta vazia/desligado recusadas
        status, data = self.post_json("/mentor-ask", {
            "project": "bt", "question": "   "})
        self.assertFalse(data["ok"])
        self.assertIn("pergunta do mentor vazia", data["message"])
        auto_path.write_text(json.dumps({
            "enabled": True, "workers": 2, "mentor_enabled": False}))
        with mock.patch.object(coord_panel.subprocess, "Popen") as popen2:
            status, data = self.post_json("/mentor-ask", {
                "project": "bt", "question": "Oi"})
            self.assertFalse(data["ok"])
            self.assertIn("desligado", data["message"])
            popen2.assert_not_called()
        with mock.patch.object(coord_panel.subprocess, "Popen") as popen3:
            status, data = self.post_json("/mentor-ask", {
                "project": "ha", "question": "Oi"})
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            popen3.assert_not_called()
        # clear arquiva histórico e audita
        coord_mentor._write_json_atomic(
            coord_mentor.history_path(self.state, "bt"),
            [{"question": "q", "answer": "a"}])
        status, data = self.post_json("/mentor-clear", {"project": "bt"})
        self.assertTrue(data["ok"])
        self.assertIn("Conversa do mentor arquivada", data["message"])
        archived = list((self.state / "mentor").glob("bt-*.json"))
        self.assertTrue(any(p.name != "bt.history.json" for p in archived))
        self.assertEqual(coord_mentor.read_history(self.state, "bt"), [])
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "mentor_clear")
        status, data = self.post_json("/mentor-clear", {"project": "ha"})
        self.assertFalse(data["ok"])
        self.assertIn("somente leitura", data["message"])


    def test_corte_c_timeline_endpoint_and_drawer_markup(self):
        import hashlib
        state_file = self.state / "dispatcher" / "state.json"
        before = hashlib.sha256(state_file.read_bytes()).hexdigest()
        status, body = self.get("/api/timeline?project=bt")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "timeline_read_only")
        self.assertTrue(data["read_only"])
        self.assertFalse(data["persisted"])
        self.assertIn("events", data)
        self.assertEqual(data["limit"], coord_panel.TIMELINE_EVENT_LIMIT)
        self.assertFalse(json.loads(
            self.get("/api/timeline?project=ha")[1])["ok"])
        self.assertEqual(self.get("/api/timeline?project=nope")[0], 404)
        self.assertEqual(
            hashlib.sha256(state_file.read_bytes()).hexdigest(), before)
        self.assertFalse((self.state / "memory").exists())
        status, body = self.get("/legado?project=bt")
        for needle in ('data-drawer-open="mentor"',
                       'data-drawer-open="timeline"',
                       'data-zone-drawer="mentor"',
                       'data-mentor-fab',
                       'data-lazy-fragment="timeline"',
                       'id="zone-timeline"',
                       'data-seat-dossier'):
            self.assertIn(needle, body, needle)
        status, frag = self.get("/api/panel-fragment?project=bt&name=timeline")
        self.assertEqual(status, 200)
        for needle in ('data-timeline-replay', 'data-replay-controls',
                       'data-timeline-event-index'):
            self.assertIn(needle, frag, needle)
        self.assertEqual(
            hashlib.sha256(state_file.read_bytes()).hexdigest(), before)

    def test_corte_b_tasks_tv_board_and_rich_doll_endpoints(self):
        import hashlib
        state_file = self.state / "dispatcher" / "state.json"
        before = hashlib.sha256(state_file.read_bytes()).hexdigest()
        status, body = self.get("/api/scene?project=bt")
        scene = json.loads(body)
        self.assertTrue(scene["ok"])
        self.assertIn("tasks_tv", scene)
        self.assertIn("tasks_today", scene)
        self.assertEqual(scene["tasks_tv"]["active"][0]["mission_id"],
                         "MISS-RUN")
        self.assertTrue(scene["tasks_tv"]["read_only"])
        self.assertIn("counts", scene["tasks_today"])
        status, body = self.get("/api/agents?project=bt")
        agents = json.loads(body)
        self.assertIn("tasks_tv", agents)
        status, body = self.get("/legado?project=bt")
        for needle in ("data-region=\"tasks-board\"",
                       'data-doll="rich"',
                       "data-doll-prop", 'class="hair"',
                       'class="face"', 'data-seat-open="worker-1"',
                       'data-seat-detail="worker-1"'):
            self.assertIn(needle, body, needle)
        # home limpa: Tasks TV não fica na página; API continua expondo
        self.assertNotIn("data-tasks-tv", body)
        # sem tarefas de hoje, o quadro vazio não ocupa espaço
        self.assertNotIn("data-task-column", body)
        self.assertEqual(
            hashlib.sha256(state_file.read_bytes()).hexdigest(), before)

    def test_seat_dossier_and_scene_corte_d_endpoints(self):
        import hashlib
        state_file = self.state / "dispatcher" / "state.json"
        before = hashlib.sha256(state_file.read_bytes()).hexdigest()
        status, body = self.get(
            "/api/seat-dossier?project=bt&seat=worker-1")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "seat_dossier_read_only")
        self.assertTrue(data["read_only"])
        self.assertFalse(data["persisted"])
        self.assertEqual(data["seat"], "worker-1")
        self.assertEqual(len(data["digest"]), 64)
        self.assertFalse((self.state / "memory").exists())
        self.assertEqual(
            hashlib.sha256(state_file.read_bytes()).hexdigest(), before)
        status, body = self.get(
            "/api/seat-dossier?project=bt&seat=invalido")
        self.assertFalse(json.loads(body)["ok"])
        status, body = self.get(
            "/api/seat-dossier?project=ha&seat=worker-1")
        self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(self.get(
            "/api/seat-dossier?project=nope&seat=worker-1")[0], 404)
        status, body = self.get("/api/scene?project=bt")
        scene = json.loads(body)
        self.assertTrue(scene["ok"])
        self.assertTrue(scene["coordination"]["not_a_seat"])
        self.assertNotIn("coordination",
                         [seat["id"] for seat in scene["seats"]])
        for seat in scene["seats"]:
            self.assertIn("role", seat)
            self.assertIn("role_label", seat)
            self.assertIn("dossier", seat)
            self.assertFalse(seat["dossier"]["persisted"])
        status, body = self.get("/api/agents?project=bt")
        agents = json.loads(body)
        self.assertTrue(agents["coordination"]["read_only"])
        status, body = self.get("/legado?project=bt")
        self.assertIn("data-coordination-character", body)
        self.assertIn("data-delegation-arrows", body)
        self.assertIn("data-seat-dossier", body)
        status, data = self.post_json("/seat-note", {
            "project": "bt", "seat": "worker-1", "note": "x"})
        self.assertEqual(status, 404)
        self.assertEqual(
            hashlib.sha256(state_file.read_bytes()).hexdigest(), before)

    def test_mentor_intent_and_forward_endpoints_and_readonly_project(self):
        import hashlib
        repo_bt = self.root / "repo-bt"
        (repo_bt / "docs" / "operations").mkdir(parents=True, exist_ok=True)
        (repo_bt / "docs" / "operations" / "AGENT_KERNEL.md").write_text(
            "# Kernel\n", encoding="utf-8")
        (repo_bt / "docs" / "operations" / "X.md").write_text(
            "# X\n", encoding="utf-8")
        mission = {
            "mission_id": "MISS-HTTP-PROP-001", "agent": "C",
            "worktree": str(repo_bt),
            "scope": "Atualizar documentação de teste",
            "instructions": (
                "Atualize docs/operations/X.md; sem commit, sem push, "
                "sem PR, sem merge, sem schema/TRUST/release."),
            "task_type": "diagnostico-docs",
            "authorization_reference": "autorizacao-teste",
            "question_policy": "allow", "question_auto_answer": "off",
            "execution_profile": "docs", "permission_profile": "read_only",
            "paths": ["docs/operations/X.md"],
            "coordinator": {"item_id": "BL-777", "stage": "diagnostico",
                            "cycle_id": "BL-777-ciclo-1", "step": 1},
        }
        proposal_file = self.state / "proposals" / "p-http.json"
        proposal_file.write_text(json.dumps({
            "action": "propose", "proposal_id": "prop-http",
            "mission": mission, "reason": "proposta de teste",
        }), encoding="utf-8")
        state_before = hashlib.sha256(
            (self.state / "dispatcher" / "state.json").read_bytes()).hexdigest()
        status, data = self.post_json("/mentor-intent", {
            "project": "bt", "text": "Encaminhar a decisão do mentor",
            "proposal_file": "p-http.json"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("Intenção registrada", data["message"])
        import coord_mentor
        intents = coord_mentor.read_intents(self.state, "bt",
                                            status="pending")
        self.assertEqual(len(intents), 1)
        intent_id = intents[0]["intent_id"]
        status, body = self.get("/api/decisions?project=bt")
        decisions = json.loads(body)
        card = [item for item in decisions["items"]
                if item.get("kind") == "mentor_intent"]
        self.assertEqual(len(card), 1)
        self.assertEqual(card[0]["target"]["intent_id"], intent_id)
        self.assertEqual(card[0]["action"], "forward")
        self.assertGreaterEqual(decisions["attention_count"], 1)
        status, body = self.get("/api/mentor?project=bt")
        payload = json.loads(body)
        self.assertEqual(len(payload["mentor"]["intents"]), 1)
        self.assertEqual(
            payload["mentor"]["intents"][0]["intent_id"], intent_id)
        coord = payload["mentor"]["context"]["coordinator"]
        self.assertEqual(coord["mode"], "coordinator_explain_state")
        self.assertTrue(coord["read_only"])
        self.assertGreaterEqual(coord["counts"]["pending_proposals"], 1)
        status, body = self.get("/legado?project=bt")
        self.assertIn('action="/mentor-intent"', body)
        self.assertIn("data-mentor-bridge", body)
        self.assertIn('action="/mentor-forward"', body)
        self.assertIn("Encaminhar ao coordenador", body)
        self.assertIn("data-confirm=", body)
        self.assertIn("askConfirm", coord_panel.PAGE_JS)
        # encaminhar cria/valida proposta, não enfileira e audita
        status, data = self.post_json("/mentor-forward", {
            "project": "bt", "intent_id": intent_id})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("Intenção encaminhada ao coordenador", data["message"])
        self.assertIn("p-http.json", data["message"])
        self.assertIn("nada enfileirado", data["message"])
        self.assertEqual(
            hashlib.sha256((self.state / "dispatcher" / "state.json")
                           .read_bytes()).hexdigest(),
            state_before)
        self.assertEqual(list((self.state / "queue").glob("*.json")), [])
        audit = [json.loads(line) for line in
                 (self.state / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(audit[-1]["action"], "mentor_forward")
        self.assertEqual(audit[-1]["intent_id"], intent_id)
        self.assertFalse(audit[-1]["enqueued"])
        stored = coord_mentor.load_intent(self.state, "bt", intent_id)
        self.assertEqual(stored["status"], "forwarded")
        # dedup no segundo clique
        status, data = self.post_json("/mentor-forward", {
            "project": "bt", "intent_id": intent_id})
        self.assertFalse(data["ok"])
        self.assertIn("dedup", data["message"])
        # projeto somente leitura e intenção inexistente
        status, data = self.post_json("/mentor-intent", {
            "project": "ha", "text": "oi"})
        self.assertFalse(data["ok"])
        self.assertIn("somente leitura", data["message"])
        status, data = self.post_json("/mentor-forward", {
            "project": "ha", "intent_id": intent_id})
        self.assertFalse(data["ok"])
        self.assertIn("somente leitura", data["message"])
        status, data = self.post_json("/mentor-forward", {
            "project": "bt", "intent_id": "mi-nao-existe"})
        self.assertFalse(data["ok"])
        self.assertIn("não encontrada", data["message"])


class BackgroundAndActionsTest(unittest.TestCase):
    def test_bg_cached_is_non_blocking_and_refreshes(self):
        import threading, time
        cache = {}
        started = threading.Event()
        release = threading.Event()
        def loader():
            started.set()
            release.wait(2)
            return "v1"
        t0 = time.time()
        self.assertIsNone(coord_panel._bg_cached(cache, "k", 60, loader))
        self.assertLess(time.time() - t0, 0.2)
        self.assertTrue(started.wait(1))
        release.set()
        deadline = time.time() + 2
        while cache["k"][2] and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(coord_panel._bg_cached(cache, "k", 60, loader), "v1")
        # valor antigo é devolvido imediatamente enquanto atualiza em fundo
        cache["k"] = (time.time() - 1000, "v1", False)
        started2 = threading.Event()
        release2 = threading.Event()
        def loader2():
            started2.set()
            release2.wait(2)
            return "v2"
        t0 = time.time()
        self.assertEqual(coord_panel._bg_cached(cache, "k", 60, loader2), "v1")
        self.assertLess(time.time() - t0, 0.2)
        self.assertTrue(started2.wait(1))
        release2.set()
        deadline = time.time() + 2
        while cache["k"][2] and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(coord_panel._bg_cached(cache, "k", 60, loader2), "v2")

    def test_github_counts_uses_background_cache(self):
        import subprocess, time
        from unittest import mock
        coord_panel._GITHUB_COUNT_CACHE.clear()
        calls = []
        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if "pr" in cmd:
                out = '[{"number": 1}, {"number": 2}]'
            else:
                out = '[{"number": 1}]'
            return subprocess.CompletedProcess(cmd, 0, out, "")
        with mock.patch.object(coord_panel.subprocess, "run", side_effect=fake_run):
            self.assertEqual(coord_panel._github_counts(
                {"github": "fake/repo"}), (None, None))
            deadline = time.time() + 2
            while True:
                cached = coord_panel._GITHUB_COUNT_CACHE.get("fake/repo")
                if cached and not cached[2]:
                    break
                if time.time() > deadline:
                    self.fail("cache não atualizou")
                time.sleep(0.01)
            self.assertEqual(coord_panel._github_counts(
                {"github": "fake/repo"}), (2, 1))
        self.assertEqual(coord_panel._github_counts({"github": ""}), (None, None))
        coord_panel._GITHUB_COUNT_CACHE.clear()

    def test_merge_and_close_pr_with_fake_runner(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            calls = []
            def runner(cmd, **kwargs):
                calls.append(cmd)
                if "view" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, json.dumps({
                            "state": "OPEN", "mergeable": "MERGEABLE",
                            "statusCheckRollup": [], "title": "T"}), "")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            result = coord_panel.merge_pr(
                "https://github.com/o/r/pull/7", runner=runner,
                repo_slug="o/r", state_dir=root)
            self.assertTrue(result["ok"])
            self.assertEqual(result["merged"], 7)
            self.assertTrue((root / "approvals.jsonl").is_file())
            self.assertTrue(all("o/r" in cmd for cmd in calls))
            def bad_runner(cmd, **kwargs):
                calls.append(cmd)
                if "view" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, json.dumps({
                            "state": "OPEN", "mergeable": "MERGEABLE",
                            "statusCheckRollup": [{
                                "status": "COMPLETED",
                                "conclusion": "FAILURE"}],
                            "title": "T"}), "")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            before = len(calls)
            bad = coord_panel.merge_pr(
                "https://github.com/o/r/pull/8", runner=bad_runner,
                repo_slug="o/r", state_dir=root)
            self.assertFalse(bad["ok"])
            self.assertIn("checks", bad["error"])
            self.assertEqual(len(calls) - before, 1)
            closed = coord_panel.close_pr(
                "https://github.com/o/r/pull/7", runner=runner,
                repo_slug="o/r")
            self.assertTrue(closed["ok"])
            self.assertEqual(closed["closed"], 7)
            self.assertIn("o/r", calls[-1])

    def test_start_item_and_approve_use_project_paths(self):
        import subprocess
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state = root / "state"
            (state / "proposals").mkdir(parents=True)
            (state / "proposals" / "p.json").write_text("{}")
            ok = subprocess.CompletedProcess([], 0, "proposta gerada\n", "")
            with mock.patch.object(coord_panel.subprocess, "run",
                                   return_value=ok) as mocked:
                result = coord_panel.start_item(
                    "BL-090", "a.py b.py", repo=root,
                    question_auto_answer="bounded")
                self.assertTrue(result["ok"])
                cmd = mocked.call_args.args[0]
                self.assertIn(str(root / ".opencode/scripts/coord_coordinator.py"), cmd)
                self.assertIn("--seat-worktrees", cmd)
                self.assertIn("--paths", cmd)
                self.assertIn("a.py", cmd)
                self.assertIn("--question-auto-answer", cmd)
                self.assertIn("bounded", cmd)
                guided = coord_panel.start_item(
                    "BL-090", "", repo=root, guided=True)
                self.assertTrue(guided["ok"])
                cmd = mocked.call_args.args[0]
                self.assertIn("--guided", cmd)
                self.assertIn("--question-auto-answer", cmd)
                self.assertFalse(coord_panel.start_item(
                    "BL-090", "", repo=root, guided=True,
                    question_auto_answer="bounded")["ok"])
                form_html = coord_panel._backlog_html(root)
                self.assertIn('name="guided"', form_html)
                result = coord_panel.approve_proposal(
                    "p.json", state_dir=state, repo=root)
                self.assertTrue(result["ok"])
                cmd = mocked.call_args.args[0]
                self.assertIn("--approve-proposal", cmd)
                self.assertIn(str(state / "proposals" / "p.json"), cmd)
            self.assertFalse(coord_panel.start_item("invalido", "", repo=root)["ok"])
            self.assertFalse(coord_panel.start_item(
                "BL-090", "", repo=root,
                question_auto_answer="talvez")["ok"])

    def test_panel_discard_mission_and_resume_guard(self):
        import subprocess
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "dispatcher").mkdir()
            (root / "queue").mkdir()
            (root / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {
                    "M-DISC": {"mission_id": "M-DISC", "state": "DISCARDED"},
                    "M-LIM": {"mission_id": "M-LIM", "state": "MODEL_LIMITED"},
                },
                "evaluations": [], "model_limits": {},
            }))
            guard = coord_panel.resume_mission("M-DISC", root)
            self.assertFalse(guard["ok"])
            self.assertIn("DISCARDED", guard["error"])
            payload = json.dumps({
                "mode": "discard_mission", "state": "DISCARDED",
                "previous_state": "MODEL_LIMITED",
                "closure": {"action": "discard"}})
            ok = subprocess.CompletedProcess([], 0, payload, "")
            with mock.patch.object(coord_panel.subprocess, "run",
                                   return_value=ok) as mocked:
                result = coord_panel.discard_mission(
                    "M-LIM", "motivo teste", state_dir=root, repo=root)
                self.assertTrue(result["ok"])
                cmd = mocked.call_args.args[0]
                self.assertIn("--discard-mission", cmd)
                self.assertIn("M-LIM", cmd)
                self.assertIn("--discard-reason", cmd)
                self.assertIn("motivo teste", cmd)
            bad = subprocess.CompletedProcess(
                [], 2, json.dumps({"blocked": True, "reason": "estado ativo"}), "")
            with mock.patch.object(coord_panel.subprocess, "run",
                                   return_value=bad):
                result = coord_panel.discard_mission(
                    "M-LIM", state_dir=root, repo=root)
                self.assertFalse(result["ok"])
                self.assertIn("estado ativo", result["error"])

    def test_config_fallback_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fallback = coord_panel.load_projects(root / "nao-existe.json")
            self.assertEqual(fallback["source"], "fallback")
            self.assertEqual(fallback["default_project"], "better-talker")
            bad = root / "bad.json"
            bad.write_text("{invalido")
            safe = coord_panel.safe_load_projects(bad)
            self.assertEqual(safe["source"], "fallback")
            self.assertIn("config_error", safe)
            cfg = root / "traversal.json"
            cfg.write_text(json.dumps({
                "version": 1, "default_project": "x",
                "projects": [{
                    "id": "x", "name": "X", "repo_path": str(root),
                    "state_dir": None, "backlog_path": "../fora.md",
                    "capabilities": {"automation": False},
                }],
            }))
            with self.assertRaises(ValueError):
                coord_panel.load_projects(cfg)




class OfficeCorteE1Test(unittest.TestCase):
    """E1: composição responsiva, HUD, drawer do assento e backlog filtrado."""

    def _project(self, root):
        repo = root / "repo"
        repo.mkdir()
        return {
            "id": "bt", "name": "BT", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(root / "state"),
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def _snap(self):
        return {
            "paused": False, "usage": {"missions": 1, "tokens": 100},
            "pending_queue": [], "pending_proposals": [], "escalations": [],
            "results": [], "pending_decisions": [], "missions": [],
            "auto_config": {"workers": 2, "max_missions_per_day": 10,
                            "max_tokens_per_day": 5000,
                            "max_paid_cost_per_day": 0.5},
            "coordinator_config": {},
        }

    def test_hud_unico_discreto_e_destacado_com_usage_e_paused(self):
        empty = coord_panel._attention_strip_html(
            {"paused": False}, {"id": "bt"}, attention_items=[])
        self.assertIn('data-attention-strip', empty)
        self.assertIn('hud-attention-btn calm', empty)
        self.assertIn('data-attention-count="0"', empty)
        self.assertIn('Nada precisa de você', empty)
        self.assertNotIn('data-attention-empty', empty)
        self.assertNotIn('Nada aguardando decisão agora</p>', empty)
        item = {"kind": "proposal", "kind_label": "Proposta",
                "title": "BL-1", "summary": "pronta"}
        busy = coord_panel._attention_strip_html(
            {"paused": True}, {"id": "bt"}, attention_items=[item])
        self.assertIn('hud-attention-btn warn', busy)
        self.assertIn('data-attention-count="1"', busy)
        self.assertIn('data-attention-kind="proposal"', busy)
        self.assertIn('<span class="pill warn hud-paused" '
                      'data-attention-paused>PAUSED</span>', busy)
        # aviso informativo não entra no HUD de atenção real
        info = {"kind": "config_alert", "severity": "info", "kind_label": "Info",
                "title": "Aviso", "summary": "informativo"}
        calm = coord_panel._attention_strip_html(
            {"paused": False}, {"id": "bt"}, attention_items=[info])
        self.assertIn('data-attention-count="0"', calm)
        self.assertIn('Nada precisa de você', calm)

        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(pathlib.Path(tmp))
            body = coord_panel._project_body_content(
                self._snap(), project)
            hud = body.split('data-hrm-hud', 1)[1] \
                .split('data-hrm-rails', 1)[0]
            self.assertIn('data-project-hud', hud)
            self.assertIn('data-attention-strip', hud)
            # usage sai do HUD (home limpa); permanece na Operação
            self.assertNotIn('id="usage-region"', hud)
            self.assertGreater(body.find('id="usage-region"'), body.find('id="zone-ops"'))
            # único ponto de Operação no HUD
            self.assertIn('data-drawer-open="ops"', hud)
            # badges/config ficam no drawer Build/Infra
            self.assertEqual(body.count('id="config-region"'), 1)
            self.assertGreater(body.find('id="config-region"'),
                               body.find('id="zone-infra"'))
            self.assertNotIn('data-config-panel', hud)
            # caixas vazias não ocupam espaço
            self.assertNotIn('Precisa de atenção', body)
            self.assertNotIn('<h2 id="prs-title">PRs abertos', body)

    def test_caixas_vazias_e_colunas_de_tarefas_ocultas(self):
        self.assertEqual(coord_panel._attention_html(
            {"pending_proposals": [], "escalations": [], "missions": [],
             "pending_decisions": []}, include_decisions=False), "")
        self.assertEqual(coord_panel._prs_html({"open_prs": []}), "")
        empty_board = coord_panel._tasks_board_html({
            "today": "2026-12-31", "items": [], "all": [],
            "counts": {"total": 0, "running": 0, "done": 0,
                       "attention": 0, "queued": 0}})
        self.assertEqual(empty_board, "")
        row = {"mission_id": "MISS-E1", "state": "RUNNING",
               "state_label": "Executando", "role_label": "Execução"}
        board = coord_panel._tasks_board_html({
            "today": "2026-12-31", "items": [row], "all": [row],
            "counts": {"total": 1, "running": 1, "done": 0,
                       "attention": 0, "queued": 0}})
        self.assertIn('data-task-column="running"', board)
        self.assertNotIn('data-task-column="queued"', board)
        self.assertNotIn('data-task-column="done"', board)
        self.assertNotIn('data-task-column="attention"', board)
        self.assertNotIn('Nada aqui', board)

    def test_backlog_items_filtra_concluidos_e_estados_nao_prontos(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            ops = repo / "docs" / "operations"
            ops.mkdir(parents=True)
            (ops / "BACKLOG.md").write_text(
                "# Backlog\n\n"
                "### BL-001 — Item pronto\n"
                "- **Estado/próxima ação:** `pronto` — pode iniciar.\n\n"
                "### BL-002 — Item sem estado\n"
                "- **Valor:** legado compatível.\n\n"
                "### BL-115 — Item concluído\n"
                "- **Estado/próxima ação:** `concluído` em 31/12/2026 — PR #190.\n\n"
                "### BL-117 — Item bloqueado\n"
                "- **Estado/próxima ação:** `bloqueado` — depende da fase 2.\n\n"
                "### AUTO-6 — Item adiado\n"
                "- **Estado/próxima ação:** `adiado` em 31/12/2026.\n\n"
                "### AUTO-12 — Item em ciclo\n"
                "- **Estado/próxima ação:** `em-ciclo` — aguardando.\n",
                encoding="utf-8")
            items = coord_panel.backlog_items(repo)
            self.assertEqual([i[0] for i in items], ["BL-001", "BL-002"])
            html = coord_panel._backlog_html(repo)
            self.assertIn('value="BL-001"', html)
            self.assertIn('value="BL-002"', html)
            self.assertNotIn('BL-115', html)
            self.assertNotIn('BL-117', html)
            self.assertNotIn('AUTO-6', html)
            self.assertNotIn('AUTO-12', html)
            # sem itens prontos: mensagem clara e formulário sem item stale
            (ops / "BACKLOG.md").write_text(
                "### BL-115 — Item concluído\n"
                "- **Estado/próxima ação:** `concluído` em 31/12/2026.\n",
                encoding="utf-8")
            self.assertEqual(coord_panel.backlog_items(repo), [])
            empty = coord_panel._backlog_html(repo)
            self.assertIn("Nenhum item pronto no backlog", empty)
            self.assertNotIn("BL-115", empty)
            self.assertIn("disabled", empty)

    def test_drawer_do_assento_placa_tags_e_tv_na_moldura(self):
        seats = [
            {"id": "worker-1", "label": "Assento 1", "state": "working",
             "mission_id": "MISS-E1", "role": "execucao",
             "role_label": "Execução", "text": "Executando",
             "model": "opencode/x", "timeline": [{
                 "mission_id": "MISS-E1", "state": "RUNNING",
                 "when": "2026-12-31T12:00:00+00:00"}],
             "dossier": {"items": [], "counts": {}}},
            {"id": "worker-2", "label": "Assento 2", "state": "idle",
             "role": "sem_missao", "role_label": "Sem missão",
             "text": "Ocioso", "dossier": {"items": [], "counts": {}}},
        ]
        snap = self._snap()
        project = {"id": "bt", "name": "BT", "color": "#3b82f6",
                   "capabilities": {"automation": True, "actions": True}}
        room = coord_panel._agent_scene(snap, project, seats=seats)
        self.assertIn('data-hrm-floor', room)
        self.assertIn('data-hrm-hud', room)
        self.assertIn('data-hrm-program', room)
        self.assertIn('data-hrm-grid', room)
        self.assertIn('hrm-worker-tile', room)
        self.assertIn('data-hrm-worker="worker-1"', room)
        rails = room[room.index('data-hrm-rails'):room.index('id="zone-seat"')]
        # home limpa: sem TV/periféricos/rodapé no palco principal
        self.assertNotIn('data-tasks-tv', room)
        self.assertNotIn('data-hrm-peripherals', room)
        self.assertNotIn('data-hrm-footer', room)
        self.assertNotIn('id="seat-status"', rails)
        self.assertNotIn('data-seat-timeline', rails)
        self.assertNotIn('data-seat-dossier', rails)
        self.assertIn('data-mobile-room-toggle', rails)
        self.assertIn('Ver sala', rails)
        self.assertIn('class="seat-mobile-list"', rails)
        self.assertIn('data-mobile-seat="worker-1"', rails)
        self.assertIn('data-drawer-open="ops"', rails)
        drawer = room[room.index('id="zone-seat"'):]
        self.assertIn('data-zone-drawer="seat"', drawer)
        self.assertIn('id="seat-status"', drawer)
        self.assertIn('data-seat-timeline="worker-1"', drawer)
        self.assertIn('data-seat-dossier="worker-1"', drawer)
        self.assertIn('data-seat-detail="worker-1"', drawer)
        self.assertIn('data-seat-open="worker-1"', room)
        self.assertIn('data-coordination-plate', room)
        coord = room.split('class="coordination-doll"', 1)[1] \
            .split('</button>', 1)[0]
        self.assertIn('class="coord-plate"', coord)
        self.assertIn('Coordenação', coord)
        self.assertIn('data-coordination-label', coord)
        css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
        for marker in (
                '.project-hud', '.hud-attention-btn',
                '.coordination-doll .coord-plate',
                'background:#111827f2',
                '.hrm-floor', '.hrm-rails', '.hrm-floor-grid',
                '.hrm-worker-tile', '.hrm-program', '.hrm-peripherals',
                '.hrm-footer', '.seat-mobile-list{display:none;',
                '.seat-detail[hidden]',
                'width:min(420px,90vw)',
                'overflow-x:hidden'):
            self.assertIn(marker, css, marker)
        js = coord_panel.PAGE_JS
        for marker in ('openSeatDrawer', 'syncSeatDetail',
                       'data-seat-open', 'data-seat-select',
                       'data-mobile-room-toggle', 'activeSeatId'):
            self.assertIn(marker, js, marker)

    def test_responsivo_tablet_sidebar_e_mobile_cards_bottom_sheet(self):
        css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
        js = coord_panel.PAGE_JS
        for marker in (
                '@media(max-width:1199px) and (min-width:720px)',
                '@media(max-width:720px)',
                'grid-template-columns:4rem minmax(0,1fr)',
                'sidebar-open', '#sidebar-backdrop',
                'min-height:60vh',
                'max-height:85vh', 'width:100vw',
                'min-height:2.75rem',
                'prefers-reduced-motion', 'prefers-contrast:more',
                'overflow-x:hidden', 'clamp('):
            self.assertIn(marker, css, marker)
        for marker in ('setSidebarOpen', 'data-sidebar-toggle',
                       'sidebar-open', 'data-mobile-room-toggle',
                       'openSeatDrawer', 'syncSeatDetail'):
            self.assertIn(marker, js, marker)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            registry = {"version": 1, "default_project": "bt",
                        "projects": [project], "source": "test"}
            page = coord_panel._render_shell(
                title="x", page="project", active="office",
                project=project, content="<div>oi</div>",
                registry=registry, attention_count=0)
            for marker in ('id="sidebar-toggle"', 'data-sidebar-toggle',
                           'aria-controls="app-sidebar"',
                           'id="app-sidebar"', 'id="sidebar-backdrop"',
                           'aria-label="Abrir menu"'):
                self.assertIn(marker, page, marker)




class OfficeCorteE1BTest(unittest.TestCase):
    """E1-B: Piso HRM em grade, 100dvh sem scroll no main e auxiliares em drawer."""

    def _project(self, root):
        repo = root / "repo"
        repo.mkdir()
        return {
            "id": "bt", "name": "BT", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(root / "state"),
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def _snap(self):
        return {
            "paused": False, "usage": {"missions": 1, "tokens": 1200},
            "pending_queue": [], "pending_proposals": [],
            "escalations": [{"reason": "pronto_para_merge"}],
            "results": [], "pending_decisions": [], "missions": [],
            "auto_config": {"workers": 2, "max_missions_per_day": 10,
                            "max_tokens_per_day": 5000,
                            "max_paid_cost_per_day": 0.5},
            "coordinator_config": {},
        }

    def test_hrm_floor_grid_regions_and_isometric_stage(self):
        seats = [
            {"id": "worker-1", "label": "Assento 1", "state": "working",
             "mission_id": "MISS-E1B", "role": "execucao",
             "role_label": "Execução", "text": "Executando",
             "model": "opencode/x", "timeline": [],
             "dossier": {"items": [], "counts": {}}},
            {"id": "worker-2", "label": "Assento 2", "state": "idle",
             "role": "sem_missao", "role_label": "Sem missão",
             "text": "Ocioso", "dossier": {"items": [], "counts": {}}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(pathlib.Path(tmp))
            room = coord_panel._agent_scene(
                self._snap(), project, seats=seats)
        for marker in (
                'data-hrm-floor="1"', 'data-hrm-hud', 'data-hrm-program',
                'data-hrm-rails', 'TRILHOS · OPERÁRIOS', 'PROGRAMA',
                'data-hrm-grid', 'hrm-worker-tile',
                'data-hrm-worker="worker-1"', 'data-hrm-coordination',
                'data-drawer-open="ops"', 'aria-controls="zone-ops"',
                'id="zone-ops"', 'data-zone-drawer="ops"'):
            self.assertIn(marker, room, marker)
        # palco isométrico restaurado dentro da moldura HRM (E4)
        self.assertIn('class="room-svg station-svg hrm-room-svg"', room)
        self.assertIn('hrm-stage', room)
        self.assertIn('data-hrm-palco', room)
        # frame-band removido da home (métricas vão para Operação > Resumo)
        self.assertNotIn('data-palco-frame', room)
        self.assertIn('polygon points="380,30', room)
        rails = room[room.index('data-hrm-rails'):room.index('id="zone-seat"')]
        self.assertIn('data-mobile-room-toggle', rails)
        self.assertIn('class="seat-mobile-list"', rails)
        self.assertIn('data-mobile-seat="worker-1"', rails)
        # home limpa: sem footer/periféricos/usage no HUD; Operação é o único ponto
        self.assertNotIn('data-hrm-peripherals', room)
        self.assertNotIn('data-hrm-footer', room)
        hud = room[room.index('data-hrm-hud'):room.index('data-hrm-rails')]
        self.assertNotIn('id="usage-region"', hud)
        self.assertIn('data-attention-strip', hud)
        # auxiliares saíram do fluxo principal e vivem no drawer Operação
        body = coord_panel._project_body_content(self._snap(), project, seats=seats)
        self.assertTrue(body.startswith('<div id="scene-region"'))
        for region in ('tasks-board', 'attention', 'budget', 'queue', 'prs', 'usage'):
            self.assertGreater(body.find(f'data-region="{region}"'),
                               body.find('id="zone-ops"'), region)
        self.assertIn('data-lazy-fragment="ops"', body)
        ops_body = coord_panel._ops_drawer_body_html(self._snap(), project)
        for region in ('missions', 'results'):
            self.assertIn(f'data-region="{region}"', ops_body, region)
        self.assertNotIn('project-lower', body)
        self.assertIn('id="model-dialog"', body)

    def test_e1b_css_100dvh_overflow_hidden_and_drawers(self):
        css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
        for marker in (
                'body[data-page="project"]{height:100dvh',
                'body[data-page="project"] #main{flex:1 1 auto;min-height:0;overflow:hidden',
                'body[data-page="project"] #scene-region{flex:1 1 auto;min-height:0',
                '.project-room[data-office-first="1"].hrm-floor{display:grid;height:100%',
                'overflow:hidden',
                '"hud" "rails" "program"',
                '.hrm-floor-grid{flex:1 1 auto;min-height:0;min-width:0;display:grid',
                'background-image:',
                '.hrm-worker-tile', '.hrm-program',
                '.hrm-program-bar', 'grid-area:rails',
                '.zone-drawer.room-zone.lighting-on,.zone-drawer.room-zone.lighting-dim,.zone-drawer.room-zone.lighting-warn,',
                '.zone-drawer .zone-head{position:sticky',
                '@media(max-width:1199px) and (min-width:720px)',
                '@media(max-width:720px)',
                'height:auto;max-height:none;overflow:visible',
                'max-height:85vh', 'width:100vw'):
            self.assertIn(marker, css, marker)
        # harness CDP externo verifica scrollHeight <= clientHeight no main em
        # 1920x1080, 1024x640 e 900x600; aqui garantimos o contrato de layout.
        self.assertIn('prefers-reduced-motion', css)
        self.assertIn('prefers-contrast:more', css)
        js = coord_panel.PAGE_JS
        for marker in ('openZoneDrawerByName', 'openSeatDrawer',
                       'data-mobile-room-toggle', 'setSidebarOpen'):
            self.assertIn(marker, js, marker)




class OfficeCorteE2Test(unittest.TestCase):
    """E2: arte gamificada sobre a grade com dados reais e mobile zero-scroll."""

    def _project(self, root):
        repo = root / "repo"
        repo.mkdir(exist_ok=True)
        state = root / "state"
        (state / "build-locks").mkdir(parents=True, exist_ok=True)
        return {
            "id": "bt", "name": "BT", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(state),
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def _snap(self, **extra):
        snap = {
            "paused": False, "usage": {}, "model_limits": {},
            "pending_queue": [], "pending_proposals": [],
            "escalations": [], "results": [], "pending_decisions": [],
            "missions": [],
            "auto_config": {"workers": 2, "max_missions_per_day": 10,
                            "max_tokens_per_day": 5000,
                            "max_paid_cost_per_day": 0.5},
            "coordinator_config": {},
        }
        snap.update(extra)
        return snap

    def _seat(self, seat_id, role, label, state="idle", mission=""):
        return {
            "id": seat_id, "label": label, "state": state,
            "mission_id": mission, "role": role, "role_label": label,
            "text": "Executando" if state == "working" else "Ocioso",
            "model": "opencode/x", "timeline": [],
            "dossier": {"items": [], "counts": {}},
        }

    def test_role_dolls_gears_and_command_tiles_reais(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(pathlib.Path(tmp))
            seats = [
                self._seat("worker-1", "diagnostico", "Diagnóstico",
                           "working", "MISS-RUN"),
                self._seat("worker-2", "revisao", "Revisão"),
                self._seat("worker-3", "correcao", "Correção"),
            ]
            snap = self._snap(
                missions=[
                    {"mission_id": "MISS-RUN", "state": "RUNNING",
                     "role": "diagnostico", "role_label": "Diagnóstico"},
                    {"mission_id": "MISS-PATCH", "state": "RUNNING",
                     "role": "implementacao",
                     "role_label": "Implementação"},
                ],
                pending_queue=[{
                    "file": "q.json",
                    "data": {"mission_id": "MISS-REV-Q",
                             "coordinator": {"stage": "revisao"}},
                }],
                open_prs=[{"number": 1}],
                pending_proposals=[{"file": "p.json"}])
            room = coord_panel._agent_scene(snap, project, seats=seats)
            for role in ("diagnostico", "revisao", "correcao"):
                self.assertIn(f'data-role="{role}"', room)
                self.assertIn(f'data-mobile-role-key="{role}"', room)
                self.assertIn(
                    f'data-doll-role-gear aria-hidden="true">'
                    f'{coord_panel._ROLE_GEARS[role]}', room)
            for command in ("READ", "COMPILE", "REVIEW", "PATCH", "PUBLISH"):
                self.assertIn(f'data-command="{command}"', room)
            self.assertIn('data-command-count="1"', room)
            self.assertIn('slot 1/1 · livre', room)
            self.assertIn('data-command-open-prs="1"', room)
            self.assertIn('data-command-proposals="1"', room)
            self.assertNotIn("pontos fict", room.lower())
            self.assertNotIn("data-xp", room.lower())
            self.assertNotIn("pontos", room.lower())
            self.assertNotIn("medalha", room.lower())
            css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
            for role in ("diagnostico", "implementacao", "revisao",
                         "correcao", "publicacao", "coordenacao",
                         "execucao", "sem_missao"):
                self.assertIn(f'[data-role="{role}"]', css)
            for marker in ('.hrm-command-tile', '.cmd-code', '.doll-gear',
                           '--hrm-role-col'):
                self.assertIn(marker, css, marker)

    def test_build_slot_runtime_usa_flock_real_sem_escrita(self):
        import fcntl
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            lock = root / "state" / "build-locks" / "build-slot-1.lock"
            lock.write_bytes(b"")
            snap = self._snap(auto_config={"max_parallel_builds": 1})
            free = coord_panel._build_slot_runtime(project, snap)
            self.assertEqual((free["used"], free["max"], free["state"]),
                             (0, 1, "livre"))
            fd = os.open(str(lock), os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                busy = coord_panel._build_slot_runtime(project, snap)
                self.assertEqual((busy["used"], busy["max"], busy["state"]),
                                 (1, 1, "ocupado"))
                room = coord_panel._agent_scene(snap, project, seats=[])
                self.assertIn('data-command="COMPILE"', room)
                self.assertIn('data-command-state="busy"', room)
                self.assertIn('slot 1/1 · ocupado', room)
                self.assertIn('data-command-slot-used="1"', room)
                self.assertIn('data-command-slot-max="1"', room)
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
            free_again = coord_panel._build_slot_runtime(project, snap)
            self.assertEqual(free_again["state"], "livre")

    def test_rail_flow_energy_cooldown_derivados_de_estado_real(self):
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        future = (now + datetime.timedelta(seconds=1800)).isoformat()
        past = (now - datetime.timedelta(seconds=60)).isoformat()
        snap = self._snap(
            usage={"missions": 8, "tokens": 1000, "paid_cost": 0.0},
            model_limits={
                "opencode/em-recarga": {
                    "cooldown_seconds": 3600.0, "cooldown_until": future,
                    "limited_at": now.isoformat()},
                "opencode/ja-passou": {
                    "cooldown_seconds": 3600.0, "cooldown_until": past},
            })
        energy = coord_panel._hrm_energy_summary(snap, {})
        self.assertEqual(energy["used_percent"], 80.0)
        self.assertEqual(energy["percent"], 20.0)
        self.assertEqual(energy["level"], "warn")
        self.assertIn("20% restante", energy["label"])
        cooldown = coord_panel._hrm_cooldown_summary(snap)
        self.assertEqual(cooldown["count"], 1)
        self.assertEqual(cooldown["next_ref"], "opencode/em-recarga")
        self.assertGreater(cooldown["percent"], 40.0)
        self.assertLess(cooldown["percent"], 60.0)
        self.assertIn("1 em recarga", cooldown["label"])
        meters = coord_panel._hrm_meters_html(energy, cooldown)
        self.assertIn('data-energy-percent="20.0"', meters)
        self.assertIn('data-energy-used-percent="80.0"', meters)
        self.assertIn('data-energy-level="warn"', meters)
        self.assertIn('data-cooldown-count="1"', meters)
        self.assertIn('data-cooldown-percent="', meters)
        self.assertIn('role="progressbar"', meters)
        empty = coord_panel._hrm_cooldown_summary({"model_limits": {}})
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["label"], "sem cooldown")
        no_limits = coord_panel._hrm_energy_summary(
            {"usage": {}}, {"auto_config": {}})
        self.assertEqual(no_limits["percent"], 0.0)
        self.assertEqual(no_limits["label"], "sem limite")

        # trilhos animados só com fluxo real (assento trabalhando)
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(pathlib.Path(tmp))
            active = coord_panel._agent_scene(
                snap, project, seats=[
                    self._seat("worker-1", "diagnostico", "Diagnóstico",
                               "working", "MISS-RUN")])
            self.assertIn('data-rail-active="true"', active)
            self.assertIn('data-rail-pulses="1"', active)
            self.assertIn('class="hrm-rail-flow"', active)
            self.assertIn('class="hrm-rail-pulse"', active)
            idle = coord_panel._agent_scene(
                snap, project, seats=[
                    self._seat("worker-1", "diagnostico", "Diagnóstico")])
            self.assertIn('data-rail-active="false"', idle)
            self.assertIn('data-rail-pulses="0"', idle)
        css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
        for marker in ('@keyframes hrm-rail-flow', '.hrm-rail-pulse',
                       '.hrm-rail-flow[data-rail-active="true"] .hrm-rail-pulse',
                       '.hrm-meter-track', '.hrm-energy.level-warn'):
            self.assertIn(marker, css, marker)
        js = coord_panel.PAGE_JS
        for marker in ('DOLL_ROLE_GEARS', 'data-hrm-rail-flow', 'railActive',
                       'data-doll-role-gear'):
            self.assertIn(marker, js, marker)

    def test_mobile_zero_scroll_compressao_dois_assentos_e_drawer(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(pathlib.Path(tmp))
            seats = [
                self._seat("worker-1", "diagnostico", "Diagnóstico",
                           "working", "MISS-RUN"),
                self._seat("worker-2", "revisao", "Revisão"),
                self._seat("worker-3", "correcao", "Correção"),
            ]
            room = coord_panel._agent_scene(self._snap(), project, seats=seats)
            # home limpa: ações móveis explícitas (sem bloco Missão ativa)
            self.assertIn('data-mobile-actions', room)
            self.assertIn('data-mobile-room-toggle', room)
            self.assertIn('Ver sala', room)
            self.assertIn('data-drawer-open="ops"', room)
            ops = room.split('id="zone-ops"', 1)[1]
            self.assertIn('data-ops-seats', ops)
            for seat in ("worker-1", "worker-2", "worker-3"):
                self.assertIn(f'data-seat-open="{seat}"', ops)
        css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
        for marker in (
                'body[data-page="project"]{height:100dvh;max-height:100dvh;overflow:hidden',
                '.hrm-mobile-actions{display:flex',
                '.seat-mobile-list .seat-mobile-card:nth-child(n+3){display:none}',
                '.seat-mobile-actions .btn{min-height:2.75rem',
                '.hrm-floor-grid{display:none}',
                '.hrm-mobile-actions .mobile-room-toggle,.hrm-mobile-actions [data-drawer-open="ops"]{display:inline-flex'):
            self.assertIn(marker, css, marker)




class OfficeCorteE3Test(unittest.TestCase):
    """E3: motor numerado 01..07, IN/OUT reais e acabamento visual."""

    def _project(self, root):
        repo = root / "repo"
        repo.mkdir(exist_ok=True)
        state = root / "state"
        for name in ("dispatcher", "build-locks", "proposals", "queue",
                     "results"):
            (state / name).mkdir(parents=True, exist_ok=True)
        return {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(state),
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def _snap(self, **extra):
        snap = {
            "paused": False, "usage": {}, "model_limits": {},
            "pending_queue": [], "pending_proposals": [],
            "escalations": [], "results": [], "pending_decisions": [],
            "proposals": [], "queue": [], "missions": [],
            "open_prs": [],
            "auto_config": {"workers": 2, "max_missions_per_day": 10,
                            "max_tokens_per_day": 5000,
                            "max_paid_cost_per_day": 0.5},
            "coordinator_config": {},
        }
        snap.update(extra)
        return snap

    def test_program_pointer_steps_and_io_from_real_state(self):
        import datetime
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            state = pathlib.Path(project["state_dir"])
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {
                    "MISS-REV-001": {
                        "state": "RUNNING", "agent": "A",
                        "task_type": "revisao-produto",
                        "coordinator": {"stage": "revisao",
                                        "item_id": "BL-1"},
                    },
                },
                "evaluations": [], "model_limits": {},
            }), encoding="utf-8")
            (state / "dispatcher" / "coordinator.json").write_text(
                json.dumps({"auto_enqueue": False}), encoding="utf-8")
            for name in ("p1.json", "p2.json"):
                (state / "proposals" / name).write_text("{}", encoding="utf-8")
            for name in ("q1.json", "q2.json", "q3.json"):
                (state / "queue" / name).write_text("{}", encoding="utf-8")
            now = datetime.datetime.now().timestamp()
            old = now - 86400 * 3
            for name, mtime in (("today-1.md", now), ("today-2.md", now),
                                ("old.md", old)):
                path = state / "results" / name
                path.write_text("RESULTADO\n", encoding="utf-8")
                os.utime(path, (mtime, mtime))
            snap = self._snap(
                open_prs=[{"number": 1}, {"number": 2}])
            room = coord_panel._agent_scene(snap, project, seats=[])
            self.assertIn('data-hrm-program-machine', room)
            self.assertIn('data-program-stage="revisao"', room)
            self.assertIn('data-program-current="revisao"', room)
            self.assertIn('data-program-current-step="03"', room)
            self.assertIn('data-program-pointer="03"', room)
            self.assertIn('data-program-waiting="false"', room)
            self.assertIn('data-program-key="revisao"', room)
            self.assertIn('class="hrm-program-step is-current"', room)
            self.assertIn('aria-current="step"', room)
            self.assertIn('data-program-pointer-measure', room)
            self.assertIn('title="03 REV — Revisão"', room)
            for token in ("01", "DIAG", "02", "IMPL", "03", "REV",
                          "04", "CORR", "05", "PR", "06", "CI",
                          "07", "MERGE"):
                self.assertIn(f'data-program-label="{token}"', room) \
                    if token in ("DIAG", "IMPL", "REV", "CORR", "PR",
                                 "CI", "MERGE") else None
            for step in ("01", "02", "03", "04", "05", "06", "07"):
                self.assertIn(f'data-program-step="{step}"', room)
            self.assertIn('data-hrm-in', room)
            self.assertIn('data-in-proposals="2"', room)
            self.assertIn('data-in-queue="3"', room)
            self.assertIn('data-drawer-open="decisions"', room)
            self.assertIn('data-hrm-out', room)
            self.assertIn('data-out-results="2"', room)
            self.assertIn('data-out-prs="2"', room)
            self.assertIn('data-drawer-open="archive"', room)

            # sem missão ativa: aguardando discreto, nunca inventa etapa
            (state / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {}, "evaluations": [], "model_limits": {},
            }), encoding="utf-8")
            waiting = coord_panel._agent_scene(snap, project, seats=[])
            self.assertIn('data-program-waiting="true"', waiting)
            self.assertIn('data-program-stage=""', waiting)
            self.assertIn('data-program-current=""', waiting)
            self.assertIn('data-program-current-step=""', waiting)
            self.assertIn('data-program-pointer="waiting"', waiting)
            self.assertNotIn('class="hrm-program-step is-current"', waiting)
            self.assertNotIn('data-program-pointer-measure', waiting)
            self.assertIn('data-program-waiting>aguardando</span>', waiting)
            self.assertIn('data-program-step="07"', waiting)

    def test_command_tiles_meters_footer_breadcrumb_and_css_polish(self):
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        future = (now + datetime.timedelta(seconds=1800)).isoformat()
        snap = self._snap(
            usage={"missions": 8, "tokens": 1000, "paid_cost": 0.0},
            model_limits={"opencode/x": {
                "cooldown_seconds": 3600.0,
                "cooldown_until": future}})
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self._project(root)
            seats = [{
                "id": "worker-1", "label": "Assento 1",
                "state": "idle", "mission_id": "",
                "role": "diagnostico", "role_label": "Diagnóstico",
                "text": "Ocioso", "model": "opencode/x", "timeline": [],
                "dossier": {"items": [], "counts": {}},
            }]
            room = coord_panel._agent_scene(snap, project, seats=seats)
            for command in ("READ", "COMPILE", "REVIEW", "PATCH", "PUBLISH"):
                self.assertIn(f'data-command="{command}"', room)
            self.assertIn('class="cmd-code"', room)
            self.assertIn('class="cmd-body"', room)
            self.assertIn('class="cmd-sep"', room)
            self.assertIn('aria-label="READ · 00 ativos · 0 na fila"', room)
            self.assertIn('aria-label="COMPILE · 1/1 slot · livre"', room)
            self.assertIn('title="slot 1/1 · livre"', room)
            self.assertNotIn("READ00", room)
            self.assertNotIn("COMPILE1/1slot", room)
            self.assertIn('class="cmd-detail"', room)
            # home limpa: sem periféricos/rodapé; comandos/meters no drawer Operação
            self.assertNotIn('data-periph-more', room)
            self.assertIn('data-coordination-label>ociosa</span>', room)
            self.assertIn('class="coord-sep"', room)
            self.assertNotIn('class="hrm-tile-caption"', room)
            self.assertIn('title="opencode/x"', room)

            meters = coord_panel._hrm_meters_html(
                coord_panel._hrm_energy_summary(snap, {}),
                coord_panel._hrm_cooldown_summary(snap))
            self.assertIn("Energia do dia", meters)
            self.assertIn("Recarga", meters)
            self.assertIn(" · ", meters)
            self.assertIn(", ", meters)
            self.assertLess(meters.index("hrm-meter-value"),
                            meters.index("hrm-meter-track"))
            self.assertIn('role="progressbar"', meters)

            header = coord_panel._project_header_html(
                project,
                {"repo": {"branch": "HEAD", "dirty": 0,
                          "last_commit": {"sha": "1c195f08"}}})
            self.assertIn('data-project-breadcrumb', header)
            self.assertIn("Central de operações", header)
            self.assertIn(" / ", header)
            self.assertIn("Better Talker", header)
            self.assertIn(">HEAD</span>", header)
            self.assertIn('data-head-sha="1c195f08"', header)
            self.assertIn("Better Talker — painel de aprovação", header)

            css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
            for marker in (
                    '--gap-xs:', '--gap-sm:', '--gap-md:', '--gap-lg:',
                    '--radius:', '--font-mono:',
                    '.page-header.project-header{', '.project-breadcrumb{',
                    '.hrm-io{', '.hrm-io-block{', '.hrm-in', '.hrm-out',
                    '.hrm-program-machine{', '.hrm-program-step.is-current{',
                    '.hrm-program-pointer{', '.hrm-program-waiting{',
                    '.hrm-program-step .step-arrow{',
                    '.hrm-command-tile{display:flex;flex-direction:row;',
                    'gap:var(--gap-md)', '.cmd-sep{',
                    '.hrm-peripherals{flex:1 1 auto;min-height:0;min-width:0;overflow:hidden!important;',
                    '.hrm-footer .room-tags{display:none!important}',
                    '.hrm-meter-sep,.hrm-meter-divider{',
                    '.hrm-footer{grid-area:footer;display:flex;align-items:center;flex-wrap:nowrap;',
                    '.hrm-rail-flow{top:calc(.45rem + 5.75rem)',
                    '@keyframes hrm-program-pulse',
                    '.hrm-program-pointer{animation:none!important',
                    '.hrm-command-tile{flex-direction:row;align-items:center;gap:.3rem;',
                    'gap:.3rem;'):
                self.assertIn(marker, css, marker)
            js = coord_panel.PAGE_JS
            for marker in ('function updateProgram', 'data-hrm-program-machine',
                           'data-program-step', 'data-program-waiting',
                           'function updatePeripheralOverflow',
                           'data-periph-more', 'state_short'):
                self.assertIn(marker, js, marker)




class OfficeCorteE4Test(unittest.TestCase):
    """E4/office-palco: palco isométrico como centro + moldura HRM + matriz estreita."""

    def _project(self, root):
        repo = root / "repo"
        repo.mkdir(exist_ok=True)
        state = root / "state"
        (state / "dispatcher").mkdir(parents=True, exist_ok=True)
        (state / "build-locks").mkdir(parents=True, exist_ok=True)
        return {
            "id": "bt", "name": "Better Talker", "monogram": "BT",
            "color": "#3b82f6", "repo_path": str(repo),
            "state_dir": str(state),
            "capabilities": {"automation": True, "actions": True,
                             "budget": True},
        }

    def _snap(self, **extra):
        snap = {
            "paused": False, "usage": {"missions": 2, "tokens": 1500},
            "model_limits": {}, "pending_queue": [], "pending_proposals": [],
            "escalations": [], "results": [], "pending_decisions": [],
            "proposals": [], "queue": [], "missions": [], "open_prs": [],
            "auto_config": {"workers": 3, "max_missions_per_day": 80,
                            "max_tokens_per_day": 5000000,
                            "max_paid_cost_per_day": 0.5},
            "coordinator_config": {},
        }
        snap.update(extra)
        return snap

    def test_palco_isometrico_com_bonecos_ricos_papel_prop_e_cooldown(self):
        import datetime
        future = (datetime.datetime.now(datetime.timezone.utc)
                  + datetime.timedelta(hours=2)).isoformat()
        seats = [
            {"id": "worker-1", "label": "Assento 1", "state": "working",
             "mission_id": "MISS-E4", "role": "implementacao",
             "role_label": "Implementação", "text": "Executando",
             "model": "opencode/em-recarga", "timeline": [],
             "dossier": {"items": [], "counts": {}}},
            {"id": "worker-2", "label": "Assento 2", "state": "idle",
             "role": "revisao", "role_label": "Revisão",
             "text": "Ocioso", "model": "opencode/x", "timeline": [],
             "dossier": {"items": [], "counts": {}}},
            {"id": "worker-3", "label": "Assento 3", "state": "idle",
             "role": "diagnostico", "role_label": "Diagnóstico",
             "text": "Ocioso", "model": "opencode/y", "timeline": [],
             "dossier": {"items": [], "counts": {}}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(pathlib.Path(tmp))
            room = coord_panel._agent_scene(
                self._snap(model_limits={"opencode/em-recarga": {
                    "cooldown_seconds": 7200.0,
                    "cooldown_until": future}}),
                project, seats=seats)
        self.assertIn('class="room-svg station-svg hrm-room-svg"', room)
        self.assertIn('viewBox="0 0 760 380"', room)
        self.assertIn('polygon points="380,30 720,190 380,350 40,190"', room)
        self.assertIn('polygon points="40,190 380,30 380,110 40,270"', room)
        self.assertIn('data-hrm-palco', room)
        self.assertIn('hrm-floor-grid station-floor hrm-stage', room)
        # frame-band removido da home (métricas vão para Operação > Resumo)
        self.assertNotIn('data-palco-frame', room)
        self.assertNotIn('data-palco-tags', room)
        self.assertIn('data-svg-desk="1"', room)
        self.assertIn('data-svg-desk="3"', room)
        self.assertIn('class="avatar worker-doll desk working hrm-doll"', room)
        self.assertIn('data-seat-x="22.00%"', room)
        self.assertIn('data-seat-x="78.00%"', room)
        self.assertIn('data-seat-y="88.00%"', room)
        self.assertIn('--seat-x:50.00%;--seat-y:88.00%', room)
        self.assertIn('hrm-worker-tile hrm-iso-seat', room)
        self.assertIn('data-seat-cooldown="2h 00m"', room)
        self.assertIn('class="hrm-tile-cooldown"', room)
        self.assertIn('data-doll="rich"', room)
        self.assertIn('data-doll-role-gear', room)
        self.assertIn('data-doll-prop', room)
        self.assertIn('data-role="implementacao"', room)
        self.assertIn('data-role="revisao"', room)
        self.assertIn('data-role="diagnostico"', room)
        self.assertIn('data-coordination-label>ociosa</span>', room)
        self.assertNotIn('class="hrm-tile-caption"', room)
        self.assertIn('data-hrm-rail-flow', room)
        self.assertIn('data-rail-active="true"', room)
        self.assertIn('data-delegation-arrows', room)
        self.assertIn('data-mobile-room-toggle', room)
        self.assertIn('Ver sala', room)
        self.assertIn('data-mobile-seat="worker-1"', room)
        # home limpa: sem Tasks TV no palco/programa principal
        self.assertNotIn('data-tasks-tv', room)

    def test_palco_css_matriz_estreita_toggle_e_acoes_compactas(self):
        css = coord_panel.PAGE_CSS + coord_panel.SHELL_CSS
        for marker in (
                '.hrm-floor-grid.hrm-stage{display:block;position:relative;width:min(100%,92vh);',
                'aspect-ratio:760/380', '.hrm-stage .hrm-room-svg{position:absolute;inset:0;',
                '.hrm-stage .hrm-palco-overlay{position:absolute;inset:0;',
                '.hrm-stage .hrm-coordination-tile{position:absolute;left:50%;top:20%;',
                'background:#111827f2', '.hrm-stage .hrm-iso-seat{position:absolute;left:var(--seat-x,50%);',
                '.hrm-stage .hrm-rail-flow{left:4%;right:4%;top:88%;height:4px;',
                '.hrm-stage .hrm-rail-flow[data-rail-active="true"]{opacity:.85}',
                '.hrm-stage .hrm-iso-seat .hrm-tile-cooldown',
                '.hrm-palco-frame-band{display:flex;align-items:center;justify-content:space-between;',
                '@media(min-height:900px)', '@media(max-width:1199px) and (min-width:720px)',
                '@media(min-width:720px) and (max-width:1199px) and (min-height:900px)',
                'grid-template-areas:"hud" "rails" "side" "footer"',
                '.hrm-rails.room-open .hrm-floor-grid.hrm-stage',
                'aspect-ratio:760/380;flex:0 0 auto;overflow:hidden',
                '.hrm-rails.room-open .seat-mobile-list{display:none}',
                '.seat-mobile-actions{display:grid!important;grid-template-columns:repeat(3,1fr);',
                'min-height:2.2rem!important', 'content:"⚙"', 'content:"▶"', 'content:"▤"',
                'prefers-reduced-motion:reduce', 'transform:none!important;scale:.62'):
            self.assertIn(marker, css, marker)
        js = coord_panel.PAGE_JS
        for marker in ("hrm-worker-tile hrm-iso-seat", "avatar worker-doll hrm-doll",
                       "y: '88.00%'", 'data-mobile-room-toggle',
                       'Recolher sala'):
            self.assertIn(marker, js, marker)
        self.assertIn('overflow-x:hidden', css)




class PanelReliabilityTest(unittest.TestCase):
    """PR A: _pr_state tri-estado fail-closed, cache TTL, building_api único."""

    def setUp(self):
        coord_panel._PR_STATE_CACHE.clear()
        self.addCleanup(coord_panel._PR_STATE_CACHE.clear)

    def _wait_refresh(self, key, timeout=2.0):
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            entry = coord_panel._PR_STATE_CACHE.get(key)
            if isinstance(entry, tuple) and len(entry) >= 3 and not entry[2]:
                return entry
            time.sleep(0.01)
        self.fail(f"cache de PR não atualizou: {coord_panel._PR_STATE_CACHE.get(key)}")

    def test_load_pr_state_tri_state_handles_gh_fail_timeout_invalid_json(self):
        from unittest import mock
        def run(stdout="", returncode=0, side_effect=None):
            if side_effect is not None:
                return mock.patch.object(coord_panel.subprocess, "run",
                                         side_effect=side_effect)
            completed = coord_panel.subprocess.CompletedProcess(
                ["gh"], returncode, stdout=stdout, stderr="")
            return mock.patch.object(coord_panel.subprocess, "run",
                                     return_value=completed)
        url = "https://example.invalid/pull/7"
        for raw, expected in (("OPEN", "open"), ("open", "open"),
                              ("CLOSED", "closed"), ("MERGED", "closed"),
                              ("closing", "closed"),
                              ("WEIRD", "unknown"), ("", "unknown")):
            with run(stdout=json.dumps({"state": raw})):
                self.assertEqual(
                    coord_panel._load_pr_state(url, "o/r"), expected, raw)
        with run(stdout="não-json"):
            self.assertEqual(coord_panel._load_pr_state(url, "o/r"), "unknown")
        with run(stdout="[]"):
            self.assertEqual(coord_panel._load_pr_state(url, "o/r"), "unknown")
        with run(stdout=json.dumps({"state": "OPEN"}), returncode=1):
            self.assertEqual(coord_panel._load_pr_state(url, "o/r"), "unknown")
        with run(side_effect=coord_panel.subprocess.TimeoutExpired("gh", 15)):
            self.assertEqual(coord_panel._load_pr_state(url, "o/r"), "unknown")
        with run(side_effect=FileNotFoundError("gh")):
            self.assertEqual(coord_panel._load_pr_state(url, "o/r"), "unknown")
        self.assertEqual(coord_panel._load_pr_state("sem-url", "o/r"), "unknown")
        self.assertEqual(coord_panel._load_pr_state(url, ""), "unknown")
        self.assertEqual(coord_panel._normalize_pr_state(None), "unknown")

    def test_pr_state_cache_validity_and_expired_fail_closed(self):
        import time
        from unittest import mock
        url = "https://example.invalid/pull/42"
        key = ("o/r", "42")
        with mock.patch.object(coord_panel, "_load_pr_state",
                               return_value="open") as loader:
            self.assertEqual(coord_panel._pr_state(url, "o/r"), "unknown")
            entry = self._wait_refresh(key)
            self.assertEqual(entry[1], "open")
            self.assertEqual(coord_panel._pr_state(url, "o/r"), "open")
            self.assertEqual(loader.call_count, 1)
            # cache expirado: devolve unknown (não reusa open stale) e atualiza
            coord_panel._PR_STATE_CACHE[key] = (
                time.time() - 1000, "open", False)
            loader.return_value = "closed"
            self.assertEqual(coord_panel._pr_state(url, "o/r"), "unknown")
            entry = self._wait_refresh(key)
            self.assertEqual(entry[1], "closed")
            self.assertEqual(coord_panel._pr_state(url, "o/r"), "closed")
            # gh falhando/unknown no refresh expirado: fica unknown (fail-closed)
            coord_panel._PR_STATE_CACHE[key] = (
                time.time() - 1000, "open", False)
            loader.return_value = "unknown"
            self.assertEqual(coord_panel._pr_state(url, "o/r"), "unknown")
            entry = self._wait_refresh(key)
            self.assertEqual(entry[1], "unknown")
            self.assertEqual(coord_panel._pr_state(url, "o/r"), "unknown")
        self.assertEqual(coord_panel._pr_state(url, ""), "unknown")
        self.assertEqual(coord_panel._pr_state("sem-url", "o/r"), "unknown")

    def test_pending_escalations_open_only_and_no_merge_ghost(self):
        from unittest import mock
        escalations = [
            {"file": "open.json", "data": {
                "pr_url": "https://example.invalid/pull/1",
                "reason": "CI verde; pronto para merge"}},
            {"file": "closed.json", "data": {
                "pr_url": "https://example.invalid/pull/2",
                "reason": "pronto para merge"}},
            {"file": "unknown.json", "data": {
                "pr_url": "https://example.invalid/pull/3",
                "reason": "pronto para merge"}},
            {"file": "ci-red.json", "data": {
                "pr_url": "https://example.invalid/pull/4",
                "reason": "CI vermelho"}},
            {"file": "open-legacy.json", "data": {
                "pr_url": "https://example.invalid/pull/5",
                "reason": "pronto para merge"}},
            {"file": "no-pr.json", "data": {
                "reason": "pronto_para_pr sem PR"}},
        ]
        by_url = {
            "https://example.invalid/pull/1": "open",
            "https://example.invalid/pull/2": "closed",
            "https://example.invalid/pull/3": "unknown",
            "https://example.invalid/pull/4": "open",
            "https://example.invalid/pull/5": "OPEN",
        }
        with mock.patch.object(coord_panel, "_pr_state",
                               side_effect=lambda url, slug="": by_url.get(url, "unknown")):
            pending = coord_panel._pending_escalations(escalations, "o/r")
        self.assertEqual([e["file"] for e in pending],
                         ["open.json", "open-legacy.json", "no-pr.json"])
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            for name in ("dispatcher", "queue", "proposals", "escalations",
                         "results"):
                (root / name).mkdir(parents=True)
            (root / "dispatcher" / "state.json").write_text(json.dumps(
                {"missions": {}, "evaluations": []}))
            (root / "escalations" / "ghost.json").write_text(json.dumps({
                "pr_url": "https://example.invalid/pull/9",
                "reason": "CI verde; pronto para merge",
            }))
            for state_value in ("unknown", "closed", None):
                with mock.patch.object(coord_panel, "_pr_state",
                                       return_value=state_value):
                    snap = coord_panel.snapshot(root, repo_slug="o/r")
                    decisions = coord_panel.pending_decisions(
                        root, repo_slug="o/r")
                self.assertEqual(snap["escalations"], [])
                self.assertFalse([d for d in decisions
                                  if d.get("kind") == "merge_pr"])
            with mock.patch.object(coord_panel, "_pr_state", return_value="open"):
                snap = coord_panel.snapshot(root, repo_slug="o/r")
                decisions = coord_panel.pending_decisions(
                    root, repo_slug="o/r")
            self.assertEqual(len(snap["escalations"]), 1)
            merges = [d for d in decisions if d.get("kind") == "merge_pr"]
            self.assertEqual(len(merges), 1)
            self.assertEqual(merges[0]["target"]["pr_url"],
                             "https://example.invalid/pull/9")

    def test_building_api_single_definition_and_dead_helpers_removed(self):
        source = pathlib.Path(coord_panel.__file__).read_text(encoding="utf-8")
        self.assertEqual(source.count("def building_api("), 1)
        self.assertTrue(coord_panel.building_api({"projects": []})["ok"])
        for name in ("_legacy_position", "_agent_status", "_question_block"):
            self.assertFalse(hasattr(coord_panel, name), name)


if __name__ == "__main__":
    unittest.main()
