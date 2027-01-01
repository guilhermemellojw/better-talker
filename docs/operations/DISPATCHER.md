# Despachante mínimo (P1.3–P1.6 + falhas de campo) — fila local, gatilho manual

Coordenador único de despacho (D-015): o despachante despacha dentro
do escopo autorizado de cada missão; o supervisor S só observa
(SHADOW), sem proposta paralela obrigatória por missão.

Script: `.opencode/scripts/coord_dispatcher.py`. Sem daemon de
despacho: cada execução com `--dispatch-next` despacha **uma** missão.
Sem a flag, é dry-run somente leitura (valida fila, WIP e modelo;
nenhum POST). A Fase 1 da visão do aprovador (D-016) adiciona o
**serviço sombra** (`coord_dispatcher_shadow.py`): dry-run contínuo via
systemd de usuário, credencial cifrada e kill switch `PAUSED`, ainda
sem nenhum POST — ver [SHADOW_SERVICE.md](SHADOW_SERVICE.md). A
Fase 2 (fila que anda sozinha) está preparada e **desligada**:
`coord_dispatcher_auto.py` só despacha com `auto.json`
`"enabled": true` ao lado do estado, orçamento diário com teto de
custo pago default 0 e kill switch `PAUSED`/parar o serviço — ver
[AUTO_SERVICE.md](AUTO_SERVICE.md). Sem ativação do mantenedor,
o gatilho continua manual. A Fase 3 (coordenador gerando a próxima
missão) está preparada em modo proposta aprovada: ao concluir, o
despachante grava `results/<mission_id>.md` e
`coord_coordinator.py` propõe a próxima missão da receita
diagnóstico→implementação→revisão→correção sem enfileirar sozinho
— ver [PHASE3_COORDINATOR.md](PHASE3_COORDINATOR.md).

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
  gratuito do pool vivo por rotação ponderada AUTO-9 no melhor tier de
  contexto (Free First / 1M Preferred). Pago da
  franquia Go (ex.: `opencode-go/deepseek-v4.1-flash`) exige também
  `paid_criterion` (`pool_esgotado` | `avaliacao` | `qualidade`) e
  `paid_justification` — critério da D-014, registrado na avaliação.
  Modelo fora do pool e fora da franquia Go é bloqueado sem enviar.
- `permission_profile`: `read_only` (default: negar tudo, permitir
  `question`, `read`/`glob`/`grep` internos — o recurso de `read` é o
  caminho relativo à worktree; caminho absoluto externo, fuga com
  `..` e `.env` negados; escrita negada) ou `declared`, com
  `permissions` explícitas começando obrigatoriamente com `deny *`.
- `question_policy`: `forbid` (default; campo ausente também é
  `forbid`) ou `allow` (opt-in explícito). Em `forbid`, a política
  remove o `allow` de `question` e anexa `deny` final; se o agente
  ainda tentar a ferramenta e o harness responder
  `Permission denied: question` (resultado de ferramenta/erro
  estruturado), a missão fecha `BLOCKED` sem reenvio, com avaliação
  `blocked` e lease do assento liberado. O coordenador também gera
  missões com `forbid` por padrão; `allow` só com opt-in explícito.
- `question_auto_answer`: `off` (default) ou `bounded` (AUTO-12,
  opt-in explícito por missão; exige `question_policy=allow`). Só com
  `question_policy=allow`, `question_auto_answer=bounded`,
  `coordinator.stage`/`cycle_id` previstos e
  `coordinator_auto_answer=true` no `auto.json` o despachante pode
  responder pergunta estrutural elegível sem intervenção humana;
  qualquer dúvida/limite cai no timeout/escala existente. O campo é
  validado e preservado no registro/retomada; `bounded` com
  `forbid` é rejeitado na validação.
- `interaction_mode`: `standard` (default) ou `guided` (missão guiada em
  aparelho real, AUTO-19). `guided` exige `question_policy=allow` e
  `question_auto_answer=off`; o campo é preservado no registro/retomada.
  Ver [DEVICE_GATE.md](DEVICE_GATE.md) para build gate, device gate e
  missão guiada.
