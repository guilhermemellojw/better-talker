# Better Talker — Roadmap estratégico e operacional

> **Fila viva:** a próxima tarefa vem de `docs/operations/BACKLOG.md` (fonte única, 26/12/2026). Este arquivo é histórico/estratégia, não fonte de próxima tarefa.
>
> **Referência viva de produto:** a seção [§1 Visão e inegociáveis](#1-visão-e-inegociáveis) (junto com `FREEZE.md` e `VISION.md`) permanece a referência vigente de produto; o restante deste roadmap é registro histórico e não autoriza execução, merge ou release.

**Referência de produto:** 17/11/2026 · **Revisão de governança:** 23/11/2026 · **Reconciliação estratégica:** 25/11/2026 (ROADMAP-STRATEGIC-P2) · **Estado:** proposta estratégica no PR #10; integração pendente · **Owner:** mantenedor do repositório

> **LEIA PRIMEIRO:** Este documento preserva a visão e a sequência de desenvolvimento. Não autoriza executar funcionalidades, fazer merge, criar release ou alterar versões. Antes de agir, consulte o estado *atual* de `main`, PRs e CI. O snapshot abaixo é histórico e pode ficar desatualizado em minutos.
>
> **Para retomar um trabalho sem o contexto do chat:** ler primeiro [TEAM_COORDINATION.md](TEAM_COORDINATION.md), já integrado à main via PR #46, e depois [AGENT_HANDOFF.md](AGENT_HANDOFF.md), [FREEZE.md](FREEZE.md) e o estado atual do GitHub. A referência [VISION.md](VISION.md) registra decisões históricas; o roadmap estratégico prevalece após aprovação/merge.
>
> **Governança vigente:** cinco agentes A–E, QA distribuído e revisão cruzada independente, seguindo [TEAM_COORDINATION.md](TEAM_COORDINATION.md). O PR #46 foi integrado à main no commit 52e75373 em 23/11/2026. Tabelas de atribuições datadas abaixo são histórico, não ordens atuais. Merge, release, schema e mudanças de política continuam sujeitos à autorização do mantenedor.

## 1. Visão e inegociáveis

**O Better Talker é primeiro um mentor especialista em oratória, depois um assistente de redação.** Ajuda a pessoa a compreender, explicar com suas palavras, organizar, revisar, ensaiar e apresentar seu próprio discurso. O resultado procurado é **autonomia e confiança do usuário**, não apenas texto gerado.

**Jornada pedagógica preferencial, flexível:** compreender → explicar → raciocinar junto → orientar → oferecer rascunho → revisar/confirmar → ensaiar. O Mentor pergunta preferencialmente uma coisa de cada vez e adapta a linguagem, mas não impõe um interrogatório nem bloqueia um pedido explícito de rascunho.

- **Autoria:** proposta → revisão/leitura/escuta → confirmação → salvamento. Nunca editar nota silenciosamente; preservar undo/versões quando suportado.
- **Fundamentação:** apenas conteúdo efetivamente consultado da **Bíblia Tradução do Novo Mundo (TNM)** e de publicações **jw.org** pode sustentar afirmações bíblicas/editoriais. `th`/`be` fundamentam **orientação de oratória**. O usuário, o histórico, o próprio modelo e a mera menção de uma referência **não são evidência factual**.
- **Honestidade:** quando falta fonte, dizer o que não foi possível conferir. Ilustrações criativas são hipóteses/sugestões identificadas, não acontecimentos históricos.
- **S-34:** é um esboço estrutural que o usuário fornece em arquivo; não tentar baixá-lo automaticamente do jw.org ou presumir disponibilidade pública. Importar não autentica origem ou conteúdo.
- **Local-first e acessibilidade:** texto e toque são alternativas completas à voz. Priorizar STT/TTS local onde disponível, sem garantir offline quando o motor depende de rede. Suporte real a leitura difícil, fontes ampliadas, TalkBack, confirmações claras e interface pouco carregada.
- **Viabilidade e experiência antes do modelo:** a experiência de mentoria (conversa natural, paciência, autonomia, continuidade e fidelidade) é o produto; a marca/potência do LLM é um meio substituível. Adotar o **modelo mínimo suficiente**: o de menor custo total que passe os gates de qualidade em tarefas reais. DeepSeek permanece como provedor principal nesta fase, sem migração antecipada. Não distribuir chave compartilhada no APK. Acesso gratuito financiado por contribuições voluntárias é uma *visão condicionada* à medição e a backend seguro.
- **Evolução incremental:** preservar Android/Compose, Room, Biblioteca, editor por introdução/tópicos/conclusão, Treino, Palco e mecanismos existentes; não reescrever o app.
- **Governança:** nenhum agente faz merge, tag, release, version bump, migração de schema ou mudança de roadmap sem autorização explícita do mantenedor.

## 1.1 Reconciliação estratégica — 25/11/2026 (ROADMAP-STRATEGIC-P2)

> Esta seção reconcilia a visão acima (preservada integralmente) com a arquitetura, a governança de cinco agentes e as evidências atuais do GitHub. **Não altera os inegociáveis de §1, a arquitetura única, a autoria nem a política factual.** Não autoriza merge, release ou execução; é proposta documental no PR #10.

### Níveis de liberação — três destinos distintos

| Nível | O que é | Gate de entrada | O que NÃO exige |
|---|---|---|---|
| **Beta controlado** | Jornada S-34 controlada, demonstrável e avaliada, em APK identificado por SHA | DELIVERY_POLICY §2 completo; **segurança factual nas rotas habilitadas**; aceite/consentimento íntegro; sem P0/P1 de dados/privacidade; jornada com texto/toque quando voz indisponível | **Conclusão de toda a pesquisa semântica TRUST-2**; funcionalidades experimentais (podem permanecer desativadas) |
| **Beta ampliado** | Visão ampliada (mais rotas, vozes, dispositivos) | Beta controlado estável + medição de custo + A11y validada + gates TRUST das rotas adicionadas | Prova de autenticidade editorial absoluta; modelo mínimo definitivo |
| **Produto final / operação sustentada** | Operação sustentada e evolução definitiva do produto | Beta ampliado sustentado + TRUST/A11Y/custo estáveis + viabilidade/privacidade/legal verificados | — |

**Regra TRUST reconciliada:** o gate do beta é **comportamento seguro e honesto nas rotas habilitadas** — nenhuma afirmação bíblica/doutrinária sem fonte efetivamente recuperada é apresentada como verificada; ausência é dita explicitamente. Funcionalidades experimentais (ex.: avaliação semântica ampla, roteamento adaptativo, backend) podem permanecer **indisponíveis** enquanto não atendem esse critério. **TRUST-2 amplo não bloqueia o beta controlado; defeitos semânticos P0/P1 nas rotas habilitadas — afirmação sem fonte como verificada, paráfrase inventada, contaminação por memória/usuário — continuam bloqueantes e exigem correção antes da liberação.** TRUST-3/4 (proveniência, controles adversariais, avaliação das rotas expostas) permanece obrigatório onde necessário à segurança da rota.

### Classificação de prioridade

| Classe | Significado | Exemplos |
|---|---|---|
| **P0 — obrigatório (bloqueante)** | Segurança/integridade: autoria, aceite/consentimento, falha segura de fontes nas rotas expostas, privacidade, persistência sem perda/vazamento | Gate DELIVERY_POLICY §2; TRUST-P0A; 1C.2.0; #48 |
| **P1 — obrigatório (beta)** | Necessário para a jornada vertical do beta controlado | #52 (continuidade do Mentor); leitor/estados honestos; jornada física BT-E2E-001; A11y mínima; #11 TRUST-1A |
| **P2 — evolutivo (pós-beta)** | Melhora qualidade sem bloquear o beta controlado | TRUST-2 semântico completo; COST-UX/COST-EVAL; vistas unificadas Entender/Escrever/Ensaiar; voz integral |
| **P3 — experimental** | Pesquisa/protótipo, mantido fora das rotas do beta | Backend/quotas/contribuições; comparação de provedores; automações de coordenação aplicadas ao produto |

### Cinco camadas de maturidade (distinguir sempre)

1. **Implementação** — código escrito em branch/worktree.
2. **Integração** — merge confirmado na `main` (ex.: #53, #58, #55).
3. **Certificação host-only** — JVM/CI no SHA exato; não prova comportamento em dispositivo.
4. **Validação física** — jornada em APK com SHA + autorização de dispositivo (BT-E2E-001: `MAN NÃO EXECUTADO` até hoje).
5. **Prontidão para distribuição** — gate do beta satisfeito; **não inferida de contagem de PRs nem de CI verde**.

### Automação de desenvolvimento ≠ funcionalidade do produto

Ferramentas de coordenação/CI — #39/#54 (status do roadmap), #45/#49/#56 (executor e gates de build), #57 (supervisor SHADOW) — automatizam **o desenvolvimento**, não o aplicativo. Não contam como entrega de funcionalidade nem como progresso de beta. [ROADMAP_STATUS.md](ROADMAP_STATUS.md) é painel factual gerado automaticamente; não é fonte de prioridades, autorizações ou marcos e não é editado manualmente.

### Coordenação automatizada — continuidade, qualidade e economia (01/12/2026)

**Estado: proposta documental de extensão do roadmap (D-018), não missão ativa.** Direcionamento do mantenedor em 01/12/2026. Frente exclusiva de automação do desenvolvimento; não é funcionalidade do aplicativo nem condição nova para distribuição do beta. Não interrompe as missões manuais A–E nem a certificação atual do [PR #110 (COORD-REAL/P12.2)](https://github.com/guilhermemellojw/better-talker/pull/110), candidato aberto na consulta. Não altera numeração/escopo dos marcos existentes; os rótulos A–D abaixo são sequência proposta de dependências, não IDs de execução.

**Objetivo:** manter uma única assinatura OpenCode Go, preservar a capacidade de trabalhar durante todo o ciclo de renovação nos dois projetos e maximizar entregas aceitas por franquia consumida, sem relaxar a segurança, revisão independente exigida ou qualidade técnica. Disponibilidade de modelos gratuitos e continuidade não são garantias do provedor. O custo financeiro adicional não é autorizado; Extra Usage deve permanecer desativado, a verificar pelo mantenedor. Não presumir que custo registrado zero equivale a consumo zero de franquia.

| Fase proposta | Escopo | Gate de saída (antes de ampliar autonomia) |
| --- | --- | --- |
| A — concluir piloto atual | Certificação do caminho real mínimo e comunicação supervisionada de dois agentes, exclusivamente modelos gratuitos, conforme contratos e autorização já exigidos; nenhuma ampliação nesta proposta | Evidências verificadas de segurança, entrega, recibo e recuperação; aprovação específica de transporte real; sem reenvio ambíguo nem despacho automático; piloto real certificado separadamente de simulações |
| B — controle financeiro | Discovery de franquia e telemetria; orçamento compartilhado e reserva, classificação de modelos, limites por missão e concorrência, previsão até renovação e bloqueio preventivo | Testar limites, concorrência, reinício e falha segura com fixtures; confirmar fonte de franquia ou declarar indisponibilidade; sem despacho que consuma franquia desconhecida/não autorizada; validação controlada antes de ativar |
| C — qualidade e supervisão operacional | Telemetria em execução, checkpoints seguros, histórico de competência, dependências/ownership, recursos locais e critérios de parada | Demonstrar detecção de ciclos e desvios, retomada segura, atribuição correta de resultados, critérios objetivos e ausência de regressões de segurança; não autorizar interrupções/trocas por inferência |
| D — seleção adaptativa | Experimentos pequenos com execução direta, decomposição e estratégia híbrida, aprendizado por evidências e limites de gasto experimental | Comparação justa por entregas aceitas e risco; benefício líquido demonstrado ou resultado inconclusivo explícito; fallback conservador; autorização humana antes de ampliar modo/escopo |

#### B — orçamento e continuidade

- Um orçamento lógico compartilhado por assinatura (Better Talker e HealthAgentForms), incluindo coordenação e consumo manual conhecido, sem duplicar a franquia em cada projeto. Priorizar por urgência, impacto e dependências; nenhuma mudança operacional no HealthAgentForms nesta proposta.
- Discovery somente leitura da fonte oficial/confiável dos limites de 5 horas, semana e ciclo mensal, data de renovação, latência e unidade; testar sob autorização e sem expor credenciais. Em 24/11, a consulta local retornou nulo (COORDINATOR §13). Se saldo indisponível/desatualizado, marcar UNKNOWN, usar estimativa explicitamente rotulada e confirmação manual quando necessária; não presumir saldo livre. Nenhum endpoint, percentual ou cobertura de conta é declarado validado.
- Meta inicial ajustável: reservar 20% da franquia mensal para contingência, planejar uso regular de aproximadamente 20% por sete dias, respeitar também limites de janelas menores; ajustar proporcionalmente à duração real do ciclo e dias restantes, sem ultrapassar 80% de uso regular. Reserva somente para necessidade crítica autorizada. Não confundir mês civil com renovação nem prometer economia determinada.
- Orçamento por ciclo, semana, janela curta, dia, projeto, agente e missão; pré-reservar teto estimado antes do despacho, reconciliar consumo observado (inclusive cancelamentos/falhas), evitar corrida de concorrência e contabilizar subagentes e supervisor. Registrar input, output, reasoning, cache read/write, etapas e duração sem dupla contagem; preços nominais e tokens são proxies quando saldo real ausente. Projetar esgotamento e acionar economia antes do limite. Extra Usage desativado como política, não como mudança de configuração por este documento.
- Reduzir concorrência, adiar atividades não críticas e escolher alternativas gratuitas quando trajetória de consumo estiver acima da meta; bloquear uso de franquia não autorizado/sem margem. Se gratuito indisponível e saldo/autoridade insuficientes, preservar checkpoint e colocar missão em espera segura. Não tentar contornar limites do provedor nem criar cobranças adicionais.

#### C — Free First qualificado, competência e observação em execução

- Roteamento por tipo de tarefa, risco, contexto realmente necessário, ferramentas, capacidade de seguir instruções, disponibilidade, desempenho observado e custo total; 200 mil tokens de contexto podem ser suficientes, e um milhão não implica maior inteligência. Não carregar históricos integrais sem necessidade; transferir resumo, escopo, evidências e dependências, com referência às fontes. Selecionar o modelo gratuito mínimo suficiente; decompor se os contratos forem claros; recorrer a gratuito mais competente ou modelo Go autorizado se necessário; risco elevado pode justificar escalonamento imediato com evidência/autoridade. Não automatizar alteração de modelo de sessão existente sem contrato vigente (COORDINATOR §§5, 10, 15).
- Ficha de competência versionada por provedor/modelo/variante/configuração de raciocínio e categoria de tarefa/risco: entregas aceitas, testes/compilação, precisão e aderência ao escopo, retrabalho, falhas, escalonamentos, intervenções humanas, duração, tokens, etapas e franquia por entrega aceita. Distinguir amostra pequena, dados ausentes, mudanças do modelo e indisponibilidade; não atribuir falha do prompt, dependência, ambiente ou integração automaticamente ao modelo. Modelos novos começam em tarefas pequenas de baixo risco, progridem por evidência; reavaliar quando mudar versão/disponibilidade ou houver regressão. Sem ranking global baseado apenas em testes heterogêneos.
- Monitoramento em execução: descobrir e validar eventos/estados da API do OpenCode e possibilidade de cancelamento/retomada segura; observação de etapas, consumo, progresso verificável, erros repetidos, ausência de avanço, ferramentas/testes, limites de tempo e escopo/ownership. Usar telemetria e verificações mecânicas quando possível; sinais indiretos não provam baixa qualidade. Alertar e propor reformulação, divisão, pausa ou troca; interrupção real só com autoridade e mecanismo certificado. Distinguir falhas transitórias de estagnação. Preservar trabalho aproveitável, diff, HEAD, resultados, estado da missão e checkpoints sem reset destrutivo nem reenvio UNKNOWN; não interromper trabalho manual alheio.
- Qualidade final: critérios objetivos e DoD definidos antes da missão, revisão independente onde exigida, testes relevantes, segurança, verificação de integração e evidências no HEAD exato. Não reduzir gates críticos para economizar. Encerrar quando critérios satisfeitos; evitar recertificações redundantes (recertificar delta/riscos materiais). Não substituir testes por autoavaliação do agente. Registrar causas de falhas e de retrabalho para melhorar tanto prompts quanto roteamento.
- Orquestração determinística sempre que possível: ledger, filas, DAG de dependências, ownership por arquivo/worktree, bloqueio de duplicidade, limite de tentativas/subagentes/etapas, checagem de testes, orçamento e alertas sem LLM. Avaliar custo do supervisor e de revisões separadamente; usar avaliação por LLM apenas quando necessária, gratuita preferencialmente. Limitar concorrência também conforme RAM, CPU, temperatura, I/O e builds no notebook; limites configuráveis e medidos, sem alteração de sistema operacional por esta proposta.

#### P53 — descoberta dinâmica de catálogos e elegibilidade de modelos (07/12/2026)

**Gate obrigatório de homologação da coordenação multiagente.** Manter catálogo adaptativo sem depender de o mantenedor acompanhar lançamentos, sem lista estática de modelos como única fonte e sem antecipar a P53. Reutilizar o motor de política de modelos e adaptadores existentes quando adequados; observar D-012.

- Consultar automaticamente, em intervalo configurável e antes de despacho quando informação estiver vencida, os catálogos oficiais/efetivamente acessíveis dos provedores previamente autorizados. Tratar OpenCode Zen/Models (`opencode`) e Go (`opencode-go`) como origens distintas; OpenRouter como opção condicionada à autorização e integração. Referências para discovery (contratos/versões devem ser validados): [OpenCode Model list API](https://opencode.ai/docs/console/api/models), [Zen](https://opencode.ai/docs/zen), [Go](https://opencode.ai/docs/console/go/), [OpenRouter support/API](https://openrouter.ai/support/). Não presumir que catálogo público prova acesso da conta ou franquia disponível.
- Persistir snapshots e diferenças versionadas por provedor/ID/variante: novos, removidos, indisponibilidade transitória, alterações de preço (entrada, saída, cache e demais custos aplicáveis), modalidade de cobrança, capacidade de ferramentas/contexto e limites conhecidos, data/fonte e validade. Separar preço nominal zero, gratuidade promocional, consumo da assinatura e custo adicional; não inferir gratuidade por nome/sufixo, nem consumo zero de franquia por custo registrado zero. Metadados desconhecidos, vencidos ou contraditórios tornam opção inelegível até confirmação; falha de consulta não equivale a remoção. Usar cache com validade e backoff, sem LLM periódico.
- Revalidar disponibilidade, autorização, privacidade, preço, orçamento/franquia e capacidade antes do despacho; desabilitar opção removida ou que deixou de ser gratuita quando não houver outra autorização aplicável. Tratar limite atingido/429 e indisponibilidade com espera/backoff ou alternativa elegível, sem contornar limites. Novos modelos começam como candidatos não qualificados, com testes pequenos de baixo risco, dados sintéticos/não sensíveis e orçamento previamente autorizado; promover por resultados verificados e reputação por classe de tarefa. Reavaliar após alteração material de versão/capacidade/preço. Preservar histórico, contexto mínimo e checkpoints; nunca trocar modelo em missão ativa sem contrato certificado, reconciliar efeitos incertos antes de qualquer retomada e não ampliar autoridade.
- Custo adicional zero como política vigente proposta; vedar fallback implícito para modelo pago ou provedor não autorizado, mesmo quando o provedor oferece roteamento automático. Nenhuma aquisição de créditos, nova assinatura, abertura de conta, configuração de credenciais ou exposição de código/dados a outro provedor decorre deste registro. Se não houver alternativa elegível, preservar missão em espera segura e alertar. Não duplicar motor de roteamento nem realizar pesquisa recorrente indiscriminada.
- **Evidências exigidas:** fixtures reproduzíveis simulando modelo gratuito novo, remoção, mudança de gratuito para pago, mudança de capacidades, catálogos Zen/Go distintos com ID semelhante, limite/429, falha de consulta, dados vencidos/ambíguos, retorno de disponibilidade e substituição por candidato qualificado. Demonstrar atualização autônoma, histórico preservado, nenhum despacho inadequado/duplicado, nenhum gasto adicional, nenhuma ampliação de permissões e respeito às fronteiras de dados. Validar consultas reais somente leitura e, quando especificamente autorizado, qualificação controlada antes de habilitar em produção. Medir latência de descoberta, precisão da classificação, overhead e sucesso de seleção. Não declarar implementado ou homologado por este adendo.

#### P54 — vigilância e recuperação autônoma de agentes congelados (07/12/2026)

**Requisito de homologação da operação contínua.** Complementa a supervisão da fase C acima; não é missão ativa, não modifica a certificação P52 nem antecipa a autonomia da P53. Reutilizar mecanismos existentes conforme D-012 e a política Open Source já integradas à main; somente propor dependências novas quando houver vantagem demonstrada.

- **Detecção independente:** watchdog determinístico, de baixo consumo e independente do processo/sessão supervisionado. Observar eventos e estados comprovadamente disponíveis do OpenCode, sinais de vida, último progresso verificável, etapas/ferramentas, processos filhos e duração. Sessão aparentemente ativa ou heartbeat isolado não prova progresso. Não depender de chamadas periódicas a LLM. Definir prazos configuráveis por classe de missão/etapa, período de tolerância e limites de inatividade/duração; medir e calibrar na certificação, não impor limiar universal arbitrário.
- **Diagnóstico e ação segura:** distinguir análise/compilação/teste legítimos demorados, espera de aprovação, fila, rate limit ou indisponibilidade de rede/provedor, erro repetido e sessão realmente congelada (inclusive ferramenta/processo filho bloqueado). Suspeita não autoriza interrupção. Investigar por evidência e alertar; se o congelamento for confirmado e a política previamente autorizada permitir, usar mecanismo certificado de cancelamento/encerramento da sessão supervisionada e retomada ou reinicialização controlada. Não matar processos alheios nem interromper trabalhos manuais; não trocar modelo/provedor nem ampliar permissões automaticamente por este requisito.
- **Continuidade e não duplicidade:** preservar estado persistido da missão, identidade, autoridade válida, último checkpoint verificável, contexto mínimo/referências, worktree, diff, HEAD, resultados parciais e evidências, sem segredos nem reset destrutivo. Reconciliar estado remoto/local e efeitos já realizados; só retomar/repetir sob contrato certificado, controle de concorrência e ausência comprovada de risco de duplicidade. Estado UNKNOWN ou cancelamento não confirmado implica espera segura/quarentena até reconciliação; nunca reenvio automático às cegas. Revalidar autorizações e limites antes da retomada.
- **Limites e observabilidade:** configurar teto finito de tentativas por missão, intervalo/backoff e prazo total; persistir contadores e transições para impedir loops inclusive após reiniciar o supervisor/host. Esgotamento de tentativas, telemetria insuficiente ou impossibilidade de recuperação segura deve isolar a missão, registrar motivo e emitir alerta ao mantenedor, preservando trabalho e permitindo que tarefas independentes autorizadas prossigam. Registrar sinais, diagnóstico, decisões, duração, tentativas e desfecho; respeitar Free First, custo adicional zero e limites de recursos. A P54 deve demonstrar recuperação sem intervenção humana nos cenários recuperáveis dentro da autoridade previamente concedida.
- **Gate obrigatório P54:** revisão independente com evidências e testes reproduzíveis de sessão silenciosamente congelada mas reportada ativa; heartbeat sem progresso; ferramenta/processo filho bloqueado; análise ou compilação longa saudável (sem falso reinício); espera de aprovação e rate limit/rede indisponível; recuperação e restauração de checkpoint/contexto/trabalho; cancelamento ambíguo e efeitos UNKNOWN (sem duplicidade); tentativas esgotadas e alerta; reinício do supervisor/host preservando estado e limites; concorrência e isolamento de sessões/projetos. Medir tempo de detecção/recuperação, falsos positivos, esforço preservado e intervenções humanas, com critérios objetivos definidos antes da execução. Validar em simulação e, mediante autorização específica, em cenário real controlado no Fedora/OpenCode. Não declarar homologado apenas por testes simulados nem habilitar ação operacional antes de certificação e autorização.

#### D — experimentos econômicos e aprendizagem

- Comparar A: um modelo mais capaz para tarefa integral; B: decomposição em pequenas missões para modelos gratuitos; C: planejamento por modelo capaz quando necessário, execução gratuita e revisão de integração adequada. Não assumir que qualquer estratégia vencerá; fragmentação pode perder visão global, multiplicar contexto, conflitos e integração. Não fragmentar invariantes acoplados sem contrato e responsável pela integração.
- Aproveitar tarefas reais comparáveis por categoria/risco e baseline, sem duplicar todas as missões em produção; pequenos ensaios isolados e representativos com limite experimental específico previamente aprovado. Modelos gratuitos primeiro; modelo Go apenas com necessidade demonstrada e autorização, sem Extra Usage. Comparar qualidade no mesmo critério, testes, tempo total, retrabalho, overhead do supervisor/integração, tokens (incluindo cache) e consumo de franquia quando medível. Contabilizar falhas e tentativas, não apenas entregas bem-sucedidas. Se não houver amostra comparável ou medição confiável, declarar inconclusivo. Não gastar franquia relevante para aprender a economizá-la.
- Indicador principal: entregas aceitas com qualidade por ciclo da assinatura, capacidade de continuar trabalhando até a renovação e reserva para tarefas críticas. Indicadores auxiliares: primeira aprovação, retrabalho, custo/consumo total por entrega aceita, dias de indisponibilidade, violações de orçamento, uso gratuito elegível, overhead de coordenação e tempo. Reavaliar metas e roteamento por evidência, sem autoalterar autoridade, política ou gates. Registrar decisões e resultados no ledger/checkpoints e decisões estratégicas no DECISIONS.

**Limites de autorização:** nenhuma operação real, novo despacho, uso pago, alteração de agentes/modelos, interrupção, configuração de conta, credencial, CI, merge, release, código de produto ou mudança de modo SHADOW/ASSISTED/DELEGATED é autorizada por este adendo. As fases B–D são backlog futuro; implementação e certificação em missões separadas após os gates anteriores e autorização do mantenedor. Consultar o estado real do GitHub e reconciliar este adendo com [COORDINATOR.md](COORDINATOR.md), [DECISIONS.md](DECISIONS.md) e demais fontes de governança antes de qualquer execução.

## Atualização de execução — 20/11/2026 (fotografia verificável, não substitui a revisão do GitHub)

**Base consultada:** `origin/main` em `a6d7806a2fde330f44ad0b57e0869c99e4e6fd20`. Esta atualização registra avanço dos ramos de TRUST, Mentor e referências clicáveis, mas **não altera os critérios de aceite nem declara marcos concluídos apenas por haver PR aberto**. O roadmap estratégico segue em revisão no [PR #10](https://github.com/guilhermemellojw/better-talker/pull/10), ainda **não integrado à main**.

| Frente | Estado conferido em 20/11/2026 | Próximo gate |
| --- | --- | --- |
| TRUST-2B3B-A (identidade documental TNM) | [PR #31](https://github.com/guilhermemellojw/better-talker/pull/31) **MERGED** em 20/11; `main` aponta para `a6d7806a` | Não confundir verificação de identidade com validação semântica claim→evidência; prosseguir com gates TRUST independentes |
| UX-REF-1A2 (links bíblicos no chat) | [PR #27](https://github.com/guilhermemellojw/better-talker/pull/27) **MERGED** em 19/11 | Preservar contratos da TNM e testar integração/leitor; não inferir que toda navegação de publicações está pronta |
| UX-REF-1B3-B0 (contratos de links de publicação) | [PR #34](https://github.com/guilhermemellojw/better-talker/pull/34) **OPEN**, HEAD `254ee49a`, base `a6d7806a` | Revisão e CI no HEAD exato; contratos puros não equivalem a UI clicável, coordinator ou leitor entregues |
| 1C.2.2B0 (Memória Canônica no prompt do Mentor) | [PR #33](https://github.com/guilhermemellojw/better-talker/pull/33) **OPEN**, HEAD `0ff68369`, base `a6d7806a`; correções P1, P4 e P5 presentes no diff | **P6 pendente: corrigir fallback de dossiê incompatível/ausente; testes adversariais + revisão final + CI**, antes de solicitar autorização de merge |
| 1C.2.2 (controle da memória pelo usuário, marco completo) | **Não declarar concluído**: o PR #33 trata da injeção da memória canônica no prompt, não comprova a entrega integral da UI de controle | Revisar aceites de consulta, correção, substituição, reconfirmação, remoção, reinício e edição manual |

**Achado P6 (bloqueador de revisão do PR #33):** em `CopilotViewModel.generateOratory()`, quando `resolvedDossier` está ausente/incompatível, o fallback atual pode usar `stripLegacyApproachBlock(contextBlock)`; esse `contextBlock` pode ter sido montado com o dossiê do foco anterior. Remover apenas a abordagem legada **não garante remover prosa, instruções e referências da seção anterior**. Exigir falha segura: sem dossiê compatível, não reutilizar o contexto oratório da seção anterior. Manter `resolvedPromptMemory` exclusivamente no `userContextBlock`, dossiê compatível no system, corpus factual separado e `resolvedExtraAuthorizedRefs` sem referências derivadas de dossiê incompatível. Preservar referências globais legítimas da estrutura S-34, sem ampliar autorizações por acidente. Em transições, a seção **desenvolvida** determina memória/dossiê; o `targetSection` determina apenas o alvo do card. Propagar `CancellationException`.

**Evidências e limites:** o PR #33 contém 13 arquivos (+1.318/−36), HEAD verificado `0ff68369`, sem conflitos de merge reportados pelo GitHub. O agente relatou **4.238 testes JVM** aprovados, lint e APKs, e dois workflows verdes nesse HEAD; essa execução não foi reproduzida aqui e a consulta de workflows não permitiu confirmar os registros. `DecisionPromptMemoryRoomTest` instrumentado **não foi executado** no ambiente reportado (sem dispositivo/emulador). O P6 ainda é **ação proposta, não commit concluído**; após implementação, exigir testes de dossiê compatível/nulo/divergente/exceção, ausência de vazamento entre A→B, gate de referências, transição e validação dos workflows no novo HEAD.

**Governança da atualização:** nenhuma autorização implícita para merge dos PRs #10, #33 ou #34, nem para release, alteração de schema, versão ou troca de provedor. Após P6, fazer revisão final independente do PR #33 e somente então solicitar autorização explícita de merge; validar `main` e CI pós-merge antes de marcar integrado.

---

## 2. Foto verificada em 17/11/2026 (não é estado em tempo real)

| Componente | Snapshot | Evidência/observação |
| --- | --- | --- |
| `main` | `5bc0a66c595e502478e4803f877093d816834393` | Base inclui PR #6 e PR #7 |
| Versão pública | `6.1.0/80`; banco Room `v26` | Não alterar sem decisão |
| Mentor 1C.1 | **Integrado**, PR #6 | Cards conversáveis |
| UX-2.1 | **Integrado**, PR #7 | Detecção do fim real da lista |
| 1C.2.0 | [PR #8](https://github.com/guilhermemellojw/better-talker/pull/8) **aberto**; head `5c755d0` | CI do head verde; revisão pediu escrita atômica de `[confirmado]` quando `agreedApproach` atinge limite de 500 caracteres. **Não presumir correção/merge.** |
| UX-2.2 | [PR #9](https://github.com/guilhermemellojw/better-talker/pull/9) **aberto**; head observado `e4c6a3c` | Âncora do streaming; A34 validou proveniência/swipe; conferir se ajuste `thread-empty` já está presente no novo head e validar CI. |
| UX-2.3 | **Planejada, não iniciada no snapshot** | Handoff sem salto; depende de UX-2.2 integrada |
| TRUST-0 | **Discovery proposto, não iniciado no snapshot** | Auditoria somente leitura, independente da UX |
| 1C.2.1 e demais frentes | **Propostas, não implementadas** | Requerem discoveries/contratos |

**Estado de CI e branches pode mudar:** revisar [PRs abertos](https://github.com/guilhermemellojw/better-talker/pulls), [Actions](https://github.com/guilhermemellojw/better-talker/actions) e `main` antes de atualizar esta tabela. Histórico longo de releases/bugs: [FREEZE.md](FREEZE.md).

## 3. Capacidades existentes versus lacunas

| Já existe (reutilizar) | Limitação / investimento necessário |
| --- | --- |
| Assistente global, chat com foco por seção, 1C.1, cards/propostas e streaming | Diálogo pedagógico consistente, referente de “explique melhor”, continuidade entre tópicos, UX-2.2/2.3 |
| S-34 importado (DOCX/PDF/JWPUB conforme fluxos atuais), estrutura persistida e Biblioteca local | Descoberta guiada, autenticidade do arquivo não presumida, referências efetivamente consultadas |
| `SourceGate`, `GroundednessVerifier`, `CitationContract`, `OratoryFidelityCheck`, RAG | Verificação **semântica** de afirmações, ausência de fonte segura, isolamento memória/usuário × evidência |
| Editor rico por seção, DraftSheet, Treino, Palco/Mapa mental | Jornada Entender/Escrever/Ensaiar como vistas do **mesmo dado**, integração por confirmação |
| PTT, Sherpa STT local, fallback reconhecedor do sistema, Piper/TTS, comandos locais | Voice-first orientado a tarefa, acessibilidade cognitiva, revisão de transcrição, testes de voz no aparelho |
| DeepSeek remoto por chave pessoal, telemetria de uso parcial | Custo por jornada, quotas, eventual backend seguro e política de contribuições |

## 4. Roadmap por marcos com gates

> **Duas naturezas de estimativa — não misturar.** (a) **Esforço global histórico:** as faixas originais (piloto 8–12 semanas, beta ampliado 4–6 meses, operação 6–12+ meses) foram formuladas para ~25–35 h/semana com 2 agentes de implementação + 1 discovery; são **hipóteses de horizonte históricas**, não prazos vigentes e não compromissos — permanecem registradas em §9 como referência, **sem converter 8–12 semanas em prazo atual**. (b) **Trabalho restante:** estimar por caminho crítico, dependências, QA proporcional e dados reais de integração; **cinco agentes não dividem prazos por cinco** e paralelismo não implica independência (ex.: `CopilotViewModel` exige ownership coordenado). A complexidade restante concentra-se na segurança factual das rotas habilitadas (S1/S2/S4), na pedagogia mínima, na validação física e nas correções de regressão — **não** no número de PRs já integrados.

| Marco | Frentes/ordem preferencial | Saída demonstrável / gate de conclusão |
| --- | --- | --- |
| **M0 — Estabilidade e integridade** (agora) | Revisar/fechar 1C.2.0 (#8) e UX-2.2 (#9); **depois** UX-2.3; TRUST-0 em paralelo apenas como discovery | Sem consenso gravado pelo modelo; aceites curtos e íntegros; streaming/scroll/handoff sem salto; testes JVM/CI + A34/Xiaomi onde pertinente |
| **M1 — Contrato de confiança** | TRUST-0 → TRUST-1 | Matriz de rotas; fontes autoritativas identificadas; falhas sem fonte não viram explicações factuais; contexto e evidência separados |
| **M2 — Explicação fundamentada** | TRUST-1/1A (contrato) + PEDAGOGY-0 (discovery); TRUST-2 amplo é P2/pós-beta | **Gate do beta:** falha segura e ausência honesta nas rotas habilitadas; nenhuma afirmação bíblica/doutrinária sem fonte recuperada apresentada como verificada. Avaliação semântica ampla é evolutiva, não bloqueante do beta controlado |
| **M3 — Diálogo com memória** | 1C.2.1 → 1C.2.2; **PEDAGOGY-1 mínima (P1, beta)**: um tópico por vez, explicar com fontes e confirmar antes de aplicar; pedagogia avançada é P2; COST-UX (discovery antecipado) | Decisões somente do usuário, por seção, rejeição/substituição, controle de apagar; Mentor conduz tópico a tópico sem perguntas infinitas; **pedagogia avançada/diálogos de proficiência não bloqueiam o beta** |
| **M4 — Voz e compreensão** | VOICE-FIRST + A11Y + feedback visual honesto (UX-3) | Voz aciona tarefas reais; leitura/repetição/pausa, transcrição verificável, TalkBack/fonte grande; texto e toque equivalentes |
| **M5 — Preparação simples integrada** | EDITOR-SIMPLE → vertical S-34; TRUST-3/4 **na medida necessária às rotas expostas** | Abrir/importar S-34 → compreender → conversar → rascunhar → ouvir/revisar → confirmar → editor → ensaiar, sem perda de autoria; proveniência e controle adversarial presentes onde a rota depende deles |
| **M6 — Operação sustentável** | COST-EVAL (comparação cega após baseline estável de Mentor/TRUST) → COST e eventual backend/quotas/contribuições | Escolha do modelo mínimo suficiente com qualidade, fidelidade, latência e custo por jornada medidos; nenhuma chave central no APK; testes de segurança/privacidade, viabilidade e requisitos legais verificados |

**Três destinos (detalhados em §1.1):** **beta controlado** — jornada S-34 controlada demonstrável e avaliada em APK com SHA, segurança factual nas rotas habilitadas; **não** exige conformidade total, não implica segurança absoluta nem conclusão de TRUST-2. **Beta ampliado** — visão ampliada, com gates TRUST/A11y/custo das rotas adicionadas. **Produto final / operação sustentada** — condicionado a TRUST, A11y, custo, privacidade e viabilidade medidos. Os horizontes originais são registro histórico (§9), não prazos restantes.

### Dependências (respeitar a ordem)

```text
1C.2.0 (integridade) ───────► 1C.2.1 (ledger) ───► 1C.2.2 (controle)
UX-2.1 (integrado) ─► UX-2.2 (PR #9) ─► UX-2.3 ─► UX-3 (polimento)
TRUST-0 (#11, discovery) ─► TRUST-1/1A (fontes/contrato) ─► [GATE BETA: falha segura nas rotas]
                                             ├─► TRUST-2 amplo (claims, P2/pós-beta) ─────────┐
                                             └─► TRUST-3/4 (proveniência/adversarial, P0/P1
                                                 onde a rota exposta depende) ────────────────┴─► rotas expostas seguras
                                             │
PEDAGOGY-0 (discovery) ─► PEDAGOGY-1 mínima (P1, beta) ─► pedagogia avançada (P2)
                                               │
VOICE-FIRST + A11Y (discovery cedo) ──────────┤
EDITOR-SIMPLE (discovery cedo) ────────────────┴──► PILOTO S-34
COST-UX (discovery cedo) ─► roteamento local + orçamento adaptativo (BUILD com gates de Mentor/TRUST)
COST (instrumentação desde já) ─► COST-EVAL (após baseline estável de Mentor/TRUST/COST-UX) ─► backend opcional após viabilidade e segurança
```

### Sequência restante de entregas para o beta controlado (reconciliação 25/11)

Ordem por dependência real, não por contagem de PRs. Cada item registra **dependência** e **critério de aceite**; nenhum implica merge sem autorização.

| # | Entrega | Classe | Dependência | Critério de aceite |
|---|---|---|---|---|
| 1 | #52 — continuidade do Mentor em `CopilotViewModel.send()` (integrada) | P1 | #47/#51 integrados; HEAD certificado `197560b1`; CI pré-merge 4/4 SUCCESS; equivalência 6/6 confirmada por C | Merge convencional `b23d3344`; CI Android pós-merge pendente ([run 45586822028](https://github.com/guilhermemellojw/better-talker/actions/runs/45586822028)); validação física da continuidade ainda pendente |
| 2 | #11 — TRUST-0/1A (inventário de rotas + contrato de evidência) | P1 | Revisão do contrato; sem BUILD | Matriz de rotas e casos; nenhuma fonte de usuário/memória promovida a evidência |
| 3 | Rotas expostas com falha segura — TRUST-P0A-2 (S1/S2/S4) | P0/P1 | #48 integrado; contrato #11; discovery TRUST-BETA-READINESS-P2 | S1: referência correta não certifica afirmação incompatível; rótulo limitado ao trecho recuperado. S2: ausência de apoio não pode parecer fato confiável. S4: corpus factual vazio, memória e conhecimento paramétrico não substituem evidência autorizada. Reproduções fail-first, controles positivos de oratória e testes da fronteira produtiva; heurística não equivale a verificação semântica |
| 4 | Jornada BT-E2E-001 em APK com SHA | P1 | 1–3 + APK beta identificado + autorização de dispositivo | 14 etapas + 16 adversariais executadas; P0/P1 de dados/consentimento/vazamento/fato sem fonte = 0 |
| 5 | A11y mínima e caminho sem voz | P1 | Texto/toque equivalentes já em código | TalkBack/fonte ampliada validados no dispositivo; #58 ressalva de largura estreita confirmada |
| 6 | Estabilização de CI/gates (#49/#56) e executor #45 | P2 (infra) | Já integrados | Build reproduzível sem OOM; instrumentados compilam; nenhum ADB de rotina |

**Classificação de lacunas (reconciliação P3) — não presumir natureza sem diagnóstico:**
- **Lacunas prioritárias identificadas (discovery, ainda não corrigidas):** S1 (referência correta com afirmação incompatível), S2 (warn-only/ausência de aviso pode induzir confiança indevida) e S4 (memória/paramétrico sem evidência autorizada), classificadas P1 para as rotas beta. A reprodução produtiva e a menor correção segura são gates de TRUST-P0A-2. S3 (fonte parcial) permanece P2, salvo escape demonstrável. O contrato TRUST-1A (#11) aguarda reconciliação documental; TRUST-2 semântico amplo, vistas unificadas e COST-UX/COST-EVAL são evoluções a diagnosticar conforme prioridade.
- **Pendentes de diagnóstico (classificação não presumida):** funcionalidades cuja maturidade real não foi verificada no SHA/escopo atual não devem ser rotuladas como "precisam apenas de validação física" — exigem primeiro leitura de código/PR/evidência para decidir se falta implementação, integração, certificação host-only ou validação. Exemplos a diagnosticar: cobertura de TRUST-3/4 nas rotas expostas; completes da 1C.2.2 (controle visível da memória); fidelidade semântica em casos adversariais; disponibilidade de caminho sem voz em todos os fluxos.
- **Já implementadas e integradas, com certificação host-only (não reauditar no mesmo SHA):** autoria e aceite (1C.2.0/#42); memória e dossiê correto (#33/#36/#42); identidade/atomicidade TRUST (#31/#38/#43); fail-safe bíblico (#48); links/leitor/estados honestos (#34/#37/#40/#44/#53); Preparo e entrada do Mentor (#58); persistência e recuperação de referente (#47/#51/#43 IE); integração da continuidade conversacional (#52, CI pré-merge 4/4 e equivalência independente). **A validação física/jornada ainda é necessária para todas** — isso não significa que a única lacuna seja física; cada item requer diagnóstico da camada de maturidade faltante.

## 5. Backlog detalhado e critérios de aceitação

### A. 1C.2 — integridade e memória do usuário

**1C.2.0 — BUILD (PR #8, revisão antes de merge).** Remover `recordConsensus` automático; impedir que `〈decisão〉` do modelo grave `agreedApproach`; exigir aceite curto nos gates; distinguir `[confirmado]` versus legado não verificado; excluir memória/abordagem do corpus de verificação. **Ponto de revisão aberto:** `mergeConfirmedApproachText` usa um merge com teto de 500 chars; garantir escrita de linha confirmada **atômica**, sem truncar, sem perder legado; testar 480/490/500 chars, multiline e indicação de falha. **Critérios:** 0 gravações sem aceite, 0 alterações silenciosas, CI verde e smoke de banco no aparelho.

**1C.2.1 — DESIGN depois de M0.** Ledger por nota/seção, identidade/estado/origem de decisão (CONFIRMED/PREFERENCE/REJECTED/OPEN + ACTIVE/SUPERSEDED/STALE), chave de assunto, `sourceMessageId`, aceite e `contentHash`; recuperar por seção e em outras seções sem deslocar contexto; separar **decidir** de **aplicar**. Não promover legado automaticamente. Decidir ANTES de schema se ledger será local ou sincronizado; `agreedApproach` legado não pode ser uma segunda fonte de verdade contraditória. Medir tokens e cache de prompt.

**1C.2.2 — CONTROLE.** Expor ao usuário o que foi lembrado, origem e onde vale; permitir corrigir, reconfirmar ou remover. Definir política de “limpar conversa” e de edições manuais. **Aceite:** após reinício e troca de foco, decisão correta persiste; substituição não mantém duas decisões conflitantes; usuário controla cada uma.

**1C.2.2B0 — INJEÇÃO DA MEMÓRIA CANÔNICA (histórico; PR #33 MERGED em 21/11, correção P4 em #42 integrada em 24/11).** Seleção de decisões confirmadas do ledger por nota e seção resolvida, supressão do `agreedApproach` legado, conteúdo volátil no canal user e separação do dossiê system/corpus de evidências. Gate já aplicado: nenhum texto/orientação/referência de A entra no prompt da seção B quando o dossiê de B falhar; dossiê do foco correto no gate oratório (#42). **Estado reconciliado:** implementado e integrado; permanece a validação da maturidade física/jornada (não reauditar P4/P6 certificados no mesmo SHA). Esta subetapa **não substitui** o aceite completo de 1C.2.2 (controle visível da memória pelo usuário), que depende de validação na jornada.

### B. UX — previsibilidade do chat e feedback visual

**UX-2.2 — BUILD (PR #9):** índice do turno deve refletir proveniência (também `focusSources` sem evidence), propostas simultâneas e estado vazio; não reativar scroll automático após swipe. Checar especificamente a condição de item `thread-empty` versus o cálculo em modo Discurso inteiro. **Gate:** tests JVM + CI + validação do dispositivo conhecido.

**UX-2.3 — BUILD somente após UX-2.2 integrada:** detectar handoff pelo `turnId` entre `STREAMING/DONE` e mensagem do Room; preservar key e offset/posição, ignorar falsas novas mensagens/pílula; proteger chegada Room antes/depois do DONE. Sem mudar regras de `followEnd` da UX-2.1. Aceitar com scroll parado no meio, no fim real, cancelamento, retry, propostas e ao voltar de aba.

**UX-2.4 / UX-3 — Discovery antes de BUILD:** cards densos acessíveis; estados honestos (“Preparando”, “Lendo fontes”, “Escrevendo” somente quando a fase realmente ocorreu), streaming Markdown leve e conclusão suave. Não expor “raciocínio interno” suposto; reduced motion, TalkBack, sem animação por token.

### C. TRUST — frente crítica

**TRUST-0 — DISCOVERY SOMENTE LEITURA (iniciar já em paralelo).**
- Mapear todas as rotas de chat, fonte citada, global assistant, oratória, cards, draft, estrutura, Treino/Palco, fontes ausentes/waived, fallback local e sem chave.
- Inspecionar `SourceGate`, `GroundednessVerifier`, `CitationContract`, `OratoryFidelityCheck`, `verificationCorpus`, `buildEvidenceBlock` (PR #8) e como citações são resolvidas/inspecionadas.
- Separar evidências reais da fala do usuário, memórias, esboços, dossiê e textos criativos. Sem assumir que citar um capítulo prova uma interpretação.
- Produzir **matriz inicial de 40–60 casos** com fixtures/licenciamento respeitado: apoio correto; citação existente mas irrelevante; referência inexistente; trecho ausente/indexação; hipótese do usuário; memória; paráfrase indevida; ilustração; `th/be`; fontes conflitantes. Definir métricas de falsos positivos/falsos negativos, resultados e bloqueadores.
- Entregar mapa `arquivo:linha`, recomendações mínimas, ordem de PRs e teste antes/depois. **Sem código/Gradle/tablet/PR de implementação sem nova autorização.**

**TRUST-1 — CONTRATO:** tipos explícitos de fonte de evidência; LLM pode ver contexto conversacional mas verificador factual usa apenas material legitimamente autorizado; tratar ausência de fonte com resposta honesta, sem improvisar. Retirar “histórico do usuário como fonte” do corpus com testes de hipóteses/refutações e sem piorar citações legítimas. Preservar distinção publicação/indexação/status. Nenhuma redistribuição automática.

**TRUST-P0 — Bloqueio de conhecimento bíblico não verificado (prioridade imediata; discovery antes de BUILD).** Risco: o Mentor pode citar, parafrasear ou explicar textos bíblicos com conhecimento paramétrico do LLM sem recuperar a TNM. Priorizar correção isolada, sem aguardar TRUST-2B3B e sem interferir nos PRs ativos.

- **Discovery somente leitura:** mapear chat livre, assistente global, modo colar, perguntas sobre capítulos/versículos, cards, rascunhos, estrutura e geração de discursos. Inspecionar ChatPromptBuilder, MINIMAL_SYSTEM_PROMPT, SourceGate, GroundednessVerifier, verifyChatText, BiblePassageReader e RoomBiblePassageSource; verificar requireNwt, warnOnly, corpus vazio e fallback para outra Bíblia. Distinguir risco estático de reprodução em testes/logs.
- **Autoridade documental:** conhecimento do LLM serve à conversa e à pedagogia, nunca é evidência. Citações e paráfrases bíblicas requerem TNM efetivamente recuperada e identificada; explicações doutrinárias exigem unidade pertinente e verificável de publicação jw.org. th/be fundamentam oratória, não substituem evidência bíblica. Texto do usuário, S-34 e histórico podem ser discutidos com atribuição clara, sem promoção automática a TNM verificada.
- **Falha segura por afirmação:** sem evidência, não apresentar citação, paráfrase ou interpretação como confirmada; continuar ajudando com estrutura, perguntas, técnicas e ilustrações originais identificadas. Reconhecer referência não comprova conteúdo. Não bloquear indiscriminadamente menções bíblicas ou texto explicitamente fornecido pelo usuário.
- **Defesa em profundidade:** gate determinístico pré-geração para necessidade de fontes e pós-geração para saídas não sustentadas, centralizado e aplicado em todas as rotas. Aviso warnOnly não pode ser a única defesa; verificação de aspas e referências não substitui avaliação semântica. Distinguir fonte ausente, não indexada, ambígua e comprovada.
- **Matriz de aceite:** negativos com TNM ausente, outra Bíblia indexada, corpus vazio, referência sem trecho, capítulos, paráfrases sem aspas, interpretação inventada, memória, S-34, modo colar, respostas mistas e geração de discurso; positivos com TNM/publicação recuperada e mentoria puramente pedagógica. Gate: nenhuma afirmação bíblica/doutrinária apresentada como verificada sem vínculo real à evidência autorizada; medir escapes, falsos bloqueios, regressões de UX/acessibilidade e autoria.
- **Sequência:** discovery e reprodução com mapa arquivo:linha → contrato e testes → BUILD em branch isolada somente após autorização → JVM/CI e aparelho conforme rota → revisão de interação com TRUST-2B3B. Sem merge, release, migração Room, troca de provedor ou mudança de PRs existentes implícitos.

**TRUST-2 — AVALIAÇÃO SEMÂNTICA (P2, evolutiva — NÃO é gate do beta controlado):** testar correspondência de afirmação→trecho específico; usar método conservador e mensurável, não assumir infalibilidade de outro modelo. Monitorar cobertura, explicações indevidas, recusas erradas, custo e latência. **Esclarecimento (reconciliação 25/11, refinado em P3):** o beta exige segurança factual nas **rotas habilitadas** — falha segura, ausência honesta e nenhum fato sem fonte apresentado como verificado —, não a conclusão da pesquisa semântica. TRUST-2 amplo permanece **experimental/pós-beta**: a rota pedagógica ampliada e a avaliação semântica irrestrita só são habilitadas após critérios experimentais acordados; até lá, funcionalidades que dependem dela podem permanecer **indisponíveis**, com comportamento seguro e honesto no caminho suportado. **Defeitos semânticos P0/P1 nas rotas habilitadas (afirmação sem fonte como verificada, paráfrase inventada, contaminação por memória/usuário) continuam bloqueantes**, ainda que TRUST-2 amplo não seja gate.

**TRUST-3/4 — controles obrigatórios quando necessários à segurança das rotas expostas (reconciliação P3):** mostrar/ler proveniência do trecho utilizado, controles adversariais e avaliação das rotas expostas **permanecem obrigatórios** — inclusive no beta controlado — sempre que a rota habilitada depende deles para falhar de modo seguro; não são discriminados como "pós-beta" por rótulo. O que é evolutivo é a **cobertura ampla** (piloto com discurso real em todas as variantes). Auditoria de claims sem fonte; falha do detector não é certificado de correção. **Critério:** proveniência e controle adversarial suficientes para a rota exposta = gate; cobertura integral = P2.

### D. PEDAGOGY e aprendizado

**PEDAGOGY-0 — DISCOVERY:** estados de intenção (entender/organizar/rascunhar/revisar/ensaiar), pergunta única e útil, adaptação de profundidade, escolha de explicar de outro jeito, respeitar autoria e recusas; roteamento de “Explique melhor” em card × sugestão × tópico. Desenhar diálogos curtos de várias proficiências, sem exigir uma aula quando o usuário pede um rascunho.

**PEDAGOGY-1 — separar mínima (beta) de avançada (pós-beta).** **PEDAGOGY-1 mínima (P1, necessária ao beta controlado):** BUILD após TRUST-1/1A (contrato), **sem exigir TRUST-2 amplo** — um tópico S-34 por vez; explicar com fontes efetivamente recuperadas; falha segura/ausência honesta quando não há fonte; entregar rascunho somente quando adequado; confirmar antes de aplicar. Métrica de aceite: usuário consegue explicar o tópico, encontrar apoio e preservar seu estilo, sem afirmação não fundamentada apresentada como verificada. **Pedagogia avançada (P2, posterior ao beta):** diálogos de múltiplas proficiências, adaptação fina de profundidade, "explique de outro jeito" rico e roteamento sofisticado de intenção — evolutiva, não bloqueante.

### E. VOICE-FIRST / A11Y

Discovery de compreensão de comandos e fluxo usando motores atuais `PttSttEngineProvider`, `VoiceRouter`, Piper/STT nativo, leitura em voz alta, retomada, repetição, “mais devagar”, transcrição revisável, confirmação audível de alterações, interrupção/barge-in e acesso por texto/toque. Testes com TalkBack, escala grande de fonte e pessoas com menor fluência de leitura. Não prometer STT offline no fallback de sistema. Não sacrificar privacidade ou sustentabilidade.

### F. EDITOR-SIMPLE / Jornada vertical

Preservar um único documento por seção com **vistas Entender / Escrever / Ensaiar**, sem criar três cópias divergentes. Material original S-34 e refs, rascunho `contentHtml` e roteiro/Mapa mental precisam ser claramente distintos. Aceite sempre prévio à mutação e undo conforme fluxo atual. Definir transições para Treino/Palco sem perder o foco.

**Vertical de aceite:** usuário abre o Assistente (voz ou texto) → seleciona/importa S-34 manualmente → confirma objetivo/fonte → desenvolve um tópico → pede rascunho → escuta e revisa → confirma → texto salvo na seção correta → ensaio. Testar fonte ausente, troca de tópico, cancelamento, edição manual e reinício.

### G. COST / experiência, avaliação de modelos e operação

**COST-UX — roteamento local e profundidade adaptativa (nova frente).** Antes de chamar a API, avaliar de modo **determinístico, conservador e testável** se a intenção pode ser atendida localmente, qual contexto é indispensável e qual orçamento inicial de saída é apropriado. A classificação não deve exigir uma chamada de LLM, pois isso anularia parte da economia. Começar com discovery e testes; implementar depois de definir os contratos de diálogo, memória e confiança, sem bloquear o trabalho atual.

- **Zero tokens de API quando seguro:** saudações *isoladas* ("oi", "bom dia"), agradecimentos simples e comandos locais inequívocos podem receber resposta local curta e natural, sem chamada remota. Mensagens mistas ("oi, explique Romanos 8"), ambíguas, dependentes de histórico ("explique melhor") ou com pedido factual **não** entram nesse atalho. Normalizar variações de caixa, acentos, pontuação e espaços sem ampliar excessivamente o escopo; fallback seguro para fluxo normal.
- **Orçamento de resposta adaptativo:** intenção, complexidade, contexto e pedido explícito do usuário determinam profundidade inicial (breve, intermediária ou aprofundada), contexto recuperado e limite máximo de saída. Faixas exploratórias para medir, **não contratos rígidos**: breve ~80–180, intermediária ~200–500, aprofundada ~600–1.500+ tokens; resposta local usa 0 tokens de API. Ajustar a provedores, idioma, raciocínio e latência. Evitar truncar resposta, citações, ressalvas ou conclusões; prever expansão quando necessária.
- **Conversa natural:** respeitar "resuma", "explique melhor", "mais detalhes", "seja breve" e pedidos de rascunho longo; não encerrar mecanicamente toda resposta com pergunta, nem impor concisão que prejudique aprendizagem, acessibilidade ou fidelidade. Mensagem curta não implica tarefa simples. Não reduzir verificação factual ou RAG necessário para economizar tokens.
- **Critérios de aceite:** matriz com saudações isoladas/mistas, agradecimentos, ambiguidade, comandos, seguimento de conversa, perguntas bíblicas curtas porém complexas, ausência de fontes, solicitação explícita de profundidade e rascunhos longos. Medir falsos atalhos locais (meta: **zero nos casos críticos da matriz**), chamadas evitadas, tokens de entrada/saída, latência, custo por jornada, truncamentos, satisfação e regressões TRUST/A11Y. Exigir testes determinísticos e validação em aparelho antes de habilitar em produção.
- **Sequência:** discovery COST-UX em paralelo quando houver capacidade → implementação pequena, isolada e reversível → medir ganho real → só então incorporar o comportamento estabilizado ao baseline de COST-EVAL. Não alterar agora o provedor, o backend, o prompt de produção ou o fluxo de confirmação de edições.


**Princípio de produto — experiência acima da potência do modelo.** O usuário deve perceber um Mentor competente, paciente, natural, acessível e confiável, não um chatbot genérico. Priorizar o **modelo mínimo suficiente**: o modelo de menor **custo total por jornada aprovada** que satisfaça os gates de experiência e confiança. Não presumir equivalência a modelos premium, nem otimizar custos sacrificando fluidez, profundidade útil ou fidelidade.

**Otimizar primeiro a arquitetura:** reutilizar RAG local e evidências recuperadas, memória compacta de decisões aceitas, prompts específicos por intenção, tarefas determinísticas fora do LLM, controle de contexto, cache de prefixos quando suportado e verificação independente de fontes. Não enviar documentos inteiros ou histórico irrelevante. Medir custos de retries, verificações, tokens de raciocínio e eventuais escalonamentos; cache hit não é garantido. Preservar o contrato de privacidade e o isolamento de dados por usuário.

**COST-EVAL — avaliação antes da troca de provedor:** iniciar agora somente instrumentação e desenho de fixtures; executar comparação decisória **após baseline estável de memória, diálogo pedagógico, TRUST e COST-UX**, com prompt, corpus, RAG, memória e parâmetros congelados. Testar o DeepSeek atual contra candidatos econômicos e pelo menos uma referência premium, **sem fixar nomes ou preços antes de confirmar disponibilidade, API e tabela vigente**. Usar pelo menos 60 casos representativos: 15 mentoria/conversa, 10 desenvolvimento S-34, 15 explicações com fontes, 10 memória/continuidade e 10 ausência de evidência/ataques; incluir conversas de múltiplos turnos, texto em português, usuários com menor fluência de leitura, casos com fonte ausente e preparação longa. Comparação cega com avaliadores humanos e verificadores independentes, registrando latência p50/p95, tokens normais/em cache/de saída, custo por jornada aprovada, retries, recusas indevidas e erros de fidelidade.

**Critérios propostos, a validar no discovery:** mentoria/conversa 30%, fidelidade 30%, continuidade 20%, clareza/naturalidade 10%, latência/custo 10%. **Fidelidade é também gate eliminatório**, não compensável por pontuação alta em escrita ou preço; definir limiares concretos e taxa aceitável de erros antes do teste. Não selecionar modelo com base apenas em texto bonito, benchmark genérico ou preço por milhão de tokens. Se o modelo econômico cumprir os gates, manter modelo único; fallback premium apenas se testes demonstrarem ganho líquido suficiente e houver política de custo/privacidade.

**Operação:** instrumentar tokens/custos por **discurso preparado**, latência, retries, cache e consumo por voz; distinguir simulações de medições. Avaliar BYOK opcional, cota gratuita, contribuições voluntárias, quotas/antiabuso/backend somente depois de requisitos de privacidade, tributos e distribuição. Jamais incluir chave coletiva no APK. Não trocar provedor, implementar backend ou alterar prompts de produção apenas por esta decisão de roadmap.

## 6. Regime atual: cinco agentes e QA distribuído

**Fonte normativa de operação:** [TEAM_COORDINATION.md](TEAM_COORDINATION.md), incorporada à main no [PR #46](https://github.com/guilhermemellojw/better-talker/pull/46). Este roadmap define os marcos do produto; a coordenação define distribuição de trabalho, QA e integração. Nenhum documento substitui autorização expressa do mantenedor.

| Agente | Responsabilidade principal | Colaboração no QA |
| --- | --- | --- |
| **A** | Mentor, memória e geração oratória | QA primário do próprio código; revisão independente de E ou outro colega qualificado |
| **B** | UX, leitores e referências | Revisão cruzada de scripts e QA operacional de D |
| **C** | TRUST, Room e integridade factual | Revisão de referências de B; próprio código recertificado por outro agente |
| **D** | Executor seguro, QA operacional e integração | Testes instrumentados e preservação dos dados com autorização |
| **E** | QA especializado e testes adversariais | Auditoria crítica independente; não concentra todos os PRs |

**Fluxo:** tarefa com autor e revisor diferentes → worktree/branch exclusiva → testes do autor e PR no SHA final → QA independente proporcional ao risco → correção pelo autor e recertificação do revisor → parecer → autorização de merge → CI e verificação pós-merge.

**Sem gargalos:** o autor pode avançar em tarefa independente ou QA de colega enquanto aguarda análise, sem modificar branches alheias ou criar dependência oculta. Um BUILD principal por agente quando possível. Trabalho em arquivo compartilhado exige owner definido. Sem teste instrumentado no A34 ou outra ação que altere dados reais sem autorização específica. CI verde e compilação de instrumentados não são certificação funcional ou de atomicidade.

### Snapshot de atribuições de 17/11/2026 — histórico, não executar

A tabela abaixo registra o antigo protocolo de 2 BUILD + 1 Discovery, supersedido em 23/11/2026. PRs citados e seus estados refletem somente aquela data.

| Frente | Atribuição imediata | Área exclusiva | Bloqueios |
| --- | --- | --- | --- |
| **Agente A (segurança)** | Encerrar correção pontual e revisão do [PR #8](https://github.com/guilhermemellojw/better-talker/pull/8) | `ApproachMemory.kt`, `ChatEngine.kt`, gates/VM da 1C.2.0 na própria branch | Não iniciar ledger/Room/Trust-1; não fazer merge |
| **Agente B (UX)** | Encerrar [PR #9](https://github.com/guilhermemellojw/better-talker/pull/9) com revisão do head atual | `ChatScreen.kt`, `ChatMotionTest.kt` na branch exclusiva | Não começar UX-2.3 antes da integração da UX-2.2; não fazer merge |
| **Agente C (discovery)** | TRUST-0 somente leitura | Análise de rotas/relatório e matriz | Sem mutações, Gradle, tablet, edit em branches A/B |

Consultar GitHub e [TEAM_COORDINATION.md](TEAM_COORDINATION.md) antes de atribuir trabalho ou atualizar o estado de qualquer marco.

## 7. Definition of Done (DoD) para qualquer BUILD

1. Critério de usuário demonstrável, comportamento esperado e critérios de rejeição definidos antes da mudança.
2. Diff mínimo, sem alterar outras frentes; SHA base e head registrados.
3. Testes determinísticos para caso feliz, falha, corrida e regressão; CI verde no **head exato**.
4. Se aplicável, teste real com APK SHA-256, aparelho, Android, baseline de dados, resultado e restauração de configurações.
5. Para mudanças de fonte: não introduzir aceitação de fato sem evidência e não piorar tratamento honesto da ausência.
6. Para edições: confirmação explícita + rollback/undo compatível, sem perda de dados; migração separada com testes quando inevitável.
7. PR descreve limitações, riscos e o que fica para a próxima fase. **Sem merge/tag/release/versionCode sem autorização.**
8. Após merge autorizado: revalidar `main` + CI pós-merge, atualizar o estado neste roadmap via PR de documentação.

## 8. Riscos, hipóteses e decisões pendentes

| Tipo | Item | Encaminhamento |
| --- | --- | --- |
| **Decisão de produto** | Mentor pedagógico; autoria; somente TNM/jw.org para fatos; voz opcional e acessível | Preservar |
| **Risco crítico** | Referência válida sem apoio semântico, ou memória/usuário contaminando verificador | TRUST-0/1/2 |
| **Risco de integridade** | Aceite/truncamento em `agreedApproach`; histórico de decisões sem seção | PR #8 e 1C.2.1 |
| **Decisão técnica pendente** | Ledger local versus backup/sync; fontes de verdade e migração Room 26→27 | Discovery 1C.2.1 antes de código |
| **Decisão de UX pendente** | “Limpar conversa” apaga memória? edição manual invalida quais decisões? | 1C.2.2 |
| **Hipótese** | Três vistas simplificam o editor; feedback visual reduz confusão; voz realmente facilita aprendizado | Testes com usuários |
| **Hipótese** | Verificação semântica tem cobertura/latência/custo aceitáveis | TRUST-2 |
| **Proposta financeira** | Gratuidade + contribuições voluntárias + BYOK + backend de quotas | COST, após medições |
| **Princípio de seleção** | Experiência e confiança acima da potência/marca do LLM; modelo mínimo suficiente | COST-EVAL com gates de qualidade e custo total por jornada aprovada |
| **Otimização de experiência** | Saudações isoladas sem API e respostas de profundidade proporcional à intenção | COST-UX: roteamento conservador, orçamento adaptativo, testes de falso atalho e regressão TRUST |

## 9. Próximo checkpoint e manutenção do roadmap

**Coordenação oficial em 23/11/2026, reconciliada em 25/11/2026:** PR #46 integrado à main no commit 52e75373; governança #55 (carta do coordenador + DECISIONS) integrada em 24/11. Cinco agentes A–E com QA distribuído, revisão cruzada, integração condicionada ao gate de risco e aprovação expressa. `main` observada em `b23d334418cf0c615e4d7cc7f981441b9197dfff`; #53/#58 integrados e #52 integrado convencionalmente com HEAD certificado `197560b1`, CI pré-merge 4/4 SUCCESS, [equivalência 6/6 aprovada por C](https://github.com/guilhermemellojw/better-talker/pull/52#issuecomment-7158439623) e CI Android pós-merge pendente; #11 e #54 abertos. S1/S2/S4 identificados como P1 de segurança factual, pendentes de reprodução e correção. **Estado real das cinco camadas:** integração ampla; certificação host_only predominante; validação física (BT-E2E-001) `MAN NÃO EXECUTADO`, instrumentado apenas #43 4/4; prontidão de distribuição **não demonstrada**. O gate do PR #10 é a revisão editorial reconciliada (esta proposta) e a autorização expressa do mantenedor; este ajuste não encerra marcos nem autoriza merge de código.

**Checkpoint histórico de 20/11/2026 (não executar como instrução atual):** Agente A — executar somente o P6 no PR #33 (sem merge), garantindo que a indisponibilidade/incompatibilidade do dossiê não reintroduza contexto de outra seção; executar testes adversariais, JVM, lint, builds, CI no HEAD exato e declarar instrumentados não executados quando for o caso. Coordenador — revisar P6 e revalidar base, conflitos, CI e testes antes de qualquer autorização de merge. Em paralelo, revisar PR #34 pelos contratos e integração sem confundir código puro com leitor/UI implementados. TRUST-2B3B-A (#31) já está integrado; prosseguir nos próximos gates sem inferir verificação semântica concluída.

**Checkpoint histórico de 17/11/2026 (não executar sem nova verificação):** revisar HEAD/CI do PR #8 e #9; solicitar apenas correções pontuais, integrar **somente com autorização**; lançar TRUST-0 como discovery independente; depois UX-2.3. Ao avançar, registrar **data UTC, base/main SHA, PR/head, CI, device, decisão de merge e evidências**. Nunca marcar “concluído” apenas porque um agente disse que executou; conferir GitHub e, quando relevante, artefatos.

**Esforço global — registro histórico, não prazo atual:** as faixas de 8–12 semanas (piloto controlado), 4–6 meses (beta da visão) e 6–12+ meses (operação ampliada) foram formuladas no contexto original e **não devem ser lidas como cronograma vigente**. O trabalho restante é estimado separadamente em §4 por dependências e complexidade, não por contagem de PRs. Replanejar após TRUST-0 e medições de custo, com autorização do mantenedor.

**Leituras de apoio:** [TEAM_COORDINATION.md](TEAM_COORDINATION.md) · [AGENT_HANDOFF.md](AGENT_HANDOFF.md) · [FREEZE.md](FREEZE.md) · [VISION.md](VISION.md) · [README](../README.md).

**Critério de norte:** “Agora eu entendo melhor como preparar e apresentar meu próprio discurso.”

## Adendo — diretriz de engenharia da automação P52–P55 (07/12/2026)

A meta de planejamento da automação dos agentes é 26/12/2026, sem garantia de entrega e sem alterar marcos do produto. Aplicar [D-012 / Política Open Source](operations/AUTOMATION_OPEN_SOURCE_POLICY.md): P52 prioriza certificação e arquitetura existente; P53 avalia seletivamente gestão de modelos/provedores/franquias e distribuição; P54 privilegia componentes menores de supervisão e recuperação; P55 preserva independência e isolamento por projeto. Limitar a avaliação externa a duas horas acumuladas por missão, somando todas as soluções e agentes participantes, salvo autorização expressa e prévia do mantenedor. Não antecipar fases, criar missões de pesquisa desnecessárias, substituir componentes homologados ou ativar fallback P52. LiteLLM e OpenCode SDK são exemplos a avaliar na P53, não dependências aprovadas. Este adendo documental não declara progresso, não muda prioridades do produto e não autoriza execução ou merge.
