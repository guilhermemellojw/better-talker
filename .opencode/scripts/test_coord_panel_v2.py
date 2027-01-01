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
        self.assertNotIn('method="post"', page.lower())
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
        self.assertIn('data-v2-action-pending="/resume"', page)
        self.assertRegex(page, r'data-v2-action-pending="/resume"[^>]*disabled')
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
        self.assertIn('data-v2-route-pending="/chamados"', page)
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
        page = coord_panel_v2.render_central(_ctx(scene=scene))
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
        self.assertRegex(page, r'data-v2-action-pending="/resume-mission"'
                               r'[^>]*disabled')
        self.assertIn("Acordar", page)
        # dirty: Ver chamado pendente F2
        self.assertRegex(page, r'data-v2-action-pending="/chamados"'
                               r'[^>]*disabled')
        self.assertIn("Ver chamado", page)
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
        self.assertIn("phase: 'F1.1'", js)
        self.assertNotIn("requestAnimationFrame", js)
        self.assertNotIn("cancelAnimationFrame", js)
        self.assertNotIn("method: 'POST'", js)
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
        self.assertNotIn('method="post"', body.lower())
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
            self.assertRegex(body, r'data-v2-action-pending="/resume"[^>]*disabled')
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
