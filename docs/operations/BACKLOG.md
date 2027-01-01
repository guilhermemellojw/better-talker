# BACKLOG — fila viva executável do Better Talker

> **Fonte única da próxima tarefa.** Este arquivo diz **o que fazer em
> seguida, em que ordem e com qual definição de pronto**. O
> `AGENT_KERNEL.md` diz **como trabalhar** (gates, papéis, fluxo);
> `ROADMAP.md` é estratégia/histórico e `ACTIVE_TASKS.md` é snapshot
> histórico — nenhum dos dois é fonte de próxima tarefa.
> **Estado** (main, PR, HEAD, CI, merge) se confirma sempre no GitHub;
> este arquivo não substitui essa verificação e snapshot velho não
> autoriza nada.
>
> **Reconciliado em 26/12/2026** sobre a main `90ac94a` (merge do
> #141), após os ciclos #114→#136, #107→#138 e #97→#139 mergeados e os
> PRs antigos #114, #107 e #97 fechados; #140 (medição) e #141
> (D-016 + serviço sombra) também mergeados. Na reconciliação havia
> **18 PRs abertos e 2 issues abertas** no GitHub; todos estão semeados
> abaixo ou na seção de decisões — nenhum item vivo fora da fila.
> Deltas citados foram medidos contra a base real de cada PR
> estacionado (pilha), não contra a main, salvo indicação contrária.
> **Fechamento formal da automação em 31/12/2026:** AUTO-2…5, AUTO-7,
> AUTO-8, AUTO-9, AUTO-10 e AUTO-11 concluídos com evidência; itens
> obsoletos concluídos removidos da fila; AUTO-6 (P57) adiado; Corte 3
> (bonecos worker-1..N) registrado como opcional.
> **Pendências de fechamento operacional (31/12/2026):** o P0 da
> auditoria do painel (fail-open de `_pr_state`/`_pending_escalations`,
> `building_api` duplicado e helpers mortos) foi resolvido no PR A
> (`f43ce911`); a11y/nav no PR B (`43525221`); lazy-load/refresh
> incremental no PR C (`24809c3e`…`63b9bd90`). #227 (PR D) e #230
> (Mentor FAB) seguem abertos no agente build. A fila ganha AUTO-13…
> AUTO-16 (CSS/tokens, contraste/tipografia/alvos, testes de markup e
> prova de campo com `question_policy=forbid`/kill switch) e o roteiro
> `docs/operations/AUTOMATION_CLOSING.md`; nenhum item novo fica
> `pronto` enquanto o painel estiver ocupado.
> **AUTO-17…AUTO-19 (PR #231, 31/12/2026):** build gate com perfis
> `compile/test/apk/apk-test`; device gate para o A34 real
> (`install/observe/instrumented`, decisão do mantenedor sem marcador
> rígido); missão guiada Nível 1 (`--guided`, `question_policy=allow`,
> perguntas ao vivo no painel). Ver `docs/operations/DEVICE_GATE.md`.

## Como usar

1. Escolha o próximo item pela **régua** abaixo, não por intuição nem
   por contagem de PRs.
2. Monte o ciclo pelo **template do tipo** do item, com escopo fechado
   (`paths` declarados, leitura por faixa, sem exploração aberta — a
   lição dos 69 mil tokens do diagnóstico do #114 contra 8–11 mil com
   escopo fechado).
3. Atualize o item **no mesmo PR do ciclo** (regra de atualização).
4. Pare onde o item manda parar: merge, schema, TRUST, release,
   decisão de produto e aumento de autonomia são de Guilherme
   (D-016). Silêncio nunca é aprovação.

### Estados de um item

`pronto` (pode iniciar ciclo) · `bloqueado` (dependência nomeada) ·
`aguardando-decisão` (só Guilherme destrava) · `em-ciclo` (missão
ativa; registrar ID e PR do ciclo) · concluído **sai do arquivo** na
reconciliação pós-merge — histórico vive no Git e no PR, não aqui.

### Prioridades

- **P0** — segurança/integridade confirmada em rota exposta: perda de
  dados, consentimento/autoria, vazamento, fonte falsa como
  verdadeira, segredo. Precede tudo; suspende só a rota afetada.
- **P1** — obrigatório para o beta controlado: caminho crítico
  (S-34/nota → Mentor → fontes reais/falha segura → proposta → aceite
  → seção correta → Treino/Palco → regressão) e defeito concreto em
  rota do beta.
- **P2** — evolutivo: melhora qualidade/custo sem bloquear o beta.
- **P3** — experimental/pesquisa, fora das rotas do beta.

Item TRUST marcado P1 vira P0 se o diagnóstico confirmar o defeito em
rota exposta na main atual — e salta para o início da fila.

## Régua de escolha do próximo item

Nesta ordem, com desempate pelo critério seguinte:

1. **P0 confirmado** primeiro.
2. **Dependência liberada** antes de item bloqueado; item que destrava
   outros (ex.: #90 para testes, #109 para #115) sobe.
3. **Caminho crítico do beta** antes de evolutivo/experimental.
4. **Delta limpo e delimitado** (extraível sem arrastar a pilha)
   antes de delta que exige arqueologia.
5. **Menor risco** (QA por risco do kernel §3) antes de risco alto,
   salvo P0/P1 de TRUST.
6. **Menor custo de diagnóstico** (escopo fechado, arquivos pequenos;
   `CopilotViewModel.kt` é caro — leitura por faixa obrigatória).
7. **Decisão de Guilherme pendente** não bloqueia a fila: o item vai
   para a seção de decisões e o próximo `pronto` anda.

A ordem da tabela-resumo já aplica a régua à fila semeada; ela muda
quando um diagnóstico muda prioridade, risco ou dependência — e a
mudança se registra no PR do ciclo que a descobriu.

## Regra de atualização e reconciliador pós-merge

- **Todo PR de produto/automação atualiza o item correspondente no
  mesmo PR**: estado, PR do ciclo, próxima ação e qualquer mudança de
  prioridade/risco/dependência descoberta no caminho. PR que conclui
  item sem atualizar o backlog está incompleto.
- Item novo descoberto em ciclo entra no backlog no mesmo PR, com os
  campos fechados abaixo; item que se revelar duplicado/obsoleto sai
  com o motivo registrado no PR que o remove.
- **Reconciliador pós-merge (somente leitura):** após merge ou
  fechamento, conferir GitHub × backlog (PRs/issues abertos, itens
  `em-ciclo` cujo PR mergeou, dependências liberadas). Divergência
  gera **proposta** de PR documental de reconciliação — nunca fecha
  PR, nunca mergeia, nunca cria painel/estado paralelo. É o substituto
  do antigo workflow de status, desligado por gerar verdade paralela.
- Fechar PR antigo retomado só depois do merge da retomada, com
  comentário apontando o PR novo (como #114, #107 e #97).

## Templates de ciclo por tipo

Campos de todo item: `id`, `título`, `tipo`, `prioridade`, `valor`,
`risco`, `dependências`, `paths prováveis`, `critério de aceite`,
`evidência exigida`, `estado`, `próxima ação`, `decisão de Guilherme`
(se houver). Sem campo preenchido, o item não está `pronto`.

### Correção extraída de PR estacionado

Diagnóstico somente leitura com escopo fechado confirma o defeito na
main atual e o delta útil exato (arquivos/linhas) → implementação em
worktree nova sobre a main aplicando só o delta → revisão independente
autor≠revisor comparando diff × delta/critério → correção pontual se
apontada → PR com corpo rastreável às missões → CI verde no HEAD exato
→ caixa de aprovação (merge é de Guilherme) → fechar o PR antigo.
Pronto = defeito corrigido na main com teste de regressão, sem
arrastar a pilha do PR original.

### TRUST / proveniência (risco alto)

Como o template de correção, mais: revisão independente obrigatória
com provas negativas (o teste falha sem o mecanismo protegido),
falha segura demonstrada (fonte ausente/cancelada/adulterada nunca
vira conteúdo elegível nem citação), nenhum relaxamento de gate
factual. Mudança de **política** TRUST é decisão de Guilherme; correção
de defeito dentro da política vigente segue o ciclo. Pronto = defeito
fechado com evidência adversarial, não só caminho feliz.

### UX com validação visual/física

Diagnóstico confirma o defeito e o critério observável → implementação
delimitada → teste automatizado quando couber → validação física no
A34 somente com autorização específica, preflight e plano de
recuperação (kernel §2.5); sem autorização, o item para em
`aguardando-decisão` com o roteiro de validação pronto. Pronto =
comportamento conferido no dispositivo ou declaração explícita de não
validado fisicamente, nunca presumido.

### Evolução de produto nova

Discovery somente leitura primeiro (contrato, paths, matriz de testes,
limites; sem BUILD automático) → decisão de Guilherme sobre construir
→ ciclos pequenos pelo template de correção/UX. Pronto por fatia
vertical demonstrável, não por camada completa.

### Automação / governança

Fase pequena e verificável do plano da visão do aprovador (D-016),
kill switch testado antes de cada aumento de autonomia, medição
registrada antes da fase seguinte. Aumento de autonomia entre fases é
decisão de Guilherme. Pronto = critério de aceite da fase provado em
campo, com o que Guilherme deixa de fazer demonstrado.

### Decisão do mantenedor

Item na seção de decisões com opções, recomendação e consequência de
adiar. Não vira ciclo sem o sim explícito; "não agora" fecha o PR
estacionado correspondente em vez de mantê-lo aberto cobrando contexto
(branch e histórico preservados).

### Fechamento sem perda

Confirmar que o delta útil já vive na main ou em item vivo da fila →
fechar com comentário apontando onde o valor foi preservado. Pronto =
nenhum PR aberto parado sem item correspondente neste backlog.

---

## Fila — ordem de execução sugerida

| # | Item | Tipo | Prio | Estado |
|---|---|---|---|---|
| 1 | AUTO-13 painel: consolidar CSS e tokens com paridade visual | UX | P2 | bloqueado (#230/#227) |
| 2 | AUTO-14 painel: contraste, tipografia e alvos ≥44px | UX | P2 | bloqueado (#230/#227) |
| 3 | AUTO-15 painel: desacoplar testes de markup do comportamento | automação | P2 | bloqueado (#230/#227 e AUTO-13/14) |
| 4 | AUTO-16 fechamento operacional: question_policy=forbid + kill switch + checkpoint | automação | P1 | bloqueado (1ª missão real) |
| 5 | BL-117 roteamento/continuidade P-53 (issue #117) | automação | P2 | bloqueado (fases) |
| 6 | AUTO-6 P57 supervisor conversacional/mentor | automação | P2 | adiado (após retorno ao app) |
| 7 | AUTO-12 resposta automática limitada de perguntas | automação | P2 | concluído (PR #200 mergeado; AUTO-12 desligado) |
| 8 | AUTO-17 build gate: `test`/`apk`/`apk-test` com perfis fixos | automação | P1 | concluído (prova real 01/01/2027) |
| 9 | AUTO-18 device gate A34: install/observe/instrumented | automação | P1 | concluído (prova real 01/01/2027) |
| 10 | AUTO-19 missão guiada Nível 1 (perguntas ao vivo) | automação | P1 | concluído (prova guiada 01/01/2027) |
| 11 | AUTO-20 prova guiada no A34 (campo) | automação | P1 | concluído (relatório 01/01/2027) |

Itens concluídos em 31/12/2026 (BL-115 #190, BL-021 #199, AUTO-2…5,
AUTO-7…12) permanecem registrados com evidência nas seções próprias
abaixo. Decisões aguardando Guilherme: limpeza operacional e migração
de estado (seção própria abaixo).

---

## Itens



### BL-115 — Feedback do ensaio em blocos acionáveis (PR #115)

- **Tipo/prioridade:** UX · P2
- **Valor:** feedback do ensaio em 4 blocos acionáveis para leigos,
  sem inventar métrica quando a transcrição não é confiável.
- **Risco:** médio. Delta contra o #109: +503/−202, 6 arquivos.
  reaplicar sobre a main após o #109, ou independente dele se o
  diagnóstico provar que não depende.
- **Paths prováveis:** `domain/coach/SpeechCoach.kt`, `ui/stage/*`,
  testes correspondentes.
- **Critério de aceite:** blocos acionáveis sem métrica inventada;
  transcrição não confiável é dita como tal.
- **Evidência:** template UX, revisão independente, CI verde.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — PR #190
  mergeado fast-forward `bd4f5c71` após correção dos testes do
  `SpeechCoach`; `build-apk` verde.

### BL-021 — Referências clicáveis com conteúdo real (issue #21)

- **Tipo/prioridade:** evolução · P1
- **Valor:** no chat do Mentor, `(Mat. 24:14)` clicável abre o
  conteúdo real da TNM/publicação sem sair da conversa, mesma origem
  documental que fundamentou a resposta — uma única fonte de verdade.
- **Risco:** médio/alto (TRUST na fronteira: abertura para leitura não
  é certificado de apoio factual; referência não recuperada nunca
  vira conteúdo fabricado).
- **Dependências:** discovery primeiro (UX-REF-1D da issue), sem BUILD
  automático; coordenar contrato de proveniência com os itens TRUST.
- **Paths prováveis:** `ui/bible/BibleReaderUi.kt`,
  `ui/components/NoteSourceReaderSheet.kt`, `MarkdownBlocks.kt`,
  `ui/copilot/ChatScreen.kt`, `data/util/RefDetector`.
- **Critério de aceite:** os da issue #21 (toque abre passagem real,
  fechar restaura posição, nada fabricado sem fonte, TalkBack e fonte
  ampliada, sem novas chamadas ao LLM).
- **Evidência:** discovery com contrato `ReferenceTarget`, matriz de
  testes e diff proposto antes de qualquer BUILD.
- **Paths expandidos na BUILD:** além dos paths da UX, `MainActivity.kt`
  (host que injeta `onOpenReference` e abre os leitores reais) e
  `docs/operations/BL021_REFERENCE_TARGET.md` (contrato/fronteira TRUST).
- **Estado/próxima ação:** `concluído` em 31/12/2026 — PR #199
  mergeado fast-forward `bc030afa` (suite JVM e `build-apk` verdes);
  **limite registrado:** validação física/visual em dispositivo
  (TalkBack, fonte ampliada, abertura/fechamento reais) permanece
  pendente para a próxima janela de aparelho, conforme
  `docs/operations/BL021_REFERENCE_TARGET.md`.
- **Decisão de Guilherme:** construir (após discovery) e merge.

### BL-117 — Roteamento inteligente e continuidade (issue #117, P-53)

- **Tipo/prioridade:** automação · P2
- **Valor:** gerenciamento automático de modelos, cotas e continuidade
  das missões dentro de uma assinatura OpenCode Go, Free First.
- **Risco:** médio; muito já foi entregue fora da issue (pool vivo,
  troca em limite entre missões e no meio da tarefa, quarentena,
  UNKNOWN, avaliação integrada — P1 e #137). O restante real é
  conferir requisito a requisito o que falta: limite real e queda
  para pago nunca observados em campo, circuit breaker/Retry-After,
  espera segura e retomada.
- **Dependências:** fases 2–3 da visão do aprovador (fila contínua e
  coordenador) para os requisitos de continuidade valerem em operação.
- **Paths prováveis:** `.opencode/scripts/coord_dispatcher*.py`,
  `docs/operations/DISPATCHER.md`, `P1_METRICS.md`.
- **Critério de aceite:** matriz requisito × evidência da issue #117
  preenchida com fato, sem simular limite real/pago; lacunas viram
  itens próprios nesta fila.
- **Evidência:** reconciliação documental primeiro; código só para
  lacuna demonstrada.
- **Estado/próxima ação:** `bloqueado` — reconciliar após a Fase 2
  estar em campo; até lá, não construir camada nova por esta issue.
- **Decisão de Guilherme:** escopo do que falta e merges.

### AUTO-2…5 — Fases 2–5 da visão do aprovador (D-016)

- **Tipo/prioridade:** automação · P2 (é o que tira Guilherme de
  operador; sobe se ele priorizar)
- **Valor:** fila que anda sozinha (2), coordenador gerando a próxima
  missão pela receita fechada (3), commit/push/PR pelo agente com
  token sem permissão de merge (4), caixa de aprovação (5). Fases 0–1
  mergeadas no #141; serviço sombra em observação no Fedora.
- **Risco:** crescente por fase; kill switch testado é pré-requisito
  de cada aumento de autonomia; orçamento com teto de custo pago
  default 0 (D-014).
- **Dependências:** sequencial 2→3→4→5; Fase 2 só após observação do
  serviço sombra sem divergência; Fase 3 consome este backlog e os
  templates acima como receita.
- **Paths prováveis:** `.opencode/scripts/coord_dispatcher*.py`,
  `.opencode/systemd/*`, `docs/operations/SHADOW_SERVICE.md`,
  `DISPATCHER.md`.
- **Critério de aceite:** os do plano da visão do aprovador por fase;
  critério final: uma semana em que Guilherme só tocou em aprovações.
- **Evidência:** prova em campo e medição registrada por fase.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — Fases 2, 3,
  4 e 5 entregues e provadas em campo: fila autônoma (#145), coordenador
  pela receita (#146), publicador de PR (#147/#149) e painel de
  aprovação com controles de proposta/pausa/retomada/modelo/merge/PR e
  serviços supervisionados (#169/#171/#173/#176/#178/#180/#191). Defeito
  do publicador corrigido em 28/12/2026; P57 registrada no #154.
  **Ressalva:** o critério final “uma semana em que Guilherme só tocou
  em aprovações” ainda não foi cumprido integralmente; permanece como
  ressalva operacional registrada, sem bloquear a conclusão das
  entregas.
- **Decisão de Guilherme:** cada aumento de autonomia e os merges.


### AUTO-6 — P57: supervisor conversacional e agente mentor

- **Tipo/prioridade:** automação · P2 (direção de médio prazo de
  Guilherme, registrada em 28/12/2026: criar e manter projetos com
  este sistema autônomo, ele só autorizando merges e decisões
  importantes)
- **Valor:** Guilherme não tem formação em desenvolvimento e precisa
  conversar com o supervisor para trocar ideias e desenvolver
  raciocínio antes de virar missão. Dois chapéus no mesmo agente:
  supervisor operacional (fila, estado, propostas, resultados) e
  mentor (explica o que os agentes fizeram e por quê em linguagem
  acessível, ensina no caminho a cada ciclo, traduz escalações e
  reprovações em opções reais de decisão). Da conversa podem nascer
  itens de backlog e propostas de missão — aprovação continua de
  Guilherme; mentor nunca mergeia nem decide por ele. Hoje esse papel
  é exercido fora do sistema (chat com Pedinte); a P57 o formaliza
  dentro, morando no painel da Fase 5.
- **Risco:** mentor virar atalho que decide pelo mantenedor ou
  enfraquecer as travas da D-016; conversa não pode enfileirar,
  mergear nem aumentar autonomia sem aprovação expressa. Contexto
  do mentor é somente leitura sobre backlog, decisões e resultados.
- **Dependências:** Fase 5 (painel de aprovação com controles) como
  casa da conversa; P55 para o mesmo mentor atender vários projetos
  com isolamento. Gargalo irmão registrado: testes físicos no
  dispositivo Android seguem manuais — desenho em camadas (unitário/
  screenshot no CI, instrumentado em emulador, smoke via adb no
  aparelho conectado, manual só para hardware: microfone, voz,
  permissões), a detalhar em item próprio quando priorizado.
- **Paths prováveis:** a definir no desenho da Fase 5.
- **Critério de aceite:** Guilherme conversa com o supervisor/mentor
  no painel, entende o estado e as opções de um ciclo real sem ler
  saída de terminal, e uma ideia nascida da conversa vira item de
  backlog aprovado por ele — sem nenhuma ação autônoma além de
  propor.
- **Evidência:** uso em campo em pelo menos um ciclo completo,
  registrado como nas fases anteriores.
- **Estado/próxima ação:** `adiado` em 31/12/2026 — decisão de
  Guilherme: retomar depois do retorno ao app; direção preservada, sem
  desenho ou implementação agora.
- **Decisão de Guilherme:** desenho, cada aumento de autonomia e os
  merges.


### AUTO-7 — Retomada de missão MODEL_LIMITED e pool esgotado por resposta vazia

- **Tipo/prioridade:** automação · P2 (atrito de campo; sobe se
  repetir)
- **Valor:** em 29/12/2026, um diagnóstico bateu o teto de
  3 tentativas com resposta vazia do modelo
  (`openrouter/nvidia/nemotron-3-ultra-550b-a55b:free`, sessão idle
  em <1s, zero tokens) e pausou em `MODEL_LIMITED` com checkpoint
  preservado — mas não existe caminho de retomada: o despachante só
  redispacha `BLOCKED_LIMIT`, e a missão seguinte (002) ficou
  esperando o cooldown de 1h porque o pool do tier esgotou com teto
  pago zero. O mantenedor precisou gerar missão nova na mão, que é o
  atrito que a visão do aprovador (D-016) quer eliminar.
- **Risco:** retomada mal desenhada pode duplicar efeito ou reenviar
  sem reconciliação; vale a mesma disciplina do UNKNOWN — reconciliar
  por leitura antes de qualquer novo envio, escrita ambígua escala.
- **Dependências:** nenhuma para registrar; desenho junto com a
  Fase 5 (painel mostra missão pausada com botão de retomar).
- **Paths prováveis:** `.opencode/scripts/coord_dispatcher.py`,
  `coord_dispatcher_auto.py`, `docs/operations/DISPATCHER.md`,
  `AUTO_SERVICE.md`.
- **Critério de aceite:** missão `MODEL_LIMITED` pode ser retomada
  por decisão do mantenedor (comando ou painel), com reconciliação
  somente leitura, checkpoint reaproveitado e teto de tentativas
  renovado de forma explícita e registrada; modelo que devolve vazio
  repetido não esgota o pool do tier sem escalar com motivo claro.
- **Evidência:** reproduzir o caso de 29/12/2026 em teste; prova em
  campo na próxima ocorrência real.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — PR #196 (merge
  fast-forward `9e9b8b64`); testes 101/101 no despachante; prova em
  campo `MISS-AUTO7-FIELD-001` (30/12/2026): resposta vazia real
  (13 ms, 0 tokens) → `MODEL_LIMITED` com checkpoint; `/resume-mission`
  reconciliou, reaproveitou checkpoint, excluiu
  `opencode-go/iceman-contributor-free`, renovou `attempt` 1→2 com
  auditoria e concluiu com `opencode-go/beam-contributor#high`.
- **Decisão de Guilherme:** desenho e merges.


### AUTO-8 — Detector de repetição e de falta de progresso do modelo

- **Tipo/prioridade:** automação · P2 (desperdício de tempo/orçamento;
  sobe se ocorrer em campo)
- **Valor:** pergunta do mantenedor em 29/12/2026: modelo que trava no
  meio já tem checkpoint/retomada e timeout de polling, e resposta
  vazia já é detectada em segundos — mas modelo gerando texto repetido
  (loop tipo "tytyty") não tem detector: queimaria tokens até o
  timeout de 30 min ou entregaria resultado lixo para a revisão
  reprovar. Detectar cedo economiza orçamento do dia e tempo do ciclo.
- **Risco:** falso positivo interromper modelo trabalhando de verdade
  (texto longo legítimo, código repetitivo); detector precisa olhar
  progresso real — texto novo, ferramenta chamada, arquivo alterado —
  e não só repetição bruta.
- **Dependências:** nenhuma para registrar; desenho junto com a
  Fase 5 (painel mostra missão interrompida por repetição).
- **Paths prováveis:** `.opencode/scripts/coord_dispatcher.py`,
  `docs/operations/DISPATCHER.md`.
- **Critério de aceite:** repetição alta ou zero progresso por janela
  configurável interrompe a tentativa, quarentena/cooldown do modelo
  base e retoma em outro modelo pelo caminho do checkpoint, sem
  duplicar escrita; texto longo legítimo não dispara.
- **Evidência:** teste com sessão simulada repetindo e com texto longo
  válido; prova em campo na primeira ocorrência real.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — PR #197 (merge
  fast-forward `95eaa916`); testes 106/106 no despachante e 25/25 no
  dispatcher-auto; provas em campo em 31/12/2026:
  `MISS-AUTO8-STALL-FIELD-001` (stall → interrupt HTTP 200 → cooldown
  do modelo base → checkpoint → retomada em beam na tentativa 2) e
  `MISS-AUTO8-REPEAT-FIELD-001` (loop `tytyty` → interrupt HTTP 200 →
  cooldown do base → `MODEL_LIMITED` → `/resume-mission` renovou
  `attempt` 1→2 e concluiu em beam após retry automático de resposta
  vazia do big-pickle).
- **Decisão de Guilherme:** desenho e merges.


### AUTO-9 — Rotação do pool ponderada por sucesso, não só por menor uso

- **Tipo/prioridade:** automação · P2 (atrito de campo repetido em
  29/12/2026)
- **Valor:** observação do mantenedor em 29/12/2026: os modelos do
  OpenCode Go não estavam sendo usados. Causa: a rotação escolhe por
  menor uso histórico dentro do tier de contexto; como os modelos
  `opencode/*` trabalharam nos dias 26–28/12, a fila passou a pegar
  modelos `openrouter/*` nunca usados — justamente os que limitaram
  com zero tokens repetidas vezes no diagnóstico e na revisão de
  29/12/2026. A avaliação integrada (D-014) hoje só escala ao pago;
  não ordena o pool gratuito por quem já provou que entrega.
- **Risco:** ponderar demais concentra uso e pode esgotar limite do
  melhor modelo; ponderar de menos mantém o atrito atual. Precisa de
  exploração ocasional de modelo novo, com teto.
- **Dependências:** nenhuma para registrar; desenho junto com a
  Fase 5 (painel mostra desempenho por modelo).
- **Paths prováveis:** `.opencode/scripts/coord_dispatcher.py`,
  `docs/operations/DISPATCHER.md`.
- **Critério de aceite:** seleção no pool gratuito pesa sucesso/falha
  recentes por modelo base e tipo de tarefa; modelo que limita com
  zero tokens perde prioridade além do cooldown; modelo novo ainda é
  testado ocasionalmente sem travar o ciclo.
- **Evidência:** reproduzir o caso de 29/12/2026 em teste; prova em
  campo com ciclo completo sem pausa por limite.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — PR #195 (merge
  `35a5b8fc`); testes 91/91 na entrega (106/106 no total atual); prova em
  campo `MISS-AUTO9-FIELD-001` (30/12/2026): sem `default_model_ref`, a
  rotação ponderada escolheu `opencode-go/beam-contributor#high`
  (`rotation=weighted`, score 0,636, 0 zero-token), pulou
  `opencode/crux-alpha-free` em cooldown e concluiu na tentativa 1 sem
  pausa por limite.
- **Decisão de Guilherme:** desenho e merges.

### AUTO-10 — Pergunta do agente ao usuário durante a missão

- **Tipo/prioridade:** automação · P1 (travou a fila em campo em
  29/12/2026)
- **Valor:** observação do mantenedor em 29/12/2026: durante o
  trabalho, o agente pode pausar e perguntar algo ao usuário —
  múltipla escolha ou resposta aberta. Caso real no BL-096: a
  correção ficou esperando resposta à ferramenta `question`, o WIP do
  agente B ficou preso por cerca de meia hora e a correção seguinte
  não despachou; foi preciso interromper a sessão pela API
  (`POST /api/session/{id}/interrupt`) e fechar a missão como
  UNKNOWN reconciliada para liberar a fila.
- **Risco:** pergunta sem resposta segura o WIP em silêncio; responder
  sem contexto pode autorizar escopo que o mantenedor não aprovou.
- **Dependências:** painel da Fase 5 (caixa de escalações) e API de
  formulário da sessão (`/api/session/{id}/form/{formID}/reply`).
- **Paths prováveis:** `.opencode/scripts/coord_panel.py`,
  `.opencode/scripts/coord_dispatcher.py`,
  `docs/operations/PHASE5_PANEL.md`.
- **Critério de aceite:** pergunta pendente aparece no painel como
  escalação, com opções prontas para tocar ou campo de resposta; a
  resposta volta pela API e a missão continua; pergunta sem resposta
  por janela configurável escala ao mantenedor em vez de segurar o
  WIP; missão pode declarar se pergunta é permitida ou se deve
  fechar bloqueada sem perguntar.
- **Evidência:** reproduzir o caso BL-096 de 29/12/2026 em teste;
  prova em campo na próxima pergunta real.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — PRs #193/#194;
  testes dedicados de bridge/painel/despachante; provas em campo
  `MISS-AUTO10-FIELD-A-001` (resposta via `/reply-question`),
  `MISS-AUTO10-FIELD-B-001` (timeout/interrupt/`CLOSED_UNKNOWN`,
  liberando só o assento da missão) e `MISS-AUTO10-FIELD-C-001`
  (`question_policy=forbid` concluiu sem chamar `question`).
- **Decisão de Guilherme:** desenho e merges.

---

### AUTO-11 — Agentes em paralelo: pool de trabalhadores com worktree por assento

- **Tipo/prioridade:** automação · P1 (pedido do mantenedor em
  29/12/2026: "penso poder ter vários agentes trabalhando em paralelo")
- **Valor:** hoje só existem os papéis A e B com WIP 1 por papel e todos
  na mesma árvore de arquivos; na prática, um ciclo por vez. Com pool
  de trabalhadores e worktree isolada por assento, itens independentes
  ciclo, e o repo principal do mantenedor sai do caminho dos agentes.
- **Risco:** conflito de arquivo entre ciclos, gasto multiplicado sem
  teto global, revisão pelo próprio autor se a regra ficar presa aos
  papéis A/B. Mitigações no desenho: trava por paths declarados, teto
  global do dia valendo para a soma dos assentos e autor≠revisor por
  assento registrado no ciclo.
- **Dependências:** desenho em `docs/operations/PARALLEL_AGENTS_DESIGN.md`;
  AUTO-10 (pergunta do agente) pausa só o assento dela. Auto-enqueue
  continua desligado e é decisão separada, posterior.
- **Paths prováveis:** `.opencode/scripts/coord_dispatcher.py`,
  `.opencode/scripts/coord_coordinator.py`,
  `.opencode/scripts/coord_panel.py`,
  `docs/operations/PARALLEL_AGENTS_DESIGN.md`.
- **Critério de aceite:** N assentos configuráveis; cada missão roda na
  worktree do assento; interseção de paths espera sem consumir
  tentativa; dois itens independentes concluem ciclos simultâneos com
  PRs separados; repo principal intocado; teto global respeitado.
- **Evidência:** testes de trava por paths e de isolamento de worktree;
  prova em campo com dois ciclos simultâneos e a casinha mostrando os
  agentes trabalhando.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — pool de assentos
  com worktree por worker, trava por paths, build gate, descarte e
  contenção do vigia entregues no PR #191 (`PARALLEL_AGENTS_DESIGN.md`)
  e provados em testes de isolamento/contenção. **Corte 3 (N bonecos
  worker-1..N):** opcional, decisão de Guilherme registrada em
  31/12/2026 — não bloqueia a conclusão; fica como evolução visual
  opcional do painel.
- **Decisão de Guilherme:** desenho, número de assentos e merges.

### AUTO-12 — Resposta automática limitada do coordenador a perguntas

- **Tipo/prioridade:** automação · P2 (reduz travamentos por perguntas
  objetivas, mantendo decisões de risco com o mantenedor)
- **Valor:** com ciclos reais de produto (BL-115/BL-021), perguntas
  `question` ainda exigiam resposta manual ou timeout; AUTO-12 permite
  opt-in bounded para responder apenas perguntas estruturais seguras.
- **Risco:** responder algo indevido ou aumentar autonomia sem
  consentimento; mitigado por default `coordinator_auto_answer=false`,
  opt-in por missão `question_auto_answer=bounded`, whitelist
  estrutural (multiselect com opções oferecidas; `custom=true` aceito
  só com opção exata oferecida; texto livre e termos de risco
  recusados), limite por ciclo e auditoria em `approvals.jsonl`.
- **Dependências:** AUTO-10 (ponte de perguntas) e painel Fase 5.
- **Paths prováveis:** `.opencode/scripts/coord_dispatcher_auto.py`,
  `coord_dispatcher.py`, `coord_coordinator.py`, `coord_panel.py`,
  `docs/operations/DISPATCHER.md`, `AUTO_SERVICE.md`.
- **Critério de aceite:** default off; opção oferecida responde sem
  `interrupt` (inclusive com `custom=true` se a escolha for exata
  oferecida); texto livre/opção custom não oferecida/termo de risco
  nunca respondidos; opção válida oferecida responde sem `interrupt` e
  mantém missão RUNNING; limite estourado/timeout segue
  interrupt+CLOSED_UNKNOWN; `forbid` segue BLOCKED; PAUSED bloqueia;
  auditoria completa.
- **Evidência:** testes do resolvedor e integração (default off,
  whitelist, auditoria, limite, PAUSED, ordem antes do timeout);
  calibração supervisionada nas primeiras 2–3 missões com opt-in.
- **Estado/próxima ação:** `concluído` em 31/12/2026 — PR #200 mergeado
  (`11:42:12Z`); AUTO-12 desligado (`coordinator_auto_answer=false`),
  sem amostras reais de pergunta de produto ainda, whitelist estrutural
  é fail-closed e não usa NLP de texto livre. Reabrir somente por novo
  item/decisão explícita.
- **Decisão de Guilherme:** desenho/opt-in bounded e merge.

---

### AUTO-13 — Painel: consolidar CSS e tokens visuais com paridade comprovada

- **Tipo/prioridade:** UX/painel · P2
- **Valor:** o CSS servido (`/static/panel.css`) soma 116.738 bytes,
  333 usos de cor hex direta e 34 variáveis (medição de 31/12/2026:
  `PAGE_CSS` 60.381 B + `SHELL_CSS` 56.356 B), com dezenas de
  seletores repetidos entre blocos. Consolidar tokens e remover
  duplicatas equivalentes reduz dívida visual e ruído para os próximos
  ciclos de design sem mudar a aparência.
- **Risco:** regressão visual silenciosa em faixa ou contexto não
  coberto; mitigado por captura CDP antes/depois nas 6 faixas e suíte
  do painel verde.
- **Dependências:** #227 (PR D) e #230 (Mentor FAB) mergeados e
  `coord_panel.py` liberado pelo agente build; nenhum outro PR aberto
  tocando o painel.
- **Paths prováveis:** `.opencode/scripts/coord_panel.py`,
  `.opencode/scripts/test_coord_panel.py`, `docs/operations/PHASE5_PANEL.md`.
- **Critério de aceite:** mapear duplicatas por contexto/media query;
  consolidar cores em variáveis e remover só regras equivalentes;
  zero diferença visual nas 6 faixas (1920×1080, 1366×768, 1024×640,
  976×1080, 900×600, 390×844) e sem overflow; `node --check`; suíte
  do painel verde; registrar contagem antes/depois (bytes, hex,
  variáveis, seletores repetidos) e o que foi mantido por contexto.
- **Evidência exigida:** medição do CSS antes/depois, evidência CDP
  das 6 faixas e 11 suítes centrais; sem merge/restart.
- **Estado/próxima ação:** `bloqueado` — aguardar merge de #230/#227 e
  liberação do arquivo pelo build; depois `pronto` para diagnóstico/
  implementação.
- **Decisão de Guilherme:** só o merge.

---

### AUTO-14 — Painel: contraste, tipografia e alvos de toque ≥44px

- **Tipo/prioridade:** UX/acessibilidade · P2
- **Valor:** o PR D parou nos pontos já tocados; ainda falta varrer
  contraste (estados `muted`/`hint`/`ok`/`warn`), textos de apoio
  abaixo de ~0,75rem e alvos de toque <44px em controles móveis
  (`btn-sm`, ícones). Fecha a dívida de acessibilidade fora do
  caminho corrigido no PR B.
- **Risco:** baixo; ajustes visuais delimitados, sem mudar lógica.
- **Dependências:** #230 e #227 mergeados; sem PR aberto no painel.
- **Paths prováveis:** `.opencode/scripts/coord_panel.py`,
  `.opencode/scripts/test_coord_panel.py`, `docs/operations/PHASE5_PANEL.md`.
- **Critério de aceite:** inventário CDP/automático de contraste,
  tamanho de fonte e alvo de toque nas 6 faixas; corrigir violações
  reais sem quebrar o layout (zero overflow); manter
  `prefers-reduced-motion`; registrar limitações (ex.: SVG/canvas) e
  evidência antes/depois.
- **Evidência exigida:** relatório de violações e correções por faixa;
  `py_compile`/`node --check`; suíte do painel verde; validação visual
  nas 6 faixas.
- **Estado/próxima ação:** `bloqueado` — aguardar merge de #230/#227 e
  liberação do painel; depois `pronto`.
- **Decisão de Guilherme:** só o merge.

---

### AUTO-15 — Painel: desacoplar testes de markup do comportamento

- **Tipo/prioridade:** automação/qualidade · P2
- **Valor:** `test_coord_panel.py` tem 125 testes e muitos asserts de
  HTML/classes/CSS do HRM/palco; o PR D registrou que isso trava
  simplificações visuais e obriga cada redesign a atualizar dezenas de
  expectativas. Separar contrato/comportamento (endpoints, ARIA,
  fluxo, ações) de snapshot de markup permite evoluir o layout com
  segurança.
- **Risco:** perder cobertura de regressão se a separação for
  agressiva; mitigado mantendo contratos visuais essenciais
  (atributos `data-*`, papéis ARIA, rotas, ações) e registrando o que
  foi afrouxado.
- **Dependências:** #230 e #227 mergeados; fazer depois de AUTO-13/
  AUTO-14 para não conflitar em `test_coord_panel.py`.
- **Paths prováveis:** `.opencode/scripts/test_coord_panel.py`,
  `docs/operations/PHASE5_PANEL.md`.
- **Critério de aceite:** separar ou organizar por classes os testes
  de comportamento/API/ARIA dos asserts de markup frágil; preservar
  cobertura de fluxo, `/api/*`, `aria-expanded`/`aria-live`, rotas e
  regressões reais; suíte total verde sem reduzir cobertura efetiva;
  documentar o critério.
- **Evidência exigida:** diff de testes e execução da suíte do painel
  (e centrais afetadas), contagem antes/depois de asserts de markup;
  sem alterar código de produção salvo bug real.
- **Estado/próxima ação:** `bloqueado` — aguardar #230/#227 e AUTO-13/
  AUTO-14; depois `pronto`.
- **Decisão de Guilherme:** só o merge.

---

### AUTO-16 — Fechamento operacional: question_policy=forbid por padrão, kill switch e checkpoint

- **Tipo/prioridade:** automação/governança · P1
- **Valor:** com o motor ligado e sem missão real na fila, falta a prova
  de campo que fecha a automação: coordenador e despachante geram
  missões com `question_policy=forbid` por padrão (o agente não recebe
  `allow` para a ferramenta `question`; tentativa vira `BLOCKED` sem
  reenvio), missão real de ponta a ponta sem perguntas, kill switch
  testado na configuração atual, checkpoint e invariantes. A AUTO-12
  deixa de ser pré-requisito: segue concluída e desligada, disponível
  só por opt-in explícito `allow` + `bounded` por missão. Execução
  humana assistida — **não** é missão de worker nem liga
  `auto_enqueue`.
- **Risco:** médio se rodado sem preparo; mitigado pelo roteiro
  `docs/operations/AUTOMATION_CLOSING.md` (partes A/B/C), `PAUSED` como
  camada 1, `systemctl --user stop` como camada 2 e nenhuma mudança em
  `auto.json`/`state.json` fora da janela autorizada. Em dúvida o
  agente decide com o escopo declarado ou a missão termina `BLOCKED`
  (sem pergunta pendente).
- **Dependências:** merge de #230/#227; AUTO-13/14/15 prontos ou outra
  missão real aprovada por Guilherme; default `question_policy=forbid`
  no coordenador e no despachante (este PR).
- **Paths prováveis:** `docs/operations/AUTOMATION_CLOSING.md`,
  `docs/operations/DISPATCHER.md`, `docs/operations/AUTO_SERVICE.md`,
  `docs/operations/BACKLOG.md`, `docs/operations/PHASE5_PANEL.md`.
- **Critério de aceite:** proposta e missão real nascem com
  `question_policy=forbid` (conferir JSON da proposta/fila/registro e
  ausência de `allow` para `question` nas permissões); kill switch
  provado (camada 1 `PAUSED` com missão na fila; camada 2 `stop` sem
  reenvio cego); missão real conclui o ciclo sem pergunta e sem
  `question_denied`; checkpoint via
  `scripts/checkpoint_automation.sh --project better-talker`;
  invariantes conferidos (mentor nos tetos, `coordinator_auto_answer`
  ausente/false, `watcher_* = false`, sem `PAUSED`/`DEV-WINDOW`,
  worker-1..3 limpas, proposta #004 só em `proposals-arquivo/`, painel
  em `127.0.0.1`).
- **Evidência exigida:** JSON da proposta/missão com `question_policy:
  forbid`, linhas do journal, hash do checkpoint e checklist de
  invariantes anexados ao relatório/PR.
- **Estado/próxima ação:** `bloqueado` — aguardar a primeira missão
  real e autorização de enfileiramento; execução humana assistida
  (não enfileirar como missão de worker).
- **Decisão de Guilherme:** autorizar a janela de prova; manter
  `forbid` como padrão e AUTO-12 desligada.

---

### AUTO-17 — Build gate: perfis fixos test/apk/apk-test

- **Tipo/prioridade:** automação · P1
- **Valor:** workers de código Android passam a rodar testes JVM
  (`testPublicAppDebugUnitTest`) e montar o APK debug e o APK de testes
  instrumentados (`assemblePublicAppDebug` / `...AndroidTest`) usando os
  mesmos parâmetros de heap/JVM já provados no CI contra OOM, com
  semáforo global e timeout que mata o grupo de processos. Antes só
  existia `compilePublicAppDebugKotlin` com 1,5 GB.
- **Risco:** consumo de memória/tempo e OOM; mitigado por semáforo 1,
  heap 3 GB + `UseSerialGC` + Kotlin in-process, timeouts por perfil e
  encerramento TERM→KILL; release e device ficam fora do build gate.
- **Dependências:** nenhuma (sobre o PR #231).
- **Paths prováveis:** `.opencode/scripts/coord_build_gate.py`,
  `.opencode/scripts/coord_coordinator.py`,
  `.opencode/scripts/test_coord_build_gate.py`,
  `.opencode/scripts/test_coord_coordinator.py`,
  `docs/operations/DEVICE_GATE.md`, `docs/operations/DISPATCHER.md`.
- **Critério de aceite:** quatro perfis fechados com comandos exatos
  sem wildcard; tasks do CI com heap/args corretos; timeout encerra
  processo e libera slot; missões de código Android exigem compile/test/
  apk na instrução; paths não-Android não obrigam Gradle; docs/review
  continuam sem BUILD.
- **Evidência:** testes host-only `test_coord_build_gate` (+ perfil,
  timeout/kill, slot), `test_coord_coordinator` e `test_coord_worker_pool`
  verdes no PR #231; **smoke real em 01/01/2027** na worktree da prova:
  `apk` rc=0/BUILD SUCCESSFUL em 3m31s, `apk-test` rc=0 em 53s e `test`
  rc=0 em 2m13s (hashes e logs em
  `docs/reports/2027-01-01-a34-guided-proof.md`).
- **Estado/próxima ação:** `concluído` em 01/01/2027 — perfis `compile`/
  `test`/`apk`/`apk-test` provados em build real; falta só o smoke do
  perfil `compile` legado se quiser paridade total (o build real já
  compilou via `apk`/`test`).
- **Decisão de Guilherme:** perfis aprovados; só o merge.

---

### AUTO-18 — Device gate A34 real: install/observe/instrumented

- **Tipo/prioridade:** automação · P1
- **Valor:** workers testam no A34 real via ADB sem `adb` cru:
  instalação/atualização do APK debug com preflight, observação
  (screenshot/UI dump/logcat/estado) e classes instrumentadas pelo
  `safe-instrument.sh` (snapshot do banco, rollback, IME e relançamento).
  Decisão do mantenedor: usar o A34, sem marcador rígido de autorização
  por janela; iniciar a missão guiada com o aparelho conectado autoriza.
- **Risco:** dados pessoais no A34 e instalação/teste físico; mitigado
  por APK debug apenas, `adb install -r` (nunca uninstall/`pm clear`),
  executor seguro existente, um único aparelho conectado, lock exclusivo
  e evidências em `state/device-results/` fora do git. Sem emulador.
- **Dependências:** AUTO-17 (`apk`/`apk-test`); decisão do mantenedor
  sobre o A34; `scripts/safe-instrument.sh` existente.
- **Paths prováveis:** `.opencode/scripts/coord_device_gate.py`,
  `.opencode/scripts/test_coord_device_gate.py`,
  `scripts/preflight-install.sh`, `scripts/safe-instrument.sh`,
  `docs/operations/DEVICE_GATE.md`,
  `docs/operations/AGENT_KERNEL.md` e `docs/TEAM_COORDINATION.md`.
- **Critério de aceite:** comandos exatos sem wildcard; recusa múltiplos
  aparelhos/serial divergente sem autorização; lock serializa execuções;
  `device-install` só `-r` debug; `device-observe` sem mutar app;
  `device-instrumented` só classe existente e via `safe-instrument` com
  `--execute --allow-debug-on-a34`; nenhum `uninstall`/`pm clear`.
- **Evidência:** `test_coord_device_gate` host-only verde (comandos,
  lock, install/observe/instrumented com mock); **prova real em
  01/01/2027:** `device-observe` executado pelo worker guiado no A34
  (`SM-A346M`, SDK 37, pacote debug presente, screenshot/UI/logcat em
  `device-results/20270101-121611-61296-device-observe`); com o
  `versionCode` 85 autorizado pelo mantenedor (build gate incremental
  `apk` 52s / `apk-test` 19s), `device-install` real rc=0
  (`device-results/20270101-122505-82227-device-install`, APK debug
  `fa9181ad…` instalado com sucesso) e `device-instrumented` real
  rc=0/PASS em `DecisionMemoryRoomTest` (9 testes, 29s,
  `device-results/20270101-122612-85089-device-instrumented`, banco
  íntegro notes=5/passages=31118, prefs iguais, IME restaurado). O
  `HubCurrentNoteLandscapeTest` falhou antes por incompatibilidade
  Espresso×Android 17 (`NoSuchMethodException InputManager.getInstance`),
  não pelo gate; o cleanup seguro rodou e o teste Room passou em
  seguida. Detalhes e hashes em
  `docs/reports/2027-01-01-a34-guided-proof.md`.
- **Estado/próxima ação:** `concluído` em 01/01/2027 — `device-observe`,
  `device-install` e `device-instrumented` reais provados no A34; os
  fixes de foco/retry, `apksigner` 37/SIGPIPE (`qa-common.sh`) e o
  `versionCode` 85 estão neste PR de prova.
- **Decisão de Guilherme:** A34 autorizado via device gate sem marcador
  rígido; uma execução por vez; `versionCode` 85 autorizado em
  01/01/2027; só o merge.

---

### AUTO-19 — Missão guiada Nível 1: perguntas ao vivo com o worker

- **Tipo/prioridade:** automação · P1
- **Valor:** missão `interaction_mode=guided` para teste no aparelho real:
  o worker não edita arquivos, usa build/device gate e a ferramenta
  `question` para falar diretamente com o mantenedor pelo cartão do
  painel (opções/texto livre), quantas vezes precisar; o mantenedor pode
  operar o A34 fisicamente entre os passos e responder para continuar.
- **Risco:** sair do escopo ou responder automaticamente no lugar do
  humano; mitigado por `question_policy=allow` + `question_auto_answer=off`
  obrigatórios, permissões sem edit/write/bash livre, timeout da ponte,
  `PAUSED`/Interromper e auditoria da sessão; Nível 2 (mensagem livre do
  humano) fica fora desta fatia.
- **Dependências:** AUTO-17, AUTO-18 e ponte AUTO-10 existente.
- **Paths prováveis:** `.opencode/scripts/coord_coordinator.py`,
  `.opencode/scripts/coord_dispatcher.py`,
  `.opencode/scripts/coord_panel.py`,
  `.opencode/scripts/test_coord_coordinator.py`,
  `.opencode/scripts/test_coord_dispatcher.py`,
  `.opencode/scripts/test_coord_panel.py`,
  `docs/operations/DEVICE_GATE.md`,
  `docs/operations/PHASE3_COORDINATOR.md`, `docs/operations/DISPATCHER.md`.
- **Critério de aceite:** `propose_next(guided=True)` e `--guided` geram
  missão `teste-guiado` com `interaction_mode=guided`, `question_policy=
  allow`, `question_auto_answer=off`, permissões de leitura + build gate +
  device gate + question e zero edit/write; aprovação preserva o campo na
  fila/registro; painel oferece o checkbox “Teste guiado em aparelho
  real” e passa `--guided`; `forbid`/`bounded` em guiada são rejeitados.
- **Evidência:** testes host-only de coordenador, despachante e painel
  verdes no PR #231; **prova real em 01/01/2027:** missão
  `MISS-AUTO20-TESTE_GUIADO-001` (`interaction_mode=guided`,
  `question_policy=allow`, `question_auto_answer=off`) perguntou via
  `question` (“A34 pronto?”), recebeu resposta pela rota
  `/reply-question` do painel (`approvals.jsonl`,
  `action=reply_question`), executou `device-observe` e concluiu
  `COMPLETED` com outcome `success`; resultado
  `results/MISS-AUTO20-TESTE_GUIADO-001.md` (sha256 `0c3d497d…`) e
  relatório `docs/reports/2027-01-01-a34-guided-proof.md`.
- **Estado/próxima ação:** `concluído` em 01/01/2027 — pergunta/resposta
  ao vivo pelo painel e execução limitada ao device gate provadas em
  campo; Nível 2 segue fora.
- **Decisão de Guilherme:** Nível 1 aprovado; só você responde no painel
  local; Nível 2 fora; só o merge.

---

### AUTO-20 — Prova guiada no A34 (campo)

- **Tipo/prioridade:** automação/governança · P1
- **Valor:** fechar a prova de campo de AUTO-17/18/19 no A34 real:
  build debug/test APK, device gate (observar/instalar/instrumentado) e
  uma missão guiada com pergunta/resposta ao vivo pelo painel.
- **Risco:** teste em aparelho pessoal; mitigado pelo device gate
  (wrapper, APK debug, `safe-instrument.sh` com snapshot/rollback/IME,
  um aparelho conectado, lock, evidências fora do git) e pelo modo
  guiado (sem edição, `question_policy=allow`, `question_auto_answer=off`).
- **Dependências:** AUTO-17/18/19 (PR #231 mergeado); A34 conectado;
  autorização do mantenedor em 01/01/2027.
- **Paths prováveis:** `docs/operations/DEVICE_GATE.md`,
  `docs/operations/BACKLOG.md`, `docs/reports/2027-01-01-a34-guided-proof.md`.
- **Critério de aceite:** missão guiada `teste-guiado` gerada para este
  item, aprovada/enfileirada e despachada; worker usa `device-observe`
  (e `device-install`/`device-instrumented` se o mantenedor autorizar),
  faz ao menos uma pergunta via `question` e recebe resposta pelo painel;
  resultado final registra `DEVICE_RESULTS`, respostas e hashes/estado.
- **Evidência exigida:** JSON da proposta/fila/registro com
  `interaction_mode=guided`, transcrição pergunta/resposta, saída de
  `device-observe`, hashes dos APKs e logs do journal.
- **Estado/próxima ação:** `concluído` em 01/01/2027 — missão
  `MISS-AUTO20-TESTE_GUIADO-001` concluída; evidência e limitação de
  `device-install`/`device-instrumented` (versionCode 82 < 84) em
  `docs/reports/2027-01-01-a34-guided-proof.md`.
- **Decisão de Guilherme:** autorizado em 01/01/2027; só o merge.

---

## Decisões aguardando Guilherme

**Pendente em 31/12/2026 — limpeza operacional e migração de estado**
(auditoria `docs/reports/2026-12-31-cleanup-audit.md`):

- **Opções:** (a) autorizar só a Parte A do roteiro
  `docs/operations/AUTOMATION_CLOSING.md` (arquivar provas concluídas
  e gerar checkpoint — seguro e reversível); (b) autorizar também a
  Parte B (remover os 27 worktrees limpos com `git worktree remove`,
  decidir `backups/btwork/` ~1,4 GB, checkpoints ~9 MB e a cópia órfã
  `~/.local/share/better-talker/coord_panel.py`); (c) agendar a
  migração de estado para `projects/better-talker/` em janela própria
  (Apêndice A, com serviços parados, backup e rollback).
- **Recomendação:** executar (a) já; (b) e (c) em janela dedicada,
  com `PAUSED`/serviços parados, backup e autorização explícita —
  nunca por worker autônomo. Nada disso bloqueia a operação de um
  projeto nem a primeira missão real.
- **Consequência de adiar:** ~47,5 GB em worktrees/backups acumulados
  e layout multi-projeto só documental; o restante da automação segue
  normal.
- **Decisão de Guilherme:** pendente.

**Registros de 31/12/2026:** fechamento
formal da automação autorizado (AUTO-2…5, AUTO-7…11 concluídos,
mantida a ressalva “uma semana só em aprovações”; itens obsoletos
concluídos removidos da fila; AUTO-6/P57 adiado para depois do retorno ao app;
Corte 3 dos bonecos worker-1..N opcional). O bloco recomendado foi aprovado por
Guilherme e executado: PRs #91, #112, #113, #116, #119, #73 e #123
fechados sem perda (branches preservadas); #99 renumerado para D-017
(DEBUG FIRST) e #111 para D-018 (continuidade mensal), mergeados
nesta passada, com D-018 reconciliada com D-013/D-014. Testes físicos
retomado; eficiência do mentor será remedida após o BL-109; P56 fica
adiada até as fases da visão do aprovador estarem provadas. O
desligamento do workflow de status (`.github/workflows/roadmap-status.yml`)
aguarda push de Guilherme pelo Fedora com o patch preparado — até lá,
o workflow segue só manual (`workflow_dispatch`), sem gerar PR sozinho.
