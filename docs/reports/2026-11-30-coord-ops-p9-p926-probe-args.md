# COORD-OPS/P9.26 — correção focal dos argumentos das probes

**Baseline:** `e2d31e58a58106beb5a09c1495208b52c10be4d1`
**Causa confirmada:** `coord_ops_p9_wrapper.py` Probe construía `--path *paths`, incompatível com `action="append"` do parser produtivo (P9.25: 5/5 probes `unrecognized arguments`, stage `identity_probe_execution`, rc 2).

## Fail-first (formato antigo, parser produtivo)
Comando: `--role identity-probe --path /tmp/a /tmp/b with space`
rc=2
stderr_tail:
```
d RUN_ID] [--certified-sha CERTIFIED_SHA]
          [--source-head SOURCE_HEAD] [--identity-path IDENTITY_PATH] [--plan]
          [--execute] [--role {service-client,identity-probe}]
          [--socket SOCKET] [--service-uid SERVICE_UID]
          [--service-gid SERVICE_GID] [--service-id SERVICE_ID] [--path PATH]
          [--timeout TIMEOUT]
-c: error: unrecognized arguments: /tmp/b with space
```

## Corrigido (um --path por valor, montagem única reutilizada)
Comando: `--role identity-probe --path /tmp/a --path '/tmp/b with space'`
rc=0
stdout: `['/tmp/a', '/tmp/b with space']`

## Cobertura
- `test_probe_path_arguments_cover_productive_parser_and_roles`: reproduz formato antigo (SystemExit), exercita parser produtivo com args efetivamente construídos para os dois caminhos (com/sem identity_files), 5 papéis, zero/um/múltiplos caminhos incluindo espaços; confirma chegada à probe via execução real do wrapper identity-probe.
- `test_wrapper_properties_require_observation`: preserva critérios de identidade/acesso à chave (OBSERVED/UNAVAILABLE/FAIL fail-closed).

## Validação
- Focais: `test_coord_ops_p9_pilot.P9PilotTest.test_probe_path_arguments_cover_productive_parser_and_roles`, `test_wrapper_properties_require_observation`, `test_coord_ops_p9_verification` — OK.
- Discover: 603 tests, OK. Baseline CI atualizado 602→603 / 769→770.

Sem cgroup/probe preflight/dispatch alterados. Autorização P9.25 consumida; sem workflow_dispatch.
