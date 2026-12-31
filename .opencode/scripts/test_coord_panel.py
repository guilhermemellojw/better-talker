#!/usr/bin/env python3
"""Testes do painel somente leitura (Fase 5, corte 1)."""
import json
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
        self.assertIn("PRs abertos", page)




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
            "auto_config": {}, "coordinator_config": {},
            "escalations": [], "results": [],
            "missions": [
                {"mission_id": "M1", "state": "RUNNING", "agent": "A",
                 "attempt": 1, "model": "x", "block_reason": None},
                {"mission_id": "M2", "state": "MODEL_LIMITED",
                 "agent": "B", "attempt": 3, "model": "y",
                 "block_reason": "limite"},
            ],
        }
        page = coord_panel.render(snap)
        self.assertIn("desk working", page)
        self.assertIn("desk sleeping", page)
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
        self.assertIn('data-result-file="r.md"', page)
        self.assertIn('data-result-file="M1.md"', page)
        self.assertIn('id="result-panel"', page)
        self.assertIn('/api/result?file=', coord_panel.PAGE_JS)
        self.assertIn("Escalações pendentes", page)
        self.assertIn("Fazer merge", page)

    def test_agent_animation_state_matches_latest_activity(self):
        old_limited = {"mission_id": "MISS-OLD-LIM", "state": "MODEL_LIMITED",
                       "agent": "A", "attempt": 3, "model": "m"}
        completed = {"mission_id": "MISS-NEW-OK", "state": "COMPLETED",
                     "agent": "A", "attempt": 1, "model": "m"}
        # Ordenação do snapshot: mais recente primeiro. Um limit antigo não
        # pode deixar o agente "dormindo" depois de uma missão concluída.
        self.assertEqual(
            coord_panel._agent_status([completed, old_limited], "A")["state"],
            "idle")
        # Se o limit é o registro mais recente do agente, ele aparece limitado.
        self.assertEqual(
            coord_panel._agent_status([old_limited, completed], "A")["state"],
            "limited")
        # Uma missão ativa sempre vence registro histórico.
        running = {"mission_id": "MISS-RUN", "state": "RUNNING",
                   "agent": "A", "attempt": 1, "model": "m"}
        status = coord_panel._agent_status(
            [old_limited, completed, running], "A")
        self.assertEqual(status["state"], "working")
        self.assertIn("Executando MISS-RUN", status["text"])
        page = coord_panel.render({
            "paused": False, "usage": {}, "pending_queue": [],
            "pending_proposals": [], "auto_config": {},
            "coordinator_config": {}, "escalations": [],
            "open_prs": [], "results": [],
            "missions": [completed, old_limited],
        })
        self.assertIn('data-agent="A"', page)
        self.assertIn("avatar idle", page)
        self.assertIn("Ocioso", page)

    def test_scene_state_endpoint_uses_current_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "dispatcher").mkdir()
            (root / "dispatcher" / "state.json").write_text(json.dumps({
                "missions": {
                    "MISS-OLD-LIM": {
                        "state": "MODEL_LIMITED", "agent": "A",
                        "dispatched_at": "2026-12-29T10:00:00+00:00",
                    },
                    "MISS-NEW-OK": {
                        "state": "COMPLETED", "agent": "A",
                        "finished_at": "2026-12-30T10:00:00+00:00",
                    },
                    "MISS-RUN-B": {
                        "state": "RUNNING", "agent": "B",
                        "dispatched_at": "2026-12-30T10:05:00+00:00",
                    },
                },
            }))
            scene = coord_panel._scene_state(root)
            self.assertEqual(scene["agents"]["A"]["state"], "idle")
            self.assertEqual(scene["agents"]["B"]["state"], "working")
            self.assertIn("/api/agents", coord_panel.PAGE_JS)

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
                self.assertIn("Central de operações", page)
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
            self.assertIn("Better Talker — painel de aprovação", bt_page)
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
                         "model_ref": "opencode/outro-free"},
            }],
            "pending_proposals": [{
                "file": "p.json",
                "data": {"action": "propose",
                         "mission": {"mission_id": "MISS-P-001",
                                     "agent": "B"}},
            }],
            "auto_config": {"default_model_ref": "opencode/hy4-flash-free"},
            "coordinator_config": {}, "escalations": [],
            "open_prs": [], "results": [],
            "missions": [{
                "mission_id": "MISS-RUN-B", "state": "RUNNING",
                "agent": "B", "attempt": 1,
                "model": "opencode/hy4-flash-free",
            }],
        }
        scene = coord_panel._agent_scene(snap)
        self.assertIn('data-model-action="agent"', scene)
        self.assertIn('aria-label="Modelo do agente A"', scene)
        self.assertIn('aria-label="Modelo do agente B"', scene)
        self.assertNotIn(" disabled", scene)
        self.assertIn('data-agent="A"', scene)
        self.assertIn('data-mission="MISS-RUN-B"', scene)
        dialog = coord_panel._model_dialog_html(snap)
        self.assertIn('id="model-dialog"', dialog)
        self.assertIn('action="/set-default-model"', dialog)
        self.assertIn('data-default-picker', dialog)
        self.assertIn('data-current="opencode/hy4-flash-free"', dialog)
        self.assertIn('data-model-agent="A"', dialog)
        self.assertIn('data-model-agent="B"', dialog)
        self.assertIn('action="/set-mission-model"', dialog)
        self.assertIn('MISS-Q-001', dialog)
        self.assertIn('MISS-P-001', dialog)
        self.assertIn('MISS-RUN-B', dialog)
        self.assertIn('Missão em voo não é alterada', dialog)
        self.assertIn('data-model-open-live', dialog)
        self.assertIn('/set-default-model', coord_panel.PAGE_JS)
        self.assertIn('openModelDialog', coord_panel.PAGE_JS)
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
        block = coord_panel._question_block(snap)
        self.assertIn("Perguntas dos agentes", block)
        self.assertIn('action="/reply-question"', block)
        self.assertIn('action="/interrupt-question"', block)
        self.assertIn('value="opt_a"', block)
        self.assertIn('name="q0__custom"', block)
        self.assertIn("Responder", block)
        self.assertIn("Interromper e escalar", block)
        attention = coord_panel._attention_html(snap)
        self.assertIn("Perguntas dos agentes", attention)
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
        for path in ("/", "/projetos", "/projetos/bt", "/projetos/ha",
                     "/agentes", "/atencao", "/historico"):
            status, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertIn("Central de operações", body, path)
        status, body = self.get("/projetos/bt")
        self.assertIn("Better Talker — painel de aprovação", body)
        self.assertIn('name="project" value="bt"', body)
        status, body = self.get("/projetos/ha")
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
        self.assertIn("bt-panel-shell-", body)
        self.assertIn("/offline", body)
        self.assertIn("url.pathname.startsWith('/api/')", body)
        status, body = self.get("/manifest.webmanifest")
        manifest = json.loads(body)
        self.assertEqual(len(manifest["shortcuts"]), 4)
        self.assertIn("maskable", manifest["icons"][0]["purpose"])
        status, body = self.get("/")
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


if __name__ == "__main__":
    unittest.main()
