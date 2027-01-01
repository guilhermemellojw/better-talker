# Painel de aprovação — Fase 5

Servidor local pequeno, sem dependência nova, lendo o estado existente
em `~/.local/state/better-talker/`. Desenho completo em
`PHASE5_DESIGN.md`. Merge continua fora do painel até corte próprio
com autorização expressa (D-016).

## Rodar

```bash
cd ~/Documentos/better-talker/repo
python3 .opencode/scripts/coord_panel.py            # http://127.0.0.1:8765
python3 .opencode/scripts/coord_panel.py --once     # snapshot JSON
```

Só escuta em `127.0.0.1`; nada exposto fora da máquina. Atualizar a
página relê o estado. `BETTER_TALKER_REPO` aponta o repo usado ao
aprovar proposta (padrão `~/Documentos/better-talker/repo`).

## Corte 1 — somente leitura (provado em campo em 29/12/2026)

Orçamento/tetos, escalações com link do PR, propostas, missões com
estado/modelo/motivo de pausa e resultados com veredito.

## Corte 2 — controles

- **Aprovar proposta** aguardando: chama o mesmo
  `--approve-proposal` do coordenador; respeita PAUSED e orçamento.
- **Pausar/retomar fila**: arquivo `PAUSED` (kill switch existente).
- **Retomar missão `MODEL_LIMITED`/`BLOCKED_LIMIT`** (AUTO-7):
  dispara `coord_dispatcher.py --resume-limited` em segundo plano
  (reconciliação somente leitura, checkpoint reaproveitado, exclusão do
  modelo base limitado, teto renovado explicitamente sob lock e
  auditoria em `approvals.jsonl`), sem reenfileirar `-R1` cego. A
  confirmação na interface explica o caminho e o aviso (`showToast`)
  informa o início; escrita ambígua bloqueia em `UNKNOWN` sem reenvio.
- Filtros: uso do dia calculado das avaliações, fila só pendente,
  propostas só aguardando aprovação.

Prova do corte: ciclo inteiro aprovado só pelo painel, sem terminal.

## Corte A — office-first landing

- `/` abre a **sala** do projeto padrão (o prédio continua acessível pelo
  mini-mapa no header, pelo botão **Prédio** e por `/hoje`; `/projetos`
  lista os projetos).
- Header traz o **mini-mapa do prédio** com salas, luz, pendências e link
  para a sala atual.
- **Attention strip** no topo do landing resume o que precisa de atenção
  e já inclui `mentor_intent` (intenções do mentor) além de propostas,
  perguntas, escalações e missões limitadas; clicar abre a Mesa de
  Decisões.
- As zonas **Mesa de Decisões**, **Build/Infra** e **Arquivo** viram
  **drawers** acessados pelos botões da sala; Estações worker continuam
  no piso. Drawer tem `aria-controls`/`aria-expanded`, backdrop, foco no
  fechamento, `Esc` fecha e o estado aberto sobrevive ao refresh.
- Nada de ação automática nova: a atenção global e o drawer continuam
  usando os mesmos endpoints POST com confirmação (`askConfirm`).

## Corte D — Coordenação, papéis por missão, dossiê e delegação

- **Coordenação no centro**: personagem distinto dos bonecos worker (`class="coordination-doll"`, `data-coordination-character="center"`), sem virar assento de missão (`not_a_seat=true` nos APIs). Estado real derivado de `coordinator.explain_state`/`pending_decisions` (ociosa, aguardando decisão humana, acompanhando missões, pausada ou bloqueada); clique abre a Mesa de Decisões/`explain_state`, sem ação automática.
- **Papéis por missão**: derivados de `coordinator.stage`, `task_type` e `agent` (`Diagnóstico`, `Implementação`, `Revisão`, `Correção`, `Publicação`, `Coordenação`, `Execução`, `Sem missão`), expostos no boneco (badge + `aria-describedby` + tooltip), na linha do tempo, em `/api/scene` e `/api/agents`.
- **Dossiê de memória por assento**: `seat_dossier` **somente leitura e determinístico**, derivado de `state.json`, `results/` (+vereditos), `proposals/` e `approvals.jsonl`; limitado a 12 itens / 12 mil caracteres, sanitizado (sem PW/password/token/credential/paths absolutos), sem `<state>/memory/`, sem LLM e sem POST de escrita. Exposto em `details.seat-dossier` (com digest e link JSON) e em `GET /api/seat-dossier?project=...&seat=worker-N`, além de resumo em `/api/scene`/`/api/agents`.
- **Seta de delegação**: SVG acessível (`role="img"` + `aria-label`/`title`/`desc`, `pointer-events:none`) ligando a Coordenação aos assentos com missão ativa; recalculada pelo `/api/scene` (`updateDelegation`), sem clique executável.
- **Superfície**: sem novo endpoint POST (`/seat-note` não existe) e sem mutação de `state.json`/`queue/`.

## Corte B — boneco rico, Tasks TV e quadro "Tarefas de hoje"

- **Boneco rico**: worker-N ganham rosto/cabelo/olhos/boca, braços animados ao digitar, gola, prop de estado (`⌨`, `⚠`, `🧹`, `☕`...) e papel visível (`doll-role` + `aria-describedby`) mantendo `desktop`/classes de estado e o diálogo de modelo.
- **Tasks TV**: monitor na sala (`data-tasks-tv`, `role="region"`) com tarefas ativas (até 3), fila e resumo de hoje; atualizado pelo `/api/scene` via `updateTasksTv`, somente leitura.
- **Quadro "Tarefas de hoje"**: painel derivado de `state.json` + fila (`_today_tasks`, `_tasks_board_html`), agrupado em Em execução / Na fila / Concluídas / Atenção, com papel, agente/assento/modelo, veredito quando houver e link de resultado; dia local, somente leitura, sem mutação.
- `/api/scene` e `/api/agents` expõem `tasks_tv` e `tasks_today`; `/api/agents` mantém `coordination`, papéis e dossiês.

## Corte C — drawers de decisões/mentor sobre a sala + timeline/replay leve

- **Drawers sobre a sala**: a Mesa de Decisões ganha abas **Decisões / Mentor / Supervisor** (`data-drawer-tabs`, `data-drawer-section-switch`) e botão próprio **Mentor / Supervisor** (`data-drawer-open="mentor"`) que abre o mesmo drawer e foca o `data-mentor-panel`; o drawer fica acima da sala sem filtro de luz que o apague (`.zone-drawer...{filter:none}`, filtro só nas zonas de fundo).
- **Timeline/replay leve**: drawer `zone-timeline` (`data-zone-drawer="timeline"`, botão `data-drawer-open="timeline"`) com `_timeline_events` derivado somente leitura de `state.json` (despacho/estado), `results/` (veredito), `proposals/` e `approvals.jsonl`; cronológico, limitado aos últimos 80 eventos, sanitizado (segredos/paths absolutos), determinístico com digest. Controles `Anterior`/`Reproduzir`/`Próximo` + `aria-live` percorrem os eventos apenas no cliente (`timelineSelect`/`timelinePlayToggle`/setas do teclado), sem nenhum POST nem ação automática.
- **API**: `GET /api/timeline?project=...` retorna o mesmo payload somente leitura; sem superfície de escrita nova.

## Visual animado, sessão ao vivo e PWA (29/12/2026)

Pedido do mantenedor: painel animado com agentes trabalhando numa
casinha/escritório, ver exatamente o que o agente está fazendo (como no
OpenChamber) e pensar em PWA.

- Cena no topo: agentes A e B nas mesinhas — digitando com balão da
  missão quando RUNNING, dormindo com "Zzz" quando MODEL_LIMITED, café
  quando ociosos; quadro com propostas aguardando, porta com
  escalações, jarra com uso do dia; fila pausada apaga as luzes.
