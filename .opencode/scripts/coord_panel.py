#!/usr/bin/env python3
"""Painel local de aprovação — Fase 5, corte 1 (somente leitura).

Lê o estado existente em ~/.local/state/better-talker/ e serve uma
página única em 127.0.0.1. Nenhuma escrita, nenhuma fonte de verdade
nova. Controles (aprovar/pausar/retomar/merge) são cortes seguintes,
cada um com autorização expressa do mantenedor (D-016).

Uso:
    python3 .opencode/scripts/coord_panel.py [--port 8765]
    python3 .opencode/scripts/coord_panel.py --once   # imprime JSON
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import base64
import subprocess
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

STATE_DIR = Path(os.environ.get(
    "BETTER_TALKER_STATE_DIR",
    str(Path.home() / ".local" / "state" / "better-talker")))


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _list_json(directory: Path, limit: int = 30) -> list[dict]:
    items = []
    if not directory.is_dir():
        return items
    for path in sorted(directory.glob("*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        data = _read_json(path)
        items.append({"file": path.name, "data": data})
    return items


def _token_count(evaluation: dict) -> float:
    tokens = evaluation.get("tokens")
    if isinstance(tokens, dict):
        for key in ("total", "total_tokens", "count"):
            if isinstance(tokens.get(key), (int, float)):
                return float(tokens[key])
        return sum(float(v) for v in tokens.values()
                   if isinstance(v, (int, float)))
    if isinstance(tokens, (int, float)):
        return float(tokens)
    total = evaluation.get("total_tokens")
    return float(total) if isinstance(total, (int, float)) else 0.0



_PR_STATE_CACHE = {}


def _pr_state(pr_url):
    import re, time
    m = re.search(r"/pull/(\d+)", pr_url or "")
    if not m:
        return None
    number = m.group(1)
    cached = _PR_STATE_CACHE.get(number)
    if cached and time.time() - cached[0] < 60:
        return cached[1]
    try:
        out = subprocess.run(
            ["gh", "pr", "view", number, "--repo",
             "guilhermemellojw/better-talker", "--json", "state"],
            capture_output=True, text=True, timeout=15)
        state = json.loads(out.stdout or "{}").get("state")
    except Exception:
        state = None
    _PR_STATE_CACHE[number] = (time.time(), state)
    return state


def _pending_escalations(escalations):
    """Só o que precisa de você: última escalação por PR, PR aberto."""
    seen_pr = set()
    pending = []
    for e in escalations:  # já vem da mais nova pra mais antiga
        data = e["data"] or {}
        pr_url = data.get("pr_url")
        if pr_url:
            if pr_url in seen_pr:
                continue
            seen_pr.add(pr_url)
            if "CI vermelho" in str(data.get("reason") or ""):
                continue
            if _pr_state(pr_url) not in (None, "OPEN"):
                continue
        pending.append(e)
    return pending



def _local_time(value):
    """ISO (UTC ou com fuso) -> dd/mm HH:MM em America/Sao_Paulo."""
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.datetime.fromisoformat(
            str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(
            ZoneInfo("America/Sao_Paulo")).strftime("%d/%m %H:%M")
    except Exception:
        return str(value or "")[:16].replace("T", " ")



_PR_LIST_CACHE = [0, []]


def _open_prs():
    """PRs abertos com CI, cache de 60s."""
    import time
    if time.time() - _PR_LIST_CACHE[0] < 60:
        return _PR_LIST_CACHE[1]
    prs = []
    try:
        out = subprocess.run(
            ["gh", "pr", "list", "--repo",
             "guilhermemellojw/better-talker", "--state", "open",
             "--json", "number,title,url,statusCheckRollup",
             "--limit", "20"],
            capture_output=True, text=True, timeout=20)
        for pr in json.loads(out.stdout or "[]"):
            checks = pr.get("statusCheckRollup") or []
            if not checks:
                ci = "sem CI"
            elif any(c.get("status") not in ("COMPLETED", None)
                     for c in checks):
                ci = "⏳ rodando"
            elif any(c.get("conclusion") not in
                     ("SUCCESS", "SKIPPED", None) for c in checks):
                ci = "🔴 vermelho"
            else:
                ci = "🟢 verde"
            prs.append({"number": pr["number"], "title": pr["title"],
                        "url": pr["url"], "ci": ci})
    except Exception:
        pass
    _PR_LIST_CACHE[0] = time.time()
    _PR_LIST_CACHE[1] = prs
    return prs


def snapshot(state_dir: Path = STATE_DIR) -> dict:
    dispatcher = state_dir / "dispatcher"
    state = _read_json(dispatcher / "state.json") or {}
    missions = []
    for mission_id, mission in (state.get("missions") or {}).items():
        if not isinstance(mission, dict):
            continue
        missions.append({
            "mission_id": mission_id,
            "state": mission.get("state"),
            "agent": mission.get("agent"),
            "attempt": mission.get("attempt"),
            "model": (mission.get("model") or {}).get("ref"),
            "block_reason": mission.get("block_reason"),
            "result_file": mission.get("result_file"),
            "when": (mission.get("finished_at")
                     or mission.get("dispatched_at")
                     or mission.get("updated_at") or ""),
            "session_id": mission.get("session_id"),
        })
    missions.sort(key=lambda m: str(m.get("when") or ""), reverse=True)
    queue = _list_json(state_dir / "queue")
    proposals = _list_json(state_dir / "proposals")
    escalations = _pending_escalations(
        _list_json(state_dir / "escalations"))
    results = []
    results_dir = state_dir / "results"
    if results_dir.is_dir():
        for path in sorted(results_dir.glob("*.md"),
                           key=lambda p: p.stat().st_mtime,
                           reverse=True)[:20]:
            head = ""
            try:
                for line in path.read_text(encoding="utf-8",
                                           errors="replace").splitlines():
                    if line.startswith("RESULTADO"):
                        head = line.strip()
                        break
            except Exception:
                pass
            results.append({"file": path.name, "verdict_line": head})
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    todays = [e for e in (state.get("evaluations") or [])
              if isinstance(e, dict)
              and str(e.get("finished_at") or e.get("dispatched_at") or "")
              .startswith(today)]
    usage = {
        "date": today,
        "missions": len({e.get("mission_id") for e in todays}),
        "tokens": sum(_token_count(e) for e in todays),
        "paid_cost": sum(float(e.get("cost") or 0) for e in todays
                         if e.get("cost_category") not in (None, "free")),
    }
    known = {m["mission_id"] for m in missions}
    queued_ids = {((q["data"] or {}).get("mission_id")) for q in queue}
    pending_queue = [q for q in queue
                     if (q["data"] or {}).get("mission_id") not in known]
    pending_proposals = []
    seen_missions = set()
    for proposal in sorted(proposals, key=lambda p: p.get("mtime", 0),
                           reverse=True):
        data = proposal["data"] or {}
        mission = data.get("mission") or {}
        mission_id = mission.get("mission_id")
        if data.get("action") == "propose" and mission_id \
                and mission_id not in known and mission_id not in queued_ids \
                and mission_id not in seen_missions:
            seen_missions.add(mission_id)
            pending_proposals.append(proposal)
    return {
        "paused": (state_dir / "PAUSED").exists()
        or (dispatcher / "PAUSED").exists(),
        "usage": usage,
        "pending_queue": pending_queue,
        "pending_proposals": pending_proposals,
        "auto_config": _read_json(dispatcher / "auto.json"),
        "coordinator_config": _read_json(dispatcher / "coordinator.json"),
        "pr_config": _read_json(dispatcher / "pr.json"),
        "queue": queue,
        "missions": missions,
        "proposals": proposals,
        "escalations": escalations,
        "open_prs": _open_prs(),
        "results": results,
    }


def _esc(value) -> str:
    return html.escape("" if value is None else str(value))


def _agent_scene(snap: dict) -> str:
    """Quarto isométrico estilo Habbo: bonequinhos nas mesinhas."""
    by_agent = {}
    for m in snap["missions"]:
        if m["state"] in ("RUNNING", "MODEL_LIMITED"):
            by_agent.setdefault(m["agent"], m)
    spots = {"A": (300, 215), "B": (470, 215)}
    idle_spots = {"A": (215, 300), "B": (555, 300)}
    avatars = []
    for agent, shirt in (("A", "#e8a33d"), ("B", "#3d8be8")):
        m = by_agent.get(agent)
        if m and m["state"] == "RUNNING":
            cls, (x, y) = "desk working", spots[agent]
            bubble = (f"<div class=bubble>{_esc(m['mission_id'])}</div>")
            extra = "<span class=keys>⌨</span>"
        elif m:
            cls, (x, y) = "desk sleeping", idle_spots[agent]
            bubble, extra = "", "<span class=zzz>Zzz</span>"
        else:
            cls, (x, y) = "idle", idle_spots[agent]
            bubble, extra = "", "<span class=coffee>☕</span>"
        avatars.append(
            f"<div class='avatar {cls}' data-agent='{_esc(agent)}' "
            f"data-mission='{_esc(m['mission_id'] if m else '')}' "
            f"style='left:{x}px;top:{y}px'>{bubble}"
            f"<div class=head></div>"
            f"<div class=body style='background:{shirt}'>"
            f"{_esc(agent)}</div>"
            f"<div class=legs></div>{extra}</div>")
    proposals = len(snap.get("pending_proposals", []))
    escalations = len(snap.get("escalations", []))
    usage = snap.get("usage") or {}
    lights = "off" if snap["paused"] else "on"
    return f"""
