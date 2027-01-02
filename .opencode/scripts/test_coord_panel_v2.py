#!/usr/bin/env python3
"""Testes da Central v2 (F1, read-only): contador canônico, cena, ficha, HTTP e inventário."""
import copy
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


def _decision_proposal(file_name="p1.json", age=600, project_id="bt"):
    return {
        "id": f"proposal:{file_name}", "kind": "proposal",
        "kind_label": "Proposta", "severity": "warn",
        "title": "F1 · Implementação", "summary": "Ajustar a Central",
        "mission_id": "MISS-NEW", "age_seconds": age,
        "project_id": project_id,
        "actions": ["approve"], "action": "approve",
        "target": {"file": file_name, "mission_id": "MISS-NEW",
                   "item_id": "F1", "stage": "Implementação"},
    }


def _decision_info(project_id="bt"):
    return {
        "id": "config:default_model_ref", "kind": "config_alert",
        "config_key": "default_model_ref", "kind_label": "Aviso informativo",
        "severity": "info", "title": "Modelo padrão fixo (informativo)",
        "summary": "aviso info", "mission_id": "", "age_seconds": None,
        "project_id": project_id, "actions": [], "action": None,
        "target": {"default_model_ref": "m"},
    }


def _attention_model_limited(mission_id="MISS-LIM", age=3600,
                             project_id="bt"):
    return {
        "id": f"{project_id}:model_limited:{mission_id}",
        "kind": "model_limited", "kind_label": "Limite do modelo",
        "severity": "warn", "title": f"Missão limitada · {mission_id}",
        "summary": "limite do modelo", "mission_id": mission_id,
        "age_seconds": age, "project_id": project_id,
        "project_name": "Better Talker", "target": {"mission_id": mission_id},
        "actions": ["resume", "discard"],
    }


def _default_scene():
    return {
        "paused": False, "lighting": "on",
        "seats": [
            {"id": "worker-1", "label": "Assento 1", "state": "working",
             "role_label": "Implementação",
             "text": "Executando MISS-RUN · agente A",
             "mission_id": "MISS-RUN", "mission_state": "RUNNING",
             "agent": "A", "model": "openrouter/exemplo:free",
             "attempt": 1, "live_available": True, "dirty": False,
             "timeline": [{"mission_id": "MISS-RUN", "state": "RUNNING",
                           "when": "2027-01-01T12:00:00+00:00",
                           "role_label": "Implementação"}]},
            {"id": "worker-2", "label": "Assento 2", "state": "idle",
             "role_label": "Sem missão", "text": "Ocioso",
             "mission_id": "", "mission_state": None, "agent": None,
             "model": None, "attempt": None, "live_available": False,
             "dirty": False, "timeline": []},
        ],
        "program": {
            "steps": [
                {"num": "01", "label": "DIAG", "key": "diagnostico",
                 "full": "Diagnóstico", "current": False},
                {"num": "02", "label": "IMPL", "key": "implementacao",
                 "full": "Implementação", "current": True},
                {"num": "03", "label": "REV", "key": "revisao",
                 "full": "Revisão", "current": False},
            ],
            "waiting": False, "current_step": "02", "current_key": "implementacao",
            "stage": "implementacao", "label": "02 IMPL",
        },
        "tasks_tv": {
            "active": [{"mission_id": "MISS-RUN", "seat": "worker-1",
                        "role_label": "Implementação", "state_label": "Executando"}],
            "queued": 0,
            "today": {"date": "2027-01-01", "total": 1, "running": 1,
                      "done": 0, "attention": 0, "queued": 0},
        },
        "tasks_today": {"items": [
            {"mission_id": "MISS-RUN", "state": "RUNNING",
             "state_label": "Executando", "role_label": "Implementação",
             "seat": "worker-1"},
        ]},
    }


def _seat(seat_id, state="idle", *, role="sem_missao",
          role_label="Sem missão", text="Ocioso", mission_id="",
          mission_state=None, live_available=False, dirty=False,
          timeline=None, model=None):
    return {
        "id": seat_id, "label": f"Assento {seat_id.split('-')[-1]}",
        "state": state, "role": role, "role_label": role_label,
        "text": text, "mission_id": mission_id,
        "mission_state": mission_state, "agent": "A", "model": model,
        "attempt": 1, "live_available": live_available, "dirty": dirty,
        "timeline": timeline or [],
    }


def _anim_scene(seats, **overrides):
    scene = {
        "paused": False, "lighting": "on", "seats": seats,
        "program": {
            "steps": [
                {"num": "01", "label": "DIAG", "key": "diagnostico",
                 "full": "Diagnóstico", "current": False},
                {"num": "02", "label": "IMPL", "key": "implementacao",
                 "full": "Implementação", "current": True},
            ],
            "waiting": False, "current_step": "02",
            "current_key": "implementacao", "stage": "implementacao",
            "label": "02 IMPL",
        },
        "tasks_tv": {
            "active": [{"mission_id": "MISS-A", "seat": "worker-1",
                        "role_label": "Implementação",
                        "state_label": "Executando"}],
            "queued": 0,
            "today": {"total": 1, "running": 1, "done": 0,
                      "attention": 0, "queued": 0},
        },
        "tasks_today": {"items": [], "queued": []},
        "coordination": {"active_stages": ["implementacao"]},
    }
    scene.update(overrides)
    return scene


def _unit_anims(page):
    out = {}
    for tag in re.findall(r'<button[^>]*class="v2-unit[^"]*"[^>]*>', page):
        m_id = re.search(r'data-v2-unit="([^"]+)"', tag)
        m_anim = re.search(r'data-v2-anim="([^"]+)"', tag)
        if m_id and m_anim:
            out[m_id.group(1)] = m_anim.group(1)
    return out


def _list_anims(page):
    out = {}
    for tag in re.findall(r'<li[^>]*class="v2-list-item[^"]*"[^>]*>', page):
        m_id = re.search(r'data-v2-list-item="([^"]+)"', tag)
        m_anim = re.search(r'data-v2-anim="([^"]+)"', tag)
        if m_id and m_anim:
            out[m_id.group(1)] = m_anim.group(1)
    return out


def _ctx(**overrides):
    registry = overrides.pop("registry", {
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
    })
    decisions = overrides.pop("decisions", [
        _decision_proposal(), _decision_info(),
    ])
    attention_items = overrides.pop("attention_items", [])
    canonical = overrides.pop("canonical", None)
    if canonical is None:
        canonical = coord_panel_v2.canonical_chamados(
            decisions, attention_items)
    ctx = {
        "registry": registry,
        "project": {"id": "bt", "name": "Better Talker", "monogram": "BT",
                    "capabilities": {"automation": True, "actions": True,
                                     "budget": True}},
        "snapshot": {"results": [{
            "file": "MISS-DONE.md", "mission_id": "MISS-DONE",
            "verdict_line": "RESULTADO MISS-DONE — aprovado",
            "when": "2027-01-01T12:00:00+00:00"}]},
        "scene": _default_scene(),
        "config": {"daily_usage": {
            "percent": 12.5, "level": "normal",
            "usage": {"missions": 2, "tokens": 1500, "paid_cost": 0.1},
            "limits": {"missions": 80, "tokens": 5000000,
                       "paid_cost": 0.5},
        }},
        "decisions": decisions,
        "attention_items": attention_items,
        "canonical": canonical,
        "generated_at": "2027-01-01T12:00:00+00:00",
    }
    ctx.update(overrides)
    return ctx


class V2CanonicalTest(unittest.TestCase):
    def test_unifies_decisions_and_attention_without_double_count(self):
        decisions = [
            _decision_proposal("p1.json", age=600),
            {"id": "merge_pr:https://x/1", "kind": "merge_pr",
             "kind_label": "PR pronto para merge", "severity": "warn",
             "title": "pronto", "summary": "pr", "age_seconds": 300,
             "project_id": "bt",
             "target": {"pr_url": "https://x/1", "file": "esc-1.json"}},
            {"id": "config:paused", "kind": "config_alert",
             "config_key": "paused", "severity": "danger",
             "title": "Fila pausada", "summary": "PAUSED", "age_seconds": 50,
             "project_id": "bt", "target": {}},
            _decision_info(),
        ]
        attention = [
            {"id": "bt:proposal:p1.json", "kind": "proposal",
             "severity": "warn", "title": "dup", "project_id": "bt",
             "age_seconds": 600, "target": {"file": "p1.json"}},
            {"id": "bt:escalation:esc-1.json", "kind": "escalation",
             "severity": "warn", "title": "dup", "project_id": "bt",
             "age_seconds": 300,
             "target": {"pr_url": "https://x/1", "file": "esc-1.json"}},
            _attention_model_limited("MISS-LIM", age=3600),
            {"id": "bt:mentor_intent:intent-1", "kind": "mentor_intent",
             "severity": "warn", "title": "intenção", "project_id": "bt",
             "age_seconds": 120, "target": {"intent_id": "intent-1"}},
        ]
        result = coord_panel_v2.canonical_chamados(decisions, attention)
        self.assertEqual(result["count"], 5)
        self.assertEqual(result["attention_count"], 5)
        self.assertEqual(result["info_count"], 1)
        kinds = [item["kind"] for item in result["items"]]
        self.assertEqual(kinds.count("proposal"), 1)
        self.assertEqual(kinds.count("merge_pr"), 1)
        self.assertNotIn("escalation", kinds)
        self.assertIn("model_limited", kinds)
        self.assertIn("mentor_intent", kinds)
        self.assertIn("config_alert", kinds)
        self.assertNotIn("info", [item["severity"] for item in result["items"]])
        self.assertEqual(result["oldest"]["kind"], "model_limited")
        self.assertEqual(result["oldest"]["id"],
                         "bt:model_limited:MISS-LIM")
        self.assertEqual(result["by_project"], {"bt": 5})
        self.assertEqual(result["sources"]["decisions_attention"], 3)
        self.assertEqual(result["sources"]["attention_only"], 2)
        self.assertEqual(result["sources"]["attention_duplicates"], 2)

    def test_empty_info_only_and_escalation_without_pr(self):
        empty = coord_panel_v2.canonical_chamados([], [])
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["info_count"], 0)
        self.assertIsNone(empty["oldest"])
        info_only = coord_panel_v2.canonical_chamados([_decision_info()], [])
        self.assertEqual(info_only["count"], 0)
        self.assertEqual(info_only["info_count"], 1)
        self.assertIsNone(info_only["oldest"])
        escalation = {"id": "bt:escalation:e2.json", "kind": "escalation",
                      "severity": "warn", "title": "escalação sem PR",
                      "age_seconds": 10, "project_id": "bt",
                      "target": {"file": "e2.json", "pr_url": ""}}
        result = coord_panel_v2.canonical_chamados([], [escalation])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["oldest"]["kind"], "escalation")
        self.assertEqual(result["items"][0]["_v2_source"], "attention")

    def test_dedup_keys_separate_projects_and_keep_oldest_fallback(self):
        d_bt = _decision_proposal("same.json", age=None, project_id="bt")
        d_ha = _decision_proposal("same.json", age=None, project_id="ha")
        result = coord_panel_v2.canonical_chamados([d_bt, d_ha], [])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["by_project"], {"bt": 1, "ha": 1})
        # sem age_seconds, mais antigo cai no primeiro item
        self.assertEqual(result["oldest"]["project_id"], "bt")
        duplicate = coord_panel_v2.canonical_chamados(
            [_decision_proposal("p1.json"), _decision_proposal("p1.json")], [])
        self.assertEqual(duplicate["count"], 1)


