# Métricas do P1 — despachante, pool e avaliação integrada

Fechamento do P1 (missão P1.7), preparado e concluído em
26/12/2026 com a medição real no Fedora de Guilherme. Este arquivo
registra **fato medido**, incluindo as falhas da própria medição.
Nenhum número de missão não rodada entra aqui como resultado.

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

## Medição real P1.7 (26/12/2026, Fedora)

Três missões somente leitura despachadas pelo despachante, na ordem:

| Missão | Modelo | Tokens entrada/saída/reasoning | Custo | Resultado honesto |
|---|---|---|---|---|
| `MISS-P17-MEDICAO-001` (docs) | `opencode-go/beam-contributor#low` | 5.905 / 151 / 128 | 0 | `COMPLETED` formal, mas **sem executar a leitura**: a ferramenta `read` retornou *Permission denied* para `docs/operations/DISPATCHER.md`. Sucesso formal ≠ sucesso de fato — conta como falha de permissão e retrabalho, não como sucesso limpo |
| `MISS-P17-MEDICAO-002` (revisão de código) | seleção automática | não capturados | — | **Interrompida pelo operador** (Ctrl+C de Guilherme durante o polling do despachante, que estourou `KeyboardInterrupt` com traceback). Estado da missão/sessão ficou desconhecido; sem resultado observado e sem registro de avaliação |
| `MISS-P17-MEDICAO-003` (docs, modelo forçado) | `opencode/hy4-flash-free` | **0 / 0 / 0 não capturados** | 0 observado | `COMPLETED` com resultado de leitura devolvido, mas a evidência final foi capturada antes de idle/tokens assentarem — tokens reais desconhecidos, não zero |

Causas e correções (mesma data):

1. **Permissão de leitura (001):** o recurso de `read` para arquivo
   interno é o caminho **relativo** à location da sessão
   (`docs/operations/DISPATCHER.md`); o perfil `read_only` só liberava
   a raiz absoluta da worktree e `raiz/*`, que não casam com o recurso
   relativo. Correção: liberar `read`/`glob`/`grep` internos (`*`),
   com negações posteriores para caminho absoluto externo, fuga com
   `..`, `.env` e `external_directory`; escrita continua negada.
2. **Interrupção (002):** Ctrl+C no polling não tinha tratamento.
   Correção: registra `UNKNOWN` interrompido pelo operador, avaliação
   `unknown`, instrução de reconciliar com `--status`, sem traceback
   e sem reenvio.
3. **Tokens (003):** a mensagem de resultado apareceu antes de a
   sessão gravar idle e tokens/custo. Correção: releitura final
   limitada da sessão até idle e tokens assentarem, sem inventar
   número se não assentarem.

### Nota do agregador sobre os registros reais

Saída de `coord_evaluation_report.py` no Fedora após as três
missões (3 tentativas registradas; a 002 interrompida não gerou
registro, e a 001 entra como sucesso formal apesar da falha de
permissão — a nota descritiva não corrige a semântica do resultado,
por isso a tabela acima é a leitura honesta):

| Modelo | Tarefa | Missões | Tentativas | Sucesso | Falha | Blocked | Unknown | Taxa de sucesso | Retrabalho | Tokens médios/tentativa | Custo total | Limites | Pago c/ critério |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `opencode-go/beam-contributor#high` | docs | 1 | 1 | 1 | 0 | 0 | 0 | 100% | 0 | 6.221 | 0,0000 | 0 | 0 |
| `opencode-go/beam-contributor#low` | docs | 1 | 1 | 1 | 0 | 0 | 0 | 100% | 0 | 6.184 | 0,0000 | 0 | 0 |
| `opencode/hy4-flash-free` | docs | 1 | 1 | 1 | 0 | 0 | 0 | 100% | 0 | 0 | 0,0000 | 0 | 0 |

Nenhum modelo com marcação de limite no estado. A linha do
`hy4-flash-free` com tokens médios 0 é ausência de captura, não
consumo zero.