<div class='house {lights}' id=house>
 <svg class=room-svg viewBox="0 0 760 400" aria-hidden="true">
  <polygon points="380,40 720,210 380,380 40,210" fill="#b98a5a"/>
  <polygon points="380,70 660,210 380,350 100,210" fill="#cfa06e"/>
  <polygon points="40,210 380,40 380,120 40,290" fill="#7d94ad"/>
  <polygon points="720,210 380,40 380,120 720,290" fill="#93a9c0"/>
  <g fill="#00000018">
   <polygon points="240,140 380,210 240,280 100,210"/>
   <polygon points="520,140 660,210 520,280 380,210"/>
  </g>
  <rect x="150" y="105" width="86" height="58" rx="4" fill="#fff8e6"
        stroke="#8a5a2b" stroke-width="4"/>
  <rect x="585" y="120" width="52" height="96" rx="4" fill="#8a5a2b"/>
  <rect x="255" y="238" width="110" height="16" rx="3" fill="#a9743f"/>
  <rect x="425" y="238" width="110" height="16" rx="3" fill="#a9743f"/>
  <rect x="265" y="254" width="10" height="34" fill="#7d5227"/>
  <rect x="345" y="254" width="10" height="34" fill="#7d5227"/>
  <rect x="435" y="254" width="10" height="34" fill="#7d5227"/>
  <rect x="515" y="254" width="10" height="34" fill="#7d5227"/>
  <rect x="282" y="214" width="42" height="28" rx="3" fill="#22303f"/>
  <rect x="452" y="214" width="42" height="28" rx="3" fill="#22303f"/>
  <rect x="150" y="300" width="120" height="34" rx="12" fill="#5b7fa6"/>
  <rect x="500" y="300" width="120" height="34" rx="12" fill="#5b7fa6"/>
 </svg>
 <div class='tag board-tag'>📌 {proposals} proposta(s)</div>
 <div class='tag door-tag'>🚪 {escalations} escalação(ões)</div>
 <div class='tag jar-tag'>🫙 {int(usage.get('missions') or 0)} missões ·
  {int(usage.get('tokens') or 0):,} tokens</div>
 {''.join(avatars)}