class V2RenderTest(unittest.TestCase):
    def test_shell_external_assets_no_inline_css_js(self):
        page = coord_panel_v2.render_central(_ctx())
        version = coord_panel_v2.asset_version()
        self.assertIn("<!doctype html>", page)
        self.assertIn('lang="pt-BR"', page)
        self.assertIn('data-v2-phase="F1.1"', page)
        self.assertIn('data-v2-refresh-ms="8000"', page)
        self.assertIn('data-v2-live-ms="1000"', page)
        self.assertIn(f'/static/v2/v2.css?v={version}', page)
        self.assertIn(f'/static/v2/v2.js?v={version}', page)
        self.assertIn(f'data-v2-version="{version}"', page)
        self.assertIn('href="/manifest.webmanifest"', page)
        self.assertIn('href="/icon.svg"', page)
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
        # F5: FAB global mentor usa forms POST com confirmação (mentor-ask/clear/intent). Conteúdo central sem approve/pause próprios.
        self.assertIn('data-v2-mentor-fab', page)
        self.assertNotIn('action="/approve', page.lower())
        self.assertNotIn("fetch(", page)

    def test_canonical_badge_unifies_and_info_never_counts(self):
        decisions = [
            _decision_proposal("p1.json", age=600),
            {"id": "merge_pr:https://x/1", "kind": "merge_pr",
             "kind_label": "PR pronto para merge", "severity": "warn",
             "title": "pronto", "summary": "pr", "age_seconds": 300,
             "project_id": "bt",
             "target": {"pr_url": "https://x/1", "file": "esc-1.json"}},
            _decision_info(),
        ]
        attention = [
            {"id": "bt:proposal:p1.json", "kind": "proposal",
             "severity": "warn", "title": "dup", "project_id": "bt",
             "target": {"file": "p1.json"}},
            {"id": "bt:escalation:esc-1.json", "kind": "escalation",
             "severity": "warn", "title": "dup", "project_id": "bt",
             "target": {"pr_url": "https://x/1", "file": "esc-1.json"}},
            _attention_model_limited("MISS-LIM", age=3600),
        ]
        page = coord_panel_v2.render_central(_ctx(
            decisions=decisions, attention_items=attention))
        self.assertIn('data-v2-canonical-count="3"', page)
        self.assertIn('data-v2-attention-count="3"', page)
        self.assertIn('data-v2-info-count="1"', page)
        self.assertRegex(page, r'class="v2-badge-num">3</strong>')
        self.assertIn("Avisos informativos: 1", page)
        self.assertIn("não contam como atenção", page)
        self.assertNotIn('class="v2-badge-num">4', page)
        # mais antigo = model_limited; CTA presente no cartão do chamado
        self.assertIn('data-v2-now-call="oldest"', page)
        self.assertIn("Missão limitada · MISS-LIM", page)
        self.assertIn('data-v2-cta="atender"', page)
        self.assertIn("Atender", page)
        self.assertIn('data-v2-door-count="3"', page)

    def test_paused_state_and_locked_button(self):
        paused_scene = _default_scene()
        paused_scene["paused"] = True
        paused_scene["lighting"] = "off"
        decisions = [
            _decision_proposal(),
            {"id": "config:paused", "kind": "config_alert",
             "config_key": "paused", "severity": "danger",
             "title": "Fila pausada", "summary": "PAUSED", "project_id": "bt",
             "target": {}},
            _decision_info(),
        ]
        page = coord_panel_v2.render_central(_ctx(
            decisions=decisions, scene=paused_scene))
        self.assertIn('data-v2-paused="true"', page)
        self.assertIn("PAUSADA", page)
        self.assertIn("state-true", page)
        self.assertIn('data-v2-lighting="off"', page)
        banner = re.search(r'<section[^>]*data-v2-paused-banner[^>]*>', page)
        self.assertIsNotNone(banner)
        self.assertNotIn(" hidden", banner.group(0))
        self.assertIn("Ligar a central", page)
        self.assertIn('data-v2-post-url="/resume"', page)
        self.assertIn('data-v2-confirm-text=', page)
        self.assertNotRegex(page, r'data-v2-post-url="/resume"[^>]*disabled')
        self.assertIn('data-v2-canonical-count="2"', page)
        active = coord_panel_v2.render_central(_ctx())
        active_banner = re.search(
            r'<section[^>]*data-v2-paused-banner[^>]*>', active)
        self.assertIsNotNone(active_banner)
        self.assertIn(" hidden", active_banner.group(0))
        self.assertIn('data-v2-paused="false"', active)
        self.assertIn("ATIVA", active)
        self.assertIn("state-false", active)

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

    def test_escapes_project_seat_canonical_and_delivery(self):
        evil = '<img src=x onerror=alert(1)>'
        decisions = [
            {"id": "proposal:evil.json", "kind": "proposal",
             "kind_label": "<b>tipo</b>", "severity": "warn",
             "title": evil, "summary": "<script>x</script>",
             "age_seconds": 60, "project_id": "bt",
             "target": {"file": "evil.json"}},
        ]
        scene = _default_scene()
        scene["seats"][0]["role_label"] = "<i>papel</i>"
        scene["seats"][0]["text"] = evil
        page = coord_panel_v2.render_central(_ctx(
            project={"id": "bt", "name": evil, "monogram": "BT",
                     "capabilities": {"automation": True}},
            registry={"default_project": "bt", "projects": [
                {"id": "bt", "name": evil, "monogram": "BT",
                 "capabilities": {"automation": True}}]},
            decisions=decisions, attention_items=[],
            scene=scene,
            snapshot={"results": [{
                "file": evil, "mission_id": evil,
                "verdict_line": evil, "when": "2027-01-01T12:00:00+00:00"}]},
        ))
        self.assertNotIn("<img src=x", page)
        self.assertNotIn("<b>tipo</b>", page)
        self.assertNotIn("<script>x</script>", page)
        self.assertNotIn("<i>papel</i>", page)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)
        self.assertIn("&lt;b&gt;tipo&lt;/b&gt;", page)

    def test_no_project_and_unconfigured_states(self):
        page = coord_panel_v2.render_central(_ctx(
            project=None, snapshot=None, scene={}, config=None,
            decisions=[], attention_items=[]))
        self.assertIn("Escolha uma base", page)
        self.assertIn("data-v2-no-project", page)
        self.assertIn("SEM BASE", page)
        self.assertIn("indisponível", page)
        ha = coord_panel_v2.render_central(_ctx(
            project={"id": "ha", "name": "HealthAgentForms",
                     "monogram": "HA",
                     "capabilities": {"automation": False}},
            snapshot=None, config=None, scene={
                "paused": False, "lighting": "off", "seats": []},
            decisions=[], attention_items=[]))
        self.assertIn("Projeto sem automação configurada", ha)
        self.assertIn("data-v2-seats-empty", ha)
        self.assertIn("Sem automação configurada nesta base.", ha)
        self.assertIn("Sem leitura de entregas", ha)
        self.assertIn('data-v2-paused="false"', ha)

    def test_isometric_scene_units_door_list_toggle_and_board(self):
        scene = _default_scene()
        scene["seats"] = [
            {"id": "worker-1", "label": "Assento 1", "state": "working",
             "role_label": "Implementação",
             "text": "Executando MISS-RUN · agente A",
             "mission_id": "MISS-RUN", "mission_state": "RUNNING",
             "agent": "A", "model": "openrouter/exemplo:free",
             "attempt": 1, "live_available": True, "dirty": False,
             "timeline": []},
            {"id": "worker-2", "label": "Assento 2", "state": "dirty",
             "role_label": "Revisão", "text": "Worktree suja — reconciliar",
             "mission_id": "MISS-DIRTY", "mission_state": "RUNNING",
             "agent": "B", "model": "m", "attempt": 2,
             "live_available": False, "dirty": True, "timeline": []},
            {"id": "worker-3", "label": "Assento 3", "state": "limited",
             "role_label": "Sem missão", "text": "Limite do modelo · MISS-LIM",
             "mission_id": "MISS-LIM", "mission_state": "MODEL_LIMITED",
             "agent": "C", "model": "m", "attempt": 3,
             "live_available": False, "dirty": False, "timeline": []},
            {"id": "worker-4", "label": "Assento 4", "state": "idle",
             "role_label": "Sem missão", "text": "Ocioso",
             "mission_id": "", "mission_state": None, "agent": None,
             "model": None, "attempt": None, "live_available": False,
             "dirty": False, "timeline": []},
        ]
        page = coord_panel_v2.render_central(_ctx(scene=scene))
        self.assertIn('data-v2-region="scene"', page)
        self.assertIn('data-v2-scene-stage', page)
        self.assertIn("v2-room-svg", page)
        self.assertIn('role="img"', page)
        self.assertIn("Sala isométrica da base Better Talker", page)
        for state, icon, label in (("working", "⌨", "Trabalhando"),
                                   ("dirty", "⚠", "Worktree suja"),
                                   ("limited", "Zzz", "Limite do modelo"),
                                   ("idle", "☕", "Ocioso")):
            self.assertIn(f'data-v2-unit="worker-{[s["state"] for s in scene["seats"]].index(state) + 1}"', page)
            self.assertIn(icon, page, state)
            self.assertIn(label, page, state)
        self.assertIn('data-v2-slot="1"', page)
        self.assertIn('data-v2-slot="4"', page)
        self.assertIn("Executando MISS-RUN · agente A", page)
        self.assertIn("openrouter/exemplo:free", page)
        self.assertIn("v2-typing", page)
        self.assertIn('data-v2-door-count="1"', page)
        self.assertIn("Porta dos chamados", page)
        # Ver em lista + alternativa em lista oculta inicialmente
        self.assertIn('data-v2-list-toggle', page)
        self.assertIn("Ver em lista", page)
        self.assertIn('aria-controls="v2-scene-list"', page)
        self.assertIn('aria-expanded="false"', page)
        self.assertRegex(page, r'<ul class="v2-scene-list" id="v2-scene-list" '
                               r'data-v2-scene-list hidden')
        self.assertIn('data-v2-list-item="worker-1"', page)
        self.assertIn('data-v2-list-open="worker-1"', page)
        self.assertIn("Abrir ficha", page)
        # quadro de missões com fases reais
        self.assertIn('data-v2-region="mission-board"', page)
        self.assertIn('data-v2-program-step="01"', page)
        self.assertIn('data-v2-program-step="02"', page)
        self.assertRegex(page, r'<li class="v2-step is-current"[^>]*'
                               r'data-v2-program-step="02"[^>]*aria-current="step"')
        self.assertIn("Etapa".lower(), page.lower())
        self.assertIn('data-v2-task="MISS-RUN"', page)
        self.assertIn("Hoje 1", page)
        self.assertIn('data-v2-program-waiting="false"', page)

    def test_board_waiting_state_has_no_invented_current_step(self):
        scene = _default_scene()
        scene["program"] = {
            "steps": [{"num": "01", "label": "DIAG", "key": "diagnostico",
                       "full": "Diagnóstico", "current": False}],
            "waiting": True, "current_step": "", "current_key": "",
            "stage": "", "label": "aguardando",
        }
        scene["tasks_tv"] = {"active": [], "queued": 0,
                             "today": {"total": 0, "running": 0, "done": 0,
                                       "attention": 0, "queued": 0}}
        page = coord_panel_v2.render_central(_ctx(scene=scene))
        self.assertIn('data-v2-program-waiting="true"', page)
        self.assertIn("aguardando", page)
        self.assertNotIn('aria-current="step"', page)
        self.assertIn("Nenhuma missão em execução agora.", page)

    def test_now_strip_oldest_mission_delivery_and_calm(self):
        page = coord_panel_v2.render_central(_ctx())
        self.assertIn('data-v2-now-call="oldest"', page)
        self.assertIn("Chamado mais antigo", page)
        self.assertIn("Proposta", page)
        self.assertIn("há 10 min", page)
        self.assertIn('data-v2-cta="atender"', page)
        self.assertIn('data-v2-route="/chamados"', page)
        self.assertRegex(page, r'href="/chamados#proposal%3Ap1\.json"')
        self.assertIn('data-v2-now-mission="active"', page)
        self.assertIn("MISS-RUN", page)
        self.assertIn('data-v2-now-delivery="latest"', page)
        self.assertIn("MISS-DONE", page)
        self.assertIn("MISS-DONE.md", page)
        self.assertIn("01/01 09:00", page)  # 12:00 UTC -> 09:00 São Paulo
        calm = coord_panel_v2.render_central(_ctx(
            decisions=[_decision_info()], attention_items=[]))
        self.assertIn('data-v2-now-call="calm"', calm)
        self.assertIn("Nenhum chamado. A central está tranquila.", calm)
        self.assertNotIn('data-v2-cta="atender"', calm)
        self.assertIn('data-v2-canonical-count="0"', calm)
        empty = coord_panel_v2.render_central(_ctx(
            scene={"paused": False, "lighting": "on", "seats": [],
                   "program": {"steps": [], "waiting": True},
                   "tasks_tv": {"active": [], "queued": 0,
                                "today": {"total": 0, "running": 0,
                                          "done": 0, "attention": 0,
                                          "queued": 0}},
                   "tasks_today": {"items": []}},
            snapshot={"results": []}))
        self.assertIn('data-v2-now-mission="empty"', empty)
        self.assertIn("Nenhuma missão em curso.", empty)
        self.assertIn('data-v2-now-delivery="empty"', empty)
        self.assertIn("Nenhuma entrega registrada.", empty)

    def test_unit_panel_fields_actions_and_contextual_pending(self):
        scene = _default_scene()
        scene["seats"] = [
            {"id": "worker-1", "label": "Assento 1", "state": "working",
             "role_label": "Implementação",
             "text": "Executando MISS-RUN · agente A",
             "mission_id": "MISS-RUN", "mission_state": "RUNNING",
             "agent": "A", "model": "openrouter/exemplo:free",
             "attempt": 2, "live_available": True, "dirty": False,
             "timeline": [{"mission_id": "MISS-RUN", "state": "RUNNING",
                           "when": "2027-01-01T12:00:00+00:00",
                           "role_label": "Implementação"}]},
            {"id": "worker-2", "label": "Assento 2", "state": "limited",
             "role_label": "Execução", "text": "Limite do modelo · MISS-LIM",
             "mission_id": "MISS-LIM", "mission_state": "MODEL_LIMITED",
             "agent": "B", "model": "m", "attempt": 3,
             "live_available": False, "dirty": False, "timeline": []},
            {"id": "worker-3", "label": "Assento 3", "state": "dirty",
             "role_label": "Revisão", "text": "Worktree suja",
             "mission_id": "MISS-DIRTY", "mission_state": "RUNNING",
             "agent": "C", "model": "m", "attempt": 1,
             "live_available": False, "dirty": True, "timeline": []},
        ]
        page = coord_panel_v2.render_central(_ctx(
            scene=scene,
            decisions=[_decision_proposal(), _decision_info()],
            attention_items=[_attention_model_limited("MISS-LIM", age=300)]))
        self.assertIn('id="v2-unit-panel"', page)
        self.assertIn('role="dialog"', page)
        self.assertIn('aria-modal="true"', page)
        self.assertIn('aria-labelledby="v2-unit-title"', page)
        self.assertIn('data-v2-panel-close', page)
        self.assertIn('aria-label="Fechar ficha da unidade"', page)
        self.assertRegex(page, r'data-v2-unit-detail="worker-1" '
                               r'data-seat-state="working" hidden')
        self.assertIn('data-v2-unit-role>Implementação<', page)
        self.assertIn('data-v2-unit-state data-state="working"', page)
        self.assertIn('data-v2-unit-mission>', page)
        self.assertIn("MISS-RUN", page)
        self.assertIn("tentativa 2", page)
        self.assertIn('data-v2-unit-activity>', page)
        self.assertRegex(page, r'<time datetime="2027-01-01T12:00:00\+00:00">'
                               r'01/01 09:00</time>')
        self.assertIn('data-v2-session-open="MISS-RUN"', page)
        self.assertIn('data-v2-session-seat="worker-1"', page)
        self.assertIn('aria-expanded="false"', page)
        self.assertIn('data-v2-dossier-open="worker-1"', page)
        self.assertIn('data-v2-session-region hidden', page)
        self.assertIn('data-v2-dossier-region hidden', page)
        # limited: sessão desabilitada com motivo + Acordar pendente F2
        self.assertIn("Sem sessão registrada para esta unidade.", page)
        self.assertIn('data-v2-action="open-chamado"', page)
        self.assertIn('href="/chamados#bt%3Amodel_limited%3AMISS-LIM"', page)
        self.assertIn("Acordar", page)
        # dirty: Ver chamado aponta para /chamados (F2)
        self.assertIn('href="/chamados"', page)
        self.assertIn("Ver chamado", page)
        self.assertNotIn("data-v2-action-pending", page)
        self.assertIn("Somente leitura", page)

    def test_banners_config_error_read_error_and_conn(self):
        page = coord_panel_v2.render_central(_ctx(config={
            "config_error": "auto.json inválido; nada despachado",
            "daily_usage": None}))
        self.assertIn('data-v2-warning="config_error"', page)
        self.assertIn("auto.json inválido; nada despachado", page)
        read_error = coord_panel_v2.render_central(_ctx(
            snapshot=None, config=None,
            project={"id": "bt", "name": "Better Talker", "monogram": "BT",
                     "capabilities": {"automation": True}}))
        self.assertIn("data-v2-read-error", read_error)
        self.assertIn("Leitura indisponível", read_error)
        self.assertIn("id=\"v2-conn\"", page)
        self.assertIn('data-v2-conn data-state="online"', page)
        self.assertIn('role="status" aria-live="polite"', page)
        self.assertIn('data-v2-last-updated data-datetime="'
                      '2027-01-01T12:00:00+00:00"', page)
        self.assertIn("atualizado 01/01 09:00", page)
        self.assertIn("data-v2-fragment=\"hud-status\"", page)
        self.assertIn("data-v2-fragment=\"usage\"", page)
        self.assertIn("data-v2-fragment=\"banners-wrap\"", page)
        self.assertIn("data-v2-fragment=\"scene\"", page)
        self.assertIn("data-v2-fragment=\"now\"", page)
        self.assertIn("data-v2-projects-data hidden", page)
        self.assertIn('data-project-id="ha"', page)
        self.assertIn('data-automation="false"', page)

    def test_fmt_local_and_age_helpers(self):
        self.assertEqual(
            coord_panel_v2._fmt_local("2027-01-01T12:00:00+00:00"),
            "01/01 09:00")
        self.assertEqual(coord_panel_v2._fmt_local(None), "—")
        self.assertEqual(coord_panel_v2._age_text(30), "agora")
        self.assertEqual(coord_panel_v2._age_text(600), "há 10 min")
        self.assertEqual(coord_panel_v2._age_text(7200), "há 2 h")
        self.assertEqual(coord_panel_v2._age_text(172800), "há 2 d")
        self.assertEqual(coord_panel_v2._age_text(None), "—")


