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
| 1 | BL-101 leitura bíblica contextual sem esboço (#101) | correção | P1 | pronto |
| 2 | BL-093 parcial cancelada nunca elegível (#93) | TRUST | P1* | pronto |
| 3 | BL-096 elegibilidade de card / referente AI-09 (#96) | TRUST | P1* | pronto |
| 4 | BL-102 referente persistido validado por hash (#102) | TRUST | P1* | pronto |
| 5 | BL-090 ProviderSource, seam de testabilidade (#90) | correção | P1 | pronto |
| 6 | BL-109 captura de mic sem falso positivo (#109) | correção/UX | P1 | pronto |
| 7 | BL-115 feedback do ensaio acionável (#115) | UX | P2 | bloqueado (#109) |
| 8 | BL-021 referências clicáveis UX-REF-1 (issue #21) | evolução | P1 | pronto (discovery) |
| 9 | BL-117 roteamento/continuidade P-53 (issue #117) | automação | P2 | bloqueado (fases) |
| 10 | AUTO-2…5 fases 2–5 da visão do aprovador | automação | P2 | em-ciclo (fases 2–4 ligadas e provadas; fase 5 pendente) |

\* candidato a P0 se o diagnóstico confirmar exposição na main.

Decisões aguardando Guilherme: nenhuma (seção própria abaixo).

---

## Itens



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
- **Decisão de Guilherme:** autorizou em 29/12/2026 o teste no aparelho e o ciclo; merge segue com autorização expressa no painel.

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
- **Estado/próxima ação:** `em-ciclo` — Fases 2, 3 e 4 ligadas e
  provadas em campo em 27/12/2026 (BL-106 pela fila autônoma, merge
  do #145; coordenador pela receita no #146; publicador de PR no
  #147 publicando o #149 do BL-098, acompanhando o CI até
  `pronto_para_merge`, merge autorizado por Guilherme). Defeito de
  campo do publicador — não republicar correção de CI na mesma
  branch já publicada — corrigido em 28/12/2026: proposta com
  `source_mission_id` novo republica reusando o PR aberto. Fase 5
  (caixa/painel de aprovação com controles) é o próximo passo da
  automação. BL-101 encerrado em 28/12/2026 pelo ciclo autônomo
  (diagnóstico, implementação só-testes, revisão aprovada, PR #153
  mergeado com CI verde); defeito do coordenador que cortava o
  veredito do diagnóstico corrigido no #152 e P57 registrada no
  #154.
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
- **Estado/próxima ação:** `bloqueado` — registrar a direção agora;
  desenhar junto com a Fase 5, depois do BL-101.
- **Decisão de Guilherme:** desenho, cada aumento de autonomia e os
  merges.


### AUTO-7 — Retomada de missão MODEL_LIMITED e pool esgotado por resposta vazia

- **Tipo/prioridade:** automação · P2 (atrito de campo; sobe se
  repetir)
- **Valor:** em 29/12/2026, o diagnóstico do BL-093 bateu o teto de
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
- **Evidência:** reproduzir o caso BL-093 de 29/12/2026 em teste;
  prova em campo na próxima ocorrência real.
- **Estado/próxima ação:** `bloqueado` — registrar a lacuna agora;
  desenhar com a Fase 5.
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
- **Estado/próxima ação:** `bloqueado` — registrar agora; desenhar com
  a Fase 5.
- **Decisão de Guilherme:** desenho e merges.


### AUTO-9 — Rotação do pool ponderada por sucesso, não só por menor uso

- **Tipo/prioridade:** automação · P2 (atrito de campo repetido em
  29/12/2026)
- **Valor:** observação do mantenedor em 29/12/2026: os modelos do
  OpenCode Go não estavam sendo usados. Causa: a rotação escolhe por
  menor uso histórico dentro do tier de contexto; como os modelos
  `opencode/*` trabalharam nos dias 26–28/12, a fila passou a pegar
  modelos `openrouter/*` nunca usados — justamente os que limitaram
  com zero tokens repetidas vezes no diagnóstico e na revisão do
  BL-093. A avaliação integrada (D-014) hoje só escala ao pago; não
  ordena o pool gratuito por quem já provou que entrega.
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
- **Evidência:** reproduzir o caso BL-093 de 29/12/2026 em teste;
  prova em campo com ciclo completo sem pausa por limite.
- **Estado/próxima ação:** `bloqueado` — registrar agora; desenhar com
  a Fase 5.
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
- **Estado/próxima ação:** `pronto` — desenhar com o visual do painel
  da Fase 5.
- **Decisão de Guilherme:** desenho e merges.

---

### AUTO-11 — Agentes em paralelo: pool de trabalhadores com worktree por assento

- **Tipo/prioridade:** automação · P1 (pedido do mantenedor em
  29/12/2026: "penso poder ter vários agentes trabalhando em paralelo")
- **Valor:** hoje só existem os papéis A e B com WIP 1 por papel e todos
  na mesma árvore de arquivos; na prática, um ciclo por vez. Com pool
  de trabalhadores e worktree isolada por assento, itens independentes
  (ex.: BL-102, BL-090, BL-109) rodam ao mesmo tempo, cada um no seu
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
- **Estado/próxima ação:** `pronto` — desenho registrado em 29/12/2026;
  construir o corte 1 (worktree por assento) com autorização expressa.
- **Decisão de Guilherme:** desenho, número de assentos e merges.

---

## Decisões aguardando Guilherme

Nenhuma pendente em 26/12/2026. O bloco recomendado foi aprovado por
Guilherme e executado: PRs #91, #112, #113, #116, #119, #73 e #123
fechados sem perda (branches preservadas); #99 renumerado para D-017
(DEBUG FIRST) e #111 para D-018 (continuidade mensal), mergeados
nesta passada, com D-018 reconciliada com D-013/D-014. Testes físicos
do antigo #91 serão recriados menores sobre o BL-090 quando ele for
retomado; eficiência do mentor será remedida após o BL-109; P56 fica
adiada até as fases da visão do aprovador estarem provadas. O
desligamento do workflow de status (`.github/workflows/roadmap-status.yml`)
aguarda push de Guilherme pelo Fedora com o patch preparado — até lá,
o workflow segue só manual (`workflow_dispatch`), sem gerar PR sozinho.
