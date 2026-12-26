# Better Talker — Registro de decisões (DECISIONS)

- **Criação:** 24/11/2026 — direção da coordenação (COORD-02/P1), sob autoridade do mantenedor.
- **Revisão:** 24/11/2026 — correções focais F1–F5 (COORD-02/P2); entradas D-001–D-003 preservadas intactas (append-only).
- **Estado de publicação:** proposta em PR Draft; vigência após revisão e merge expressamente autorizados.

> Registro incremental, **somente acréscimo**, de decisões técnicas e operacionais da coordenação do Better Talker. Não substitui fontes primárias: corpos de PR, [TEAM_COORDINATION.md](TEAM_COORDINATION.md), [DELIVERY_POLICY.md](DELIVERY_POLICY.md) e [ACTIVE_TASKS.md](ACTIVE_TASKS.md) continuam sendo a origem das decisões ali registradas. Decisões anteriores à criação deste registro **não são recriadas aqui** — são referenciadas onde ocorreram. Inferências não são convertidas em fatos.

## Regras do registro

1. Toda entrada cita a **evidência primária** que a autorizou (direcionamento, PR, documento datado com SHA).
2. Campos obrigatórios: identificador, data, contexto, decisão, fundamentação, alternativas consideradas, evidências, escopo, autoridade responsável, estado, condições para revisão.
3. Estados possíveis: `PROPOSTA` · `VIGENTE` · `SUPERSEDED` · `REVOGADA` · `SUSPENSA`.
4. Revisão/superação não apaga histórico: a nova entrada referencia a anterior.
5. Datas em UTC; SHAs completos quando relevantes; autoridade sempre identificada; sem dados sensíveis.
6. O registro cobre **decisões relevantes e mudanças de autoridade**; consultas, mensagens e eventos de sessão de rotina pertencem aos checkpoints e ao ledger operacional da missão, não a este arquivo (D-006).

## Índice

| ID | Data (UTC) | Resumo | Estado |
| --- | --- | --- | --- |
| D-001 | 2026-11-24 | Aprovação do discovery COORD-01 e direção incremental via API local | VIGENTE |
| D-002 | 2026-11-24 | Criação da governança documental do coordenador | PROPOSTA (este PR) |
| D-003 | 2026-11-24 | Estratégia inicial de modelos e franquia OpenCode Go | SUPERSEDED (D-007) |
| D-004 | 2026-11-24 | Contrato real de prevenção de duplicidade e recuperação (F1) | PROPOSTA |
| D-005 | 2026-11-24 | Modos de coordenação SHADOW / ASSISTED / DELEGATED (F2) | PROPOSTA |
| D-006 | 2026-11-24 | Autorização proporcional e contrato de delegação operacional (F3) | PROPOSTA |
| D-007 | 2026-11-24 | Estratégia de modelos e custos — três categorias (F4) | PROPOSTA (substitui D-003) |
| D-008 | 2026-11-24 | Permissões efetivas: política × configuração × controle testado (F5) | PROPOSTA |
| D-009 | 2026-11-24 | Estratégia Free First de coordenação; identidade ≠ modelo (evolução de D-007) | PROPOSTA |
| D-012 | 2026-12-07 | Reaproveitamento seletivo de soluções Open Source na automação | PROPOSTA |
| D-013 | 2026-12-26 | Pool de modelos gratuitos com rotação (Free First) | PROPOSTA |
| D-014 | 2026-12-26 | Modelos pagos do OpenCode Go com critério e avaliação integrada (evolução de D-007/D-009/D-013) | PROPOSTA |
| D-015 | 2026-12-26 | Coordenador único de despacho e QA por risco em lista fechada (P1.6) | PROPOSTA |
| D-016 | 2026-12-26 | Visão do aprovador: mantenedor autoriza merges e decisões importantes, agentes operam | PROPOSTA |

---

## D-001 — Aprovação do discovery COORD-01 e direção de orquestração

- **Data:** 24/11/2026 · **Autoridade:** mantenedor, por direção da coordenação humana · **Estado:** VIGENTE
- **Contexto:** o relatório de discovery COORD-01/P0 (24/11/2026) mapeou o ambiente OpenCode local (v2.3.2, API HTTP em `127.0.0.1`, sessões A–E em modelos gratuitos), o estado do repositório e a documentação de governança, e comparou três alternativas de orquestração.
- **Decisão:** o discovery foi **aprovado com ressalvas**; a **arquitetura incremental baseada na API/SDK local do OpenCode** foi aceita como direção técnica, **preservando integralmente as cinco sessões independentes A–E**; o escopo é exclusivamente o Better Talker; a coordenação operacional permanece com o ChatGPT e o mantenedor; o Agente S **não** está autorizado a distribuir missões aos agentes.
- **Fundamentação:** preserva a equipe, as worktrees e os fluxos existentes; elimina gradualmente a dependência de assinatura externa; adota o caminho de menor risco (somente leitura primeiro; escrita apenas documental e, depois, despachos mediante autorização registrada).
- **Alternativas consideradas:** coordenação manual pura com documentação persistente (mantida como piso); coordenação nativa por agentes/subagentes OpenCode (rejeitada nesta fase por reestruturar a equipe e multiplicar consumo).
- **Evidências:** direcionamento COORD-02/P1 §0 ("COORD-01/P0 aprovado com ressalvas"); relatório COORD-01 (24/11/2026); [TEAM_COORDINATION.md](TEAM_COORDINATION.md) integrado via PR #46 (23/11/2026).
- **Escopo:** coordenação técnica do Better Talker; nenhuma alteração de produto.
- **Condições para revisão:** transição autorizada de despacho de missões; contramandamento do mantenedor; revisão da arquitetura em ciclos subsequentes.

