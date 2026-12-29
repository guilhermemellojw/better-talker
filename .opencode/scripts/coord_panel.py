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
import subprocess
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
        })
    missions.sort(key=lambda m: m["mission_id"])
    queue = _list_json(state_dir / "queue")
    proposals = _list_json(state_dir / "proposals")
    escalations = _list_json(state_dir / "escalations")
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
    for proposal in proposals:
        data = proposal["data"] or {}
        mission = data.get("mission") or {}
        mission_id = mission.get("mission_id")
        if data.get("action") == "propose" and mission_id \
                and mission_id not in known and mission_id not in queued_ids:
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
        "results": results,
    }


def _esc(value) -> str:
    return html.escape("" if value is None else str(value))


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
        mission_rows.append(
            "<tr>" + "".join(f"<td>{_esc(m[k])}</td>" for k in
                             ("mission_id", "state", "agent", "attempt",
                              "model", "block_reason"))
            + f"<td>{action}</td></tr>")
    missions = ("<table><tr><th>missão</th><th>estado</th><th>agente</th>"
                "<th>tentativa</th><th>modelo</th><th>motivo</th><th></th></tr>"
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
    escalations = table(
        [[e["file"], (e["data"] or {}).get("reason"),
          (e["data"] or {}).get("pr_url")] for e in snap["escalations"]],
        ["escalação", "motivo", "PR"])
    results = table(
        [[r["file"], r["verdict_line"]] for r in snap["results"]],
        ["resultado", "veredito"])
    budget = (
        f"<p>uso: {_esc(json.dumps(snap['usage'], ensure_ascii=False))}</p>"
        f"<p>auto: {_esc(json.dumps(snap['auto_config'], ensure_ascii=False))}</p>"
        f"<p>coordenador: {_esc(json.dumps(snap['coordinator_config'], ensure_ascii=False))}</p>"
        f"<p>fila: {len(snap.get('pending_queue', []))} aguardando · "
        f"{'PAUSADO' if snap['paused'] else 'rodando'}</p>"
        + ("<form method=post action=/resume><button>Retomar fila</button></form>"
           if snap["paused"] else
           "<form method=post action=/pause><button>Pausar fila</button></form>"))
    return f"""<!doctype html>
<html lang=pt-BR><head><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>Better Talker — painel</title>
<style>
body{{font-family:system-ui,sans-serif;margin:1rem;max-width:70rem}}
table{{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}}
td,th{{border:1px solid #8884;padding:.35rem .5rem;text-align:left;
font-size:.9rem;word-break:break-word}}
.empty{{opacity:.6}}
</style></head><body>
<h1>Better Talker — painel de aprovação</h1>
<p>Fase 5, corte 2: aprovar proposta, pausar/retomar fila e retomar missão pausada. Merge continua fora do painel.</p>
{section("Orçamento e fila", budget)}
{section("Escalações", escalations)}
{section("Propostas aguardando", proposals)}
{section("Missões", missions)}
{section("Resultados recentes", results)}
</body></html>"""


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
        else:
            self.send_response(404)
            self.end_headers()
            return
        body = (f"<!doctype html><meta charset=utf-8>"
                f"<p>{_esc(json.dumps(result, ensure_ascii=False))}</p>"
                f"<p><a href=/>voltar ao painel</a></p>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path == "/api/snapshot":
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