- `coordinator`: metadados simples da Fase 3 (`cycle_id`, `item_id`,
  `stage`, `step`, `author_agent`), preservados no registro para o
  coordenador gerar a próxima missão e aplicar o teto por ciclo.
- `paths`: caminhos que a missão pretende tocar. Alimenta o
  classificador de risco da D-015 (lista fechada): baixo risco (docs
  não-governança, testes fora de `.opencode/`) = `qa_required:
  one_reviewer`; alto risco (produto, schema, TRUST, `.github/`,
  `.opencode/`, governança, caminho fora da lista) =
  `author_ne_reviewer_full`. Ausente = alto risco (falha fechado).
  `risk`/`qa_required` ficam no registro da missão, na avaliação, no
  `--list` e no dry-run.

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

### Custo pago real e franquia Go (`cost = 0` em `included`)

O custo registrado em `evaluation.cost` continua sendo o valor real
informado pela sessão (`GET /api/session/{id}`); não é derivado de
tabela de preço. Para `cost_category = "included"` (franquia Go, ex.:
`opencode-go/deepseek-v4.1-flash`), o preço nominal do catálogo
(`$0,15/$0,60` por 1M) **não é cobrado por sessão** e o campo `cost`
vem `0`. Portanto:

- `max_paid_cost_per_day` é um teto de custo cobrado de fato; para
  `included` ele permanece em zero e não representa gasto em USD;
- o limite operacional efetivo da franquia é **`max_tokens_per_day` +
  `token_reservation_per_mission` + `allow_paid` + D-014**
  (`paid_criterion`/`paid_justification` por missão);
- `evaluation.cost` e `cost_category` permanecem intactos (sem campo
  novo nem USD fictício por catálogo), e a deduplicação por
  `(mission_id, attempt)` evita contar a mesma avaliação em retries.

Missão já registrada no estado nunca é reenviada; `UNKNOWN` reconcilia
com `--status MISSION_ID` (somente leitura). Ctrl+C durante o polling
registra `UNKNOWN` interrompido pelo operador, sem traceback e sem
reenvio — a sessão pode seguir rodando no servidor; reconciliar com
`--status` antes de qualquer decisão. A evidência final é relida de
forma limitada até idle e tokens/custo assentarem. O kernel da worktree vai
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
python3 .opencode/scripts/coord_dispatcher.py \
  --endpoint http://127.0.0.1:<porta> --auth-env COORD_PILOT_AUTH \
  --resume-limited MISSION_ID [--max-attempts 3] [--resume-reason "..."]
