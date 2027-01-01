#!/usr/bin/env python3
"""Testes da casca v2 (fatia F0): render read-only, assets, CSP, rotas e inventário."""
import hashlib
import json
import os
import pathlib
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

SCRIPTS = pathlib.Path(__file__).parent
sys.path.insert(0, str(SCRIPTS))
import coord_panel  # noqa: E402
import coord_panel_v2  # noqa: E402


def _ctx(**overrides):
    ctx = {
        "registry": {
            "default_project": "bt",
            "projects": [
                {"id": "bt", "name": "Better Talker", "monogram": "BT",
                 "capabilities": {"automation": True, "actions": True,
                                  "budget": True}},
                {"id": "ha", "name": "HealthAgentForms", "monogram": "HA",
                 "capabilities": {"automation": False, "actions": False,
                                  "budget": False},
                 "unavailable_reason": "automação não configurada"},
            ],
        },
        "project": {"id": "bt", "name": "Better Talker", "monogram": "BT"},
        "snapshot": {"paused": False},
        "scene": {
            "paused": False,
            "lighting": "bright",
            "seats": [
                {"id": "worker-1", "state": "working",
                 "role_label": "Implementação",
                 "text": "Executando MISS-1 · agente A",
                 "model": "openrouter/exemplo:free"},
                {"id": "worker-2", "state": "idle",
                 "role_label": "Sem missão", "text": "Ocioso",
                 "model": None},
            ],
        },
        "config": {
            "daily_usage": {
                "percent": 12.5, "level": "normal",
                "usage": {"missions": 2, "tokens": 1500, "paid_cost": 0.1},
                "limits": {"missions": 80, "tokens": 5000000,
                           "paid_cost": 0.5},
            },
        },
        "attention_count": 2,
        "info_count": 1,
        "generated_at": "2027-01-01T12:00:00+00:00",
    }
    ctx.update(overrides)
    return ctx


