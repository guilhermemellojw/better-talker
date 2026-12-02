#!/usr/bin/env python3
"""Fail-closed process boundary for the disposable P9 runner.

The workflow invokes this helper with sudo only for cgroup provisioning,
attaching its own launcher, terminating that cgroup, and reading membership.
The pilot's role processes receive no cgroup or Linux capabilities.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

RUN_ID_RE = re.compile(r"^[0-9]+-[1-9][0-9]*$")
IDENTITY_SCHEMA = "BT-COORD-P9-PROCESS-IDENTITY-V1"


class BoundaryError(RuntimeError):
    def __init__(self, stage: str, reason: str) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason


def boundary_name(run_id: str) -> str:
    if not RUN_ID_RE.fullmatch(run_id):
        raise BoundaryError("run_id", "INVALID_RUN_ID")
    return "coord-ops-p9-" + run_id


def _decode_mount_field(value: str) -> str:
    return re.sub(
        r"\\([0-7]{3})",
        lambda match: chr(int(match.group(1), 8)),
        value,
    )


def has_cgroup2_mount(mountinfo: str, mountpoint: str = "/sys/fs/cgroup"
                      ) -> bool:
    for line in mountinfo.splitlines():
        left, separator, right = line.partition(" - ")
        if not separator:
            continue
        left_fields = left.split()
        right_fields = right.split()
        if len(left_fields) >= 5 and right_fields:
            if (right_fields[0] == "cgroup2"
                    and _decode_mount_field(left_fields[4]) == mountpoint):
                return True
    return False


def _event_value(contents: str, name: str) -> Optional[int]:
    values = []
    for line in contents.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == name and fields[1] in {"0", "1"}:
            values.append(int(fields[1]))
    return values[0] if len(values) == 1 else None


def _parse_pids(contents: str) -> list[int]:
    pids: list[int] = []
    for line in contents.splitlines():
        value = line.strip()
        if not value or not value.isdecimal() or int(value) <= 0:
            raise ValueError("INVALID_CGROUP_PROCS")
        pids.append(int(value))
    if len(pids) != len(set(pids)):
        raise ValueError("DUPLICATE_CGROUP_PID")
    return sorted(pids)


def _probe_stage(stderr: Any, default: str) -> str:
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if not isinstance(stderr, str):
        return default
    stages = re.findall(r"^P9_PROBE_STAGE=([a-z0-9_]+)\s*$",
                        stderr, flags=re.MULTILINE)
    return stages[-1] if stages else default


def _sanitize_stderr(stderr: Any, redactions: Sequence[str]) -> str:
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if not isinstance(stderr, str):
        return ""
    value = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", stderr)
    for path in sorted({item for item in redactions if item},
                       key=len, reverse=True):
        value = value.replace(path, "<path>")
    value = re.sub(
        r"-----BEGIN (?:OPENSSH )?PRIVATE KEY-----.*?"
        r"-----END (?:OPENSSH )?PRIVATE KEY-----",
        "<redacted-private-key>", value, flags=re.DOTALL)
    value = re.sub(
        r"(?<![\w])(?:/home/[^ \t\r\n:]+|/tmp/[^ \t\r\n:]+|"
        r"/runner/_work/[^ \t\r\n:]+|/opt/hostedtoolcache/[^ \t\r\n:]+)",
        "<path>", value)
    value = "".join(
        char for char in value
        if char in "\n\t" or ord(char) >= 32 and ord(char) != 127)
    return value[-2000:]


def validate_identity(identity: Any, run_id: str) -> Optional[str]:
    if not isinstance(identity, Mapping):
        return "INVALID_STRUCTURE"
    if identity.get("schema") != IDENTITY_SCHEMA:
        return "INVALID_SCHEMA"
    if identity.get("run_id") != run_id:
        return "RUN_ID_DIVERGENT"
    for key, floor in (("pid", 1), ("pgid", 1), ("sid", 0)):
        value = identity.get(key)
        if type(value) is not int or value <= floor:
            return "INVALID_" + key.upper()
    return None


def classify_membership(*, pids: Optional[Sequence[int]],
                        populated: Optional[int],
                        identity_error: Optional[str],
                        evidence_error: Optional[str] = None
                        ) -> dict[str, Any]:
    normalized = sorted(set(pids or ()))
    unavailable_reason = evidence_error or identity_error
    if populated not in (0, 1):
        unavailable_reason = unavailable_reason or "INVALID_CGROUP_EVENTS"
    if pids is None:
        unavailable_reason = unavailable_reason or "CGROUP_PROCS_UNREADABLE"
    if unavailable_reason:
        finding = ("BOUNDARY_UNAVAILABLE" if evidence_error else
                   "IDENTITY_UNAVAILABLE" if identity_error else
                   "EVIDENCE_UNAVAILABLE")
        return {
            "status": "UNAVAILABLE",
            "finding": finding,
            "survivor_pids": normalized if pids is not None else None,
            "insufficient_evidence": [unavailable_reason],
            "populated": populated,
        }
    if populated == 1 and not normalized:
        return {
            "status": "UNAVAILABLE",
            "finding": "CGROUP_MEMBERSHIP_DIVERGENT",
            "survivor_pids": [],
            "insufficient_evidence": ["POPULATED_WITHOUT_DIRECT_PIDS"],
            "populated": populated,
        }
    if populated == 0 and normalized:
        return {
            "status": "UNAVAILABLE",
            "finding": "CGROUP_MEMBERSHIP_DIVERGENT",
            "survivor_pids": normalized,
            "insufficient_evidence": ["PIDS_WITHOUT_POPULATED_EVENT"],
            "populated": populated,
        }
    if normalized:
        return {
            "status": "OBSERVED",
            "finding": "PROCESS_SURVIVOR",
            "survivor_pids": normalized,
            "insufficient_evidence": [],
            "populated": populated,
        }
    return {
        "status": "OBSERVED",
        "finding": "ABSENCE_PROVEN",
        "survivor_pids": [],
        "insufficient_evidence": [],
        "populated": populated,
    }


class RunnerBoundary:
    def __init__(self, run_id: str, *,
                 cgroup_root: str = "/sys/fs/cgroup",
                 require_root: bool = True,
                 verify_mount: bool = True) -> None:
        self.run_id = run_id
        self.name = boundary_name(run_id)
        self.root = Path(cgroup_root)
        self.path = self.root / self.name
        self.require_root = require_root
        self.verify_mount = verify_mount

    def _require_root(self) -> None:
        if self.require_root and os.geteuid() != 0:
            raise BoundaryError("privilege", "ROOT_REQUIRED")

    def _check_mount(self) -> None:
        if not self.verify_mount:
            return
        try:
            contents = Path("/proc/self/mountinfo").read_text(
                encoding="utf-8")
        except OSError as exc:
            raise BoundaryError("mountinfo", type(exc).__name__) from exc
        if not has_cgroup2_mount(contents):
            raise BoundaryError("mountinfo", "CGROUP2_MOUNT_UNAVAILABLE")

    def _files(self) -> tuple[Path, Path, Path]:
        return (self.path / "cgroup.procs",
                self.path / "cgroup.events",
                self.path / "cgroup.kill")

    @staticmethod
    def _write(path: Path, value: str) -> None:
        with path.open("w", encoding="ascii") as handle:
            handle.write(value)

    @staticmethod
    def _read_pids(path: Path) -> list[int]:
        return _parse_pids(path.read_text(encoding="ascii"))

    @staticmethod
    def _read_populated(path: Path) -> Optional[int]:
        return _event_value(path.read_text(encoding="ascii"), "populated")

    def _check_no_nested_cgroups(self) -> None:
        try:
            with os.scandir(self.path) as entries:
                nested = [
                    entry.name for entry in entries
                    if entry.is_dir(follow_symlinks=False)
                ]
        except OSError as exc:
            raise BoundaryError("cgroup_children", type(exc).__name__) from exc
        if nested:
            raise BoundaryError("cgroup_children", "NESTED_CGROUP_UNEXPECTED")

    def _preflight_attach(self, procs: Path, events: Path) -> None:
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True)
        try:
            self._write(procs, str(child.pid))
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if child.pid in self._read_pids(procs):
                    break
                time.sleep(0.02)
            else:
                raise BoundaryError("preflight_attach", "PID_NOT_ATTACHED")
            if self._read_populated(events) != 1:
                raise BoundaryError("preflight_attach",
                                    "POPULATED_EVENT_NOT_OBSERVED")
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2.0)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if child.pid not in self._read_pids(procs) \
                    and self._read_populated(events) == 0:
                return
            time.sleep(0.02)
        raise BoundaryError("preflight_attach", "PROBE_CHILD_NOT_REAPED")

    def prepare(self) -> dict[str, Any]:
        self._require_root()
        self._check_mount()
        try:
            self.path.mkdir(mode=0o700)
            os.chmod(self.path, 0o700)
        except FileExistsError as exc:
            raise BoundaryError("mkdir", "BOUNDARY_ALREADY_EXISTS") from exc
        except OSError as exc:
            raise BoundaryError("mkdir", type(exc).__name__) from exc
        try:
            procs, events, kill = self._files()
            if not all(path.exists() for path in (procs, events, kill)):
                raise BoundaryError("features", "CGROUP_V2_FEATURE_UNAVAILABLE")
            self._check_no_nested_cgroups()
            if self._read_pids(procs) or self._read_populated(events) != 0:
                raise BoundaryError("initial_state", "CGROUP_NOT_EMPTY")
            self._preflight_attach(procs, events)
            mode = self.path.stat().st_mode & 0o777
            if mode != 0o700:
                raise BoundaryError("permissions", "BOUNDARY_NOT_PRIVATE")
            return {
                "backend": "cgroup-v2",
                "boundary_id": self.name,
                "status": "OBSERVED",
                "finding": "EMPTY_PRIVATE_CGROUP_READY",
                "mode": oct(mode),
                "controllers_enabled": False,
                "role_privileges_changed": False,
            }
        except BoundaryError:
            self._remove_if_empty()
            raise
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self._remove_if_empty()
            raise BoundaryError("preflight", type(exc).__name__) from exc

    def attach_and_exec(self, command: Sequence[str]) -> None:
        self._require_root()
        if not command:
            raise BoundaryError("attach", "COMMAND_REQUIRED")
        self._check_mount()
        procs, events, kill = self._files()
        if not self.path.is_dir() or not all(
                path.exists() for path in (procs, events, kill)):
            raise BoundaryError("attach", "BOUNDARY_NOT_PREPARED")
        self._check_no_nested_cgroups()
        try:
            if self._read_pids(procs) or self._read_populated(events) != 0:
                raise BoundaryError("attach", "BOUNDARY_NOT_EMPTY")
            self._write(procs, str(os.getpid()))
            if os.getpid() not in self._read_pids(procs):
                raise BoundaryError("attach", "LAUNCHER_NOT_ATTACHED")
        except BoundaryError:
            raise
        except (OSError, ValueError) as exc:
            raise BoundaryError("attach", type(exc).__name__) from exc
        os.execvpe(command[0], list(command), os.environ.copy())

    def terminate(self, *, timeout: float = 5.0) -> dict[str, Any]:
        self._require_root()
        if not self.path.is_dir():
            return {"backend": "cgroup-v2", "boundary_id": self.name,
                    "status": "UNAVAILABLE", "finding": "BOUNDARY_MISSING"}
        procs, events, kill = self._files()
        try:
            self._write(kill, "1")
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                pids = self._read_pids(procs)
                populated = self._read_populated(events)
                if not pids and populated == 0:
                    return {
                        "backend": "cgroup-v2",
                        "boundary_id": self.name,
                        "status": "OBSERVED",
                        "finding": "CGROUP_EMPTY_AFTER_KILL",
                        "survivor_pids": [],
                    }
                time.sleep(0.05)
            pids = self._read_pids(procs)
            return {
                "backend": "cgroup-v2",
                "boundary_id": self.name,
                "status": "OBSERVED" if pids else "UNAVAILABLE",
                "finding": "PROCESS_SURVIVOR" if pids else
                           "CGROUP_NOT_EMPTY",
                "survivor_pids": pids,
            }
        except (OSError, ValueError, BoundaryError) as exc:
            reason = exc.reason if isinstance(exc, BoundaryError) \
                else type(exc).__name__
            return {
                "backend": "cgroup-v2", "boundary_id": self.name,
                "status": "UNAVAILABLE", "finding": "TERMINATION_UNAVAILABLE",
                "error": reason,
            }

    def inspect(self, identity_path: str) -> dict[str, Any]:
        self._require_root()
        identity: Any = None
        identity_error: Optional[str] = None
        try:
            with open(identity_path, encoding="utf-8") as handle:
                identity = json.load(handle)
            identity_error = validate_identity(identity, self.run_id)
        except FileNotFoundError:
            identity_error = "MISSING"
        except (OSError, ValueError) as exc:
            identity_error = type(exc).__name__

        pids: Optional[list[int]] = None
        populated: Optional[int] = None
        evidence_error: Optional[str] = None
        try:
            self._check_mount()
            procs, events, kill = self._files()
            if not self.path.is_dir() or not all(
                    path.exists() for path in (procs, events, kill)):
                raise BoundaryError("boundary", "BOUNDARY_MISSING")
            self._check_no_nested_cgroups()
            pids = self._read_pids(procs)
            populated = self._read_populated(events)
            if populated not in (0, 1):
                raise BoundaryError("cgroup.events", "INVALID_POPULATED_EVENT")
        except (OSError, ValueError, BoundaryError) as exc:
            evidence_error = exc.reason if isinstance(exc, BoundaryError) \
                else type(exc).__name__

        scan = classify_membership(
            pids=pids, populated=populated, identity_error=identity_error,
            evidence_error=evidence_error)
        return {
            "run_id": self.run_id,
            "identity_observed": identity_error is None,
            "identity_error": identity_error,
            "boundary": {
                "backend": "cgroup-v2",
                "boundary_id": self.name,
                "status": ("UNAVAILABLE" if evidence_error else "OBSERVED"),
                "error": evidence_error,
                "controllers_enabled": False,
            },
            "survivor_pids": scan["survivor_pids"],
            "process_scan": {
                **scan,
                "backend": "cgroup-v2",
                "identity_observed": identity_error is None,
                "identity_error": identity_error,
                "boundary_id": self.name,
            },
            "paths_removed": {},
            "h13": "BLOCKED",
            "note": "cgroup v2 dedicada; observabilidade nao converte H13 em PASS",
        }

    def _remove_if_empty(self) -> None:
        if not self.path.exists():
            return
        try:
            procs, events, _kill = self._files()
            if self._read_pids(procs) or self._read_populated(events) != 0:
                return
            self.path.rmdir()
        except (OSError, ValueError):
            return

    def remove(self) -> dict[str, Any]:
        self._require_root()
        if not self.path.exists():
            return {"backend": "cgroup-v2", "boundary_id": self.name,
                    "status": "OBSERVED", "finding": "BOUNDARY_ALREADY_ABSENT"}
        try:
            self._check_no_nested_cgroups()
            procs, events, _kill = self._files()
            if self._read_pids(procs) or self._read_populated(events) != 0:
                raise BoundaryError("remove", "SURVIVORS_REMAIN")
            self.path.rmdir()
            return {"backend": "cgroup-v2", "boundary_id": self.name,
                    "status": "OBSERVED", "finding": "EMPTY_BOUNDARY_REMOVED"}
        except (OSError, ValueError, BoundaryError) as exc:
            reason = exc.reason if isinstance(exc, BoundaryError) \
                else type(exc).__name__
            return {
                "backend": "cgroup-v2", "boundary_id": self.name,
                "status": "UNAVAILABLE", "finding": "BOUNDARY_NOT_REMOVED",
                "error": reason,
            }


def probe_preflight(runner_temp: str, run_id: str, *,
                    require_root: bool = True) -> dict[str, Any]:
    """Prove mount-namespace, bind-mount, setpriv, NSS, and EUID ordering."""
    boundary_name(run_id)
    if require_root and os.geteuid() != 0:
        return {
            "status": "UNAVAILABLE", "stage": "privilege",
            "returncode": None, "error": "ROOT_REQUIRED",
            "stderr_sanitized": "",
        }
    temp_root = os.path.abspath(runner_temp)
    if not os.path.isdir(temp_root):
        return {
            "status": "UNAVAILABLE", "stage": "prepare_nss",
            "returncode": None, "error": "RUNNER_TEMP_UNAVAILABLE",
            "stderr_sanitized": "",
        }
    try:
        directory = tempfile.mkdtemp(
            prefix="coord-ops-p9-probe-" + run_id + "-", dir=temp_root)
    except OSError as exc:
        return {
            "status": "UNAVAILABLE", "stage": "prepare_nss",
            "returncode": None, "error": type(exc).__name__,
            "stderr_sanitized": "",
        }
    passwd_path = os.path.join(directory, "passwd")
    group_path = os.path.join(directory, "group")
    expected_uid, expected_gid = 65600, 65533
    try:
        passwd_lines = [
            "root:x:0:0:root:/root:/usr/sbin/nologin",
            f"bt-p9-preflight:x:{expected_uid}:{expected_gid}:P9 preflight:"
            "/tmp:/usr/sbin/nologin",
        ]
        group_lines = [
            "root:x:0:", f"bt-p9-preflight:x:{expected_gid}:",
        ]
        Path(passwd_path).write_text("\n".join(passwd_lines) + "\n",
                                     encoding="utf-8")
        Path(group_path).write_text("\n".join(group_lines) + "\n",
                                    encoding="utf-8")
        os.chmod(passwd_path, 0o644)
        os.chmod(group_path, 0o644)
        probe_code = (
            "import grp,json,os,pwd\n"
            "def values(key):\n"
            " with open('/proc/self/status',encoding='utf-8') as f:\n"
            "  return next(x.split(':',1)[1].split() for x in f "
            "if x.startswith(key+':'))\n"
            "u=values('Uid'); g=values('Gid')\n"
            "n=next(x.split(':',1)[1].strip() for x in "
            "open('/proc/self/status') if x.startswith('NoNewPrivs:'))\n"
            "c=next(x.split(':',1)[1].strip() for x in "
            "open('/proc/self/status') if x.startswith('CapEff:'))\n"
            "result={'uid_real':int(u[0]),'uid_effective':int(u[1]),"
            "'gid_real':int(g[0]),'gid_effective':int(g[1]),"
            "'no_new_privs':n,'cap_eff':c,"
            "'nss_uid':pwd.getpwuid(65600).pw_uid,"
            "'nss_gid':grp.getgrgid(65533).gr_gid}\n"
            "print(json.dumps(result,sort_keys=True))\n"
        )
        inner = "\n".join((
            "set -eu",
            "printf 'P9_PROBE_STAGE=mount_passwd\\n' >&2",
            f"/usr/bin/mount --bind {shlex.quote(passwd_path)} /etc/passwd",
            "printf 'P9_PROBE_STAGE=mount_group\\n' >&2",
            f"/usr/bin/mount --bind {shlex.quote(group_path)} /etc/group",
            "printf 'P9_PROBE_STAGE=uid_transition\\n' >&2",
            "/usr/bin/setpriv --reuid=65600 --regid=65533 "
            "--clear-groups --no-new-privs -- /bin/sh -c "
            + shlex.quote(
                "printf 'P9_PROBE_STAGE=identity_probe_execution\\n' >&2; "
                "exec \"$@\"")
            + " p9-identity-probe "
            + shlex.join([sys.executable, "-c", probe_code]),
        ))
        command = [
            "/usr/bin/unshare", "-m", "--propagation", "private", "--",
            "/bin/sh", "-c", inner, "p9-probe-preflight",
        ]
        env = {
            "PATH": "/usr/bin:/bin", "HOME": "/tmp", "TMPDIR": "/tmp",
            "LANG": "C", "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1",
        }
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=10,
                check=False, env=env)
        except subprocess.TimeoutExpired as exc:
            return {
                "status": "UNAVAILABLE",
                "stage": _probe_stage(
                    exc.stderr, "probe_preflight_timeout"),
                "returncode": None, "error": "TIMEOUT",
                "stderr_sanitized": _sanitize_stderr(
                    exc.stderr, (directory, temp_root)),
            }
        except OSError as exc:
            return {
                "status": "UNAVAILABLE", "stage": "spawn",
                "returncode": None, "error": type(exc).__name__,
                "stderr_sanitized": _sanitize_stderr(
                    str(exc), (directory, temp_root)),
            }
        stage = _probe_stage(result.stderr, "unshare_mount_namespace")
        stderr = _sanitize_stderr(
            result.stderr, (directory, temp_root))
        if result.returncode != 0:
            return {
                "status": "UNAVAILABLE", "stage": stage,
                "returncode": result.returncode,
                "error": "PREFLIGHT_COMMAND_FAILED",
                "stderr_sanitized": stderr,
            }
        try:
            observed = json.loads(result.stdout)
        except ValueError:
            return {
                "status": "UNAVAILABLE",
                "stage": "identity_probe_output",
                "returncode": result.returncode,
                "error": "INVALID_PROBE_JSON",
                "stderr_sanitized": stderr,
            }
        expected = {
            "uid_real": expected_uid,
            "uid_effective": expected_uid,
            "gid_real": expected_gid,
            "gid_effective": expected_gid,
            "nss_uid": expected_uid,
            "nss_gid": expected_gid,
            "no_new_privs": "1",
            "cap_eff": "0000000000000000",
        }
        matched = (isinstance(observed, dict)
                   and all(observed.get(key) == value
                           for key, value in expected.items()))
        return {
            "status": "OBSERVED" if matched else "FAIL",
            "stage": "completed" if matched else "identity_assertion",
            "returncode": result.returncode,
            "expected": expected,
            "observed": observed if isinstance(observed, dict) else None,
            "stderr_sanitized": stderr,
        }
    except OSError as exc:
        return {
            "status": "UNAVAILABLE", "stage": "prepare_nss",
            "returncode": None, "error": type(exc).__name__,
            "stderr_sanitized": _sanitize_stderr(
                str(exc), (directory, temp_root)),
        }
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _emit(value: Mapping[str, Any], output: Optional[str] = None) -> None:
    text = json.dumps(value, sort_keys=True) + "\n"
    if output:
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        os.chmod(target, 0o644)
    print(text, end="", flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P9 runner cgroup boundary")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--cgroup-root", default="/sys/fs/cgroup",
                        help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("prepare")
    attach = sub.add_parser("attach")
    attach.add_argument("command", nargs=argparse.REMAINDER)
    terminate = sub.add_parser("terminate")
    terminate.add_argument("--timeout", type=float, default=5.0)
    verify = sub.add_parser("verify")
    verify.add_argument("--identity-path", required=True)
    verify.add_argument("--work-root", required=True)
    verify.add_argument("--runner-temp", required=True)
    verify.add_argument("--output", required=True)
    probe = sub.add_parser("probe-preflight")
    probe.add_argument("--runner-temp", required=True)
    probe.add_argument("--output", required=True)
    sub.add_parser("remove")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        boundary = RunnerBoundary(args.run_id, cgroup_root=args.cgroup_root)
        if args.action == "prepare":
            result = boundary.prepare()
            _emit(result)
            return 0
        if args.action == "attach":
            command = list(args.command)
            if command and command[0] == "--":
                command.pop(0)
            boundary.attach_and_exec(command)
            return 0
        if args.action == "terminate":
            result = boundary.terminate(timeout=args.timeout)
            _emit(result)
            return 0 if result.get("status") == "OBSERVED" else 2
        if args.action == "verify":
            result = boundary.inspect(args.identity_path)
            result["work_root_matches_run_id"] = (
                args.work_root == "/tmp/coord-trust-p9-" + args.run_id)
            def removed(path: str) -> Optional[bool]:
                try:
                    os.lstat(path)
                except FileNotFoundError:
                    return True
                except OSError:
                    return None
                return False
            result["paths_removed"] = {
                "work_root": removed(args.work_root),
                "home": removed(os.path.join(
                    args.runner_temp, "coord-ops-p9-home")),
                "tmp": removed(os.path.join(
                    args.runner_temp, "coord-ops-p9-tmp")),
            }
            try:
                from coord_trust_crossuid_common import sanitize_value
                result = sanitize_value(
                    result, (args.work_root, args.identity_path,
                             args.cgroup_root))
            except ImportError:
                pass
            _emit(result, args.output)
            scan = result["process_scan"]
            if scan.get("status") != "OBSERVED":
                return 2
            return 3 if scan.get("finding") == "PROCESS_SURVIVOR" else 0
        if args.action == "probe-preflight":
            result = probe_preflight(
                args.runner_temp, args.run_id, require_root=True)
            _emit(result, args.output)
            return 0 if result.get("status") == "OBSERVED" else 2
        if args.action == "remove":
            result = boundary.remove()
            _emit(result)
            return 0 if result.get("status") == "OBSERVED" else 2
    except BoundaryError as exc:
        result = {
            "backend": "cgroup-v2",
            "boundary_id": boundary_name(args.run_id)
            if RUN_ID_RE.fullmatch(args.run_id) else None,
            "status": "UNAVAILABLE",
            "finding": "BOUNDARY_UNAVAILABLE",
            "stage": exc.stage,
            "error": exc.reason,
        }
        _emit(result)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
