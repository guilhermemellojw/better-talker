# Fase 5 — Painel de aprovação (desenho)

Data: 29/12/2026. Estado: desenho para aprovação do mantenedor.
Nada aqui está construído ou ligado; cada corte exige autorização
expressa (D-016).

## Objetivo

Fechar a visão do aprovador (D-016): Guilherme só autoriza merges e
decisões importantes. Hoje ele ainda aprova cada proposta colando
comando no terminal e lê estado em journal/JSON. A Fase 5 troca isso
por um painel local onde ele vê, aprova, pausa, retoma e conversa —
sem terminal, sem copia-e-cola.

Critério de sucesso: uma semana em que Guilherme só tocou em
aprovações no painel (merge, decisão importante, escalação), sem
abrir terminal para a automação andar.

## O que o painel mostra (somente leitura primeiro)

- Fila: missões pendentes, rodando (agente, modelo, tentativa, tempo,
  último progresso), pausadas e concluídas, com resultado em arquivo.
- Propostas do coordenador aguardando aprovação, com escopo fechado,
  paths e critério de aceite visíveis antes do toque.
- Escalacoes num lugar só: pronto_para_merge (com link do PR e CI),
  MODEL_LIMITED, UNKNOWN, teto atingido, CI vermelho, ambiguidade.
- Orçamento do dia e do ciclo: missões, tokens, custo pago, com
  alerta antes de estourar — não depois.
- Desempenho por modelo base e tipo de tarefa: sucesso, limite com
  zero tokens, resposta vazia, custo. Alimenta AUTO-9.
- Estado dos serviços: despachante, publicador, instância OpenCode.

## Controles (cada um com confirmação e registro)

- Aprovar proposta (enfileira respeitando PAUSED e orçamento).
- Pausar/retomar a fila (kill switch em duas camadas já existe).
- Interromper processo/missão em andamento.
- Retomar missão MODEL_LIMITED (AUTO-7): reenfileira do checkpoint em
  outro modelo, sem gerar missão nova manualmente; teto de tentativas
  configurável até 5.
- Autorizar merge pela interface: só com CI verde e revisão aprovada;
  registra quem autorizou, quando e qual PR/head. Silêncio nunca é
  aprovação. Schema/TRUST/release continuam exigindo decisão expressa
  fora do toque rápido.
- Ajustar tetos do dia/ciclo com valores visíveis e efeito imediato.

## Conversa com supervisor/mentor (P57 / AUTO-6)

- Papel distinto dos executores: contexto de backlog, decisões e
  resultados (somente leitura); propõe itens e missões; nunca mergeia
  nem decide pelo mantenedor.
- Chapéu mentor: explica escalações e reprovações em opções reais,
  ensina no caminho e desenvolve raciocínio antes de virar missão.
- Conversa mora no painel; proposta nascida da conversa entra na
  mesma caixa de aprovação.
- **Frente 3 implementada — Mentor / Supervisor LLM read_only na Mesa
  de Decisões (`data-mentor-panel`, `data-mentor-mode="llm_read_only"`,
  `GET /api/mentor`, `POST /mentor-ask` assíncrono e `POST /mentor-clear`)**:
  `mentor_brief` constrói o contexto sanitizado de fatos (`result_summary`
  com 15 chaves, `pending_decisions`, `config_status`, `ops_status`) com
  `context_sha256`, sem PW/password/token/credential nem paths absolutos
  do host. `coord_mentor.py` (stdlib, sem importar coord_dispatcher/panel)
  mantém sessão OpenCode local em `location=<worktree>` com política
  somente leitura (deny-all + read/glob/grep + question; sem
  edit/write/bash/shell/subagent), valida modelo/agente/location,
  aplica teto diário de mensagens/tokens sob lock (`reserva + rollback`),
  usa resposta estável, guarda histórico/usage em `<state>/mentor/` e
  audita `mentor_ask` em `approvals.jsonl` (tokens, model_ref,
  context_sha256, session_id). `clear_session` arquiva o histórico em
  `<project>-<ts>.json` sem apagar evidência.
- **Configuração opt-in**: `mentor_enabled=false` por padrão,
  `mentor_max_messages_per_day=20`, `mentor_max_tokens_per_day=200000`,
  `mentor_timeout_seconds=120`, `mentor_model_ref` opcional (padrão free
  `opencode/muse-ember-1.1-free#high`; `opencode-go` só com D-014).
  Desligado aparece como badge `info` (não pendência nem `warn`).
  Nenhum botão do mentor executa ação: ele só explica e sugere opções;
  AUTO-12 permanece desligado e o mentor não ganha autonomia.
