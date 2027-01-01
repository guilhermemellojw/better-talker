#!/usr/bin/env python3
"""Gate de testes em aparelho Android real (AUTO-18).

Substitui `adb` cru e `connected*AndroidTest` por perfis fechados:

- ``device-install``: valida e instala/atualiza o APK debug ``publicApp``
  com ``adb install -r`` (nunca desinstala, nunca `pm clear`);
- ``device-observe``: coleta estado do aparelho, screenshot, dump de UI e
  logcat recente, somente leitura no app;
- ``device-instrumented``: roda uma classe de ``androidTest`` pelo
  executor seguro ``scripts/safe-instrument.sh`` (snapshot/rollback/IME).

O agente recebe permissão apenas para os comandos exatos gerados por
``device_commands`` (ancorados à worktree). O aparelho é exclusivo por
execução (flock em ``device-locks/``); com mais de um transporte ADB
conectado o gate recusa, igual ao executor seguro.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable

DEFAULT_PROFILE = "device-observe"
PROFILES = ("device-install", "device-observe", "device-instrumented")
PKG_DEBUG = "com.bettertalker.app.debug"
APK_REL = "android/app/build/outputs/apk/publicApp/debug/app-publicApp-debug.apk"
TEST_APK_REL = (
    "android/app/build/outputs/apk/androidTest/publicApp/debug/"
    "app-publicApp-debug-androidTest.apk")
ANDROID_TEST_ROOT_REL = "android/app/src/androidTest/java"
RESULT_ROOT_REL = "device-results"
LOCK_DIR_REL = "device-locks"
DEFAULT_LOCK_TIMEOUT_SECONDS = 60.0
DEFAULT_LOCK_POLL_SECONDS = 0.2
DEFAULT_ADB_TIMEOUT_SECONDS = 60.0
INSTALL_TIMEOUT_SECONDS = 300.0
CLASS_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$")


class DeviceGateError(RuntimeError):
    """Falha controlada do gate de dispositivo."""


def script_path() -> Path:
    return Path(__file__).resolve()


def default_state_dir() -> Path:
    raw = os.environ.get("BETTER_TALKER_STATE_DIR")
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".local" / "state" / "better-talker"


def android_test_classes(worktree: str | os.PathLike) -> list[str]:
    """Classes de androidTest existentes na worktree, em ordem estável."""
    root = Path(worktree).expanduser().resolve() / ANDROID_TEST_ROOT_REL
    if not root.is_dir():
        return []
    classes: set[str] = set()
    for pattern in ("*.kt", "*.java"):
        for path in root.rglob(pattern):
            rel = path.relative_to(root).with_suffix("")
            name = ".".join(rel.parts)
            if CLASS_RE.match(name):
                classes.add(name)
    return sorted(classes)


def device_command(worktree: str | os.PathLike, profile: str,
                   class_name: str | None = None) -> str:
    """Comando exato permitido nas políticas (sem wildcard)."""
    if profile not in PROFILES:
        raise ValueError(f"perfil de dispositivo desconhecido: {profile!r}")
    base = (f"python3 {script_path()} --profile {profile} --worktree "
            f"{os.path.abspath(str(worktree))}")
    if profile == "device-instrumented":
        if not class_name or not CLASS_RE.match(class_name):
            raise ValueError("classe de androidTest inválida")
        return f"{base} --class {class_name}"
    if class_name is not None:
        raise ValueError("--class só é aceito em device-instrumented")
    return base


def device_commands(worktree: str | os.PathLike) -> dict[str, str]:
    """Todos os comandos exatos permitidos, por perfil/classe."""
    commands = {
        "install": device_command(worktree, "device-install"),
        "observe": device_command(worktree, "device-observe"),
    }
    for class_name in android_test_classes(worktree):
        commands[f"instrumented:{class_name}"] = device_command(
            worktree, "device-instrumented", class_name)
    return commands


def _run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    kwargs.setdefault("capture_output", True)
    kwargs.setdefault("text", True)
    kwargs.setdefault("timeout", DEFAULT_ADB_TIMEOUT_SECONDS)
    return subprocess.run(argv, **kwargs)


def _open_lock(path: Path) -> int:
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    return os.open(str(path), flags, 0o600)


def acquire_device_lock(lock_dir: str | os.PathLike | None = None,
                        timeout: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
                        poll_seconds: float = DEFAULT_LOCK_POLL_SECONDS) -> int:
    """Lock exclusivo do aparelho; devolve fd travado."""
    directory = Path(lock_dir) if lock_dir else (
        default_state_dir() / LOCK_DIR_REL)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    path = directory / "device.lock"
    fd = _open_lock(path)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"aparelho ocupado por outra execução há mais de "
                        f"{timeout:.0f}s")
                time.sleep(poll_seconds)
    except Exception:
        try:
            os.close(fd)
        finally:
            raise


def release_device_lock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def adb_devices(runner: Callable[..., subprocess.CompletedProcess] | None = None
                ) -> list[tuple[str, str]]:
    run = runner or _run
    try:
        proc = run(["adb", "devices"], timeout=15)
    except Exception as exc:
        raise DeviceGateError(f"falha ao executar adb devices: {exc}") \
            from exc
    if proc.returncode != 0:
        raise DeviceGateError(
            f"adb devices retornou {proc.returncode}: "
            f"{(proc.stderr or proc.stdout or '').strip()[:300]}")
    entries: list[tuple[str, str]] = []
    for line in (proc.stdout or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            entries.append((parts[0], parts[1]))
    return entries


def select_serial(entries: Iterable[tuple[str, str]],
                  requested: str | None = None) -> str:
    items = list(entries)
    if not items:
        raise DeviceGateError("nenhum aparelho Android conectado")
    bad = [f"{serial} ({state})" for serial, state in items
           if state != "device"]
    if bad:
        raise DeviceGateError(
            "aparelho não autorizado/offline: " + ", ".join(bad) +
            "; autorize o ADB e reconecte")
    if len(items) != 1:
        listing = ", ".join(serial for serial, _ in items)
        if requested:
            raise DeviceGateError(
                f"vários aparelhos conectados ({listing}); desconecte os "
                f"extras — o executor seguro exige apenas o aparelho do teste")
        raise DeviceGateError(
            f"vários aparelhos conectados ({listing}); deixe só um "
            "conectado para o teste guiado")
    serial = items[0][0]
    if requested and requested != serial:
        raise DeviceGateError(
            f"serial solicitado {requested!r} difere do conectado {serial!r}")
    return serial


def make_results_dir(profile: str,
                     state_dir: str | os.PathLike | None = None) -> Path:
    root = Path(state_dir) if state_dir else default_state_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    directory = root / RESULT_ROOT_REL / f"{stamp}-{os.getpid()}-{profile}"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    return directory


def _adb(serial: str, args: list[str], *,
         runner: Callable[..., subprocess.CompletedProcess] | None = None,
         binary: bool = False, timeout: float = DEFAULT_ADB_TIMEOUT_SECONDS
         ) -> subprocess.CompletedProcess:
    run = runner or _run
    kwargs: dict[str, Any] = {"timeout": timeout}
    if binary:
        kwargs.update(capture_output=True, text=False)
    return run(["adb", "-s", serial, *args], **kwargs)


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def run_install(worktree: Path, serial: str, results_dir: Path, *,
                runner: Callable[..., subprocess.CompletedProcess] | None = None
                ) -> int:
    apk = worktree / APK_REL
    if not apk.is_file():
        raise DeviceGateError(
            f"APK debug não encontrado em {APK_REL}; rode antes o build "
            "gate (--profile apk)")
    preflight = worktree / "scripts" / "preflight-install.sh"
    if not preflight.is_file():
        raise DeviceGateError(f"preflight-install.sh ausente em {worktree}")
    run = runner or _run
    env = dict(os.environ, ADB_SERIAL=serial)
    pre = run(["bash", str(preflight), str(apk),
               "--allow-debug-on-a34"], cwd=str(worktree), env=env,
              timeout=120)
    _write_text(results_dir / "preflight.txt",
                (pre.stdout or "") + (pre.stderr or ""))
    if pre.returncode != 0:
        print((pre.stdout or "") + (pre.stderr or ""), file=sys.stderr)
        raise DeviceGateError(
            f"preflight recusou a instalação (código {pre.returncode})")
    proc = _adb(serial, ["install", "-r", "--no-streaming", str(apk)],
                runner=runner, timeout=INSTALL_TIMEOUT_SECONDS)
    output = (proc.stdout or "") + (proc.stderr or "")
    _write_text(results_dir / "install.txt", output)
    print(output.strip())
    if proc.returncode != 0:
        raise DeviceGateError(
            f"adb install -r falhou (código {proc.returncode})")
    return 0


def _best_effort(run: Callable[..., subprocess.CompletedProcess],
                 argv_runner: Callable[..., subprocess.CompletedProcess],
                 serial: str, args: list[str], timeout: float = 60.0,
                 attempts: int = 2) -> tuple[int, str]:
    last = (1, "sem tentativa")
    for index in range(max(1, attempts)):
        try:
            proc = argv_runner(serial, args, runner=run, timeout=timeout)
            last = (proc.returncode,
                    (proc.stdout or "") + (proc.stderr or ""))
        except Exception as exc:
            last = (1, f"{type(exc).__name__}: {exc}")
        if last[0] == 0:
            return last
        if index + 1 < attempts:
            time.sleep(0.3)
    return last


def run_observe(worktree: Path, serial: str, results_dir: Path, *,
                runner: Callable[..., subprocess.CompletedProcess] | None = None
                ) -> int:
    run = runner or _run
    lines = [f"serial={serial}",
             f"timestamp={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}"]
    errors: list[str] = []
    for label, prop in (("model", "ro.product.model"),
                        ("sdk", "ro.build.version.sdk"),
                        ("release", "ro.build.version.release")):
        rc, out = _best_effort(run, _adb, serial,
                               ["shell", "getprop", prop])
        if rc != 0:
            raise DeviceGateError(f"falha ao ler {prop}: {out.strip()[:200]}")
        lines.append(f"{label}={out.strip()}")
    rc, path_out = _best_effort(
        run, _adb, serial, ["shell", "pm", "path", PKG_DEBUG])
    installed = path_out.strip() if rc == 0 and path_out.strip() else ""
    lines.append(f"installed_debug={installed or 'ausente'}")
    rc, window_out = _best_effort(
        run, _adb, serial, ["shell", "dumpsys", "window", "windows"])
    focus: list[str] = []
    if rc == 0:
        focus = [ln.strip() for ln in window_out.splitlines()
                 if "mCurrentFocus" in ln or "mFocusedApp" in ln]
    else:
        errors.append(f"dumpsys window: rc={rc}")
    if not focus:
        rc, act_out = _best_effort(
            run, _adb, serial, ["shell", "dumpsys", "activity", "activities"])
        if rc == 0:
            focus = [ln.strip() for ln in act_out.splitlines()
                     if any(key in ln for key in (
                         "topResumedActivity=", "mResumedActivity=",
                         "ResumedActivity:"))]
        else:
            errors.append(f"dumpsys activity: rc={rc}")
    lines.append("focus=" + (" | ".join(focus[:4]) or "indeterminado"))
    # screenshot (somente leitura no aparelho)
    try:
        shot = _adb(serial, ["exec-out", "screencap", "-p"],
                    runner=runner, binary=True)
        if shot.returncode == 0 and isinstance(shot.stdout, (bytes, bytearray)) \
                and shot.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
            (results_dir / "screenshot.png").write_bytes(shot.stdout)
            lines.append("screenshot=screenshot.png")
        else:
            errors.append("screenshot falhou ou não é PNG")
    except Exception as exc:
        errors.append(f"screenshot: {type(exc).__name__}: {exc}")
    # UI hierarchy: tenta /dev/tty; fallback em arquivo temporário + rm
    ui_text = ""
    rc, out = _best_effort(
        run, _adb, serial, ["exec-out", "uiautomator", "dump", "/dev/tty"],
        timeout=60)
    if rc == 0 and "<hierarchy" in out:
        ui_text = out
    else:
        _best_effort(run, _adb, serial,
                     ["shell", "uiautomator", "dump",
                      "/sdcard/window_dump_bt.xml"], timeout=60)
        rc, out = _best_effort(run, _adb, serial,
                               ["exec-out", "cat",
                                "/sdcard/window_dump_bt.xml"], timeout=60)
        _best_effort(run, _adb, serial,
                     ["shell", "rm", "-f", "/sdcard/window_dump_bt.xml"])
        if rc == 0 and "<hierarchy" in out:
            ui_text = out
        else:
            errors.append("uiautomator dump indisponível")
    if ui_text:
        _write_text(results_dir / "ui.xml", ui_text)
        lines.append("ui_xml=ui.xml")
    # logcat recente
    rc, log_out = _best_effort(
        run, _adb, serial, ["logcat", "-d", "-t", "300", "-v",
                            "threadtime"], timeout=60)
    if rc == 0:
        _write_text(results_dir / "logcat.txt", log_out)
        lines.append("logcat=logcat.txt")
    else:
        errors.append(f"logcat: rc={rc}")
    if errors:
        lines.append("warnings=" + "; ".join(errors))
    _write_text(results_dir / "observe.txt", "\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


def run_instrumented(worktree: Path, serial: str, class_name: str,
                     results_dir: Path, *,
                     runner: Callable[..., subprocess.CompletedProcess] | None = None
                     ) -> int:
    if not class_name or not CLASS_RE.match(class_name):
        raise DeviceGateError("classe de androidTest inválida")
    if class_name not in android_test_classes(worktree):
        raise DeviceGateError(
            f"classe {class_name!r} não existe em {ANDROID_TEST_ROOT_REL}")
    apk = worktree / APK_REL
    test_apk = worktree / TEST_APK_REL
    for label, path in (("APK debug", apk),
                        ("APK de teste", test_apk)):
        if not path.is_file():
            raise DeviceGateError(
                f"{label} não encontrado; rode o build gate "
                "(--profile apk e --profile apk-test)")
    script = worktree / "scripts" / "safe-instrument.sh"
    if not script.is_file():
        raise DeviceGateError(f"safe-instrument.sh ausente em {worktree}")
    run = runner or _run
    proc = run([
        "bash", str(script),
        "--serial", serial,
        "--class", class_name,
        "--apk", str(apk),
        "--test-apk", str(test_apk),
        "--results", str(results_dir),
        "--execute",
        "--allow-debug-on-a34",
    ], cwd=str(worktree), timeout=None)
    output = (proc.stdout or "") + (proc.stderr or "")
    if output.strip():
        print(output.rstrip())
    return int(proc.returncode)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate de testes em aparelho Android real (A34)")
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--class", dest="class_name", default=None)
    parser.add_argument("--serial", default=None,
                        help="serial opcional; sem ele exige um único conectado")
    parser.add_argument("--lock-timeout-seconds", type=float,
                        default=DEFAULT_LOCK_TIMEOUT_SECONDS)
    parser.add_argument("--results-dir", default=None)
    parser.add_argument("--lock-dir", default=None)
    parser.add_argument("--state-dir", default=None)
    args = parser.parse_args(argv)
    worktree = Path(args.worktree).expanduser().resolve()
    if not (worktree / "android").is_dir():
        print(f"coord_device_gate: worktree inválida: {worktree}",
              file=sys.stderr, flush=True)
        return 2
    if args.profile == "device-instrumented" and not args.class_name:
        print("coord_device_gate: device-instrumented exige --class",
              file=sys.stderr, flush=True)
        return 2
    if args.profile != "device-instrumented" and args.class_name:
        print("coord_device_gate: --class só vale para device-instrumented",
              file=sys.stderr, flush=True)
        return 2
    try:
        fd = acquire_device_lock(
            args.lock_dir or (
                Path(args.state_dir) if args.state_dir else
                default_state_dir()) / LOCK_DIR_REL,
            timeout=args.lock_timeout_seconds)
    except Exception as exc:
        print(f"coord_device_gate: {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
        return 2
    results_dir: Path | None = None
    try:
        serial = select_serial(adb_devices(), requested=args.serial)
        if args.results_dir:
            results_dir = Path(args.results_dir)
            results_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        else:
            results_dir = make_results_dir(
                args.profile, state_dir=args.state_dir)
        print(f"DEVICE_SERIAL={serial}")
        print(f"DEVICE_RESULTS={results_dir}")
        if args.profile == "device-install":
            return run_install(worktree, serial, results_dir)
        if args.profile == "device-observe":
            return run_observe(worktree, serial, results_dir)
        return run_instrumented(worktree, serial, args.class_name,
                                results_dir)
    except DeviceGateError as exc:
        print(f"coord_device_gate: {exc}", file=sys.stderr, flush=True)
        return 2
    except Exception as exc:
        print(f"coord_device_gate: {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
        return 2
    finally:
        release_device_lock(fd)


if __name__ == "__main__":
    raise SystemExit(main())