class V2RenderTest(unittest.TestCase):
    def test_shell_has_external_assets_and_no_inline_css_js(self):
        page = coord_panel_v2.render_central(_ctx())
        version = coord_panel_v2.asset_version()
        self.assertIn("<!doctype html>", page)
        self.assertIn('lang="pt-BR"', page)
        self.assertIn(f'/static/v2/v2.css?v={version}', page)
        self.assertIn(f'/static/v2/v2.js?v={version}', page)
        self.assertIn(f'data-v2-version="{version}"', page)
        self.assertIn('href="/manifest.webmanifest"', page)
        self.assertIn('href="/icon.svg"', page)
        # sem <style>, sem style=, sem handler inline, sem script inline
        self.assertNotRegex(page.lower(), r"<style\b")
        self.assertNotRegex(page.lower(), r"\sstyle\s*=")
        self.assertNotRegex(page.lower(), r"\son[a-z]+\s*=")
        self.assertNotIn("javascript:", page.lower())
        scripts = re.findall(r"<script([^>]*)>(.*?)</script>", page,
                             flags=re.S | re.I)
        self.assertEqual(len(scripts), 1)
        attrs, inline_body = scripts[0]
        self.assertIn('src="/static/v2/v2.js?v=', attrs)
        self.assertEqual(inline_body.strip(), "")
        links = re.findall(r"<link[^>]*>", page)
        self.assertTrue(any('rel="stylesheet"' in tag
                            and "/static/v2/v2.css?v=" in tag
                            for tag in links))

    def test_badge_uses_attention_only_never_info(self):
        page = coord_panel_v2.render_central(
            _ctx(attention_count=3, info_count=5))
        self.assertIn('data-v2-attention-count="3"', page)
        self.assertIn('data-v2-info-count="5"', page)
        self.assertRegex(page, r'class="v2-badge-num">3</strong>')
        self.assertIn("Avisos informativos: 5", page)
        self.assertIn("não contam como atenção", page)
        self.assertNotIn('class="v2-badge-num">8', page)
        self.assertIn("has-attention", page)
        calm = coord_panel_v2.render_central(
            _ctx(attention_count=0, info_count=4))
        self.assertRegex(calm, r'class="v2-badge-num">0</strong>')
        self.assertIn("nenhum chamado precisa de atenção", calm)
        self.assertIn("is-calm", calm)
        self.assertIn("Avisos informativos: 4", calm)

    def test_paused_and_active_state(self):
        paused = coord_panel_v2.render_central(
            _ctx(scene={"paused": True, "lighting": "off", "seats": []}))
        self.assertIn('data-v2-paused="true"', paused)
        self.assertIn("PAUSADA", paused)
        self.assertIn("state-true", paused)
        active = coord_panel_v2.render_central(_ctx())
        self.assertIn('data-v2-paused="false"', active)
        self.assertIn("ATIVA", active)
        self.assertNotIn("PAUSADA", active)

    def test_usage_from_config_status(self):
        page = coord_panel_v2.render_central(_ctx())
        self.assertIn('data-v2-usage-level="normal"', page)
        self.assertIn('data-v2-usage-percent="12.5"', page)
        self.assertIn("2/80", page)
        self.assertIn("1,5 mil/5 mi", page)
        self.assertIn("US$ 0,10/US$ 0,50", page)
        self.assertIn("<progress", page)
        warn = coord_panel_v2.render_central(_ctx(config={"daily_usage": {
            "percent": 85.0, "level": "warn",
            "usage": {"missions": 70, "tokens": 0, "paid_cost": 0},
            "limits": {"missions": 80, "tokens": 1000, "paid_cost": 1},
        }}))
        self.assertIn('data-v2-usage-level="warn"', warn)
        self.assertIn("level-warn", warn)
        unavailable = coord_panel_v2.render_central(_ctx(config=None))
        self.assertIn('data-v2-usage-level="unavailable"', unavailable)
        self.assertIn("indisponível", unavailable)

    def test_escapes_project_and_seat_text(self):
        evil = '<img src=x onerror=alert(1)>'
        page = coord_panel_v2.render_central(_ctx(
            project={"id": "bt", "name": evil, "monogram": "BT"},
            registry={"default_project": "bt", "projects": [
                {"id": "bt", "name": evil, "monogram": "BT"}]},
            scene={"paused": False, "lighting": "bright", "seats": [
                {"id": "worker-1", "state": "working",
                 "role_label": "<b>papel</b>", "text": evil,
                 "model": "<i>m</i>"}]},
        ))
        self.assertNotIn("<img src=x", page)
        self.assertNotIn("<b>papel</b>", page)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)
        self.assertIn("&lt;b&gt;papel&lt;/b&gt;", page)
        self.assertIn("&lt;i&gt;m&lt;/i&gt;", page)

    def test_no_project_state_and_ha_unconfigured(self):
        empty = coord_panel_v2.render_central(_ctx(project=None,
                                                   snapshot=None, scene={},
                                                   config=None))
        self.assertIn("Escolha uma base", empty)
        self.assertIn("data-v2-no-project", empty)
        self.assertIn("SEM BASE", empty)
        self.assertIn("indisponível", empty)
        ha = coord_panel_v2.render_central(_ctx(
            project={"id": "ha", "name": "HealthAgentForms",
                     "monogram": "HA"},
            snapshot=None, config=None,
            scene={"paused": False, "lighting": "off", "seats": []}))
        self.assertIn("Projeto sem automação configurada", ha)
        self.assertIn('data-project="ha"', ha)
        self.assertIn("data-v2-seats-empty", ha)

    def test_scene_placeholder_and_seat_states_not_color_only(self):
        page = coord_panel_v2.render_central(_ctx(scene={
            "paused": False, "lighting": "bright",
            "seats": [
                {"id": "worker-1", "state": "working",
                 "role_label": "Implementação", "text": "Executando M1",
                 "model": "m"},
                {"id": "worker-2", "state": "dirty", "role_label": "Revisão",
                 "text": "Worktree suja", "model": None},
                {"id": "worker-3", "state": "limited",
                 "role_label": "Sem missão", "text": "Limite do modelo",
                 "model": "m"},
                {"id": "worker-4", "state": "idle",
                 "role_label": "Sem missão", "text": "Ocioso",
                 "model": None},
            ]}))
        self.assertIn('data-v2-region="scene"', page)
        self.assertIn('data-v2-placeholder="scene"', page)
        self.assertIn('data-v2-seat-count="4"', page)
        for state, icon, label in (("working", "⌨", "Trabalhando"),
                                   ("dirty", "⚠", "Worktree suja"),
                                   ("limited", "Zzz", "Limite do modelo"),
                                   ("idle", "☕", "Ocioso")):
            self.assertIn(f'data-seat-state="{state}"', page, state)
            self.assertIn(icon, page, state)
            self.assertIn(label, page, state)
        self.assertIn("worker-1", page)
        self.assertIn("Implementação", page)

    def test_nav_has_disabled_future_routes_and_active_central(self):
        page = coord_panel_v2.render_central(_ctx())
        self.assertIn('href="/central?project=bt"', page)
        self.assertIn('aria-current="page"', page)
        for route in ("/missoes", "/chamados", "/arquivo", "/inteligencia"):
            self.assertIn(f'data-v2-route-pending="{route}"', page)
        self.assertIn('aria-disabled="true"', page)
        # F0 não cria links quebrados para rotas futuras
        self.assertNotIn('href="/chamados"', page)
        self.assertNotIn('href="/missoes"', page)
        self.assertNotIn('href="/arquivo"', page)
        self.assertNotIn('href="/inteligencia"', page)

    def test_form_has_only_get_with_project_field(self):
        page = coord_panel_v2.render_central(_ctx())
        self.assertIn('method="get" action="/central"', page)
        self.assertIn('name="project"', page)
        self.assertNotIn('method="post"', page.lower())
        self.assertNotIn("fetch(", page)


