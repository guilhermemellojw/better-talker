#!/usr/bin/env python3
"""Publicador de PR da Fase 4 (visão do aprovador, D-016) — DESLIGADO.

Fecha o ciclo diagnóstico->implementação->revisão: quando o
coordenador (Fase 3) escala ``pronto_para_pr``, este serviço faz
commit **só dos paths declarados**, push da branch e abertura do PR,
acompanha o CI e escala ``pronto_para_merge`` quando verde. Merge,
schema, TRUST e release continuam só com autorização expressa de
Guilherme — o token usado aqui é fine-grained, restrito a este
repositório, **sem permissão de merge** (Contents + Pull requests
write; sem Administration/Actions write) e nunca aparece em log,
argv, URL ou chat: vem de credencial cifrada via ``systemd-creds``
(``$CREDENTIALS_DIRECTORY/github-token``) ou arquivo 0600, igual à
senha do OpenCode na Fase 1.

Shell restrito por construção: nenhum ``shell=True``; só subcomandos
git de uma allowlist (status/diff/rev-parse/branch/checkout/add/
commit/push) com argumentos validados. Branch fora do padrão, path
absoluto/com ``..``/em ``.github/workflows/``, mudança staged fora
dos paths declarados ou item pedindo schema/TRUST/release bloqueiam
sem executar nada. Arquivo sujo **fora** dos paths declarados não
entra no commit e é reportado como intocado (caso real do BL-106).

Desligado em três camadas: unidade systemd não instalada; sem
``pr.json`` com ``"enabled": true`` ao lado do estado o ciclo
registra ``disabled`` sem ler token nem rede; ``PAUSED`` (mesmo kill
switch das Fases 2–3) bloqueia commit/push/PR novos. Orçamento:
teto de PRs publicados/dia (default 3) no ``pr.json``. Idempotente:
PR já aberto para a branch é reusado; nada é reenviado em UNKNOWN —
falha de rede no push/PR escala para reconciliação, sem retry cego.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Callable, Optional, Sequence

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_dispatcher_shadow as shadow  # noqa: E402

CONFIG_NAME = "pr.json"
STATE_NAME = "pr-state.json"
TOKEN_CREDENTIAL_NAME = "github-token"
DEFAULT_INTERVAL_SECONDS = 60.0
DEFAULT_MAX_PRS_PER_DAY = 3
GITHUB_API = "https://api.github.com"
_BRANCH_RE = re.compile(r"^(fix|feat|docs|chore)/[a-z0-9][a-z0-9._-]{2,80}$")
_ITEM_RE = re.compile(r"^[A-Z]+-\d+$")
_FORBIDDEN_PREFIXES = (".github/workflows/", ".github/actions/")
_ESCALATION_WORDS = ("schema", "trust", "release")
_GIT_ALLOWLIST = {"status", "diff", "rev-parse", "branch",
                  "checkout", "add", "commit", "push", "remote"}


def _log(record: dict[str, Any]) -> None:
    print(json.dumps(record, ensure_ascii=False, sort_keys=True),
          flush=True)


def _state_dir(state_path: str) -> str:
    return os.path.dirname(os.path.abspath(state_path))


def load_config(state_path: str,
                config_file: Optional[str] = None) -> dict[str, Any]:
    """pr.json; ausente = desligado. Inválido bloqueia (falha fechado)."""
    path = config_file or os.path.join(_state_dir(state_path),
                                       CONFIG_NAME)
    if not os.path.exists(path):
        return {"enabled": False, "config_present": False}
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        raise disp.DispatchError(
            f"configuração da Fase 4 ilegível ({path}): {exc}; "
            "nada publicado")
    if not isinstance(raw, dict):
        raise disp.DispatchError(
            "pr.json inválido: esperado objeto JSON; nada publicado")
    config: dict[str, Any] = {"config_present": True}
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise disp.DispatchError(
            "pr.json: 'enabled' deve ser true/false; nada publicado")
    config["enabled"] = enabled
    for field in ("owner", "repo", "base"):
        value = raw.get(field)
        if value is not None and (not isinstance(value, str)
                                  or not value.strip()
                                  or "/" in value and field != "base"):
            raise disp.DispatchError(
                f"pr.json: '{field}' inválido; nada publicado")
        config[field] = value
    config["base"] = config.get("base") or "main"
    max_prs = raw.get("max_prs_per_day", DEFAULT_MAX_PRS_PER_DAY)
    if isinstance(max_prs, bool) or not isinstance(max_prs, int) \
            or max_prs < 0:
        raise disp.DispatchError(
            "pr.json: 'max_prs_per_day' deve ser inteiro >= 0; "
            "nada publicado")
    config["max_prs_per_day"] = max_prs
    require = raw.get("require_checks", True)
    if not isinstance(require, bool):
        raise disp.DispatchError(
            "pr.json: 'require_checks' deve ser true/false")
    config["require_checks"] = require
    return config


def read_token(*, token_file: Optional[str] = None,
               environ: Optional[dict] = None) -> str:
    """Token do systemd-creds ou arquivo 0600; nunca logado."""
    environ = os.environ if environ is None else environ
    candidate = token_file
    if not candidate:
        cred_dir = environ.get("CREDENTIALS_DIRECTORY")
        if cred_dir:
            path = os.path.join(cred_dir, TOKEN_CREDENTIAL_NAME)
            if os.path.exists(path):
                candidate = path
    if not candidate or not os.path.exists(candidate):
        raise disp.DispatchError(
            "token GitHub ausente: esperado credencial cifrada "
            f"({TOKEN_CREDENTIAL_NAME}) via systemd-creds ou "
            "--token-file 0600; nada publicado")
    if not token_file:
        pass  # diretório de credenciais do systemd já é restrito
    else:
        mode = os.stat(candidate).st_mode & 0o777
        if mode & 0o077:
            raise disp.DispatchError(
                f"arquivo de token com permissão {mode:o}; "
                "exigido 0600 ou mais restrito; nada publicado")
    with open(candidate, encoding="utf-8") as handle:
        token = handle.read().strip()
    if not token:
        raise disp.DispatchError("token GitHub vazio; nada publicado")
    return token


def validate_branch(branch: str) -> str:
    if not _BRANCH_RE.match(branch or "") or ".." in branch \
            or branch.endswith(".lock"):
        raise disp.DispatchError(
            f"branch fora do padrão permitido: {branch!r}; "
            "nada executado")
    return branch


def validate_paths(paths: Sequence[str]) -> list[str]:
    if not paths:
        raise disp.DispatchError(
            "nenhum path declarado; commit sem escopo fechado "
            "não acontece")
    clean = []
    for path in paths:
        if not isinstance(path, str) or not path.strip() \
                or os.path.isabs(path) or ".." in path.split("/") \
                or path.startswith("-") \
                or any(path.startswith(p) for p in _FORBIDDEN_PREFIXES):
            raise disp.DispatchError(
                f"path fora do escopo permitido: {path!r}; "
                "nada executado (workflows são do mantenedor)")
        clean.append(path)
    return clean


def branch_for_item(item_id: str, slug: str = "") -> str:
    if not _ITEM_RE.match(item_id or ""):
        raise disp.DispatchError(f"item inválido: {item_id!r}")
    tail = re.sub(r"[^a-z0-9]+", "-", (slug or "").lower()).strip("-")
    branch = f"fix/{item_id.lower()}" + (f"-{tail}" if tail else "")
    return validate_branch(branch[:90].rstrip("-."))


class GitRunner:
    """Shell restrito: só git da allowlist, sem shell, argv validado."""

    def __init__(self, worktree: str,
                 runner: Callable[..., Any] = subprocess.run):
        self.worktree = worktree
        self._runner = runner

    def run(self, args: Sequence[str], *,
            env_extra: Optional[dict] = None) -> str:
        # Só -c credential.helper=... pode preceder o subcomando.
        rest = list(args)
        while rest[:1] == ["-c"]:
            if len(rest) < 2 or not rest[1].startswith(
                    "credential.helper="):
                raise disp.DispatchError(
                    "opção git fora da allowlist do publicador; "
                    "nada executado")
            rest = rest[2:]
        if any(a in ("--force", "-f", "--force-with-lease", "--hard",
                     "--delete", "-D") for a in rest):
            raise disp.DispatchError(
                "argumento destrutivo fora da allowlist do "
                "publicador; nada executado")
        if not rest or rest[0] not in _GIT_ALLOWLIST:
            raise disp.DispatchError(
                f"comando fora da allowlist do publicador: "
                f"{list(args)[:2]}; nada executado")
        env = dict(os.environ)
        env.update({"GIT_TERMINAL_PROMPT": "0",
                    "GIT_CONFIG_NOSYSTEM": "1"})
        if env_extra:
            env.update(env_extra)
        proc = self._runner(
            ["git", "-C", self.worktree, *args],
            capture_output=True, text=True, timeout=300, env=env)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-500:]
            raise disp.DispatchError(
                f"git {args[0]} falhou ({proc.returncode}): {detail}")
        return proc.stdout


def dirty_paths(git: GitRunner) -> tuple[list[str], list[str]]:
    """(staged, unstaged/untracked) do worktree."""
    staged, other = [], []
    for line in git.run(["status", "--porcelain"]).splitlines():
        if len(line) < 4:
            continue
        path = line[3:].split(" -> ")[-1].strip().strip('"')
        if line[0] not in " ?":
            staged.append(path)
        if line[1] != " " or line[:2] == "??":
            other.append(path)
    return staged, other


class GitHubClient:
    def __init__(self, token: str, *, api: str = GITHUB_API,
                 opener: Callable[..., Any] = urllib.request.urlopen):
        self._token = token
        self._api = api.rstrip("/")
        self._opener = opener

    def request(self, method: str, path: str,
                payload: Optional[dict] = None) -> Any:
        data = json.dumps(payload).encode() if payload else None
        req = urllib.request.Request(
            self._api + path, data=data, method=method, headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json"})
        try:
            with self._opener(req, timeout=60) as resp:
                body = resp.read().decode()
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise disp.DispatchError(
                f"GitHub API {method} {path} -> HTTP {exc.code}: "
                f"{detail}") from exc
        except OSError as exc:
            raise disp.DispatchError(
                f"GitHub API inacessível ({method} {path}): {exc}; "
                "reconciliar antes de reenviar") from exc

    def find_open_pr(self, owner: str, repo: str,
                     branch: str) -> Optional[dict]:
        found = self.request(
            "GET", f"/repos/{owner}/{repo}/pulls"
                   f"?state=open&head={owner}:{branch}")
        return found[0] if found else None

    def create_pr(self, owner: str, repo: str, *, branch: str,
                  base: str, title: str, body: str) -> dict:
        return self.request(
            "POST", f"/repos/{owner}/{repo}/pulls",
            {"title": title, "body": body, "head": branch,
             "base": base})

    def ci_state(self, owner: str, repo: str, sha: str) -> dict:
        runs = self.request(
            "GET", f"/repos/{owner}/{repo}/commits/{sha}/check-runs")
        checks = [{"name": r.get("name"), "status": r.get("status"),
                   "conclusion": r.get("conclusion")}
                  for r in runs.get("check_runs", [])]
        combined = self.request(
            "GET", f"/repos/{owner}/{repo}/commits/{sha}/status")
        statuses = [{"name": s.get("context"),
                     "status": "completed",
                     "conclusion": s.get("state")}
                    for s in combined.get("statuses", [])]
        all_checks = checks + statuses
        if not all_checks:
            state = "no_checks"
        elif any(c["status"] != "completed" for c in all_checks):
            state = "pending"
        elif all(c["conclusion"] in ("success", "skipped", "neutral")
                 for c in all_checks):
            state = "success"
        else:
            state = "failure"
        return {"state": state, "checks": all_checks}


def load_pr_state(state_path: str) -> dict[str, Any]:
    path = os.path.join(_state_dir(state_path), STATE_NAME)
    if not os.path.exists(path):
        return {"prs": {}}
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) and "prs" in data \
        else {"prs": {}}


def save_pr_state(state_path: str, data: dict[str, Any]) -> None:
    directory = _state_dir(state_path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    path = os.path.join(directory, STATE_NAME)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2,
                  sort_keys=True)
        handle.write("\n")
    os.replace(tmp, path)


def write_escalation(state_path: str, record: dict[str, Any]) -> str:
    directory = os.path.join(
        os.path.dirname(_state_dir(state_path))
        if os.path.basename(_state_dir(state_path)) == "dispatcher"
        else _state_dir(state_path), "escalations")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    digest = hashlib.sha256(json.dumps(
        record, sort_keys=True, default=str).encode()).hexdigest()[:12]
    path = os.path.join(
        directory, f"{record.get('action', 'escalate')}-{digest}.json")
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2,
                      sort_keys=True)
    return path


def publish(*, state_path: str, worktree: str, item_id: str,
            title: str, body: str, paths: Sequence[str],
            branch: Optional[str] = None, slug: str = "",
            config_file: Optional[str] = None,
            token_file: Optional[str] = None,
            git: Optional[GitRunner] = None,
            github: Optional[GitHubClient] = None,
            today: Optional[str] = None,
            source_mission_id: Optional[str] = None) -> dict[str, Any]:
    """Commit dos paths declarados + push + PR. Idempotente."""
    if os.path.exists(shadow.paused_path(state_path)):
        return {"mode": "pr_publisher", "paused": True, "posts": 0,
                "reason": "arquivo PAUSED presente (kill switch); "
                          "nenhum commit/push/PR novo"}
    config = load_config(state_path, config_file)
    if not config["enabled"]:
        return {"mode": "pr_publisher", "disabled": True, "posts": 0,
                "reason": "Fase 4 desligada: pr.json ausente ou "
                          "\"enabled\": false; ativação é decisão "
                          "do mantenedor"}
    if not config.get("owner") or not config.get("repo"):
        raise disp.DispatchError(
            "pr.json sem owner/repo; nada publicado")
    blob = f"{item_id} {title}".lower()
    if any(word in blob for word in _ESCALATION_WORDS):
        record = {"mode": "pr_publisher", "action": "escalate",
                  "item_id": item_id,
                  "reason": "item menciona schema/TRUST/release; "
                            "decisão expressa do mantenedor, "
                            "publicador não abre PR sozinho"}
        record["escalation_file"] = write_escalation(state_path, record)
        return record
    paths = validate_paths(paths)
    branch = validate_branch(branch) if branch else \
        branch_for_item(item_id, slug or title)
    state = load_pr_state(state_path)
    today = today or datetime.now().astimezone().date().isoformat()
    published_today = sum(
        1 for pr in state["prs"].values()
        if pr.get("published_on") == today)
    existing = state["prs"].get(branch)
    if not existing and published_today >= config["max_prs_per_day"]:
        return {"mode": "pr_publisher", "budget_exceeded": True,
                "posts": 0,
                "reason": f"teto de PRs do dia atingido "
                          f"({published_today}/"
                          f"{config['max_prs_per_day']}); "
                          "publicação pausada até o dia seguinte"}
    token = read_token(token_file=token_file) if github is None \
        else None
    git = git or GitRunner(worktree)
    github = github or GitHubClient(token or "")
    staged, other = dirty_paths(git)
    outside_staged = [p for p in staged if p not in paths]
    if outside_staged:
        raise disp.DispatchError(
            f"mudança staged fora dos paths declarados: "
            f"{outside_staged}; nada commitado — reconciliar "
            "manualmente")
    declared_dirty = [p for p in paths if p in staged or p in other]
    untouched = sorted(set(staged + other) - set(paths))
    current = git.run(["branch", "--show-current"]).strip()
    if current != branch:
        branches = git.run(["branch", "--list", branch]).strip()
        git.run(["checkout", branch] if branches
                else ["checkout", "-b", branch])
    committed = False
    if declared_dirty:
        git.run(["add", "--", *declared_dirty])
        git.run(["commit", "-m", title])
        committed = True
    sha = git.run(["rev-parse", "HEAD"]).strip()
    # Push com token só no ambiente do credential helper: nunca em
    # argv, URL ou log.
    helper = ("!f() { echo username=x-access-token; "
              "echo password=$BT_GITHUB_TOKEN; }; f")
    git.run(["-c", "credential.helper=", "-c",
             f"credential.helper={helper}", "push", "-u",
             "origin", branch],
            env_extra={"BT_GITHUB_TOKEN": token or ""}) \
        if token else git.run(["push", "-u", "origin", branch])
    pr = github.find_open_pr(config["owner"], config["repo"], branch)
    created = False
    if pr is None:
        pr = github.create_pr(
            config["owner"], config["repo"], branch=branch,
            base=config["base"], title=title, body=body)
        created = True
    record = {
        "mode": "pr_publisher", "action": "published",
        "item_id": item_id, "branch": branch, "head_sha": sha,
        "committed": committed, "paths": paths,
        "untouched_dirty": untouched,
        "pr_number": pr.get("number"), "pr_url": pr.get("html_url"),
        "pr_created": created, "ci_state": "pending",
        "published_on": (existing or {}).get("published_on") or today,
        "source_mission_id": source_mission_id
        or (existing or {}).get("source_mission_id"),
    }
    state["prs"][branch] = {k: record[k] for k in (
        "item_id", "branch", "head_sha", "pr_number", "pr_url",
        "published_on", "source_mission_id")}
    state["prs"][branch]["ci_state"] = "pending"
    save_pr_state(state_path, state)
    return record


def poll_ci(*, state_path: str, config_file: Optional[str] = None,
            token_file: Optional[str] = None,
            github: Optional[GitHubClient] = None) -> list[dict]:
    """Acompanha CI dos PRs publicados; verde escala pronto_para_merge.

    Somente leitura na API: nunca mergeia. ``PAUSED`` não bloqueia a
    leitura, mas nenhuma escalação nova nasce pausado.
    """
    config = load_config(state_path, config_file)
    if not config["enabled"] or not config.get("owner"):
        return [{"mode": "pr_publisher", "disabled": True,
                 "reason": "Fase 4 desligada; CI não consultado"}]
    state = load_pr_state(state_path)
    if not state["prs"]:
        return []
    github = github or GitHubClient(read_token(token_file=token_file))
    paused = os.path.exists(shadow.paused_path(state_path))
    results = []
    for branch, pr in sorted(state["prs"].items()):
        if pr.get("ci_state") in ("success", "failure"):
            continue
        ci = github.ci_state(config["owner"], config["repo"],
                             pr["head_sha"])
        changed = ci["state"] != pr.get("ci_state")
        pr["ci_state"] = ci["state"]
        record = {"mode": "pr_publisher", "branch": branch,
                  "pr_number": pr.get("pr_number"),
                  "pr_url": pr.get("pr_url"), "ci": ci}
        if ci["state"] == "success" or (
                ci["state"] == "no_checks"
                and not config["require_checks"]):
            record["action"] = "pronto_para_merge"
            record["reason"] = (
                "CI verde; merge continua só com autorização "
                "expressa do mantenedor (token do publicador não "
                "tem permissão de merge)")
            if changed and not paused:
                record["escalation_file"] = write_escalation(
                    state_path, record)
        elif ci["state"] == "failure":
            record["action"] = "escalate"
            record["reason"] = ("CI vermelho; correção volta ao "
                                "ciclo do coordenador, sem merge")
            if changed and not paused:
                record["escalation_file"] = write_escalation(
                    state_path, record)
        else:
            record["action"] = "ci_pending"
        if changed:
            results.append(record)
    save_pr_state(state_path, state)
    return results


def proposals_dir(state_path: str) -> str:
    state_dir = _state_dir(state_path)
    if os.path.basename(state_dir) == "dispatcher":
        return os.path.join(os.path.dirname(state_dir), "proposals")
    return os.path.join(state_dir, "proposals")


def publish_from_proposals(*, state_path: str,
                           config_file: Optional[str] = None,
                           token_file: Optional[str] = None,
                           git_factory: Optional[Callable] = None,
                           github: Optional[GitHubClient] = None,
                           ) -> list[dict]:
    """Publica propostas pronto_para_pr novas ou com correção nova.

    Branch já publicada não é pulada para sempre: quando a proposta
    traz um ``source_mission_id`` diferente do registrado (correção
    de CI aprovada em nova revisão, caso real do BL-098/#149), a
    correção é commitada e pushada na mesma branch, reusando o PR
    aberto. Mesma fonte = já publicado, não republica. Proposta sem
    fonte só republica se houver mudança suja nos paths declarados
    ou HEAD diferente do registrado, para não entrar em loop.
    """
    directory = proposals_dir(state_path)
    results = []
    if not os.path.isdir(directory):
        return results
    state = load_pr_state(state_path)
    processed: set[str] = set()
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(directory, name),
                      encoding="utf-8") as handle:
                proposal = json.load(handle)
        except (OSError, ValueError):
            continue
        if proposal.get("action") != "pronto_para_pr":
            continue
        branch = proposal.get("branch") or branch_for_item(
            proposal["item_id"], proposal.get("title", ""))
        if branch in processed:
            continue
        worktree = proposal.get("worktree") or ""
        existing = state["prs"].get(branch)
        if existing:
            source = proposal.get("source_mission_id")
            if source and source == existing.get("source_mission_id"):
                continue
            if not source:
                git = git_factory(worktree) if git_factory \
                    else GitRunner(worktree)
                staged, other = dirty_paths(git)
                declared = set(proposal.get("paths") or [])
                head = git.run(["rev-parse", "HEAD"]).strip()
                if not (declared & set(staged + other)) and \
                        head == existing.get("head_sha"):
                    continue
        record = publish(
            state_path=state_path, worktree=worktree,
            item_id=proposal["item_id"],
            title=proposal.get("title")
            or f"{proposal['item_id']}: ciclo aprovado",
            body=proposal.get("body") or (
                "Ciclo diagnóstico→implementação→revisão pela fila "
                "autônoma (D-016), revisão aprovada. Merge só com "
                "autorização expressa do mantenedor."),
            paths=proposal.get("paths") or [], branch=branch,
            config_file=config_file, token_file=token_file,
            git=git_factory(worktree) if git_factory else None,
            github=github,
            source_mission_id=proposal.get("source_mission_id"))
        if record.get("action") == "published" and proposal.get("cycle_id"):
            try:
                import coord_seat_worktrees as seat_worktrees
                seat_worktrees.release_cycle_seat(
                    state_path, proposal.get("cycle_id"))
            except Exception as exc:
                print(json.dumps({
                    "mode": "pr_publisher", "lease_release_error":
                    f"{type(exc).__name__}: {exc}",
                    "cycle_id": proposal.get("cycle_id")},
                    ensure_ascii=False), flush=True)
        results.append(record)
        processed.add(branch)
        state = load_pr_state(state_path)
    return results


def cycle(*, state_path: str, **kwargs: Any) -> list[dict]:
    records = publish_from_proposals(state_path=state_path, **kwargs)
    records.extend(poll_ci(state_path=state_path, **{
        k: v for k, v in kwargs.items()
        if k in ("config_file", "token_file", "github")}))
    return records


def run_loop(*, state_path: str,
             interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
             max_cycles: Optional[int] = None,
             sleep: Callable[[float], None] = time.sleep,
             log: Callable[[dict], None] = _log,
             **kwargs: Any) -> int:
    last_key = None
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        try:
            records = cycle(state_path=state_path, **kwargs)
        except (disp.DispatchError, OSError, ValueError) as exc:
            records = [{"mode": "pr_publisher", "blocked": True,
                        "reason": str(exc)}]
        for record in records:
            key = hashlib.sha256(json.dumps(
                record, sort_keys=True, default=str).encode()
            ).hexdigest()
            if key != last_key:
                log(record)
                last_key = key
        cycles += 1
        if max_cycles is not None and cycles >= max_cycles:
            break
        sleep(interval_seconds)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Publicador de PR da Fase 4 (D-016): desligado "
                    "sem pr.json com \"enabled\": true; nunca mergeia")
    parser.add_argument("--state", default=disp.DEFAULT_STATE)
    parser.add_argument("--config", help="pr.json (default: ao lado "
                                         "do estado)")
    parser.add_argument("--token-file",
                        help="arquivo 0600 com o token (default: "
                             "$CREDENTIALS_DIRECTORY/"
                             f"{TOKEN_CREDENTIAL_NAME})")
    parser.add_argument("--interval-seconds", type=float,
                        default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--once", action="store_true",
                        help="um ciclo e sai (validação manual)")
    args = parser.parse_args(argv)
    try:
        return run_loop(
            state_path=args.state,
            interval_seconds=args.interval_seconds,
            max_cycles=1 if args.once else None,
            config_file=args.config, token_file=args.token_file)
    except KeyboardInterrupt:
        _log({"mode": "pr_publisher", "stopped": True})
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