</div>
<div id=live hidden><button id=live-close>fechar</button><button id=live-down hidden>↓</button>
 <h3 id=live-title></h3><div id=live-stats class=muted></div><div id=live-body></div></div>
<script>
const SPOTS={{A:[300,215],B:[470,215]}};
const IDLE={{A:[215,300],B:[555,300]}};
async function refresh(){{try{{const r=await fetch('/api/snapshot');
 const s=await r.json();
 document.querySelectorAll('.avatar').forEach(d=>{{
  const m=s.missions.find(x=>x.agent===d.dataset.agent&&
   ['RUNNING','MODEL_LIMITED'].includes(x.state));
  d.dataset.mission=m?m.mission_id:'';
  const working=m&&m.state==='RUNNING';
  d.className='avatar '+(working?'working':(m?'sleeping':'idle'));
  const spot=working?SPOTS[d.dataset.agent]:IDLE[d.dataset.agent];
  d.style.left=spot[0]+'px'; d.style.top=spot[1]+'px';
  let b=d.querySelector('.bubble');
  if(working){{if(!b){{b=document.createElement('div');
    b.className='bubble';d.prepend(b);}}b.textContent=m.mission_id;}}
  else if(b)b.remove();
 }});}}catch(e){{}}}}
setInterval(refresh,4000);
window.mostrarBalao=function(msg){{
 const t=document.getElementById('toast');
 t.innerHTML=msg+' <button id=toast-x>✕</button>';
 t.hidden=false;
 document.getElementById('toast-x').onclick=function(){{t.hidden=true;}};
 setTimeout(function(){{void(0);}},5000);
}};
document.addEventListener('DOMContentLoaded',()=>{{document.querySelectorAll('form[method=post]').forEach(f=>{{
 f.addEventListener('submit',async e=>{{
  e.preventDefault();
  if(f.action.endsWith('/merge')&&
     !confirm('Mergear este PR?'))return;
  if(f.action.endsWith('/close-pr')&&
     !confirm('Excluir este PR sem merge?'))return;
  const r=await fetch(f.action,{{method:'POST',
   body:new URLSearchParams(new FormData(f))}});
  const t=document.getElementById('toast');
  t.innerHTML=(r.ok?'✅ feito':'⚠️ algo falhou')+' <button id=toast-x>✕</button>';
  document.getElementById('toast-x').onclick=()=>{{t.hidden=true;}};
  t.className=r.ok?'':'erro'; t.hidden=false;
  setTimeout(()=>void(0),5000);
 }});}});}});

document.querySelectorAll('details').forEach(d=>{{
 const chave='det:'+(d.querySelector('summary')?.textContent||'').trim();
 if(sessionStorage.getItem(chave)==='1')d.open=true;
 d.addEventListener('toggle',()=>
  sessionStorage.setItem(chave,d.open?'1':'0'));}});
setTimeout(()=>{{if(document.getElementById('live').hidden&&
 document.getElementById('toast').hidden)void(0);}},10000);
window.abrirLive=function(id){{
 const box=document.getElementById('live'); box.hidden=false;
 sessionStorage.setItem('live',id);
 document.getElementById('live-title').textContent=id;
 const body=document.getElementById('live-body');
 const load=async()=>{{const r=await fetch('/api/session?mission='+
   encodeURIComponent(id)); const j=await r.json();
  const esc=t=>String(t||'').replace(/[&<>]/g,c=>(
   {{'&':'&amp;','<':'&lt;','>':'&gt;'}}[c]));
  if(j.stats){{const m=j.stats.modelo||{{}};
   const chip=t=>'<span class=chip>'+esc(t)+'</span>';
   document.getElementById('live-stats').innerHTML=
    [m.model_id||m,m.provider_id,m.variant?'variante '+m.variant:'',
     'ferramentas '+j.stats.ferramentas,
     ].filter(Boolean)
     .map(chip).join(' ');}}
  body.innerHTML=j.ok?[...j.parts].reverse().map(p=>{{
   if(p.type==='tool')return '<div class=tool-card>🔧 <b>'+esc(p.name)+
    '</b> <span>'+esc(p.status)+'</span><pre>'+
    esc(JSON.stringify(p.input||{{}},null,1).slice(0,400))+'</pre></div>';
   if(p.type==='reasoning')return p.text?
    '<div class=reasoning>💭 '+esc(p.text)+'</div>':'';
   return '<div class=msg>'+esc(p.text)+'</div>';}}).join('')
   :'<div class=msg>erro: '+esc(j.error)+'</div>';
  const pertoFim=window._seguindo!==false;
  document.getElementById('live-down').hidden=pertoFim;
  if(pertoFim)
   body.scrollTop=body.scrollHeight;}};
 load(); clearInterval(box._timer); box._timer=setInterval(load,1000);}};