```

Merge, schema, TRUST e release continuam só com autorização explícita
do mantenedor; o despachante não mergeia nada.

## Rotação ponderada do pool gratuito (AUTO-9)

Dentro do melhor tier de contexto, a seleção do pool gratuito não usa
mais só "menor uso": pondera sucesso/falha recentes por **modelo base
sem variante** e por **`task_type`**. As últimas 10 avaliações do
modelo naquele tipo de tarefa entram com peso decrescente (mais recente
pesa mais): sucesso soma, falha/blocked/unknown subtrai, e falha com
**zero tokens** (incluindo limite histórico de resposta vazia em
`model_limits`) recebe penalidade forte e perde prioridade além do
cooldown. `model_ref` explícito e `default_model_ref` continuam tendo
precedência; pago da franquia Go continua exigindo D-014.

Para não deixar modelo novo sem teste, a cada 5 avaliações do
`task_type` (exploração determinística) a escolha passa a ser o modelo
limpo (sem falha zero-token) menos usado, colocando modelos com falha
zero-token por último. Fora dessa rodada, o desempate por uso só atua
entre scores iguais. O registro do modelo escolhido inclui `rotation`
(`weighted`/`exploration`), `rotation_score` e `zero_token_failures`.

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
`BLOCKED_LIMIT` sem `closure`, elegível para novo despacho em outro
modelo (tentativa registrada, sem reenvio cego). `BLOCKED_LIMIT` com
`closure` (falha zero-token repetida na retomada AUTO-7) não é
reeleito pelo despacho automático: só volta por decisão explícita
(`--resume-limited`/painel). Dry-run e despacho usam o mesmo caminho
de seleção, com releitura limitada do catálogo quando o pool vem vazio
(instância aquecendo após restart).

## Troca no meio da tarefa (P1.5)

Limite durante a execução não mata a missão: o despachante marca o
cooldown, grava **checkpoint** no estado (missão, tentativa, sessão,
modelo, evidência do limite, evidências finais, texto parcial e o que
está confirmado — prompt aceito, resultado não observado, arquivos
alterados no `git status` da worktree) e **reconcilia por leitura**
antes de qualquer novo envio: modelo/location observados, permissões
pendentes, mensagens legíveis e nenhuma escrita ambígua (ferramenta de
escrita em andamento ou sem estado observado em perfil com escrita).

- Reconciliação segura: retoma automaticamente em outro modelo do
  pool — ou pago da franquia com critério D-014 se o pool esgotar —
  com prompt de continuação (kernel + checkpoint) que manda verificar
  o estado real da worktree e **não repetir o já feito**. A troca
  automática dentro do pool/franquia pelo critério está aprovada pelo
  plano/D-014; cada tentativa, incluindo a interrompida, entra na
  avaliação integrada.
- Escrita ambígua ou divergência na reconciliação: missão vira
  `UNKNOWN`, bloqueia com motivo e nada é reenviado — decisão do
  mantenedor, sem duplicar escrita.
- Resultado que aparece na reconciliação conclui a missão sem retomar.
- Teto de tentativas por missão: `--max-attempts` (default 3, máximo
  seguro 5). Atingido o teto, pausa avisando com checkpoint
  preservado; pool esgotado sem pago elegível também pausa sem enviar.

## Detector de repetição e falta de progresso (AUTO-8)

Durante o polling, `_no_progress_evidence` observa somente **texto
visível** (partes `text` de mensagens assistant), **tool-call/
tool-result** (assinatura de status, entrada, saída e erro) e mudanças
de arquivo via `git status --porcelain` da worktree
(`_worktree_status`). Partes de `reasoning` são ignoradas, assim como
blocos/linhas de código legítimo na análise de repetição.

Dispara quando:

- há repetição normalizada do mesmo segmento/linha/frase, de n-grama
  consecutivo ou de padrão periódico no texto visível em quantidade
  `>= repeat_threshold` (default **3**); ou
- passam `no_progress_stall_seconds` (default **300** segundos) sem
  texto novo, tool-call/tool-result novo ou mudança de arquivo na
  worktree desde o último progresso real.

Esses dois limites vêm de `auto.json` (`no_progress_stall_seconds` >
0 e `repeat_threshold` inteiro >= 2; também aceitos por
`--no-progress-stall-seconds`/`--repeat-threshold` no CLI), com
default seguro quando omitidos. Ao disparar, o despachante:

1. chama `POST /api/session/{id}/interrupt` e registra o resultado em
   `no_progress`/`checkpoint.no_progress`;
2. marca cooldown do **modelo base** (`_base_ref`) em `model_limits`;
3. grava checkpoint (`interruption_kind = "no_progress"`) com a
   evidência e reconciliação somente leitura; escrito ambíguo continua
   virando `UNKNOWN` sem reenvio;
4. retoma em outro modelo pelo prompt de continuação/checkpoint (o
   mesmo caminho do P1.5/AUTO-7), sem duplicar escrita.

Texto longo legítimo, código em bloco e reasoning repetido não
disparam repetição; reasoning também não conta como progresso para o
stall.

## Retomada de `MODEL_LIMITED`/`BLOCKED_LIMIT` (AUTO-7)

Missão pausada em `MODEL_LIMITED` ou `BLOCKED_LIMIT` pode ser retomada
por decisão explícita do mantenedor via `--resume-limited MISSION_ID`
ou pelo botão **Retomar** do painel (`/resume-mission`), sem gerar
missão nova `-R1` na fila:

1. **Reconciliação somente leitura** (`--status`/GET de sessão,
   permissões e mensagens): resultado integral observado (estabilizado
   por leitura até texto/message_id assentarem) fecha `COMPLETED`
   gravando `result_file` e `result_sha256`, sem nenhum POST; escrita
   ambígua ou divergência (ferramenta em andamento/desconhecida,
   permissão pendente, mensagens ilegíveis) escala para `UNKNOWN` para
   decisão humana, também sem reenvio.
2. **Checkpoint reaproveitado**: a nova tentativa usa o prompt de
   continuação com o último `checkpoint` (kernel + checkpoint, sem
   repetir o já feito) e registra `resumed_from_checkpoint`.
3. **Teto renovado explicitamente**: sob `_state_lock`, revalida
   `PAUSED`, orçamento diário do `auto.json`, WIP 1 e trava por paths,
   exclui o modelo base limitado (`_base_ref`) preservando cooldowns e a
   rotação ponderada AUTO-9, e grava o claim `DISPATCHING` antes de
   qualquer POST. O `attempt` é incrementado com
   `attempt_reset_reason`, `authorized_by` (`painel`/`CLI`),
   `reconciled_before_resume: true`, `resume_history` e registro em
   `approvals.jsonl` (o painel também audita o pedido em segundo
   plano). `model_ref` explícito, `paid_criterion`/`paid_justification`
   e D-014 continuam valendo.
4. **Zero-token repetido não esgota o tier em silêncio**: se a
   retomada esgota o teto renovado com respostas vazias/zero tokens,
   ou se o pool elegível já acabou em cooldown, a missão fecha
   `BLOCKED_LIMIT` com `closure` (`action: blocked_limit`) e
   `block_reason` legível com modelo(s), evidência de 0 tokens,
   cooldown e instrução “retomar pelo painel”. O closure também impede
   o despacho automático de reeleger a missão e é preservado pela
   guarda de estado terminal contra snapshot atrasado de polling; nova
   retomada explícita limpa o closure.

O painel é single-thread e o despacho pode durar minutos, então
`/resume-mission` valida o estado resumível e lança o CLI em segundo
plano, com confirmação (`askConfirm`) e aviso (`showToast`) na
interface.

## Falhas de campo de 26/12/2026 — correções

Três falhas observadas na operação real do Fedora, corrigidas:

1. **Modelo que devolve vazio** (`iceman-contributor-free`: prompt
   aceito, sessão `idle` 25 ms após `busy`, zero tokens, nenhum
   resultado — a missão só fechou com Ctrl+C). O polling agora lê a
   evidência da sessão a cada volta; `idle` após `busy` com zero
   tokens, passada a graça `--empty-grace-seconds` (default 15s),
   declara resposta vazia: o modelo entra em quarentena/cooldown como
   limitado, grava checkpoint, reconcilia por leitura e retoma em
   outro modelo do pool (mesmo caminho da troca no meio da tarefa).
   Sessão sem `idle` ou com qualquer token nunca é declarada vazia.
2. **UNKNOWN segurando o WIP** (missões interrompidas consumiram os
   agentes B e C). `--close-unknown MISSION_ID [--close-reason "..."]`
   encerra oficialmente após reconciliação somente leitura: se o
   resultado aparecer, fecha `COMPLETED`; senão fecha
   `CLOSED_UNKNOWN` com evidência e motivo registrados no estado e na
   avaliação (anotada, sem duplicar contagem), liberando o WIP do
   agente. Nenhum POST, nenhum reenvio; missão encerrada nunca volta a
   ser despachável. Também aceita `RESULT_NOT_OBSERVED`/`RUNNING`/
   `DISPATCHING` reconciliados; estado terminal é recusado.
3. **Timeout de polling** (`--timeout-seconds`, default 1800s por
   tentativa): ao estourar sem resultado, a missão fecha `UNKNOWN`
   honesto — não falha presumida — com a evidência de progresso
   registrada (`polling` no estado: voltas, tokens, último progresso),
   distinguindo sessão trabalhando (progresso observado) de sessão
   travada/vazia sem progresso. O motivo indica `--status` para
   reconciliar e `--close-unknown` para encerrar se confirmado.

Correção de campo de 29/12/2026 (diagnóstico do BL-093): com teto de
custo pago zero, a escalação por avaliação não pausa a fila — teto
zero significa "só gratuito", e a seleção volta ao pool gratuito.
Cooldown e rotação por menor uso valem pelo modelo base, sem variante:
variante do mesmo modelo não é modelo diferente para trocar.
