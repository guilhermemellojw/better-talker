# Serviço de fila autônoma — Fase 2 da visão do aprovador (D-016)

**Estado operacional atual:** unidade `better-talker-dispatcher-auto.service`
instalada e ativa no Fedora do mantenedor, com `auto.json`
(`enabled: true`) e limites restaurados (80 missões/dia, 5.000.000 tokens/dia,
0.5 custo pago/dia). A Fase 2 continua fail-closed sem `auto.json` válido e
respeita o kill switch `PAUSED`; ligar, desligar ou ampliar autonomia continua
decisão expressa do mantenedor (D-016), silêncio nunca é aprovação.

Quando ativado, o serviço
(`.opencode/scripts/coord_dispatcher_auto.py`) vigia a fila por
polling de 30s e despacha uma missão por vez reusando
`dispatch_next` como está: WIP 1 por papel, quarentena/cooldown de
modelo, troca em limite entre missões e no meio da tarefa, UNKNOWN
nunca reenviado nem fechado automaticamente, pago da franquia só
pelo critério D-014. Muda o gatilho, não a lógica. O mantenedor
deixa de disparar `--dispatch-next` e acompanhar polling; continua
autorizando merges e decisões importantes, e montando/enfileirando
as missões (gerar a próxima missão é a Fase 3).

## Travas, na ordem em que o ciclo as confere

1. **Kill switch camada 1 — `PAUSED`:** arquivo
   `~/.local/state/better-talker/dispatcher/PAUSED` impede despachos
   novos sem matar a missão em andamento; remover retoma.
2. **Desligado por padrão:** sem `auto.json` ao lado do estado, ou
   com `"enabled": false`, o ciclo registra `disabled` e não lê
   credencial, não consulta a instância e não envia nada.
   Configuração inválida bloqueia sem despachar (falha fechado).
3. **Orçamento diário:** teto de missões/dia e de tokens/dia
   (entrada+saída+raciocínio das avaliações do dia; cache fora da
   conta) e teto de custo pago/dia com **default 0**. Estouro pausa
   a fila com registro no journal e retoma sozinho no dia seguinte.
   Com teto pago 0 — ou já atingido no dia — pool gratuito esgotado
   **pausa** em vez de cair em pago da franquia, e missão pedindo
   modelo pago explicitamente é bloqueada sem POST. Com teto > 0
   ainda não atingido, o pago continua exigindo o critério D-014
   registrado; o teto é portão de entrada e o custo registrado na
   avaliação conta para os ciclos seguintes.
4. **Kill switch camada 2 — parar o serviço:**
   `systemctl --user stop better-talker-dispatcher-auto.service`
   encerra o processo na hora, mesmo no meio de um despacho. A
   missão em andamento fica registrada no estado (`RUNNING`/
   `UNKNOWN`) para reconciliação somente leitura com
   `coord_dispatcher.py --status <MISSION_ID>`; nunca é reenviada.
   Fechar UNKNOWN continua ato do mantenedor (`--close-unknown`).

Credencial e endpoint são os da Fase 1: `systemd-creds` e
`endpoint.json` relido a cada ciclo ([SHADOW_SERVICE.md](SHADOW_SERVICE.md)).
Log: uma linha JSON por decisão no journal; decisão repetida
(desligado, pausado, bloqueado, orçamento) não reloga; despacho
sempre loga o resumo (missão, estado, modelo, uso e limites), sem o
texto do resultado e sem a senha.

## Configuração (`auto.json`)

Ao lado do estado: `~/.local/state/better-talker/dispatcher/auto.json`,
relido a cada ciclo — mudar teto ou desligar não pede reinício.

```json
{
  "enabled": true,
  "max_missions_per_day": 12,
  "max_tokens_per_day": 500000,
  "max_paid_cost_per_day": 0,
  "no_progress_stall_seconds": 300,
  "repeat_threshold": 3,
  "coordinator_auto_answer": false,
  "max_auto_answers_per_cycle": 1
}
```

`no_progress_stall_seconds` e `repeat_threshold` são os limites do
detector AUTO-8 de repetição/falta de progresso (default 300s e 3);
o serviço os repassa ao despacho e a retomada também os relê do
`auto.json`. Ver [DISPATCHER.md](DISPATCHER.md).

## Resposta automática limitada de perguntas (AUTO-12)

`coordinator_auto_answer` é **false por padrão** (relido a cada ciclo;
flag `false` ou `PAUSED` desliga imediatamente). O coordenador gera
missões com `question_policy=forbid` por padrão (o agente não usa a
ferramenta `question`); `allow` exige opt-in explícito por missão. Só
há resposta automática quando todas as condições fechadas ocorrem
juntas:

- missão ativa com `question_policy=allow` explícito, opt-in explícito
  `question_auto_answer=bounded`, `coordinator.cycle_id` e
  `coordinator.stage` em `diagnostico|implementacao|revisao|correcao`;
- pergunta/form **multiselect** com opções já oferecidas pelo próprio
  formulário (campos obrigatórios); `custom=true` é aceito no campo
  somente quando a escolha é exatamente uma opção oferecida (texto
  livre/custom nunca é escolhido), sem termos de risco (`merge`,
  `schema`, `trust`, `release`, `autonomia`, `senha`, `token`, `pago`,
  `orçamento`, `escopo`, `aprovação`, `decisão`, comparação normalizada
  sem acento) no título, descrição, campos, opções ou metadados;
  `metadata.stage`, se presente, precisa casar com `coordinator.stage`;