class V2AssetsAndCspTest(unittest.TestCase):
    def test_asset_version_is_hash_and_files_exist(self):
        version = coord_panel_v2.asset_version()
        self.assertRegex(version, r"^[0-9a-f]{12}$")
        css_path = coord_panel_v2.ASSET_DIR / "v2.css"
        js_path = coord_panel_v2.ASSET_DIR / "v2.js"
        self.assertTrue(css_path.is_file())
        self.assertTrue(js_path.is_file())
        expected = hashlib.sha256(
            css_path.read_bytes() + js_path.read_bytes()).hexdigest()[:12]
        self.assertEqual(version, expected)

    def test_asset_response_whitelist(self):
        css = coord_panel_v2.asset_response("v2.css")
        self.assertIsNotNone(css)
        body, content_type = css
        self.assertEqual(content_type, "text/css; charset=utf-8")
        self.assertEqual(body,
                         (coord_panel_v2.ASSET_DIR / "v2.css").read_bytes())
        js = coord_panel_v2.asset_response("v2.js")
        self.assertEqual(js[1], "text/javascript; charset=utf-8")
        self.assertEqual(js[0],
                         (coord_panel_v2.ASSET_DIR / "v2.js").read_bytes())
        for bad in ("", "v2.css/../coord_panel.py", "../coord_panel.py",
                    "coord_panel.py", "v2.css.map", None):
            self.assertIsNone(coord_panel_v2.asset_response(bad), bad)

    def test_css_and_js_meet_f0_contract(self):
        css = (coord_panel_v2.ASSET_DIR / "v2.css").read_text()
        js = (coord_panel_v2.ASSET_DIR / "v2.js").read_text()
        self.assertIn(":focus-visible", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("min-height:44px", css.replace(" ", ""))
        self.assertIn("prefers-contrast: more", css)
        self.assertNotRegex(css.lower(), r"(^|[;{]\s*)opacity\s*:")
        self.assertIn("REFRESH_MS = 8000", js)
        self.assertIn("LIVE_MS = 1000", js)
        self.assertNotIn("fetch(", js)
        self.assertNotIn("XMLHttpRequest", js)
        self.assertNotIn("method: 'POST'", js)
        self.assertNotIn("method: \"POST\"", js)

    def test_csp_and_security_headers(self):
        csp = coord_panel_v2.CSP_POLICY
        for directive in ("default-src 'self'", "script-src 'self'",
                          "style-src 'self'", "frame-ancestors 'none'",
                          "base-uri 'none'", "form-action 'self'",
                          "object-src 'none'", "connect-src 'self'"):
            self.assertIn(directive, csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertNotIn("http:", csp)
        headers = coord_panel_v2.SECURITY_HEADERS
        self.assertEqual(headers["Content-Security-Policy"], csp)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("Referrer-Policy", headers)

    def test_module_does_not_import_coord_panel(self):
        source = (SCRIPTS / "coord_panel_v2.py").read_text()
        self.assertNotIn("import coord_panel\n", source)
        self.assertNotIn("from coord_panel import", source)
        # import isolado em subprocesso não carrega coord_panel
        proc = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, '.'); "
             "import coord_panel_v2; "
             "print('coord_panel' in sys.modules)"],
            cwd=str(SCRIPTS), capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "False")