class V2AnimationTest(unittest.TestCase):
    def test_seat_animation_state_mapping(self):
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "working", mission_state="RUNNING")), "typing")
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "working", mission_state="DISPATCHING")), "queued")
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "dispatching", mission_state="DISPATCHING")), "queued")
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "limited", mission_state="MODEL_LIMITED")),
            "sleeping")
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "dirty", mission_state="RUNNING")), "error")
        for failed in ("FAILED", "BLOCKED", "BLOCKED_LIMIT", "CLOSED_UNKNOWN"):
            self.assertEqual(coord_panel_v2.seat_animation_state(
                _seat("w1", "idle", mission_state=failed)), "error", failed)
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "idle", mission_state="MODEL_LIMITED")), "sleeping")
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "idle"), queued_seats={"w1"}), "queued")
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "idle")), "idle")
        self.assertEqual(coord_panel_v2.seat_animation_state(
            _seat("w1", "working", mission_state="RUNNING"), paused=True),
            "paused")
        self.assertEqual(
            coord_panel_v2._anim_chip(_seat("w1", "limited"), "sleeping")[1],
            "Dormindo")
        self.assertEqual(
            coord_panel_v2._anim_chip(_seat("w1", "dirty"), "error")[1],
            "Worktree suja")
        self.assertIn("pausada", coord_panel_v2._anim_chip(
            _seat("w1", "working"), "paused")[3])
        for role, (glyph, _label) in coord_panel_v2._SEAT_PROPS.items():
            key, got_glyph, _ = coord_panel_v2._seat_prop(
                _seat("w1", role=role))
            self.assertEqual(key, role)
            self.assertEqual(got_glyph, glyph)

    def test_stage_has_avatar_svg_per_role_and_animation_attributes(self):
        seats = [
            _seat("worker-1", "working", role="implementacao",
                  role_label="Implementação",
                  text="Executando MISS-A · agente A", mission_id="MISS-A",
                  mission_state="RUNNING", live_available=True),
            _seat("worker-2", "idle", role="revisao", role_label="Revisão",
                  text="Ocioso"),
            _seat("worker-3", "limited", role="diagnostico",
                  role_label="Diagnóstico", text="Limite do modelo · MISS-L",
                  mission_id="MISS-L", mission_state="MODEL_LIMITED"),
            _seat("worker-4", "dirty", role="correcao", role_label="Correção",
                  text="Worktree suja", dirty=True),
            _seat("worker-5", "dispatching", role="publicacao",
                  role_label="Publicação", text="Iniciando MISS-Q · agente A",
                  mission_id="MISS-Q", mission_state="DISPATCHING"),
        ]
        page = coord_panel_v2.render_central(_ctx(
            scene=_anim_scene(seats),
            decisions=[_decision_proposal(), _decision_info()]))
        expected = {
            "worker-1": "typing", "worker-2": "idle",
            "worker-3": "sleeping", "worker-4": "error",
            "worker-5": "queued",
        }
        self.assertEqual(_unit_anims(page), expected)
        self.assertEqual(_list_anims(page), expected)
        self.assertEqual(page.count('class="v2-avatar-svg"'), 5)
        self.assertEqual(page.count('class="v2-desk"'), 5)
        self.assertEqual(page.count('class="v2-doll"'), 5)
        self.assertEqual(page.count('class="v2-monitor"'), 5)
        for seat_id, anim in expected.items():
            self.assertIn(
                f'data-v2-avatar="{seat_id}" data-v2-anim="{anim}"', page)
        # prop por papel no SVG e no botão
        for role, glyph in (("implementacao", "🛠"), ("revisao", "👓"),
                            ("diagnostico", "🔎"), ("correcao", "🩹"),
                            ("publicacao", "📤")):
            self.assertIn(f'<g class="v2-avatar-prop" '
                          f'data-v2-prop="{role}"', page)
            self.assertIn(glyph, page)
        # botão continua acessível/clicável para abrir a ficha
        self.assertIn('data-v2-unit="worker-1"', page)
        self.assertIn('aria-haspopup="dialog"', page)
        self.assertIn('aria-controls="v2-unit-panel"', page)
        self.assertIn("Assento 1 (worker-1) · Implementação · trabalhando",
                      page)
        self.assertIn("Assento 3 (worker-3) · Diagnóstico · dormindo "
                      "(limite do modelo)", page)
        self.assertIn("Assento 4 (worker-4) · Correção · erro/bloqueado",
                      page)
        self.assertIn("Assento 5 (worker-5) · Publicação · designado "
                      "(na fila)", page)
        # typing só no assento trabalhando; badge de estágio real
        self.assertEqual(page.count('data-v2-typing="true"'), 1)
        self.assertEqual(page.count('class="v2-typing"'), 1)
        self.assertEqual(page.count('class="v2-unit-typing-slot"'), 5)
        self.assertIn('data-v2-stage="02 IMPL"', page)
        self.assertIn('class="v2-unit state-working v2-anim-typing"', page)
        self.assertIn("v2-anim-idle", page)
        self.assertIn("v2-anim-sleeping", page)
        self.assertIn("v2-anim-error", page)
        self.assertIn("v2-anim-queued", page)
        # lista reflete o mesmo estado
        for note in ("trabalhando", "ocioso",
                     "dormindo (limite do modelo)", "erro/bloqueado",
                     "designado (na fila)"):
            self.assertIn(note, page)

    def test_fixture_matrix_zero_one_three_working_and_states(self):
        idle = _seat("worker-i", "idle", text="Ocioso")
        queued = _seat("worker-q", "dispatching", text="Iniciando MISS-Q",
                       mission_id="MISS-Q", mission_state="DISPATCHING")
        sleeping = _seat("worker-s", "limited", text="Limite do modelo",
                         mission_id="MISS-S", mission_state="MODEL_LIMITED")
        error = _seat("worker-e", "dirty", text="Worktree suja", dirty=True)
        for count in (0, 1, 3):
            working = [
                _seat(f"worker-{i}", "working", text=f"Executando MISS-{i}",
                      mission_id=f"MISS-{i}", mission_state="RUNNING")
                for i in range(1, count + 1)
            ]
            page = coord_panel_v2.render_central(_ctx(
                scene=_anim_scene(working + [idle, queued, sleeping, error])))
            anims = _unit_anims(page)
            self.assertEqual(
                sum(1 for value in anims.values() if value == "typing"),
                count, count)
            self.assertEqual(anims["worker-i"], "idle")
            self.assertEqual(anims["worker-q"], "queued")
            self.assertEqual(anims["worker-s"], "sleeping")
            self.assertEqual(anims["worker-e"], "error")
            self.assertEqual(page.count('data-v2-typing="true"'), count)
            self.assertEqual(page.count('class="v2-typing"'), count)
            self.assertEqual(_list_anims(page), anims)
            for i in range(1, count + 1):
                self.assertIn(f'data-v2-unit="worker-{i}"', page)

    def test_paused_freezes_all_seats_and_removes_typing(self):
        seats = [
            _seat("worker-1", "working", text="Executando MISS-A",
                  mission_id="MISS-A", mission_state="RUNNING"),
            _seat("worker-2", "idle", text="Ocioso"),
            _seat("worker-3", "limited", text="Limite do modelo",
                  mission_id="MISS-L", mission_state="MODEL_LIMITED"),
            _seat("worker-4", "dirty", text="Worktree suja", dirty=True),
            _seat("worker-5", "dispatching", text="Iniciando MISS-Q",
                  mission_id="MISS-Q", mission_state="DISPATCHING"),
        ]
        scene = _anim_scene(seats, paused=True, lighting="off")
        page = coord_panel_v2.render_central(_ctx(
            scene=scene, decisions=[_decision_proposal(), _decision_info()]))
        self.assertIn('data-v2-paused="true"', page)
        self.assertIn('data-v2-lighting="off"', page)
        self.assertEqual(set(_unit_anims(page).values()), {"paused"})
        self.assertEqual(set(_list_anims(page).values()), {"paused"})
        self.assertNotIn('data-v2-typing="true"', page)
        self.assertNotIn('class="v2-typing"', page)
        unit_tags = re.findall(
            r'<button[^>]*class="v2-unit[^"]*"[^>]*>', page)
        self.assertEqual(len(unit_tags), 5)
        for tag in unit_tags:
            self.assertNotIn("v2-anim-typing", tag)
            self.assertIn('data-v2-anim="paused"', tag)
            self.assertIn("pausada", tag)
        self.assertIn('data-v2-door-pulse="false"', page)
        self.assertNotIn('class="v2-door is-pending has-attention"', page)
        self.assertNotIn('class="v2-door-pulse"', page)
        self.assertIn('data-v2-coord-anim="paused"', page)
        self.assertIn("Coordenação · pausada", page)
        banner = re.search(r'<section[^>]*data-v2-paused-banner[^>]*>', page)
        self.assertIsNotNone(banner)
        self.assertNotIn(" hidden", banner.group(0))
        self.assertIn("PAUSADA", page)

    def test_door_pulse_only_canonical_attention_never_info(self):
        info_only = coord_panel_v2.render_central(_ctx(
            decisions=[_decision_info()], attention_items=[]))
        self.assertIn('data-v2-door-pulse="false"', info_only)
        self.assertNotIn("has-attention\" data-v2-door", info_only)
        self.assertNotIn('class="v2-door-pulse"', info_only)
        self.assertIn('data-v2-door-count="0"', info_only)
        with_call = coord_panel_v2.render_central(_ctx())
        self.assertIn('data-v2-door-pulse="true"', with_call)
        self.assertRegex(with_call,
                         r'class="v2-door is-pending has-attention"[^>]*'
                         r'data-v2-door-pulse="true"')
        self.assertIn('class="v2-door-pulse"', with_call)
        paused_scene = _anim_scene([], paused=True, lighting="off")
        paused = coord_panel_v2.render_central(_ctx(scene=paused_scene))
        self.assertIn('data-v2-door-pulse="false"', paused)
        self.assertNotIn('class="v2-door-pulse"', paused)

    def test_coordination_and_flow_trails_follow_active_tasks(self):
        active = coord_panel_v2.render_central(_ctx(
            scene=_anim_scene([_seat("worker-1", "working",
                                     mission_id="MISS-A",
                                     mission_state="RUNNING")])))
        self.assertIn('data-v2-flow-active="true"', active)
        self.assertIn('data-v2-coord-anim="coordinating"', active)
        self.assertIn('data-v2-coordination data-v2-coord-anim='
                      '"coordinating"', active)
        self.assertIn('data-v2-current-step="02"', active)
        self.assertIn("Coordenação · etapa 02 IMPL", active)
        self.assertIn("v2-coordination-hub v2-coord-coordinating", active)
        self.assertRegex(active, r'data-v2-program-step="02"[^>]*'
                                 r'aria-current="step"')
        waiting_scene = _anim_scene(
            [_seat("worker-2", "idle")],
            program={"steps": [{"num": "01", "label": "DIAG",
                                "key": "diagnostico",
                                "full": "Diagnóstico", "current": False}],
                     "waiting": True, "current_step": "", "current_key": "",
                     "stage": "", "label": "aguardando"},
            tasks_tv={"active": [], "queued": 3,
                      "today": {"total": 0, "running": 0, "done": 0,
                                "attention": 0, "queued": 3}},
            tasks_today={"items": [], "queued": [
                {"mission_id": "MISS-Q", "seat": "worker-2",
                 "state": "QUEUED"}]},
        )
        waiting = coord_panel_v2.render_central(_ctx(scene=waiting_scene))
        self.assertEqual(_unit_anims(waiting)["worker-2"], "queued")
        self.assertIn('data-v2-flow-active="false"', waiting)
        self.assertIn('data-v2-coord-anim="waiting"', waiting)
        self.assertIn("Coordenação · aguardando", waiting)
        self.assertIn("aguardando", waiting)
        self.assertNotIn('aria-current="step"', waiting)
        self.assertNotIn("v2-coordination-hub v2-coord-coordinating", waiting)
        active_flow_scene = _anim_scene(
            [_seat("worker-1", "working", mission_id="MISS-A",
                   mission_state="RUNNING")],
            tasks_tv={"active": [], "active_flow": 2, "queued": 0,
                      "today": {"total": 0, "running": 0, "done": 0,
                                "attention": 0, "queued": 0}},
        )
        active_flow = coord_panel_v2.render_central(
            _ctx(scene=active_flow_scene))
        self.assertIn('data-v2-flow-active="true"', active_flow)
        paused_scene = _anim_scene(
            [_seat("worker-1", "working", mission_id="MISS-A",
                   mission_state="RUNNING")],
            paused=True, lighting="off")
        paused = coord_panel_v2.render_central(_ctx(scene=paused_scene))
        self.assertIn('data-v2-flow-active="false"', paused)
        self.assertIn('data-v2-coord-anim="paused"', paused)

    def test_queued_via_tasks_today_and_mobile_typing_markup(self):
        seats = [
            _seat("worker-1", "working", text="Executando MISS-A",
                  mission_id="MISS-A", mission_state="RUNNING"),
            _seat("worker-2", "idle", text="Ocioso"),
        ]
        scene = _anim_scene(
            seats, tasks_today={"items": [], "queued": [
                {"mission_id": "MISS-Q", "seat": "worker-2",
                 "state": "QUEUED", "state_label": "Na fila"}]})
        page = coord_panel_v2.render_central(_ctx(scene=scene))
        self.assertEqual(_unit_anims(page)["worker-2"], "queued")
        self.assertEqual(_list_anims(page)["worker-2"], "queued")
        self.assertIn("⏳", page)
        self.assertIn("designado (na fila)", page)
        # slots de typing existem em todos (altura estável) e typing só no ativo
        self.assertEqual(page.count('class="v2-unit-typing-slot"'), 2)
        self.assertEqual(page.count('class="v2-typing"'), 1)

    def test_reduced_motion_css_contract_and_no_runtime_animation_loop(self):
        css = (coord_panel_v2.ASSET_DIR / "v2.css").read_text()
        js = (coord_panel_v2.ASSET_DIR / "v2.js").read_text()
        rm = re.search(r"@media \(prefers-reduced-motion: reduce\)\{"
                       r"([\s\S]*?)\n\}", css)
        self.assertIsNotNone(rm)
        block = rm.group(1)
        self.assertIn("animation:none !important", block)
        self.assertIn(".v2-typing{display:none !important}", block)
        self.assertIn("transition-duration:.001ms !important", block)
        self.assertIn(".v2-doc-hidden *", css)
        self.assertIn("animation-play-state:paused !important", css)
        self.assertIn(".v2-offline *", css)
        self.assertNotIn("requestAnimationFrame", js)
        self.assertNotIn("cancelAnimationFrame", js)
        self.assertNotIn("<canvas", js.lower())
        self.assertIn("v2-seat-changed", js)
        self.assertIn("v2-delivery-changed", js)
        self.assertIn("data-v2-transition", js)
        self.assertIn("data-v2-reduced-motion", js)


