#!/usr/bin/env python3
"""Vigia resultados e gera a próxima proposta do ciclo sozinho."""
from __future__ import annotations
import json, subprocess, time
from pathlib import Path

HOME = Path.home()
STATE = HOME / ".local/state/better-talker"
REPO = HOME / "Documentos/better-talker/repo"
SEEN = STATE / "watcher-seen.json"


def mission_paths(mission_id):
    for folder in ("proposals", "queue"):
        for path in (STATE / folder).glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            mission = data.get("mission") or data
            if mission.get("mission_id") == mission_id:
                paths = mission.get("paths") or data.get("paths")
                if paths:
                    return list(paths)
    return []


def main():
    seen = set(json.loads(SEEN.read_text()) if SEEN.exists() else [])
    while True:
        backlog = REPO / "docs/operations/BACKLOG.md"
        for result in sorted((STATE / "results").glob("MISS-*.md")):
            mission_id = result.stem
            if mission_id in seen:
                continue
            seen.add(mission_id)
            paths = mission_paths(mission_id)
            cmd = ["python3", str(REPO / ".opencode/scripts/coord_coordinator.py"),
                   "--backlog", str(backlog),
                   "--source-mission-id", mission_id,
                   "--worktree", str(REPO)]
            if paths:
                cmd += ["--paths", *paths]
            out = subprocess.run(cmd, capture_output=True, text=True)
            print(mission_id, out.stdout[-300:], flush=True)
            SEEN.write_text(json.dumps(sorted(seen)))
        time.sleep(15)


if __name__ == "__main__":
    main()
