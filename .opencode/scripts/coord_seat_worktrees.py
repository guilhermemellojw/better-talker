#!/usr/bin/env python3
"""AUTO-11 corte 1: worktree por assento (A/B atuais).

Cada assento tem uma worktree própria em
``<state_dir>/worktrees/worker-<n>``, criada a partir do commit base do
repositório principal. O ciclo nasce na worktree do assento que o pegou
e os passos seguintes do mesmo ciclo continuam nela (o handoff entre
agentes precisa ver as mesmas mudanças). O repositório principal do
mantenedor fica fora do caminho dos agentes.

Regras de segurança:

- worktree suja nunca é descartada: o assento bloqueia e exige
  reconciliação;
- worktree existente precisa pertencer ao mesmo repositório git;
- antes de um novo ciclo, a worktree do assento é limpa e recolocada no
  commit base (``origin/main`` quando existe; senão ``main``/``HEAD``);
- nada aqui faz commit, push ou merge.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

SEAT_WORKTREES = {
    "A": "worker-1",
    "B": "worker-2",
    "C": "worker-3",
    "D": "worker-4",
    "E": "worker-5",
}


class SeatWorktreeError(RuntimeError):
    """Bloqueio seguro do assento (worktree suja/ambígua/indisponível)."""


def state_root(state_path: str | os.PathLike) -> Path:
    path = Path(state_path).resolve()
    if path.parent.name == "dispatcher":
        return path.parent.parent
    return path.parent


def worktree_root(state_path: str | os.PathLike) -> Path:
    return state_root(state_path) / "worktrees"


MAX_WORKERS = 8


def seat_name(agent: str) -> str:
    raw = str(agent or "")
    if re.fullmatch(r"worker-[1-9][0-9]*", raw):
        return raw
    name = SEAT_WORKTREES.get(raw.upper())
    if not name:
        raise SeatWorktreeError(
            f"papel {agent!r} não possui assento worktree configurado "
            f"(assentos: {sorted(SEAT_WORKTREES)})")
    return name


def worktree_path(state_path: str | os.PathLike, agent: str) -> Path:
    return worktree_root(state_path) / seat_name(agent)


def _git(path: Path, *args: str, timeout: float = 20.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(path), *args],
        capture_output=True, text=True, timeout=timeout)


def _base_ref(repo: Path, *, fetch: bool = True) -> str:
    if fetch:
        try:
            has_origin = _git(repo, "remote", "get-url", "origin",
                              timeout=5).returncode == 0
            if has_origin:
                # Best-effort: rede indisponível não impede usar o
                # origin/main local já conhecido.
                _git(repo, "fetch", "origin", "main", "--quiet",
                     timeout=20)
        except Exception:
            pass
    for ref in ("origin/main", "main", "HEAD"):
        try:
            out = _git(repo, "rev-parse", "--verify", "--quiet",
                       f"{ref}^{{commit}}")
            if out.returncode == 0 and out.stdout.strip():
                return ref
        except Exception:
            continue
    raise SeatWorktreeError(
        f"não foi possível resolver commit base em {repo}")


def _same_repository(repo: Path, target: Path) -> bool:
    try:
        a = _git(repo, "rev-parse", "--git-common-dir")
        b = _git(target, "rev-parse", "--git-common-dir")
        if a.returncode != 0 or b.returncode != 0:
            return False
        pa = Path(a.stdout.strip())
        pb = Path(b.stdout.strip())
        if not pa.is_absolute():
            pa = repo / pa
        if not pb.is_absolute():
            pb = target / pb
        return pa.resolve() == pb.resolve()
    except Exception:
        return False


def ensure_seat_worktree(repo: str | os.PathLike,
                         state_path: str | os.PathLike,
                         seat: str, *,
                         fetch: bool = True) -> str:
    """Garante worktree limpa do assento (worker-N ou papel A-E)."""
    agent = seat_name(seat)
    repo_path = Path(repo).resolve()
    if not repo_path.is_dir():
        raise SeatWorktreeError(f"repositório base inexistente: {repo_path}")
    top = _git(repo_path, "rev-parse", "--is-inside-work-tree")
    if top.returncode != 0 or top.stdout.strip() != "true":
        raise SeatWorktreeError(
            f"repositório base não é git: {repo_path}")
    target = worktree_path(state_path, agent).resolve()
    root = worktree_root(state_path).resolve()
    if target.exists():
        inside = _git(target, "rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            raise SeatWorktreeError(
                f"worktree do assento {agent} existe mas não é git: {target}")
        if not _same_repository(repo_path, target):
            raise SeatWorktreeError(
                f"worktree do assento {agent} pertence a outro repositório: "
                f"{target}")
        status = _git(target, "status", "--porcelain=v1", "-uall")
        if status.returncode != 0:
            raise SeatWorktreeError(
                f"não foi possível ler status da worktree {target}: "
                f"{status.stderr.strip()[:200]}")
        if status.stdout.strip():
            changed = [line.strip() for line in status.stdout.splitlines()
                       if line.strip()][:8]
            raise SeatWorktreeError(
                f"worktree do assento {agent} suja em {target} "
                f"({'; '.join(changed)}); não descartada — reconciliar "
                "antes do próximo ciclo")
        base = _base_ref(repo_path, fetch=fetch)
        checkout = _git(target, "checkout", "--detach", base)
        if checkout.returncode != 0:
            raise SeatWorktreeError(
                f"não foi possível recolocar worktree {target} em {base}: "
                f"{checkout.stderr.strip()[:200]}")
        after = _git(target, "status", "--porcelain=v1", "-uall")
        if after.returncode != 0 or after.stdout.strip():
            raise SeatWorktreeError(
                f"worktree {target} ficou suja após checkout de {base}")
        return str(target)
    base = _base_ref(repo_path, fetch=fetch)
    try:
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
    except OSError as exc:
        raise SeatWorktreeError(
            f"não foi possível criar diretório de worktrees {root}: {exc}")
    add = _git(repo_path, "worktree", "add", "--detach", str(target), base)
    if add.returncode != 0:
        raise SeatWorktreeError(
            f"git worktree add falhou para {target} em {base}: "
            f"{(add.stderr or add.stdout).strip()[:300]}")
    status = _git(target, "status", "--porcelain=v1", "-uall")
    if status.returncode != 0 or status.stdout.strip():
        raise SeatWorktreeError(
            f"worktree recém-criada {target} não está limpa")
    return str(target)


def ensure_cycle_worktree(repo: str | os.PathLike,
                          state_path: str | os.PathLike,
                          agent: str, *,
                          fetch: bool = True) -> str:
    """Compatível com o corte 1: agente A-E -> worker-N."""
    return ensure_seat_worktree(repo, state_path, agent, fetch=fetch)


def configured_workers(state_path: str | os.PathLike,
                       default: int = 1) -> int:
    """Lê ``workers`` do auto.json ao lado do estado (1..MAX_WORKERS)."""
    root = state_root(state_path)
    candidates = [root / "dispatcher" / "auto.json", root / "auto.json"]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
        value = data.get("workers", default) if isinstance(data, dict) else default
        if isinstance(value, bool) or not isinstance(value, int) or \
                not 1 <= value <= MAX_WORKERS:
            return default
        return value
    return default


def _leases_path(state_path: str | os.PathLike) -> Path:
    return worktree_root(state_path) / "seat-leases.json"


@contextlib.contextmanager
def _lease_lock(state_path: str | os.PathLike):
    path = worktree_root(state_path)
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock_path = path / "seat-leases.lock"
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(lock_path), flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _read_leases(state_path: str | os.PathLike) -> dict:
    path = _leases_path(state_path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _write_leases(state_path: str | os.PathLike, leases: dict) -> None:
    path = _leases_path(state_path)
    tmp = path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(leases, handle, ensure_ascii=False, indent=2,
                  sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def seat_leases(state_path: str | os.PathLike) -> dict:
    return _read_leases(state_path)


def _lease_age_seconds(info: dict) -> float:
    raw = (info or {}).get("created_at")
    if not raw:
        return 0.0
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except Exception:
        return 0.0


def _referenced_cycles(state_path: str | os.PathLike) -> set[str]:
    root = state_root(state_path)
    cycles: set[str] = set()
    try:
        state = json.loads((root / "dispatcher" / "state.json").read_text(
            encoding="utf-8"))
        for record in (state.get("missions") or {}).values():
            cid = ((record or {}).get("coordinator") or {}).get("cycle_id")
            if cid:
                cycles.add(str(cid))
    except Exception:
        pass
    for folder in (root / "queue", root / "proposals"):
        if not folder.is_dir():
            continue
        for path in folder.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            mission = data.get("mission") if isinstance(data, dict) else None
            for blob in (data, mission):
                if not isinstance(blob, dict):
                    continue
                cid = (blob.get("cycle_id")
                       or (blob.get("coordinator") or {}).get("cycle_id"))
                if cid:
                    cycles.add(str(cid))
    return cycles


def reconcile_orphan_leases(state_path: str | os.PathLike, *,
                            min_age_seconds: float = 120.0,
                            apply: bool = False) -> dict:
    """Detecta leases sem missão/fila/proposta que os referencie."""
    with _lease_lock(state_path):
        leases = _read_leases(state_path)
        referenced = _referenced_cycles(state_path)
        orphans = []
        for seat, info in leases.items():
            cid = str((info or {}).get("cycle_id") or "")
            if not cid or cid in referenced:
                continue
            if _lease_age_seconds(info) < min_age_seconds:
                continue
            orphans.append({"seat": seat, "cycle_id": cid,
                            "created_at": (info or {}).get("created_at")})
        if apply and orphans:
            for item in orphans:
                leases.pop(item["seat"], None)
            _write_leases(state_path, leases)
        return {"orphans": orphans, "applied": bool(apply and orphans),
                "remaining": sorted(leases)}


def allocate_cycle_worktree(repo: str | os.PathLike,
                            state_path: str | os.PathLike,
                            cycle_id: str, *,
                            workers: Optional[int] = None,
                            fetch: bool = True) -> str:
    """Aloca um assento livre (worker-1..N) para um novo ciclo.

    O ciclo fica dono da worktree até a publicação do PR ou descarte
    explícito; passos seguintes do mesmo ciclo reutilizam o caminho
    via ``source.worktree`` sem passar por aqui.
    """
    count = configured_workers(state_path) if workers is None else int(workers)
    if not 1 <= count <= MAX_WORKERS:
        raise SeatWorktreeError(
            f"workers fora do intervalo 1..{MAX_WORKERS}: {count}")
    if not cycle_id:
        raise SeatWorktreeError("cycle_id obrigatório para alocar assento")
    with _lease_lock(state_path):
        leases = _read_leases(state_path)
        referenced = _referenced_cycles(state_path)
        for seat in list(leases):
            info = leases.get(seat)
            if not isinstance(info, dict):
                continue
            cid = str(info.get("cycle_id") or "")
            if cid and cid not in referenced and \
                    _lease_age_seconds(info) >= 120.0:
                leases.pop(seat, None)
        for seat, info in leases.items():
            if isinstance(info, dict) and info.get("cycle_id") == cycle_id:
                existing = worktree_root(state_path) / seat
                if not existing.exists():
                    return ensure_seat_worktree(
                        repo, state_path, seat, fetch=fetch)
                if not _same_repository(Path(repo).resolve(),
                                        existing.resolve()):
                    raise SeatWorktreeError(
                        f"worktree {existing} do ciclo {cycle_id} pertence "
                        "a outro repositório")
                return str(existing.resolve())
        free = None
        for index in range(1, count + 1):
            name = f"worker-{index}"
            if name not in leases:
                free = name
                break
        if free is None:
            raise SeatWorktreeError(
                f"todos os {count} assentos estão ocupados: "
                f"{sorted(leases)}; aguarde um ciclo fechar")
        path = ensure_seat_worktree(repo, state_path, free, fetch=fetch)
        leases[free] = {"cycle_id": cycle_id, "worktree": path,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                    time.gmtime())}
        _write_leases(state_path, leases)
        return path


def release_cycle_seat(state_path: str | os.PathLike,
                       cycle_id: str) -> bool:
    """Libera o assento do ciclo (chamado após PR publicado/descarte)."""
    if not cycle_id:
        return False
    with _lease_lock(state_path):
        leases = _read_leases(state_path)
        removed = False
        for seat in list(leases):
            info = leases.get(seat)
            if isinstance(info, dict) and info.get("cycle_id") == cycle_id:
                leases.pop(seat)
                removed = True
        if removed:
            _write_leases(state_path, leases)
        return removed