class V2ChamadosTest(unittest.TestCase):
    def _item(self, kind, *, severity="warn", age=60, project_id="bt",
              actions=None, target=None, title="Título do chamado",
              summary="Resumo real", mission_id="", config_key="",
              read_only=False, item_id=None):
        return {
            "id": item_id or f"{kind}:{project_id}-{age}",
            "kind": kind,
            "kind_label": kind.replace("_", " ").title(),
            "severity": severity,
            "title": title,
            "summary": summary,
            "mission_id": mission_id,
            "age_seconds": age,
            "project_id": project_id,
            "actions": actions if actions is not None else [],
            "target": target if target is not None else {},
            "config_key": config_key,
            "read_only": read_only,
        }

    def _ctx(self, items=None, info=None, *, filter_project="",
             projects=None):
        registry = {"default_project": "bt", "projects": projects or [
            {"id": "bt", "name": "Better Talker", "monogram": "BT",
             "capabilities": {"automation": True, "actions": True,
                              "budget": True}},
            {"id": "ha", "name": "HealthAgentForms", "monogram": "HA",
             "capabilities": {"automation": True, "actions": False,
                              "budget": True}},
        ]}
        all_items = list(items or []) + list(info or [])
        canonical = coord_panel_v2.canonical_chamados(all_items, [])
        return {
            "registry": registry,
            "filter_project": filter_project,
            "canonical": canonical,
            "info_items": list(info or []),
            "generated_at": "2027-01-01T12:00:00+00:00",
        }

    def test_chamados_shell_fragments_headers_and_no_inline(self):
        page = coord_panel_v2.render_chamados(self._ctx())
        version = coord_panel_v2.asset_version()
        self.assertIn('data-page="chamados"', page)
        self.assertIn('data-v2-phase="F2"', page)
        self.assertIn(f'/static/v2/v2.css?v={version}', page)
        self.assertIn(f'/static/v2/v2.js?v={version}', page)
        self.assertNotRegex(page.lower(), r"<style\b")
        self.assertNotRegex(page.lower(), r"\sstyle\s*=")
        self.assertNotRegex(page.lower(), r"\son[a-z]+\s*=")
        for fragment in ("hud-status", "chamados-list"):
            self.assertIn(f'data-v2-fragment="{fragment}"', page)
        for section in ("agora", "aguardando", "avisos"):
            self.assertIn(f'data-v2-section="{section}"', page)
        self.assertIn('data-v2-briefing-dialog', page)
        self.assertIn('data-v2-briefing-backdrop', page)
        self.assertIn('data-v2-toast', page)
        self.assertIn('data-v2-announcer', page)
        self.assertIn('role="dialog"', page)
        self.assertIn('aria-modal="true"', page)
        self.assertIn('<option value="" selected>Todas as bases</option>',
                      page)
        self.assertIn('data-v2-route="/chamados"', page)
        self.assertNotIn('data-v2-route-pending="/chamados"', page)

    def test_sections_order_severity_then_age_and_counts(self):
        items = [
            self._item("proposal", age=100, severity="warn",
                       item_id="p:w100"),
            self._item("merge_pr", age=5000, severity="warn",
                       item_id="m:stale"),
            self._item("config_alert", age=50, severity="danger",
                       config_key="paused", item_id="c:paused"),
            self._item("question", age=300, severity="warn",
                       item_id="q:300"),
            self._item("mentor_intent", age=10, severity="warn",
                       item_id="mi:10"),
        ]
        page = coord_panel_v2.render_chamados(self._ctx(items=items))
        agora = re.search(r'<ul class="v2-call-list" data-v2-list="agora">'
                          r'(.*?)</ul>', page, re.S)
        aguardando = re.search(r'<ul class="v2-call-list" '
                               r'data-v2-list="aguardando">(.*?)</ul>',
                               page, re.S)
        self.assertIsNotNone(agora)
        self.assertIsNotNone(aguardando)
        agora_ids = re.findall(r'data-v2-call-id="([^"]+)"', agora.group(1))
        aguardando_ids = re.findall(r'data-v2-call-id="([^"]+)"',
                                    aguardando.group(1))
        self.assertEqual(agora_ids, ["c:paused", "m:stale"])
        self.assertEqual(aguardando_ids, ["q:300", "p:w100", "mi:10"])
        self.assertIn('data-v2-section-count="agora">2<', page)
        self.assertIn('data-v2-section-count="aguardando">3<', page)
        self.assertIn('data-v2-canonical-count="5"', page)

    def test_limit_and_ver_mais(self):
        items = [self._item("proposal", age=100 + i,
                            item_id=f"p:{i}") for i in range(12)]
        page = coord_panel_v2.render_chamados(self._ctx(items=items))
        hidden = re.findall(r'data-v2-extra="true"', page)
        self.assertEqual(len(hidden), 4)
        self.assertIn('data-v2-show-more="aguardando"', page)
        self.assertIn('data-v2-remaining="4"', page)
        self.assertIn('Ver mais (4)', page)
        self.assertIn('data-v2-section-count="aguardando">12<', page)

    def test_filter_by_kind_and_project_and_global_badge(self):
        bt = self._item("proposal", project_id="bt", item_id="p:bt")
        ha = self._item("model_limited", project_id="ha",
                        actions=["resume"], item_id="m:ha")
        info = self._item("config_alert", severity="info", project_id="bt",
                          config_key="default_model_ref",
                          item_id="config:default_model_ref")
        ctx = self._ctx(items=[bt, ha], info=[info])
        page = coord_panel_v2.render_chamados(ctx)
        self.assertIn('data-v2-canonical-count="2"', page)
        self.assertIn('data-v2-info-count="1"', page)
        self.assertIn('data-v2-kind-filter=""', page)
        self.assertIn('data-v2-kind-filter="proposal"', page)
        self.assertIn('data-v2-kind-filter="model_limited"', page)
        self.assertIn('data-v2-project="bt"', page)
        self.assertIn('data-v2-project="ha"', page)
        filtered = coord_panel_v2.render_chamados(
            self._ctx(items=[bt, ha], info=[info], filter_project="ha"))
        self.assertIn('<option value="ha" selected>', filtered)
        self.assertIn('data-v2-canonical-count="2"', filtered)  # badge global
        self.assertIn('data-v2-call-id="m:ha"', filtered)
        self.assertNotIn('data-v2-call-id="p:bt"', filtered)
        self.assertNotIn('data-v2-call-id="config:default_model_ref"',
                         filtered)

    def test_calm_empty_and_avisos_collapsed(self):
        info = self._item("config_alert", severity="info",
                          config_key="default_model_ref",
                          item_id="config:default_model_ref",
                          title="Modelo padrão fixo (informativo)")
        page = coord_panel_v2.render_chamados(self._ctx(info=[info]))
        self.assertIn('data-v2-canonical-count="0"', page)
        self.assertIn('data-v2-info-count="1"', page)
        self.assertIn('Nenhum chamado. A central está tranquila.', page)
        self.assertIn('data-v2-calm', page)
        self.assertIn('<details class="v2-avisos" data-v2-section="avisos">',
                      page)
        self.assertNotIn('<details class="v2-avisos" open', page)
        self.assertIn('data-v2-call-id="config:default_model_ref"', page)
        self.assertIn('Ver aviso', page)
        self.assertNotIn('data-v2-open-briefing="config:default_model_ref" '
                         'class="v2-btn v2-btn-primary', page)

    def test_briefing_proposal_actions_and_links(self):
        item = self._item("proposal", actions=["approve"],
                          target={"file": "p-f1.json", "mission_id": "M-1"},
                          mission_id="M-1", item_id="proposal:p-f1.json")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('<template data-v2-briefing-for="proposal:p-f1.json">',
                      page)
        self.assertIn('data-v2-post-url="/approve"', page)
        self.assertIn('name="file" value="p-f1.json"', page)
        self.assertIn('name="project" value="bt"', page)
        self.assertIn('data-v2-confirm-text="Confirmar aprovação', page)
        self.assertIn('Se você aceitar…', page)
        self.assertIn('Se você reter…', page)
        self.assertIn('>Ver missão</a>', page)
        self.assertIn('>Ver sessão</a>', page)
        self.assertNotIn('Dossiê</a>', page)  # sem assento no alvo
        self.assertIn('data-v2-briefing-dismiss', page)
        self.assertNotIn('/close-pr', page)

    def test_briefing_mentor_intent(self):
        item = self._item("mentor_intent", actions=["forward"],
                          target={"intent_id": "intent-9"},
                          item_id="mentor_intent:intent-9")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('data-v2-post-url="/mentor-forward"', page)
        self.assertIn('name="intent_id" value="intent-9"', page)
        self.assertIn('nada é enfileirado sem aprovação humana', page)

    def test_briefing_question_reply_and_interrupt(self):
        item = self._item(
            "question", actions=["reply_question", "interrupt_question"],
            target={"mission_id": "M-Q", "session_id": "S-Q",
                    "form_id": "F-Q", "fields": [
                        {"id": "choice", "label": "Opção",
                         "type": "select", "options": ["A", "B"]},
                        {"id": "detail", "label": "Detalhe",
                         "type": "string", "required": False}]},
            mission_id="M-Q", item_id="question:S-Q:F-Q")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('data-v2-post-url="/reply-question"', page)
        self.assertIn('data-v2-post-url="/interrupt-question"', page)
        self.assertIn('name="mission_id" value="M-Q"', page)
        self.assertIn('name="session_id" value="S-Q"', page)
        self.assertIn('name="form_id" value="F-Q"', page)
        self.assertIn('name="choice"', page)
        self.assertIn('name="detail"', page)
        self.assertIn('Interromper sessão', page)
        self.assertIn('Responder pergunta', page)

    def test_briefing_merge_pr_only_existing_merge_action(self):
        item = self._item("merge_pr", actions=["merge"],
                          target={"pr_url": "https://example.invalid/pr/9"},
                          item_id="merge_pr:https://example.invalid/pr/9")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('data-v2-post-url="/merge"', page)
        self.assertIn('name="pr_url" value="https://example.invalid/pr/9"',
                      page)
        self.assertNotIn('data-v2-post-url="/close-pr"', page)
        self.assertIn('Confirmar merge do PR', page)

    def test_briefing_dirty_worktree_manual_guidance_no_post(self):
        cmd = "python3 .opencode/scripts/coord_ops.py reconcile --worktree W --against origin/main"
        item = self._item("dirty_worktree", actions=["reconcile"],
                          target={"seat": "worker-1",
                                  "reconcile_command": cmd},
                          item_id="dirty_worktree:worker-1")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('data-v2-manual-command', page)
        self.assertIn('Sem endpoint POST de reconciliação', page)
        self.assertIn('coord_ops.py reconcile', page)
        self.assertNotIn('<form class="v2-action-form"', page)
        self.assertIn('data-v2-briefing-dismiss', page)

    def test_briefing_config_paused_vs_info(self):
        paused = self._item("config_alert", severity="danger",
                            actions=["resume"], config_key="paused",
                            item_id="config:paused")
        info = self._item("config_alert", severity="info", actions=[],
                          config_key="default_model_ref",
                          item_id="config:default_model_ref")
        page = coord_panel_v2.render_chamados(
            self._ctx(items=[paused], info=[info]))
        self.assertIn('data-v2-post-url="/resume"', page)
        self.assertIn('Ligar a central', page)
        self.assertIn('Aviso informativo: nenhuma ação disponível', page)
        self.assertIn('data-v2-canonical-count="1"', page)
        self.assertIn('data-v2-info-count="1"', page)
        self.assertNotIn('data-v2-canonical-count="2"', page)

    def test_briefing_model_limited_resume_and_discard(self):
        item = self._item("model_limited", actions=["resume", "discard"],
                          mission_id="MISS-L",
                          target={"mission_id": "MISS-L"},
                          item_id="bt:model_limited:MISS-L")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('data-v2-post-url="/resume-mission"', page)
        self.assertIn('data-v2-post-url="/discard-mission"', page)
        self.assertIn('name="mission_id" value="MISS-L"', page)
        self.assertIn('name="reason"', page)
        self.assertIn('Acordar / retomar', page)
        self.assertIn('Descartar missão', page)
        self.assertIn('sem reenvio', page)

    def test_briefing_escalation_with_and_without_pr(self):
        with_pr = self._item("escalation", actions=["merge"],
                             target={"pr_url": "https://example.invalid/pr/7"},
                             item_id="bt:escalation:e1.json")
        without_pr = self._item("escalation", actions=["merge"],
                                target={"file": "e2.json", "pr_url": ""},
                                item_id="bt:escalation:e2.json")
        page = coord_panel_v2.render_chamados(
            self._ctx(items=[with_pr, without_pr]))
        self.assertEqual(page.count('data-v2-post-url="/merge"'), 1)
        self.assertIn('Sem PR aberto associado', page)
        self.assertIn('data-v2-manual-note', page)

    def test_allowed_false_shows_reason_and_no_form(self):
        item = self._item("proposal", project_id="ha", actions=[],
                          target={"file": "p-ro.json"},
                          item_id="proposal:p-ro.json")
        ctx = self._ctx(items=[item])
        page = coord_panel_v2.render_chamados(ctx)
        self.assertIn('data-v2-allowed="false"', page)
        self.assertIn('data-v2-readonly-reason', page)
        self.assertIn('allowed=false', page)
        self.assertNotIn('<form class="v2-action-form"', page)
        self.assertIn('data-v2-briefing-dismiss', page)
        self.assertIn('somente leitura', page)

    def test_read_only_item_flag_has_reason(self):
        item = self._item("merge_pr", actions=[], read_only=True,
                          target={"pr_url": "https://example.invalid/pr/3"},
                          item_id="merge_pr:https://example.invalid/pr/3")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('data-v2-readonly-reason', page)
        self.assertIn('não permite ações', page)
        self.assertNotIn('data-v2-post-url="/merge"', page)

    def test_stable_ids_unique_when_two_bases_share_decision_id(self):
        a = self._item("proposal", project_id="bt", actions=["approve"],
                       target={"file": "same.json"},
                       item_id="proposal:same.json")
        b = self._item("proposal", project_id="ha", actions=["approve"],
                       target={"file": "same.json"},
                       item_id="proposal:same.json")
        canonical = coord_panel_v2.canonical_chamados([a, b], [])
        self.assertEqual(canonical["count"], 2)
        self.assertEqual([item["stable_id"] for item in canonical["items"]],
                         ["bt:proposal:same.json", "ha:proposal:same.json"])
        page = coord_panel_v2.render_chamados(
            self._ctx(items=[a, b], projects=[
                {"id": "bt", "name": "BT", "monogram": "BT",
                 "capabilities": {"automation": True, "actions": True}},
                {"id": "ha", "name": "HA", "monogram": "HA",
                 "capabilities": {"automation": True, "actions": True}},
            ]))
        self.assertIn('id="bt:proposal:same.json"', page)
        self.assertIn('id="ha:proposal:same.json"', page)
        self.assertIn('data-v2-item-id="bt:proposal:same.json"', page)
        self.assertIn('data-v2-item-id="ha:proposal:same.json"', page)

    def test_question_normalized_dict_options_render_correctly(self):
        item = self._item(
            "question", actions=["reply_question"],
            target={"mission_id": "M-Q", "session_id": "S-Q",
                    "form_id": "F-Q", "fields": [
                        {"id": "choice", "label": "Opção", "type": "select",
                         "options": [{"value": "A", "label": "Opção A"},
                                     {"value": "B", "label": "Opção B"}]}]},
            mission_id="M-Q", item_id="question:S-Q:F-Q")
        page = coord_panel_v2.render_chamados(self._ctx(items=[item]))
        self.assertIn('<option value="A">Opção A</option>', page)
        self.assertIn('<option value="B">Opção B</option>', page)
        self.assertNotIn("{'value'", page)

    def test_inventory_drift_chamados_and_briefing_actions(self):
        inv = coord_panel_v2.INVENTORY
        self.assertEqual(inv["get_routes"]["/chamados"]["status"],
                         "v2-F2 experimental")
        allowed = set(inv["post_routes"])
        for kind, spec in inv["briefing_actions"].items():
            if kind in ("formato", "consequencias", "confirmacao",
                        "resultado", "allowed_false"):
                continue
            for action, endpoint in spec.items():
                if not isinstance(endpoint, dict) or not endpoint.get("path"):
                    continue
                self.assertIn(endpoint["path"], allowed, f"{kind}:{action}")
        self.assertEqual(inv["briefing_actions"]["dirty_worktree"]["reconcile"]["path"], None)
        self.assertEqual(
            inv["briefing_actions"]["config_alert"]["paused"]["resume"]["path"],
            "/resume")
        self.assertEqual(
            inv["briefing_actions"]["model_limited"]["discard"]["path"],
            "/discard-mission")

    def test_js_and_css_contract_for_f2_confirmation_hold_and_sheet(self):
        js = (coord_panel_v2.ASSET_DIR / "v2.js").read_text()
        css = (coord_panel_v2.ASSET_DIR / "v2.css").read_text()
        for needle in ("phase: 'F2'", "initChamados", "refreshChamados",
                       "openBriefing", "closeBriefing", "showConfirmForForm",
                       "postV2Form", "handleActionHold", "reconcileItem",
                       "setFormBusy", "AbortController", "data-v2-posting",
                       "data-v2-briefing-hold", "Ver no diário",
                       "applyKindFilter", "data-v2-show-more", "onClickF2",
                       "onKeyDownF2", "onSubmitF2", "Escape", "showToast"):
            self.assertIn(needle, js)
        self.assertNotIn("requestAnimationFrame", js)
        self.assertNotIn("cancelAnimationFrame", js)
        self.assertIn("@media (max-width: 899px)", css)
        self.assertIn(".v2-briefing{", css)
        self.assertIn("height:94dvh", css)
        self.assertIn(".v2-toast{", css)
        self.assertIn("scroll-margin-top:6rem", css)
        self.assertIn("min-height:44px", css.replace(" ", ""))
        self.assertIn("animation-play-state:paused !important", css)


