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


def _auto_config():
    try:
        data = json.loads((STATE / "dispatcher" / "auto.json").read_text(
            encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _flag(name):
    return _auto_config().get(name) is True


def _paused():
    return (STATE / "PAUSED").exists() or \
        (STATE / "dispatcher" / "PAUSED").exists()


def cleanup_backlog():
    """Remove do backlog itens com PR mergeado e abre PR de limpeza.

    Desligado por padrão: exige ``watcher_cleanup_backlog: true`` no
    auto.json. Respeita PAUSED, ignora PRs antigos anteriores ao último
    commit do backlog, ignora PRs de limpeza/docs, não usa force push
    e usa staging exclusivo em mktemp -d 0700.
    """
    import os
    import re
    import shutil
    import tempfile
    if not _flag("watcher_cleanup_backlog") or _paused():
        return
    subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=REPO,
                   capture_output=True, text=True)
    cutoff_out = subprocess.run(
        ["git", "log", "-1", "--format=%cI", "origin/main", "--",
         "docs/operations/BACKLOG.md"],
        cwd=REPO, capture_output=True, text=True)
    cutoff = cutoff_out.stdout.strip()
    out = subprocess.run(
        ["gh", "pr", "list", "--state", "merged", "--limit", "30",
         "--json", "number,title,mergedAt"],
        cwd=REPO, capture_output=True, text=True)
    try:
        prs = json.loads(out.stdout or "[]")
    except Exception:
        return
    show = subprocess.run(
        ["git", "show", "origin/main:docs/operations/BACKLOG.md"],
        cwd=REPO, capture_output=True, text=True)
    if show.returncode != 0:
        return
    text = show.stdout
    removed = []
    for pr in prs:
        title = str(pr.get("title") or "")
        if title.startswith("Backlog:") or title.startswith("docs(backlog)"):
            continue
        merged_at = str(pr.get("mergedAt") or "")
        if cutoff and merged_at and merged_at <= cutoff:
            continue
        for item in re.findall(r"\b(BL-\d+)\b", title):
            pattern = re.compile(
                r"^### " + item + r" — .*?(?=^### |\Z)", re.M | re.S)
            if pattern.search(text):
                text = pattern.sub("", text)
                text = re.sub(r"^\| \d+ \| " + item + r" .*\n", "",
                              text, flags=re.M)
                if item not in removed:
                    removed.append(item)
    if not removed:
        return
    branch = "docs/limpeza-backlog-" + "-".join(sorted(set(removed))).lower()
    open_pr = subprocess.run(
        ["gh", "pr", "list", "--head", branch, "--state", "open",
         "--json", "number"],
        cwd=REPO, capture_output=True, text=True)
    try:
        if json.loads(open_pr.stdout or "[]"):
            print("limpeza backlog: PR aberto já existe para", branch,
                  flush=True)
            return
    except Exception:
        return
    parent = Path(tempfile.mkdtemp(prefix="bt-limpeza-"))
    os.chmod(parent, 0o700)
    wt = parent / "wt"
    try:
        add = subprocess.run(
            ["git", "worktree", "add", "-B", branch, str(wt),
             "origin/main"], cwd=REPO, capture_output=True, text=True)
        if add.returncode != 0:
            print("limpeza backlog: worktree falhou", add.stderr[-200:],
                  flush=True)
            return
        (wt / "docs/operations/BACKLOG.md").write_text(text,
                                                       encoding="utf-8")
        for cmd in (
                ["git", "add", "docs/operations/BACKLOG.md"],
                ["git", "commit", "-m",
                 "docs(backlog): remove itens concluídos " +
                 ", ".join(sorted(set(removed)))],
                ["git", "push", "--force-with-lease", "-u", "origin", branch],
                ["gh", "pr", "create", "--title",
                 "Backlog: remove " + ", ".join(sorted(set(removed))),
                 "--body", "Limpeza automática após merge."]):
            done = subprocess.run(cmd, cwd=wt, capture_output=True, text=True)
            if done.returncode != 0:
                print("limpeza backlog: comando falhou", cmd[0], cmd[1],
                      done.stderr[-200:], flush=True)
                return
        print("limpeza backlog", removed, flush=True)
    finally:
        subprocess.run(["git", "worktree", "remove", str(wt)],
                       cwd=REPO, capture_output=True, text=True)
        shutil.rmtree(parent, ignore_errors=True)


def auto_approve():
    """Aprova propostas automaticamente só com flag explícita no auto.json."""
    if not _flag("watcher_auto_approve") or _paused():
        return
    archive = STATE / "proposals-arquivo"
    archive.mkdir(exist_ok=True)
    for proposal in sorted((STATE / "proposals").glob("*.json")):
        out = subprocess.run(
            ["python3", str(REPO / ".opencode/scripts/coord_coordinator.py"),
             "--backlog", str(REPO / "docs/operations/BACKLOG.md"),
             "--approve-proposal", str(proposal)],
            capture_output=True, text=True)
        print("auto-aprovada", proposal.name, out.stdout[-200:], flush=True)
        if out.returncode == 0 or '"blocked": true' in out.stdout:
            target = archive / proposal.name
            if target.exists():
                target = archive / f"{proposal.stem}-{int(time.time())}.json"
            proposal.rename(target)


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
                   "--worktree", str(REPO),
                   "--seat-worktrees"]
            if paths:
                cmd += ["--paths", *paths]
            out = subprocess.run(cmd, capture_output=True, text=True)
            print(mission_id, out.stdout[-300:], flush=True)
            SEEN.write_text(json.dumps(sorted(seen)))
        repetition_guard()
        auto_approve()
        cleanup_backlog()
        time.sleep(60)


if __name__ == "__main__":
    main()
