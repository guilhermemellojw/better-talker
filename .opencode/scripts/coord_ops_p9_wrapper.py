#!/usr/bin/env python3
"""COORD-OPS/P9.4 — wrapper de ambiente e medição multi-UID (preparação).

Não executa nada por padrão. O modo `--plan` valida pré-condições e imprime o
plano; `--execute` é reservado à janela autorizada. Reaproveita o harness
cross-UID certificado para runtime bundle, NSS efêmero, privilégios, socket,
probes de acesso, sanitização e limpeza — sem repetir G0–G9.

O executor nunca executa `sudo` nem recebe a chave privada. Cada chamada de
serviço é feita por um processo filho sob o UID do papel; o signer é um processo
separado sob seu próprio UID.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

import coord_authority_signed as cas
import coord_trust_crossuid_common as common
import coord_trust_service as svc
import coord_trust_crossuid_harness as h
import coord_p14b as p14b
import coord_ops_p9_pilot as p9

SERVICE_UID = common.SERVICE_UID
SERVICE_GID = common.SERVICE_GID
EXECUTOR_UID = 65600
OBSERVER_UID = 65601
COORDINATOR_UID = 65602
MAINTAINER_UID = 65603
SIGNER_UID = 65604
ROLES = {
    "executor": (EXECUTOR_UID, SERVICE_GID),
    "observer": (OBSERVER_UID, SERVICE_GID),
    "coordinator": (COORDINATOR_UID, SERVICE_GID),
    "maintainer": (MAINTAINER_UID, SERVICE_GID),
    "signer": (SIGNER_UID, SERVICE_GID),
}
WRAPPER_SCHEMA = "BT-COORD-P9-WRAPPER-V1"
PILOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "coord_ops_p9_pilot.py")


def _setpriv_prefix(uid: int, gid: int) -> list[str]:
    return [h.SETPRIV, f"--reuid={uid}", f"--regid={gid}",
            "--clear-groups", "--no-new-privs"]


def role_command(role: str, *, socket_path: str,
                 service_id: str, wrapper_path: Optional[str] = None) -> list[str]:
    if role not in ROLES:
        raise ValueError("papel inválido")
    uid, gid = ROLES[role]
    return _setpriv_prefix(uid, gid) + [
        sys.executable, os.path.abspath(wrapper_path or __file__),
        "--role", "service-client",
        "--socket", socket_path,
        "--service-uid", str(SERVICE_UID),
        "--service-gid", str(SERVICE_GID),
        "--service-id", service_id,
    ]


def _status_values() -> dict[str, Any]:
    values: dict[str, Any] = {}
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                rest = rest.strip()
                if key == "Uid":
                    ids = [int(value) for value in rest.split()]
                    values["uid"] = ids[0]
                    if len(ids) >= 2:
                        values["uid_effective"] = ids[1]
                    if len(ids) >= 4:
                        values["uid_filesystem"] = ids[3]
                elif key == "Gid":
                    ids = [int(value) for value in rest.split()]
                    values["gid"] = ids[0]
                    if len(ids) >= 2:
                        values["gid_effective"] = ids[1]
                    if len(ids) >= 4:
                        values["gid_filesystem"] = ids[3]
                elif key == "CapEff":
                    values["cap_eff"] = rest
                elif key == "NoNewPrivs":
                    values["no_new_privs"] = rest
    except OSError as exc:
        values["error"] = type(exc).__name__
    return values


def _audit_observations() -> dict[str, Any]:
    counts: dict[str, Any] = {
        "audit_available": hasattr(sys, "addaudithook"),
        "http_events": 0,
        "imports": [],
    }
    if not counts["audit_available"]:
        counts["http_events"] = None
        return counts

    def hook(event: str, args: tuple[Any, ...]) -> None:
        if event in {"http.client.connect", "urllib.Request"}:
            counts["http_events"] += 1
        elif event == "socket.connect":
            address = args[1] if len(args) > 1 else None
            if isinstance(address, tuple):
                counts["http_events"] += 1
        elif event == "import" and args:
            name = str(args[0])
            if name.startswith(("openai", "anthropic", "litellm",
                                "coord_pilot", "opencode")):
                if name not in counts["imports"]:
                    counts["imports"].append(name)

    sys.addaudithook(hook)
    return counts


def service_client_main(args: argparse.Namespace) -> int:
    observations = _audit_observations()
    observations.update(_status_values())
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, Mapping):
            raise ValueError("request inválido")
        client = svc.ServiceClient(
            args.socket, expected_service_uid=args.service_uid,
            expected_service_gid=args.service_gid,
            expected_service_id=args.service_id, timeout=args.timeout)
        response = client.request(
            str(request["action"]), dict(request["payload"]),
            request_id=request.get("request_id"))
        observations["socket_connected"] = True
        print(common.canonical_json(
            {"response": response, "observations": observations}), flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 - cliente não expõe traceback
        observations["socket_connected"] = False
        print(common.canonical_json({
            "response": {"ok": False,
                         "error": {"code": "SERVICE_ERROR",
                                   "reason": "INTERNAL"}},
            "observations": observations,
            "exception": type(exc).__name__,
        }), flush=True)
        return 1


def identity_probe_main(args: argparse.Namespace) -> int:
    values = _status_values()
    values["paths"] = {}
    for path in args.path:
        try:
            if os.path.isdir(path):
                os.listdir(path)
            else:
                with open(path, "rb") as handle:
                    handle.read(1)
            values["paths"][path] = "readable"
        except PermissionError:
            values["paths"][path] = "PermissionError"
        except FileNotFoundError:
            values["paths"][path] = "FileNotFoundError"
        except OSError as exc:
            values["paths"][path] = type(exc).__name__
    print(common.canonical_json(values), flush=True)
    return 0


class RoleClient:
    def __init__(self, role: str, *, socket_path: str, service_id: str,
                 wrapper_path: Optional[str] = None, run_id: str = "",
                 runtime_dir: Optional[str] = None,
                 timeout: float = 30.0) -> None:
        self.role = role
        self.run_id = run_id
        self.runtime_dir = runtime_dir or ""
        self.command = role_command(
            role, socket_path=socket_path, service_id=service_id,
            wrapper_path=wrapper_path)
        self.timeout = timeout
        self.http_events: Optional[int] = 0
        self.audit_available = True
        self.imports: list[str] = []

    def request(self, action: str, payload: Mapping[str, Any], *,
                request_id: Optional[str] = None) -> dict[str, Any]:
        body = {"action": action, "payload": dict(payload),
                "request_id": request_id}
        result = subprocess.run(
            self.command, input=common.canonical_json(body), text=True,
            capture_output=True, timeout=self.timeout, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                 "HOME": "/tmp", "TMPDIR": "/tmp", "LANG": "C",
                 "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1",
                 "COORD_P9_RUN_ID": self.run_id,
                 "PYTHONPATH": self.runtime_dir})
        if result.returncode not in {0, 1}:
            raise RuntimeError("role client falhou")
        try:
            value = json.loads(result.stdout)
        except ValueError as exc:
            raise RuntimeError("role client devolveu JSON inválido") from exc
        observations = value.get("observations") or {}
        if observations.get("audit_available") is not True:
            self.audit_available = False
            self.http_events = None
        elif self.http_events is not None:
            count = observations.get("http_events")
            self.http_events += int(count) if isinstance(count, int) else 0
            for name in observations.get("imports") or ():
                if name not in self.imports:
                    self.imports.append(str(name))
        response = value.get("response")
        if not isinstance(response, Mapping):
            raise RuntimeError("role client sem resposta")
        return dict(response)


def _probe_stage(stderr: Any, *, default: str) -> str:
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if not isinstance(stderr, str):
        return default
    stages = re.findall(r"^P9_PROBE_STAGE=([a-z0-9_]+)\s*$",
                        stderr, flags=re.MULTILINE)
    return stages[-1] if stages else default


def _sanitize_probe_stderr(stderr: Any,
                           redactions: Sequence[str] = ()) -> str:
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if not isinstance(stderr, str):
        return ""
    value = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", stderr)
    for secret_path in sorted(
            {path for path in redactions if path},
            key=len, reverse=True):
        value = value.replace(secret_path, "<path>")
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


class ProbeFailure(RuntimeError):
    def __init__(self, *, reason: str, stage: str,
                 returncode: Optional[int], stderr: Any,
                 redactions: Sequence[str] = ()) -> None:
        super().__init__(reason)
        self.reason = reason
        self.stage = stage
        self.returncode = returncode
        self.stderr_sanitized = _sanitize_probe_stderr(stderr, redactions)

    def evidence(self) -> dict[str, Any]:
        return {
            "status": "UNAVAILABLE",
            "error": self.reason,
            "stage": self.stage,
            "returncode": self.returncode,
            "stderr_sanitized": self.stderr_sanitized,
        }


class Probe:
    def __init__(self, uid: int, gid: int, paths: Sequence[str],
                 wrapper_path: Optional[str] = None, run_id: str = "",
                 runtime_dir: Optional[str] = None,
                 timeout: float = 30.0,
                 identity_files: Optional[tuple[str, str]] = None) -> None:
        self.run_id = run_id
        self.uid = uid
        self.gid = gid
        self.runtime_dir = runtime_dir or ""
        self.last_stderr = ""
        path_args: list[str] = []
        for path in paths:
            path_args.extend(["--path", path])
        command = _setpriv_prefix(uid, gid) + [
            sys.executable, os.path.abspath(wrapper_path or __file__),
            "--role", "identity-probe",
            *path_args,
        ]
        # UIDs/GIDs efêmeros não têm entrada no NSS do runner. A probes
        # precisam do mesmo /etc/passwd e /etc/group sintéticos usados pelo
        # serviço e pelo signer, mas apenas dentro de um mount namespace
        # privado — nunca no host.
        if identity_files is not None:
            passwd_path, group_path = identity_files
            identity_command = _setpriv_prefix(uid, gid) + [
                "/bin/sh", "-c",
                "printf 'P9_PROBE_STAGE=identity_probe_execution\\n' >&2; "
                "exec \"$@\"",
                "p9-identity-probe",
                sys.executable, os.path.abspath(wrapper_path or __file__),
                "--role", "identity-probe",
                *path_args,
            ]
            inner = "\n".join((
                "set -eu",
                "printf 'P9_PROBE_STAGE=mount_passwd\\n' >&2",
                f"{h.MOUNT} --bind {shlex.quote(passwd_path)} /etc/passwd",
                "printf 'P9_PROBE_STAGE=mount_group\\n' >&2",
                f"{h.MOUNT} --bind {shlex.quote(group_path)} /etc/group",
                "printf 'P9_PROBE_STAGE=uid_transition\\n' >&2",
                "exec " + shlex.join(identity_command),
            ))
            self.command = [h.UNSHARE, "-m", "--propagation", "private",
                            "--", "/bin/sh", "-c", inner]
            self.redactions = tuple(paths) + (
                passwd_path, group_path, self.runtime_dir)
        else:
            self.command = command
            self.redactions = tuple(paths) + (self.runtime_dir,)
        self.timeout = timeout

    def run(self) -> dict[str, Any]:
        try:
            result = subprocess.run(
                self.command, capture_output=True, text=True,
                timeout=self.timeout, check=False,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                     "HOME": "/tmp", "TMPDIR": "/tmp", "LANG": "C",
                     "LC_ALL": "C", "COORD_P9_RUN_ID": self.run_id,
                     "PYTHONPATH": self.runtime_dir})
        except subprocess.TimeoutExpired as exc:
            self.last_stderr = _sanitize_probe_stderr(
                exc.stderr, self.redactions)
            raise ProbeFailure(
                reason="timeout",
                stage=_probe_stage(exc.stderr or "",
                                   default="probe_timeout"),
                returncode=None, stderr=exc.stderr,
                redactions=self.redactions) from exc
        except OSError as exc:
            raise ProbeFailure(
                reason=type(exc).__name__, stage="spawn", returncode=None,
                stderr=str(exc), redactions=self.redactions) from exc
        if result.returncode != 0:
            self.last_stderr = result.stderr[-2000:]
            raise ProbeFailure(
                reason="probe_process_failed",
                stage=_probe_stage(
                    result.stderr, default="unshare_mount_namespace"),
                returncode=result.returncode, stderr=result.stderr,
                redactions=self.redactions)
        try:
            value = json.loads(result.stdout)
        except ValueError as exc:
            raise ProbeFailure(
                reason="invalid_probe_json",
                stage=_probe_stage(
                    result.stderr, default="identity_probe_output"),
                returncode=result.returncode, stderr=result.stderr,
                redactions=self.redactions) from exc
        if not isinstance(value, Mapping):
            raise ProbeFailure(
                reason="invalid_probe_structure", stage="identity_probe_output",
                returncode=result.returncode, stderr=result.stderr,
                redactions=self.redactions)
        observed = dict(value)
        identity_ok = (
            observed.get("uid") == self.uid
            and observed.get("uid_effective") == self.uid
            and observed.get("gid") == self.gid
            and observed.get("gid_effective") == self.gid)
        observed["identity_status"] = "OBSERVED" if identity_ok else "FAIL"
        observed["expected_uid"] = self.uid
        observed["expected_gid"] = self.gid
        observed["status"] = "OBSERVED"
        observed["returncode"] = result.returncode
        observed["stage"] = "completed"
        observed["stderr_sanitized"] = _sanitize_probe_stderr(
            result.stderr, self.redactions)
        return observed


def _network_probe() -> dict[str, Any]:
    code = (
        "import socket,sys\n"
        "s=socket.socket()\n"
        "s.settimeout(0.2)\n"
        "try:\n"
        " s.connect(('127.0.0.1',9)); print('CONNECTED')\n"
        "except OSError as e:\n"
        " print('BLOCKED:'+type(e).__name__)\n"
    )
    try:
        result = subprocess.run(
            [h.UNSHARE, "-n", "--", sys.executable, "-c", code],
            capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return {"status": "UNAVAILABLE", "observed": None}
    output = (result.stdout + result.stderr).strip()
    if "CONNECTED" in output:
        return {"status": "FAIL", "observed": False,
                "detail": output[-200:]}
    if not output.startswith("BLOCKED:"):
        return {"status": "UNAVAILABLE", "observed": None,
                "detail": output[-200:] or
                "unshare/python não comprovou bloqueio"}
    return {"status": "OBSERVED", "observed": True,
            "detail": output[-200:]}


@dataclass
class WrapperPlan:
    uid: int
    gid: int
    socket_path: str
    service_id: str
    roles: Mapping[str, tuple[int, int]]
    signer_uid: int
    artifacts: str
    work_dir: str
    signer_dir: str
    trust_store: str

    def mapping(self) -> dict[str, Any]:
        return {
            "schema": WRAPPER_SCHEMA,
            "uid": self.uid, "gid": self.gid,
            "socket_path": "<path>",
            "service_id": self.service_id,
            "roles": {name: {"uid": uid, "gid": gid}
                      for name, (uid, gid) in self.roles.items()},
            "signer_uid": self.signer_uid,
            "declared": {"real_transport": False},
            "notice": "PLANO; nenhum processo de serviço foi iniciado",
        }


class P9Wrapper:
    def __init__(self, *, repo: str, output: str, work_root: str,
                 run_id: str, certified_sha: Optional[str] = None,
                 source_head: str = "UNKNOWN") -> None:
        self.repo = os.path.abspath(repo)
        self.output = os.path.abspath(output)
        self.work_root = os.path.abspath(work_root)
        self.run_id = run_id
        self.certified_sha = certified_sha
        self.source_head = source_head
        self.harness: Optional[h.Harness] = None
        self.layout = None
        self.driver: Optional[p9.PilotDriver] = None
        self.role_clients: dict[str, RoleClient] = {}
        self.signer_dir = os.path.join(self.work_root, "signer")
        self.trust_store_signer = os.path.join(self.signer_dir, "trust-store.json")
        self.signer_passwd = os.path.join(self.signer_dir, "passwd")
        self.signer_group = os.path.join(self.signer_dir, "group")
        self.role_passwd = os.path.join(self.work_root, "role-passwd")
        self.role_group = os.path.join(self.work_root, "role-group")
        # Fora de $OUT: a limpeza do job remove $OUT antes da pós-verificação.
        self.identity_path = os.path.join(
            self.output, "p9-process-identity.json")
        self.p9_runtime: Optional[str] = None
        self.p9_runtime_manifest: dict[str, str] = {}
        os.makedirs(self.output, mode=0o755, exist_ok=True)
        os.makedirs(self.work_root, mode=0o711, exist_ok=True)
        os.chmod(self.work_root, 0o711)

    def plan(self) -> WrapperPlan:
        socket_path = os.path.join(self.work_root, "run", "service.sock")
        return WrapperPlan(
            uid=SERVICE_UID, gid=SERVICE_GID, socket_path=socket_path,
            service_id=common.service_id(), roles=dict(ROLES),
            signer_uid=SIGNER_UID,
            artifacts=os.path.join(self.work_root, "artifacts"),
            work_dir=os.path.join(self.work_root, "p9-work"),
            signer_dir=self.signer_dir,
            trust_store=self.trust_store_signer)

    def _registry(self) -> svc.ConsumerRegistry:
        return svc.ConsumerRegistry((
            svc.ConsumerPolicy(
                consumer_id="executor", uid=EXECUTOR_UID,
                allowed_actions=frozenset({
                    "reserve", "assert", "record_evidence", "reconcile",
                    "interrupt", "status"}),
                agent_id="agent-s-synth", role="executor"),
            svc.ConsumerPolicy(
                consumer_id="coordinator", uid=COORDINATOR_UID,
                allowed_actions=frozenset({
                    "propose", "authorize", "status"}),
                agent_id=None, role="coordinator"),
            svc.ConsumerPolicy(
                consumer_id="observer", uid=OBSERVER_UID,
                allowed_actions=frozenset({"status"}),
                agent_id=None, role="observer"),
            svc.ConsumerPolicy(
                consumer_id="maintainer", uid=MAINTAINER_UID,
                allowed_actions=frozenset({"revoke", "recover", "status"}),
                agent_id=None, role="maintainer"),
        ), allow_same_uid=False)

    def _prepare(self) -> None:
        if os.geteuid() != 0:
            raise RuntimeError("root descartável obrigatório")
        if not isinstance(self.certified_sha, str) or len(self.certified_sha) != 40:
            raise RuntimeError("certified_sha obrigatório")
        harness = h.Harness(
            repo=self.repo, output=self.output, work_root=self.work_root,
            run_id=self.run_id, certified_sha=self.certified_sha,
            deadline_seconds=480.0)
        self.harness = harness
        harness.prepare_runtime_bundle()
        if not harness.verify_runtime_bundle():
            raise RuntimeError("runtime bundle inválido")
        self.p9_runtime = harness.runtime_dir
        self.p9_runtime_manifest = dict(harness.runtime_manifest)
        os.makedirs(self.signer_dir, mode=0o700, exist_ok=True)
        os.chmod(self.signer_dir, 0o700)
        if os.geteuid() == 0:
            os.chown(self.signer_dir, SIGNER_UID, SERVICE_GID)
        harness.signer_dir = self.signer_dir
        harness.signer = p14b.SyntheticSigner(self.signer_dir, persist=True)
        for name in (".p14b-synthetic-key", ".p14b-synthetic-key.pub"):
            path = os.path.join(self.signer_dir, name)
            if os.path.isfile(path):
                os.chown(path, SIGNER_UID, SERVICE_GID)
                os.chmod(path, 0o600 if name.endswith("key") else 0o644)
        harness.allowlist = cas.ApproverAllowlist(
            (harness.signer.approver_key(datetime.now(timezone.utc)),))
        svc.write_trust_store(self.trust_store_signer, harness.allowlist)
        os.chown(self.trust_store_signer, SIGNER_UID, SERVICE_GID)
        os.chmod(self.trust_store_signer, 0o600)
        with open(self.signer_passwd, "w", encoding="utf-8") as handle:
            handle.write(
                "root:x:0:0:root:/root:/usr/sbin/nologin\n"
                f"bt-p9-signer:x:{SIGNER_UID}:{SERVICE_GID}:P9 signer:"
                "/tmp:/usr/sbin/nologin\n")
        with open(self.signer_group, "w", encoding="utf-8") as handle:
            handle.write(
                f"root:x:0:\nbt-p9-signer:x:{SERVICE_GID}:\n")
        for path in (self.signer_passwd, self.signer_group):
            os.chmod(path, 0o644)
            os.chown(path, 0, 0)
        # NSS efêmero para TODOS os papéis, montado somente no namespace das
        # probes. Sem estas entradas, getpwuid/getgrgid falham para os UIDs
        # 65600–65604 e as cinco probes encerram com returncode != 0.
        role_passwd_lines = [
            "root:x:0:0:root:/root:/usr/sbin/nologin",
            f"bt-p9-service:x:{SERVICE_UID}:{SERVICE_GID}:P9 service:"
            "/tmp:/usr/sbin/nologin",
        ]
        role_passwd_lines.extend(
            f"bt-p9-{role}:x:{uid}:{gid}:P9 {role}:/tmp:/usr/sbin/nologin"
            for role, (uid, gid) in ROLES.items())
        role_group_lines = [
            "root:x:0:", f"bt-p9-service:x:{SERVICE_GID}:",
        ]
        role_group_lines.extend(
            f"bt-p9-{role}:x:{gid}:" for role, (_, gid) in ROLES.items())
        for path, payload in ((self.role_passwd, "\n".join(role_passwd_lines) + "\n"),
                              (self.role_group, "\n".join(role_group_lines) + "\n")):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.chmod(path, 0o644)
            os.chown(path, 0, 0)
        layout = harness.new_layout("p9")
        harness.prepare_trust(layout)
        from coord_trust_service import write_consumer_registry
        write_consumer_registry(layout.plan.registry_path, self._registry())
        harness._chown(layout.plan.registry_path, SERVICE_UID, SERVICE_GID, 0o600)
        harness.write_config(layout, common.config_mapping(
            layout.plan, max_workers=4, request_timeout_seconds=15.0))
        harness.start_service(layout, label="p9-wrapper")
        self.harness, self.layout = harness, layout
        for role in ("executor", "observer", "coordinator", "maintainer"):
            self.role_clients[role] = RoleClient(
                role, socket_path=layout.plan.socket_path,
                service_id=common.service_id(),
                wrapper_path=os.path.join(
                    self.p9_runtime, "coord_ops_p9_wrapper.py"),
                run_id=self.run_id, runtime_dir=self.p9_runtime)

    def _signer_command(self) -> list[str]:
        command = _setpriv_prefix(SIGNER_UID, SERVICE_GID) + [
            sys.executable, os.path.join(
                self.p9_runtime, "coord_ops_p9_pilot.py"),
            "--mode", "synthetic",
            "--role", "signer-helper", "--key-dir", self.signer_dir,
            "--trust-store", self.trust_store_signer,
        ]
        inner = " && ".join((
            f"{h.MOUNT} --bind {shlex.quote(self.signer_passwd)} /etc/passwd",
            f"{h.MOUNT} --bind {shlex.quote(self.signer_group)} /etc/group",
            "exec " + shlex.join(command),
        ))
        return [h.UNSHARE, "-m", "--propagation", "private",
                "--", "/bin/sh", "-c", inner]

    def _measure(self, *, include_status: bool = True) -> dict[str, Any]:
        assert self.harness is not None and self.layout is not None
        plan = self.layout.plan
        service_status = self.harness.proc_status(self.harness.service.proc.pid)
        socket_info = os.lstat(plan.socket_path)
        paths = [plan.state_dir, plan.trust_store_path, plan.registry_path,
                 plan.anchor_dir, self.signer_dir,
                 os.path.join(self.signer_dir, ".p14b-synthetic-key")]
        probes = {}
        for role, (uid, gid) in ROLES.items():
            try:
                probes[role] = Probe(
                    uid, gid, paths,
                    wrapper_path=os.path.join(
                        self.p9_runtime, "coord_ops_p9_wrapper.py"),
                    run_id=self.run_id,
                    runtime_dir=self.p9_runtime,
                    identity_files=(self.role_passwd, self.role_group)).run()
            except ProbeFailure as exc:
                probes[role] = {
                    **exc.evidence(), "role": role,
                    "expected_uid": uid, "expected_gid": gid,
                }
            except Exception as exc:  # noqa: BLE001
                probes[role] = {
                    "status": "UNAVAILABLE",
                    "error": type(exc).__name__,
                    "stage": "probe_setup",
                    "returncode": None,
                    "stderr_sanitized": "",
                    "role": role, "expected_uid": uid,
                    "expected_gid": gid,
                }
        network = _network_probe()
        if include_status:
            status = self.role_clients["executor"].request(
                "status", {"mission_id": "MISS-P9-SYNTH-H3001"},
                request_id="p9-measure-status")
        else:
            status = {"ok": None, "result": {}}
        status_result = status.get("result") if isinstance(
            status.get("result"), Mapping) else {}
        audit_available = all(client.audit_available
                              for client in self.role_clients.values())
        http_events = (sum(client.http_events or 0
                           for client in self.role_clients.values())
                       if audit_available else None)
        imports = sorted({
            name for client in self.role_clients.values()
            for name in client.imports})
        executor_paths = probes.get("executor", {}).get("paths", {})
        signer_paths = probes.get("signer", {}).get("paths", {})
        key_path = os.path.join(self.signer_dir, ".p14b-synthetic-key")
        key_denied = executor_paths.get(key_path) == "PermissionError"
        key_readable = signer_paths.get(key_path) == "readable"
        files = {
            "state_dir": os.path.isdir(plan.state_dir),
            "trust_store": os.path.isfile(plan.trust_store_path),
            "registry": os.path.isfile(plan.registry_path),
            "anchor": os.path.isfile(plan.anchor_path),
            "signer_key": os.path.isfile(key_path),
        }
        return {
            "service": service_status,
            "probes": probes,
            "socket": {
                "is_socket": (socket_info.st_mode & 0o170000) == 0o140000,
                "mode": oct(socket_info.st_mode & 0o777),
                "uid": socket_info.st_uid, "gid": socket_info.st_gid,
            },
            "network": network,
            "status": {"ok": bool(status.get("ok")),
                       "real_transport": status_result.get("real_transport"),
                       "quarantined": status_result.get("quarantined")},
            "traffic": {"audit_available": audit_available,
                        "http_events": http_events,
                        "imports": imports},
            "key": {"executor_denied": key_denied,
                    "signer_readable": key_readable},
            "files": files,
            "signer_uid": probes.get("signer", {}).get("uid_effective"),
            "executor_uid": probes.get("executor", {}).get("uid_effective"),
            "signer_real_uid": probes.get("signer", {}).get("uid"),
            "executor_real_uid": probes.get("executor", {}).get("uid"),
            "signer_gid_effective": probes.get("signer", {}).get(
                "gid_effective"),
            "executor_gid_effective": probes.get("executor", {}).get(
                "gid_effective"),
        }

    @staticmethod
    def _properties(measured: Mapping[str, Any]) -> dict[str, Any]:
        traffic = measured.get("traffic") or {}
        status = measured.get("status") or {}
        socket = measured.get("socket") or {}
        key = measured.get("key") or {}
        network = measured.get("network") or {}
        def item(declared: Any, observed: Any, status_value: str,
                 evidence: Mapping[str, Any]) -> dict[str, Any]:
            return {"declared": declared, "observed": observed,
                    "status": status_value, "evidence": dict(evidence)}
        executor = (measured.get("probes") or {}).get("executor") or {}
        signer = (measured.get("probes") or {}).get("signer") or {}
        executor_effective_uid = executor.get("uid_effective")
        signer_effective_uid = signer.get("uid_effective")
        executor_probe_measured = (
            executor.get("status") == "OBSERVED"
            and type(executor_effective_uid) is int)
        signer_probe_measured = (
            signer.get("status") == "OBSERVED"
            and type(signer_effective_uid) is int)
        executor_probe_observed = (
            executor_probe_measured
            and executor_effective_uid == EXECUTOR_UID
            and executor.get("identity_status") == "OBSERVED")
        signer_probe_observed = (
            signer_probe_measured
            and signer_effective_uid == SIGNER_UID
            and signer.get("identity_status") == "OBSERVED")
        identity_mismatch = (
            executor_probe_measured and signer_probe_measured
            and (executor_effective_uid != EXECUTOR_UID
                 or signer_effective_uid != SIGNER_UID
                 or executor.get("identity_status") != "OBSERVED"
                 or signer.get("identity_status") != "OBSERVED"))
        key_probe_available = (
            executor_probe_observed and signer_probe_observed
            and isinstance(key.get("executor_denied"), bool)
            and isinstance(key.get("signer_readable"), bool))
        key_access_status = (
            "OBSERVED" if key_probe_available
            and key.get("executor_denied") is True
            and key.get("signer_readable") is True
            else "FAIL" if key_probe_available or identity_mismatch
            else "UNAVAILABLE")
        if executor_probe_observed and signer_probe_observed:
            signer_separate_status = (
                "OBSERVED" if signer_effective_uid != executor_effective_uid
                else "FAIL")
            signer_separate_value: Optional[bool] = (
                signer_effective_uid != executor_effective_uid)
        elif identity_mismatch:
            signer_separate_status = "FAIL"
            signer_separate_value = False
        else:
            signer_separate_status = "UNAVAILABLE"
            signer_separate_value = None
        return {
            "real_transport": item(
                False, status.get("real_transport"),
                "OBSERVED" if status.get("real_transport") is False else "FAIL",
                {"service_status": status}),
            "http_posts": (
                item(0, traffic.get("http_events"),
                     "OBSERVED" if traffic.get("http_events") == 0 else "FAIL",
                     {"audit": traffic})
                if traffic.get("audit_available") is True
                and isinstance(traffic.get("http_events"), int)
                else item(0, None, "UNAVAILABLE", {"audit": traffic})),
            "llm_calls": item(
                0, None, "UNAVAILABLE",
                {"reason": "imports não são chamadas; sem auditoria de LLM",
                 "imports": traffic.get("imports", [])}),
            "open_code_calls": item(
                0, None, "UNAVAILABLE",
                {"reason": "imports não são chamadas; sem auditoria OpenCode",
                 "imports": traffic.get("imports", [])}),
            "signer_separate": item(
                True, signer_separate_value, signer_separate_status,
                {"signer_effective_uid": signer_effective_uid,
                 "executor_effective_uid": executor_effective_uid,
                 "signer_expected_uid": SIGNER_UID,
                 "executor_expected_uid": EXECUTOR_UID,
                 "signer_probe_status": signer.get("status"),
                 "executor_probe_status": executor.get("status"),
                 "signer_identity_status": signer.get("identity_status"),
                 "executor_identity_status": executor.get(
                     "identity_status")}),
            "private_key_accessed": item(
                False,
                not key.get("executor_denied")
                if key_probe_available else None,
                key_access_status,
                {"executor_denied": key.get("executor_denied"),
                 "signer_readable": key.get("signer_readable"),
                 "executor_probe_status": executor.get("status"),
                 "executor_identity_status": executor.get("identity_status"),
                 "signer_probe_status": signer.get("status"),
                 "signer_identity_status": signer.get("identity_status")}),
            "socket_real": item(
                True, socket.get("is_socket") is True,
                "OBSERVED" if socket.get("is_socket") else "FAIL", socket),
            "network_blocked": item(
                True, network.get("observed"),
                network.get("status", "UNAVAILABLE"), network),
        }

    def execute(self) -> dict[str, Any]:
        # Identidade persistente do grupo de processos do piloto: sobrevive
        # ao reparentamento/encerramento do pai para a pós-verificação (F4).
        common.write_json(
            self.identity_path,
            {"schema": "BT-COORD-P9-PROCESS-IDENTITY-V1",
             "run_id": self.run_id, "pid": os.getpid(),
             "pgid": os.getpgrp(), "sid": os.getsid(0)},
            mode=0o644)
        self._prepare()
        start_measured = self._measure(include_status=False)
        driver = p9.PilotDriver(
            role_clients=self.role_clients,
            signer=p9.SubprocessSigner(
                self._signer_command(),
                extra_env={"COORD_P9_RUN_ID": self.run_id,
                           "PYTHONPATH": self.p9_runtime}),
            work_dir=os.path.join(self.work_root, "p9-work"),
            artifacts_dir=os.path.join(self.work_root, "artifacts"),
            source_head=self.source_head,
            socket_real=True,
            measurements={},
            protected_paths=(self.repo, self.layout.plan.state_dir,
                             self.layout.plan.anchor_dir,
                             self.harness.runtime_dir,
                             os.path.join(self.work_root, "artifacts")),
            cleanup_root=self.work_root,
            scenario="all")
        driver.run_positive(roles=False, client_roles=True,
                            tag_prefix="H3")
        summary = driver.run(
            ("H3b", "H4", "H5", "H6", "H7", "H8", "H9", "H10"))
        end_measured = self._measure(include_status=True)
        start_traffic = start_measured.get("traffic") or {}
        end_traffic = end_measured.get("traffic") or {}
        combined_traffic = {
            "audit_available": (start_traffic.get("audit_available") is True
                                and end_traffic.get("audit_available") is True),
            "http_events": ((start_traffic.get("http_events") or 0)
                            + (end_traffic.get("http_events") or 0)
                            if start_traffic.get("http_events") is not None
                            and end_traffic.get("http_events") is not None
                            else None),
            "imports": sorted(set(start_traffic.get("imports") or ())
                              | set(end_traffic.get("imports") or ())),
        }
        measured = dict(end_measured)
        measured["traffic"] = combined_traffic
        properties = self._properties(measured)
        summary["properties"] = properties
        summary["measurements"] = {
            "service": measured.get("service"),
            "probes": measured.get("probes"),
            "socket": measured.get("socket"),
            "network": measured.get("network"),
            "traffic_start": start_traffic,
            "traffic_end": end_traffic,
            "traffic": measured.get("traffic"),
            "key": measured.get("key"),
        }
        probes = measured.get("probes") or {}
        key = measured.get("key") or {}
        matrix = summary.setdefault("matrix", {})
        def zero_caps(value: Any) -> bool:
            return str(value).lower() in {"0", "0" * 16}
        service = measured.get("service") or {}
        h0 = (
            service.get("uid") == SERVICE_UID
            and service.get("gid") == SERVICE_GID
            and zero_caps(service.get("cap_eff"))
            and str(service.get("no_new_privs")) == "1"
            and measured.get("network", {}).get("observed") is True
            and all(value is True for value in
                    (measured.get("files") or {}).values())
        )
        for role, (uid, gid) in ROLES.items():
            probe = probes.get(role) or {}
            h0 = h0 and probe.get("uid") == uid \
                and probe.get("uid_effective") == uid \
                and probe.get("gid") == gid \
                and probe.get("gid_effective") == gid
            h0 = h0 and zero_caps(probe.get("cap_eff"))
            h0 = h0 and str(probe.get("no_new_privs")) == "1"
        matrix["H0"] = {"gate": "H0",
                        "status": "PASS" if h0 else "BLOCKED",
                        "detail": "UID/GID/caps/no_new_privs/rede/arquivos medidos"
                        if h0 else "isolamento incompleto",
                        "code": None,
                        "evidence": {"files": measured.get("files"),
                                     "service": service,
                                     "network": measured.get("network")}}
        state_path = self.layout.plan.state_dir
        trust_path = self.layout.plan.trust_store_path
        registry_path = self.layout.plan.registry_path
        anchor_path = self.layout.plan.anchor_dir
        key_path = os.path.join(self.signer_dir, ".p14b-synthetic-key")
        denied_ok = True
        for role in ("executor", "observer", "coordinator", "maintainer"):
            paths = (probes.get(role) or {}).get("paths") or {}
            denied_ok = denied_ok and all(
                paths.get(path) == "PermissionError"
                for path in (state_path, trust_path, registry_path,
                             anchor_path, key_path))
        socket = measured.get("socket") or {}
        socket_ok = (socket.get("is_socket") is True
                     and socket.get("mode") == "0o660"
                     and socket.get("uid") == SERVICE_UID
                     and socket.get("gid") == SERVICE_GID)
        h2 = denied_ok and socket_ok and key.get("executor_denied") is True
        matrix["H2"] = {"gate": "H2",
                        "status": "PASS" if h2 else "BLOCKED",
                        "detail": "state/trust/registry/anchor/chave negados; socket 0660"
                        if h2 else "acesso ou socket divergente",
                        "code": None,
                        "evidence": {"socket": socket,
                                     "key": key}}
        h1 = (measured.get("status", {}).get("ok") is True
              and measured.get("socket", {}).get("is_socket") is True)
        matrix["H1"] = {"gate": "H1",
                        "status": "PASS" if h1 else "BLOCKED",
                        "detail": "status/socket observados" if h1
                        else "health/socket indisponível",
                        "code": None, "evidence": {}}
        h14_ok = (properties.get("real_transport", {}).get("observed") is False
                  and properties.get("real_transport", {}).get("status")
                  == "OBSERVED"
                  and properties.get("network_blocked", {}).get("observed")
                  is True)
        matrix["H14"] = {"gate": "H14",
                         "status": "PASS" if h14_ok else "BLOCKED",
                         "detail": "modo synthetic/real transport medidos"
                         if h14_ok else "modo/transporte não medidos",
                         "code": None,
                         "evidence": {"real_transport": properties.get(
                             "real_transport"), "network": properties.get(
                                 "network_blocked")}}
        matrix["H11"] = {"gate": "H11", "status": "BLOCKED",
                         "detail": "rollback/quarentena exige execução dedicada",
                         "code": None, "evidence": {}}
        matrix["H12"] = {"gate": "H12", "status": "BLOCKED",
                         "detail": "falha interna só no teste host-only",
                         "code": None, "evidence": {}}
        matrix["H13"] = {"gate": "H13", "status": "BLOCKED",
                         "detail": "limpeza externa/VM ainda não executada",
                         "code": None, "evidence": {}}
        matrix["H15"] = {"gate": "H15", "status": "BLOCKED",
                         "detail": "OpenCode real fora do piloto sintético",
                         "code": None, "evidence": {}}
        summary["overall"] = (
            "FAIL" if any(item.get("status") == "FAIL"
                          for item in matrix.values())
            else "PASS" if all(item.get("status") == "PASS"
                               for item in matrix.values())
            else "BLOCKED")
        service_observed = measured.get("service") or {}
        summary["wrapper"] = {"schema": WRAPPER_SCHEMA,
                              "mode": "synthetic",
                              "uid": service_observed.get("uid"),
                              "gid": service_observed.get("gid"),
                              "signer_uid": measured.get("signer_uid"),
                              "executor_uid": measured.get("executor_uid"),
                              "declared": {"service_uid": SERVICE_UID,
                                           "service_gid": SERVICE_GID,
                                           "signer_uid": SIGNER_UID,
                                           "executor_uid": EXECUTOR_UID},
                              "run_id": self.run_id,
                              "p9_runtime_manifest_sha256": __import__(
                                  "hashlib").sha256(common.canonical_json(
                                      self.p9_runtime_manifest).encode(
                                          "utf-8")).hexdigest(),
                              "measured": True}
        sanitized = common.sanitize_value(
            summary, (self.work_root, self.repo, self.output))
        common.write_json(
            os.path.join(self.output, "p9-wrapper-summary.json"), sanitized,
            mode=0o644)
        source_summary = os.path.join(
            self.work_root, "artifacts", "summary.json")
        if os.path.isfile(source_summary):
            common.write_json(
                os.path.join(self.output, "p9-driver-summary.json"),
                common.read_json(source_summary), mode=0o644)
        self.driver = driver
        return sanitized

    def cleanup(self) -> dict[str, Any]:
        socket_path = self.layout.plan.socket_path if self.layout else ""
        if self.harness is not None:
            self.harness.cleanup()
        evidence = {
            "work_root_removed": not os.path.exists(self.work_root),
            "socket_removed": bool(socket_path) and not os.path.exists(socket_path),
            "artifacts_preserved": all(os.path.isfile(os.path.join(
                self.output, name)) for name in (
                    "p9-wrapper-summary.json", "p9-driver-summary.json")),
            "external_vm_destroyed": False,
        }
        common.write_json(
            os.path.join(self.output, "p9-cleanup.json"), evidence, mode=0o644)
        return evidence


def exit_code_for_summary(summary: Mapping[str, Any]) -> int:
    overall = summary.get("overall")
    if overall == "PASS":
        return 0
    if overall == "BLOCKED":
        return 2
    return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P9.4 multi-UID wrapper")
    parser.add_argument("--repo")
    parser.add_argument("--output")
    parser.add_argument("--work-root")
    parser.add_argument("--run-id")
    parser.add_argument("--certified-sha")
    parser.add_argument("--source-head", default="UNKNOWN")
    parser.add_argument("--identity-path")
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--role", choices=("service-client", "identity-probe"))
    parser.add_argument("--socket")
    parser.add_argument("--service-uid", type=int)
    parser.add_argument("--service-gid", type=int)
    parser.add_argument("--service-id")
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--timeout", type=float, default=30.0)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.role == "service-client":
        if not args.socket or args.service_uid is None:
            return 2
        return service_client_main(args)
    if args.role == "identity-probe":
        return identity_probe_main(args)
    if not args.plan and not args.execute:
        print("P9-WRAPPER-PLAN-OR-EXECUTE-REQUIRED", file=sys.stderr)
        return 2
    if not all((args.repo, args.output, args.work_root, args.run_id)):
        print("P9-WRAPPER-CORE-ARGS-MISSING", file=sys.stderr)
        return 2
    wrapper = P9Wrapper(
        repo=args.repo, output=args.output, work_root=args.work_root,
        run_id=args.run_id, certified_sha=args.certified_sha,
        source_head=args.source_head)
    if args.identity_path:
        wrapper.identity_path = args.identity_path
    if args.plan:
        print(common.canonical_json(wrapper.plan().mapping()), flush=True)
        return 0
    try:
        summary = wrapper.execute()
        print(common.canonical_json(summary), flush=True)
        return exit_code_for_summary(summary)
    finally:
        wrapper.cleanup()


if __name__ == "__main__":
    sys.exit(main())