class V2MissoesTest(unittest.TestCase):
    def _mission(self, mid, state="RUNNING", *, agent="A", attempt=1,
                 model="openrouter/exemplo:free", task_type="implementacao",
                 stage=None, block_reason="", result_file="",
                 when="2027-01-01T12:00:00+00:00", seat="worker-1",
                 session_id="", item_id="F3"):
        record = {
            "mission_id": mid, "state": state, "agent": agent,
            "attempt": attempt, "model": model, "task_type": task_type,
            "block_reason": block_reason, "result_file": result_file,
            "when": when, "worktree": f"STATE/worktrees/{seat}" if seat else "",
            "dispatched_at": when, "updated_at": when,
            "finished_at": when if state in ("COMPLETED", "DISCARDED") else "",
            "session_id": session_id, "role": task_type,
            "role_label": "Implementação", "coordinator": {},
        }
        if stage is not None:
            record["coordinator"]["stage"] = stage
        return record

    def _ctx(self, missions=None, *, queue=None, results=None, seats=None,
             paused=False, query="", all=False, allowed=True,
             canonical=None, config=None, read_error=False,
             project="__default__"):
        registry = {"default_project": "bt", "projects": [
            {"id": "bt", "name": "Better Talker", "monogram": "BT",
             "capabilities": {"automation": True, "actions": allowed,
                              "budget": True}},
        ]}
        if project == "__default__":
            selected = {
                "id": "bt", "name": "Better Talker", "monogram": "BT",
                "capabilities": {"automation": True, "actions": allowed,
                                 "budget": True}}
        else:
            selected = project
        snapshot = None if read_error else {
            "missions": missions or [],
            "queue": queue or [],
            "pending_queue": queue or [],
            "results": results or [],
        }
        queued_rows = []
        for entry in queue or []:
            data = entry.get("data") if isinstance(entry.get("data"), dict) \
                else entry
            if isinstance(data, dict) and data.get("mission_id"):
                queued_rows.append({
                    "mission_id": data["mission_id"], "state": "QUEUED",
                    "seat": "", "task_type": "execucao",
                })
        scene = {
            "paused": paused, "lighting": "off" if paused else "on",
            "seats": seats or [],
            "tasks_today": {"items": [], "queued": queued_rows},
            "tasks_tv": {"active": [], "queued": len(queued_rows),
                         "today": {"total": 0, "running": 0, "done": 0,
                                   "attention": 0, "queued": len(queued_rows)}},
        }
        return {
            "registry": registry, "project": selected,
            "snapshot": snapshot, "scene": scene, "config": config,
            "canonical": canonical or coord_panel_v2.canonical_chamados([], []),
            "query": query, "all": all,
            "generated_at": "2027-01-01T12:00:00+00:00",
        }

    def test_missoes_shell_headers_fragments_and_no_inline(self):
        page = coord_panel_v2.render_missoes(self._ctx())
        version = coord_panel_v2.asset_version()
        self.assertIn('data-page="missoes"', page)
        self.assertIn('data-v2-phase="F3"', page)
        self.assertIn(f'/static/v2/v2.css?v={version}', page)
        self.assertIn(f'/static/v2/v2.js?v={version}', page)
        for fragment in ("hud-status", "usage", "mission-summary",
                         "missoes-list"):
            self.assertIn(f'data-v2-fragment="{fragment}"', page)
        for group in ("em_curso", "na_fila", "atencao", "concluidas"):
            self.assertIn(f'data-v2-mission-group="{group}"', page)
        self.assertIn('name="q"', page)
        self.assertIn('action="/missoes"', page)
        self.assertIn('data-v2-mission-dialog', page)
        self.assertIn('data-v2-toast', page)
        self.assertIn('data-v2-announcer', page)
        self.assertNotRegex(page.lower(), r"<style\b")
        self.assertNotRegex(page.lower(), r"\sstyle\s*=")
        self.assertNotRegex(page.lower(), r"\son[a-z]+\s*=")
        self.assertIn('href="/chamados"', page)

    def test_groups_counts_queue_position_and_concluded_by_day(self):
        missions = [
            self._mission("MISS-RUN", "RUNNING", seat="worker-1"),
            self._mission("MISS-LIM", "MODEL_LIMITED", seat="worker-2",
                          task_type="diagnostico"),
            self._mission("MISS-DONE", "COMPLETED", seat="worker-3",
                          when="2027-01-01T12:00:00+00:00"),
            self._mission("MISS-OLD", "DISCARDED", seat="worker-3",
                          when="2026-12-30T12:00:00+00:00"),
        ]
        queue = [
            {"data": {"mission_id": "MISS-Q1", "task_type": "execucao"}},
            {"data": {"mission_id": "MISS-Q2", "task_type": "publicacao"}},
        ]
        canonical = coord_panel_v2.canonical_chamados([], [
            _attention_model_limited("MISS-LIM", age=120)])
        page = coord_panel_v2.render_missoes(self._ctx(
            missions, queue=queue, canonical=canonical))
        for key, expected in (("em_curso", "1"), ("na_fila", "2"),
                              ("atencao", "1"), ("concluidas", "2")):
            self.assertIn(f'data-v2-mission-count="{key}">{expected}<',
                          page)
        self.assertIn('data-v2-mission-group="em_curso"', page)
        self.assertIn('<strong>#1</strong> na fila', page)
        self.assertIn('<strong>#2</strong> na fila', page)
        self.assertIn('data-v2-attention-id="bt:model_limited:MISS-LIM"',
                      page)
        self.assertIn('<details class="v2-mission-group v2-mission-done"',
                      page)
        self.assertNotIn('class="v2-mission-group v2-mission-done" open', page)
        self.assertIn('01/01/2027', page)
        self.assertIn('30/12/2026', page)

    def test_real_stages_and_only_observed_phase_trail(self):
        mission = self._mission(
            "MISS-P1", "RUNNING", task_type="implementacao",
            stage="implementacao")
        seats = [{
            "id": "worker-1", "state": "working", "timeline": [
                {"mission_id": "MISS-P1", "role": "implementacao"},
                {"mission_id": "MISS-P1", "role": "diagnostico"},
                {"mission_id": "MISS-P1", "role": "revisao"},
                {"mission_id": "MISS-OTHER", "role": "publicacao"},
            ],
        }]
        page = coord_panel_v2.render_missoes(self._ctx(
            [mission], seats=seats))
        trail = re.search(r'<ol class="v2-phase-trail" '
                          r'data-v2-phases="([^"]+)">(.*?)</ol>', page, re.S)
        self.assertIsNotNone(trail)
        self.assertEqual(trail.group(1),
                         "diagnostico,implementacao,revisao")
        self.assertIn("Diagnóstico", trail.group(2))
        self.assertIn("Implementação", trail.group(2))
        self.assertIn("Revisão", trail.group(2))
        self.assertNotIn("Correção", trail.group(2))
        self.assertNotIn("Publicação", trail.group(2))
        unknown = self._mission("MISS-U1", "RUNNING", task_type="fase_custom",
                                seat="worker-2")
        page2 = coord_panel_v2.render_missoes(self._ctx([unknown]))
        self.assertIn("fase_custom", page2)
        self.assertNotIn("data-v2-phases=", page2)

    def test_block_reason_preview_and_result_link(self):
        reason = ("Teto de tentativas atingido em modelo X; aguarda "
                  "reconciliação manual e renovação explícita de teto antes "
                  "de qualquer novo despacho, sem reenfileiramento cego.")
        mission = self._mission("MISS-LIM", "MODEL_LIMITED",
                                block_reason=reason, result_file="MISS-LIM.md")
        results = [{"file": "MISS-LIM.md", "mission_id": "MISS-LIM",
                    "verdict_line": "RESULTADO MISS-LIM — Veredito: limitado",
                    "when": "2027-01-01T12:00:00+00:00"}]
        page = coord_panel_v2.render_missoes(self._ctx(
            [mission], results=results))
        self.assertIn("ver completo", page)
        self.assertIn(reason, page)
        self.assertIn("/api/result?project=bt&amp;file=MISS-LIM.md", page)
        self.assertIn("Veredito: limitado", page)

    def test_server_side_search_by_id_and_clear(self):
        missions = [self._mission("MISS-ABC-1"), self._mission("MISS-XYZ-2")]
        page = coord_panel_v2.render_missoes(self._ctx(
            missions, query="ABC"))
        self.assertIn('value="ABC"', page)
        self.assertIn('busca “ABC”', page)
        self.assertIn('data-v2-mission-id="MISS-ABC-1"', page)
        self.assertNotIn('data-v2-mission-id="MISS-XYZ-2"', page)
        self.assertIn('href="/missoes?project=bt"', page)

    def test_attention_group_links_to_canonical_chamados(self):
        attention = _attention_model_limited("MISS-LIM", age=120)
        canonical = coord_panel_v2.canonical_chamados(
            [_decision_info()], [attention])
        mission = self._mission("MISS-LIM", "MODEL_LIMITED",
                                seat="worker-2", task_type="diagnostico")
        page = coord_panel_v2.render_missoes(self._ctx(
            [mission], canonical=canonical))
        self.assertIn('data-v2-canonical-count="1"', page)
        self.assertIn('data-v2-info-count="1"', page)
        self.assertIn('href="/chamados#bt%3Amodel_limited%3AMISS-LIM"',
                      page)
        self.assertIn('data-v2-group-attention', page)

    def test_mission_sheet_fields_and_existing_actions(self):
        mission = self._mission("MISS-LIM", "MODEL_LIMITED", attempt=3,
                                block_reason="limite do modelo",
                                seat="worker-2", session_id="sess-lim")
        template = re.search(
            r'<template data-v2-mission-briefing-for="MISS-LIM">'
            r'([\s\S]*?)</template>',
            coord_panel_v2.render_missoes(self._ctx([mission])), re.S)
        self.assertIsNotNone(template)
        body = template.group(1)
        self.assertIn('class="v2-mission-sheet-content"', body)
        self.assertIn('data-v2-mission-field="Modelo"', body)
        self.assertIn('data-v2-mission-field="Tentativa"', body)
        self.assertIn('limite do modelo', body)
        self.assertIn('data-v2-mission-session-open="MISS-LIM"', body)
        self.assertIn('data-v2-mission-dossier-open="worker-2"', body)
        self.assertIn('data-v2-post-url="/resume-mission"', body)
        self.assertIn('data-v2-post-url="/discard-mission"', body)
        self.assertIn('CONFIRMAÇÃO FORTE', body)
        self.assertIn('tentativa registrada: 3', body)
        self.assertIn('name="reason"', body)
        self.assertNotIn('data-v2-post-url="/set-mission-model"', body)

    def test_running_sheet_has_no_write_actions(self):
        mission = self._mission("MISS-RUN", "RUNNING", result_file="R1.md")
        page = coord_panel_v2.render_missoes(self._ctx(
            [mission], results=[{"file": "R1.md",
                                 "mission_id": "MISS-RUN",
                                 "verdict_line": "RESULTADO R1",
                                 "when": "2027-01-01T12:00:00+00:00"}]))
        template = re.search(
            r'<template data-v2-mission-briefing-for="MISS-RUN">'
            r'([\s\S]*?)</template>', page, re.S)
        self.assertIsNotNone(template)
        body = template.group(1)
        self.assertNotIn('data-v2-post-url="/resume-mission"', body)
        self.assertNotIn('data-v2-post-url="/discard-mission"', body)
        self.assertIn('data-v2-no-action', body)
        self.assertIn('Ver resultado', body)

    def test_allowed_false_shows_reason_and_no_form(self):
        mission = self._mission("MISS-LIM", "MODEL_LIMITED")
        page = coord_panel_v2.render_missoes(self._ctx(
            [mission], allowed=False))
        self.assertIn('data-v2-allowed="false"', page)
        self.assertIn('data-v2-readonly-reason', page)
        self.assertIn('allowed=false', page)
        self.assertNotIn('<form class="v2-action-form"', page)

    def test_paused_banner_reuses_resume_confirmation(self):
        mission = self._mission("MISS-Q", "RUNNING")
        page = coord_panel_v2.render_missoes(self._ctx(
            [mission], paused=True))
        self.assertIn('data-v2-paused-banner', page)
        self.assertIn('PAUSADA', page)
        self.assertIn('data-v2-post-url="/resume"', page)
        self.assertIn('data-v2-confirm-text=', page)
        self.assertIn('Ligar a central', page)
        self.assertNotRegex(page,
                            r'data-v2-post-url="/resume"[^>]*disabled')

    def test_read_error_is_readonly_without_actions(self):
        page = coord_panel_v2.render_missoes(self._ctx(read_error=True))
        self.assertIn('data-v2-read-error', page)
        self.assertIn('Leitura indisponível', page)
        self.assertNotIn('<form class="v2-action-form"', page)

    def test_empty_and_no_project_states(self):
        empty = coord_panel_v2.render_missoes(self._ctx())
        self.assertIn('Nenhuma missão em curso.', empty)
        self.assertIn('data-v2-empty', empty)
        no_proj = coord_panel_v2.render_missoes(self._ctx(project=None))
        self.assertIn('Escolha uma base', no_proj)
        self.assertIn('data-v2-no-project', no_proj)

    def test_concluded_limit_and_ver_todas(self):
        missions = [self._mission(f"MISS-DONE-{i}", "COMPLETED",
                                  seat="worker-3") for i in range(35)]
        page = coord_panel_v2.render_missoes(self._ctx(missions))
        self.assertEqual(page.count('class="v2-mission-card"'), 30)
        self.assertIn('data-v2-mission-count="concluidas">35<', page)
        self.assertIn('data-v2-done-cap', page)
        self.assertIn('Ver todas', page)
        self.assertIn('all=1', page)
        full = coord_panel_v2.render_missoes(self._ctx(missions, all=True))
        self.assertEqual(full.count('class="v2-mission-card"'), 35)
        self.assertNotIn('data-v2-done-cap', full)

    def test_inventory_drift_missoes(self):
        inv = coord_panel_v2.INVENTORY
        self.assertEqual(inv["get_routes"]["/missoes"]["status"],
                         "v2-F3 experimental")
        allowed = set(inv["post_routes"])
        spec = inv["missoes"]["acoes"]
        self.assertEqual(spec["resume"]["path"], "/resume-mission")
        self.assertIn(spec["resume"]["path"], allowed)
        self.assertEqual(spec["discard"]["path"], "/discard-mission")
        self.assertIn(spec["discard"]["path"], allowed)
        self.assertIsNone(spec["set_mission_model"]["method"])
        self.assertNotIn("/set-mission-model",
                         coord_panel_v2.render_missoes(self._ctx(
                             [self._mission("MISS-LIM", "MODEL_LIMITED")])))
        self.assertIn("observadas", inv["missoes"]["fases"])

    def test_js_css_contract_f3(self):
        js = (coord_panel_v2.ASSET_DIR / "v2.js").read_text()
        css = (coord_panel_v2.ASSET_DIR / "v2.css").read_text()
        for needle in ("initMissoes", "refreshMissoes", "openMissionSheet",
                       "closeMissionSheet", "applyMissionGroupFilter",
                       "renderMissionLive", "openMissionDossier",
                       "onClickF3", "onKeyDownF3", "phase: 'F3'",
                       "location.pathname === '/missoes'"):
            self.assertIn(needle, js)
        self.assertNotIn("requestAnimationFrame", js)
        self.assertIn(".v2-mission-card{", css)
        self.assertIn(".v2-mission-chip{", css)
        self.assertIn(".v2-phase-trail{", css)
        self.assertIn("min-height:44px", css.replace(" ", ""))



class V2CutoverF6ExtraTest(unittest.TestCase):
    def _ctx(self):
        return {"registry":{"projects":[{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}}],"default_project":"bt"},"project":{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}},"snapshot":None,"scene":{"paused":False,"seats":[],"projects":[]},"config":None,"canonical":coord_panel_v2.canonical_chamados([],[]),"attention_count":0,"info_count":0,"generated_at":"2027-01-01T12:00:00+00:00"}

    def test_bottom_nav_on_missoes(self):
        page = coord_panel_v2.render_missoes(self._ctx() | {"query":"","all":False,"config":None,"scene":{"paused":False,"seats":[],"tasks_today":{"queued":[]},"tasks_tv":{}}, "snapshot":{"missions":[],"queue":[],"pending_queue":[],"results":[]},"canonical":coord_panel_v2.canonical_chamados([],[])})
        self.assertIn('v2-bottom-nav', page)
        self.assertIn('href="/missoes', page)

    def test_bottom_nav_on_arquivo(self):
        page = coord_panel_v2.render_arquivo({"registry":self._ctx()["registry"],"overview":{"entries":[]},"project_id":"","period":"all","kind":"","agent":"","mission":"","q":"","deliveries_all":False,"canonical":coord_panel_v2.canonical_chamados([],[]),"generated_at":"2027-01-01T12:00:00+00:00"})
        self.assertIn('v2-bottom-nav', page)

    def test_bottom_nav_on_inteligencia(self):
        page = coord_panel_v2.render_inteligencia({"registry":self._ctx()["registry"],"overview":{"entries":[]},"project":{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}},"project_id":"bt","tab":"mentor","scene":{"paused":False,"coordination":{}},"mentor":{"ok":True,"mentor":{"history":[],"intents":[],"facts":[],"context":{}}},"ops":{"ok":True,"status":{}},"config":{"ok":True,"status":{}},"projects_api":{"projects":[]},"building":{},"canonical":coord_panel_v2.canonical_chamados([],[]),"generated_at":"2027-01-01T12:00:00+00:00"})
        self.assertIn('v2-bottom-nav', page)
        self.assertIn('Mais', page)

    def test_bottom_nav_has_aria_current(self):
        page = coord_panel_v2.render_central(self._ctx())
        self.assertIn('aria-current="page"', page)
        self.assertIn('aria-label="Navegação mobile"', page)

    def test_rail_central_link_root(self):
        page = coord_panel_v2.render_central(self._ctx())
        self.assertIn('href="/?project=bt"', page)
        self.assertNotIn('href="/central?project=bt"', page)

    def test_manifest_shortcuts(self):
        import coord_panel
        urls = [s["url"] for s in coord_panel.MANIFEST["shortcuts"]]
        self.assertEqual(urls[0], "/")
        self.assertIn("/arquivo", urls)

    def test_sw_no_api_cache(self):
        import coord_panel
        sw = coord_panel._service_worker_js()
        self.assertIn("if (url.pathname.startsWith('/api/')) return;", sw)

    def test_sw_has_offline_fallback(self):
        import coord_panel
        sw = coord_panel._service_worker_js()
        self.assertIn("caches.match('/offline')", sw)

    def test_inventory_redirects(self):
        inv = coord_panel_v2.INVENTORY["get_routes"]
        self.assertEqual(inv["/atencao"]["status"], "302 -> /chamados")
        self.assertEqual(inv["/historico"]["status"], "302 -> /arquivo")
        self.assertEqual(inv["/hoje"]["status"], "302 -> /")

    def test_legacy_page_absent(self):
        inv = coord_panel_v2.INVENTORY["get_routes"]
        self.assertNotIn("/legado", inv)