class V2InventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.panel_source = (SCRIPTS / "coord_panel.py").read_text()
        cls.v2_source = (SCRIPTS / "coord_panel_v2.py").read_text()

    def test_post_inventory_matches_allowed_paths(self):
        block = re.search(r"allowed_paths = \{(.*?)\}",
                          self.panel_source, re.S)
        self.assertIsNotNone(block)
        actual = set(re.findall(r'"([^"]+)"', block.group(1)))
        documented = set(coord_panel_v2.INVENTORY["post_routes"])
        self.assertEqual(actual, documented)
        self.assertEqual(len(actual), 18)

    def test_decision_kinds_match_decisions_from_snap(self):
        start = self.panel_source.index("def _decisions_from_snap(")
        end = self.panel_source.index("def pending_decisions(")
        slice_ = self.panel_source[start:end]
        actual = set(re.findall(r'"kind":\s*"([a-z_]+)"', slice_))
        documented = set(coord_panel_v2.INVENTORY["decision_kinds"])
        self.assertEqual(actual, documented)
        self.assertIn("proposal", documented)
        self.assertIn("mentor_intent", documented)
        self.assertIn("question", documented)
        self.assertIn("merge_pr", documented)
        self.assertIn("dirty_worktree", documented)
        self.assertIn("config_alert", documented)

    def test_inventory_endpoints_all_exist_and_reconcile_is_manual(self):
        allowed = set(coord_panel_v2.INVENTORY["post_routes"])
        kinds = coord_panel_v2.INVENTORY["decision_kinds"]
        for kind, spec in kinds.items():
            for action, endpoint in (spec.get("endpoints") or {}).items():
                self.assertIn(endpoint["path"], allowed,
                              f"{kind}:{action}")
        for spec in coord_panel_v2.INVENTORY["attention_only_kinds"].values():
            for action, endpoint in (spec.get("endpoints") or {}).items():
                self.assertIn(endpoint["path"], allowed, action)
        # dirty_worktree: ação reconcile NÃO tem endpoint POST real
        reconcile = kinds["dirty_worktree"]
        self.assertEqual(reconcile["actions"], ["reconcile"])
        self.assertEqual(reconcile["endpoints"], {})
        self.assertIn("coord_ops.py reconcile", reconcile["manual_command"])
        self.assertFalse(any("reconcile" in path for path in allowed))
        # aviso info nunca é atenção
        info = kinds["config_alert"]["subkinds"]["default_model_ref"]
        self.assertEqual(info["severity"], "info")
        self.assertEqual(info["actions"], [])
        # model_limited documentado fora de /api/decisions
        attention_only = coord_panel_v2.INVENTORY["attention_only_kinds"]
        self.assertIn("model_limited", attention_only)
        self.assertNotIn("model_limited", kinds)
        start = self.panel_source.index("def _project_attention_items(")
        end = self.panel_source.index("def _attention_strip_html(")
        self.assertIn('"kind": "model_limited"',
                      self.panel_source[start:end])
        start = self.panel_source.index("def _decisions_from_snap(")
        end = self.panel_source.index("def pending_decisions(")
        self.assertNotIn('"model_limited"', self.panel_source[start:end])

    def test_get_inventory_paths_exist_in_source(self):
        combined = self.panel_source + "\n" + self.v2_source
        literals = [
            '"/central"', '"/"', '"/index.html"', '"/hoje"', '"/projetos"',
            '"/projetos/"', '"/agentes"', '"/atencao"', '"/historico"',
            '"/manifest.webmanifest"', '"/icon.svg"', '"/sw.js"',
            '"/offline"', '"/static/panel.css"', '"/static/panel.js"',
            '"/static/v2/"', '"/api/projects"', '"/api/projects/"',
            '"/snapshot"', '"/api/snapshot"', '"/api/decisions"',
            '"/api/scene"', '"/api/config-status"', '"/api/ops-status"',
            '"/api/building"', '"/api/attention"', '"/api/agents"',
            '"/api/mentor"', '"/api/seat-dossier"', '"/api/timeline"',
            '"/api/panel-fragment"', '"/api/model"', '"/api/session"',
            '"/api/result-summary"', '"/api/result"',
        ]
        for literal in literals:
            self.assertIn(literal, combined, literal)
        get_routes = coord_panel_v2.INVENTORY["get_routes"]
        for path in ("/central", "/api/projects", "/api/decisions",
                     "/api/scene", "/api/config-status", "/api/ops-status",
                     "/api/building", "/api/mentor", "/api/timeline",
                     "/api/attention", "/api/agents", "/api/snapshot"):
            self.assertIn(path, get_routes)
        rule = coord_panel_v2.INVENTORY["badge_rule"]["hud_chamados"]
        self.assertIn("attention_count", rule)
        self.assertIn("NUNCA soma info_count", rule)


