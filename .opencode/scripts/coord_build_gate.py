#!/usr/bin/env python3
"""Semáforo global e wrapper único de compilação Gradle (AUTO-11/AUTO-17).

O agente recebe permissão apenas para os comandos exatos deste wrapper
(ancorados à worktree do assento); `gradlew` cru não é permitido. Perfis
fechados:

- ``compile``: compilação Kotlin debug (rápida, comportamento legado);
- ``test``: testes JVM de unidade ``publicApp`` debug;
- ``apk``: monta o APK debug ``publicApp``;
- ``apk-test``: monta o APK de testes instrumentados debug.

O wrapper adquire um slot em lock flock global (1–2 builds simultâneos,
``O_NOFOLLOW``), executa o Gradle sem daemon, com heap limitado e timeout
com kill do grupo de processos, e libera o slot sempre em ``finally``.
Variantes release, device/emulator e `adb` ficam fora deste gate.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_PROFILE = "compile"
DEFAULT_TASK = "compilePublicAppDebugKotlin"
DEFAULT_HEAP_MB = 1536
DEFAULT_MAX_PARALLEL = 1
MAX_PARALLEL_CAP = 2
DEFAULT_TIMEOUT_SECONDS = 900.0

# Perfis fechados: tarefa, heap e timeout de execução. `test`/`apk`/`apk-test`
# usam os parâmetros já provados no CI contra OOM do compilador Kotlin.
PROFILES: dict[str, dict[str, Any]] = {
    "compile": {
        "task": DEFAULT_TASK,
        "heap_mb": DEFAULT_HEAP_MB,
        "timeout": 900.0,
    },
    "test": {
        "task": ":app:testPublicAppDebugUnitTest",
        "heap_mb": 3072,
        "timeout": 1800.0,
    },
    "apk": {
        "task": ":app:assemblePublicAppDebug",
        "heap_mb": 3072,
        "timeout": 1800.0,
    },
    "apk-test": {
        "task": ":app:assemblePublicAppDebugAndroidTest",
        "heap_mb": 3072,
        "timeout": 1800.0,
    },
}
KILL_GRACE_SECONDS = 5.0


def script_path() -> Path:
    return Path(__file__).resolve()


def build_command(worktree: str | os.PathLike,
                  profile: str = DEFAULT_PROFILE) -> str:
    """Comando exato permitido nas políticas (sem wildcard).

    O perfil ``compile`` preserva o comando legado (sem ``--profile``) para
    compatibilidade com permissões já gravadas em fila/estado.
    """
    if profile not in PROFILES:
        raise ValueError(f"perfil de build desconhecido: {profile!r}")
    base = (f"python3 {script_path()} --worktree "
            f"{os.path.abspath(str(worktree))}")
    if profile == DEFAULT_PROFILE:
        return base
    return f"python3 {script_path()} --profile {profile} --worktree " \
           f"{os.path.abspath(str(worktree))}"


def build_commands(worktree: str | os.PathLike) -> dict[str, str]:
    """Todos os comandos exatos permitidos, por perfil."""
    return {name: build_command(worktree, name) for name in PROFILES}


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


def gradle_argv(worktree: str | os.PathLike, profile: str = DEFAULT_PROFILE,
                *, task: str | None = None,
                heap_mb: int | None = None) -> list[str]:
    """Monta o argv Gradle do perfil; nunca recebe tarefa do agente."""
    if profile not in PROFILES:
        raise ValueError(f"perfil de build desconhecido: {profile!r}")
    cfg = PROFILES[profile]
    wt = Path(worktree).expanduser().resolve()
    android = wt / "android"
    gradlew = android / "gradlew"
    if not gradlew.is_file():
        raise FileNotFoundError(f"gradlew não encontrado em {android}")
    resolved_task = task if task is not None else str(cfg["task"])
    resolved_heap = int(heap_mb if heap_mb is not None else cfg["heap_mb"])
    if resolved_heap <= 0:
        raise ValueError("heap_mb deve ser positivo")
    command = [str(gradlew), "--no-daemon"]
    if profile == DEFAULT_PROFILE:
        command += [f"-Dorg.gradle.jvmargs=-Xmx{resolved_heap}m",
                    resolved_task, "--console=plain"]
    else:
        command += [
            "--max-workers=1",
            (f"-Dorg.gradle.jvmargs=-Xmx{resolved_heap}m "
             "-XX:MaxMetaspaceSize=768m -XX:+UseSerialGC "
             "-Dfile.encoding=UTF-8"),
            ("-Dkotlin.daemon.jvmargs=-Xmx2048m "
             "-XX:MaxMetaspaceSize=512m"),
            "-Pkotlin.compiler.execution.strategy=in-process",
            resolved_task,
            "--console=plain",
        ]
    if not os.access(gradlew, os.X_OK):
        command = ["/bin/bash", *command]
    return command


def _terminate_group(proc: subprocess.Popen) -> None:
    """Encerra o grupo do Gradle, com TERM e depois KILL."""
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.wait(timeout=KILL_GRACE_SECONDS)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass


def run_build(*, worktree: str | os.PathLike,
              profile: str = DEFAULT_PROFILE,
              max_parallel: int = DEFAULT_MAX_PARALLEL,
              lock_dir: str | os.PathLike | None = None,
              timeout: float = DEFAULT_TIMEOUT_SECONDS,
              build_timeout: float | None = None,
              task: str | None = None,
              heap_mb: int | None = None) -> int:
    if profile not in PROFILES:
        raise ValueError(f"perfil de build desconhecido: {profile!r}")
    if not 1 <= max_parallel <= MAX_PARALLEL_CAP:
        raise ValueError(
            f"max_parallel deve estar em 1..{MAX_PARALLEL_CAP}")
    if timeout <= 0:
        raise ValueError("timeout deve ser positivo")
    limit = (float(build_timeout) if build_timeout is not None
             else float(PROFILES[profile]["timeout"]))
    if limit <= 0:
        raise ValueError("build_timeout deve ser positivo")
    command = gradle_argv(worktree, profile, task=task, heap_mb=heap_mb)
    wt = Path(worktree).expanduser().resolve()
    android = wt / "android"
    directory = Path(lock_dir) if lock_dir else (
        default_state_dir() / "build-locks")
    fd = acquire_slot(directory, max_parallel, timeout=timeout)
    try:
        proc = subprocess.Popen(command, cwd=str(android),
                                start_new_session=True)
        try:
            try:
                return int(proc.wait(timeout=limit))
            except subprocess.TimeoutExpired:
                _terminate_group(proc)
                print(
                    f"coord_build_gate: timeout de {limit:g}s no perfil "
                    f"{profile}; processo encerrado",
                    file=sys.stderr, flush=True)
                return 124
        finally:
            _terminate_group(proc)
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
    parser.add_argument("--profile", choices=tuple(PROFILES),
                        default=DEFAULT_PROFILE,
                        help="perfil fechado de build (default compile)")
    parser.add_argument("--max-parallel", type=int, default=None)
    parser.add_argument("--lock-dir", default=None)
    parser.add_argument("--timeout-seconds", type=float,
                        default=DEFAULT_TIMEOUT_SECONDS,
                        help="espera máxima pelo semáforo")
    parser.add_argument("--build-timeout-seconds", type=float, default=None,
                        help="timeout da execução (default do perfil)")
    args = parser.parse_args(argv)
    max_parallel = args.max_parallel
    if max_parallel is None:
        max_parallel = configured_max_parallel()
    try:
        return run_build(
            worktree=args.worktree, profile=args.profile,
            max_parallel=max_parallel, lock_dir=args.lock_dir,
            timeout=args.timeout_seconds,
            build_timeout=args.build_timeout_seconds)
    except Exception as exc:
        print(f"coord_build_gate: {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
