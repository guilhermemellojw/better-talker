# Fase 3 — coordenador que gera a próxima missão (D-016)

> Estado: **preparada em modo proposta aprovada**. Nada aqui liga
> autonomia nova sozinho: gerar proposta não enfileira; enfileirar
> exige aprovação do mantenedor ou `auto_enqueue` ligado por ele.
> Merge/schema/TRUST/release/decisão de produto continuam só com
> autorização expressa de Guilherme. Silêncio nunca é aprovação.

## Peça 1 — resultado em arquivo (fim do copia e cola)

Ao concluir uma missão, o despachante grava o texto integral da
resposta em:

```text
~/.local/state/better-talker/results/<mission_id>.md
```

Escrita atômica, arquivo `0600`, diretório `0700`, cabeçalho de
proveniência (agente, modelo, sessão, tentativa) e `result_file` +
`result_sha256` registrados no estado. Missão sem resultado
observado (UNKNOWN, bloqueada, limitada) **não** ganha arquivo de
sucesso. Se o disco falhar, a missão não cai: o texto continua no
estado, `result_file_error` registra a falha e o backfill refaz:

```bash
python3 .opencode/scripts/coord_dispatcher.py --export-results
```

O backfill grava o arquivo de toda missão `COMPLETED` com resultado
no estado — inclusive as concluídas antes da Fase 3 — sem rede e
sem POST.

## Peça 2 — coordenador pela receita fechada

`coord_coordinator.py` lê o arquivo de resultado da missão anterior
(fallback: texto no estado) e o item em
`docs/operations/BACKLOG.md`, e propõe a próxima missão da receita:

```text
diagnóstico -> implementação -> revisão -> correção -> revisão
```

- **Escopo fechado:** `paths` declarados (da missão anterior ou
  completos/existentes no backlog; dica parcial escala em vez de
  adivinhar), leitura por faixa, sem exploração, sem
  commit/push/PR/merge nas instruções.
- **Autor ≠ revisor:** revisão nunca vai para o autor da
  implementação/correção; correção volta ao autor original quando
  conhecido.
- **Permissões:** diagnóstico/revisão `read_only`;
  implementação/correção perfil `declared` começando com deny
  total e escrita só nos `paths` declarados.
- **Veredito na primeira linha:** a missão de revisão exige
  `RESULTADO <mission_id> — Veredito: ...` como primeira linha da
  resposta, nunca só no fim — corte de resposta não pode perder o
  essencial (lição do BL-098, 27/12/2026). O diagnóstico segue a
  mesma regra: `RESULTADO <mission_id> — Defeito confirmado` (ou
  `não confirmado`) na primeira linha. E o coordenador lê o arquivo
  de resultado inteiro ao procurar o veredito — cortar o texto antes
  do marcador `RESULTADO` descartava o veredito de diagnóstico
  válido e escalava como "ambíguo" (BL-101, 28/12/2026).
- **Teto por ciclo:** default 10 missões e 500 mil tokens por ciclo
  (`coordinator.json` ao lado do estado); estouro escala. O 10 é
  calibração do ciclo BL-098 (6 apertaram), a rever após mais
  ciclos — ver [CYCLE_LESSONS_BL098.md](CYCLE_LESSONS_BL098.md).
- **Escalação quando ambíguo:** diagnóstico sem "defeito
  confirmado/não confirmado", revisão sem veredito explícito, item
  bloqueado/aguardando-decisão, decisão de
  schema/TRUST/release/produto — tudo escala com motivo, sem gerar
  missão por interpretação.
- **UNKNOWN:** nunca reenviado nem fechado automaticamente; escala
  para reconciliação somente leitura (`--status`) e decisão do
  mantenedor sobre `--close-unknown`.
- **Revisão aprovada:** escala como `pronto_para_pr`. Abrir PR é a
  Fase 4; merge continua autorização expressa.
- **Perguntas (`question_policy`):** por padrão o coordenador gera
  missões com `question_policy=forbid` (o agente não usa a ferramenta
  `question`; tentativa vira `BLOCKED` sem reenvio). `--question-policy
  allow` é opt-in explícito por missão; `--question-auto-answer bounded`
  (AUTO-12) implica `allow` quando a política é omitida e é rejeitado
  com `forbid` explícito.
- **Missão guiada (`--guided`):** gera missão `interaction_mode=guided`
  para teste em aparelho real (A34), com `question_policy=allow`,
  `question_auto_answer=off`, leitura + build gate + device gate e
  perguntas ao vivo pelo painel; ver [DEVICE_GATE.md](DEVICE_GATE.md).

## Uso em modo proposta aprovada

```bash
# 1) Gerar a proposta a partir da missão concluída (não enfileira)
python3 .opencode/scripts/coord_coordinator.py \
  --backlog ~/Documentos/better-talker/repo/docs/operations/BACKLOG.md \
  --source-mission-id MISS-BL098-DIAGNOSTICO-001

# A proposta é gravada em
# ~/.local/state/better-talker/proposals/<mission_id>-<hash>.json

# 2) Guilherme aprova: enfileira respeitando PAUSED e o orçamento
#    diário da Fase 2 (auto.json); pausado/desligado/estourado bloqueia
python3 .opencode/scripts/coord_coordinator.py \
  --backlog ~/Documentos/better-talker/repo/docs/operations/BACKLOG.md \
  --approve-proposal ~/.local/state/better-talker/proposals/<arquivo>.json
```

Primeira missão de um item (sem missão anterior):

```bash
python3 .opencode/scripts/coord_coordinator.py \
  --backlog ~/Documentos/better-talker/repo/docs/operations/BACKLOG.md \
  --item BL-098
```

## Integração com a fila autônoma (Fase 2)

Com `"coordinator_proposals": true` no `auto.json`, ao concluir uma
missão o serviço gera e grava a proposta da próxima e registra
`coordinator: {action, item_id, stage, proposal_file}` no journal —
**sem enfileirar**. Kill switch (`PAUSED`) e orçamento diário da
Fase 2 seguem valendo como estão; falha ao propor não derruba o
despacho, fica registrada como `coordinator.action = "error"`.

`--auto-enqueue` (enfileirar a proposta sem aprovação caso a caso)
exige `coordinator.json` com `"auto_enqueue": true` ao lado do
estado. Ausente ou `false` = desligado. Ligar é aumento de
autonomia: decisão expressa de Guilherme, com kill switch testado
antes, como manda a D-016.

## Critério de aceite da fase

Um ciclo real diagnóstico→implementação→revisão em que Guilherme
só aprovou propostas (e o merge no fim), sem copiar resultado de
sessão nem montar missão à mão; medição registrada antes da
Fase 4.
