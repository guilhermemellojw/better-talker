#!/usr/bin/env python3
"""Semáforo global e wrapper único de compilação Gradle (AUTO-11).

O agente recebe permissão apenas para o comando exato deste wrapper
(ancorado à worktree do assento); `gradlew` cru não é permitido. O
wrapper adquire um slot em lock flock global (1–2 builds simultâneos,
``O_NOFOLLOW``), executa a compilação sem daemon e com heap limitado, e
libera o slot sempre em ``finally``.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_TASK = "compilePublicAppDebugKotlin"
DEFAULT_HEAP_MB = 1536
DEFAULT_MAX_PARALLEL = 1
MAX_PARALLEL_CAP = 2
DEFAULT_TIMEOUT_SECONDS = 900.0


def script_path() -> Path:
    return Path(__file__).resolve()


def build_command(worktree: str | os.PathLike) -> str:
    """Comando exato permitido nas políticas (sem wildcard)."""
    return (f"python3 {script_path()} --worktree "
            f"{os.path.abspath(str(worktree))}")


def default_state_dir() -> Path:
    raw = os.environ.get("BETTER_TALKER_STATE_DIR")
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".local" / "state" / "better-talker"


def configured_max_parallel(state_dir: Path | None = None) -> int:
    state_dir = state_dir or default_state_dir()
    candidates = [state_dir / "dispatcher" / "auto.json",
                  state_dir / "auto.json"]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            break
        value = data.get("max_parallel_builds", DEFAULT_MAX_PARALLEL) \
            if isinstance(data, dict) else DEFAULT_MAX_PARALLEL
        if isinstance(value, int) and not isinstance(value, bool) and \
                1 <= value <= MAX_PARALLEL_CAP:
            return value
        break
    return DEFAULT_MAX_PARALLEL


def _open_lock(path: Path) -> int:
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    return os.open(str(path), flags, 0o600)


def acquire_slot(lock_dir: str | os.PathLike, max_parallel: int,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS,
                 poll_seconds: float = 0.1) -> int:
    """Adquire um slot global; devolve fd travado (liberar com close)."""
    directory = Path(lock_dir)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    deadline = time.monotonic() + timeout
    while True:
        for index in range(1, max_parallel + 1):
            path = directory / f"build-slot-{index}.lock"
            try:
                fd = _open_lock(path)
            except OSError:
                raise
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                continue
            return fd
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"semáforo de compilação ocupado após {timeout:.0f}s "
                f"(max_parallel={max_parallel})")
        time.sleep(poll_seconds)


def run_build(*, worktree: str | os.PathLike,
              task: str = DEFAULT_TASK,
              heap_mb: int = DEFAULT_HEAP_MB,
              max_parallel: int = DEFAULT_MAX_PARALLEL,
              lock_dir: str | os.PathLike | None = None,
              timeout: float = DEFAULT_TIMEOUT_SECONDS) -> int:
    wt = Path(worktree).expanduser().resolve()
    android = wt / "android"
    gradlew = android / "gradlew"
    if not gradlew.is_file():
        raise FileNotFoundError(f"gradlew não encontrado em {android}")
    if not 1 <= max_parallel <= MAX_PARALLEL_CAP:
        raise ValueError(
            f"max_parallel deve estar em 1..{MAX_PARALLEL_CAP}")
    if heap_mb <= 0:
        raise ValueError("heap_mb deve ser positivo")
    directory = Path(lock_dir) if lock_dir else (
        default_state_dir() / "build-locks")
    fd = acquire_slot(directory, max_parallel, timeout=timeout)
    try:
        command = [str(gradlew), "--no-daemon",
                   f"-Dorg.gradle.jvmargs=-Xmx{heap_mb}m",
                   task, "--console=plain"]
        if not os.access(gradlew, os.X_OK):
            command = ["/bin/bash", *command]
        done = subprocess.run(command, cwd=str(android))
        return int(done.returncode)
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Wrapper único de compilação Gradle com semáforo")
    parser.add_argument("--worktree", required=True,
                        help="worktree do assento")
    parser.add_argument("--task", default=DEFAULT_TASK)
    parser.add_argument("--heap-mb", type=int, default=DEFAULT_HEAP_MB)
    parser.add_argument("--max-parallel", type=int, default=None)
    parser.add_argument("--lock-dir", default=None)
    parser.add_argument("--timeout-seconds", type=float,
                        default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args(argv)
    max_parallel = args.max_parallel
    if max_parallel is None:
        max_parallel = configured_max_parallel()
    try:
        return run_build(
            worktree=args.worktree, task=args.task, heap_mb=args.heap_mb,
            max_parallel=max_parallel, lock_dir=args.lock_dir,
            timeout=args.timeout_seconds)
    except Exception as exc:
        print(f"coord_build_gate: {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