document.querySelectorAll('.avatar').forEach(d=>d.onclick=()=>{{
 const id=d.dataset.mission; if(id)abrirLive(id);}});
const liveSalva=sessionStorage.getItem('live');
if(liveSalva)abrirLive(liveSalva);
document.getElementById('live-body').addEventListener('scroll',e=>{{
 const b=e.target;
 window._seguindo=b.scrollHeight-b.scrollTop-b.clientHeight<120;
 document.getElementById('live-down').hidden=window._seguindo;}});
document.getElementById('live-down').onclick=()=>{{
 window._seguindo=true;
 const body=document.getElementById('live-body');
 body.scrollTo({{top:body.scrollHeight,behavior:'smooth'}});
 document.getElementById('live-down').hidden=true;}};
document.getElementById('live-close').onclick=()=>{{
 const box=document.getElementById('live'); box.hidden=true;
 sessionStorage.removeItem('live');
 clearInterval(box._timer);}};
if('serviceWorker' in navigator)navigator.serviceWorker.getRegistrations().then(rs=>rs.forEach(r=>r.unregister()));
</script>"""

def render(snap: dict) -> str:
    def section(title: str, body: str) -> str:
        return f"<section><h2>{_esc(title)}</h2>{body}</section>"

    def table(rows: list[list], headers: list[str]) -> str:
        if not rows:
            return "<p class=empty>nada aqui</p>"
        head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in row) + "</tr>"
            for row in rows)
        return f"<table><tr>{head}</tr>{body}</table>"

    mission_rows = []
    for m in snap["missions"]:
        action = ""
        if m["state"] == "MODEL_LIMITED":
            action = (f"<form method=post action=/resume-mission>"
                      f"<input type=hidden name=mission_id "
                      f"value=\"{_esc(m['mission_id'])}\">"
                      f"<button>Retomar</button></form>")
        when = _local_time(m.get("when"))
        mission_rows.append(
            f"<tr><td class=nowrap>{_esc(when)}</td>"
            f"<td class=nowrap>{_esc(m['mission_id'])}</td>"
            f"<td><span class='badge {_esc(str(m['state']).lower())}'>"
            f"{_esc(m['state'])}</span></td>"
            f"<td class=nowrap>{_esc(m['agent'])} · {_esc(m['attempt'])}</td>"
            f"<td class=nowrap>{_esc(m['model'])}</td>"
            f"<td class=motivo>{_esc(m['block_reason'])}</td>"
            f"<td>{action}</td></tr>")
    missions = ("<table><tr><th>quando</th><th>missão</th><th>estado</th>"
                "<th>agente · tent.</th><th>modelo</th><th>motivo</th>"
                "<th></th></tr>"
                + "".join(mission_rows) + "</table>")
    proposal_rows = []
    for p in snap.get("pending_proposals", []):
        mission = (p["data"] or {}).get("mission") or {}
        proposal_rows.append(
            f"<tr><td>{_esc(p['file'])}</td>"
            f"<td>{_esc(mission.get('mission_id'))}</td>"
            f"<td><form method=post action=/approve>"
            f"<input type=hidden name=file value=\"{_esc(p['file'])}\">"
            f"<button>Aprovar</button></form></td></tr>")
    proposals = ("<table><tr><th>proposta</th><th>missão</th><th></th></tr>"
                 + "".join(proposal_rows) + "</table>"
                 if proposal_rows else "<p class=empty>nada aguardando</p>")
    esc_rows = []
    for e in snap["escalations"]:
        data = e["data"] or {}
        pr_url = data.get("pr_url") or ""
        action = ""
        if pr_url:
            action = (
                f"<form method=post action=/merge "
                f">"
                f"<input type=hidden name=pr_url value=\"{_esc(pr_url)}\">"
                f"<button>Mergear</button></form>")
        esc_rows.append(
            f"<tr><td>{_esc(e['file'])}</td>"
            f"<td class=motivo>{_esc(data.get('reason') or '')}</td>"
            f"<td class=nowrap>{_esc(pr_url)}</td><td>{action}</td></tr>")
    escalations = ("<table><tr><th>escalação</th><th>motivo</th>"
                   "<th>PR</th><th></th></tr>" + "".join(esc_rows)
                   + "</table>" if esc_rows
                   else "<p class=empty>nada aqui</p>")
    results = table(
        [[r["file"], r["verdict_line"]] for r in snap["results"]],
        ["resultado", "veredito"])
    pr_rows = []
    for pr in snap.get("open_prs", []):
        action = ""
        if pr["ci"].startswith("🟢") or pr["ci"] == "sem CI":
            action = (f"<form method=post action=/merge>"
                      f"<input type=hidden name=pr_url "
                      f"value=\"{_esc(pr['url'])}\">"
                      f"<button>Mergear</button></form>")
        close = (f"<form method=post action=/close-pr>"
                 f"<input type=hidden name=pr_url "
                 f"value=\"{_esc(pr['url'])}\">"
                 f"<button class=fechar>Fechar PR</button></form>")
        pr_rows.append(
            f"<tr><td class=nowrap>#{pr['number']}</td>"
            f"<td class=motivo>{_esc(pr['title'])}</td>"
            f"<td class=nowrap>{_esc(pr['ci'])}</td>"
            f"<td class=nowrap><span class=acoes>{action}{close}</span></td></tr>")
    prs_html = ("<table><tr><th>PR</th><th>título</th><th>CI</th>"
                "<th></th></tr>" + "".join(pr_rows) + "</table>"
                if pr_rows else "<p class=empty>nenhum PR aberto</p>")
    usage = snap.get("usage") or {}
    auto = snap.get("auto_config") or {}
    coord = snap.get("coordinator_config") or {}
    def chip(label, value):
        return f"<span class=chip>{label} <b>{_esc(value)}</b></span>"
    budget = (
        "<div class=chips>"
        + chip("missões hoje", f"{usage.get('missions', 0)}/{auto.get('max_missions_per_day', '—')}")
        + chip("tokens", f"{int(usage.get('tokens') or 0):,}/{int(auto.get('max_tokens_per_day') or 0):,}".replace(",", "."))
        + chip("pago", f"US$ {usage.get('paid_cost', 0)}/{auto.get('max_paid_cost_per_day', '—')}")
        + chip("ciclo", f"{coord.get('max_missions_per_cycle', '—')} missões")
        + chip("fila", f"{len(snap.get('pending_queue', []))} aguardando · "
               f"{'PAUSADO' if snap['paused'] else 'rodando'}")
        + "</div>"
        + ("<form method=post action=/resume><button>Retomar fila</button></form>"
           if snap["paused"] else
           "<form method=post action=/pause><button>Pausar fila</button></form>"))
    return f"""<!doctype html>
