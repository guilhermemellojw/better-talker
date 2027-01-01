# Fechamento operacional da automação — roteiro seguro

**Status:** roteiro operacional; nada aqui roda sozinho nem autoriza
mudança de estado/serviço por si só. Itens de fila relacionados:
`AUTO-13`…`AUTO-16` em `docs/operations/BACKLOG.md`.

**Base:** `origin/main` = `687ede4f` (pós-#229 e PRs A/B/C do painel),
31/12/2026. #227 (PR D, fatia documental) e #230 (Mentor FAB) seguem
abertos no agente build; o painel é território dele até esses PRs
mergearem. O P0 da auditoria do painel já foi resolvido no PR A
(`f43ce911`): `_pr_state`/`_pending_escalations` fail-closed e
`building_api` duplicado removido.

## Regras e invariantes

- `auto.json` permanece com `coordinator_auto_answer` ausente/false
  (AUTO-12 global desligada), `watcher_* = false`, limites
  `80 / 5.000.000 / 0,5` e `workers = 3`. O coordenador e o
  despachante usam **`question_policy=forbid` por padrão**: o agente
  não recebe `allow` para a ferramenta `question` e tentativa de
  pergunta vira `BLOCKED` sem reenvio. `allow`/AUTO-12 só por opt-in
  explícito por missão, fora do fechamento.
- Sem `PAUSED`/`DEV-WINDOW` em repouso; worker-1..3 limpas; branches
  `reconcile/*` preservadas; `proposals-arquivo/`, `approvals.jsonl` e
  `mentor/intents/` preservados; painel só em `127.0.0.1`.
- Nada de `rm -rf` em worktree (só `git worktree remove`), nada de
  remover worktree/backup sem autorização explícita, nada de ligar
  `--auto-enqueue`/`auto_enqueue` (D-016: enfileirar é aprovação
  humana; silêncio nunca é aprovação).
- Parte B mexe em serviços/estado e exige janela própria; Parte C
  exige uma missão real na fila e autorização de Guilherme.

## Parte A — higiene segura e reversível (pode rodar com aval)

1. **Fotografar invariantes (somente leitura):**

   ```bash
   cd ~/Documentos/better-talker/repo
   python3 .opencode/scripts/coord_ops.py status
   sha256sum ~/.local/state/better-talker/dispatcher/auto.json \
             ~/.local/state/better-talker/dispatcher/state.json
   test ! -e ~/.local/state/better-talker/PAUSED && \
   test ! -e ~/.local/state/better-talker/dispatcher/PAUSED && \
   test ! -e ~/.local/state/better-talker/DEV-WINDOW && echo "sem PAUSED/DEV-WINDOW"
   systemctl --user is-active bt-painel better-talker-coordenador \
     better-talker-dispatcher-auto better-talker-pr-publisher \
     better-talker-dispatcher-shadow
   ```

   Conferir em `status`: `budget` (limites e `coordinator_auto_answer:
   false`), `dev_window.active: false`, `active_missions.count: 0`,
   `dirty_worktrees: []` e blocos de escalações/fila/propostas.
   Anotar os hashes do dia — snapshot, não valor eterno.

2. **Arquivar artefatos de prova concluídos (reversível; move para
   `*-arquivo/`, nunca apaga):**

   ```bash
   python3 .opencode/scripts/coord_ops.py archive            # dry-run
   # revisar a lista de candidates; depois, com aval:
   python3 .opencode/scripts/coord_ops.py archive --apply \
     --authorized-by guilherme
   ```

   O dry-run de 31/12/2026 listou 4 arquivos de fila de provas
   `COMPLETED` (`001..004.json`), as 3 propostas de prova em
   `proposals/` e escalações antigas elegíveis; nenhuma missão
   ativa/`UNKNOWN`. Conferir a lista do dia antes do `--apply`.
   `approvals.jsonl`, `mentor/`, `results/` e `proposals-arquivo/` não
   são movidos.

3. **Gerar checkpoint novo (não faz commit/push):**

   ```bash
   bash scripts/checkpoint_automation.sh --project better-talker
   ```

   Guardar o caminho e o `sha256sum` impressos.

4. Repetir o passo 1 e registrar os hashes novos; a Parte A termina
   aqui. Opcional: confirmar que a Mesa de Decisões segue sem decisão
   pendente fantasma (só aviso `info`, quando houver).

## Parte B — janela de manutenção (somente com autorização explícita)

Decisões ainda pendentes de Guilherme (auditoria
`docs/reports/2026-12-31-cleanup-audit.md`, itens (c), §3.1 e
Apêndice A). Executar com `dispatcher-auto` parado/pausado, por agente
de ops ou humano — **nunca** como missão de worker autônomo — e com
backup antes.

1. **Worktrees candidatos (27 limpos, já contidos em `origin/main`):**
   reler a lista §3.1 do relatório. Para cada caminho, reconfirmar
   `git -C <path> status --porcelain` vazio, HEAD contido em
   `origin/main` e nenhum artefato ignorado relevante; remover só com
   `git worktree remove <path>` (nunca `rm -rf`). Branches são
   preservadas. worker-1..3, worktrees sujas e `reconcile/*` ficam
   fora.
2. **Backups:** decidir o destino de `backups/btwork/` (~1,4 GB) e
   `backups/automation-checkpoint-*` (33 arquivos, ~9 MB): manter,
   empacotar fora do repo ou remover após cópia verificada.
3. **Cópia órfã:** confirmar que nenhuma unit instalada referencia
   `~/.local/share/better-talker/coord_panel.py` antes de removê-la.
4. **Migração de estado** para `projects/better-talker/`: seguir o
   Apêndice A do relatório (congelar + manifesto SHA-256, criar
   `platform/` e `projects/better-talker/`, atualizar registry e
   units, mover com serviços parados, revisar defaults legados,
   validar e rollback). Só depois de autorização e backup; não é
   pré-requisito para operar um projeto nem para a primeira missão
   real.

## Parte C — prova de fechamento (com Guilherme)

Pré-condição: #230/#227 mergeados; AUTO-13…AUTO-15 destravados quando
o painel for liberado; `coordinator_auto_answer` continua ausente/false
em `auto.json`.

1. **Destravar o primeiro item real:** no PR próprio de backlog, mudar
   a linha `Estado/próxima ação` de AUTO-13 de `bloqueado` para
   `pronto` (ou usar outro item real do produto). Sem
   `--auto-enqueue`; a proposta não enfileira sozinha.
2. **Kill switch, com uma missão real na fila:**
   - Camada 1: `touch ~/.local/state/better-talker/dispatcher/PAUSED`;
     conferir no journal `paused: true` e nada despachado; `rm` do
     arquivo e ver o despacho seguinte.
   - Camada 2: `systemctl --user stop better-talker-dispatcher-auto.service`
     sem missão em andamento; se houver missão em voo, reconciliar com
     `python3 .opencode/scripts/coord_dispatcher.py --status <MISSION_ID>`
     antes de qualquer decisão — nada é reenviado ao religar. Registrar
     as linhas do journal.
3. **Missão real com `question_policy=forbid` (default):** gerar a
   proposta sem enfileirar — sem flag extra, o default já é `forbid`:

   ```bash
   cd ~/Documentos/better-talker/repo
   python3 .opencode/scripts/coord_coordinator.py \
     --backlog docs/operations/BACKLOG.md \
     --item AUTO-13 --worktree "$PWD" --seat-worktrees
   ```

   Conferir no JSON da proposta (em `proposals/`) e no JSON da fila
   após aprovar: `"question_policy": "forbid"`,
   `"question_auto_answer": "off"`. Aprovar/enfileirar pela Mesa de
   Decisões ou com `--approve-proposal <arquivo>` (ver
   `PHASE3_COORDINATOR.md`). Permitir pergunta numa missão específica
   é opt-in explícito (`--question-policy allow`, ou
   `--question-auto-answer bounded`), fora do fechamento.
4. **Confirmar execução sem pergunta:** conferir no registro da missão
   (`state.json`) e no journal que não houve `question_denied` nem
   pergunta pendente; se houver `question_denied`, a missão fecha
   `BLOCKED` sem reenvio — reconciliar, nunca reenviar cego.
5. **Fechar:** gerar checkpoint final, repetir a conferência de
   invariantes da Parte A, registrar journal + hashes + decisão no
   relatório/PR de AUTO-16 e aprovar o merge (humano, autor≠revisor,
   CI verde). AUTO-13…AUTO-15 fecham pelos PRs normais.

## Fora deste roteiro

- AUTO-6/P57 (supervisor conversacional) segue adiado por decisão de
  Guilherme após o retorno ao app.
- AUTO-12 segue concluída e desligada; não é pré-requisito do
  fechamento — só existe por opt-in explícito `allow` + `bounded` por
  missão.
- Acesso remoto com token e validação física do BL-021 são frentes
  separadas; o painel permanece em `127.0.0.1`.
- PWA/endpoints foram auditados no PR D (#227): todos têm referência
  no código/testes; nada é removido sem prova de consumidor zero.
