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
| 1 | BL-106 mensagem de provider indisponível (#106) | correção | P1 | pronto |
| 2 | BL-098 leitura bíblica no assistente global (#98) | correção | P1 | pronto |
| 3 | BL-101 leitura bíblica contextual sem esboço (#101) | correção | P1 | pronto |
| 4 | BL-093 parcial cancelada nunca elegível (#93) | TRUST | P1* | pronto |
| 5 | BL-096 elegibilidade de card / referente AI-09 (#96) | TRUST | P1* | pronto |
| 6 | BL-102 referente persistido validado por hash (#102) | TRUST | P1* | pronto |
| 7 | BL-090 ProviderSource, seam de testabilidade (#90) | correção | P1 | pronto |
| 8 | BL-109 captura de mic sem falso positivo (#109) | correção/UX | P1 | pronto |
| 9 | BL-115 feedback do ensaio acionável (#115) | UX | P2 | bloqueado (#109) |
| 10 | BL-021 referências clicáveis UX-REF-1 (issue #21) | evolução | P1 | pronto (discovery) |
| 11 | BL-117 roteamento/continuidade P-53 (issue #117) | automação | P2 | bloqueado (fases) |
| 12 | AUTO-2…5 fases 2–5 da visão do aprovador | automação | P2 | bloqueado (sequencial) |

\* candidato a P0 se o diagnóstico confirmar exposição na main.

Decisões aguardando Guilherme: BL-091, BL-112, BL-113+116, BL-119,
BL-099, BL-111, BL-073, BL-123 (seção própria abaixo).

---

## Itens

### BL-106 — Mensagem coerente quando provider indisponível (PR #106)

- **Tipo/prioridade:** correção · P1
- **Valor:** sem chave/provider indisponível, "Explique João 17:17"
  respondia "vincule um esboço" mesmo com esboço vinculado — mensagem
  errada sobre a causa real, no caminho crítico do Mentor.
- **Risco:** médio. O PR é a pilha inteira (+6.809/−139, 64 arquivos,
  33 commits sobre base antiga); o delta útil é o commit de topo
  `c1e2243` (+258/−3, 3 arquivos, incluindo teste físico). Extrair só
  ele; a pilha contém itens vivos próprios (#93/#96/#98/#101) que não
  podem entrar de carona nem ser duplicados.
- **Dependências:** nenhuma. Conferir sobreposição com BL-098/BL-101
  (mesma família de gate errado) no diagnóstico.
- **Paths prováveis:** `ui/copilot/CopilotViewModel.kt` (leitura por
  faixa), teste unitário novo equivalente ao `P36ProviderMessageTest`;
  teste físico só se autorizado.
- **Critério de aceite:** provider indisponível produz mensagem da
  causa real; pergunta que não depende de esboço não exige esboço;
  regressão coberta por teste que falha sem a correção.
- **Evidência:** diagnóstico com escopo fechado, diff × delta,
  revisão independente, CI verde no HEAD exato.
- **Estado/próxima ação:** `pronto` — diagnóstico do delta de topo
  contra a main atual.
- **Decisão de Guilherme:** só o merge.

### BL-098 — Leitura bíblica determinística no assistente global (PR #98)

- **Tipo/prioridade:** correção · P1
- **Valor:** "Leia João 17:17" no assistente global caía no chat
  genérico por falta de intenção de leitura determinística.
- **Risco:** médio — mexe no roteador global alterado pelo #136
  (comandos de voz); conferir sobreposição é parte do diagnóstico.
  Delta contra a base da pilha: +262/−0, 5 arquivos.
- **Dependências:** nenhuma; executar junto da família BL-101/BL-106
  conferindo redundância entre os três.
- **Paths prováveis:** `ui/assistant/GlobalAssistantViewModel.kt`,
  `GlobalBibleRead.kt`, `GlobalIntentRouter.kt` e testes.
- **Critério de aceite:** leitura determinística responde do acervo
  local sem provider e sem esboço; comandos globais do #136 sem
  regressão (negações e anti-interceptação preservados).
- **Evidência:** diagnóstico, testes do roteador, revisão
  independente, CI verde.
- **Estado/próxima ação:** `pronto` — diagnóstico com sobreposição
  ao #136 mapeada.
- **Decisão de Guilherme:** só o merge.

### BL-101 — Leitura bíblica contextual não depende de esboço (PR #101)

- **Tipo/prioridade:** correção · P1
- **Valor:** "Leia João 17:17" no chat da nota exigia esboço mesmo com
  TNM indexada; causa é ordem de guard em
  `CopilotViewModel.answerAsk()`.
- **Risco:** médio pelo arquivo (11,5 mil linhas; diagnóstico caro se
  explorar — escopo fechado e leitura por faixa obrigatórios). Delta
  contra a base: +162/−1, 3 arquivos.
- **Dependências:** nenhuma; família BL-098/BL-106.
- **Paths prováveis:** `ui/copilot/CopilotViewModel.kt` (faixa do
  guard), testes `BibleContextOutline*` equivalentes.
- **Critério de aceite:** leitura direta no chat da nota funciona sem
  esboço vinculado; guard de esboço continua valendo onde a pergunta
  depende dele, com teste negativo.
- **Evidência:** diagnóstico por faixa, testes fail-first, revisão
  independente, CI verde.
- **Estado/próxima ação:** `pronto` — diagnóstico fechado na faixa do
  guard.
- **Decisão de Guilherme:** só o merge.

### BL-093 — Parcial cancelada nunca é elegível (PR #93)

- **Tipo/prioridade:** TRUST · P1, candidato a P0
- **Valor:** parcial cancelada continuava elegível e "insira isso"
  podia inserir parcial cancelada ou resposta anterior — autoria/
  consentimento em risco.
- **Risco:** alto (TRUST). Delta contra a base: +180/−39, 5 arquivos;
  empilhado sobre o #92 por acidente de base, não por dependência.
- **Dependências:** nenhuma.
- **Paths prováveis:** `data/copilot/DeliveryProvenance.kt`,
  `TurnUiState.kt`, `ui/copilot/CopilotViewModel.kt`, teste
  `CancelledEligibilityTest` equivalente.
- **Critério de aceite:** toda parcial cancelada nasce
  `rejected=true` e nenhum caminho de inserção a alcança; prova
  negativa falha sem a correção.
- **Evidência:** template TRUST completo, revisão independente.
- **Estado/próxima ação:** `pronto` — diagnóstico confirma exposição
  na main (se confirmar, vira P0 e salta a fila).
- **Decisão de Guilherme:** só o merge, salvo mudança de política.

### BL-096 — Elegibilidade de card e referente AI-09 (PR #96)

- **Tipo/prioridade:** TRUST · P1, candidato a P0
- **Valor:** `usableForFinalUse` comparava payload integral contra
  texto extraído e esvaziava `eligibleCardCopyText`; correção usa
  representação canônica mantendo hash/identidade/cancelado/
  adulteração verificados, e `applyCard` bloqueia canceladas.
- **Risco:** alto (TRUST). Delta contra a base: +132/−6, 6 arquivos
  (inclui teste físico; extrair o núcleo unitário).
- **Dependências:** nenhuma; um TRUST por vez.
- **Paths prováveis:** `data/copilot/DeliveryContent.kt`,
  `DeliveryProvenance.kt`, `ui/copilot/CopilotViewModel.kt`, teste
  `P16CardReferentTest` equivalente.
- **Critério de aceite:** card elegível copia o texto canônico; card
  cancelado/adulterado nunca aplica; provas negativas dos dois lados.
- **Evidência:** template TRUST completo, revisão independente.
- **Estado/próxima ação:** `pronto` — após BL-093 ou em paralelo com
  revisor distinto, nunca dois TRUST no mesmo ciclo.
- **Decisão de Guilherme:** só o merge, salvo mudança de política.

### BL-102 — Referente AI-09 rederivado e validado por hash (PR #102)

- **Tipo/prioridade:** TRUST · P1, candidato a P0
- **Valor:** referente rederivado do payload persistido e validado
  contra o hash da proveniência — proveniência, não cosmética. Não
  fechar sem reaplicar: perder isso reabre o defeito.
- **Risco:** alto (TRUST). Delta contra a base: +101/−7, 4 arquivos.
- **Dependências:** nenhuma; um TRUST por vez.
- **Paths prováveis:** `ui/copilot/CopilotViewModel.kt`, teste
  `P21_1ImmediateReferentTest` equivalente.
- **Critério de aceite:** referente restaurado só é aceito com hash
  conferindo; divergência falha segura e é dita como tal.
- **Evidência:** template TRUST completo, revisão independente.
- **Estado/próxima ação:** `pronto` — na sequência dos TRUST.
- **Decisão de Guilherme:** só o merge, salvo mudança de política.

### BL-090 — ProviderSource: seam de testabilidade (PR #90)

- **Tipo/prioridade:** correção (testabilidade) · P1
- **Valor:** seam mínima de injeção (44 call sites, fake só em teste,
  nenhum fake na distribuição); pré-requisito limpo para testes
  instrumentados sem tocar em TRUST. Destrava BL-091 se ele for
  recriado menor.
- **Risco:** médio — intersecta `GlobalAssistantViewModel.kt`
  (alterado pelo #136) e `CopilotViewModel.kt`; equivalência com
  `ProviderFactory` precisa ser reconferida no HEAD atual. Delta:
  +237/−44, 5 arquivos, base main antiga.
- **Dependências:** nenhuma.
- **Paths prováveis:** `data/llm/ProviderSource.kt`,
  `ui/assistant/GlobalAssistantViewModel.kt`,
  `ui/copilot/CopilotViewModel.kt`, `ProviderSourceTest`.
- **Critério de aceite:** comportamento idêntico com provider real;
  fake impossível em build de distribuição; testes existentes verdes.
- **Evidência:** diagnóstico de equivalência, revisão independente,
  CI verde.
- **Estado/próxima ação:** `pronto` — diagnóstico de equivalência
  contra a main atual.
- **Decisão de Guilherme:** só o merge.

### BL-109 — Captura de mic sem falso positivo (PR #109)

- **Tipo/prioridade:** correção/UX · P1
- **Valor:** captura silenciada/revogada (appops) deixava a UI em
  "Ouvindo… 00:00" sem mensagem acionável; a versão P40-C substitui o
  guard rejeitado por evidência positiva. Treino/Palco é caminho
  crítico do beta.
- **Risco:** alto pelo tamanho e pela validação física. Delta contra
  a base: +3.421/−119, 30 arquivos (Stage/SpeechCoach/métricas).
  Item de produto mais pesado da fila; não mergear sem validação
  física autorizada.
- **Dependências:** nenhuma para o diagnóstico; validação no A34
  depende de autorização específica de Guilherme. Destrava BL-115.
- **Paths prováveis:** `data/voice/*`, `domain/coach/*`,
  `ui/stage/*` e testes correspondentes.
- **Critério de aceite:** mic indisponível produz estado honesto e
  acionável, nunca "ouvindo" falso; regressões de voz/Stage verdes;
  roteiro físico executado ou declarado não executado.
- **Evidência:** diagnóstico de extração do delta P39-C/P40-C,
  revisão independente, CI verde, validação física quando autorizada.
- **Estado/próxima ação:** `pronto` para diagnóstico de extração;
  implementação só com plano de fatiamento se o delta não couber num
  ciclo revisável.
- **Decisão de Guilherme:** autorização de dispositivo e merge.

### BL-115 — Feedback do ensaio em blocos acionáveis (PR #115)

- **Tipo/prioridade:** UX · P2
- **Valor:** feedback do ensaio em 4 blocos acionáveis para leigos,
  sem inventar métrica quando a transcrição não é confiável.
- **Risco:** médio. Delta contra o #109: +503/−202, 6 arquivos.
- **Dependências:** baseline do BL-109 (conferir conflito em Stage);
  reaplicar sobre a main após o #109, ou independente dele se o
  diagnóstico provar que não depende.
- **Paths prováveis:** `domain/coach/SpeechCoach.kt`, `ui/stage/*`,
  testes correspondentes.
- **Critério de aceite:** blocos acionáveis sem métrica inventada;
  transcrição não confiável é dita como tal.
- **Evidência:** template UX, revisão independente, CI verde.
- **Estado/próxima ação:** `bloqueado` — aguardando BL-109.
- **Decisão de Guilherme:** só o merge.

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
- **Estado/próxima ação:** `pronto` para discovery somente leitura.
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
- **Estado/próxima ação:** `bloqueado` — observação da Fase 1; depois
  decisão de Guilherme para ligar a Fase 2.
- **Decisão de Guilherme:** cada aumento de autonomia e os merges.

---

## Decisões aguardando Guilherme

Cada item: opções, recomendação e consequência de adiar. Sem decisão,
o item não anda e não bloqueia o restante da fila.

### BL-091 — Pacote de testes físicos ProviderSource/AI-09/CAS (PR #91)

- **Tipo/prioridade:** decisão · P2 · **Estado:** `aguardando-decisão`
- **Contexto:** composição #90 + testes físicos + fechamento P9.2,
  delta contra o #90 de +2.538 em 16 arquivos sobre base antiga.
- **Opções:** (a) fechar e recriar só os testes que faltam, menores,
  sobre o BL-090 retomado — **recomendado**; (b) retomar o pacote
  rebaseado, pagando revisão inteira de pacote velho.
- **Adiar:** PR aberto cobrando contexto; nenhum defeito de produto
  depende dele.
- **Próxima ação após decisão:** (a) fechar com comentário e semear
  item de testes sobre BL-090; (b) ciclo pelo template de correção.

### BL-112 — Walkie volta a ouvir sozinho após TTS (PR #112)

- **Tipo/prioridade:** decisão de produto · P2 ·
  **Estado:** `aguardando-decisão`
- **Contexto:** turno conversacional no PTT com guard anti-eco de
  700 ms; delta +495/−15, 10 arquivos. Não é defeito: é comportamento
  de UX com risco de eco/falso positivo em ambiente real.
- **Opções:** (a) retomar atrás de flag e testar fisicamente no A34;
  (b) fechar e manter PTT manual — **recomendado salvo se Guilherme
  sente falta no uso real**.
- **Adiar:** decisão de uso real continua aberta; código envelhece
  sobre base antiga (514 commits atrás).
- **Próxima ação após decisão:** (a) template UX com validação
  física autorizada; (b) fechamento sem perda.

### BL-113+116 — Pacote "eficiência do mentor" (PRs #113 e #116)

- **Tipo/prioridade:** decisão · P2 · **Estado:** `aguardando-decisão`
- **Contexto:** #113 memória seletiva de decisões + métricas
  (+685/−3, 7 arquivos); #116 benchmark canônico test-only sem
  consumidor produtivo (+324, 4 arquivos sobre o #109) e propõe
  superseder arquiteturalmente o #113 pela memória canônica do #109.
- **Opções:** (a) fechar os dois e medir de novo depois do BL-109,
  sobre a arquitetura final — **recomendado**; (b) pacote vira missão
  própria após BL-109, com baseline registrada.
- **Adiar:** duas arquiteturas de memória concorrentes na fila;
  benchmark medindo arquitetura que ainda pode mudar.
- **Próxima ação após decisão:** (a) fechamento sem perda dos dois;
  (b) item novo semeado após BL-109.

### BL-119 — P56 Governança Inteligente de Engenharia (PR #119)

- **Tipo/prioridade:** decisão de governança · P3 ·
  **Estado:** `aguardando-decisão`
- **Contexto:** proposta de 10/12/2026 (+37, só `ROADMAP.md`); o
  próprio PR diz que nenhuma execução da P56 está autorizada por ele.
- **Opções:** (a) fechar/adiar até as fases da visão do aprovador
  estarem provadas — **recomendado**; (b) mergear como registro de
  intenção, com a P56 explicitamente atrás das fases.
- **Adiar:** mais uma fase para todo agente ler, sem execução
  autorizada; contradiz em espírito "não construir a próxima camada
  antes de provar a atual".
- **Próxima ação após decisão:** (a) fechamento sem perda; (b) merge
  documental com autorização expressa.

### BL-099 — Oficializar DEBUG FIRST (PR #99)

- **Tipo/prioridade:** decisão de governança · P2 ·
  **Estado:** `aguardando-decisão`
- **Contexto:** único PR não-draft da fila antiga além do automático;
  só docs (+41/−1), registra a decisão como **D-010**, número já usado
  na main pela política Open Source. Exige renumeração para o próximo
  D livre e conferência de conflito em `DECISIONS.md` antes do merge.
- **Opções:** (a) renumerar e mergear — **recomendado**, é o merge
  mais barato da fila e a decisão já foi tomada em 29/11/2026;
  (b) fechar se DEBUG FIRST não vale mais.
- **Adiar:** decisão tomada sem registro vigente; agentes seguem sem
  saber se DEBUG FIRST é regra.
- **Próxima ação após decisão:** (a) ciclo documental curto +
  autorização de merge; (b) fechamento sem perda.

### BL-111 — Continuidade mensal e Free First adaptativo (PR #111)

- **Tipo/prioridade:** decisão de governança · P2 ·
  **Estado:** `aguardando-decisão`
- **Contexto:** registra D-011 (continuidade mensal, reserva de 20%,
  telemetria) em `DECISIONS.md`/`ROADMAP.md` (+72, 2 arquivos);
  conferir numeração contra D-010/D-012 e contra o BL-099.
- **Opções:** (a) mergear junto do BL-099 numa passada só de
  renumeração, se D-011 continua valendo — **recomendado**;
  (b) fechar se a política foi superada por D-013/D-014.
- **Adiar:** decisão de custo sem registro; risco de agente aplicar
  política velha.
- **Próxima ação após decisão:** conforme BL-099.

### BL-073 — Inventário read-only de worktrees (PR #73)

- **Tipo/prioridade:** decisão · P3 · **Estado:** `aguardando-decisão`
- **Contexto:** política de retenção + inventário determinístico
  (+2.446, 3 arquivos), read-only, risco baixo; contra: tamanho para
  inventariar o que `git worktree list` já mostra.
- **Opções:** (a) retomar enxuto, só inventário; (b) fechar e resolver
  com script curto quando a dor aparecer — **recomendado**.
- **Adiar:** PR aberto desde 27/11/2026 cobrando contexto.
- **Próxima ação após decisão:** (a) ciclo de automação enxuto;
  (b) fechamento sem perda.

### BL-123 — Relatório automático de progresso do roadmap (PR #123)

- **Tipo/prioridade:** decisão/housekeeping · P3 ·
  **Estado:** `aguardando-decisão`
- **Contexto:** PR do `github-actions[bot]` (26/12/2026) atualizando
  `docs/ROADMAP_STATUS.md` (+100/−3), gerado pelo workflow de status
  que a triagem recomendou desligar por criar verdade paralela. Com
  este backlog como fonte única e o reconciliador somente leitura, o
  relatório automático perde a função.
- **Opções:** (a) fechar o PR e desligar o workflow que o gera —
  **recomendado**; (b) mergear o relatório como snapshot datado.
- **Adiar:** o workflow pode gerar novos PRs de status concorrendo com
  o backlog.
- **Próxima ação após decisão:** (a) fechamento + missão curta de
  desligar o workflow (alteração em `.github/workflows/` exige push
  de Guilherme pelo Fedora); (b) merge documental autorizado.