## D-002 — Criação da governança documental do coordenador

- **Data:** 24/11/2026 · **Autoridade:** direção da coordenação (COORD-02/P1); publicação sujeita ao mantenedor · **Estado:** PROPOSTA (este PR)
- **Contexto:** a coordenação exige que o supervisor possa assumir futuramente suas responsabilidades, sobreviver à troca de modelos e recuperar contexto sem depender do histórico do ChatGPT. O discovery COORD-01 verificou que a documentação existente cobre a equipe ([TEAM_COORDINATION.md](TEAM_COORDINATION.md), [ACTIVE_TASKS.md](ACTIVE_TASKS.md), [DELIVERY_POLICY.md](DELIVERY_POLICY.md)) e o status factual ([ROADMAP_STATUS.md](ROADMAP_STATUS.md)), mas **não** o papel do coordenador nem um registro de decisões.
- **Decisão:** criar `docs/COORDINATOR.md` (carta do Agente S: autoridade, limites, distribuição de tarefas, checkpoint, ameaças, custos, recuperação, troca de modelo, suspensão emergencial) e este registro `docs/DECISIONS.md`, em branch exclusiva `docs/coord-supervisor-governance` a partir de `main@b963b936e33a61c5283a49b79b6ae77032d1e8a1`, publicados como **PR Draft** para revisão. **Sem** criação de `AGENTS.md` nesta rodada; **sem** edição de `ACTIVE_TASKS.md`; **sem** duplicar ou contradizer os documentos vigentes; **sem** alterar o PR #10.
- **Fundamentação:** preenche exclusivamente as lacunas verificadas, com o menor escopo documental possível, subordinado aos documentos integrados e revisável antes do merge.
- **Alternativas consideradas:** estrutura `docs/coordination/` completa (rejeitada: duplicaria TEAM_COORDINATION/ACTIVE_TASKS/ROADMAP_STATUS e os drafts do PR #10); aguardar a ferramenta de orquestração pronta (rejeitada: a carta de limites deve existir antes do uso da ferramenta).
- **Evidências:** escopo autorizado no direcionamento COORD-02/P1 §4 e §8; proibições §8; verificação de disponibilidade da branch e da worktree (sem conflito) em 24/11; ausência de `COORDINATOR.md`/`DECISIONS.md` na main verificada em 24/11; versões vigentes de TEAM_COORDINATION/ACTIVE_TASKS (R06)/DELIVERY_POLICY/ROADMAP_STATUS conferidas na main antes da redação.
- **Escopo:** exclusivamente documental; dois arquivos novos; nenhuma alteração funcional.
- **Condições para revisão:** aprovação editorial do mantenedor; revisão independente por um agente (sugestão: D ou E, conforme [TEAM_COORDINATION.md](TEAM_COORDINATION.md) §4) quanto a conflito com documentos vigentes; merge apenas com autorização explícita; reconciliação com o PR #10 antes de qualquer consolidação futura.

## D-003 — Estratégia inicial de modelos e franquia OpenCode Go

- **Data:** 24/11/2026 · **Autoridade:** proposta do Agente S (COORD-02 §7) para deliberação do mantenedor · **Estado:** PROPOSTA
- **Contexto:** a missão exige governança de consumo sem custo adicional à assinatura OpenCode Go. A cota consumida da franquia **não é observável localmente** (`GET /api/experimental/usage/limits` → `data: null` em 24/11) e o campo `cost` das sessões exibiu 0 para todos os agentes — valor registrado que **não prova ausência de consumo**.
- **Decisão (proposta):** (1) modelos gratuitos como primeira escolha das sessões A–E — `opencode/hy4-flash-free` (padrão observado) com `opencode/deepseek-v4.1-flash-free` como fallback; (2) `opencode-go/glm-5.3` para o coordenador **em avaliação** (qualidade das consolidações × custo nominal US$ 1,40/4,40 por 1M tokens entrada/saída), com alternativa gratuita se desfavorável; (3) modelos premium somente por necessidade registrada e autorização explícita; (4) métrica da coordenação = tokens por sessão via `GET /api/session`, coletada no checkpoint; (5) nenhum custo adicional, nenhum modelo de sessão existente alterado por iniciativa do coordenador.
- **Fundamentação:** todas as sessões A–E já operam em modelos gratuitos (observado em 24/11); tokens são o único proxy de consumo disponível localmente; a proposta não altera o estado atual das sessões.
- **Alternativas consideradas:** medir consumo pelo campo `cost` (rejeitada: não confiável); manter GLM-5.3 sem avaliação (rejeitada: custo nominal superior sem critério); migrar imediatamente as sessões para DeepSeek Flash gratuito (rejeitada: exige autorização e alteraria sessões ativas — proibido nesta rodada).
- **Evidências:** catálogo de modelos consultado via API em 24/11 (41 modelos correntes: 26 OpenCode Go + 10 OpenCode + 5 Groq; 48 incluindo versões anteriores; 10 modelos gratuitos no provedor OpenCode, incluindo `deepseek-v4.1-flash-free` e `hy4-flash-free`); campo `model` das sessões A–E verificado em 24/11 22:49Z (`hy4-flash-free`, `big-pickle`); `usage/limits` nulo.
- **Escopo:** política de consumo da coordenação; sem alteração de configuração ou de sessões nesta rodada.
- **Condições para revisão:** deliberação do mantenedor; baseline de tokens coletada nos primeiros ciclos de checkpoint; disponibilidade futura de endpoint de uso.

## D-004 — Contrato real de prevenção de duplicidade e recuperação (F1)

- **Data:** 24/11/2026 · **Autoridade:** direção da coordenação (COORD-02/P2 §2), sob autoridade do mantenedor · **Estado:** PROPOSTA
- **Contexto:** a carta P1 afirmava que "o ID da missão no texto do prompt garante idempotência verificável". A auditoria independente apontou que um identificador permite correlação e detecção de duplicidade, mas **não impede automaticamente duas execuções da mesma missão**.
- **Decisão:** corrigir o contrato documental (§6.1 da carta): ID de missão único e imutável; registro persistente anterior ao despacho; identidade da sessão e da instância de serviço; hash ou identidade estável do payload; ciclo de vida `PROPOSED → AUTHORIZED → DISPATCHING → DELIVERED → RUNNING → COMPLETED | FAILED | UNKNOWN` (ou equivalentes justificados); timeout definido antes do despacho; reconciliação após reinício por consulta a mensagens e inbox; bloqueio de reenvio quando o resultado da entrega for desconhecido; ausência de garantia *exactly-once* sem suporte técnico comprovado. Nenhuma implementação de código nesta rodada; não se presume suporte a chaves de idempotência na API OpenCode.
- **Fundamentação:** idempotência é propriedade de sistema, não convenção de texto; o contrato torna a prevenção auditável e a recuperação determinística, distinguindo entregue, executado e desconhecido.
- **Alternativas consideradas:** manter a afirmação original (rejeitada: promessa sem prova); exigir *exactly-once* imediato (rejeitada: sem suporte técnico comprovado).
- **Evidências:** direcionamento COORD-02/P2 §2 (F1); auditoria independente do diff do PR #55 pela coordenação; COORDINATOR.md §6/§12/§14 na versão P1 (HEAD `23d4b2d82eab59853c77ba63dac7077932a29a46`).
- **Escopo:** exclusivamente documental; sem código, sem configuração, sem armazenamento novo.
- **Condições para revisão:** implementação futura do ledger e dos controles; prova de suporte (ou não) a chaves de idempotência na API; auditoria independente do contrato.

## D-005 — Modos de coordenação SHADOW, ASSISTED e DELEGATED (F2)

- **Data:** 24/11/2026 · **Autoridade:** direção da coordenação (COORD-02/P2 §3), sob autoridade do mantenedor · **Estado:** PROPOSTA (SHADOW descreve o estado atual; nenhum modo novo entra em vigor por este PR)
- **Contexto:** a hierarquia P1 era adequada ao período de transição, mas não devia constituir dependência permanente do ChatGPT.
- **Decisão:** formalizar três modos (§2.1 da carta): **SHADOW** — ChatGPT e mantenedor exercem a coordenação operacional; Agente S observa, verifica e propõe; despacho não autorizado. **ASSISTED** — Agente S executa despachos específicos previamente autorizados, sob supervisão humana e limites estritos de escopo. **DELEGATED** — somente após certificação e autorização explícita do mantenedor; Agente S assume a coordenação operacional dentro de escopos delegados, podendo organizar e distribuir missões elegíveis sem aprovação individual do ChatGPT; ChatGPT torna-se consultor e auditor opcional; mantenedor conserva a autoridade final. A transição entre modos exige decisão registrada do mantenedor.
- **Fundamentação:** elimina a dependência permanente de assinatura externa sem salto de risco; cada modo tem pré-condições verificáveis e o mantenedor mantém autoridade final em todos.
- **Alternativas consideradas:** dependência permanente do ChatGPT (rejeitada: contraria o objetivo de independência); salto direto para DELEGATED (rejeitada: sem certificação prévia nem contrato de delegação).
- **Evidências:** direcionamento COORD-02/P2 §3 (F2); parecer P2 §0 (avaliação favorável com correções focais pendentes).
- **Escopo:** documental; nenhuma autorização de despacho concedida; nenhuma mudança de modo efetivada.
- **Condições para revisão:** decisão do mantenedor sobre piloto ASSISTED; certificação para DELEGATED; contramandamento.

## D-006 — Autorização proporcional e contrato de delegação operacional (F3)

- **Data:** 24/11/2026 · **Autoridade:** direção da coordenação (COORD-02/P2 §4), sob autoridade do mantenedor · **Estado:** PROPOSTA
- **Contexto:** a carta P1 exigia registro em DECISIONS.md para toda transição relevante, o que poderia burocratizar despachos rotineiros futuros e inflar o registro com eventos de rotina.
- **Decisão:** distinguir cinco categorias (§10 da carta): ações críticas (autorização específica do mantenedor); autorizações operacionais delegadas (contrato §10.1); decisões estratégicas e mudanças de autoridade (DECISIONS.md); missões e despachos (ledger operacional + checkpoints, **sem PR documental por despacho**); checkpoints e telemetria de rotina (sem autorização adicional). DECISIONS.md registra decisões relevantes e mudanças de autoridade — não cada consulta, mensagem ou evento de sessão. Definir contrato de delegação com: escopo, agentes elegíveis, tipos de tarefa permitidos, limites de custo, limites temporais ou condições de encerramento, operações proibidas, critérios de suspensão, autoridade concedente e procedimento de revogação. A existência do contrato não autoriza nenhuma ação nesta fase; nenhum armazenamento novo é criado nesta rodada.
- **Fundamentação:** controle proporcional ao risco; o mantenedor delega escopos delimitados sem perder autoridade crítica nem capacidade de revogação imediata.
- **Alternativas consideradas:** autorização individual por despacho para sempre (rejeitada: burocracia excessiva); delegação irrestrita (rejeitada: perda de controle e de rastreabilidade).
- **Evidências:** direcionamento COORD-02/P2 §4 (F3).
- **Escopo:** documental; nenhum contrato de delegação concedido até a presente data.
- **Condições para revisão:** concessão do primeiro contrato pelo mantenedor; revisão após o primeiro ciclo delegado; revogação a qualquer tempo.

## D-007 — Estratégia de modelos e custos: três categorias (F4; substitui D-003)

- **Data:** 24/11/2026 · **Autoridade:** estratégia estabelecida pelo mantenedor, formalizada pela direção COORD-02/P2 §5 · **Estado:** PROPOSTA (substitui D-003; D-003 preservado intacto)
- **Contexto:** D-003 tratava "gratuito" e "sem custo adicional" como equivalentes, não distinguia modelo incluído na franquia OpenCode Go de consumo extraordinário e não previa o fallback DeepSeek Flash na variante Go.
- **Decisão:** preservar a estratégia de utilização estabelecida pelo mantenedor: agentes A–E com modelos gratuitos como primeira opção; ao atingirem limites ou houver indisponibilidade, **DeepSeek Flash como fallback, inclusive a variante OpenCode Go quando disponível e autorizada**; GLM-5.3 como coordenador em avaliação; modelos premium adicionais apenas em uso excepcional e controlado. Distinguir três categorias: (1) modelo gratuito; (2) modelo incluído na franquia OpenCode Go — uso **não equivale necessariamente a cobrança adicional**; (3) consumo extraordinário com cobrança adicional — **não autorizado**. Não assumir disponibilidade permanente de variantes gratuitas. Não alterar modelos de sessões; nenhum custo adicional autorizado.
- **Fundamentação:** precisão de custo evita tanto cobrança não autorizada quanto bloqueio indevido de uso legítimo da franquia; a estratégia do mantenedor é preservada, não substituída.
- **Alternativas consideradas:** manter D-003 sem distinção (rejeitada: imprecisa quanto à franquia); proibir toda variante Go (rejeitada: contraria a estratégia estabelecida pelo mantenedor).
- **Evidências:** direcionamento COORD-02/P2 §5 (F4); catálogo de modelos consultado em 24/11 (`opencode-go/deepseek-v4.1-flash` presente, custo nominal US$ 0,15/0,60 por 1M; `opencode/deepseek-v4.1-flash-free` custo 0); sessões A–E em modelos gratuitos verificadas em 24/11.
- **Escopo:** política de consumo documental; sem alteração de sessões, configuração ou custo.
- **Condições para revisão:** deliberação do mantenedor; baseline de tokens nos primeiros checkpoints; disponibilidade dos modelos; conclusão da avaliação do coordenador.

## D-008 — Permissões efetivas: política × configuração × controle testado (F5)

- **Data:** 24/11/2026 · **Autoridade:** direção da coordenação (COORD-02/P2 §6), sob autoridade do mantenedor · **Estado:** PROPOSTA
- **Contexto:** a carta P1 listava comandos proibidos e permissões propostas sem distinguir claramente política documental de controle técnico efetivo. Listas de proibições e instruções ao modelo **não constituem, por si, barreira de segurança** — são contornáveis por execução indireta.
- **Decisão:** reforçar a distinção em três camadas (§12 da carta): política documental, permissão configurada e controle técnico efetivamente testado. Documentar requisitos futuros (§12.1): privilégio mínimo; bloqueio configurado de mutações não autorizadas; restrição de acesso a credenciais; proteção contra execução indireta por shell, scripts e subagentes; validação da identidade do destinatário; despachos limitados ao escopo autorizado; falha segura diante de ambiguidade. Nenhuma configuração ou permissão real é modificada nesta rodada; nenhum controle está configurado ou testado.
- **Fundamentação:** segurança efetiva exige controles verificáveis, não apenas instruções; a distinção evita falsa sensação de proteção e orienta a implementação futura.
- **Alternativas consideradas:** tratar a lista de proibições como barreira (rejeitada: contornável por execução indireta); implementar permissões agora (rejeitada: proibido nesta rodada).
- **Evidências:** direcionamento COORD-02/P2 §6 (F5); nenhuma permissão salva no ambiente (tabela `permission` com 0 linhas, verificada em COORD-01); configuração global do OpenCode sem agentes personalizados (verificada em COORD-01).
- **Escopo:** documental; sem alteração de configuração ou permissões reais.
- **Condições para revisão:** implementação autorizada dos controles; testes de efetividade incluindo caminhos indiretos (shell, scripts, subagentes); auditoria independente.

## D-009 — Estratégia Free First de coordenação; identidade ≠ modelo (evolução de D-007)

- **Data:** 24/11/2026 · **Autoridade:** direcionamento do mantenedor (COORD-03/P1, Adendo 01), formalizado pelo Agente S · **Estado:** PROPOSTA (evolução de D-007; D-007 permanece vigente até deliberação; D-007 não é alterado)
- **Contexto:** o mantenedor informou que o Agente S utiliza modelo gratuito com resultados satisfatórios e determinou Free First como estratégia experimental. A verificação por evidência (`GET /api/session`) mostra **duas observações na mesma sessão**: no preflight, 24/11 23:32Z, `opencode-go/qwen4-max#xhigh` (não glm-5.3 do cabeçalho de criação e não gratuito de catálogo; nominal US$ 1,50/4,50 por 1M); no fechamento, 24/11 ~23:50Z, **`opencode-go/hungerg-free#default`** (gratuito, custo nominal 0). A mudança foi **observada, não executada pelo Agente S**; não se presume quem a realizou nem se resultados anteriores usarão o modelo atual. A inclusão na franquia OpenCode Go versus cobrança adicional **não é observável localmente** (`usage/limits` nulo; `cost` registrado 0). A premissa "modelo gratuito" do adendo é confirmada apenas no fechamento; o preflight registrou a discrepância sem presumir.
- **Decisão (proposta):** adotar **Free First** como estratégia experimental de coordenação: (1) modelos gratuitos como primeira opção; (2) **DeepSeek Flash** como fallback econômico (variante gratuita `opencode/deepseek-v4.1-flash-free`; variante Go `opencode-go/deepseek-v4.1-flash` quando disponível e autorizada); (3) **GLM-5.3 e DeepSeek Pro** como alternativas de escalonamento de complexidade, mediante autorização; (4) **preservar o modelo atual da sessão** durante a avaliação, sem troca automática; (5) **separar a identidade do supervisor da identidade do modelo** — a configuração persistente `.opencode/agents/supervisor.md` não fixa modelo, permitindo substituição controlada sem perda de governança ou contexto; (6) avaliar qualidade, precisão, segurança, continuidade e consumo com evidências objetivas; (7) não atribuir resultados anteriores a modelos cuja utilização não esteja comprovada; (8) nenhum custo adicional à assinatura OpenCode Go.
- **Fundamentação:** Free First reduz custo e dependência de modelos premium; a separação identidade/modelo permite escalonamento controlado sem reescrever a governança; a preservação do modelo atual evita mudança não autorizada no meio da avaliação.
- **Alternativas consideradas:** fixar glm-5.3 no agente (rejeitada: presumiria modelo não confirmado e forçaria troca); trocar imediatamente para gratuito de catálogo (rejeitada: troca automática proibida nesta rodada); manter D-007 sem evolução (rejeitada: o adendo determina Free First como direção experimental).
- **Evidências:** direcionamento COORD-03/P1 Adendo 01; consulta somente leitura `GET /api/session` em 24/11 registrou duas observações da sessão do coordenador: preflight 23:32Z = `opencode-go/qwen4-max#xhigh`; fechamento ~23:50Z = `opencode-go/hungerg-free#default` (gratuito, cost 0), sem troca executada pelo Agente S. Identificadores locais de sessão e métricas acumuladas foram omitidos deste registro versionado; a evidência operacional e as métricas permanecem no relatório COORD-03/P1. Catálogo de modelos confirmou `hungerg-free` e `deepseek-v4.1-flash-free` com custo 0; `GET /api/model/default` = `opencode-go/hungerg-free` (padrão global, não prova do modelo de toda sessão). O ciclo atravessou dois modelos; seu desempenho **não** é atribuído exclusivamente ao Hungerg Free.
- **Escopo:** estratégia de consumo e configuração do supervisor; sem alteração de modelos de sessões existentes, sem custo adicional, sem modificação de D-007.
- **Condições para revisão:** deliberação do mantenedor sobre a discrepância de modelo e sobre Free First; baseline de tokens e avaliação de qualidade nos próximos ciclos; disponibilidade dos modelos gratuitos; autorização para escalonamento a GLM-5.3/DeepSeek Pro.

## D-012 — Reaproveitamento seletivo de soluções Open Source na automação

- **Data (UTC):** 2026-12-07.
- **Contexto:** preservar a arquitetura e o caminho crítico P52–P55, visando a meta de 26/12/2026, sem substituir mecanismos certificados por conveniência.
- **Decisão:** avaliação preliminar proporcional de alternativas maduras para funcionalidades complexas, limitada a duas horas acumuladas por missão, somando todas as soluções e agentes participantes; ampliação somente mediante autorização expressa e prévia do mantenedor; adotar somente com vantagem técnica e economia de tempo demonstráveis. Sem vantagem demonstrada, desenvolver internamente. Aplicar as regras por fase em [Política Open Source](operations/AUTOMATION_OPEN_SOURCE_POLICY.md).
- **Fundamentação:** reduzir esforço total, dependências e retrabalho, preservar segurança, qualidade, recursos e franquia.
- **Alternativas consideradas:** adoção generalizada de frameworks (rejeitada); desenvolvimento próprio obrigatório (rejeitado); reaproveitamento seletivo com avaliação limitada (escolhido).
- **Evidência primária:** diretriz escrita do mantenedor de 07/12/2026, formalizada no documento vinculado e nesta proposta documental.
- **Escopo:** automação P52–P55; não altera produto, runtime, homologações, limites de autoridade, custo, Free First ou restrições de fallback. Complementa D-007/D-009; não os revoga.
- **Autoridade:** mantenedor; implementação e integração somente mediante autorização aplicável.
- **Estado:** PROPOSTA (incorporação documental em PR; diretriz determinada pelo mantenedor; vigência na main condicionada à revisão e merge autorizados).
- **Condições para revisão:** mudança material de custo, segurança, licença, compatibilidade ou prazo; nova decisão registrada sem apagar histórico.

## D-013 — Pool de modelos gratuitos com rotação (Free First)

- **Data:** 26/12/2026 · **Autoridade:** mantenedor (determinação de 26/12/2026) · **Estado:** PROPOSTA (aguardando revisão e merge autorizados; evolução de D-007/D-009, que permanecem como registro histórico)
- **Contexto:** a estratégia Free First vigente (D-007/D-009; [COORDINATOR.md](COORDINATOR.md) §13) define modelos gratuitos como primeira opção para os agentes A–E, com `opencode/hy4-flash-free` como padrão observado nas sessões em 24/11/2026. Na prática, concentrar todos os agentes num único modelo gratuito concentra também o rate limit desse modelo: ao atingir o limite, param todos os agentes juntos, mesmo havendo outros modelos gratuitos disponíveis no catálogo.
- **Decisão:** utilizar **todos os modelos gratuitos disponíveis** como um **pool com rotação/distribuição entre os agentes**, em vez de exclusivamente o `hy4-flash-free`. O pool é **lido do catálogo vigente** a cada ciclo — disponibilidade de variante gratuita não é permanente, portanto **nenhuma lista de modelos é cravada** neste registro. A entrada no pool exige critério mínimo (janela de contexto e suporte a ferramentas compatíveis com a missão), conforme [.opencode/MODEL_POLICY.md](../.opencode/MODEL_POLICY.md). Permanecem inalterados: fallback DeepSeek Flash na variante gratuita, variante OpenCode Go somente quando disponível e autorizada; modelos premium apenas em uso excepcional e autorizado; consumo extraordinário além da assinatura **não autorizado**; nenhuma troca de modelo de sessão sem autorização do mantenedor.
- **Fundamentação:** distribuir os agentes pelo pool dilui o rate limit por modelo, reduzindo paradas simultâneas e aproveitando capacidade gratuita já disponível; o critério mínimo evita alocar missão a modelo sem contexto ou ferramentas suficientes; ler o pool do catálogo evita presumir disponibilidade permanente de variantes gratuitas.
- **Alternativas consideradas:** manter padrão único `hy4-flash-free` (rejeitada: concentra rate limit e para todos os agentes juntos); cravar lista fixa de modelos gratuitos no documento (rejeitada: variantes podem ser limitadas ou retiradas pelo provedor); pool sem critério mínimo (rejeitada: janela de contexto e suporte a ferramentas variam entre modelos).
- **Evidências:** determinação do mantenedor em 26/12/2026; D-007 e D-009 (estratégia Free First e três categorias de custo); inventário de catálogo de 24/11/2026 registrando 10 modelos gratuitos no provedor OpenCode, incluindo `hy4-flash-free` e `deepseek-v4.1-flash-free` (D-003/D-007); [.opencode/MODEL_POLICY.md](../.opencode/MODEL_POLICY.md) (critério mínimo e rotação previstos, proposta ainda não integrada às sessões).
- **Escopo:** política de seleção de modelos da automação/coordenação; sem alteração imediata de sessões, configuração ou custo; a integração do pool ao despachante/seleção ocorre em missão própria autorizada.
- **Condições para revisão:** disponibilidade e limites dos modelos gratuitos no catálogo; qualidade observada por modelo nas missões; baseline de tokens e paradas por rate limit nos checkpoints; deliberação do mantenedor.

## D-014 — Modelos pagos do OpenCode Go com critério e avaliação integrada

- **Data:** 26/12/2026 · **Autoridade:** mantenedor (determinação de 26/12/2026) · **Estado:** PROPOSTA (aguardando revisão e merge autorizados; evolução de D-007/D-009/D-013, que permanecem como registro histórico)
- **Contexto:** a estratégia Free First (D-007/D-009) com pool de gratuitos em rotação (D-013) trata modelo pago do OpenCode Go como fallback que exige autorização específica a cada uso, e premium como excepcional. A assinatura OpenCode Go já está paga: modelo incluído na franquia não é custo novo, é recurso parado se nunca usado — mas, sem critério nem medição, usar pago por conveniência corroeria a franquia e esconderia ineficiência dos gratuitos. Nas palavras do mantenedor: "podemos e devemos usar modelos pagos do opencode go... tipo o deepseek flash.... desde que faça sentido usar um modelo pago... talvez seja importante termos um sistema integrado de avaliação dos modelos e usar os pagos apenas quando não houver gratuitos disponiveis / eficiente para a tarefa".
- **Decisão:** modelos pagos incluídos na franquia OpenCode Go (ex.: `opencode-go/deepseek-v4.1-flash`) **podem e devem ser usados quando fizer sentido**, sob critério explícito e avaliação integrada:
  1. **Gratuito primeiro:** havendo modelo gratuito do pool (D-013) disponível **e eficiente** para a tarefa, ele é a escolha; pago não entra por conveniência.
  2. **Pago com critério:** modelo pago da franquia entra quando (a) o pool gratuito estiver esgotado/limitado; (b) a avaliação integrada mostrar que o gratuito falha ou sai caro em retrabalho naquele tipo de tarefa; ou (c) a tarefa exigir qualidade que o gratuito não entregou.
  3. **Avaliação integrada:** cada missão registra modelo, custo, tokens, sucesso/falha e retrabalho; esses registros viram, com o tempo, a nota de cada modelo por tipo de tarefa, medida no uso real — é essa nota que alimenta o critério do item 2, não benchmark externo nem impressão.
  4. **Teto:** uso pago somente dentro da franquia da assinatura OpenCode Go, com custo registrado por missão para o consumo ser visível ao mantenedor.
- **O que muda:** a variante Go do DeepSeek Flash e demais pagos da franquia deixam de exigir autorização específica caso a caso quando um dos critérios do item 2 estiver demonstrado e registrado; a troca em limite pode cair em pago da franquia quando o pool gratuito esgotar, em vez de pausar a fila aguardando autorização.
- **O que não muda:** consumo extraordinário além da assinatura continua **não autorizado**, sem cobrança extra automática; modelos premium além da franquia continuam excepcionais e autorizados; pool de gratuitos com rotação e critério mínimo (D-013) continua sendo a primeira opção; nenhuma troca de modelo de sessão fora dos critérios acima sem autorização do mantenedor; gates de merge/schema/TRUST/release intocados.
- **Fundamentação:** a franquia já paga é capacidade disponível; critério + avaliação transformam "usar pago" de exceção negociada em decisão medida — gratuito onde ele resolve, pago onde a evidência mostra que ele sai mais barato no total (missão concluída sem retrabalho) ou onde não há gratuito disponível. Registrar custo por missão mantém o consumo visível mesmo com a cota da franquia não observável localmente (D-009).
- **Alternativas consideradas:** manter pago só com autorização caso a caso (rejeitada: trava a fila em limite de gratuito e desperdiça a franquia já paga); liberar pago sem critério (rejeitada: corrói a franquia, esconde ineficiência e inviabiliza saber se o gratuito bastava); avaliar modelos por benchmark externo (rejeitada: não mede o uso real nas missões do projeto).
- **Evidências:** determinação do mantenedor em 26/12/2026 (citada no contexto); D-007 (três categorias de custo e fallback DeepSeek Flash inclusive variante Go), D-009 (Free First, cota da franquia não observável, tokens como proxy) e D-013 (pool de gratuitos com rotação); pool vivo provado na instância do mantenedor em 26/12/2026 (P1.1, PR #127: 61 entradas gratuitas no catálogo real).
- **Escopo:** política de seleção de modelos da automação/coordenação e registro de avaliação por missão; a integração ao despachante e à troca em limite ocorre nas missões do plano P1 autorizadas; sem alteração imediata de sessões existentes.
- **Condições para revisão:** notas da avaliação integrada por tipo de tarefa; consumo da franquia observado nos registros por missão; disponibilidade e limites dos gratuitos no catálogo; deliberação do mantenedor.

## D-015 — Coordenador único de despacho e QA por risco em lista fechada (P1.6)

- **Data:** 26/12/2026 · **Autoridade:** mantenedor (aprovação da P1.6 em 26/12/2026, com as recomendações aceitas sem ressalva) · **Estado:** PROPOSTA (aguardando revisão e merge autorizados)
- **Contexto:** dois coordenadores conviviam — um despachava, o supervisor S propunha sem decidir — somando um salto extra por missão; e o QA, embora proporcional no papel, não tinha limiar escrito, então o rigor uniforme prevalecia na prática ("não falta rigor, sobra rigor uniforme", análise de 19/12/2026). Com o despachante provado em operação (P1.3–P1.5), o salto extra perdeu a função.
- **Decisão:**
  1. **Coordenador único de despacho:** o despachante (`coord_dispatcher.py`) é quem despacha missões da fila, dentro do escopo autorizado de cada missão. O supervisor S permanece em **SHADOW, somente observando** (verificação e proposta sob demanda), sem proposta paralela obrigatória por missão e sem despachar. Direção operacional (prioridades, atribuição) continua da coordenação/mantenedor; merge/schema/TRUST/release continuam só do mantenedor.
  2. **QA por risco em lista fechada de caminhos**, não por tamanho de diff. **Baixo risco:** docs não-governança (`docs/**/*.md` fora da lista de governança) e arquivos de teste fora de `.opencode/` — um revisor, sem camadas. **Alto risco:** código de produto, schema, TRUST, workflows (`.github/`), automação/permissões (`.opencode/`), documentos de governança (kernel, COORDINATOR, TEAM_COORDINATION, DECISIONS, AGENT_HANDOFF, ACTIVE_TASKS, DELIVERY_POLICY, FREEZE) e qualquer caminho fora da lista — autor≠revisor e gates completos. Missão sem caminhos declarados (`paths`) é alto risco por falha fechada. Comentário em código de produto segue o caminho do arquivo: alto.
  3. **Registro:** o despachante classifica cada missão pelos `paths` declarados e grava `risk`/`qa_required` no registro da missão e na avaliação integrada; a classificação é determinística e auditável, não julgamento do modelo.
- **O que não muda:** gates duros intocados (autorização do mantenedor, autor≠revisor em risco alto, CI verde no HEAD exato, UNKNOWN sem reenvio, A34, falha segura TRUST); S continua sem despachar; nenhum modo novo de coordenação (ASSISTED/DELEGATED, D-005) entra em vigor por esta decisão — o despachante opera com gatilho manual e escopo autorizado por missão.
- **Fundamentação:** um salto e, na maioria dos PRs pequenos, um revisor a menos por missão, sem perder a segunda opinião onde ela importa: risco alto mantém tudo. Lista fechada é verificável por máquina e não depende de estimar tamanho de diff antes de ele existir; falha fechada (desconhecido = alto) evita que caminho novo escape do rigor por omissão.
- **Alternativas consideradas:** S assumindo o despacho (rejeitada: S é observador por desenho, somente leitura; o despachante já provou a operação); baixo risco por tamanho de diff (rejeitada: diff pequeno em schema/TRUST é mais perigoso que diff grande em docs); manter proposta paralela do S por missão (rejeitada: é o salto extra que a P1.6 remove; S sob demanda preserva a opinião).
- **Evidências:** aprovação do mantenedor em 26/12/2026; análise da automação de 19/12/2026 (dois coordenadores, rigor uniforme); despachante em operação nas P1.3–P1.5 (PRs #130, #131, #132 mergeados; primeira missão real concluída em 26/12/2026).
- **Escopo:** governança de coordenação e QA da automação; classificador no despachante e registro de risco por missão; sem alteração de produto.
- **Condições para revisão:** medição da P1.7 (saltos até autorização, retrabalho por classe de risco); defeito que escape por classificação de baixo risco; deliberação do mantenedor.

## D-016 — Visão do aprovador: mantenedor autoriza, agentes operam

- **Data:** 26/12/2026 · **Autoridade:** mantenedor (visão declarada e fases 0–1 aprovadas em 26/12/2026) · **Estado:** PROPOSTA (aguardando revisão e merge autorizados)
- **Contexto:** com P0/P1 fechados e três ciclos de produto provados em campo pelo despachante (#114→#136, #107→#138, #97→#139, custo pago zero), a automação funciona — mas o mantenedor continua sendo o operador: cola o JSON da missão na fila, digita a senha da instância, dispara cada missão, transporta comandos e resultados entre chat e Fedora, commita, abre PR e acompanha CI. O `P1_METRICS.md` registrou que "serviço contínuo/daemon não se justifica com o volume atual — gatilho manual basta". Nas palavras do mantenedor: "minha visão de automação é de apenas autorizar merges e decisões importantes no projeto e os agentes fazem todo o resto".
- **Decisão:** o critério para operação contínua deixa de ser volume e passa a ser o **papel do mantenedor**: ele autoriza merges e decisões importantes; os agentes fazem o resto, em fases pequenas e verificáveis (plano da visão do aprovador, 26/12/2026): Fase 1 serviço sombra (dry-run contínuo, credencial segura), Fase 2 fila que anda sozinha com kill switch e orçamento, Fase 3 coordenador gerando a próxima missão, Fase 4 commit/push/PR pelo agente com token sem permissão de merge, Fase 5 caixa de aprovação. Cada fase só aumenta autonomia com kill switch testado e prova em campo da anterior.
- **Exige autorização expressa do mantenedor, sempre:** merge; schema; TRUST; release; decisão de produto (o que construir, prioridades); consumo além da franquia OpenCode Go (D-014); fechar UNKNOWN (`--close-unknown` com motivo registrado); qualquer aumento de autonomia entre fases. Silêncio nunca é aprovação.
- **Autônomo dentro do escopo autorizado, por fase vigente:** dry-run contínuo e registro de decisão (Fase 1); despacho de missões já enfileiradas respeitando WIP 1, orçamento e quarentena (Fase 2); geração da próxima missão do ciclo pela receita fechada, com escopo declarado e autor≠revisor (Fase 3); commit/push/PR em branch própria do ciclo e acompanhamento de CI (Fase 4); apresentação de itens na caixa de aprovação e execução do merge aprovado (Fase 5).
- **O que não muda:** gates duros intocados (autorização do mantenedor, autor≠revisor em risco alto D-015, CI verde no HEAD exato, UNKNOWN nunca reenviado nem fechado automaticamente, escrita só nos `paths` declarados, Free First D-013 e pago só com critério D-014); supervisor S continua observando (D-015); credencial fora de chat, JSON, log e estado.
- **Fundamentação:** o gargalo medido não é capacidade dos agentes — três ciclos completos rodaram com custo zero e a revisão pegou defeito real antes do CI — é o transporte manual pelo mantenedor. Serviço contínuo se justifica por tirar o mantenedor do meio do caminho, não por volume de missões; a afirmação anterior do `P1_METRICS.md` fica superada neste ponto, sem apagar o registro histórico.
- **Alternativas consideradas:** manter gatilho manual como estado final (rejeitada: contradiz a visão declarada; o mantenedor seguiria operador); daemon completo de uma vez (rejeitada: autonomia sem prova por fase repete o erro de dezembro; cada fase tem critério de aceite e kill switch); framework de orquestração externo (rejeitada por ora: D-012/P54 mandam aproveitar mecanismos do host — systemd de usuário, journal, chaveiro — antes de framework).
- **Evidências:** visão e aprovação das fases 0–1 pelo mantenedor em 26/12/2026; medição completa dos três ciclos em `docs/operations/P1_METRICS.md` (PR #140); falhas de campo e correções do PR #137; plano em fases com critérios de aceite (26/12/2026).
- **Escopo:** governança e operação da automação/coordenação; Fase 1 entrega serviço sombra somente leitura (nenhum POST); sem alteração de produto; fases seguintes em PRs próprios autorizados.
- **Condições para revisão:** critério de aceite de cada fase não cumprido em campo; defeito que escape por autonomia nova; custo pago ou limite real observados; deliberação do mantenedor.
