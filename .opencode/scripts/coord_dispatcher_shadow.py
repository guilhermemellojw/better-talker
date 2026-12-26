#!/usr/bin/env python3
"""Serviço sombra do despachante (Fase 1 da visão do aprovador, D-016).

Loop contínuo de dry-run: valida fila, WIP e modelo e registra o que
despacharia — nenhum POST, nunca. O cliente é somente leitura por
construção (``allow_write=False``); este script não importa nem chama
``dispatch_next``.

Credencial: arquivo entregue pelo systemd (``LoadCredentialEncrypted=``
expõe ``$CREDENTIALS_DIRECTORY/opencode-password``) ou ``--credential-file``
0600. Nunca em argumento, log, estado ou JSON de missão. ``--auth-env``
existe só para teste manual equivalente ao disparo atual.

Endpoint: relido a cada ciclo de ``--endpoint-file`` (JSON
``{"endpoint": "http://127.0.0.1:<porta>"}`` ou texto puro), para
sobreviver a restart da instância com porta nova sem ``ss`` manual.
``--endpoint`` fixo continua aceito.

Kill switch: arquivo ``PAUSED`` ao lado do estado pausa os ciclos
(registra e espera); ``systemctl --user stop`` para o serviço. SIGTERM
encerra limpo entre ciclos.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import sys
import time
from typing import Any, Callable, Optional, Sequence

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_pilot as pilot  # noqa: E402

DEFAULT_INTERVAL_SECONDS = 30.0
DEFAULT_ENDPOINT_FILE = os.path.expanduser(
    "~/.local/state/better-talker/endpoint.json")
CREDENTIAL_NAME = "opencode-password"


def _log(record: dict[str, Any]) -> None:
    print(json.dumps(record, ensure_ascii=False, sort_keys=True),
          flush=True)


def read_credential(*, credential_file: Optional[str] = None,
                    auth_env: Optional[str] = None,
                    environ: Optional[dict[str, str]] = None) -> str:
    """Senha da instância sem nunca registrá-la.

    Ordem: arquivo explícito, ``$CREDENTIALS_DIRECTORY`` do systemd,
    variável de ambiente nomeada (teste manual). Arquivo precisa ser
    0600 ou mais restrito fora do diretório de credenciais do systemd.
    """
    environ = os.environ if environ is None else environ
    path = credential_file
    if not path:
        cred_dir = environ.get("CREDENTIALS_DIRECTORY")
        if cred_dir:
            candidate = os.path.join(cred_dir, CREDENTIAL_NAME)
            if os.path.exists(candidate):
                path = candidate
    if path:
        mode = os.stat(path).st_mode & 0o777
        if mode & 0o077:
            raise disp.DispatchError(
                f"arquivo de credencial com permissão {mode:o}; "
                "exigido 0600 ou mais restrito")
        with open(path, encoding="utf-8") as handle:
            password = handle.read().strip()
        if not password:
            raise disp.DispatchError("arquivo de credencial vazio")
        return password
    if auth_env:
        password = environ.get(auth_env, "")
        if not password:
            raise disp.DispatchError(
                f"variável {auth_env} ausente ou vazia")
        return password
    raise disp.DispatchError(
        "nenhuma credencial: use LoadCredentialEncrypted= "
        f"({CREDENTIAL_NAME}), --credential-file 0600 ou --auth-env")


def read_endpoint(*, endpoint: Optional[str] = None,
                  endpoint_file: Optional[str] = None) -> str:
    """Endpoint atual da instância, relido a cada ciclo."""
    if endpoint:
        return pilot.canonical_endpoint(endpoint)
    path = endpoint_file or DEFAULT_ENDPOINT_FILE
    try:
        with open(path, encoding="utf-8") as handle:
            raw = handle.read().strip()
    except OSError as exc:
        raise disp.DispatchError(
            f"arquivo de endpoint ilegível ({path}): {exc.strerror}; "
            "grave o endpoint da instância nele ou use --endpoint")
    value = raw
    if raw.startswith("{"):
        try:
            value = str(json.loads(raw).get("endpoint", "")).strip()
        except ValueError:
            value = ""
    if not value:
        raise disp.DispatchError(
            f"arquivo de endpoint sem endpoint válido: {path}")
    return pilot.canonical_endpoint(value)


def paused_path(state_path: str) -> str:
    return os.path.join(
        os.path.dirname(os.path.abspath(state_path)), "PAUSED")


def shadow_cycle(*, queue_dir: str, state_path: str,
                 endpoint: Optional[str] = None,
                 endpoint_file: Optional[str] = None,
                 credential_file: Optional[str] = None,
                 auth_env: Optional[str] = None,
                 client_factory: Optional[Callable[..., Any]] = None,
                 ) -> dict[str, Any]:
    """Um ciclo de sombra: dry-run somente leitura, zero POST."""
    if os.path.exists(paused_path(state_path)):
        return {"mode": "shadow", "paused": True, "posts": 0,
                "reason": "arquivo PAUSED presente; nada despachado"}
    resolved = read_endpoint(endpoint=endpoint,
                             endpoint_file=endpoint_file)
    password = read_credential(credential_file=credential_file,
                               auth_env=auth_env)
    if client_factory is not None:
        client = client_factory(resolved, password)
    else:
        auth = pilot.ExperimentalAuth(
            resolved, password_provider=lambda: password)
        client = pilot.LocalHttpClient(
            resolved, allowed_port=pilot.endpoint_port(resolved),
            allow_write=False, auth=auth)
    result = disp.dry_run(client, queue_dir=queue_dir,
                          state_path=state_path)
    result["mode"] = "shadow"
    result["paused"] = False
    return result


def _decision_key(record: dict[str, Any]) -> str:
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def run_loop(*, interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
             max_cycles: Optional[int] = None,
             sleep: Callable[[float], None] = time.sleep,
             log: Callable[[dict[str, Any]], None] = _log,
             should_stop: Optional[Callable[[], bool]] = None,
             **cycle_kwargs: Any) -> int:
    """Loop de sombra com log só quando a decisão muda (anti-spam)."""
    if interval_seconds <= 0:
        raise disp.DispatchError("--interval-seconds deve ser positivo")
    last_key: Optional[str] = None
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        if should_stop is not None and should_stop():
            log({"mode": "shadow", "stopped": True, "posts": 0})
            return 0
        try:
            record = shadow_cycle(**cycle_kwargs)
        except (disp.DispatchError, OSError, ValueError) as exc:
            record = {"mode": "shadow", "blocked": True, "posts": 0,
                      "reason": str(exc)}
        key = _decision_key(record)
        if key != last_key:
            log(record)
            last_key = key
        cycles += 1
        if max_cycles is None or cycles < max_cycles:
            sleep(interval_seconds)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Serviço sombra do despachante (Fase 1, D-016): "
                    "dry-run contínuo, nenhum POST")
    parser.add_argument("--endpoint",
                        help="http://127.0.0.1:<porta> fixo da instância")
    parser.add_argument("--endpoint-file", default=DEFAULT_ENDPOINT_FILE,
                        help="arquivo com o endpoint atual da instância "
                             "(relido a cada ciclo)")
    parser.add_argument("--credential-file",
                        help="arquivo 0600 com a senha da instância "
                             "(default: $CREDENTIALS_DIRECTORY/"
                             f"{CREDENTIAL_NAME})")
    parser.add_argument("--auth-env", metavar="NOME",
                        help="variável com a senha (só teste manual)")
    parser.add_argument("--queue-dir", default=disp.DEFAULT_QUEUE)
    parser.add_argument("--state", default=disp.DEFAULT_STATE)
    parser.add_argument("--interval-seconds", type=float,
                        default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--once", action="store_true",
                        help="um único ciclo e sai (validação manual)")
    args = parser.parse_args(argv)

    stopping = {"flag": False}

    def _stop(signum: int, frame: Any) -> None:
        stopping["flag"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        return run_loop(
            interval_seconds=args.interval_seconds,
            max_cycles=1 if args.once else None,
            should_stop=lambda: stopping["flag"],
            queue_dir=args.queue_dir, state_path=args.state,
            endpoint=args.endpoint, endpoint_file=args.endpoint_file,
            credential_file=args.credential_file, auth_env=args.auth_env)
    except disp.DispatchError as exc:
        _log({"mode": "shadow", "blocked": True, "posts": 0,
              "reason": str(exc)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