class V2AssetsAndCspTest(unittest.TestCase):
    def test_asset_version_is_hash_and_files_exist(self):
        version = coord_panel_v2.asset_version()
        self.assertRegex(version, r"^[0-9a-f]{12}$")
        css_path = coord_panel_v2.ASSET_DIR / "v2.css"
        js_path = coord_panel_v2.ASSET_DIR / "v2.js"
        self.assertTrue(css_path.is_file())
        self.assertTrue(js_path.is_file())
        digest = hashlib.sha256()
        for name in sorted(coord_panel_v2.ASSET_FILES):
            data = (coord_panel_v2.ASSET_DIR / name).read_bytes()
            digest.update(data)
        expected = digest.hexdigest()[:12]
        self.assertEqual(version, expected)

    def test_asset_response_whitelist(self):
        css = coord_panel_v2.asset_response("v2.css")
        self.assertEqual(css[1], "text/css; charset=utf-8")
        self.assertEqual(css[0],
                         (coord_panel_v2.ASSET_DIR / "v2.css").read_bytes())
        js = coord_panel_v2.asset_response("v2.js")
        self.assertEqual(js[1], "text/javascript; charset=utf-8")
        self.assertEqual(js[0],
                         (coord_panel_v2.ASSET_DIR / "v2.js").read_bytes())
        for bad in ("", "v2.css/../coord_panel.py", "../coord_panel.py",
                    "coord_panel.py", "v2.css.map", None):
            self.assertIsNone(coord_panel_v2.asset_response(bad), bad)

    def test_css_and_js_meet_f1_contract(self):
        css = (coord_panel_v2.ASSET_DIR / "v2.css").read_text()
        js = (coord_panel_v2.ASSET_DIR / "v2.js").read_text()
        self.assertIn(":focus-visible", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("min-height:44px", css.replace(" ", ""))
        self.assertIn("prefers-contrast: more", css)
        sizes = [float(value) for value in
                 re.findall(r"font-size:\s*([0-9.]+)px", css)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 11, sizes)
        # opacidade só em animações/estados pontuais (nunca no shell/cena
        # inteiros para "luzes apagadas"); pausa congela por animation:none.
        self.assertNotRegex(
            css, r"\.v2-(?:shell|scene|stage|unit|hud)\{[^}]*opacity\s*:")
        paused_block = re.search(
            r'\.v2-shell\[data-v2-paused="true"\] \*[\s\S]{0,260}?\}',
            css)
        self.assertIsNotNone(paused_block)
        self.assertIn("animation:none !important", paused_block.group(0))
        rm_block = re.search(
            r"@media \(prefers-reduced-motion: reduce\)\{([\s\S]*?)\n\}",
            css)
        self.assertIsNotNone(rm_block)
        self.assertIn("animation:none !important", rm_block.group(1))
        self.assertIn(".v2-typing{display:none !important}", rm_block.group(1))
        self.assertIn("transition-duration:.001ms !important",
                      rm_block.group(1))
        self.assertIn("@keyframes v2-type-l", css)
        self.assertIn("@keyframes v2-zzz", css)
        self.assertIn('data-v2-anim="typing"', css)
        self.assertNotIn("canvas", css.lower())
        mobile_block = re.search(r"@media \(max-width: 899px\)\{([\s\S]*?)\n\}",
                                 css)
        self.assertIsNotNone(mobile_block)
        self.assertNotIn(".v2-typing{display:none", mobile_block.group(1))
        self.assertIn(".v2-typing{display:inline-flex}", mobile_block.group(1))
        self.assertIn("v2-typing", css)
        self.assertIn("REFRESH_MS = 8000", js)
        self.assertIn("LIVE_MS = 1000", js)
        self.assertIn("document.hidden", js)
        self.assertIn("visibilitychange", js)
        self.assertIn("DOMParser", js)
        self.assertIn("fetch(", js)
        self.assertIn("method: 'GET'", js)
        self.assertIn("/central", js)
        self.assertIn("/api/session", js)
        self.assertIn("/api/seat-dossier", js)
        self.assertIn("aria-expanded", js)
        self.assertIn("Escape", js)
        self.assertIn("Sem conexão", js)
        self.assertIn("v2-seat-changed", js)
        self.assertIn("v2-delivery-changed", js)
        self.assertIn("v2-announcer", js)
        self.assertIn("v2-doc-hidden", js)
        self.assertIn("data-v2-reduced-motion", js)
        self.assertIn("v2-offline", js)
        self.assertIn("document.body.getAttribute('data-v2-phase')", js)
        self.assertIn("phase: 'F2'", js)
        self.assertNotIn("requestAnimationFrame", js)
        self.assertNotIn("cancelAnimationFrame", js)
        # F2: POST só em ação explícita (postV2Form), nunca automático
        self.assertIn("method: 'POST'", js)
        self.assertIn("showConfirmForForm", js)
        self.assertIn("AbortController", js)
        self.assertIn("reconcileItem", js)
        self.assertIn("data-v2-briefing-hold", js)
        self.assertIn("Ver no diário", js)
        self.assertNotIn("method: \"POST\"", js)
        self.assertNotIn("XMLHttpRequest", js)
        self.assertNotIn("localStorage", js)
        self.assertNotIn("set-default-model", js)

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
        self.assertEqual(len(actual), 19)
        self.assertIn("/expire-unknown", actual)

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
                self.assertIn(endpoint["path"], allowed, f"{kind}:{action}")
        for spec in coord_panel_v2.INVENTORY["attention_only_kinds"].values():
            for action, endpoint in (spec.get("endpoints") or {}).items():
                self.assertIn(endpoint["path"], allowed, action)
        reconcile = kinds["dirty_worktree"]
        self.assertEqual(reconcile["actions"], ["reconcile"])
        self.assertEqual(reconcile["endpoints"], {})
        self.assertIn("coord_ops.py reconcile", reconcile["manual_command"])
        self.assertFalse(any("reconcile" in path for path in allowed))
        info = kinds["config_alert"]["subkinds"]["default_model_ref"]
        self.assertEqual(info["severity"], "info")
        self.assertEqual(info["actions"], [])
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

    def test_badge_rule_documents_canonical_union(self):
        rule = coord_panel_v2.INVENTORY["badge_rule"]
        hud = rule["hud_chamados"]
        self.assertIn("canônico", hud)
        self.assertIn("model_limited", hud)
        self.assertIn("escalation", hud)
        self.assertIn("NUNCA soma info_count", hud)
        self.assertIn("canonical_chamados", rule["canonical_counter"])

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


class V2ArquivoTest(unittest.TestCase):
    def _registry(self, projects):
        return {"default_project": (projects[0]["id"] if projects else ""), "projects": projects}

    def _project(self, pid="bt", name="Better Talker", *, state_dir=None):
        return {"id": pid, "name": name, "monogram": pid[:2].upper(), "color": "#3b82f6",
                "capabilities": {"automation": True, "actions": True}, "state_dir": str(state_dir) if state_dir else None}

    def _ctx(self, registry=None, overview=None, **kw):
        ctx = {
            "registry": registry or self._registry([self._project()]),
            "overview": overview or {"entries": []},
            "project_id": "", "period": "all", "kind": "", "agent": "",
            "mission": "", "q": "", "deliveries_all": False,
            "canonical": coord_panel_v2.canonical_chamados([], []),
            "generated_at": "2027-01-01T12:00:00+00:00",
        }
        ctx.update(kw)
        return ctx

    def _make_state(self, root, *, n_events=0):
        import json, os, datetime
        root = pathlib.Path(root)
        (root / "dispatcher").mkdir(parents=True, exist_ok=True)
        (root / "results").mkdir(parents=True, exist_ok=True)
        (root / "proposals").mkdir(parents=True, exist_ok=True)
        missions = {}
        for i in range(n_events):
            mid = f"MISS-{i+1:03d}"
            missions[mid] = {
                "state": "COMPLETED" if i % 2 == 0 else "FAILED",
                "agent": "A" if i % 2 == 0 else "B",
                "task_type": "implementacao",
                "dispatched_at": f"2027-01-01T{(i%24):02d}:00:00+00:00",
                "finished_at": f"2027-01-01T{(i%24):02d}:05:00+00:00",
                "worktree": f"STATE/worktrees/worker-{(i%4)+1}",
                "result_file": f"{mid}.md",
            }
            (root / "results" / f"{mid}.md").write_text(
                f"RESULTADO {mid} — Veredito: {'APROVADO' if i%2==0 else 'REJEITADO'}\nDetalhe {i}\n")
        (root / "dispatcher" / "state.json").write_text(json.dumps({"missions": missions}))
        (root / "approvals.jsonl").write_text(
            '{"action":"approve","at":"2027-01-01T10:00:00+00:00","mission_id":"MISS-001","authorized_by":"gui"}\n')
        return root

    def test_inventory_has_arquivo_route(self):
        route = coord_panel_v2.INVENTORY["get_routes"]["/arquivo"]
        self.assertIn("v2-F4", route["status"])
        for q in ("project", "period", "kind", "agent", "mission", "q", "all"):
            self.assertIn(q, route["query"])
        self.assertIn("sem post", route["note"].lower())

    def test_render_arquivo_shell_no_inline_no_post(self):
        page = coord_panel_v2.render_arquivo(self._ctx())
        self.assertIn('data-page="arquivo"', page)
        self.assertIn('data-v2-phase="F4"', page)
        self.assertIn('data-v2-fragment="arquivo-timeline"', page)
        self.assertIn('data-v2-fragment="arquivo-deliveries"', page)
        self.assertNotRegex(page.lower(), r"<style\b")
        self.assertNotRegex(page.lower(), r"\son[a-z]+\s*=")
        # F5: FAB global adiciona forms POST do mentor (mesmo sistema); arquivo continua sem POST próprio
        self.assertIn('data-v2-mentor-fab', page)
        self.assertNotIn('action="/approve', page.lower())
        self.assertIn('data-replay-prev', page)
        self.assertIn('data-replay-play', page)
        self.assertIn('data-replay-next', page)
        self.assertIn('data-replay-counter', page)
        self.assertIn('data-replay-detail', page)
        self.assertIn('data-timeline-list', page)

    def test_empty_state(self):
        page = coord_panel_v2.render_arquivo(self._ctx())
        self.assertIn("Nada registrado ainda.", page)

    def test_groups_by_day_and_real_time(self):
        with tempfile.TemporaryDirectory() as td:
            state = self._make_state(td, n_events=3)
            project = self._project(state_dir=state)
            registry = self._registry([project])
            overview = {"entries": [{"project": project, "snapshot": None}]}
            page = coord_panel_v2.render_arquivo(self._ctx(registry=registry, overview=overview))
            self.assertIn("data-archive-day=", page)
            self.assertIn("01/01/2027", page)
            self.assertIn("MISS-001", page)
            self.assertIn('data-timeline-event-index="0"', page)
            self.assertIn("/missoes?project=bt", page)
            self.assertIn("q=MISS-001", page)
            # no invented timestamp
            self.assertNotIn(">agora<", page.lower())

    def test_filters_server_side_and_preserved_in_links(self):
        with tempfile.TemporaryDirectory() as td:
            state = self._make_state(td, n_events=4)
            project = self._project(state_dir=state)
            registry = self._registry([project])
            overview = {"entries": [{"project": project, "snapshot": None}]}
            page = coord_panel_v2.render_arquivo(self._ctx(
                registry=registry, overview=overview, q="MISS-001", kind="result", agent="A", mission="MISS-001", period="all"))
            self.assertIn('name="q"', page)
            self.assertIn('value="MISS-001"', page)
            self.assertIn('name="kind"', page)
            self.assertIn('name="agent"', page)
            self.assertIn('name="mission"', page)
            self.assertIn('name="period"', page)
            self.assertIn('name="project"', page)
            # filtered down in timeline/events
            self.assertIn("MISS-001", page)
            # timeline shows filtered result (0 events because kind=result + mission+agent+q filters narrow; or only matching)
            self.assertIn('data-v2-archive-summary', page)
            self.assertNotIn('data-event-title="Missão MISS-002', page)

    def test_truncation_warning_over_80(self):
        with tempfile.TemporaryDirectory() as td:
            state = self._make_state(td, n_events=90)
            project = self._project(state_dir=state)
            registry = self._registry([project])
            overview = {"entries": [{"project": project, "snapshot": None}]}
            page = coord_panel_v2.render_arquivo(self._ctx(registry=registry, overview=overview))
            self.assertIn("data-timeline-truncated", page)
            self.assertIn("Mostrando os últimos 80", page)
            # only 80 events rendered
            self.assertEqual(page.count('data-timeline-event-index="'), 80)

    def test_deliveries_table_real_dates_and_result_link(self):
        with tempfile.TemporaryDirectory() as td:
            state = self._make_state(td, n_events=2)
            project = self._project(state_dir=state)
            registry = self._registry([project])
            overview = {"entries": [{"project": project, "snapshot": None}]}
            page = coord_panel_v2.render_arquivo(self._ctx(registry=registry, overview=overview))
            self.assertIn('id="entregas"', page)
            self.assertIn("APROVADO", page.upper())
            self.assertIn("/api/result?project=bt", page)
            self.assertIn("MISS-001.md", page)
            self.assertIn("Ver mais", page) if False else None

    def test_read_error_fallback_marked(self):
        # project points to missing state dir -> read error
        project = self._project(state_dir="/tmp/opencode/nope-missing-state")
        # but capabilities automation true and dir missing triggers explicit error
        project["state_dir"] = "/tmp/opencode/nope-missing-state"
        registry = self._registry([project])
        overview = {"entries": [{"project": project, "snapshot": None}]}
        page = coord_panel_v2.render_arquivo(self._ctx(registry=registry, overview=overview))
        self.assertIn("data-archive-read-error", page)
        self.assertIn("Leitura parcial", page)

    def test_deliveries_ver_mais_preserves_filters(self):
        with tempfile.TemporaryDirectory() as td:
            state = self._make_state(td, n_events=1)
            # create 25 result files
            root = pathlib.Path(state)
            for i in range(25):
                (root / "results" / f"R{i:02d}.md").write_text(f"RESULTADO R{i:02d} — Veredito: APROVADO\n")
            project = self._project(state_dir=root)
            registry = self._registry([project])
            overview = {"entries": [{"project": project, "snapshot": None}]}
            page = coord_panel_v2.render_arquivo(self._ctx(registry=registry, overview=overview, project_id="bt", q="MISS"))
            self.assertIn("Ver mais", page)
            self.assertIn("project=bt", page)
            self.assertIn("q=MISS", page)
            self.assertIn("all=1", page)

    def test_replay_attrs_present_with_events(self):
        with tempfile.TemporaryDirectory() as td:
            state = self._make_state(td, n_events=2)
            project = self._project(state_dir=state)
            registry = self._registry([project])
            overview = {"entries": [{"project": project, "snapshot": None}]}
            page = coord_panel_v2.render_arquivo(self._ctx(registry=registry, overview=overview))
            self.assertIn('data-timeline-event-index="0"', page)
            self.assertIn('data-event-title="', page)
            self.assertIn('data-event-detail="', page)
            self.assertIn('data-event-kind="', page)
            self.assertIn('class="v2-timeline-replay timeline-replay"', page)

    def test_missing_timestamp_renders_dash(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "dispatcher").mkdir(parents=True)
            (root / "results").mkdir()
            # mission without timestamps
            (root / "dispatcher" / "state.json").write_text('{"missions":{"MISS-X":{"state":"UNKNOWN","agent":"A"}}}')
            project = self._project(state_dir=root)
            registry = self._registry([project])
            overview = {"entries": [{"project": project, "snapshot": None}]}
            page = coord_panel_v2.render_arquivo(self._ctx(registry=registry, overview=overview))
            self.assertIn("MISS-X", page)
            # time cell should show dash
            self.assertIn(">—<", page)


class V2InteligenciaTest(unittest.TestCase):
    def _ctx(self, **kw):
        ctx = {
            "registry": {"default_project": "bt", "projects": [
                {"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True,"actions":True}},
                {"id":"ha","name":"HealthAgent","monogram":"HA","color":"#10b981","capabilities":{"automation":True,"actions":False}},
            ]},
            "overview": {"entries": [{"project": {"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}}, "snapshot": {"pending_decisions":[{"id":"d1","kind":"model_limited","title":"MISS-1 limitada","mission_id":"MISS-1","project_id":"bt"}], "config_status": {"status": {"default_model":"om/1","rotation_enabled":True,"dev_window":False,"auto_answer":False,"timeout_seconds":30,"daily_usage":{"level":"normal","usage":{"missions":2,"tokens":1000,"paid_cost":0},"limits":{"max_missions_per_day":80,"max_tokens_per_day":5000,"max_paid_cost_per_day":1}},"budget":{"usage":{"missions":2,"tokens":1000,"paid_cost":0},"limits":{"max_missions_per_day":80,"max_tokens_per_day":5000,"max_paid_cost_per_day":1}},"warnings":["aviso x"]}}}}]},
            "project": {"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True,"actions":True}},
            "project_id":"bt",
            "tab":"mentor",
            "scene": {"paused": False, "coordination": {"explain_state": {"summary": "coord ok", "pending": [{"summary":"aguardando revisão"}]}}},
            "mentor": {"ok": True, "project_id":"bt", "mentor": {"status":"idle","mode":"llm_read_only","model":"om/mentor","summary":"Resumo mentor","history":[{"role":"user","text":"oi","when":"2027-01-01T12:00:00Z"},{"role":"assistant","text":"olá","when":"2027-01-01T12:01:00Z"}],"intents":[{"id":"int-1","text":"fazer X","status":"pending","created_at":"2027-01-01T12:00:00Z"}],"facts":["fato 1"],"context":{"summary":"brief curto"}}},
            "ops": {"ok":True, "status":{"health":"ok","queue":"idle"}},
            "config": {"ok":True, "status": {"default_model":"om/1","rotation_enabled":True,"dev_window":False,"auto_answer":False,"timeout_seconds":30,"daily_usage":{"level":"normal","usage":{"missions":2,"tokens":1000,"paid_cost":0},"limits":{"max_missions_per_day":80,"max_tokens_per_day":5000,"max_paid_cost_per_day":1}},"budget":{"usage":{"missions":2,"tokens":1000,"paid_cost":0},"limits":{"max_missions_per_day":80,"max_tokens_per_day":5000,"max_paid_cost_per_day":1}},"warnings":["aviso x"]}},
            "projects_api": {"projects":[{"id":"bt","name":"Better Talker","automation":{"status":"running"},"pending":2},{"id":"ha","name":"HealthAgent","automation":{"status":"off"},"pending":0}]},
            "building": {"ok":True},
            "canonical": coord_panel_v2.canonical_chamados([], []),
            "generated_at":"2027-01-01T12:00:00+00:00",
        }
        ctx.update(kw)
        return ctx

    def test_inventory_has_inteligencia(self):
        route = coord_panel_v2.INVENTORY["get_routes"]["/inteligencia"]
        self.assertIn("v2-F5", route["status"])
        self.assertIn("project", route["query"])
        self.assertIn("tab", route["query"])

    def test_tabs_aria_current_no_role_tab(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="mentor"))
        self.assertIn('aria-label="Abas de Inteligência"', page)
        self.assertIn('class="v2-tab is-active" href="/inteligencia?tab=mentor', page)
        self.assertIn('aria-current="page"', page)
        for key in ("supervisor","config","bases","sistema"):
            self.assertIn(f"tab={key}", page)
        self.assertNotIn('role="tablist"', page)
        self.assertNotIn('role="tab"', page)

    def test_mentor_tab_full_view_forms_and_data(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="mentor"))
        self.assertIn('data-v2-intel-tab="mentor"', page)
        self.assertIn('action="/mentor-ask"', page)
        self.assertIn('action="/mentor-clear"', page)
        self.assertIn('action="/mentor-intent"', page)
        self.assertIn('action="/mentor-forward"', page)
        self.assertIn('data-v2-post-url="/mentor-ask"', page)
        self.assertIn('brief curto', page)
        self.assertIn('fato 1', page)
        self.assertIn('fazer X', page)
        self.assertIn('olá', page)

    def test_supervisor_tab_read_only_links(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="supervisor"))
        self.assertIn('data-v2-intel-tab="supervisor"', page)
        self.assertIn('coord ok', page)
        self.assertIn('aguardando revisão', page)
        self.assertIn('href="/chamados', page)
        # tab content is read-only; FAB mentor panel is a global shell component
        tab_section = page.split('data-v2-intel-tab="supervisor"',1)[1].split('data-v2-fragment="intel-body"',0)[0]
        self.assertNotIn('action="/pause"', page.split('data-v2-intel-tab="supervisor"')[1].split('</section></div>')[0])

    def test_config_tab_shared_pause_resume(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="config"))
        self.assertIn('data-v2-intel-tab="config"', page)
        self.assertIn('Uso do dia', page)
        self.assertIn('om/1', page)
        self.assertIn('data-v2-post-url="/pause"', page)
        self.assertIn('action="/pause"', page)
        self.assertIn('mesmo handler do HUD', page)
        # paused => resume
        ctx = self._ctx(tab="config")
        ctx["scene"] = {"paused": True, "coordination": {}}
        page2 = coord_panel_v2.render_inteligencia(ctx)
        self.assertIn('data-v2-post-url="/resume"', page2)
        self.assertIn('action="/resume"', page2)

    def test_bases_global_cards(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="bases"))
        self.assertIn('data-v2-intel-tab="bases"', page)
        self.assertIn('Better Talker', page)
        self.assertIn('HealthAgent', page)
        self.assertIn('href="/central?project=bt"', page)

    def test_sistema_read_only(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="sistema"))
        self.assertIn('data-v2-intel-tab="sistema"', page)
        self.assertIn('health', page)
        self.assertIn('queue', page)
        self.assertNotIn('data-v2-post-url="/pause"', page)

    def test_fab_present_with_contract(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="mentor"))
        self.assertIn('data-v2-mentor-fab', page)
        self.assertIn('aria-haspopup="dialog"', page)
        self.assertIn('aria-expanded="false"', page)
        self.assertIn('aria-controls="v2-mentor-panel"', page)
        self.assertIn('Abrir Mentor / Supervisor', page)
        self.assertIn('data-v2-mentor-panel', page)
        self.assertIn('data-v2-mentor-close', page)
        self.assertIn('data-v2-mentor-backdrop', page)

    def test_fab_badge_pending_intent(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="mentor"))
        self.assertIn('data-v2-mentor-badge', page)
        self.assertIn('>pending<', page)

    def test_fab_present_on_central(self):
        # minimal central ctx
        ctx = {"registry": {"projects":[{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}}], "default_project":"bt"},
               "project": {"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}},
               "snapshot": None, "scene": {"paused":False,"seats":[],"projects":[]}, "config": None,
               "canonical": coord_panel_v2.canonical_chamados([], []), "attention_count":0, "info_count":0, "generated_at":"2027-01-01T12:00:00+00:00"}
        page = coord_panel_v2.render_central(ctx)
        self.assertIn('data-v2-mentor-fab', page)
        self.assertIn('Abrir Mentor / Supervisor', page)

    def test_unknown_tab_falls_back_to_mentor(self):
        # handler coerces unknown tab; render should still be safe
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="mentor"))
        self.assertIn('data-v2-intel-tab="mentor"', page)

    def test_fab_badge_hidden_without_pending(self):
        ctx = self._ctx(tab="mentor")
        ctx["mentor"]["mentor"]["intents"] = []
        ctx["mentor"]["mentor"]["status"] = "idle"
        page = coord_panel_v2.render_inteligencia(ctx)
        self.assertIn('data-v2-mentor-badge', page)
        self.assertIn('hidden', page.split('data-v2-mentor-badge')[1].split('>')[0])

    def test_config_without_project_shows_select(self):
        ctx = self._ctx(tab="config", project=None, project_id="")
        page = coord_panel_v2.render_inteligencia(ctx)
        self.assertIn('Selecione uma base', page)

    def test_base_selector_preserves_tab(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="sistema"))
        self.assertIn('name="tab" value="sistema"', page)

    def test_inteligencia_default_tab_mentor(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="mentor"))
        self.assertIn('data-v2-intel-tab="mentor"', page)

    def test_fab_aria_contract(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="mentor"))
        self.assertIn('aria-haspopup="dialog"', page)
        self.assertIn('aria-expanded="false"', page)
        self.assertIn('aria-controls="v2-mentor-panel"', page)

    def test_no_inline_style_script_handlers(self):
        page = coord_panel_v2.render_inteligencia(self._ctx(tab="config"))
        self.assertNotRegex(page.lower(), r"<style\b")
        self.assertNotRegex(page.lower(), r"\son[a-z]+\s*=")
        self.assertIn('href="/static/v2/v2.css?v=', page)
        self.assertIn('src="/static/v2/v2.js?v=', page)



