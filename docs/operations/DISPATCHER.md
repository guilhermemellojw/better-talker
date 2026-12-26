# Despachante mínimo (P1.3) — fila local, gatilho manual

Script: `.opencode/scripts/coord_dispatcher.py`. Sem daemon: cada
execução com `--dispatch-next` despacha **uma** missão. Sem a flag, é
dry-run somente leitura (valida fila, WIP e modelo; nenhum POST).

## Fila

Diretório local no Fedora (default
`~/.local/state/better-talker/queue/`), um arquivo `*.json` por missão,
despachadas em ordem de nome de arquivo. Formato:

```json
{
  "mission_id": "MISS-EXEMPLO-001",
  "agent": "A",
  "worktree": "/home/guilherme/Documentos/better-talker/repo",
  "scope": "somente leitura; nenhum arquivo editado",
  "instructions": "Leia o kernel e resuma os gates duros.",
  "task_type": "docs",
  "authorization_reference": "P1.3-primeira-missao-2026-12-26"
}
```

Campos opcionais:

- `model_ref`: modelo exato (ex.: `opencode/hy4-flash-free`). Ausente =
  primeiro gratuito do pool vivo (Free First / 1M Preferred). Pago da
  franquia Go (ex.: `opencode-go/deepseek-v4.1-flash`) exige também
  `paid_criterion` (`pool_esgotado` | `avaliacao` | `qualidade`) e
  `paid_justification` — critério da D-014, registrado na avaliação.
  Modelo fora do pool e fora da franquia Go é bloqueado sem enviar.
- `permission_profile`: `read_only` (default: negar tudo, permitir
  `question` e leitura da worktree) ou `declared`, com `permissions`
  explícitas começando obrigatoriamente com `deny *`.

`agent` é o papel (`A`–`E`, `S`, `coordenador`); a sessão OpenCode usa o
agente `build` com as permissões do perfil. WIP 1 por papel.

## Estado e avaliação

Fonte única local (default
`~/.local/state/better-talker/dispatcher/state.json`, 0600): missões com
estado (`PLANNED` → `DISPATCHING` → `RUNNING` → `COMPLETED` /
`BLOCKED` / `UNKNOWN` / `RESULT_NOT_OBSERVED`) e `evaluations`, o
registro da avaliação integrada da D-014 por missão terminal (modelo,
categoria de custo, seleção/critério, custo e tokens observados,
sucesso/falha/bloqueio/unknown, retrabalho a preencher na revisão).

Missão já registrada no estado nunca é reenviada; `UNKNOWN` reconcilia
com `--status MISSION_ID` (somente leitura). O kernel da worktree vai
embutido no prompt, com hash registrado; o resultado esperado começa
com a linha `RESULTADO <mission_id>`.

## Uso

```bash
python3 .opencode/scripts/coord_dispatcher.py --list
python3 .opencode/scripts/coord_dispatcher.py \
  --endpoint http://127.0.0.1:<porta> --auth-env COORD_PILOT_AUTH
python3 .opencode/scripts/coord_dispatcher.py \
  --endpoint http://127.0.0.1:<porta> --auth-env COORD_PILOT_AUTH \
  --dispatch-next
```

Merge, schema, TRUST e release continuam só com autorização explícita
do mantenedor; o despachante não mergeia nada.
