# Layout único multi-projeto (anti-bagunça)

**Status:** regra vigente de organização. **Sem migração de estado nesta fase:**
`state.json`, `panel-projects.json` e os diretórios atuais permanecem onde
estão; a migração para `projects/<id>/` só ocorre em janela própria, com
autorização humana (checklist no apêndice A do relatório
`docs/reports/2026-12-31-cleanup-audit.md`).

## 1. Fontes únicas

| Artefato | Local único | Regra |
|---|---|---|
| Registry de projetos | `~/.config/better-talker/panel-projects.json` | Fonte única de `repo_path`, `state_dir`, GitHub, backlog e capacidades por projeto. Nenhum script cria outro registry. |
| Plataforma compartilhada | `~/.local/state/better-talker/platform/` | Estado da plataforma de coordenação/painel que não pertence a um projeto. |
| Estado por projeto | `~/.local/state/better-talker/projects/<id>/` | `state_dir` do projeto declarado no registry (modelo alvo; ver migração futura). |
| Código e units | `<repo_path>/.opencode/` (espelho das units em `<repo_path>/.opencode/systemd/`) | Nenhuma cópia de código/units em `~/.local/share/better-talker/`. |
| Documentação | `<repo_path>/docs/` | Docs de produto/operação no repo; relatórios datados em `docs/reports/`. |
| Checkpoints | `<state_dir>/checkpoints/` | Somente via `scripts/checkpoint_automation.sh --project <id>`. |
| Units instaladas | `~/.config/systemd/user/` | Espelho fiel em `<repo_path>/.opencode/systemd/`; sem unit órfã. |

O registry atual mapeia `better-talker.state_dir` para
`/home/guilherme/.local/state/better-talker` (layout legado ainda não
migrado). `healthagentforms` tem `state_dir: null` e automação desligada.
Quando a migração for autorizada, `better-talker.state_dir` passa a
`~/.local/state/better-talker/projects/better-talker` e
`panel-projects.json` continua sendo a única fonte de resolução.

## 2. Subdiretórios declarados do estado do projeto

Dentro do `state_dir` do projeto declarado no registry:

| Caminho relativo | Conteúdo |
|---|---|
| `dispatcher/` | `state.json`, `auto.json`, `coordinator.json`, leases/misses e `PAUSED`. |
| `queue/`, `queue-arquivo/` | Fila ativa e histórico arquivado. |
| `proposals/`, `proposals-arquivo/` | Propostas ativas e histórico arquivado. |
| `escalations/`, `escalations-arquivo/` | Escalações ativas e histórico arquivado. |
| `results/` | Resultados de missões. |
| `approvals.jsonl` | Auditoria de aprovações/decisões. |
| `worktrees/worker-N/` | Worktrees dos assentos do projeto (`worker-1..N`). |
| `mentor/` | Diálogo/estado do mentor. |
| `build-locks/` | Locks de build. |
| `checkpoints/` | Checkpoints gerados por `scripts/checkpoint_automation.sh`. |
| `reconciliation/` | Preservações `0600` do `coord_ops reconcile`. |
| `coord-pilot/`, `coord-p12/` | Estado dos pilotos/experimentos de coordenação do projeto. |
| `watcher-seen.json`, `endpoint.json`, `question-waits.json` | Estado auxiliar legado permitido dentro do `state_dir`. |

`proposals-archive/` deixa de existir como nome alternativo: o histórico
canônico é `proposals-arquivo/` (movido, nunca apagado).

## 3. Regra de escrita

- **Nenhum script cria diretório ou grava artefato persistente fora do
  `state_dir` do projeto declarado no registry.** Exceções explícitas:
  `repo_path` (código/docs), `~/.config/systemd/user/` (instalação de
  unit feita por humano/instalador) e `TMPDIR` para staging efêmero.
- **Staging temporário** usa `tempfile`/`mktemp` respeitando `TMPDIR`.
  Testes e CI usam `HOME`/`TMPDIR`/`XDG_STATE_HOME` isolados via
  `ci_netguard` e nunca escrevem no PC real nem na rede.
- **Higiene de fila/propostas/escalações:** somente `coord_ops.py status`
  (leitura) e `coord_ops.py archive` (move para `*-arquivo/`, dry-run por
  padrão, flock e auditoria). Não criar outro arquivador.
- **Worktree de agente:** somente `<state_dir>/worktrees/worker-N`,
  registrado pelo `coord_seat_worktrees.py`. Worktrees histórico/
  experimental não são criados por script novo; remoção só via
  `git worktree remove` após autorização.
- **Checkpoints:** somente `scripts/checkpoint_automation.sh --project <id>`
  (padrão `better-talker`), que resolve `repo_path`/`state_dir` pelo
  registry e grava em `<state_dir>/checkpoints/`. O script lista todos os
  scripts ativos de `.opencode/scripts/`, units do espelho, docs de
  operação vigentes e estado mínimo do dispatcher; não inclui cópias em
  `~/.local/share/`.
- **Sem cópias em `~/.local/share/better-talker/`:** units apontam para o
  script no `repo_path`; qualquer cópia antiga é órfã e não entra em
  checkpoint.

## 4. Auditoria de caminhos (estado atual)

| Origem | Escrita | Situação |
|---|---|---|
| `scripts/checkpoint_automation.sh` | antes: `repo/../backups/` e `~/.local/share/.../coord_panel.py` | **Corrigido**: registry + `<state_dir>/checkpoints/`; cópia antiga removida da lista. |
| `.opencode/systemd/better-talker-painel.service` | unit órfã para cópia em `~/.local/share` | **Removido**. |
| `.opencode/systemd/bt-painel.service` | espelho divergia da unit instalada (cópia antiga) | **Corrigido**: espelho igual à unit instalada, apontando para `repo/.opencode/scripts/coord_panel.py`. |
| `coord_panel.py`, `coord_ops.py`, `coord_mentor.py`, `coord_dispatcher*.py`, `coord_question_bridge.py`, `coord_build_gate.py`, `coord_seat_worktrees.py` | `BETTER_TALKER_STATE_DIR`/`state_dir` do projeto (registry) | Dentro da regra; testes isolam `HOME`/`TMPDIR`. |
| `coord_watcher.py` | `~/.local/state/better-talker/` e `REPO` padrão | Estado atual do projeto `better-talker`; caminho fixo legado documentado para a migração (checklist). |
| `coord_checkpoint.py`, `coord_pilot.py`, `coord_dispatcher_shadow.py`, `coord_dispatcher.py`, `coord_coordinator.py` | defaults em `~/.local/state/better-talker/...` | Dentro do `state_dir` legado do projeto; revisar resolução por registry na migração futura. |
| `coord_trust_crossuid_harness.py`, `coord_trust_crossuid_common.py`, `coord_trust_cross_uid_probe.py`, `coord_pilot_cli.py` | staging efêmero em `/tmp`/`TMPDIR` (probe/plano) | Efêmero de teste/probe, não persistente; sem escrita em state real. `PROBE_TEMP_RESOURCE` é apenas constante de plano. |
| `scripts/safe-instrument.sh`, `scripts/stt-wer.sh` | `qa-results/` no repo e device ADB | Ferramentas manuais host-only, fora da automação; não executadas nesta entrega. |
| Testes (`.opencode/scripts/test_*.py`) | diretórios temporários/`HOME` isolado | Executados com `HOME`/`TMPDIR`/`XDG_STATE_HOME` isolados via `ci_netguard` no CI. |