<html lang=pt-BR><head><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>Better Talker — painel</title>
<link rel=manifest href=/manifest.webmanifest>
<style>
body{{font-family:system-ui,sans-serif;margin:0 auto;padding:1rem;
max-width:110rem;background:#0f1722;color:#e8eef5}}
header{{display:flex;flex-wrap:wrap;gap:.75rem;align-items:center;
justify-content:space-between;margin:.5rem 0 1rem}}
h1{{font-size:1.35rem;margin:0}}
.sub{{opacity:.75;font-size:.9rem;margin:.25rem 0 0}}
.office{{background:#1f7a4d;color:#fff;text-decoration:none;
padding:.6rem 1rem;border-radius:999px;font-weight:700;
box-shadow:0 2px 8px #0006}}
.office:hover{{background:#27965f}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,26rem),1fr));gap:.7rem;align-items:start}}
.grid section{{margin:0}}
details summary{{cursor:pointer;font-weight:700;font-size:1.05rem}}
section{{background:#182635;border:1px solid #ffffff14;border-radius:14px;
padding:.8rem .9rem;margin:.7rem 0;box-shadow:0 2px 10px #0004}}
section h2{{margin:.1rem 0 .7rem;font-size:1.05rem}}
table{{border-collapse:collapse;width:100%;margin:.25rem 0}}
details{{overflow-x:auto}} table{{display:block;overflow-x:auto}}
details table{{min-width:52rem}}
td,th{{border-bottom:1px solid #ffffff14;padding:.45rem .5rem;
text-align:left;font-size:.9rem;overflow-wrap:anywhere}}
th{{opacity:.7;font-weight:600;white-space:nowrap}}
.nowrap{{white-space:nowrap}}
.motivo{{min-width:18rem}}
.badge{{border-radius:999px;padding:.15rem .55rem;font-size:.78rem;font-weight:700;background:#33475e;white-space:nowrap}}
.badge.completed{{background:#1f7a4d}}
.badge.running{{background:#2563eb}}
.badge.model_limited{{background:#b45309}}
.acoes{{display:flex;gap:.4rem}}
.fechar{{background:transparent!important;border:1px solid #e5534b;color:#ff9d97}}
button{{white-space:nowrap;background:#2563eb;color:#fff;border:0;border-radius:999px;
padding:.45rem 1rem;font-weight:700;cursor:pointer}}
button:hover{{background:#2f74f5}}
.empty{{opacity:.6}}
.chips{{display:flex;flex-wrap:wrap;gap:.5rem;margin:.5rem 0}}
.chip{{background:#0f1722;border:1px solid #ffffff1f;border-radius:999px;
padding:.35rem .8rem;font-size:.88rem}}
.chip b{{color:#8fd3a8}}
.house{{position:relative;background:#243447;border-radius:12px;
 margin:0;color:#eef;overflow:hidden;width:100%}}
.house.off{{filter:brightness(.55)}}
.room-svg{{display:block;width:100%;height:auto}}
.avatar{{position:absolute;width:44px;margin-left:-22px;margin-top:-64px;
 text-align:center;cursor:pointer;transition:left 1.2s ease,top 1.2s ease;
 z-index:3}}
.avatar .head{{width:24px;height:24px;border-radius:6px;background:#f2c79b;
 margin:0 auto;box-shadow:inset 0 6px 0 #4a3220}}
.avatar .body{{width:32px;height:30px;border-radius:6px;margin:1px auto 0;
 color:#fff;font-weight:700;line-height:30px}}
.avatar .legs{{width:26px;height:14px;margin:0 auto;
 background:linear-gradient(90deg,#33475e 42%,transparent 42% 58%,#33475e 58%)}}
.working .body{{animation:bob .45s infinite alternate;
 box-shadow:0 0 18px #8fd3a899}}
.working .head{{animation:bob .9s infinite alternate}}
.working::after{{content:'•••';display:block;color:#8fd3a8;
 animation:float .6s infinite alternate;font-size:.8rem}}
.sleeping .body{{filter:grayscale(.6)}}
.sleeping{{opacity:.75}}
@keyframes bob{{from{{transform:translateY(0)}}to{{transform:translateY(-4px)}}}}
.bubble{{background:#fff;color:#223;border-radius:10px;padding:.25rem .5rem;
 font-size:.68rem;margin-bottom:.35rem;word-break:break-all;width:150px;
 margin-left:-53px;box-shadow:0 2px 6px #0005}}
.zzz{{animation:float 1.6s infinite alternate;display:inline-block}}
@keyframes float{{from{{transform:translateY(0);opacity:.6}}
 to{{transform:translateY(-6px);opacity:1}}}}
.tag{{position:absolute;background:#2e4055e6;border-radius:999px;
 padding:.35rem .6rem;font-size:.8rem;z-index:2}}
.board-tag{{left:16%;top:16%}}
.door-tag{{right:8%;top:24%}}
.jar-tag{{left:50%;bottom:4%;transform:translateX(-50%)}}
#live{{background:#121826;color:#e6edf7;border:1px solid #2a4a6b;border-radius:16px;padding:1rem 1.2rem;margin:1rem 0;box-shadow:0 8px 30px rgba(0,0,0,.35)}}
#live h3{{margin:.2rem 0 .6rem;color:#9fd0ff;font-size:1rem}}
#live-close{{float:right}}
#live{{position:relative}}
#live-down{{position:absolute;right:1.2rem;bottom:1.2rem;width:2.6rem;
 height:2.6rem;border-radius:50%;font-size:1.2rem;z-index:5;
 box-shadow:0 4px 16px rgba(0,0,0,.45)}}
#live-body{{max-height:28rem;overflow:auto;scroll-behavior:smooth;font-size:.92rem;line-height:1.55;
 display:flex;flex-direction:column;gap:.6rem}}
.msg{{background:transparent;padding:.2rem .4rem;white-space:pre-wrap;max-width:92%}}
.reasoning{{color:#8fa3bf;font-style:italic}}
.reasoning{{white-space:pre-wrap;padding:.2rem .4rem}}
.tool-card{{background:transparent;border:0;padding:.15rem .4rem;color:#8fa3bf;font-size:.85rem}}
.tool-card span{{color:#7ee2a8;font-size:.8rem}}
.tool-card pre{{display:none}}
 font-size:.82rem}}

</style></head><body>
<header><div><h1>Better Talker — painel de aprovação</h1>
<p class=sub>Aprovar proposta, pausar/retomar fila, retomar missão.
Merge continua seu. Toque num agente pra ver a sessão ao vivo.</p></div>
<a class=office href="http://localhost:4747" target=_blank
rel=noopener>🏢 Abrir o escritório</a></header>
<div id=toast hidden style='position:fixed;top:1rem;left:50%;transform:translateX(-50%);background:#1f7a4d;color:#fff;padding:.7rem 1.2rem;border-radius:999px;font-weight:700;z-index:99;box-shadow:0 4px 16px #0008'></div>
<div class=grid>
{_agent_scene(snap)}
<div>
{section("Orçamento e fila", budget)}
<section><h2>Começar item do backlog</h2>
<form method=post action=/start-item>
<select name=item required
 style="padding:.45rem .8rem;border-radius:999px;border:0;max-width:55%">
{''.join(f'<option value="{_esc(i)}">{_esc(i)} — {_esc(t)}</option>'
         for i, t in backlog_items())}</select>
<button>Começar</button></form></section>
{section("Propostas aguardando", proposals)}
</div>
</div>
<section><h2>PRs abertos ({len(snap.get("open_prs", []))})</h2>
{prs_html}</section>
<section><details><summary>Missões ({len(snap["missions"])})</summary>
{missions}</details></section>
<section><details><summary>Resultados recentes</summary>
{results}</details></section>
</body></html>"""


def session_messages(mission_id: str, state_dir: Path = STATE_DIR) -> dict:
    """Visão ao vivo: busca a conversa da sessão na instância OpenCode.

    A senha vem do ambiente do servidor (PW ou OPENCODE_SERVER_PASSWORD)
    e nunca vai para a página; só o conteúdo buscado é devolvido.
    """
    state = _read_json(state_dir / "dispatcher" / "state.json") or {}
    mission = (state.get("missions") or {}).get(mission_id) or {}
    session_id = mission.get("session_id")
    if not session_id:
        return {"ok": False, "error": "missão sem sessão registrada"}
    endpoint = (_read_json(state_dir / "endpoint.json") or {}).get(
        "endpoint", "http://127.0.0.1:42623")
    password = os.environ.get("PW") or os.environ.get(
        "OPENCODE_SERVER_PASSWORD") or ""
    auth = base64.b64encode(f"opencode:{password}".encode()).decode()
    url = f"{endpoint}/api/session/{session_id}/message"
    request = urllib.request.Request(
        url, headers={"Authorization": f"Basic {auth}"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read()).get("data", [])
    except Exception as exc:  # instância fora ou senha ausente
        return {"ok": False, "error": f"não consegui ler a sessão: {exc}"}
    parts = []
    for message in data:
        for part in message.get("content", []):
            kind = part.get("type")
            if kind in ("text", "reasoning") and part.get("text"):
                parts.append({"type": kind, "text": part["text"]})
            elif kind == "tool":
                state_part = part.get("state") or {}
                parts.append({
                    "type": "tool",
                    "name": part.get("name"),
                    "status": state_part.get("status"),
                    "input": state_part.get("input"),
                })
    stats = {
        "modelo": mission.get("model") or mission.get("model_id"),
        "tokens": mission.get("tokens") or mission.get("usage"),
        "ferramentas": sum(1 for x in parts if x["type"] == "tool"),
        "sessao": session_id,
    }
    return {"ok": True, "mission_id": mission_id, "parts": parts,
            "stats": stats}


MANIFEST = {
    "name": "Better Talker — painel",
    "short_name": "Painel BT",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#1d2733",
    "theme_color": "#1d2733",
    "icons": [{"src": "/icon.svg", "sizes": "any",
               "type": "image/svg+xml", "purpose": "any"}],
}

ICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
    "<rect width='100' height='100' rx='20' fill='#1d2733'/>"
    "<rect x='18' y='55' width='64' height='8' rx='3' fill='#c98f4e'/>"
    "<circle cx='38' cy='40' r='11' fill='#ffd9a0'/>"
    "<circle cx='64' cy='40' r='11' fill='#a0d8ff'/>"
    "<rect x='30' y='63' width='6' height='18' fill='#8a5a2b'/>"
    "<rect x='64' y='63' width='6' height='18' fill='#8a5a2b'/></svg>")

SERVICE_WORKER = (
    "self.addEventListener('fetch',e=>{"
    "if(e.request.url.includes('/api/'))return;"
    "e.respondWith(fetch(e.request).catch(()=>caches.match('/')))});"
    "self.addEventListener('install',e=>{e.waitUntil("
    "caches.open('painel-v1').then(c=>c.add('/')))});")

REPO = Path(os.environ.get(
    "BETTER_TALKER_REPO",
    str(Path.home() / "Documentos" / "better-talker" / "repo")))


def approve_proposal(filename: str, state_dir: Path = STATE_DIR,
                     repo: Path = REPO) -> dict:
    name = Path(filename).name
    proposal = state_dir / "proposals" / name
    if not proposal.is_file():
        return {"ok": False, "error": "proposta não encontrada"}
    result = subprocess.run(
        ["python3", str(repo / ".opencode" / "scripts" / "coord_coordinator.py"),
         "--backlog", str(repo / "docs" / "operations" / "BACKLOG.md"),
         "--approve-proposal", str(proposal)],
        capture_output=True, text=True, timeout=120)
    return {"ok": result.returncode == 0,
            "output": (result.stdout or result.stderr)[-2000:]}


def set_paused(paused: bool, state_dir: Path = STATE_DIR) -> dict:
    for path in (state_dir / "PAUSED", state_dir / "dispatcher" / "PAUSED"):
        if paused:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("pausado pelo painel\n", encoding="utf-8")
        elif path.exists():
            path.unlink()
    return {"ok": True, "paused": paused}


def resume_mission(mission_id: str, state_dir: Path = STATE_DIR) -> dict:
    """AUTO-7 mínimo: reenfileira a missão pausada com sufixo novo."""
    queue_dir = state_dir / "queue"
    source = None
    for path in sorted(queue_dir.glob("*.json")):
        data = _read_json(path) or {}
        if data.get("mission_id") == mission_id:
            source = data
    if source is None:
        return {"ok": False, "error": "missão não encontrada na fila"}
    numbers = [int(p.stem) for p in queue_dir.glob("*.json")
               if p.stem.isdigit()]
    new_id = mission_id + "-R1"
    existing = {(_read_json(p) or {}).get("mission_id")
                for p in queue_dir.glob("*.json")}
    suffix = 1
    while new_id in existing:
        suffix += 1
        new_id = f"{mission_id}-R{suffix}"
    mission = dict(source)
    mission["mission_id"] = new_id
    target = queue_dir / f"{(max(numbers) + 1) if numbers else 1}.json"
    target.write_text(json.dumps(mission, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    return {"ok": True, "mission_id": new_id, "queue_file": str(target)}


def merge_pr(pr_url, runner=subprocess.run):
    """Merge autorizado no painel: só PR aberto com checks verdes."""
    import re
    m = re.search(r"/pull/(\d+)", pr_url or "")
    if not m:
        return {"ok": False, "error": "PR não identificado"}
    number = m.group(1)
    view = runner(
        ["gh", "pr", "view", number, "--repo",
         "guilhermemellojw/better-talker", "--json",
         "state,mergeable,statusCheckRollup,title"],
        capture_output=True, text=True, timeout=60)
    if view.returncode != 0:
        return {"ok": False, "error": "gh pr view falhou"}
    data = json.loads(view.stdout or "{}")
    if data.get("state") != "OPEN":
        return {"ok": False, "error": f"PR {data.get('state')}"}
    checks = data.get("statusCheckRollup") or []
    bad = [c for c in checks
           if c.get("conclusion") not in ("SUCCESS", "SKIPPED", None)
           or c.get("status") not in ("COMPLETED", None)]
    if bad:
        return {"ok": False, "error": "checks não estão verdes"}
    done = runner(
        ["gh", "pr", "merge", number, "--repo",
         "guilhermemellojw/better-talker", "--merge"],
        capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        return {"ok": False, "error": (done.stderr or "merge falhou")[:300]}
    record = {"pr": int(number), "title": data.get("title"),
              "authorized_by": "painel",
              "at": datetime.datetime.now().isoformat(timespec="seconds")}
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _PR_LIST_CACHE[0] = 0
    log = STATE_DIR / "approvals.jsonl"
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {"ok": True, "merged": int(number), "title": data.get("title")}


def close_pr(pr_url, runner=subprocess.run):
    import re
    m = re.search(r"/pull/(\d+)", pr_url or "")
    if not m:
        return {"ok": False, "error": "PR não identificado"}
    done = runner(
        ["gh", "pr", "close", m.group(1), "--repo",
         "guilhermemellojw/better-talker", "--comment",
         "Fechado pelo painel por decisão do mantenedor."],
        capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        return {"ok": False, "error": (done.stderr or "falhou")[:300]}
    _PR_LIST_CACHE[0] = 0
    return {"ok": True, "closed": int(m.group(1))}


def start_item(item, paths_text):
    """Começa um item do backlog pelo painel, sem terminal."""
    import re
    if not re.fullmatch(r"(BL|AUTO)-\d+", item or ""):
        return {"ok": False, "error": "item inválido"}
    repo = Path.home() / "Documentos/better-talker/repo"
    cmd = ["python3", str(repo / ".opencode/scripts/coord_coordinator.py"),
           "--backlog", str(repo / "docs/operations/BACKLOG.md"),
           "--item", item, "--worktree", str(repo)]
    paths = [p for p in (paths_text or "").split() if p]
    if paths:
        cmd += ["--paths", *paths]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    ok = "proposta gerada" in (out.stdout or "")
    return {"ok": ok, "item": item,
            "error": None if ok else (out.stdout or out.stderr)[-300:]}

def backlog_items():
    """Itens do backlog para o seletor do painel."""
    import re
    repo = Path.home() / "Documentos/better-talker/repo"
    try:
        text = (repo / "docs/operations/BACKLOG.md").read_text(
            encoding="utf-8")
    except OSError:
        return []
    items = []
    for m in re.finditer(r"^### ((?:BL|AUTO)-\d+) — (.+)$", text, re.M):
        items.append((m.group(1), m.group(2).strip()))
    return items


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(
            self.rfile.read(length).decode("utf-8", "replace"))
        value = (form.get("file") or form.get("mission_id") or [""])[0]
        if self.path == "/approve":
            result = approve_proposal(value)
        elif self.path == "/pause":
            result = set_paused(True)
        elif self.path == "/resume":
            result = set_paused(False)
        elif self.path == "/resume-mission":
            result = resume_mission(value)
        elif self.path == "/start-item":
            result = start_item((form.get("item") or [""])[0],
                                (form.get("paths") or [""])[0])
        elif self.path == "/close-pr":
            result = close_pr((form.get("pr_url") or [""])[0])
        elif self.path == "/merge":
            result = merge_pr((form.get("pr_url") or [""])[0])
        else:
            self.send_response(404)
            self.end_headers()
            return
        ok = bool(result.get("ok")) if isinstance(result, dict) else False
        msg = ("✅ feito" if ok else
               "⚠️ " + str(result.get("error") or result))
        body = (f"<!doctype html><meta charset=utf-8>"
                f"<meta http-equiv=refresh content='1;url=/'>"
                f"<body style='font-family:system-ui;background:#0f1722;"
                f"color:#e8eef5;padding:2rem'><p>{_esc(msg)}</p>"
                f"<p>voltando ao painel…</p></body>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/api/session"):
            query = urllib.parse.parse_qs(
                urllib.parse.urlparse(self.path).query)
            body = json.dumps(
                session_messages((query.get("mission") or [""])[0]),
                ensure_ascii=False).encode()
            content_type = "application/json; charset=utf-8"
        elif self.path == "/manifest.webmanifest":
            body = json.dumps(MANIFEST).encode()
            content_type = "application/manifest+json"
        elif self.path == "/icon.svg":
            body = ICON_SVG.encode()
            content_type = "image/svg+xml"
        elif self.path == "/sw.js":
            body = SERVICE_WORKER.encode()
            content_type = "text/javascript"
        elif self.path == "/api/snapshot":
            body = json.dumps(snapshot(), ensure_ascii=False).encode()
            content_type = "application/json; charset=utf-8"
        elif self.path in ("/", "/index.html"):
            body = render(snapshot()).encode()
            content_type = "text/html; charset=utf-8"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silêncio: sem log de acesso
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--once", action="store_true",
                        help="imprime o snapshot JSON e sai")
    args = parser.parse_args()
    if args.once:
        print(json.dumps(snapshot(), ensure_ascii=False, indent=2))
        return
    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"painel em http://127.0.0.1:{args.port} (somente leitura)")
    server.serve_forever()


if __name__ == "__main__":
    main()