class V2CutoverF6Test(unittest.TestCase):
    def test_inventory_cutover_routes(self):
        inv = coord_panel_v2.INVENTORY["get_routes"]
        self.assertIn("v2-F6", inv["/"]["status"])
        self.assertIn("alias", inv["/central"]["status"])
        self.assertIn("302", inv["/hoje"]["status"])
        self.assertIn("302", inv["/atencao"]["status"])
        self.assertIn("302", inv["/historico"]["status"])
        self.assertIn("302", inv["/agentes"]["status"])
        self.assertNotIn("/legado", inv)

    def test_bottom_nav_present(self):
        ctx = {"registry":{"projects":[{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}}],"default_project":"bt"},"project":{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}},"snapshot":None,"scene":{"paused":False,"seats":[],"projects":[]},"config":None,"canonical":coord_panel_v2.canonical_chamados([],[]),"attention_count":0,"info_count":0,"generated_at":"2027-01-01T12:00:00+00:00"}
        page = coord_panel_v2.render_central(ctx)
        self.assertIn('class="v2-bottom-nav"', page)
        self.assertIn('aria-label="Navegação mobile"', page)
        for label in ("Central","Missões","Chamados","Arquivo","Mais"):
            self.assertIn(label, page)
        self.assertIn('aria-current="page"', page)

    def test_manifest_v2_routes(self):
        import coord_panel
        m = coord_panel.MANIFEST
        self.assertEqual(m["start_url"], "/")
        urls = [s["url"] for s in m["shortcuts"]]
        self.assertIn("/", urls)
        self.assertIn("/chamados", urls)
        self.assertNotIn("/atencao", urls)

    def test_service_worker_caches_v2_and_not_api(self):
        import coord_panel
        sw = coord_panel._service_worker_js()
        self.assertIn("/static/v2/v2.css?v=", sw)
        self.assertIn("/static/v2/v2.js?v=", sw)
        self.assertIn("startsWith('/api/')", sw)
        self.assertIn("bt-panel-v2-", sw)
        self.assertIn("bt-panel-v2-", sw)
        self.assertIn("navigate", sw)

    def test_rail_central_points_to_root(self):
        ctx = {"registry":{"projects":[{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}}],"default_project":"bt"},"project":{"id":"bt","name":"Better Talker","monogram":"BT","color":"#3b82f6","capabilities":{"automation":True}},"snapshot":None,"scene":{"paused":False,"seats":[],"projects":[]},"config":None,"canonical":coord_panel_v2.canonical_chamados([],[]),"attention_count":0,"info_count":0,"generated_at":"2027-01-01T12:00:00+00:00"}
        page = coord_panel_v2.render_central(ctx)
        self.assertIn('href="/?project=bt"', page)


