# Despachante mínimo (P1.3/P1.4) — fila local, gatilho manual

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
  gratuito do pool vivo por rotação de menor uso no melhor tier de
  contexto (Free First / 1M Preferred). Pago da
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

## Troca em limite entre missões (P1.4)

Erro de rate limit/quota (HTTP 429, ou 402/503 com texto de
limite/quota/capacidade, ou erro estruturado de limite durante a
execução) marca o modelo como limitado no estado, com evidência,
horário e cooldown (default 1h, `--cooldown-seconds`). A missão
seguinte seleciona outro gratuito do pool automaticamente; pool
gratuito esgotado (vazio ou todo em cooldown) cai em pago da franquia
Go com critério `pool_esgotado` e justificativa registrados (D-014),
ou pausa avisando, sem enviar nada, se nenhum pago elegível existir.
Falhas repetidas do gratuito no mesmo `task_type` na avaliação
integrada escalam direto ao pago com critério `avaliacao` e as
missões citadas. Cooldown expirado libera o modelo.

Rejeição definitiva antes da aceitação do prompt deixa a missão em
`BLOCKED_LIMIT`, elegível para novo despacho em outro modelo (tentativa
registrada, sem reenvio cego). Limite durante a execução deixa a
missão em `MODEL_LIMITED` e só afeta a seleção seguinte — retomada da
mesma tarefa é a P1.5. Dry-run e despacho usam o mesmo caminho de
seleção, com releitura limitada do catálogo quando o pool vem vazio
(instância aquecendo após restart).