- **Ponte com o coordenador (follow-up)**: o mentor é a ponte entre o
  usuário e o coordenador, sem ganhar autonomia. `coordinator.explain_state`
  é somente leitura e explica por que cada proposta existe, o que ainda
  exige decisão humana e o uso dos ciclos; o contexto do mentor inclui
  esse `explain_state` sanitizado. Uma ideia nascida da conversa pode ser
  salva como `mentor_intent` em `<state>/mentor/intents/` (0600, dedup por
  impressão digital, evidência preservada), aparece na Mesa de Decisões
  com `kind="mentor_intent"` e `action="forward"` e só é encaminhada com
  clique humano explícito em `POST /mentor-forward` (com `askConfirm` no
  painel). O encaminhamento revalida `validate_mission`,
  `classify_risk=low`, `ESCALATION_KEYWORDS`, D-014, `budget_block`,
  PAUSED (raiz e `dispatcher/PAUSED`), trava de paths/WIP e dedup; em vez
  de enfileirar, registra/valida uma proposta do coordenador em
  `proposals/` para aprovação humana separada, audita `mentor_forward` em
  `approvals.jsonl` e mantém a intenção arquivada como evidência. A
  aprovação da proposta continua sendo outro clique humano no cartão
  existente; nenhuma missão é enfileirada ou executada pelo mentor.

## Correções que nascem das lições do BL-093

- AUTO-7: retomada de MODEL_LIMITED com um toque; missão limitada sem
  tokens não consome o mesmo orçamento de missão útil nos tetos.
- AUTO-8: detector de repetição/falta de progresso — texto novo,
  ferramenta chamada e arquivo alterado como sinais; repetição alta
  com zero progresso interrompe, quarentena o modelo base e retoma em
  outro pelo checkpoint.
- AUTO-9: rotação ponderada por sucesso recente por modelo base e
  tipo de tarefa, com exploração ocasional de modelo novo com teto.
- Resultado de missão: veredito e defeitos no topo, detalhe depois —
  truncamento não pode esconder o defeito.
- Teto pago: padrão pequeno e visível (franquia Go), não zero cego;
  DeepSeek Flash provou em campo a custo registrado zero. Elevar ou
  zerar continua decisão do mantenedor, no painel.

## Instância OpenCode como serviço

Hoje a instância depende de terminal aberto e cai à noite. Fase 5
inclui unidade systemd --user supervisionada para o OpenCode, com
credencial cifrada (systemd-creds), endpoint fixo local e reinício
automático — mesmo padrão do despachante e do publicador. Senha nunca
em chat, log ou argv.

## Forma técnica proposta

- Servidor local pequeno (Python, sem dependência nova pesada) lendo
  o estado existente em ~/.local/state/better-talker/ e escrevendo só
  pelas mesmas funções que os CLIs já usam (aprovar proposta, PAUSED,
  tetos). Nenhuma fonte de verdade nova.
- Interface web local (127.0.0.1), página única, sem build; animações
  depois, como o mantenedor desenhou.
- Token local de acesso; nada exposto fora da máquina.
- Auto-enqueue continua desligado até o painel provar visibilidade;
  ligar é decisão separada, com kill switch exercitado antes.

## Cortes propostos (cada um com prova em campo)

1. Painel somente leitura: fila, propostas, escalações, orçamento,
   serviços. Prova: Guilherme acompanha um ciclo inteiro sem journal.
2. Controles de aprovação/pausa/retomada (AUTO-7) e tetos. Prova:
   ciclo inteiro aprovado só pelo painel.
3. Instância OpenCode como serviço supervisionado. Prova: reboot/login
   sem terminal e fila andando.
4. Autorizar merge pela interface + conversa supervisor/mentor
   (AUTO-6). Prova: semana só tocando em aprovações.
5. AUTO-8 e AUTO-9 com os dados que o painel já mostra.

## Fora de escopo desta fase

- Backlog autônomo (Fase 6) e isolamento por projeto (Fase 7/P55).
- P56 governança completa: volta depois, organizando o que provou.
- Testes físicos Android: desenho em camadas próprio.
