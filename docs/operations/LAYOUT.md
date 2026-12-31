# Layout único multi-projeto (anti-bagunça)

**Status:** regra vigente de organização. **Sem migração de estado nesta fase:**
`state.json`, `panel-projects.json` e os diretórios atuais permanecem onde
estão; a migração para `projects/<id>/` só ocorre em janela própria, com
autorização humana (checklist no Apêndice A do relatório
`docs/reports/2026-12-31-cleanup-audit.md`).

## 1. Modelo multi-projeto

O registry `~/.config/better-talker/panel-projects.json` é a **fonte única**:
cada projeto declara `id`, `name`, `repo_path`, `state_dir`, `backlog_path` e
`capabilities`. O layout alvo é:

```text
~/.config/better-talker/
├── panel-projects.json        # registry único (fonte de verdade)
└── opencode-password.cred     # credencial cifrada compartilhada

~/.local/state/better-talker/            # PLATAFORMA compartilhada
├── platform/
│   ├── endpoint.json                    # instância OpenCode local (42623)
│   ├── automation-checkpoints/          # checkpoints da plataforma
│   └── audits.jsonl                     # auditoria de plataforma (registry)
└── projects/<project-id>/               # UM DIRETÓRIO POR PROJETO
    ├── dispatcher/{state.json,auto.json,coordinator.json,pr-state.json,*.lock}
    ├── queue/  proposals/  escalations/          # ativos
    ├── queue-arquivo/  proposals-arquivo/  escalations-arquivo/
    ├── results/  approvals.jsonl  question-waits.json  endpoint.json
    ├── worktrees/{seat-leases.json,worker-1..N/}     # isolado por projeto
    ├── mentor/  build-locks/
    └── checkpoints/                     # checkpoints deste projeto

<repo_path de cada projeto>/             # código + docs + BACKLOG.md próprios
├── .opencode/scripts/                   # ÚNICA cópia dos scripts de automação
├── .opencode/systemd/                   # espelho das units
└── docs/operations/BACKLOG.md           # fila do projeto
```

O registry atual mapeia `better-talker.state_dir` para
`/home/guilherme/.local/state/better-talker` (layout legado ainda não
migrado). `healthagentforms` tem `state_dir: null` e automação não configurada
(`unavailable_reason`). O layout legado é dívida histórica do better-talker,
**não** o padrão novo; quando a migração for autorizada, `state_dir` passa a
`~/.local/state/better-talker/projects/better-talker` e o registry continua
sendo a única fonte de resolução.

## 2. Regras

- Todo artefato de projeto vive em `projects/<id>/` (ou no `state_dir` legado
  durante a transição); nada em `~/Documentos` fora do `repo_path` declarado,
  nada em `/tmp` como armazenamento persistente.
- Configuração por projeto (`auto.json`, `coordinator.json`, `PAUSED`,
  `mentor/`, limites, `watcher_*`, `coordinator_auto_answer`) é independente
  entre projetos.
- Worktree de agente somente `<state_dir>/worktrees/worker-N`
  (`coord_seat_worktrees` já deriva de `state_root(state_path)`; com
  `state_dir` por projeto os assentos ficam isolados automaticamente).
- Nenhuma cópia de script fora do `repo_path` (sem
  `~/.local/share/better-talker/coord_panel.py`); units sempre apontam para
  `<repo_path>/.opencode/scripts/coord_panel.py` e usam
  `~/.config/systemd/user/opencode-password.cred`.
- Checkpoint somente via `scripts/checkpoint_automation.sh --project <id>`,
  gravando em `<state_dir>/checkpoints/`; checkpoints da plataforma ficam em
  `~/.local/state/better-talker/platform/automation-checkpoints/`.
- `proposals-archive/` não existe como nome alternativo: o histórico canônico
  é `proposals-arquivo/`. Higiene de fila/propostas/escalações é somente
  `coord_ops.py status` (leitura) e `coord_ops.py archive` (move para
  `*-arquivo/`, dry-run por padrão, flock e auditoria).
- Staging temporário usa `tempfile`/`mktemp` respeitando `TMPDIR`. Testes e CI
  usam `HOME`/`TMPDIR`/`XDG_STATE_HOME` isolados via `ci_netguard`, sem rede e
  sem escrever no PC real.
- Remoção de worktree histórico somente com `git worktree remove` e
  autorização humana; proibido `rm -rf` em worktree.

## 3. Auditoria de caminhos (estado atual)

| Origem | Escrita | Situação |
|---|---|---|
| `scripts/checkpoint_automation.sh` | antes: `repo/../backups/` e `~/.local/share/.../coord_panel.py` | **Corrigido**: resolve `repo_path`/`state_dir` pelo registry via `--project <id>` e grava em `<state_dir>/checkpoints/`; cópia antiga fora da lista; inclui módulos, testes, docs e units ativos. |
| `.opencode/systemd/better-talker-painel.service` | unit órfã para cópia em `~/.local/share` com credencial errada | **Removido**. |
| `.opencode/systemd/bt-painel.service` | espelho apontava para cópia antiga | **Corrigido**: espelho igual à unit instalada, apontando para `repo/.opencode/scripts/coord_panel.py` e credencial `opencode-password`. |
| `coord_panel.py`, `coord_ops.py`, `coord_mentor.py`, `coord_dispatcher*.py`, `coord_question_bridge.py`, `coord_build_gate.py`, `coord_seat_worktrees.py` | `BETTER_TALKER_STATE_DIR`/`state_dir` do projeto (registry) | Dentro da regra; testes isolam `HOME`/`TMPDIR`. |
| `coord_watcher.py` | `~/.local/state/better-talker/` e `REPO` padrão | Estado atual do projeto `better-talker`; caminho fixo legado documentado para a migração (checklist). |
| `coord_checkpoint.py`, `coord_pilot.py`, `coord_dispatcher_shadow.py`, `coord_dispatcher.py`, `coord_coordinator.py` | defaults em `~/.local/state/better-talker/...` | Dentro do `state_dir` legado do projeto; revisar resolução por registry na migração futura. Preservar a lista de 5 `GOVERNANCE_DOCS` de `coord_checkpoint.py` (usada por CI/checkpoint). |
| `coord_trust_crossuid_harness.py`, `coord_trust_crossuid_common.py`, `coord_trust_cross_uid_probe.py`, `coord_pilot_cli.py` | staging efêmero em `/tmp`/`TMPDIR` (probe/plano) | Efêmero de teste/probe, não persistente; `PROBE_TEMP_RESOURCE` é apenas constante de plano. |
| `scripts/safe-instrument.sh`, `scripts/stt-wer.sh` | `qa-results/` no repo e device ADB | Ferramentas manuais host-only, fora da automação; não executadas nesta entrega. |
| `scripts/organizacao/` | one-off históricos de 10/12/2026 | Mantidos como histórico; não executar como parte do layout. |
| Testes (`.opencode/scripts/test_*.py`) | diretórios temporários/`HOME` isolado | Executados com `HOME`/`TMPDIR`/`XDG_STATE_HOME` isolados via `ci_netguard` no CI. |

## 4. Pendências de adoção (sem migração agora)

1. `panel-projects.json` continua com `better-talker.state_dir` na raiz
   legada até a janela de migração.
2. `platform/` e `projects/<id>/` ainda não existem no estado real.
3. Os caminhos defaults legados de `coord_watcher.py`, `coord_checkpoint.py`,
   `coord_pilot.py` e `coord_dispatcher*.py` devem passar a resolver pelo
   registry/`BETTER_TALKER_STATE_DIR` na mesma janela (Apêndice A).
