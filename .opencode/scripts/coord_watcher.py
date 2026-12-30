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


def cleanup_backlog():
    """Remove do backlog itens com PR mergeado e abre PR de limpeza."""
    import re
    subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=REPO,
                   capture_output=True, text=True)
    out = subprocess.run(
        ["gh", "pr", "list", "--state", "merged", "--limit", "30",
         "--json", "title"], cwd=REPO, capture_output=True, text=True)
    try:
        titles = [pr["title"] for pr in json.loads(out.stdout or "[]")]
    except Exception:
        return
    show = subprocess.run(
        ["git", "show", "origin/main:docs/operations/BACKLOG.md"],
        cwd=REPO, capture_output=True, text=True)
    if show.returncode != 0:
        return
    text = show.stdout
    removed = []
    for title in titles:
        if title.lower().startswith(("docs", "backlog")):
            continue
        for item in re.findall(r"\b(BL-\d+)\b", title):
            pattern = re.compile(
                r"^### " + item + r" — .*?(?=^### |\Z)", re.M | re.S)
            if pattern.search(text):
                text = pattern.sub("", text)
                text = re.sub(r"^\| \d+ \| " + item + r" .*\n", "",
                              text, flags=re.M)
                removed.append(item)
    if not removed:
        return
    branch = "docs/limpeza-backlog-" + "-".join(sorted(set(removed))).lower()
    wt = Path("/tmp/bt-limpeza")
    subprocess.run(["git", "worktree", "remove", "--force", str(wt)],
                   cwd=REPO, capture_output=True, text=True)
    subprocess.run(["git", "branch", "-D", branch], cwd=REPO,
                   capture_output=True, text=True)
    subprocess.run(["git", "worktree", "add", "-B", branch, str(wt),
                    "origin/main"], cwd=REPO, capture_output=True, text=True)
    (wt / "docs/operations/BACKLOG.md").write_text(text, encoding="utf-8")
    for cmd in (["git", "add", "docs/operations/BACKLOG.md"],
                ["git", "commit", "-m",
                 "docs(backlog): remove itens concluídos " +
                 ", ".join(sorted(set(removed)))],
                ["git", "push", "-f", "-u", "origin", branch],
                ["gh", "pr", "create", "--title",
                 "Backlog: remove " + ", ".join(sorted(set(removed))),
                 "--body", "Limpeza automática após merge."]):
        subprocess.run(cmd, cwd=wt, capture_output=True, text=True)
    subprocess.run(["git", "worktree", "remove", "--force", str(wt)],
                   cwd=REPO, capture_output=True, text=True)
    print("limpeza backlog", removed, flush=True)


def sync_backlog():
    """Sincroniza backlog local com origin/main (30/12/2026)."""
    subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=REPO,
                   capture_output=True, text=True)
    show = subprocess.run(
        ["git", "show", "origin/main:docs/operations/BACKLOG.md"],
        cwd=REPO, capture_output=True, text=True)
    if show.returncode == 0 and show.stdout:
        (REPO / "docs/operations/BACKLOG.md").write_text(
            show.stdout, encoding="utf-8")

def auto_approve():
    """Aprova propostas sozinho (autorizado por Guilherme em 30/12/2026)."""
    if (STATE / "PAUSED").exists() or (STATE / "dispatcher/PAUSED").exists():
        return
    for proposal in sorted((STATE / "proposals").glob("*.json")):
        out = subprocess.run(
            ["python3", str(REPO / ".opencode/scripts/coord_coordinator.py"),
             "--backlog", str(REPO / "docs/operations/BACKLOG.md"),
             "--approve-proposal", str(proposal)],
            capture_output=True, text=True)
        print("auto-aprovada", proposal.name, out.stdout[-200:], flush=True)
        if '"blocked": true' in out.stdout:
            arquivo = STATE / "proposals-arquivo"
            arquivo.mkdir(exist_ok=True)
            proposal.rename(arquivo / proposal.name)

def repetition_guard():
    """AUTO-8: ciclo correção/revisão longo pausa e escala."""
    import re
    counts = {}
    for result in (STATE / "results").glob("MISS-*-CORRECAO-*.md"):
        item = re.match(r"MISS-(BL\d+)-CORRECAO-(\d+)", result.stem)
        if item:
            counts[item.group(1)] = max(counts.get(item.group(1), 0),
                                        int(item.group(2)))
    for item, n in counts.items():
        if n >= 15:
            (STATE / "PAUSED").write_text(
                f"ciclo {item} com {n} correções; revisar com Guilherme\n",
                encoding="utf-8")
            print("repetição detectada", item, n, flush=True)
            return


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
        repetition_guard()
        auto_approve()
        cleanup_backlog()
        sync_backlog()
        time.sleep(60)


if __name__ == "__main__":
    main()