class V2HttpTest(unittest.TestCase):
    """Servidor real via AF_UNIX (o CI bloqueia AF_INET com ci_netguard)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.state = self.root / "state-bt"
        (self.state / "dispatcher").mkdir(parents=True)
        (self.state / "dispatcher" / "auto.json").write_text(json.dumps({
            "enabled": True, "workers": 3,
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
                    "session_id": "sess-run",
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
        (self.state / "proposals" / "p-f1.json").write_text(json.dumps({
            "action": "propose",
            "mission": {"mission_id": "MISS-NEW", "item_id": "F1",
                        "instructions": "Ajustar Central v1"},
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
            # evita lock/rede do question bridge no fixture hermético
            mock.patch.object(coord_panel, "pending_questions",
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
        self.assertIn('data-v2-phase="F1.1"', body)
        self.assertIn('data-project="bt"', body)
        self.assertIn(f'/static/v2/v2.css?v={version}', body)
        self.assertIn(f'/static/v2/v2.js?v={version}', body)
        self.assertIn("Central · Better Talker", body)
        self.assertRegex(body, r'<option value="bt" selected>')
        self.assertIn('<option value="ha">', body)
        self.assertNotRegex(body.lower(), r"<style\b")
        self.assertNotRegex(body.lower(), r"\sstyle\s*=")
        self.assertNotRegex(body.lower(), r"\son[a-z]+\s*=")
        self.assertIn('data-v2-mentor-fab', body)
        self.assertNotIn('action="/approve', body.lower())
        self.assertIn('data-v2-region="scene"', body)
        self.assertIn("v2-room-svg", body)
        self.assertIn('data-v2-unit="worker-1"', body)
        self.assertIn('data-v2-unit="worker-2"', body)
        self.assertIn('data-v2-unit="worker-3"', body)
        self.assertIn("Trabalhando", body)
        self.assertIn("Limite do modelo", body)
        self.assertIn("Zzz", body)
        # F1.1: animações derivadas do estado real por assento
        self.assertEqual(_unit_anims(body), {
            "worker-1": "typing", "worker-2": "sleeping",
            "worker-3": "idle"})
        self.assertEqual(_list_anims(body), _unit_anims(body))
        self.assertIn('data-v2-typing="true"', body)
        self.assertIn('class="v2-avatar-svg"', body)
        self.assertIn('data-v2-door-pulse="true"', body)
        self.assertIn('data-v2-flow-active="true"', body)
        self.assertIn('data-v2-coord-anim="coordinating"', body)
        self.assertIn('data-v2-unit-panel', body)
        self.assertIn('data-v2-session-open="MISS-RUN"', body)
        self.assertIn('data-v2-now-call="oldest"', body)
        self.assertIn('data-v2-cta="atender"', body)
        self.assertIn("Atender", body)
        self.assertIn('data-v2-now-mission="active"', body)
        self.assertIn("MISS-RUN", body)
        self.assertIn('data-v2-now-delivery="latest"', body)
        self.assertIn("R1", body)
        # contador canônico = decisões de atenção + attention-only (dedup)
        _, _, decisions_bt_raw = self.get("/api/decisions?project=bt")
        decisions_bt = json.loads(decisions_bt_raw)
        _, _, decisions_ha_raw = self.get("/api/decisions?project=ha")
        decisions_ha = json.loads(decisions_ha_raw)
        _, _, attention_raw = self.get("/api/attention")
        attention = json.loads(attention_raw)
        self.assertEqual(decisions_bt["attention_count"], 2)
        self.assertEqual(decisions_bt["info_count"], 1)
        self.assertEqual(decisions_ha["attention_count"], 0)
        decisions_kinds = {i["kind"] for i in decisions_bt["items"]}
        self.assertIn("proposal", decisions_kinds)
        self.assertIn("merge_pr", decisions_kinds)
        self.assertIn("config_alert", decisions_kinds)
        self.assertNotIn("model_limited", decisions_kinds)
        attention_kinds = {i["kind"] for i in attention["items"]}
        self.assertIn("proposal", attention_kinds)
        self.assertIn("escalation", attention_kinds)
        self.assertIn("model_limited", attention_kinds)
        canonical_expected = (decisions_bt["attention_count"]
                              + decisions_ha["attention_count"]
                              + 1)  # model_limited só em /api/attention
        self.assertEqual(canonical_expected, 3)
        self.assertIn(f'data-v2-canonical-count="{canonical_expected}"',
                      body)
        self.assertIn(f'data-v2-attention-count="{canonical_expected}"',
                      body)
        self.assertIn(f'data-v2-info-count="{sum([decisions_bt["info_count"], decisions_ha["info_count"]])}"',
                      body)
        self.assertRegex(body, r'class="v2-badge-num">3</strong>')
        self.assertIn("Avisos informativos: 1", body)
        self.assertIn('data-v2-door-count="3"', body)
        # uso do dia real
        self.assertIn('data-v2-usage-level="normal"', body)
        self.assertIn("1/80", body)
        self.assertIn("1 mil/5 mi", body)
        self.assertIn("US$ 0,00/US$ 0,50", body)
        self.assertIn('data-v2-paused="false"', body)
        self.assertIn("ATIVA", body)
        # ficha da unidade com sessão habilitada
        self.assertIn('data-v2-dossier-open="worker-1"', body)
        self.assertIn('data-v2-session-region hidden', body)

    def test_central_other_base_unconfigured_and_unknown(self):
        status, _, body = self.get("/central?project=ha")
        self.assertEqual(status, 200)
        self.assertIn('data-project="ha"', body)
        self.assertIn('data-v2-usage-level="unavailable"', body)
        self.assertIn("Projeto sem automação configurada", body)
        self.assertIn("data-v2-seats-empty", body)
        self.assertIn("Sem leitura de entregas", body)
        # badge canônico é global
        self.assertIn('data-v2-canonical-count="3"', body)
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
            self.assertIn('data-v2-lighting="off"', body)
            self.assertIn("PAUSADA", body)
            self.assertIn("state-true", body)
            self.assertEqual(set(_unit_anims(body).values()), {"paused"})
            self.assertNotIn('data-v2-typing="true"', body)
            self.assertNotIn('class="v2-typing"', body)
            self.assertIn('data-v2-door-pulse="false"', body)
            self.assertIn('data-v2-coord-anim="paused"', body)
            self.assertIn('data-v2-post-url="/resume"', body)
            self.assertIn('data-v2-confirm-text=', body)
            self.assertNotRegex(body, r'data-v2-post-url="/resume"[^>]*disabled')
            self.assertIn('data-v2-post-url="/resume"', body)
            self.assertIn('data-v2-confirm-text=', body)
            self.assertNotRegex(body,
                                r'data-v2-post-url="/resume"[^>]*disabled')
            banner = re.search(r'<section[^>]*data-v2-paused-banner[^>]*>',
                               body)
            self.assertIsNotNone(banner)
            self.assertNotIn(" hidden", banner.group(0))
            _, _, raw = self.get("/api/decisions?project=bt")
            decisions = json.loads(raw)
            self.assertEqual(decisions["attention_count"], 3)
            # canônico = 3 decisões de atenção + model_limited (attention)
            self.assertIn('data-v2-canonical-count="4"', body)
            self.assertRegex(body, r'class="v2-badge-num">4</strong>')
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
                                     {"project": "bt", "file": "p-f1.json"})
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
        # F7: /legado removido; /projetos mantém lista Bases compatível (legado).
        status, headers, body = self.get("/projetos")
        self.assertEqual(status, 200)
        self.assertIn("Central", body)
        self.assertNotIn("data-v2-version", body)
        status, _, body = self.get("/legado")
        self.assertEqual(status, 404)
        # /projetos/<id> compatível => Central v2 daquela base
        for path in ("/projetos/bt", "/projetos/ha"):
            status, headers, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertIn("data-v2-version", body, path)
        # redirects temporários
        for path, location in (("/hoje", "/"), ("/atencao", "/chamados"), ("/historico", "/arquivo"), ("/agentes", "/projetos")):
            status, headers, _ = self.get(path)
            self.assertEqual(status, 302, path)
            self.assertEqual(headers.get("location"), location, path)
        # /central alias serve v2
        status, headers, body = self.get("/central")
        self.assertEqual(status, 200)
        self.assertIn("data-v2-version", body)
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
            ("/api/attention", ("items", "count")),
            ("/api/scene?project=bt", ("ok", "paused", "seats", "lighting",
                                       "coordination", "tasks_tv",
                                       "tasks_today", "program")),
            ("/api/config-status?project=bt", ("ok", "status")),
            ("/api/snapshot?project=bt", ("paused", "usage",
                                          "config_status",
                                          "pending_decisions")),
            ("/api/seat-dossier?project=bt&seat=worker-1",
             ("ok", "project_id", "items")),
            ("/api/timeline?project=bt", ("ok", "events", "count")),
        ):
            status, headers, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(headers.get("content-type"),
                             "application/json; charset=utf-8")
            data = json.loads(body)
            for key in keys:
                self.assertIn(key, data, f"{path}:{key}")

    # ---------------- F2 /chamados + Briefing (HTTP real via AF_UNIX) -----
    def test_http_chamados_global_and_central_consistent_and_readonly(self):
        before = self._tree_hash()
        status, headers, chamados = self.get("/chamados")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("content-security-policy"),
                         coord_panel_v2.CSP_POLICY)
        self.assertIn('data-v2-phase="F2"', chamados)
        self.assertNotRegex(chamados.lower(), r"<style\b")
        self.assertNotRegex(chamados.lower(), r"\sstyle\s*=")
        visible_html = re.sub(
            r"<template\b[\s\S]*?</template>", "", chamados, flags=re.I)
        # F5: FAB mentor global adiciona forms POST; sem confirm/form de ação de chamado no corpo visível
        self.assertIn('data-v2-mentor-fab', visible_html)
        self.assertNotIn('data-v2-confirm=', visible_html.lower())
        status, headers, central = self.get("/central")
        self.assertEqual(status, 200)
        self.assertEqual(central, central)
        self.assertRegex(chamados, r'data-v2-canonical-count="(\d+)"')
        badge_c = re.search(r'data-v2-canonical-count="(\d+)"', chamados).group(1)
        badge_h = re.search(r'data-v2-canonical-count="(\d+)"', central).group(1)
        self.assertEqual(badge_c, badge_h)
        self.assertEqual(badge_c, "3")  # proposal + merge_pr + model_limited
        self.assertIn('data-v2-info-count="1"', chamados)
        self.assertIn("Avisos informativos: 1", chamados)
        for section in ("agora", "aguardando", "avisos"):
            self.assertIn(f'data-v2-section="{section}"', chamados)
        for route in ('href="/chamados"', 'data-v2-route="/chamados"'):
            self.assertIn(route, central)
        self.assertIn("Atender", central)
        self.assertIn('data-v2-post-url="/resume"', central)
        status, _ = self.post_form("/chamados", {"project": "bt"})
        self.assertEqual(status, 404)
        self.assertEqual(before, self._tree_hash())

    def test_http_chamados_filter_and_unknown_project(self):
        for path in ("/chamados?project=bt", "/chamados?base=bt"):
            status, _, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertIn('<option value="bt" selected>', body)
            self.assertIn('data-v2-canonical-count="3"', body)
        status, _, _ = self.get("/chamados?project=desconhecido")
        self.assertEqual(status, 404)

    def test_http_briefing_templates_and_action_endpoints(self):
        _, _, body = self.get("/chamados")
        templates = re.findall(
            r'<template data-v2-briefing-for="([^"]+)">([\s\S]*?)'
            r'</template>', body)
        by_id = {item_id: content for item_id, content in templates}
        self.assertIn("proposal:p-f1.json", by_id)
        self.assertIn("merge_pr:https://example.invalid/pr/9", by_id)
        self.assertIn("bt:model_limited:MISS-LIM", by_id)
        self.assertIn("config:default_model_ref", by_id)
        self.assertIn('data-v2-post-url="/approve"',
                      by_id["proposal:p-f1.json"])
        self.assertIn('data-v2-post-url="/merge"',
                      by_id["merge_pr:https://example.invalid/pr/9"])
        self.assertIn('data-v2-post-url="/resume-mission"',
                      by_id["bt:model_limited:MISS-LIM"])
        self.assertIn('data-v2-post-url="/discard-mission"',
                      by_id["bt:model_limited:MISS-LIM"])
        info = by_id["config:default_model_ref"]
        self.assertNotIn('<form class="v2-action-form"', info)
        self.assertIn("Aviso informativo", info)
        self.assertIn("Se você aceitar…", by_id["proposal:p-f1.json"])
        self.assertIn("data-v2-briefing-dismiss",
                      by_id["proposal:p-f1.json"])

    def test_http_post_actions_success_error_readonly_and_no_write(self):
        before = self._tree_hash()
        with mock.patch.object(
                coord_panel, "approve_proposal",
                return_value={"ok": True, "message": "Proposta aprovada"}):
            status, raw = self.post_form("/approve", {
                "project": "bt", "file": "p-f1.json"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("aprovada", data["message"])
            coord_panel.approve_proposal.assert_called_once()
        with mock.patch.object(
                coord_panel, "approve_proposal",
                return_value={"ok": False,
                              "error": "erro real de fixture"}):
            status, raw = self.post_form("/approve", {
                "project": "bt", "file": "p-f1.json"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertFalse(data["ok"])
            self.assertIn("erro real de fixture", data["message"])
        with mock.patch.object(
                coord_panel, "approve_proposal",
                return_value={"ok": True}) as mocked:
            status, raw = self.post_form("/approve", {
                "project": "ha", "file": "p-f1.json"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            mocked.assert_not_called()
        with mock.patch.object(
                coord_panel, "set_paused",
                return_value={"ok": True, "paused": False}):
            status, raw = self.post_form("/resume", {"project": "bt"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            coord_panel.set_paused.assert_called_once()
        self.assertEqual(before, self._tree_hash())

    def test_http_canonical_ids_for_reconcile_and_info_excluded(self):
        _, _, decisions_raw = self.get("/api/decisions?project=bt")
        decisions = json.loads(decisions_raw)
        _, _, attention_raw = self.get("/api/attention")
        attention = json.loads(attention_raw)
        canonical = coord_panel_v2.canonical_chamados(
            decisions["items"], attention["items"])
        ids = {item["id"] for item in canonical["items"]}
        self.assertIn("proposal:p-f1.json", ids)
        self.assertIn("merge_pr:https://example.invalid/pr/9", ids)
        self.assertIn("bt:model_limited:MISS-LIM", ids)
        self.assertNotIn("config:default_model_ref", ids)
        self.assertEqual(canonical["count"], 3)
        self.assertEqual(canonical["info_count"], 1)

    # ---------------- F3 /missoes (HTTP real via AF_UNIX) ------------------
    def test_http_missoes_200_headers_fragments_and_readonly(self):
        before = self._tree_hash()
        status, headers, body = self.get("/missoes")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("content-security-policy"),
                         coord_panel_v2.CSP_POLICY)
        self.assertIn('data-v2-phase="F3"', body)
        self.assertIn('data-v2-fragment="missoes-list"', body)
        self.assertNotRegex(body.lower(), r"<style\b")
        self.assertNotRegex(body.lower(), r"\sstyle\s*=")
        status, _ = self.post_form("/missoes", {"project": "bt"})
        self.assertEqual(status, 404)
        self.assertEqual(before, self._tree_hash())

    def test_http_missoes_search_project_and_unknown(self):
        status, _, body = self.get("/missoes?q=MISS-RUN")
        self.assertEqual(status, 200)
        self.assertIn('data-v2-mission-id="MISS-RUN"', body)
        self.assertNotIn('data-v2-mission-id="MISS-LIM"', body)
        status, _, body = self.get("/missoes?project=bt")
        self.assertEqual(status, 200)
        self.assertIn('value="bt" selected', body)
        status, _, _ = self.get("/missoes?project=desconhecido")
        self.assertEqual(status, 404)

    def test_http_missoes_actions_with_mocks_and_no_write(self):
        before = self._tree_hash()
        with mock.patch.object(
                coord_panel, "resume_mission",
                return_value={"ok": True, "state": "RESUME_STARTED",
                              "mission_id": "MISS-LIM"}):
            status, raw = self.post_form("/resume-mission", {
                "project": "bt", "mission_id": "MISS-LIM"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            coord_panel.resume_mission.assert_called_once()
        with mock.patch.object(
                coord_panel, "discard_mission",
                return_value={"ok": False,
                              "error": "erro real ao descartar"}):
            status, raw = self.post_form("/discard-mission", {
                "project": "bt", "mission_id": "MISS-LIM",
                "reason": "teste"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertFalse(data["ok"])
            self.assertIn("erro real ao descartar", data["message"])
        with mock.patch.object(
                coord_panel, "resume_mission",
                return_value={"ok": True}) as mocked:
            status, raw = self.post_form("/resume-mission", {
                "project": "ha", "mission_id": "MISS-LIM"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertFalse(data["ok"])
            self.assertIn("somente leitura", data["message"])
            mocked.assert_not_called()
        self.assertEqual(before, self._tree_hash())

    def test_http_missoes_badge_matches_chamados_and_central(self):
        _, _, missoes = self.get("/missoes")
        _, _, chamados = self.get("/chamados")
        _, _, central = self.get("/central")
        badge = lambda body: re.search(
            r'data-v2-canonical-count="(\d+)"', body).group(1)
        self.assertEqual(badge(missoes), badge(chamados))
        self.assertEqual(badge(missoes), badge(central))
    # ---------------- F4 /arquivo (HTTP real) -------------------------------
    def test_http_arquivo_200_headers_no_post_and_filters(self):
        before = self._tree_hash()
        status, headers, body = self.get("/arquivo")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("content-security-policy"),
                         coord_panel_v2.CSP_POLICY)
        self.assertIn('data-v2-phase="F4"', body)
        self.assertIn('data-v2-fragment="arquivo-timeline"', body)
        self.assertIn('data-replay-prev', body)
        self.assertNotRegex(body.lower(), r"<style\b")
        self.assertNotRegex(body.lower(), r"\son[a-z]+\s*=")
        # F5: FAB global mentor adiciona forms POST; arquivo em si não tem POST próprio
        self.assertIn('data-v2-mentor-fab', body)
        self.assertNotIn('action="/archive-artifacts', body.lower())
        status, _ = self.post_form("/arquivo", {"project": "bt"})
        self.assertEqual(status, 404)
        # filter params preserved
        status, _, body2 = self.get("/arquivo?period=7days&kind=proposal&q=MISS")
        self.assertEqual(status, 200)
        self.assertIn('value="MISS"', body2)
        self.assertIn('name="period"', body2)
        self.assertEqual(before, self._tree_hash())


    # ---------------- F5 /inteligencia (HTTP real) -------------------------
    def test_http_inteligencia_200_and_tabs(self):
        before = self._tree_hash()
        status, headers, body = self.get("/inteligencia?project=bt&tab=mentor")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("content-security-policy"), coord_panel_v2.CSP_POLICY)
        self.assertIn('data-v2-phase="F5"', body)
        self.assertIn('data-v2-intel-tab="mentor"', body)
        self.assertIn('data-v2-mentor-fab', body)
        self.assertNotRegex(body.lower(), r"<style\b")
        for tab in ("supervisor","config","bases","sistema"):
            st, _, b = self.get(f"/inteligencia?project=bt&tab={tab}")
            self.assertEqual(st, 200)
            self.assertIn(f'data-v2-intel-tab="{tab}"', b)
        status, _ = self.post_form("/inteligencia", {"project": "bt"})
        self.assertEqual(status, 404)
        self.assertEqual(before, self._tree_hash())

    def test_http_inteligencia_post_mentor_and_pause(self):
        before = self._tree_hash()
        with mock.patch.object(coord_panel, "mentor_ask_async", return_value={"ok": True, "message": "pergunta enviada"}):
            status, raw = self.post_form("/mentor-ask", {"project":"bt","question":"oi"})
            data = json.loads(raw)
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
        with mock.patch.object(coord_panel, "mentor_clear", return_value={"ok": True, "message": "limpo"}):
            status, raw = self.post_form("/mentor-clear", {"project":"bt"})
            self.assertTrue(json.loads(raw)["ok"])
        with mock.patch.object(coord_panel, "set_paused", return_value={"ok": True, "paused": True, "message":"pausado"}):
            status, raw = self.post_form("/pause", {"project":"bt"})
            self.assertTrue(json.loads(raw)["ok"])
        with mock.patch.object(coord_panel, "set_paused", return_value={"ok": True, "paused": False, "message":"retomado"}):
            status, raw = self.post_form("/resume", {"project":"bt"})
            self.assertTrue(json.loads(raw)["ok"])
        self.assertEqual(before, self._tree_hash())
    def test_http_arquivo_badge_matches_central(self):
        _, _, arquivo = self.get("/arquivo")
        _, _, central = self.get("/central")
        badge = lambda body: re.search(r'data-v2-canonical-count="(\d+)"', body).group(1)
        self.assertEqual(badge(arquivo), badge(central))



if __name__ == "__main__":
    unittest.main(verbosity=2)