class V2HttpTest(unittest.TestCase):
    """Servidor real via AF_UNIX (o CI bloqueia AF_INET com ci_netguard)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.state = self.root / "state-bt"
        (self.state / "dispatcher").mkdir(parents=True)
        (self.state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 2,
            "max_missions_per_day": 80,
            "max_tokens_per_day": 5000000,
            "max_paid_cost_per_day": 0.5,
            "mentor_enabled": True,
            "default_model_ref": "opencode/exemplo:free#high",
        }))
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (self.state / "dispatcher" / "state.json").write_text(json.dumps({
            "missions": {
                "MISS-RUN": {
                    "state": "RUNNING", "agent": "A", "attempt": 1,
                    "model": {"ref": "openrouter/exemplo:free"},
                    "worktree": str(self.state / "worktrees" / "worker-1"),
                    "dispatched_at": now, "task_type": "implement",
                },
                "MISS-LIM": {
                    "state": "MODEL_LIMITED", "agent": "B", "attempt": 2,
                    "block_reason": "limite",
                    "worktree": str(self.state / "worktrees" / "worker-2"),
                    "finished_at": now,
                },
            },
            "evaluations": [{
                "mission_id": "MISS-RUN", "cost": 0,
                "cost_category": "free",
                "tokens": {"input": 700, "output": 300},
                "finished_at": now,
            }],
        }))
        (self.state / "results").mkdir()
        (self.state / "results" / "R1.md").write_text(
            "RESULTADO R1 — Veredito: APROVADO\n")
        (self.state / "proposals").mkdir()
        (self.state / "proposals" / "p-f0.json").write_text(json.dumps({
            "action": "propose",
            "mission": {"mission_id": "MISS-NEW", "item_id": "F0",
                        "instructions": "Ajustar painel v2"},
            "coordinator": {"stage": "Implementação"},
        }))
        (self.state / "escalations").mkdir()
        (self.state / "escalations" / "esc-1.json").write_text(json.dumps({
            "reason": "pronto_para_merge",
            "pr_url": "https://example.invalid/pr/9",
        }))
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
            mock.patch.object(coord_panel, "_pr_state", return_value="open"),
            mock.patch.object(coord_panel, "_dirty_worktrees_for_decisions",
                              return_value=[]),
        ]
        for patcher in self.patchers:
            patcher.start()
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
        import http.client
        import socket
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
            headers = {key.lower(): value for key, value in resp.getheaders()}
            return resp.status, headers, resp.read().decode()
        finally:
            conn.close()

    def post_form(self, path, data):
        import urllib.parse
        conn = self._unix_connection()
        try:
            body = urllib.parse.urlencode(data)
            conn.request("POST", path, body=body, headers={
                "Host": "localhost", "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded"})
            resp = conn.getresponse()
            raw = resp.read().decode()
            return resp.status, raw
        finally:
            conn.close()

    def _tree_hash(self):
        digest = hashlib.sha256()
        for path in sorted(self.root.rglob("*")):
            if path.is_socket() or not path.is_file():
                continue
            rel = path.relative_to(self.root)
            digest.update(str(rel).encode())
            digest.update(path.read_bytes())
        return digest.hexdigest()

    def test_central_renders_real_data_and_security_headers(self):
        status, headers, body = self.get("/central")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-type"),
                         "text/html; charset=utf-8")
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("content-security-policy"),
                         coord_panel_v2.CSP_POLICY)
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(headers.get("referrer-policy"), "same-origin")
        version = coord_panel_v2.asset_version()
        self.assertIn('data-v2-phase="F0"', body)
        self.assertIn('data-project="bt"', body)
        self.assertIn(f'/static/v2/v2.css?v={version}', body)
        self.assertIn(f'/static/v2/v2.js?v={version}', body)
        self.assertIn("Central · Better Talker", body)
        self.assertIn("Better Talker", body)
        self.assertRegex(body, r'<option value="bt" selected>')
        self.assertIn('<option value="ha">', body)
        self.assertNotRegex(body.lower(), r"<style\b")
        self.assertNotRegex(body.lower(), r"\sstyle\s*=")
        self.assertNotRegex(body.lower(), r"\son[a-z]+\s*=")
        self.assertIn('data-v2-region="scene"', body)
        self.assertIn('data-v2-seat="worker-1"', body)
        self.assertIn('data-v2-seat="worker-2"', body)
        # worker-1 trabalhando; worker-2 com a última missão limitada (Zzz)
        self.assertIn("Trabalhando", body)
        self.assertIn("Limite do modelo", body)
        self.assertIn("Zzz", body)

        # counts do HUD == soma de /api/decisions (attention apenas; info fora)
        _, _, decisions_raw = self.get("/api/decisions?project=bt")
        decisions_bt = json.loads(decisions_raw)
        _, _, decisions_ha_raw = self.get("/api/decisions?project=ha")
        decisions_ha = json.loads(decisions_ha_raw)
        self.assertTrue(decisions_bt["ok"])
        self.assertEqual(decisions_bt["attention_count"], 2)
        self.assertEqual(decisions_bt["info_count"], 1)
        self.assertEqual(decisions_ha["attention_count"], 0)
        total_attention = (decisions_bt["attention_count"]
                           + decisions_ha["attention_count"])
        total_info = decisions_bt["info_count"] + decisions_ha["info_count"]
        self.assertIn(f'data-v2-attention-count="{total_attention}"', body)
        self.assertIn(f'data-v2-info-count="{total_info}"', body)
        self.assertRegex(body, r'class="v2-badge-num">2</strong>')
        self.assertIn("Avisos informativos: 1", body)
        kinds = {item["kind"] for item in decisions_bt["items"]}
        self.assertIn("proposal", kinds)
        self.assertIn("merge_pr", kinds)
        self.assertIn("config_alert", kinds)
        # uso do dia real
        self.assertIn('data-v2-usage-level="normal"', body)
        self.assertIn("1/80", body)
        self.assertIn("1 mil/5 mi", body)
        self.assertIn("US$ 0,00/US$ 0,50", body)
        # ativa (sem PAUSED no fixture)
        self.assertIn('data-v2-paused="false"', body)
        self.assertIn("ATIVA", body)

    def test_central_other_base_unconfigured_and_unknown(self):
        status, _, body = self.get("/central?project=ha")
        self.assertEqual(status, 200)
        self.assertIn('data-project="ha"', body)
        self.assertIn('data-v2-usage-level="unavailable"', body)
        self.assertIn("Projeto sem automação configurada", body)
        self.assertIn("data-v2-seats-empty", body)
        # badge é global (independe da base selecionada)
        self.assertIn('data-v2-attention-count="2"', body)
        status, _, body = self.get("/central?project=desconhecido")
        self.assertEqual(status, 404)
        status, _, body = self.get("/central")
        self.assertIn('data-project="bt"', body)
        self.assertIn('<option value="bt" selected>', body)

    def test_central_paused_state_visible_without_opening_anything(self):
        paused_file = self.state / "PAUSED"
        paused_file.write_text("")
        try:
            status, _, body = self.get("/central")
            self.assertEqual(status, 200)
            self.assertIn('data-v2-paused="true"', body)
            self.assertIn("PAUSADA", body)
            self.assertIn("state-true", body)
            # pausa é config_alert danger -> entra em attention_count
            _, _, raw = self.get("/api/decisions?project=bt")
            decisions = json.loads(raw)
            self.assertEqual(decisions["attention_count"], 3)
            self.assertIn('data-v2-attention-count="3"', body)
        finally:
            paused_file.unlink()

    def test_central_is_read_only_and_has_no_post(self):
        before = self._tree_hash()
        for path in ("/central", "/central?project=ha"):
            status, _, _ = self.get(path)
            self.assertEqual(status, 200)
        status, raw = self.post_form("/central", {"project": "bt"})
        self.assertEqual(status, 404)
        self.assertNotIn("ok", raw)
        status, raw = self.post_form("/central?project=bt",
                                     {"project": "bt", "file": "p-f0.json"})
        self.assertEqual(status, 404)
        after = self._tree_hash()
        self.assertEqual(before, after)
        self.assertFalse((self.state / "approvals.jsonl").exists())

    def test_static_v2_assets_and_whitelist(self):
        for name, content_type in (("v2.css", "text/css; charset=utf-8"),
                                   ("v2.js", "text/javascript; charset=utf-8")):
            status, headers, body = self.get(
                f"/static/v2/{name}?v={coord_panel_v2.asset_version()}")
            self.assertEqual(status, 200, name)
            self.assertEqual(headers.get("content-type"), content_type)
            self.assertEqual(headers.get("cache-control"), "no-store")
            self.assertEqual(headers.get("content-security-policy"),
                             coord_panel_v2.CSP_POLICY)
            self.assertEqual(headers.get("x-content-type-options"),
                             "nosniff")
            expected = (coord_panel_v2.ASSET_DIR / name).read_text()
            self.assertEqual(body, expected)
        status, _, body = self.get("/static/v2/desconhecido.css")
        self.assertEqual(status, 404)
        status, _, body = self.get("/static/v2/../coord_panel.py")
        self.assertEqual(status, 404)
        self.assertNotIn("class Handler", body)
        status, _, _ = self.get("/static/v2/v2.css?project=bt")
        self.assertEqual(status, 200)

    def test_legacy_routes_and_assets_unchanged(self):
        for path in ("/", "/projetos", "/projetos/bt", "/projetos/ha",
                     "/atencao", "/historico", "/hoje"):
            status, headers, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertIn("Central", body, path)
            self.assertNotIn("data-v2-version", body, path)
            self.assertNotIn("/static/v2/", body, path)
            self.assertNotIn("content-security-policy", headers, path)
        status, headers, _ = self.get("/agentes")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), "/projetos")
        status, headers, body = self.get("/static/panel.css")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"),
                         "public, max-age=31536000, immutable")
        self.assertNotIn(".v2-shell", body)
        status, headers, body = self.get("/static/panel.js")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"),
                         "public, max-age=31536000, immutable")
        self.assertNotIn("__btPanelV2", body)

    def test_v2_apis_are_200_and_have_expected_shapes(self):
        for path, keys in (
            ("/api/projects", ("default_project", "projects",
                               "attention_count")),
            ("/api/building", ("ok", "lobby", "projects", "generated_at")),
            ("/api/decisions?project=bt", ("ok", "items", "count",
                                           "attention_count",
                                           "info_count")),
            ("/api/scene?project=bt", ("ok", "paused", "seats", "lighting",
                                       "coordination", "tasks_tv",
                                       "tasks_today", "program")),
            ("/api/config-status?project=bt", ("ok", "status")),
            ("/api/snapshot?project=bt", ("paused", "usage",
                                          "config_status",
                                          "pending_decisions")),
        ):
            status, headers, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(headers.get("content-type"),
                             "application/json; charset=utf-8")
            data = json.loads(body)
            for key in keys:
                self.assertIn(key, data, f"{path}:{key}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