## Falhas de campo na operação de produto (26/12/2026, Fedora)

Depois do fechamento do P1, o primeiro ciclo de produto pelo
despachante (retomada do PR #114: diagnóstico, implementação com
escrita declarada, revisão autor≠revisor, PR #136) expôs três falhas
reais novas — nenhuma simulada:

| Falha | Evidência | Correção |
|---|---|---|
| Modelo devolve vazio | `opencode-go/iceman-contributor-free`: prompt aceito, sessão `idle` 25 ms após `busy`, zero tokens, nenhum resultado; a missão só fechou com Ctrl+C do operador | Detecção no polling (`idle` + zero tokens após graça `--empty-grace-seconds`), quarentena/cooldown do modelo e retomada reconciliada em outro modelo |
| UNKNOWN segura o WIP | `MISS-P17-MEDICAO-002` em RUNNING interrompido bloqueou o agente B; `MISS-PRODUTO-114-IMPLEMENTACAO-001` em UNKNOWN bloqueou o agente C | `--close-unknown`: encerramento oficial após reconciliação somente leitura, liberando o WIP, sem reenvio |
| Timeout sem saída honesta | Missão travada e trabalhando indistinguíveis sem `--status` manual; resultado não observado segurava o WIP sem encerramento | `--timeout-seconds` (default 1800s) fechando em UNKNOWN com evidência de progresso registrada |

As três correções foram mergeadas no PR #137 (`a4e32cd`) e
provadas em campo no mesmo dia: `--close-unknown` encerrou
`MISS-P17-MEDICAO-002` e `MISS-PRODUTO-114-IMPLEMENTACAO-001` com
reconciliação somente leitura (zero POST), liberando os agentes B e
C. Detecção de vazio e timeout de polling têm testes; um novo caso
real de cada um ainda não ocorreu depois do merge.

## Três ciclos de produto pelo despachante (26/12/2026, Fedora)

Repetição do ciclo diagnóstico → implementação com escrita declarada
→ revisão autor≠revisor → PR → CI → merge autorizado, em três
retomadas de PRs estacionados. Tokens são de **entrada** por missão,
custo 0 em todas:

| Ciclo | Diagnóstico | Implementação | Revisão | Correção | CI `build-apk` | Merge |
|---|---:|---:|---:|---:|---|---|
| #114 → PR #136 (comandos globais de voz) | 69.364 (`beam-contributor#xhigh`, exploração excessiva além dos arquivos declarados) | 27.939 | 25.484 | — | ~21 min, verde | `de22d27` |
| #107 → PR #138 (rótulos em landscape) | 8.197 | 14.069 | 13.415 | — | ~19 min, verde | `8282b8e` |
| #97 → PR #139 (Biblioteca → conversa) | 11.441 | 14.468 | 21.576 | 13.219 | ~28 min, verde | `a152f41` |

Leituras honestas desses números:

- **Escopo fechado barateia o diagnóstico.** Depois dos 69.364 do
  #114, os diagnósticos seguintes limitaram paths e leitura por
  faixa de arquivo grande e caíram para 8.197 e 11.441 tokens de
  entrada — mesma tarefa, fração do custo.
- **A revisão pegou defeito real.** No ciclo #97, a revisão
  independente encontrou a ausência do import do ícone Chat
  (divergência de contagem +33/−1 contra +34/−1 esperado), que
  impediria a compilação; a correção pontual fechou o delta exato
  antes do PR. Autor≠revisor não é cerimônia: pagou-se aqui.
- **Tempo fila→ação útil não foi medido** de forma sistemática
  (horários de enfileiramento não registrados); os tempos de CI
  acima são os únicos tempos de parede registrados por ciclo. Não
  derivar média de ciclo a partir deles.

### Nota por modelo/tipo de tarefa (registros reais até aqui)

- `opencode-go/beam-contributor#medium`: modelo das missões de
  produto com escopo fechado; entrada na faixa de **8–22 mil
  tokens** por missão (diagnóstico, implementação, revisão e
  correção dos ciclos #107 e #97, mais implementação/revisão do
  #114 um pouco acima, 25–28 mil). Nenhuma falha de resultado
  atribuível ao modelo nesses registros; o defeito do #97 foi de
  aplicação do delta e foi capturado pela revisão.
- `opencode-go/beam-contributor#xhigh`: um diagnóstico, 69.364 de
  entrada por exploração excessiva — variante maior não rendeu
  proporcionalmente; escopo fechado com `#medium` saiu mais barato.
- `opencode-go/iceman-contributor-free`: **devolveu vazio uma vez**
  (zero tokens, idle imediato, sem resultado) em missão de
  implementação; é o caso que motivou a quarentena do PR #137.
- `opencode/hy4-flash-free` e variantes `#low`/`#high` do
  beam-contributor: registros só das missões de medição/docs acima,
  pontos insuficientes para nota comparativa.

**Não observado em campo, sem simular:** limite real de modelo
(entre missões e no meio da tarefa) e queda para pago da franquia
com critério (D-014) seguem provados só por testes/simulação.
Nenhum custo pago foi incorrido; todos os ciclos rodaram em modelos
gratuitos do pool.

## Conclusão do P1

**O que acelerou, medido:** retomada de agente de ~27–36 mil tokens
para ~3,7 mil (kernel) — confirmado nas missões reais com entrada de
~5,5–6,3 mil tokens por missão; CI sem duplicata (2× → 1× por SHA);
pool vivo de 61 entradas gratuitas substituindo o modelo único que
travou o piloto de novembro; despacho sem colar prompt entre sessões
(fila → sessão certa, kernel entregue, avaliação gravada), provado em
missões reais de custo 0. Coordenador único e QA por risco (D-015)
removem o salto extra de coordenação.

**O que a medição expôs:** a automação ainda falhava no básico de
operação — permissão de leitura que negava o trabalho, Ctrl+C sem
tratamento e evidência capturada cedo demais; depois, na operação
de produto, modelo que devolve vazio, UNKNOWN segurando o WIP e
polling sem timeout. As correções fecharam esses buracos com testes
e prova de campo parcial (`--close-unknown` usado de verdade;
detecção de vazio e timeout aguardando novo caso real). Também fica
o aprendizado de que `COMPLETED` formal pode esconder falha de fato:
a avaliação integrada precisa de revisão de retrabalho na leitura
dos resultados, não só do estado — e a revisão autor≠revisor
provou valor pegando defeito real no ciclo #97.

**Não observado, sem simular resultado:** limite real de modelo
(entre missões e no meio da tarefa) e queda para pago da franquia
com critério seguem provados só por testes/simulação. Nenhum custo
pago foi incorrido nas missões reais até aqui; onde o pago se
justifica continua decisão a tomar com dado futuro da avaliação
integrada, pelo critério da D-014.

**O que fica para depois:** P2 (consolidação authorization/ledger) só
se a operação real pedir. ~~Serviço contínuo/daemon não se justifica
com o volume atual — gatilho manual basta.~~ **Superado pela D-016
(26/12/2026):** o critério para operação contínua passa a ser o papel
do mantenedor (visão do aprovador — ele só autoriza merges e decisões
importantes), não o volume; a Fase 1 é o serviço sombra em dry-run
contínuo ([SHADOW_SERVICE.md](SHADOW_SERVICE.md)). Com o P1 fechado, o
foco volta ao produto, usando o despachante nas missões reais e
deixando a nota dos modelos acumular no uso.

## Roteiro das missões de medição (Fedora)

Registro do roteiro executado em 26/12/2026 (resultado na seção
anterior). Três missões somente leitura/baixo risco, tipos variados;
a terceira força um modelo diferente do pool (`model_ref`) para
comparar com as duas primeiras, que usam a seleção automática.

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
dado da medição.