- escolha determinística da **primeira opção oferecida** de cada campo
  obrigatório; qualquer string livre, opção custom não oferecida, termo
  proibido, etapa divergente ou dúvida nunca é respondida e permanece
  no fluxo humano/timeout.

A resposta usa o caminho da ponte (`collect_pending_questions` +
`validate_answer` + `reply_form`) antes de `expire_questions`: não
chama `interrupt`, a missão continua `RUNNING` e o WIP só sai ao
concluir/escalar/timeout. `max_auto_answers_per_cycle` (default 1)
conta respostas bem-sucedidas por `cycle_id` em `auto_answer_counts`
no estado, sob `_state_lock`; ao estourar, a pergunta restante não é
respondida e cai no timeout/escala existente. Cada resposta grava em
`approvals.jsonl`: `action=auto_answer_question`,
`authorized_by=coordenador`, `rule_id`, `mission_id`, `cycle_id`,
`question`, `answer` (opção exata oferecida) e `at`. `question_policy=forbid`
continua fechando `BLOCKED` sem reenvio; `watcher_*`, `permission_policy`
e D-014 não foram alterados. As primeiras missões com opt-in são a
calibração supervisionada da whitelist.

Os valores acima são os defaults atuais; campo ausente usa o
default, `enabled` ausente é `false`. O teto de 12 missões/dia é
calibração do ciclo BL-098 de 27/12/2026 (6 apertaram um único
ciclo com correções), a rever após mais ciclos — ver
[CYCLE_LESSONS_BL098.md](CYCLE_LESSONS_BL098.md). Configuração já
gravada continua valendo sobre o default. Só eleve o teto de custo
pago por decisão registrada — o custo real até aqui é zero e a
Fase 2 não muda isso sozinha.

Campo opcional da Fase 3: `"coordinator_proposals": true` faz o
serviço, ao concluir uma missão, gerar e gravar a proposta da
próxima missão (`proposals/`) e registrá-la no journal, **sem
enfileirar** — enfileirar continua aprovação do mantenedor. Ver
[PHASE3_COORDINATOR.md](PHASE3_COORDINATOR.md).

## Roteiro de ativação (só com autorização do mantenedor)

Pré-requisitos: esta fase mergeada, Fase 1 observada sem divergência,
credencial e `endpoint.json` da Fase 1 no lugar, kill switch testado
(roteiro abaixo) **antes** da primeira missão com escrita.

```bash
cd ~/Documentos/better-talker/repo
git fetch && git checkout origin/main

# 1) Conferir desligado: sem auto.json, um ciclo registra disabled
#    e posts: 0, sem tocar na instância
systemd-run --user --wait --pipe \
  -p LoadCredentialEncrypted=opencode-password:$HOME/.config/systemd/user/opencode-password.cred \
  /usr/bin/python3 .opencode/scripts/coord_dispatcher_auto.py --once

# 2) Ligar a configuração com os defaults atuais (pago = 0).
#    Copie o bloco deste documento, não de resumo: campo omitido
#    em arquivo de configuração falha fechado (lição BL-098).
mkdir -p ~/.local/state/better-talker/dispatcher
cat > ~/.local/state/better-talker/dispatcher/auto.json <<'JSON'
{"enabled": true, "max_missions_per_day": 12,
 "max_tokens_per_day": 500000, "max_paid_cost_per_day": 0}
JSON

# 3) Instalar a unidade (substitui o serviço sombra; não rodar os dois)
systemctl --user disable --now better-talker-dispatcher-shadow.service
cp .opencode/systemd/better-talker-dispatcher-auto.service \
  ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now better-talker-dispatcher-auto.service
journalctl --user -u better-talker-dispatcher-auto.service -f
```

Estreia recomendada pelo plano: primeiras missões somente leitura de
baixo risco enfileiradas de uma vez; critério de aceite é as três
executarem em sequência sem nenhum comando do mantenedor.

## Roteiro de teste do kill switch (antes de confiar)

1. **Camada 1:** com uma missão somente leitura na fila,
   `touch ~/.local/state/better-talker/dispatcher/PAUSED` — o journal
   registra `paused: true` e nada despacha; `rm` do arquivo e a
   missão despacha no ciclo seguinte.
2. **Camada 1 no meio:** enfileirar duas missões, criar o `PAUSED`
   durante a primeira — a primeira termina, a segunda não despacha
   até remover o arquivo.
3. **Camada 2:** `systemctl --user stop
   better-talker-dispatcher-auto.service` — o processo encerra na
   hora; `systemctl --user status` mostra inativo. Se havia missão
   em andamento, reconciliar com `--status` antes de qualquer
   decisão; nada é reenviado ao religar.
4. **Desligar de vez:** `"enabled": false` no `auto.json` (efeito no
   próximo ciclo, sem reinício) ou
   `systemctl --user disable --now better-talker-dispatcher-auto.service`.
   Para voltar à Fase 1, religar o serviço sombra.

## O que a Fase 2 não faz

Não gera a próxima missão (Fase 3), não commita nem abre PR
(Fase 4), não mergeia nada, não fecha UNKNOWN, não eleva o próprio
orçamento e não inicia ciclo de produto por conta própria: despacha
somente missões já enfileiradas dentro do escopo autorizado de cada
uma.
