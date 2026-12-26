# Métricas do P1 — despachante, pool e avaliação integrada

Fechamento do P1 (missão P1.7), preparado em 26/12/2026. Este arquivo
registra o que já é **fato medido**, o que **falta medir** nas missões
reais do Fedora e o roteiro para completar a medição. Nenhum número de
missão não rodada entra aqui como resultado.

Baseline e fechamento do P0: `docs/operations/P0_METRICS.md`.

## Antes/depois — o que já é fato

| Métrica | Antes (baseline P0 / pré-P1) | Depois (medido) | Evidência |
|---|---|---|---|
| Tokens de recuperação — supervisor S | ~27 mil | ~3,7 mil (kernel) + sob demanda (−86%) | M5, `P0_METRICS.md` |
| Tokens de recuperação — agentes A–E | ~36 mil | ~3,7 mil (kernel) + sob demanda (−90%) | M5, `P0_METRICS.md` |
| Chamadas de recuperação — S | ~55 | 1 (`--kernel`) + páginas seletivas (−98% sem mudança) | M5, `P0_METRICS.md` |
| Runs de CI por SHA — `coord-python` | 2× | 1× (−50%) | PRs #120, #124, #125 e seguintes |
| Pool de modelos gratuitos | modelo único autorizado, ausente na instância isolada (bloqueio de novembro) | pool vivo de **61 entradas** lido do catálogo real, com excluídos e motivos | P1.1, PR #127, execução no Fedora em 26/12/2026 |
| Sessão real via API | nenhuma criada no piloto | criada, missão somente leitura executada e resultado devolvido | P1.2, PR #128 (ver abaixo) |
| Despacho de missão | Guilherme colando prompt entre sessões | fila local → sessão certa, worktree certa, kernel entregue, avaliação gravada, sem colar prompt | P1.3, PR #130 (ver abaixo) |
| Troca em limite entre missões | manual | detecção, cooldown, rotação e queda para pago da franquia com critério | P1.4, PR #131 — provado por testes; limite real ainda não observado |
| Troca no meio da tarefa | manual | checkpoint, reconciliação e retomada em outro modelo | P1.5, PR #132 — provado por testes com limite simulado; limite real ainda não observado |
| Coordenação | dois coordenadores, salto extra por missão | despachante coordenador único, S só observando; QA por risco com lista fechada | P1.6, PR #133 (D-015) |

## Missões reais já medidas (26/12/2026, Fedora)

| Missão | Modelo observado | Tokens entrada | Tokens saída | Reasoning | Custo | Resultado |
|---|---|---|---|---|---|---|
| Prova de operação P1.2 (somente leitura, kernel) | `opencode/hy4-flash-free` | 6.303 | 127 | 0 | 0 | COMPLETED, 10 gates devolvidos |
| `MISS-P13-PRIMEIRA-001` (docs, somente leitura) | `opencode-go/beam-contributor#high` | 5.478 | 533 | 210 | 0 | COMPLETED, avaliação gravada |

Leitura honesta desses dois pontos: a entrada de ~5,5–6,3 mil tokens
por missão confirma a retomada barata do kernel na prática (contra
27–36 mil de releitura integral no baseline). Dois pontos não fazem
nota de modelo — a nota vem do agregador sobre os registros de
avaliação, depois das missões de medição abaixo.

## O que falta medir (explicitamente pendente)

- [ ] 2–3 missões reais de medição despachadas pelo despachante
      (roteiro abaixo), com tipos de tarefa variados e pelo menos um
      modelo diferente do pool forçado para comparação.
- [ ] Nota por modelo/tipo de tarefa gerada pelo agregador
      (`coord_evaluation_report.py`) sobre os registros reais e colada
      neste arquivo.
- [ ] Tempo da fila até primeira ação útil e saltos até autorização,
      nas missões de medição (anotar no relato de cada uma).
- [ ] Troca em limite **real** (entre missões e no meio da tarefa):
      hoje provada só por testes/simulação. Se nenhum limite real
      acontecer nas missões de medição, registrar como não observado —
      não simular resultado.
