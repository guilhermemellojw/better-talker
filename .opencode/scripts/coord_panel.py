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
import html
import json
import os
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
    return {
        "paused": (state_dir / "PAUSED").exists()
        or (dispatcher / "PAUSED").exists(),
        "usage": state.get("usage") or state.get("daily_usage"),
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

    missions = table(
        [[m["mission_id"], m["state"], m["agent"], m["attempt"],
          m["model"], m["block_reason"]] for m in snap["missions"]],
        ["missão", "estado", "agente", "tentativa", "modelo", "motivo"])
    proposals = table(
        [[p["file"],
          (p["data"] or {}).get("action")
          or ((p["data"] or {}).get("mission") or {}).get("mission_id")]
         for p in snap["proposals"]],
        ["proposta", "ação/missão"])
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
        f"<p>fila: {len(snap['queue'])} aguardando · "
        f"{'PAUSADO' if snap['paused'] else 'rodando'}</p>")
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
<p>Somente leitura (Fase 5, corte 1). Atualize a página para reler o estado.</p>
{section("Orçamento e fila", budget)}
{section("Escalações", escalations)}
{section("Propostas aguardando", proposals)}
{section("Missões", missions)}
{section("Resultados recentes", results)}
</body></html>"""


class Handler(BaseHTTPRequestHandler):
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