- A cena atualiza sozinha a cada 4 segundos via `/api/snapshot`.
- Toque num agente trabalhando abre a sessão ao vivo: o servidor busca
  `/api/session/{id}/message` na instância OpenCode e devolve
  raciocínio, texto e ferramentas (nome, status, entrada resumida),
  atualizando a cada 3 segundos. A senha vem do ambiente do servidor
  (`PW` ou `OPENCODE_SERVER_PASSWORD`) e nunca vai para a página.
  Para a visão ao vivo funcionar, suba o painel com a senha no
  ambiente, a partir da raiz do repo:
  `PW="$PW" python3 .opencode/scripts/coord_panel.py`.
- PWA: `/manifest.webmanifest`, `/icon.svg` e `/sw.js` (service worker
  só para a casca; `/api/` nunca é cacheado). Instalável como app no
  próprio computador. Acesso pelo celular continua fora: o painel só
  escuta `127.0.0.1` até decisão expressa com token.

## Corte E1 — composição responsiva e legibilidade

- **Palco viewport-first (desktop ≥1200px):** a sala ocupa a largura útil e
  `min-height: calc(100vh - 14.5rem)`; o SVG do escritório escala dentro da
  moldura, sem coluna vazia à direita. HUD único no topo com `N precisa de
  você` (discreto em 0, destacado com pendência), barra fina de uso do dia e
  `PAUSED` só quando pausado. Badges de configuração (modelo fixo, DEV-WINDOW,
  AUTO-12, mentor, timeout, restantes) saem do fluxo principal e vivem na
  seção **Configuração** do drawer **Build/Infra**.
- **Janela não maximizada / tablet (720–1199px):** sidebar colapsa em barra de
  ícones com botão `☰` (abre menu off-canvas com backdrop; `Esc` fecha e foco
  volta); topbar compacta; HUD em até duas linhas; sala com `min-height: 60vh`
  e viewBox escalado; drawers com `min(420px, 90vw)`, backdrop e foco
  restaurado. Zero scroll horizontal em 1024×640 e 900×600.
- **Mobile (<720px):** o palco vira **cartões** `worker-1..N` (boneco, papel,
  estado, modelo, ações **Modelo/Sessão/Dossiê**) com alvos ≥44px; SVG do
  escritório fica opcional/recolhível atrás de **Ver sala** (mesma verdade de
  dados); **Tasks TV** e **Tarefas de hoje** aparecem em listas; os drawers de
  zonas (Decisões, Mentor, Build/Infra, Arquivo, Timeline) e o drawer do
  assento viram **bottom-sheet** `100vw` com `max-height: 85vh` e scroll
  interno.
- **Sem caixas vazias “0”:** HUD compacto, `Precisa de atenção`, `PRs abertos`
  e colunas vazias de Tarefas de hoje só aparecem com conteúdo; `aria-live`
  permanece para anunciar pendências quando surgirem.
- **Cenário sem colisões:** placa retangular opaca da **Coordenação** com
  título/estado curto; tags (`propostas`, `escalações`, `missões · tokens`)
  numa faixa única da moldura; **Tasks TV** integrada na moldura (sem overlay
  solto sobre o SVG); rótulos de papel legíveis; legenda de lighting discreta
  no rodapé.
- **Drawer do assento:** lista de assentos, `<details data-seat-timeline>` e
  `<details class="seat-dossier">` saem do palco principal e ficam no drawer
  aberto pelo clique no boneco (ou ação **Dossiê** no mobile), com o mesmo
  conteúdo somente leitura e link JSON por assento.
- **Backlog:** `backlog_items()` lê `Estado/próxima ação:` de cada seção
  `### ID — título` e oferece somente itens `pronto` (ou sem o campo);
  concluído/adiado/bloqueado/em-ciclo ficam fora do seletor. Sem itens prontos,
  o painel mostra **Nenhum item pronto no backlog** e o botão fica desabilitado.
- **Acessibilidade e limites:** `clamp()` para tipografia/espaçamento (meta
  ≥12px; estado/título ≥14px), alvos ≥44px, `prefers-reduced-motion`,
  `prefers-contrast:more`, PT-BR, `_esc`, `127.0.0.1` e APIs atuais mantidos;
  nenhum backend novo ou mutação de `state.json`/fila.

## Corte E1-B — Piso HRM em grade, sem scroll no main

- **Palco único `hrm-floor` com `height: 100dvh`/`100%` e `overflow: hidden`**
  (desktop e tablet ≥720px): `body[data-page="project"]`, `.app-shell`, `.app-main`,
  `main#main` e `#scene-region` formam coluna flex de altura fixa; o conteúdo
  principal é só o piso, sem `project-lower` nem seções empilhadas. O harness
  CDP valida `main.scrollHeight <= main.clientHeight` e
  `documentElement.scrollHeight <= innerHeight` em 1920×1080, 1024×640 e
  900×600 (mobile <720px mantém rolagem vertical de cartões/listas).
- **Regiões HRM:** `data-hrm-hud` (atenção + uso do dia), `data-hrm-program`
  (PROGRAMA: Tasks TV e contagem de tarefas de hoje), `data-hrm-rails`
  (TRILHOS · OPERÁRIOS), `data-hrm-peripherals` (PERIFÉRICOS: botões de
  drawer) e `data-hrm-footer` (rodapé: tags, Fila ativa/pausada e legenda).
- **Piso em grade:** o canvas isométrico SVG foi substituído por
  `.hrm-floor-grid` em CSS grid com fundo de grade/trilhos e tiles
  `.hrm-worker-tile` (um por `worker-N`, inclusive Coordenação em
  `.hrm-coordination-tile`); sem `<polygon>`/`room-svg` isométrico. A arte
  detalhada (bonecos-operários, tiles e trilhos animados, slot do build gate)
  fica para o E2, sobre esta estrutura.
- **Auxiliares em drawer:** Tarefas de hoje, Precisa de atenção, Orçamento,
  fila, backlog (filtrado), PRs, Missões e Resultados saem do fluxo principal
  e passam para o drawer **Operação** (`zone-ops`, botão em PERIFÉRICOS).
  Drawers existentes (Decisões/Mentor, Build/Infra com Configuração, Arquivo,
  Linha do tempo, Assento) permanecem laterais sobrepostos no desktop/tablet e
  bottom-sheet `100vw`/`85vh` no mobile, com backdrop, `Esc` e foco restaurado.
- **Mobile preservado do E1:** cartões `worker-1..N` (Modelo/Sessão/Dossiê),
  PNG de piso em grade opcional via **Ver sala**, alvos ≥44px e zero scroll
  horizontal; sidebar em barra de ícones com `☰` em 720–1199px.

## Corte E2 — arte gamificada sobre a grade, dados reais

- **Bonecos por papel:** cada `.hrm-worker-tile`/`.seat-mobile-card` deriva o
  papel real da missão (`coordinator.stage`, `task_type`, `agent`) e aplica
  cor de destaque e engrenagem própria (`Diagnóstico 🔎`, `Implementação 🛠`,
  `Revisão 👓`, `Correção 🩹`, `Publicação 📤`, `Coordenação ◆`,
  `Execução ▶`, `Sem missão ☕`) sobre a grade HRM; sem SVG isométrico.
- **Tiles de comando:** `READ`, `COMPILE`, `REVIEW`, `PATCH` e `PUBLISH`
  mostram contagens/estados derivados apenas de missões/fila/PRs/propostas
  reais (`data-command-*`); nenhum ponto, XP ou dependência fictícia.
- **Build gate real:** `COMPILE` lê o semáforo `build-locks/build-slot-N.lock`
  com `flock(LOCK_EX|LOCK_NB)` somente leitura (sem criar/alterar lock) e
  respeita `max_parallel_builds` (1–2) de `auto.json`; exibe `slot N/M` e
  estado `livre`/`parcial`/`ocupado`/`sem estado local`.