- [ ] Queda para pago da franquia com critério: idem, só conta se
      acontecer de verdade, com custo registrado.
- [ ] Conclusão explícita: o que acelerou, o que não acelerou, onde o
      pago se justificou e o que fica para o P2 (consolidação
      authorization/ledger) ou para a volta ao produto; decisão sobre
      serviço contínuo só com esse número na mão.

## Roteiro das missões de medição (Fedora)

Três missões somente leitura/baixo risco, tipos variados. A terceira
força um modelo diferente do pool (`model_ref`) para comparar com as
duas primeiras, que usam a seleção automática. Ajustar o `model_ref`
da terceira para um gratuito vigente do snapshot do pool, diferente
dos que as duas primeiras usarem.

```bash
cd ~/Documentos/better-talker/repo
git fetch && git checkout feat/medicao-p17   # ou main, após merge
mkdir -p ~/.local/state/better-talker/queue
cat > ~/.local/state/better-talker/queue/101.json <<'JSON'
{
  "mission_id": "MISS-P17-MEDICAO-001",
  "agent": "A",
  "worktree": "/home/guilherme/Documentos/better-talker/repo",
  "scope": "somente leitura; nenhum arquivo editado",
  "instructions": "Leia docs/operations/DISPATCHER.md e resuma o fluxo de despacho em lista curta.",
  "task_type": "docs",
  "paths": ["docs/operations/DISPATCHER.md"],
  "authorization_reference": "P1.7-medicao-2026-12-26"
}
JSON
cat > ~/.local/state/better-talker/queue/102.json <<'JSON'
{
  "mission_id": "MISS-P17-MEDICAO-002",
  "agent": "B",
  "worktree": "/home/guilherme/Documentos/better-talker/repo",
  "scope": "somente leitura; nenhum arquivo editado",
  "instructions": "Leia .opencode/scripts/coord_model_pool.py e liste os critérios de entrada no pool gratuito.",
  "task_type": "revisao-codigo",
  "paths": [".opencode/scripts/coord_model_pool.py"],
  "authorization_reference": "P1.7-medicao-2026-12-26"
}
JSON
cat > ~/.local/state/better-talker/queue/103.json <<'JSON'
{
  "mission_id": "MISS-P17-MEDICAO-003",
  "agent": "C",
  "worktree": "/home/guilherme/Documentos/better-talker/repo",
  "scope": "somente leitura; nenhum arquivo editado",
  "instructions": "Leia docs/operations/DISPATCHER.md e resuma o fluxo de despacho em lista curta.",
  "task_type": "docs",
  "paths": ["docs/operations/DISPATCHER.md"],
  "model_ref": "opencode/hy4-flash-free",
  "authorization_reference": "P1.7-medicao-2026-12-26"
}
JSON
ss -tlnp | grep opencode   # confirma a porta atual
read -s -p "Senha da instância: " COORD_PILOT_AUTH; echo
export COORD_PILOT_AUTH
# uma missão por vez, anotando o horário de cada despacho:
python3 .opencode/scripts/coord_dispatcher.py \
  --endpoint http://127.0.0.1:42623 --auth-env COORD_PILOT_AUTH \
  --dispatch-next
python3 .opencode/scripts/coord_dispatcher.py \
  --endpoint http://127.0.0.1:42623 --auth-env COORD_PILOT_AUTH \
  --dispatch-next
python3 .opencode/scripts/coord_dispatcher.py \
  --endpoint http://127.0.0.1:42623 --auth-env COORD_PILOT_AUTH \
  --dispatch-next
unset COORD_PILOT_AUTH
# nota dos modelos a partir dos registros reais (somente leitura):
python3 .opencode/scripts/coord_evaluation_report.py
```

Trocar `42623` pela porta que o `ss` mostrar. Se alguma missão
bloquear ou der `UNKNOWN`, não repetir o despacho: reconciliar com
`--status <mission_id>` e registrar o ocorrido — bloqueio também é
dado da medição. Ao fim, colar a saída do agregador neste arquivo,
preencher os itens pendentes acima e escrever a conclusão.