- **Trilhos e recarga reais:** `.hrm-rail-flow` só anima quando existe assento
  com missão ativa (`working`/`dispatching` com `mission_id`);
  `prefers-reduced-motion` desliga os pulsos. **Recarga** soma
  `model_limits[*].cooldown_until` futuros (# ativos e restante);
  **Energia do dia** usa `usage` real contra os tetos diários de `auto.json`
  (percentual restante e nível normal/warn/over/sem limite).
- **Mobile zero-scroll:** em `<720px` o palco fixa `100dvh` com
  `overflow:hidden` (documento sem scroll vertical), mostra a faixa
  **Missão ativa**, apenas os 2 primeiros cartões e os controles
  **Ver sala**/**Todos**; os demais assentos ficam no drawer **Operação**
  (`data-ops-seats`). Alvos de toque ≥44px; o harness CDP passa a validar
  `documentElement.scrollHeight <= innerHeight` também em 390×844.

## Corte E3 — motor numerado 01..07, IN/OUT e acabamento visual

- **Tokens e legibilidade:** `:root` ganha `--gap-xs…lg`, `--radius`/
  `--radius-sm` e `--font-mono`; gaps explícitos em flex/grid, `min-width:0`
  e `ellipsis`/`title` nos textos longos (breadcrumb, comandos, papéis,
  modelos, periféricos e rodapé).
- **Cabeçalho e HUD:** breadcrumb compacto em 1 linha
  `Central de operações / Better Talker / HEAD` (SHA real em
  `data-head-sha`/`title`; texto legado preservado para acessibilidade) e HUD
  em linha única balanceada (detalhe de uso truncado com `title` em telas
  estreitas; `Uso do dia` continua vindo de `usage` × tetos).
- **Tiles de comando separados:** `READ · 00 ativo(s) · 0 na fila`,
  `COMPILE · 1/1 slot · livre` etc. com `.cmd-code` e `.cmd-body`
  separados por `gap ≥ .5rem` no desktop/tablet e `.3rem` no mobile; nunca
  colam nome e meta (`READ00`/`COMPILE1/1slot`). Dados seguem derivados de
  missões/fila/PRs/propostas e do `flock` somente leitura do build gate.
- **TRILHOS/PERIFÉRICOS/RODAPÉ:** grade com `align-content:start`, tiles de
  altura equalizada, papel/estado/modelo em linhas fixas com ellipsis,
  `Coordenação · ociosa` sem duplicação e trilho passando pelos centros dos
  tiles; periféricos sem scrollbar interna (itens compactos e botão **Mais**
  acionado só se houver overflow, abrindo Operação) na mesma altura da coluna
  de trilhos; rodapé `nowrap` em 1 linha
  `Energia do dia · % restante, Recarga · N em recarga · tempo`, legenda sem
  corte no desktop, um único pill e contagens antigas (`room-tags`) removidas
  visualmente.
- **PROGRAMA 01..07:** `01 DIAG → 02 IMPL → 03 REV → 04 CORR → 05 PR →
  06 CI → 07 MERGE` derivado de `coordinator.explain_state`/`state.json`.
  O passo atual (`data-program-current-step`, `.is-current`, `aria-current`)
  e o ponteiro `▶` (`.hrm-program-pointer`) só aparecem quando existe missão
  ativa com etapa reconhecida; sem missão ativa o estado é
  `data-program-waiting="true"` com **aguardando** discreto, sem inventar
  etapa. `program` também é exposto em `/api/scene` e atualizado pelo JS.
- **IN/OUT reais:** `IN` conta `proposals/` + `queue/` e abre o drawer
  **Decisões**; `OUT` conta `results/*.md` de hoje + PRs abertos e abre o
  drawer **Arquivo** (`data-hrm-in`/`data-hrm-out`, `data-in-*`/`data-out-*`),
  em dois blocos compactos na moldura, sem scroll e sem step-through (a
  timeline permanece no drawer).
- **Testes/CDP:** novos testes E3 no `test_coord_panel.py` (total 118) e
  harness CDP 4 faixas validando zero overflow/scroll, gap mínimo dos
  comandos, ponteiro = etapa real (ou `aguardando`), IN/OUT contra os
  diretórios reais, periféricos/rodapé sem scroll e breadcrumb/HUD compactos.

## Corte E4 / office-palco — sala isométrica como palco + moldura HRM

- **Palco restaurado:** o SVG isométrico de `e53a24c1` (`room-svg station-svg
  hrm-room-svg`, viewBox 760×380, piso/paredes em perspectiva e mesas
  `data-svg-desk`) volta ao centro da moldura HRM; os bonecos ricos/por papel
  do E2 seguem em `.hrm-worker-tile.hrm-iso-seat` sobre o palco, com engrenagem,
  prop, estado, papel, modelo e `data-seat-cooldown`/`.hrm-tile-cooldown`
  quando o modelo do assento está em recarga real (`model_limits`).
- **Coordenação e trilhos:** Coordenação ocupa o centro do piso com placa
  opaca `Coordenação · <estado curto>` sem duplicação; `.hrm-rail-flow` e
  pulsos só ficam visíveis com `data-rail-active="true"` (missão ativa),
  `prefers-reduced-motion` desliga a animação; delegação SVG aponta para os
  assentos ativos.
- **Moldura:** HUD em 1 linha, `PROGRAMA` 01..07 com ponteiro/aguardando,
  `IN/OUT` reais, `PERIFÉRICOS` compactos e rodapé em 1 linha continuam ao
  redor do palco; tags de resumo (propostas/escalações/uso) ficam na faixa da
  moldura (`data-palco-frame`), nunca sobre os bonecos; **Tasks TV** fica no
  painel `PROGRAMA` como monitor da moldura, sem overlay solto sobre o palco.
- **Sem cortes em janela estreita:** palco com `aspect-ratio: 760/380` e
  `width: min(100%, 92vh)` (112vh em telas altas), sem `overflow` cortando
  cards; em `720–1199px` com altura ≥900px (ex.: 976×1080) a moldura empilha
  palco → programa/periféricos → rodapé; em `<720px` os cartões seguem padrão
  e **Ver sala** vira toggle do palco (`Recolher sala`), ocultando os cartões
  enquanto o palco está aberto; ações dos cartões viram segmented compacto
  (ícones ⚙/▶/▤ + rótulos, alvo ~35px).
- **Matriz CDP ampliada:** 1920×1080, 1366×768, 1024×640, 976×1080, 900×600
  e 390×844 validam `overflowX=false`, `mainNoScroll`, `docNoScroll`,
  `scrollWidth<=clientWidth` e `scrollHeight<=clientHeight` em todas as
  regiões HRM e cards de assento, além de ponteiro = `coordinator.stage` e
  IN/OUT contra `proposals/`, `queue/` e `results/`.

## Confiabilidade do painel — PR A (`fix/panel-reliability`)

- **`_pr_state` tri-estado fail-closed:** `open` / `closed` / `unknown`
  (`_normalize_pr_state`/`_load_pr_state`), cache com validade de 60s
  (`_PR_STATE_TTL_SECONDS`) e atualização em segundo plano; `gh` ausente,
  falha, timeout, código de saída ≠ 0 ou JSON inválido resultam em `unknown`.
  Cache expirado devolve `unknown` até a nova consulta concluir (não reusa
  `open` vencido).
- **`_pending_escalations`:** só mantém como decisão pendente escalação de PR
  **open**; `closed` descarta; `unknown` (inclusive `None` legado) não entra
  em `/api/decisions`, decisões, HUD ou contagem de atenção — sem
  `merge_pr` fantasma após restart com `gh` indisponível.
- **Limpeza:** removida a definição duplicada/sombreada de `building_api`
  (mantida a efetiva) e removidos os helpers mortos `_legacy_position`,
  `_agent_status` e `_question_block` (zero uso em produção; testes ajustados
  para comportamento real de renderização/atenção).

## PR B — a11y/nav/legibilidade (`fix/panel-a11y-nav`)

- **Abas Mesa de Decisões:** substitui `role="tab"`/`aria-selected` sem
  `tablist/tabpanel` por botões de seção honestos com
  `aria-expanded`/`aria-controls` e `data-drawer-section-switch`; JS atualiza
  `aria-expanded` e foca/rola a seção alvo.
- **Roteamento de atenção:** itens `model_limited` do strip abrem `Operação`
  (`#attention-region`, onde estão Retomar/Descartar) em vez de `Decisões`;
  worktree suja abre `Arquivo`; demais abrem `Decisões`. O botão de contagem
  mantém atalho para a Mesa de Decisões com tooltip explícito.
- **`aria-live` seletivo:** removido `aria-live="polite"` de `#seat-status`
  e `#attention-region`; adicionado `#panel-announcer` (`sr-only`,
  `role=status`, `aria-live=polite`) para anúncios pontuais.
- **Breakpoints/legibilidade:** unificação de `max-width:719px` para
  `max-width:720px`; tooltips/labels HRM (`PROGRAMA`, `TRILHOS · OPERÁRIOS`,
  `PERIFÉRICOS`, `Tasks TV`, `Prédio/Visão geral do prédio`) preservando o
  vocabulário HRM com orientação de tarefa.

## PR C — perf/panel-lazy (fatia inicial)

- **HTML inicial menor:** operações pesadas (tabela de missões/resultados) e
  timeline deixam de ser pré-renderadas; o shell carrega placeholders
  `data-lazy-fragment="ops|timeline"` e busca
  `/api/panel-fragment?project=&name=` ao abrir o drawer.
- **Medição local (estado real):** inicial `301712` bytes → `86012` bytes;
  `<tr>` `212`→`0`, `<td>` `1364`→`0`, linhas de missão `189`→`0`,
  eventos de timeline `80`→`0` no HTML inicial. Fragmentos sob demanda:
  ops ~168 KB, timeline ~48 KB.
- **Escopo preservado:** atenção, orçamento, fila, backlog, PRs e board de
  tarefas permanecem no render inicial; endpoints existentes preservados;
  fragmento novo é read-only/local (`/api/panel-fragment`).
- **Pendente no C:** refresh incremental (evitar recarga total a cada 8s),
  dedupe completo de representações/navegação e ajuste de testes de contrato
  para o conteúdo lazy.

## PR C.2 — refresh incremental e reconciliação lazy

- **Refresh incremental:** `refreshAll()` deixa de fazer swap full-page;
  atualiza `/api/scene` + `/api/decisions` (+ resumo leve) e recalcula
  badges/atenção. Com drawer `ops|timeline` aberto, recarrega o fragmento em
  background preservando scroll/foco/estado de `<details>`.
- **Timers/visibilidade:** refresh automático permanece pausado quando
  `document.hidden`.
- **Rótulo canônico:** monitor ao vivo passa a exibir “Tarefas de hoje”
  (tooltip mantém “Tasks TV”).

## PR C.3 — dedupe/rotas/legibilidade (residual)

- **Rotas:** `/agentes` redireciona (302) para `/projetos` (links preservados;
  conteúdo de assentos permanece acessível no contexto de projetos/sala).
  `/hoje` permanece como visão geral canônica.
- **Legibilidade/UX (pontos tocados):** pluralização PT-BR no HUD de atenção
  ("1 item precisa..." / "N itens precisam..."), alinhada no JS de refresh.
- **Sem regressão:** lazy-load/refresh incremental preservados (C.1/C.2).

## UX panel-clean (fatia segura, 2026-03-31)

- Sala (home) limpa: HUD só com atenção real (avisos info não contam como “precisa de você”) + ação única “Operação”; palco/sala isométrica e programa em barra única; removidos da home os tiles READ/COMPILE/REVIEW/PATCH/PUBLISH, IN/OUT, periféricos/rodapé e Tasks TV.
- “Ver sala”/Operação móveis permanecem como ações explícitas (sem bloco “Missão ativa” na home).
- Drawer Operação consolidado: Resumo (uso/meters), Comandos e fluxo, Tarefas de hoje, Atenção/fila/backlog, Assentos, Ferramentas, Missões e resultados (lazy `/api/panel-fragment?name=ops`).
- Drawers: opacidade/overlay saneados (sem ghosting), cabeçalho sticky, seções em `<details>` recolhíveis.
- Mesa de Decisões: decisões reais separadas de “Avisos informativos”; manutenção (lote/arquivar) recolhida; plural PT-BR corrigido.
- Mentor: “Registrar intenção” recolhido por padrão; “Fatos consultados” permanece em `<details>`.
- Sem merge/restart; sem mutação de state/config/units/locks.

## Fix panel-clean-2 (pós-merge #228, 2026-03-31)

- Mobile: `.hrm-mobile-actions` com botões dentro do viewport (sem `width:100%` empurrando “Operação”); alvos >=44px.
- Operação > Resumo: `.ops-meters` com layout dedicado (label+valor completos, barra abaixo, sem clipping/overlap).
- Tarefas de hoje: fechado por padrão, lista compacta (hora · papel · ID · resultado), sem parágrafo “Quadro somente leitura”, sem heading duplicado, plural PT-BR.
- Home desktop: removidos header/breadcrumb/chips de projeto/Prédio e tags/pill do palco na rota da Sala (seletor + Ao vivo + Atualizar permanecem no topbar).
- Mobile: removido vão vazio entre assentos e PROGRAMA (`.hrm-rails` sem esticar).

## UX panel-mentor-fab (fatia segura, 2026-03-31)

- Mentor movido para drawer próprio `#zone-mentor` (FAB "✦ Mentor", canto inferior direito; mobile acima da bottom nav). Drawer opaco/sticky, sem autonomia.
- Removido Mentor de dentro de `#zone-decisions` e de Ferramentas/Operação; `data-drawer-open="mentor"` abre `zone-mentor`.
- FAB oculto com drawer/modal aberto; badge discreto para intenção pendente/"pensando".
- Partes 1/2/4 já cobertas no hotfix #229 (mobile actions dentro do viewport, ops-meters sem clipping, Tarefas de hoje fechada/compacta/plural).

## UX panel-standard (fatia segura, 2026-03-31)

- Topbar única em todas as rotas: seletor de projeto + Ao vivo + Atualizar (removido título repetido “Central de operações”).
- PageHeader padrão (`.page-header`) aplicado em Sala (`compact`), Projetos, Atenção, Histórico e Hoje.
- `/projetos`: cards sem painel redundante; plurais PT-BR corrigidos (alteração/alterações, ativo/ativos, pendência/pendências, PR/issue).
- `/historico`: tabela padronizada (Data/hora, Projeto, Missão, Resumo, Status), filtro por projeto, limite 20 + “Ver mais”, mobile em cards.
- Sem mudança em Operação/Ferramentas/FAB mentor/lazy/refresh.

## Painel v2 — F0 (esqueleto experimental, 2027-01-01)

Fatia F0 do plano “Central” (v2): casca nova em módulo separado, sem tocar no legado.

- **Módulo/rotas:** `coord_panel_v2.py` renderiza o shell read-only; `coord_panel.py`
  ganhou só a cola mínima: `GET /central?project=<id>` (lazy import do v2) e
  `GET /static/v2/v2.css|v2.js` (whitelist). `/`, `/projetos`, `/projetos/<id>`,
  `/atencao`, `/historico`, `/hoje`, `/agentes` e o comportamento antigo ficaram intactos.
- **Assets/headers:** HTML v2 sem CSS/JS inline; assets em `.opencode/scripts/panel_v2/`
  servidos com `?v=<sha256[:12]>`, `Cache-Control: no-store`; `/central` e
  `/static/v2/*` enviam CSP restritiva (`default-src 'self'; script-src 'self';
  style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none';
  object-src 'none'`), `X-Content-Type-Options: nosniff` e `Referrer-Policy: same-origin`.
  O legado continua sem CSP (inalterado).
- **HUD v2 (dados reais):** seletor de Base (`?project=`), badge **Chamados** global =
  soma de `attention_count` de `/api/decisions` por base (severidade `info` nunca entra;
  avisos info aparecem separados como “Avisos informativos”), pílula `ATIVA`/`PAUSADA`
  de `scene.paused`, uso do dia de `config_status.daily_usage` (missões/tokens/custo +
  `<progress>`). Sem base/sem automação têm estados vazios explícitos.
- **Cena (preparada para F1):** `data-v2-region="scene"` / `data-v2-placeholder="scene"`
  com resumo real de `scene.lighting`/`seats`; lista read-only das unidades
  (`/api/scene`) com estado por ícone + rótulo (⌨ Trabalhando, ⚠ Worktree suja,
  Zzz Limite do modelo, ☕ Ocioso) — nunca só cor. Nenhum POST, nenhuma escrita.
- **Nav:** Central ativa; Missões/Chamados/Arquivo/Inteligência ficam desabilitados
  (`data-v2-route-pending`, `aria-disabled="true"`) até F2–F5, sem links quebrados.
- **Testes:** `.opencode/scripts/test_coord_panel_v2.py` (25 testes: render/escape/estado,
  assets/CSP, HTTP via AF_UNIX, read-only, drift do inventário) + suítes antigas.
  Inventário autoritativo programático em `coord_panel_v2.INVENTORY`.

### Inventário F0 (base `58b698fa`)

Rotas GET de página/asset (legado): `/`, `/index.html`, `/hoje`, `/projetos`,
`/projetos/<id>`, `/agentes` (302→`/projetos`), `/atencao`, `/historico`,
`/manifest.webmanifest`, `/icon.svg`, `/sw.js`, `/offline`, `/static/panel.css`,
`/static/panel.js`. Novas: `/central`, `/static/v2/v2.css`, `/static/v2/v2.js`.

APIs GET (campos principais conferidos no código):

| Rota | Campos principais |
|---|---|
| `/api/projects` | `default_project`, `projects[]` (summary), `attention_count` (**overview**; inclui `model_limited`; difere de `/api/decisions`) |
| `/api/projects/<id>/snapshot` | `project`, `configured`, `snapshot` |
| `/api/snapshot?project=` | `paused`, `usage{date,missions,tokens,paid_cost}`, `model_limits`, `pending_queue`, `pending_proposals`, `auto_config`, `coordinator_config`, `pr_config`, `queue`, `missions`, `proposals`, `escalations`, `pending_questions`, `mentor_intents`, `open_prs`, `results`, `config_status`, `pending_decisions[]` |
| `/api/decisions?project=` | `ok`, `project_id`, `items[]`, `count`, `attention_count`, `info_count`; item: `id,kind,kind_label,severity,title,summary,mission_id,age_seconds,actions[],action,target{}` (+`config_key`, `question`) |
| `/api/scene?project=` | `ok`, `project_id`, `paused`, `seats[]`, `coordination`, `program`, `tasks_tv`, `tasks_today`, `areas[]`, `lighting` |
| `/api/config-status?project=` | `ok`, `project_id`, `status` (`paused`, `daily_usage{percent,level,usage,limits}`, `budget{usage,limits,remaining}`, `warnings[]`, flags/modelo/mentor) |
| `/api/ops-status?project=` | `ok`, `project_id`, `status` |
| `/api/building` | `ok`, `lobby{...}`, `projects[]`, `generated_at` |
| `/api/attention` | `items[]`, `count` (overview: inclui `model_limited` e `escalation`) |
| `/api/agents?project=` | `project_id`, `paused`, `seats[]`, `all_seats[]`, `coordination`, `tasks_tv`, `tasks_today`, `areas[]`, `lighting` |
| `/api/mentor?project=` | `ok`, `project_id`, `mentor{mode,read_only,autonomy,status,history[-20:],intents[],context,context_sha256}` |
| `/api/seat-dossier?project=&seat=` | dossiê read-only por assento (`ok`, `project_id`, ...) |
| `/api/timeline?project=` | `ok`, `mode`, `read_only`, `sources[]`, `limit` (80), `total`, `count`, `truncated`, `events[]` |
| `/api/panel-fragment?project=&name=ops\|timeline` | HTML do fragmento (ou JSON de erro) |
| `/api/model?project=` | `ok`, `loading`, `observed_at`, `free[]`, `paid[]` |
| `/api/session?project=&mission=` | `ok`, `mission_id`, `parts[]` |
| `/api/result?project=&file=` | `ok`, `file`, `text` |
| `/api/result-summary?project=&file=\|mission=` | `ok`, `file`, `summary`, `RESULT_SUMMARY_KEYS` |

POSTs existentes (18; `application/x-www-form-urlencoded`, campo `project` obrigatório;
`capabilities.actions=false` ⇒ recusa somente leitura; JSON se `Accept: application/json`
ou `X-Requested-With: fetch`): `/approve` (`file`/`mission_id`), `/approve-batch`
(`max_items`), `/archive-artifacts` (`older_than_hours`), `/pause`, `/resume`,
`/resume-mission` (`mission_id`), `/discard-mission` (`mission_id`, `reason`),
`/set-mission-model` (`mission_id`, `model_ref`, `criterion`, `justification`),
`/set-default-model` (`model_ref`), `/reply-question` (`mission_id`, `session_id`,
`form_id`, campos), `/interrupt-question` (`mission_id`, `session_id`, `form_id`),
`/start-item` (`item`, `paths`, `question_auto_answer`, `guided`), `/close-pr` (`pr_url`),
`/merge` (`pr_url`), `/mentor-ask` (`question`), `/mentor-clear`, `/mentor-intent`
(`text`, `proposal_file`, `item_id`, `paths`), `/mentor-forward` (`intent_id`).
Rotas desconhecidas no POST devolvem 404 (inclui `POST /central`).

Decisões (`/api/decisions` → `pending_decisions`) e endpoints reais:

| kind | ações (`actions`) | endpoint real | observação |
|---|---|---|---|
| `proposal` | `approve` | `POST /approve` (`file`) | severidade `warn` |
| `mentor_intent` | `forward` | `POST /mentor-forward` (`intent_id`) | severidade `warn` |
| `question` | `reply_question`, `interrupt_question` | `POST /reply-question`, `POST /interrupt-question` | alvo inclui `session_id`, `form_id`, `fields` |
| `merge_pr` | `merge` | `POST /merge` (`pr_url`) | `POST /close-pr` existe fora de `actions` |
| `dirty_worktree` | `reconcile` | **nenhum POST** | cartão legado só mostra `python3 .opencode/scripts/coord_ops.py reconcile --worktree <path> --against origin/main`; F2 não deve inventar endpoint |
| `config_alert` / `paused` | `resume` | `POST /resume` | `danger`; `POST /pause` é o oposto |
| `config_alert` / `dev_window` | — | — | `warn`, sem ação |
| `config_alert` / `coordinator_auto_answer` | — | — | `warn` (AUTO-12), sem ação |
| `config_alert` / `config_error` | — | — | `danger`, sem ação |
| `config_alert` / `default_model_ref` | — | — | **`info`** — nunca conta em `attention_count` |

Fora de `/api/decisions` (só `/api/attention`/overview; documentado para F2):
`model_limited` (`warn`, ações `resume`/`discard` → `/resume-mission`/`/discard-mission`)
e `escalation` (`merge` → `/merge` quando há `pr_url`; em `/api/decisions` vira `merge_pr`).
O HUD v2 em F0 usava só a soma de `attention_count` de `/api/decisions` por base;
a **F1 substitui pelo contador canônico unificado** (abaixo), mantendo `info` fora.

## Painel v2 — F1 (Central read-only, 2027-01-01)

Spec 3.1 (parte somente leitura) no `/central`; sem POST, sem FAB Mentor, sem
botões de ação ativos (Pausar/Ligar/Acordar/Ver chamado ficam desabilitados
com motivo e `data-v2-action-pending` até F2).

- **Contador canônico de Chamados:** `canonical_chamados()` em
  `coord_panel_v2.py` une/deduplica `pending_decisions` de atenção
  (`/api/decisions`, `severity != info`) com `overview.attention`
  (`/api/attention`, que traz `model_limited` e `escalation`). Chave de dedup:
  `(project_id, kind normalizado, alvo)` — `escalation` normaliza para
  `merge_pr` por `pr_url`/`file`; `proposal` por `file`; `question` por
  `session_id`/`form_id`; `mentor_intent` por `intent_id`; `model_limited` por
  `mission_id`; `dirty_worktree` por `seat`; `config_alert` por `config_key`.
  `default_model_ref` (`info`) nunca entra no badge; aparece separado em
  “Avisos informativos”. O mesmo SSR alimenta o refresh (sem duplicar regra).
- **HUD:** seletor de Base, badge Chamados canônico (global), pílula
  ATIVA/PAUSADA, uso do dia real (`config_status.daily_usage`), status de
  conexão “Ao vivo/atualizado” ou “Sem conexão · última atualização” (dados
  anteriores preservados, sem inventar). Mobile compacta em ~2 linhas + avisos.
- **Cena isométrica:** SVG de sala (`v2-room-svg`) com luzes por
  `scene.lighting`/`paused` (sem `opacity` global; superfícies escuras +
  texto claro), unidades reais (`scene.seats`) como botões com papel, estado
  (ícone + rótulo: ⌨/⚠/Zzz/☕) e balão da missão; porta dos chamados com a
  contagem canônica; quadro de missões separado com fases reais de
  `scene.program.steps` (`aria-current="step"` só na etapa atual;
  `aguardando` quando `program.waiting`), resumo de `tasks_tv.today` e
  tarefas ativas; alternativa **Ver em lista** (`aria-expanded`,
  `aria-controls="v2-scene-list"`) com itens e botões “Abrir ficha”.
  Em mobile o quadro vem depois da faixa Agora para manter o CTA acima da dobra.
- **Faixa “Agora”:** chamado mais antigo (idade, tipo, título, resumo, base,
  missão e CTA “Atender” com `data-v2-route-pending="/chamados"` até F2),
  missão em curso (assento ativo ou `tasks_today` ativo) e última entrega
  (`snapshot.results[0]`: missão, veredito, arquivo, hora em
  `America/Sao_Paulo`). Estados vazios explícitos (“Nenhum chamado. A central
  está tranquila.”, “Nenhuma missão em curso.”, “Nenhuma entrega registrada.”).
- **Ficha da unidade:** diálogo (`role="dialog"`, `aria-modal="true"`, foco
  preso, `Esc` fecha e devolve foco ao abridor, backdrop fecha; desktop painel
  lateral, mobile sheet). Campos: base, papel, estado, missão atual, modelo,
  tentativa, última atividade (`scene.seats[].timeline`), ações **Sessão ao
  vivo** (`GET /api/session?project=&mission=`, atualiza a cada `LIVE_MS=1000`
  enquanto aberta/visível) e **Dossiê** (`GET /api/seat-dossier?project=&seat=`;
  itens/contagens/truncamento). Sem sessão registrada mostra o motivo;
  erro da instância aparece real. Contextuais `Acordar` (`/resume-mission`) e
  `Ver chamado` (`/chamados`) ficam desabilitados até F2.
- **Estados:** calmo, rodando (digitação/balão/fases), pausada (banner
  PAUSADA visível sem abrir nada + luzes apagadas + “Ligar a central”
  desabilitado), limitado (Zzz), worktree suja/erro (⚠), sem base (escolher
  base), projeto sem automação, erro de leitura do state dir e sem conexão.
- **Polling/refresh:** `REFRESH_MS=8000` e `LIVE_MS=1000`; timers só rodam
  quando `!document.hidden` e há refresh ao voltar a visível. O refresh de 8s
  faz `GET /central?project=<id>` (mesmo SSR read-only/canônico, `no-store`)
  e troca os fragmentos `hud-status`, `usage`, `banners-wrap`, `scene`, `now`,
  contagem da rail e campos da ficha aberta, preservando foco/lista/painel;
  sessão continua via `/api/session`. Sem POST, sem localStorage.

Testes: `test_coord_panel_v2.py` (32 testes) cobre contador canônico
(fixtures com `model_limited`, `escalation`, dedup, `info` fora, projeto
distinto, sem idade), render/escape/estados, cena/lista/quadro, faixa Agora,
ficha, banners, assets/CSP/piso de 11px, HTTP real via AF_UNIX com fixture
`proposal + merge_pr + model_limited + info` (badge 3, `info_count` 1),
pausa/404/read-only e drift do inventário. `test_coord_panel.py` ganhou mock
de `_open_prs` no `SnapshotTest` para ficar hermético sem `gh`/rede (125
seguem passando).

## Painel v2 — F1.1 `ux/panel-v2-agent-anim` (animações dos agentes, 2027-01-01)

Animações 100% derivadas de estado real (`/api/scene`), somente leitura; sem
POST, sem canvas, sem `requestAnimationFrame`/loop JS de animação.

- **Avatares no palco:** cada unidade é um botão `[data-v2-unit]` com SVG
  próprio (`v2-avatar-svg`: mesa, monitor, teclado, luminária, caneca, boneco
  e prop por papel em `data-v2-prop`/`v2-avatar-prop`). Papéis mapeados:
  diagnóstico 🔎, implementação 🛠, revisão 👓, correção 🩹, publicação 📤,
  execução ▶, sem missão ☕. O botão continua abrindo a ficha (foco preso,
  `Esc`, retorno preservados); “Ver em lista” mostra os mesmos
  `data-v2-anim`/estado/ícone/prop e o mesmo texto de estado.
- **Mapa de animação (`data-v2-anim` + classe `v2-anim-*`, em `INVENTORY`):**
  - `typing`: `seat.state=working` (missão RUNNING) — mãos digitando, monitor
    com linhas/luz, luz da mesa, badge de estágio real (`data-v2-stage`,
    ex.: `02 IMPL`), indicador `v2-typing` com slot de altura fixa.
  - `idle`: ocioso sem fila — respiração/piscar lentos, monitor apagado,
    vapor do café; sem digitação (`v2-typing` nem é renderizado).
  - `queued`: `seat.state=dispatching` ou assento em
    `tasks_today.queued[].seat` — ⏳/“Na fila”, cabeça inclinada, sem digitação.
  - `sleeping`: `seat.state=limited` — Zzz, olhos fechados, monitor escuro.
  - `error`: `seat.state=dirty` ou `mission_state` FAILED/BLOCKED/
    BLOCKED_LIMIT/CLOSED_UNKNOWN — ⚠ com pulso discreto.
  - `paused`: `scene.paused=true` sobrepõe tudo; todos os assentos recebem
    `data-v2-anim="paused"`, sem `v2-typing`, e CSS global
    `.v2-shell[data-v2-paused="true"] *{animation:none !important}` congela
    breathing/typing/pulsos; banner PAUSADA e luzes apagadas continuam.
- **Coordenação/trilhas:** elemento `[data-v2-coordination]` no quadro e hub
  no SVG com `data-v2-coord-anim` (`coordinating` quando há `current_step`
  real, `waiting` sem etapa, `paused` com fila pausada) e olho pulsando só em
  `coordinating`; `<g data-v2-flow-active>`/`.v2-flow-line` só animam com
  `tasks_tv.active` não vazio ou `active_flow>0` (nunca com fila parada).
- **Porta/Chamados:** `data-v2-door-pulse="true"` + anel âmbar animado só com
  `canonical_chamados > 0` e fora de pausa; avisos `info` nunca animam
  (`data-v2-door-pulse="false"`).
- **Transições no refresh (8s):** o JS captura `data-seat-state`/
  `data-v2-anim` e a chave da última entrega antes de trocar os fragmentos;
  após o swap adiciona `v2-seat-changed` + `data-v2-transition`
  (`idle>typing`, `typing>idle` etc.) e `v2-delivery-changed` quando a
  entrega muda, anunciando no `#v2-announcer` (`aria-live="polite"`) somente
  mudanças reais (ex.: `worker-1: ocioso → trabalhando · Nova entrega:
  MISS-T1`). Sem progresso/percentual inventado; CLS medido = 0.
- **Performance/movimento:** keyframes CSS/SVG com `transform`/`opacity`
  (e `stroke-dashoffset` nas trilhas), timers pausam em `document.hidden`
  (classe `v2-doc-hidden` congela `animation-play-state`), offline congela a
  última cena (`v2-offline`) sem simular atividade. `prefers-reduced-motion:
  reduce` aplica `animation:none !important`, oculta `.v2-typing` e mantém
  transição mínima (`transition-duration:.001ms`), preservando ícone/rótulo.
  Mobile (390/360) mantém o indicador de digitação visível; alvos ≥44px.
- **Testes/evidência F1.1:** `test_coord_panel_v2.py` passou a 40 testes
  (mapa de animação por estado, avatares/props por papel, matriz 0/1/3
  trabalhando + idle/queued/sleeping/error, pausa sem typing, porta só com
  atenção canônica, coordenação/trilhas, contrato de reduced-motion e
  ausência de rAF/canvas, HTTP com 3 assentos e pausa). CDP em fixtures
  (`idle0`, `work1`, `work3`, `states`, `paused`, `limited`, `transition`)
  em 1920×1080/1366×768/390×844/360×640: zero overflow/clipping horizontal,
  0 erros de console, `typingVisible>0` no mobile para working, pausa com 0
  animações rodando, `prefers-reduced-motion` com 0 animações e `typing
  display:none`, `document.hidden`/offline pausando `animation-play-state`,
  transição idle→working→concluído/entrega com CLS 0.

## Painel v2 — F2 `ux/panel-v2-chamados` (Chamados + Briefing, 2027-01-01)

Rota experimental **`GET /chamados?project=<id>`** (também aceita `?base=`),
global por padrão; cola mínima em `coord_panel.py` (métodos
`_v2_canonical_payload` e `_serve_v2_chamados` + rota). Sem mudança de
contrato de API, sem POST sem gesto, sem escrita própria.

- **Lista global:** usa `canonical_chamados` (decisões de atenção +
  `/api/attention` deduplicados, **sem info**). Badge do HUD = rail =
  contador canônico global = soma das seções (`Agora` = danger ou idade ≥
  3600s; `Aguardando` = warn recente; `Avisos` = info recolhida em
  `<details>`). Ordem severidade → idade decrescente; limite inicial de 8
  cartões por seção com “Ver mais (N)” sem scroll infinito; filtros por tipo
  (`data-v2-kind-filter`) e por base (`?project=`/`?base=`); vazio calmo
  “Nenhum chamado. A central está tranquila.”
- **Âncoras estáveis:** cada cartão tem `id` estável = `id` canônico (com
  prefixo `<project_id>:` apenas se houver colisão entre bases); CTA “Atender”,
  porta/badge da Central e contexto da ficha apontam a `/chamados#<id>`.
- **Briefing:** `role="dialog"`, `aria-modal="true"`, modal desktop /
  sheet fullscreen mobile (`94dvh`), foco preso, `Esc` fecha e devolve foco
  ao abridor, `scroll-margin-top:6rem`. Cabeçalho (tipo/severidade/idade/
  base/missão), Situação (resumo + “Ver missão”, “Ver sessão”, “Dossiê” quando
  há dados reais), Consequências “Se você aceitar…” × “Se reter…” derivadas
  do tipo/ação, Ações só com endpoints de `INVENTORY["briefing_actions"]`:
  `proposal→/approve`, `mentor_intent→/mentor-forward`, `question→/reply-question`
  (campos dinâmicos de `target.fields`) ou `/interrupt-question`,
  `merge_pr→/merge` (sem `/close-pr` fora de `actions[]`),
  `config_alert:paused→/resume`, `model_limited→/resume-mission` ou
  `/discard-mission`; `dirty_worktree` → **nenhum POST** (comando manual
  `target.reconcile_command`); `escalation` só com `pr_url`. `allowed=false`
  mostra o motivo e nenhum formulário. “Reter / Depois” fecha sem POST.
- **Confirmação/resultado:** toda ação forte abre confirmação explícita com o
  efeito real; submit desabilita imediatamente (`data-v2-posting`/`aria-busy`),
  uma única requisição (sem duplo envio/auto retry); sucesso → cartão sai,
  badge/listas recalculam via GET, toast curto + “Ver no diário”
  (`/historico?project=...`); erro → cartão fica e mensagem real aparece;
  timeout/5xx/rede → **HOLD** explícito + reconciliação via
  `/api/attention` e `/api/decisions` (item sumido = “já resolvido”; item
  presente = nova ação só com gesto explícito “Reavaliar ação”).
- **Central F2:** badge/rail/door/CTA “Atender” linkam `/chamados`;
  “Acordar” e “Ver chamado” na ficha apontam ao chamado correspondente;
  “Ligar a central” usa POST `/resume` com confirmação única (mesma função
  lógica que F5 reutilizará). Animações F1.1 permanecem intactas.
- **Inventário:** `INVENTORY["get_routes"]["/chamados"]` e
  `INVENTORY["briefing_actions"]` com teste de drift contra `post_routes`.
- **Testes/evidência:** `test_coord_panel_v2.py` passou a **64 testes**
  (seções/ordem/limite/filtros/vazio, todos os kinds/ações/consequências,
  allowed=false, read_only, IDs estáveis, contrato JS/CSS de confirmação/HOLD,
  HTTP `/chamados` + POSTs mockados sem escrita). CDP em fixtures
  (`normal`, `success`, `error`, `hold`, `allowed`, `paused`) em 1920×1080,
  1366×768, 1024×640, 976×1080, 900×600, 390×844, 360×640: zero
  overflow/clipping horizontal, 0 alvos <44px, 0 erros de console; badge =
  HUD = lista; confirmação com 0 POST antes do gesto e exatamente 1 POST
  depois (sucesso 7→6 + toast/diário, erro real mantém cartão, HOLD com
  reconciliação via GET e sem reenvio, allowed=false sem formulário);
  `Esc` fecha briefing e devolve foco; paused `/resume` com confirmação única.

## Painel v2 — F3 `ux/panel-v2-missoes` (Missões por base, 2027-01-01)

Rota experimental **`GET /missoes?project=<id>`** (default = projeto atual; `?q=` busca por ID; `?all=1` expande concluídas); cola mínima em `coord_panel.py` (`_serve_v2_missoes` + rota). Sem projeto/erro de leitura = estado vazio/motivo explícito, sem 500; sem POST sem gesto.

- **Cabeçalho:** PageHeader padrão, contadores dos 4 grupos, busca `?q=` (form GET read-only, ≤2 toques) e chips de filtro por grupo (mobile/desktop).
- **Grupos:** `Em curso` (DISPATCHING/RUNNING/UNKNOWN/RESULT_NOT_OBSERVED), `Na fila` (`pending_queue`/`tasks_today.queued` com posição real `#1`, `#2`), `Atenção` (missões que geram chamado canônico **da própria base** ou estados limitados/bloqueados; link `/chamados#<id-estavel>`), `Concluídas` (COMPLETED/DISCARDED em `<details>` recolhível, agrupadas por dia em `America/Sao_Paulo`, link ao resultado/veredito; limite 30 mais recentes + “Ver todas”).
- **Cartões:** ID mono, papel/estágio real (`coordinator.stage`/`task_type`), unidade/agente, modelo, badge de estado, tentativa, tempo relativo (`_mission_age_text`), trilha Diagnóstico→Implementação→Revisão→Correção→Publicação **somente com fases observadas** em `coordinator.stage/task_type` ou `seats[].timeline`, motivo de bloqueio truncado + `<details>` “ver completo”, link de chamado e botão “Abrir ficha”.
- **Ficha da missão (`role="dialog"`, `aria-modal="true"`, foco preso, Esc + retorno):** campos reais (base, estado, papel/estágio, unidade/agente, modelo, tentativa, quando, motivo, veredito, fases observadas), links/botões **Sessão ao vivo** (`/api/session`), **Ficha / Dossiê** (`/api/seat-dossier`), **Ver resultado** (`/api/result`) e **Ver chamado**; ações de escrita existentes: **Retomar missão limitada** (`/resume-mission`, explica reconciliação/checkpoint/teto e tentativa registrada) e **Descartar** (`/discard-mission`, `CONFIRMAÇÃO FORTE` + motivo opcional). `/set-mission-model` permanece documentado mas **não exposto** (sem fluxo/briefing F2/F3). `allowed=false` e erro de leitura mostram motivo e nenhum formulário.
- **Pausada:** banner PAUSADA + fila visível + “Ligar a central” reutilizando **a mesma função/POST `/resume` com confirmação única do F2** (`onClickF2`/`postV2Form`). Sucesso/erro/HOLD/anti-duplo-POST usam o mesmo componente compartilhado.
- **Refresh/preservação:** 8s via `GET /missoes?project=...&q=...`, pausa em `document.hidden`, offline congela última cena; `canonical_chamados`, animações F1.1 da Central e `/chamados` + Briefing (F2) preservados.
- **Inventário/testes/evidência:** `INVENTORY["get_routes"]["/missoes"]` e `INVENTORY["missoes"]` com teste de drift. `test_coord_panel_v2.py` passou a **83 testes** (19 novos F3 + 64 anteriores). CDP em fixtures `all`, `success`, `error`, `hold`, `paused`, `empty`, `readerr`: 7 faixas (1920×1080, 1366×768, 1024×640, 976×1080, 900×600, 390×844, 360×640) sem overflow/clipping/alvos <44px/console errors; 4 visões de grupo em 1366×768 e 390×844; busca `MISS-LIM` em 2 toques; ficha com foco/Esc/retorno; Descartar exige confirmação forte (0 POST ao cancelar); Retomar com 1 POST (sucesso 2→1 e Atenção 1→0 + toast/diário, erro real mantém cartão, HOLD com GET de reconciliação e sem reenvio); pausada/vazio/erro-leitura; regressão F2 (`/chamados#...` abre briefing) e F1.1 (Central com animações intactas).

## Painel v2 — F4 `ux/panel-v2-arquivo` (Arquivo global, 2027-01-01)

Rota experimental **`GET /arquivo`** (global, todas as bases; filtros server-side por query: `project`, `period=today|7days|all`, `kind`, `agent`, `mission`, `q`, `all=1` para entregas). Sem POST/escrita.

- **Linha do tempo:** eventos reais de `_timeline_events` (state/results/proposals/approvals.jsonl) mesclados entre bases, mais-recente-primeiro, agrupados por dia; ícone por tipo (despacho/veredito/proposta/aprovação/estado/erro/resultado), título, detalhe curto (truncate + title), hora real (`—` quando ausente, nunca inventada), link para missão (`/missoes?project=&q=`). Limite 80 com aviso explícito de truncamento.
- **Replay:** controles `data-replay-prev/play/next/counter/detail` e itens `data-timeline-event-index/title/detail/kind` preservados (contrato do drawer legado); Anterior/Próximo/Reproduzir destacam o evento atual; sem POST.
- **Entregas:** reuso de `_collect_results`/`_history_summary` (tabela com data/hora real, base, missão, resumo, veredito pill, link `.md` via `/api/result`), 20 + “Ver mais” (`all=1`) preservando filtros; `/historico` legado intacto.
- **Estados:** vazio “Nada registrado ainda.”; erro de leitura por base = fallback explícito marcado (`data-archive-read-error`), sem dados inventados; global (sem projeto não se aplica).
- **A11y/mobile:** itens empilhados em mobile (sem tabela larga/scroll horizontal), alvos ≥44px, foco visível, Esc não quebra controles.
- **Preservado:** Central F1.1, Chamados F2, Missões F3, `canonical_chamados`, refresh 8s pausado em `document.hidden` nas páginas que já atualizam, FAB Mentor intacto.

Validação: 11 suítes + `test_coord_panel_v2.py` (96). CDP 7 faixas sem overflow/clipping, alvos ≥44px, zero POST; filtros/replay/truncamento/entregas evidenciados.

## Painel v2 — F5 `ux/panel-v2-inteligencia` (Inteligência + FAB Mentor, 2027-01-01)

Rota experimental **`GET /inteligencia?tab=mentor|supervisor|config|bases|sistema&project=<id>`** no shell v2.

- **Abas server-side** (links com `aria-current="page"`, sem `role=tab` falso): Mentor, Supervisor, Configuração, Bases, Sistema. Bases global; demais por base.
- **Mentor:** status/histórico/fatos/brief, perguntar, limpar, registrar intenção, encaminhar (`/mentor-ask`, `/mentor-clear`, `/mentor-intent`, `/mentor-forward`, confirmação/anti-duplo/HOLD compartilhados). Encaminhar usa endpoint existente (sem duplicar decisão).
- **FAB global ✦ Mentor** no shell v2 (desktop pill; mobile círculo 56px acima da bottom nav; oculto com modal aberto; Esc devolve foco; `aria-expanded`/`aria-haspopup`; badge discreto só com intenção pendente/pensando). Abre o **mesmo** painel de conversa/intenção (mesma fonte/ações), não sistema paralelo.
- **Supervisor:** `scene.coordination.explain_state` + resumo de pendências com links para `/chamados`; read-only.
- **Configuração:** uso do dia/limites, modelo/rotação, flags/avisos, pausar/retomar fila — **mesmo POST `/pause|/resume` e confirmação única** (handler compartilhado do HUD/F2).
- **Bases:** cartões globais (`/api/projects`/building).
- **Sistema:** ops/config status read-only.

Validação: 11 suítes + `test_coord_panel_v2.py` (115). CDP 7 faixas sem overflow/clipping, alvos ≥44px; 5 abas com `aria-current`; FAB abre/fecha/Esc/foco; mobile FAB OK.

## Painel v2 — F6 `ux/panel-v2-cutover` (Mobile/PWA + cutover + paridade, 2027-01-01)

Cutover controlado (sem 301):
- `/` = Central v2 (canônico); `/central` = alias compatível.
- Redirects temporários 302: `/hoje`→`/`, `/atencao`→`/chamados`, `/historico`→`/arquivo`, `/agentes`→`/projetos`.
- `/projetos` mantém Bases legado compatível; `/projetos/<id>` resolve Central v2 da base.
- `/legado` preserva UI antiga read-only (1 versão), sem links na UI nova.
- APIs/POSTs intactos.

Mobile/PWA:
- Bottom tabs mobile: Central · Missões · Chamados · Arquivo · Mais (Inteligência) com `aria-current`.
- Manifest v2 (shortcuts Central/Chamados/Missões/Arquivo). SW `bt-panel-v2-*` cacheia só casca/assets versionados (`/static/v2/*`, `/static/panel.*`, manifest/icon/offline); **nunca** `/api/*` nem POST/estado sensível. Navegação: network-first com fallback `/offline`.

Validação: 11 suítes + `test_coord_panel_v2.py` (130). CI verde.

## Painel v2 — F7 `ux/panel-v2-cleanup` (limpeza final, 2027-01-01)

Pré-condição: F6 deployado/smoke PASS em `origin/main=0efadfe2` (invariantes confirmados).

Removido:
- rota `/legado` e `_legacy_home()` (UI antiga inacessível após cutover).
- renderers mortos: `_render_overview_page`, `_render_attention_page`, `_render_history_page`, `_render_project_page` (sem consumidores; /projetos usa `_render_projects_page`).
- testes de UI legada substituídos por cobertura v2 (mantida cobertura de /api/* e POSTs).

Mantido:
- `/` Central v2 canônica; `/central` alias; redirects 302 F6; `/projetos` (lista Bases compatível) e `/projetos/<id>` (Central v2); `/api/*`, todos os POSTs, helpers snapshot/decisões/ação; `/static/panel.*` (consumidor real: /projetos); PWA/manifest/sw/offline/icon.
- `_history_summary` preservado (usado por v2).

Estado final: sem `/legado`, sem vazamento de UI antiga em `/`.
