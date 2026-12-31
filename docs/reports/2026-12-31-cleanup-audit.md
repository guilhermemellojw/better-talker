# Auditoria e limpeza profunda da automação — 2026-12-31

**Escopo:** auditoria somente leitura (Fase 0), limpeza segura e reversível
(Fase 1), decisão humana (Fase 2) e layout multi-projeto (Fase 3), sem sudo,
sem instalação no Fedora, sem serviços novos, sem renovação de P52, sem merge
e sem tocar nas branches `reconcile/*`, worktrees protegidas ou artefatos P53.

**Base:** `origin/main` = `98eeb329` (Cortes A–D). A branch
`ui/office-corte-c` (`98eeb329`) e a branch antiga
`chore/cleanup-audit-layout-2026-12-31` (`f974c752`) foram preservadas; esta
entrega vive na branch `chore/cleanup-audit-98eeb329`, criada a partir de
`98eeb329` carregando o trabalho de limpeza. `docs/operations/LAYOUT.md` é a
regra vigente e descreve o layout **multi-projeto** (registry → `platform/` +
`projects/<id>/`). Estado **não migrado**: `state.json` e
`panel-projects.json` intactos.

## Resumo para decisão

- **(a) Limpo nesta entrega:** unit órfã
  `.opencode/systemd/better-talker-painel.service`; espelho
  `.opencode/systemd/bt-painel.service` alinhado à unit instalada (sem cópia
  em `~/.local/share/better-talker`); `scripts/checkpoint_automation.sh`
  reescrito (registry via `--project <id>`, grava em
  `<state_dir>/checkpoints/`, inclui todos os módulos/testes/docs/units ativos
  e não inclui cópia antiga); dois JSON em
  `~/.local/state/better-talker/proposals-archive/` movidos para
  `proposals-arquivo/` (204 arquivos no total, conteúdo idêntico conferido por
  SHA-256); 84 `hs_err_pid*.log` + 44 `replay_pid*.log` (~50 MB, ignorados no
  git) removidos da raiz; `__pycache__` de `.opencode/scripts`/`ci_netguard`
  removido; entrada quebrada `/tmp/bt115` removida por `git worktree prune`;
  funções/constantes mortas confirmadas removidas
  (`_evaluation_failures`, `EVALUATION_FAILURE_THRESHOLD`, `DEFAULT_RESULTS`,
  `intent_path`, `_ops_counts_from_state`, `peer_identity_from_credentials`,
  `service_socket_roundtrip`, `SERVICE_SCHEMA`, `AVAILABILITY_STATES`) e
  `if False` de `test_coord_ledger.py` removido; headers/docs obsoletos
  atualizados; linha e seção AUTO-12 atualizadas para concluído/desligado
  (PR #200 mergeado em 31/12/2026); cabeçalho de `ROADMAP.md` reforçando §1
  como referência viva; `ACTIVE_TASKS.md` não foi tocado.
- **(b) Serve e fica:** código ativo de coordenação/painel/ops/mentor e testes;
  6 units instaladas e seus espelhos; docs vivos e dependências de código;
  worktrees preservadas (136, incluindo assentos, branches `reconcile/*`,
  APK certificado e worktrees sujas); `proposals-arquivo/`, `queue-arquivo/`,
  `results/`, `mentor/`, `approvals.jsonl`, checkpoints existentes em
  `backups/`; histórico P53/P54 intacto; `better-talker-dispatcher-shadow`
  mantido como dormint intencional (inativo/disabled, com testes e docs).
- **(c) Aguarda autorização humana:** remoção dos 27 worktrees limpos já
  contidos em `origin/main` (tabela na seção 3), arquivamento/remoção de
  `backups/btwork/` (1,4 GB), decisão sobre `backups/automation-checkpoint-*`
  (33 arquivos, 9 MB), remoção da cópia órfã
  `~/.local/share/better-talker/coord_panel.py` (já fora do checkpoint),
  migração de estado para `projects/better-talker/` (checklist no Apêndice A).
- **(d) Regras do novo layout:** `docs/operations/LAYOUT.md` — registry
  `~/.config/better-talker/panel-projects.json` como fonte única (id, name,
  repo_path, state_dir, backlog_path, capabilities); credencial cifrada
  compartilhada `~/.config/better-talker/opencode-password.cred`; plataforma em
  `~/.local/state/better-talker/platform/{endpoint.json,automation-checkpoints/,audits.jsonl}`;
  estado por projeto em `~/.local/state/better-talker/projects/<id>/`
  (`dispatcher/`, `queue*/`, `proposals*/`, `escalations*/`, `results/`,
  `approvals.jsonl`, `question-waits.json`, `endpoint.json`,
  `worktrees/{seat-leases.json,worker-1..N/}`, `mentor/`, `build-locks/`,
  `checkpoints/`); código/units em `<repo_path>/.opencode/` sem cópias em
  `~/.local/share/`; nenhum script cria diretório fora do `state_dir` do
  projeto; checkpoints somente via `scripts/checkpoint_automation.sh
  --project <id>`; `coord_ops.py status/archive` é a única higiene de
  `*-arquivo/`.

## 1. Fase 0 — Inventário somente leitura

### 1.1 Módulos `.opencode/scripts/*.py` (82 arquivos: 45 `test_*.py` + 37 não-teste, incluindo `demo_communication.py`)

| Módulo | Linhas | Importa | Importado por | Referências (units/CLI/docs/outros) |
|---|---:|---|---|---|
| `ci_discover.py` | 22 | — | — | `.github/workflows/coord-python.yml`, `docs/reports/2026-11-27-coord-ci-p2-python.md`, `docs/reports/2026-11-27-coord-ci-p3-isolation.md` |
| `ci_network_probe.py` | 120 | — | — | `.github/workflows/coord-python.yml`, `docs/reports/2026-11-27-coord-ci-p3-isolation.md` |
| `coord_authority.py` | 511 | — | `coord_authority_signed`, `coord_p14b`, `coord_p14b_authority`, `coord_trust_crossuid_common`, `test_coord_authority`, `test_coord_authority_signed`, `test_coord_p14b_authority`, `test_coord_trust_service` | `coord_authority_signed.py`, `coord_p14b.py`, `coord_p14b_authority.py`, `coord_trust_crossuid_common.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service.py`, `test_coord_authority_signed.py`, `test_coord_p14b_authority.py`, `test_coord_trust_crossuid.py`, `test_coord_trust_service.py`, `test_p14b.py`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p47-exception-handler.md`, `docs/reports/2026-11-27-p14b-authority-integration.md` |
| `coord_authority_signed.py` | 747 | `coord_authority` | `coord_p14b`, `coord_p14b_authority`, `coord_trust_crossuid_common`, `coord_trust_crossuid_harness`, `coord_trust_service`, `test_coord_authority_signed`, `test_coord_p14b_authority`, `test_coord_trust_crossuid`, `test_coord_trust_service`, `test_p14b` | `coord_p14b.py`, `coord_p14b_authority.py`, `coord_trust_crossuid_common.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service.py`, `test_coord_p14b_authority.py`, `test_coord_trust_crossuid.py`, `test_coord_trust_service.py`, `test_p14b.py`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p47-exception-handler.md`, `docs/reports/2026-11-27-p14b-authority-integration.md` |
| `coord_build_gate.py` | 162 | — | `coord_coordinator`, `test_coord_build_gate`, `test_coord_worker_pool` | `coord_coordinator.py`, `coord_panel.py`, `test_coord_coordinator.py`, `test_coord_panel.py`, `test_coord_worker_pool.py`, `scripts/checkpoint_automation.sh` |
| `coord_checkpoint.py` | 1546 | — | `coord_pilot`, `coord_pilot_cli`, `test_communication`, `test_coord_checkpoint_kernel`, `test_p14a4`, `test_pilot_adapter`, `test_pilot_closure`, `test_pilot_endpoint`, `test_pilot_executor`, `test_pilot_p13`, `test_supervisor` | `coord_mentor.py`, `coord_panel.py`, `coord_pilot.py`, `coord_pilot_cli.py`, `coord_question_bridge.py`, `test_communication.py`, `test_coord_checkpoint_kernel.py`, `test_p14a4.py`, `test_pilot_adapter.py`, `test_pilot_closure.py`, `test_pilot_endpoint.py`, `test_pilot_executor.py`, `test_pilot_p13.py`, `test_supervisor.py`, `docs/operations/AGENT_KERNEL.md`, `docs/operations/P0_METRICS.md`, `docs/reports/2026-11-25-coord-04-p3a2-closure.md`, `docs/reports/2026-11-26-coord-04-p11-closure.md`, `docs/reports/2026-11-26-coord-04-p34-addendum.md`, `docs/reports/2026-11-26-coord-04-p3b31-hy4-session.md` |
| `coord_communication.py` | 1068 | — | `coord_p14_adapter`, `coord_p14b`, `coord_p14b_authority`, `coord_pilot`, `coord_pilot_cli`, `coord_trust_crossuid_common`, `coord_trust_service`, `demo_communication`, `test_communication`, `test_coord_p14b_authority`, `test_coord_trust_service`, `test_p14a`, `test_p14a2`, `test_p14a3`, `test_p14a4`, `test_p14b`, `test_pilot_adapter`, `test_pilot_api_compat`, `test_pilot_closure`, `test_pilot_contract`, `test_pilot_endpoint`, `test_pilot_executor`, `test_pilot_model`, `test_pilot_p11`, `test_pilot_p13`, `test_pilot_p34`, `test_pilot_p34_addendum`, `test_pilot_p35`, `test_pilot_p7` | `coord_authority_signed.py`, `coord_p14_adapter.py`, `coord_p14b.py`, `coord_p14b_authority.py`, `coord_pilot.py`, `coord_pilot_cli.py`, `coord_trust_crossuid_common.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service.py`, `demo_communication.py`, `test_communication.py`, `test_coord_p14b_authority.py`, `test_coord_trust_service.py`, `test_p14a.py`, `test_p14a2.py`, `test_p14a3.py`, `test_p14a4.py`, `test_p14b.py`, `test_pilot_adapter.py`, `test_pilot_api_compat.py` |
| `coord_coordinator.py` | 1455 | `coord_build_gate`, `coord_dispatcher`, `coord_dispatcher_auto`, `coord_dispatcher_shadow`, `coord_seat_worktrees` | `coord_dispatcher_auto`, `coord_panel`, `test_coord_coordinator`, `test_coord_panel`, `test_coord_seat_worktrees` | `coord_ops.py`, `coord_panel.py`, `coord_question_bridge.py`, `coord_watcher.py`, `test_coord_panel.py`, `test_coord_seat_worktrees.py`, `docs/operations/BACKLOG.md`, `docs/operations/DISPATCHER.md`, `docs/operations/PHASE3_COORDINATOR.md`, `scripts/checkpoint_automation.sh` |
| `coord_dispatcher.py` | 3826 | `coord_dispatcher_auto`, `coord_model_pool`, `coord_pilot`, `coord_seat_worktrees` | `coord_coordinator`, `coord_dispatcher_auto`, `coord_dispatcher_shadow`, `coord_panel`, `coord_pr_publisher`, `test_coord_coordinator`, `test_coord_dispatcher`, `test_coord_dispatcher_auto`, `test_coord_dispatcher_shadow`, `test_coord_panel`, `test_coord_pr_publisher`, `test_coord_question_bridge`, `test_coord_seat_worktrees`, `test_coord_worker_pool` | `coord_checkpoint.py`, `coord_coordinator.py`, `coord_dispatcher_shadow.py`, `coord_mentor.py`, `coord_ops.py`, `coord_panel.py`, `coord_pr_publisher.py`, `coord_question_bridge.py`, `test_coord_coordinator.py`, `test_coord_dispatcher_auto.py`, `test_coord_dispatcher_shadow.py`, `test_coord_panel.py`, `test_coord_pr_publisher.py`, `test_coord_question_bridge.py`, `test_coord_seat_worktrees.py`, `test_coord_worker_pool.py`, `.opencode/systemd/better-talker-dispatcher-auto.service`, `.opencode/systemd/better-talker-dispatcher-shadow.service`, `docs/COORDINATOR.md`, `docs/DECISIONS.md` |
| `coord_dispatcher_auto.py` | 1213 | `coord_coordinator`, `coord_dispatcher`, `coord_dispatcher_shadow`, `coord_pilot`, `coord_question_bridge`, `coord_seat_worktrees` | `coord_coordinator`, `coord_dispatcher`, `coord_panel`, `test_coord_dispatcher_auto`, `test_coord_worker_pool` | `coord_panel.py`, `test_coord_worker_pool.py`, `.opencode/systemd/better-talker-dispatcher-auto.service`, `docs/operations/AUTO_SERVICE.md`, `docs/operations/BACKLOG.md`, `docs/operations/DISPATCHER.md`, `scripts/checkpoint_automation.sh` |
| `coord_dispatcher_shadow.py` | 230 | `coord_dispatcher`, `coord_pilot` | `coord_coordinator`, `coord_dispatcher_auto`, `coord_pr_publisher`, `test_coord_dispatcher_auto`, `test_coord_dispatcher_shadow` | `coord_coordinator.py`, `coord_dispatcher_auto.py`, `coord_pr_publisher.py`, `test_coord_dispatcher_auto.py`, `.opencode/systemd/better-talker-dispatcher-shadow.service`, `docs/operations/DISPATCHER.md`, `docs/operations/SHADOW_SERVICE.md` |
| `coord_evaluation_report.py` | 212 | — | `test_coord_evaluation_report` | `docs/operations/P1_METRICS.md` |
| `coord_ledger.py` | 2486 | `coord_ledger_authority` | `coord_p14_adapter`, `coord_p14b`, `coord_pilot_cli`, `coord_trust_service`, `test_coord_ledger`, `test_coord_ledger_11`, `test_coord_p14b_authority`, `test_coord_trust_service`, `test_p14a`, `test_p14a2`, `test_p14a3`, `test_p14a4`, `test_p14a5`, `test_p14b` | `coord_p14_adapter.py`, `coord_p14b.py`, `coord_p14b_authority.py`, `coord_pilot_cli.py`, `coord_trust_crossuid_common.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service.py`, `test_coord_authority_signed.py`, `test_coord_ledger_11.py`, `test_coord_p14b_authority.py`, `test_coord_trust_service.py`, `test_p14a.py`, `test_p14a2.py`, `test_p14a3.py`, `test_p14a4.py`, `test_p14a5.py`, `test_p14b.py`, `docs/reports/2026-11-27-coord-04-p13-closure.md`, `docs/reports/2026-11-27-coord-04-p14a4-reconciliation.md`, `docs/reports/2026-11-27-coord-05a-p2-authority-integrity.md` |
| `coord_ledger_authority.py` | 444 | — | `coord_ledger`, `coord_p14b`, `coord_p14b_authority`, `coord_trust_service`, `test_coord_ledger_11`, `test_coord_p14b_authority`, `test_coord_trust_service`, `test_p14b` | `coord_ledger.py`, `coord_p14b.py`, `coord_p14b_authority.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service.py`, `test_coord_ledger_11.py`, `test_coord_p14b_authority.py`, `test_coord_trust_service.py`, `test_p14b.py`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md` |
| `coord_mentor.py` | 1489 | — | `coord_panel`, `test_coord_mentor`, `test_coord_panel` | `coord_panel.py`, `test_coord_panel.py`, `docs/operations/PHASE5_DESIGN.md` |
| `coord_model_policy.py` | 2254 | — | `coord_model_pool`, `coord_p14_adapter`, `coord_pilot_cli`, `test_coord_model_policy`, `test_coord_model_pool` | `coord_model_pool.py`, `coord_p14_adapter.py`, `coord_pilot_cli.py`, `test_coord_model_pool.py`, `test_p14a.py`, `test_p14a3.py`, `docs/reports/2026-11-27-coord-04-p13-closure.md`, `docs/reports/2026-11-27-p14b-authority-integration.md` |
| `coord_model_pool.py` | 338 | `coord_model_policy`, `coord_pilot` | `coord_dispatcher`, `coord_panel`, `coord_prova_p12`, `test_coord_model_pool` | `coord_dispatcher.py`, `coord_panel.py`, `coord_prova_p12.py`, `docs/operations/P1_METRICS.md` |
| `coord_ops.py` | 1066 | — | `coord_panel`, `test_coord_ops` | `.github/workflows/coord-ops-p9.yml`, `coord_panel.py`, `test_coord_panel.py` |
| `coord_p14_adapter.py` | 465 | `coord_communication`, `coord_ledger`, `coord_model_policy`, `coord_pilot` | `coord_p14b`, `coord_pilot_cli`, `test_p14a`, `test_p14a2`, `test_p14a3`, `test_p14a4`, `test_p14a5` | `coord_p14b.py`, `coord_pilot_cli.py`, `test_p14a.py`, `test_p14a2.py`, `test_p14a3.py`, `test_p14a4.py`, `test_p14a5.py`, `docs/reports/2026-11-27-coord-04-p14a4-reconciliation.md` |
| `coord_p14b.py` | 699 | `coord_authority`, `coord_authority_signed`, `coord_communication`, `coord_ledger`, `coord_ledger_authority`, `coord_p14_adapter`, `coord_pilot`, `coord_pilot_cli` | `coord_pilot_cli`, `coord_trust_crossuid_common`, `coord_trust_crossuid_harness`, `test_coord_trust_crossuid`, `test_coord_trust_service`, `test_p14a`, `test_p14a2`, `test_p14a5`, `test_p14b` | `coord_trust_crossuid_common.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service.py`, `test_coord_p14b_authority.py`, `test_coord_trust_crossuid.py`, `test_coord_trust_service.py`, `test_p14a.py`, `test_p14a2.py`, `test_p14a5.py`, `test_p14b.py`, `docs/reports/2026-11-27-coord-p14b-synthetic-integration.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p47-exception-handler.md`, `docs/reports/2026-11-27-p14b-authority-integration.md` |
| `coord_p14b_authority.py` | 951 | `coord_authority`, `coord_authority_signed`, `coord_communication`, `coord_ledger_authority` | `coord_trust_crossuid_common`, `coord_trust_service`, `test_coord_p14b_authority`, `test_coord_trust_service` | `coord_trust_crossuid_common.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service.py`, `test_coord_trust_service.py`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p47-exception-handler.md`, `docs/reports/2026-11-27-p14b-authority-integration.md` |
| `coord_panel.py` | 11641 | `coord_coordinator`, `coord_dispatcher`, `coord_dispatcher_auto`, `coord_mentor`, `coord_model_pool`, `coord_ops`, `coord_question_bridge` | `test_coord_panel` | `.opencode/systemd/better-talker-painel.service`, `.opencode/systemd/bt-painel.service`, `docs/operations/BACKLOG.md`, `docs/operations/PHASE5_PANEL.md`, `scripts/checkpoint_automation.sh` |
| `coord_pilot.py` | 1886 | `coord_checkpoint`, `coord_communication` | `coord_dispatcher`, `coord_dispatcher_auto`, `coord_dispatcher_shadow`, `coord_model_pool`, `coord_p14_adapter`, `coord_p14b`, `coord_pilot_cli`, `coord_prova_p12`, `test_coord_model_pool`, `test_p14a`, `test_p14a2`, `test_p14a3`, `test_p14a4`, `test_p14a5`, `test_p14b`, `test_pilot_adapter`, `test_pilot_api_compat`, `test_pilot_closure`, `test_pilot_contract`, `test_pilot_endpoint`, `test_pilot_executor`, `test_pilot_model`, `test_pilot_p11`, `test_pilot_p13`, `test_pilot_p34`, `test_pilot_p34_addendum`, `test_pilot_p35`, `test_pilot_p7` | `coord_dispatcher.py`, `coord_dispatcher_auto.py`, `coord_dispatcher_shadow.py`, `coord_model_pool.py`, `coord_p14_adapter.py`, `coord_p14b.py`, `coord_pilot_cli.py`, `coord_prova_p12.py`, `test_coord_model_pool.py`, `test_p14a.py`, `test_p14a2.py`, `test_p14a3.py`, `test_p14a4.py`, `test_p14a5.py`, `test_p14b.py`, `test_pilot_adapter.py`, `test_pilot_api_compat.py`, `test_pilot_closure.py`, `test_pilot_contract.py`, `test_pilot_endpoint.py` |
| `coord_pilot_cli.py` | 1400 | `coord_checkpoint`, `coord_communication`, `coord_ledger`, `coord_model_policy`, `coord_p14_adapter`, `coord_p14b`, `coord_pilot` | `coord_p14b`, `test_p14a`, `test_p14a2`, `test_p14a3`, `test_p14a4`, `test_p14a5`, `test_p14b`, `test_pilot_api_compat`, `test_pilot_closure`, `test_pilot_contract`, `test_pilot_endpoint`, `test_pilot_executor`, `test_pilot_model`, `test_pilot_p11`, `test_pilot_p34`, `test_pilot_p34_addendum`, `test_pilot_p35`, `test_pilot_p7` | `test_p14a.py`, `test_p14a2.py`, `test_p14a3.py`, `test_p14a4.py`, `test_p14a5.py`, `test_p14b.py`, `test_pilot_api_compat.py`, `test_pilot_closure.py`, `test_pilot_contract.py`, `test_pilot_endpoint.py`, `test_pilot_executor.py`, `test_pilot_model.py`, `test_pilot_p11.py`, `test_pilot_p34.py`, `test_pilot_p34_addendum.py`, `test_pilot_p35.py`, `test_pilot_p7.py`, `docs/reports/2026-11-25-coord-04-p3a2-closure.md`, `docs/reports/2026-11-25-coord-04-p3b0-connection.md`, `docs/reports/2026-11-25-coord-04-p3b1-real-preflight.md` |
| `coord_pr_publisher.py` | 671 | `coord_dispatcher`, `coord_dispatcher_shadow`, `coord_seat_worktrees` | `test_coord_pr_publisher` | `.opencode/systemd/better-talker-pr-publisher.service`, `docs/operations/PHASE4_PR_PUBLISHER.md`, `scripts/checkpoint_automation.sh` |
| `coord_prova_p12.py` | 520 | `coord_model_pool`, `coord_pilot` | `test_coord_prova_p12` | — |
| `coord_question_bridge.py` | 764 | — | `coord_dispatcher_auto`, `coord_panel`, `test_coord_dispatcher_auto`, `test_coord_question_bridge` | `coord_dispatcher_auto.py`, `coord_panel.py`, `test_coord_dispatcher_auto.py`, `test_coord_panel.py`, `scripts/checkpoint_automation.sh` |
| `coord_seat_worktrees.py` | 404 | — | `coord_coordinator`, `coord_dispatcher`, `coord_dispatcher_auto`, `coord_pr_publisher`, `test_coord_seat_worktrees` | `coord_coordinator.py`, `coord_dispatcher.py`, `coord_dispatcher_auto.py`, `coord_pr_publisher.py`, `scripts/checkpoint_automation.sh` |
| `coord_trust_cross_uid_probe.py` | 108 | — | — | `.github/workflows/coord-python.yml`, `docs/operations/trust-service-deployment.md`, `docs/reports/2026-11-27-coord-trust-boundary-p3.md` |
| `coord_trust_crossuid_client.py` | 778 | `coord_trust_crossuid_common`, `coord_trust_service` | — | `coord_trust_crossuid_harness.py`, `test_coord_trust_crossuid.py`, `docs/reports/2026-11-27-coord-trust-crossuid-p4.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p47-exception-handler.md` |
| `coord_trust_crossuid_common.py` | 587 | `coord_authority`, `coord_authority_signed`, `coord_communication`, `coord_p14b`, `coord_p14b_authority`, `coord_trust_service` | `coord_trust_crossuid_client`, `coord_trust_crossuid_harness`, `test_coord_trust_crossuid` | `coord_trust_crossuid_client.py`, `coord_trust_crossuid_harness.py`, `test_coord_trust_crossuid.py`, `docs/reports/2026-11-27-coord-trust-crossuid-p4.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md` |
| `coord_trust_crossuid_crash_service.py` | 130 | `coord_trust_service` | — | `coord_trust_crossuid_harness.py`, `test_coord_trust_crossuid.py`, `docs/reports/2026-11-27-coord-trust-crossuid-p4.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md` |
| `coord_trust_crossuid_harness.py` | 2236 | `coord_authority_signed`, `coord_p14b`, `coord_trust_crossuid_common`, `coord_trust_service` | `test_coord_trust_crossuid` | `.github/workflows/coord-python.yml`, `test_coord_trust_crossuid.py`, `docs/operations/trust-service-deployment.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p4.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p47-exception-handler.md` |
| `coord_trust_service.py` | 2192 | `coord_authority_signed`, `coord_communication`, `coord_ledger`, `coord_ledger_authority`, `coord_p14b_authority` | `coord_trust_crossuid_client`, `coord_trust_crossuid_common`, `coord_trust_crossuid_crash_service`, `coord_trust_crossuid_harness`, `coord_trust_service_cli`, `test_coord_trust_crossuid`, `test_coord_trust_service` | `.github/workflows/coord-python.yml`, `coord_trust_crossuid_client.py`, `coord_trust_crossuid_common.py`, `coord_trust_crossuid_crash_service.py`, `coord_trust_crossuid_harness.py`, `coord_trust_service_cli.py`, `test_coord_trust_crossuid.py`, `docs/operations/trust-service-deployment.md`, `docs/reports/2026-11-27-coord-trust-boundary-p3.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p4.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p41-dispatch-entrypoint.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p42-preflight.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p45-g0-evidence.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p46-signed-authority.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p47-exception-handler.md` |
| `coord_trust_service_cli.py` | 72 | `coord_trust_service` | `test_coord_trust_service` | `coord_trust_crossuid_harness.py`, `test_coord_trust_service.py`, `docs/operations/trust-service-deployment.md`, `docs/reports/2026-11-27-coord-trust-crossuid-p43-runner-fs.md` |
| `coord_watcher.py` | 211 | — | — | `.opencode/systemd/better-talker-coordenador.service`, `scripts/checkpoint_automation.sh` |
| `demo_communication.py` | 144 | `coord_communication` | — | `test_communication.py`, `docs/reports/2026-11-25-coord-04-p3a2-closure.md`, `docs/reports/2026-11-26-coord-04-p11-closure.md`, `docs/reports/2026-11-26-coord-04-p34-addendum.md`, `docs/reports/2026-11-26-coord-04-p3b4-admission-controls.md` |

**Achados de código:**

- Módulos de produção (não-teste): 37 + 45 `test_*.py` = 82; **todos os
  testes executados pelo CI** (`ci_discover.py:15`, `coord-python.yml`, piso
  564). Nenhum teste foi removido.
- Funções/constantes mortas confirmadas por grep + AST + suítes e removidas
  nesta Fase 1: `coord_dispatcher.py` `_evaluation_failures` (`:869`),
  `EVALUATION_FAILURE_THRESHOLD` (`:119`), `DEFAULT_RESULTS` (`:128`);
  `coord_mentor.py` `intent_path` (`:206`); `coord_panel.py`
  `_ops_counts_from_state` (`:1496`); `coord_trust_service.py`
  `peer_identity_from_credentials` (`:237`), `service_socket_roundtrip`
  (`:2179`), `SERVICE_SCHEMA` (`:40`); `coord_pilot.py`
  `AVAILABILITY_STATES` (`:53`). Zero referências restantes após remoção.
- `if False`: única ocorrência em `test_coord_ledger.py:601-604` removida
  (trocada pela instrução SQL sempre executada); `test_coord_ledger.py` verde.
- Referências a `4747`, `Habblaud` e `agentsUrl()`: **nenhuma** no repo ativo;
  a asserção anti-regressão `test_coord_panel.py:2614` foi preservada.
- Helpers duplicados (67 nomes de topo; `canonical_json`/`payload_sha256` em
  ≥7 módulos; `LocalHttpClient` em `coord_mentor.py`/`coord_question_bridge.py`;
  `_parse_iso`/`_run_git`/`_seat_key`/`_audit_append`/`archive_artifacts`
  entre `coord_ops.py`/`coord_panel.py`) **não foram consolidados** nesta
  entrega: não há teste de equivalência que prove contratos idênticos em todos
  os usos; permanecem como dorm intencional documentado.
- `GOVERNANCE_DOCS` divergente: `coord_checkpoint.py:41-42` (5 docs, usado por
  CI/checkpoint) é preservado sem alteração; `coord_dispatcher.py:135-140`
  (8 docs) permanece distinto por contrato.
- CLIs só-testados (`coord_evaluation_report.py`, `coord_prova_p12.py`,
  `demo_communication.py`): mantidos com seus testes; candidatos a arquivar
  somente em decisão humana futura, sem remover testes junto.
- Fallbacks legados (credential/endpoint/estado com defaults) preservados.

### 1.2 Worktrees (164 entradas registradas: repo + 163 worktrees)

Medição: **67 sujos**, **1 ausente/quebrado** (`/tmp/bt115`), **96 limpos**;
tamanho somado ≈ **47,5 GB**. O relatório anterior citava 68 sujos/45 GB;
a diferença é o estado vivo no instante da medição (agentes/serviços podem
alterar worktrees; nada foi mutado por esta auditoria).

Classificação: **136 PRESERVAR**, **27 REMOVER (candidato; exige autorização
explícita)**, **1 ARQUIVAR (release/main com 2 GB de build ignorado)**.

| Caminho | HEAD | Branch | Estado | MB | Última atividade | Valor |
|---|---|---|---|---:|---|---|
| `/home/guilherme/.codex/worktrees/p53-ab-04/better-talker` | `39d07ddeaae1` | `detached` | LIMPO | 112 | 2026-12-14 | PRESERVAR (recente) |
| `/home/guilherme/.local/state/better-talker/worktrees/worker-1` | `c47acc9841e7` | `detached` | LIMPO | 192 | 2026-12-31 | PRESERVAR |
| `/home/guilherme/.local/state/better-talker/worktrees/worker-2` | `1a5aa0561965` | `detached` | LIMPO | 185 | 2026-12-30 | PRESERVAR |
| `/home/guilherme/.local/state/better-talker/worktrees/worker-3` | `c6c22e0c919a` | `detached` | LIMPO | 185 | 2026-12-30 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/repo` | `f974c752c783` | `chore/cleanup-audit-layout-2026-12-31` | LIMPO | 2164 | 2026-12-31 | PRESERVAR (repo principal) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/bt-p9-instrumentation` | `42bd9726a228` | `test/beta-physical-p9-instrumentation` | SUJO | 466 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/bt-p91-integration` | `e53c89136dbd` | `test/beta-physical-p91-provider-instrumentation` | SUJO | 541 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/coord57-audit` | `0f534662fc59` | `detached` | SUJO | 105 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/coord64-audit` | `7d39868ab642` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/cp02-recovery/clean-02b89856` | `02b89856837d` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/cp02-recovery/g0-hotfix-68/worktree` | `6533b45734c7` | `detached` | LIMPO | 242 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/debug-first-p36-a` | `9f8de8480b2a` | `fix/p36-a-stage-landscape` | SUJO | 644 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/homolog-beta-01/exec` | `eb85b3920d07` | `detached` | LIMPO | 235 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p101-combined-dryrun` | `387b9f2aa224` | `detached` | LIMPO | 910 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p102-update-integrity` | `d8b769470e13` | `feat/beta-p102-update-integrity` | SUJO | 528 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p103-beta2-candidate` | `c02e6523ecb7` | `release/beta-83-candidate` | LIMPO | 727 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p11-final-candidate` | `c62520cd153f` | `release/beta-83-final` | LIMPO | 915 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p12-p11-source` | `c62520cd153f` | `detached` | LIMPO | 286 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p121-safe-backup` | `03befcced809` | `feat/beta-p121-safe-backup` | LIMPO | 282 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p18-beta3-combined` | `134ed8b5aeae` | `prep/beta-3-combined` | LIMPO | 735 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p21-debug-first` | `6748073cfb8f` | `prep/debug-first-integration` | LIMPO | 767 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p22-beta4` | `b797d61f7159` | `release/beta-85-candidate` | LIMPO | 731 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p26-source-fidelity` | `6c4479486781` | `fix/source-fidelity-p26` | SUJO | 773 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p29-beta5` | `5875cbc7ebba` | `release/beta-86-candidate` | LIMPO | 731 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p31-deterministic-bible` | `9f8de8480b2a` | `fix/deterministic-bible-read-p31` | SUJO | 767 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p36-a-landscape` | `a86d94d9c599` | `fix/p36-a-stage-landscape-layout` | SUJO | 897 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p36-provider-error` | `c1e2243bf872` | `fix/provider-error-message-p36` | LIMPO | 773 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p38-b-consolidated-debug` | `b7a4240adc33` | `debug/p38-b-consolidated-candidate` | LIMPO | 1316 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p39-c-speech-triage` | `74f4813f6f91` | `debug/p39-c-speech-triage` | LIMPO | 1458 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p41-b-consolidation-sim` | `3cf36d07708e` | `sim/p41-b-108-109` | SUJO | 108 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p42-b-112-on-109-sim` | `c1fa4fc6c754` | `sim/p42-b-112-on-109` | SUJO | 266 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p42-b1-112-on-109-c14-sim` | `02d4f639636e` | `sim/p42-b1-112-on-109-c14` | SUJO | 290 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p43-b-integrated-candidate` | `9d4da76a43f0` | `sim/p43-b-integrated-candidate` | SUJO | 291 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p43-b1-final-integrated-candidate` | `23cb3fbfc15e` | `sim/p43-b1-final-integrated-candidate` | SUJO | 778 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p44-c-voice-stabilization` | `d6adb60f5909` | `fix/p44-c-voice-stabilization` | LIMPO | 293 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p45-b-targeted-recovery` | `3186008b43d9` | `sim/p45-b-targeted-recovery` | SUJO | 786 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p46-b-fast-ptt-recovery` | `4766fb66da43` | `sim/p46-b-fast-ptt-recovery` | SUJO | 760 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p46-b3-engine-policy` | `f7d658c686bb` | `sim/p46-b3-engine-policy` | SUJO | 1021 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p46-c-ptt-hold` | `3186008b43d9` | `fix/p46-c-ptt-hold` | SUJO | 292 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p47-recert-be6ddace419a846e82f4e81de039b5847db169e2` | `be6ddace419a` | `detached` | SUJO | 136 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/p47-recert-e7e0a350e53aa0250c1368f60cb9efda215b066c` | `e7e0a350e53a` | `detached` | SUJO | 136 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr112-review` | `3e9e058b0b85` | `detached` | LIMPO | 255 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr114-review` | `b5c8b3feda7a` | `detached` | LIMPO | 274 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr115-review` | `65742477f441` | `detached` | LIMPO | 276 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr62-audit` | `639a5d04a5f6` | `detached` | LIMPO | 114 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr75-j05` | `129d30d4bb7d` | `detached` | SUJO | 1333 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr76-audit` | `f05acdb06d04` | `detached` | LIMPO | 252 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr76-p4-physical` | `e0b8e40b0f32` | `detached` | SUJO | 1038 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr84-audit` | `2b476eeb7967` | `detached` | SUJO | 285 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr86-audit` | `a8b1cfd0219f` | `detached` | SUJO | 292 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr86-p6-audit` | `f05ce35c399d` | `detached` | SUJO | 293 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr86-p7-audit` | `c693c28e2cdc` | `detached` | SUJO | 288 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/pr86-p8-audit` | `901d74fbf1f9` | `detached` | SUJO | 293 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/qa-b2/training-ux-p1` | `5ebb8f971cfe` | `feat/training-ux-p1-actionable-feedback` | LIMPO | 290 | 2026-12-30 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/btwork/voice-p2-conversational` | `3e9e058b0b85` | `voice/p2-conversational-turn` | LIMPO | 270 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-apk-33975f78` | `33975f78d52e` | `detached` | SUJO | 241 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-a11y` | `6075b917680a` | `feat/beta-a11y-min` | LIMPO | 279 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-integration` | `a8b1cfd0219f` | `feat/beta-integration-p4` | LIMPO | 297 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-pedagogy` | `fe0ca1b37089` | `feat/beta-pedagogy-p1` | SUJO | 309 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-pedagogy-p3` | `fe0ca1b37089` | `fix/beta-pedagogy-p3` | LIMPO | 284 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-testability` | `6dc454ddb14e` | `feat/beta-testability-provider-injection` | LIMPO | 754 | 2026-12-30 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-trust` | `2b476eeb7967` | `fix/beta-trust-source-fidelity` | LIMPO | 319 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-trust-p3` | `ddc80e3e0a8d` | `fix/beta-trust-p3-closure` | LIMPO | 290 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-trust-p4` | `f05ce35c399d` | `detached` | LIMPO | 292 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-trust-p5` | `901d74fbf1f9` | `fix/beta-trust-p8-display` | LIMPO | 295 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-chat-diagnostics` | `37799a478f6b` | `exp/chat-diagnostics` | LIMPO | 98 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-chat-export` | `6acec4c38dba` | `feat/chat-export` | LIMPO | 98 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-ci` | `da916cde0691` | `ci/coord-python-host-only` | SUJO | 106 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-context-pagination` | `8f14a13ae51b` | `feat/coord-context-pagination` | LIMPO | 105 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-r07` | `13ee6ae8de48` | `docs/active-tasks-r07` | LIMPO | 105 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-supervisor-governance` | `224964b01ad5` | `docs/coord-supervisor-governance` | LIMPO | 104 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-supervisor-p112` | `c9253a90da62` | `docs/coord-supervisor-p112` | SUJO | 104 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-supervisor-p113` | `faf7f22a017a` | `detached` | SUJO | 107 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-supervisor-p114` | `faf7f22a017a` | `detached` | SUJO | 110 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-supervisor-shadow` | `c9253a90da62` | `feat/coord-supervisor-shadow` | SUJO | 105 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-transport` | `f3a52966835b` | `feat/coord-transport-bridge` | SUJO | 108 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord05-bootstrap` | `484e18f46058` | `fix/coord05-bootstrap-atomic` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord05-f1f2` | `3028d5d937d4` | `fix/coord05-ledger-f1f2` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord05-policy` | `162a5d4a7dbf` | `feat/coord05-model-policy` | SUJO | 105 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord05d` | `f6205e02fc55` | `feat/coord05-worktree-lifecycle` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-debug-p21` | `ecfbda0548df` | `fix/debug-first-p21` | LIMPO | 772 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-fix-chat-scroll` | `5636df737d1e` | `fix/chat-scroll-first-load` | LIMPO | 118 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-handoff` | `db58380af3b3` | `docs/coord-handoff-readiness` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-integration` | `d298d9f7fc42` | `feat/mentor-continuity-integration-p9` | LIMPO | 173 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-m2` | `670869acb2df` | `spec/m2-chat-motion` | LIMPO | 94 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-m2-proto` | `4320a45cdf55` | `proto/m2a-motion` | LIMPO | 107 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-p44a` | `abfb3f0d0085` | `fix/voice-p44a-real-routing` | LIMPO | 291 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-palco-tribuna` | `b61889dad2b0` | `fix/palco-tribuna` | LIMPO | 114 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-b2` | `2cdf12ab451a` | `detached` | LIMPO | 123 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-64-p10` | `7e6f329294f1` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-64-p11` | `dfa57fa0b4ec` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-64-p13` | `ed587e330551` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-64-p13-failfirst` | `ed587e330551` | `detached` | SUJO | 105 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-70-p1` | `523485dd6766` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-70-p2` | `e321a07bed43` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-71-d6f` | `d6f39415d5ee` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-71-p2` | `cedad1018ceb` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-72-p1` | `5d7791388842` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-coord-73-p2` | `f6205e02fc55` | `detached` | SUJO | 105 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-ops` | `898579e3941b` | `pr45-final` | LIMPO | 104 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-p14` | `943458986b65` | `fix/card-eligibility-ai09-p16` | LIMPO | 552 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-p47` | `e74ff6244b6d` | `qa/p47-recert` | LIMPO | 139 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr10` | `acaee7143368` | `detached` | SUJO | 103 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr39-p7` | `1c40e1dcc21f` | `detached` | SUJO | 104 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr42` | `ae0882c491db` | `detached` | SUJO | 137 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr42-final` | `e3389251a9e1` | `detached` | SUJO | 135 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr42-p3` | `74601c8e9d85` | `detached` | SUJO | 136 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr43` | `78bdbedbb0e6` | `detached` | SUJO | 185 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr43-p4` | `85e189a24ecc` | `detached` | SUJO | 158 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr43-recert` | `35823b68874e` | `detached` | SUJO | 137 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr44` | `31d8cd7760b7` | `detached` | SUJO | 140 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr44-d269` | `d2698ee0d92b` | `detached` | SUJO | 137 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr44-p4` | `70c69badba02` | `detached` | SUJO | 135 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr44-p5` | `d984fb75cdae` | `detached` | SUJO | 139 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr44-p6` | `1e191e906878` | `detached` | SUJO | 144 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr44-sprint` | `f3c987a399cb` | `detached` | SUJO | 137 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr48` | `d0ad009e50a9` | `detached` | SUJO | 136 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr48-final` | `a2eb8d696fe5` | `detached` | SUJO | 137 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr53` | `3164206919e0` | `detached` | SUJO | 144 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64` | `4ed209f97584` | `pr64-final` | SUJO | 106 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64-p2` | `07abca5320e3` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64-p3` | `af081fb5d489` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64-p5` | `c7d873ea565a` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64-p6` | `657c2a7cb345` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64-p7` | `606828af0887` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64-p8` | `65633bd1eb69` | `detached` | LIMPO | 105 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr64-parent` | `0a21cf5eee76` | `detached` | SUJO | 106 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr82` | `7c1c4b1a147d` | `pr82` | SUJO | 106 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-pr83` | `fa89ebb23cf1` | `pr83-final` | SUJO | 107 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-release-instr` | `2cbc8d7625e7` | `fix/beta-trust-cancelled-eligibility` | LIMPO | 985 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-release-main` | `f1bc4498d1bf` | `main` | LIMPO | 2017 | 2026-12-10 | ARQUIVAR (release/main com build ignorado de 2GB; decisão humana) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-release-prep` | `15237ba1fc73` | `release/v2.9.0-prep` | LIMPO | 107 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-trust-2b3b-b1b` | `85e189a24ecc` | `feat/trust-2b3b-b1b-transactional-guard` | SUJO | 397 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-trust-b1a-b1b-sim` | `ae3e1b12b0d2` | `sim/trust-b1a-b1b-integration` | SUJO | 187 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-trust-p4` | `690fee56f444` | `feat/coord-trust-crossuid-cert` | LIMPO | 107 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-trust-service` | `fa89ebb23cf1` | `feat/coord-trust-boundary-service` | LIMPO | 107 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-ux1b1` | `d30aa985fda8` | `feat/ux-ref-1b1-publication-domain` | SUJO | 106 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-ux1b1-fix` | `14457a51d0f8` | `feat/ux-ref-1b1-publication-domain-b` | LIMPO | 138 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-ux1b3-b0` | `a6d7806a2fde` | `feat/ux-ref-1b3-publication-links-b0` | SUJO | 140 | 2026-12-10 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-ux23` | `adf7187eb17e` | `feat/ux-ref-1a2-bible-links` | LIMPO | 153 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v243-merge` | `c3c7c1291e83` | `detached` | SUJO | 94 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v4-release` | `4ddccfa807bb` | `release/v4.0` | LIMPO | 112 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v41` | `47706d3b48b5` | `feat/v4.1-assistant-global` | LIMPO | 116 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v42` | `8bcbd4b6d1a2` | `feat/v4.2-tribuna-images` | LIMPO | 118 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v50` | `342c004c1c2f` | `feat/v5.0-onboarding` | LIMPO | 114 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v501` | `54e732e25f37` | `fix/v5.0.1-upgrade-notice` | LIMPO | 109 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v51` | `8012d550f61e` | `feat/v5.1-tribuna-cues` | LIMPO | 136 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v52` | `a156793f043c` | `fix/v5.2.1-chapter-reader` | LIMPO | 139 | 2026-12-10 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v54` | `6450c87d68af` | `fix/v6.1-audit-failures` | LIMPO | 747 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-voice-first-p1` | `ec601f47208b` | `feat/voice-first-p1-global-commands` | LIMPO | 291 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-voice-first-p3` | `ac5f9d26f69d` | `feat/voice-first-p3-prep` | LIMPO | 287 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/sim-pre-adapt` | `404f8302c015` | `detached` | LIMPO | 104 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p51n63-wt` | `959ab2be435d` | `p51n63-candidate` | SUJO | 109 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p51n7-wt` | `a15bfbcbef39` | `p52-r1-s8` | SUJO | 110 | 2026-12-10 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p53-agent-b.8O1VC17G` | `e69e373e2da5` | `detached` | LIMPO | 111 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p53-c41c-wt` | `39d07ddeaae1` | `p53-c41c` | SUJO | 112 | 2026-12-14 | PRESERVAR |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p53-hotfix-01-wt` | `3fbc13e15581` | `p53-hotfix-01` | LIMPO | 111 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p53-review.ZwxLhYou` | `88f97d6afacb` | `detached` | LIMPO | 111 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p53-rotation.fsEAyMtS` | `8c3e57090e38` | `p53-c2-operational-fix` | LIMPO | 111 | 2026-12-10 | PRESERVAR (recente) |
| `/home/guilherme/Documentos/better-talker/worktrees/home/p54-graph-01-wt` | `a42747c18eb0` | `detached` | SUJO | 103 | 2026-12-12 | PRESERVAR (trabalho local não commitado) |
| `/home/guilherme/Documentos/better-talker/worktrees/produto-107` | `8e06c45070b9` | `feat/produto-107-rotulos-landscape` | LIMPO | 107 | 2026-12-26 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/produto-114` | `811f454e1865` | `feat/produto-114-comandos-voz` | LIMPO | 107 | 2026-12-26 | REMOVER (limpo e já em origin/main, após autorização) |
| `/home/guilherme/Documentos/better-talker/worktrees/produto-97` | `5b7e354ffc24` | `feat/produto-97-biblioteca-conversa` | LIMPO | 107 | 2026-12-26 | REMOVER (limpo e já em origin/main, após autorização) |
| `/tmp/bt115` | `5ebb8f971cfe` | `detached` | MISSING | 0 | - | REMOVER (registro quebrado; git worktree prune) |

### 1.3 Documentação (242 arquivos `.md` em `docs/`)

| Classe | Documentos | Observação / dependência de código |
|---|---|---|
| Referência viva de produto | `ROADMAP.md` §1, `FREEZE.md`, `VISION.md` | §1 é referência vigente; cabeçalho de `ROADMAP.md` reforçado. `VISION.md` mantém nota histórica, mas permanece referência de produto. `FREEZE.md` exige processo antes de remover itens congelados. |
| Governança/operação viva (18 consumidos) | `COORDINATOR.md`, `DECISIONS.md`, `TEAM_COORDINATION.md`, `ACTIVE_TASKS.md`, `DELIVERY_POLICY.md`, `AGENT_KERNEL.md`, `AGENT_HANDOFF.md`, `FREEZE.md`, `BACKLOG.md` (operations), `CYCLE_LESSONS_BL098.md`, `AUTO_SERVICE.md`, `PHASE4_PR_PUBLISHER.md`, `PHASE5_PANEL.md`, `DISPATCHER.md`, `SHADOW_SERVICE.md`, `qa-safe-instrument.md`, `ROADMAP.md`, `ROADMAP_STATUS.md`, `docs/releases/v*.md` | `BACKLOG.md` lido por `coord_coordinator.py`, `coord_watcher.py`, `test_coord_seat_worktrees.py`, `coord_panel.py`; demais lidos por `coord_dispatcher.py`/`test_supervisor.py`/`coord_checkpoint.py`/CI; `docs/releases/v*.md` usado por `android-release.yml:125`. **NÃO mover/apagar.** |
| Operação viva adicional (operations/) | `PHASE5_DESIGN.md`, `SERVICES.md`, `trust-service-deployment.md`, `P1_METRICS.md`, `LAYOUT.md` (novo) | Referenciados por units, `coord_panel.py`, `coord_ops.py`, `coord_trust_crossuid_harness.py` e docs. |
| Snapshot congelado | `ACTIVE_TASKS.md` | Dependência de `coord_checkpoint.py`, `coord_dispatcher.py`, `test_supervisor.py`; **não apagar nem atualizar**. |
| Histórico/arquival (0 refs de código; decisão humana) | `docs/audits/` (15), `docs/experiments/` (4), `docs/fixes/` (6), `docs/specs/` (4), `docs/tickets/` (1), `docs/reports/` (87, incluindo este relatório), `docs/releases/` (35, preservar os consumidos), `docs/releases/` históricos, ~50 snapshots datados na raiz de docs (`F19_*`, `F20_*`, `fase*`) | Registro datado de ciclos/evidências; não é fila nem autorização. Specs web v1 são obsoletas para o produto Android conforme `ACTIVE_TASKS.md`. Há 1 link quebrado em `docs/f20-f1-chat-visual-polish-2026-10-05.md`; corrigir só em decisão documental. |

### 1.4 O QUE SERVE / NÃO FAZ MAIS SENTIDO / CANDIDATOS SEGUROS / DECISÕES HUMANAS

- **O QUE SERVE:** 37 módulos não-teste e 45 testes; units ativas
  (`bt-painel`, `better-talker-coordenador`, `better-talker-dispatcher-auto`,
  `better-talker-opencode`, `better-talker-pr-publisher`) e a sombra
  disabled/inativa (módulo importado por coordenador/auto/publicador/testes —
  **não remover**); docs vivos acima; worktrees preservadas (incluindo
  `home/p53-c41c-wt`, `documentos/better-talker-beta-testability` e branches
  `reconcile/*`); estado operacional (`state.json`, `results/`,
  `approvals.jsonl`, `queue/`, `proposals/`, `escalations/`, `*-arquivo/`,
  `question-waits.json`, `mentor/`, `build-locks/`); `backups/btwork/`
  enquanto decisão humana não ocorrer.
- **O QUE NÃO FAZ MAIS SENTIDO:** unit órfã
  `better-talker-painel.service`; cópia antiga
  `~/.local/share/better-talker/coord_panel.py` (fora de uso, fora do
  checkpoint); diretório alternativo `proposals-archive/`; logs de crash/replay
  na raiz; registro quebrado `/tmp/bt115`; linha "AUTO-12 em-ciclo" no
  backlog. Shadow service é inativo/disabled **intencional** (dorm, não
  remover sem decisão).
- **CANDIDATOS SEGUROS (reversíveis, já autorizados e executados na Fase 1):**
  remoção da unit órfã; exclusão da cópia antiga da lista do checkpoint;
  consolidação de 2 JSON para `proposals-arquivo/`; remoção dos logs ignorados
  e `__pycache__`; `git worktree prune` da entrada quebrada; correção do
  espelho da unit; remoção das funções/constantes mortas e do `if False`;
  atualização dos headers obsoletos. `scripts/organizacao/` permanece como
  histórico one-off.
- **DECISÕES HUMANAS:** 27 worktrees limpos remanescentes (seção 3);
  `backups/btwork` (1,4 GB); política de checkpoints; remoção da cópia em
  `~/.local/share`; migração de estado (Apêndice A).

## 2. Fase 1 — Limpeza segura e reversível (PR próprio, sem merge)

| Ação | Evidência |
|---|---|
| `git rm .opencode/systemd/better-talker-painel.service` | unit órfã apontava para cópia antiga; nenhum serviço instalado a usava. |
| `.opencode/systemd/bt-painel.service` sincronizado com a unit instalada | `diff` zerado; aponta para `repo/.opencode/scripts/coord_panel.py` e usa credencial `opencode-password`. |
| `scripts/checkpoint_automation.sh` atualizado | `--project <id>` via registry; grava em `<state_dir>/checkpoints/`; inclui todos os `.py` ativos e testes, `ci_netguard`, units do espelho (sem a órfã), docs ativos (18 + operations + releases), `coord_ops.py`, `coord_mentor.py`, `PHASE5_DESIGN.md`, `better-talker-opencode.service`; sem `~/.local/share/.../coord_panel.py`; validado por `bash -n` e execução em estado isolado (146 entradas, rc=0) + checkpoint real. |
| Consolidação `proposals-archive/` → `proposals-arquivo/` | 2 arquivos movidos sem colisão; SHA-256 idêntico (`f416aced…`); total 204; diretório vazio removido com `rmdir`. |
| Logs ignorados da raiz | 84 `hs_err_pid*.log` + 44 `replay_pid*.log` (~50 MB) removidos; `out` inexistente; nenhum `__pycache__` encontrado em `.opencode/scripts`/`ci_netguard`. |
| `git worktree prune` | removeu `/tmp/bt115` (ausente); 163 worktrees restantes registradas. |
| `docs/operations/BACKLOG.md` | linha da fila e seção AUTO-12 atualizadas para concluído/desligado (PR #200 mergeado `11:42:12Z`); total de concluídos corrigido para AUTO-2…5 e AUTO-7…12. |
| `docs/ROADMAP.md` | cabeçalho reforça §1 como referência viva de produto. |
| `docs/ACTIVE_TASKS.md` | congelado, não alterado. |
| Código morto | removidos `_evaluation_failures`, `EVALUATION_FAILURE_THRESHOLD`, `DEFAULT_RESULTS`, `intent_path`, `_ops_counts_from_state`, `peer_identity_from_credentials`, `service_socket_roundtrip`, `SERVICE_SCHEMA`, `AVAILABILITY_STATES` e `if False` de `test_coord_ledger.py`; suítes afetadas verdes; duplicações não consolidadas por ausência de teste de equivalência. |
| Headers/docs obsoletos | atualizados `.opencode/systemd/better-talker-dispatcher-auto.service`, `better-talker-pr-publisher.service`, `coord_dispatcher_auto.py`, `AUTO_SERVICE.md`, `PHASE4_PR_PUBLISHER.md`, `PHASE5_PANEL.md` (`/tmp/coord_panel.py` → repo), `SERVICES.md` (5 ativas + sombra), `SHADOW_SERVICE.md` (disabled/inativa), `.opencode/README.md`, `ROADMAP_STATUS.md`. |
| `docs/operations/LAYOUT.md` | layout multi-projeto completo (registry, platform, projects/<id>, worktrees/seat-leases, checkpoints por projeto) + regra de escrita. |

## 3. Fase 2 — Decisão humana (somente relatório, nada removido)

### 3.1 Worktrees candidatos a remoção (limpos e já contidos em `origin/main`)

Todos exigem **autorização explícita**; remoção somente com
`git worktree remove <path>` (nunca `rm -rf`). Antes de remover, conferir se
há artefatos ignorados relevantes em cada path.

| Caminho | MB | Branch |
|---|---:|---|
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-a11y` | 279 | `feat/beta-a11y-min` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-integration` | 297 | `feat/beta-integration-p4` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-pedagogy-p3` | 284 | `fix/beta-pedagogy-p3` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-trust` | 319 | `fix/beta-trust-source-fidelity` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-trust-p3` | 290 | `fix/beta-trust-p3-closure` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-beta-trust-p5` | 295 | `fix/beta-trust-p8-display` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-context-pagination` | 105 | `feat/coord-context-pagination` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-r07` | 105 | `docs/active-tasks-r07` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-coord-supervisor-governance` | 104 | `docs/coord-supervisor-governance` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-fix-chat-scroll` | 118 | `fix/chat-scroll-first-load` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-palco-tribuna` | 114 | `fix/palco-tribuna` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-qa-ops` | 104 | `pr45-final` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-trust-p4` | 107 | `feat/coord-trust-crossuid-cert` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-trust-service` | 107 | `feat/coord-trust-boundary-service` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-ux1b1-fix` | 138 | `feat/ux-ref-1b1-publication-domain-b` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-ux23` | 153 | `feat/ux-ref-1a2-bible-links` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v4-release` | 112 | `release/v4.0` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v41` | 116 | `feat/v4.1-assistant-global` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v42` | 118 | `feat/v4.2-tribuna-images` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v50` | 114 | `feat/v5.0-onboarding` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v501` | 109 | `fix/v5.0.1-upgrade-notice` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v51` | 136 | `feat/v5.1-tribuna-cues` |
| `/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-v52` | 139 | `fix/v5.2.1-chapter-reader` |
| `/home/guilherme/Documentos/better-talker/worktrees/produto-107` | 107 | `feat/produto-107-rotulos-landscape` |
| `/home/guilherme/Documentos/better-talker/worktrees/produto-114` | 107 | `feat/produto-114-comandos-voz` |
| `/home/guilherme/Documentos/better-talker/worktrees/produto-97` | 107 | `feat/produto-97-biblioteca-conversa` |
| `/tmp/bt115` | 0 | `detached` |

O worktree `better-talker-release-main` (2 GB, branch `main`, build ignorado)
ficou como **ARQUIVAR/decisão humana**, não como remoção simples.

### 3.2 `backups/btwork/` (1,4 GB) — opções PRESERVAR / ARQUIVAR / REMOVER

| Item | Tamanho | Conteúdo | Opção sugerida |
|---|---:|---|---|
| `backup_1018_1624` | 77 MB | `better-talker.db`, `better-talker.db-shm`, `better-talker.db-wal` | PRESERVAR (validar) |
| `backup_1792192776` | 111 MB | `better-talker.db`, `settings.preferences_pb` | PRESERVAR (validar) |
| `backup_a34_23fixb_1792252718` | 0 MB | `better-talker.db`, `better-talker.db-shm`, `better-talker.db-wal` | PRESERVAR (validar) |
| `backup_a34_23fixb_1792252756` | 76 MB | `better-talker.db` | PRESERVAR (validar) |
| `backup_a34_25fixc_1792248026` | 76 MB | `better-talker.db`, `settings.preferences_pb` | PRESERVAR (validar) |
| `backup_fixa_1792232166` | 111 MB | `better-talker.db`, `settings.preferences_pb` | PRESERVAR (validar) |
| `backup_g1_1792256045` | 77 MB | `better-talker.db`, `better-talker.db-wal` | PRESERVAR (validar) |
| `backup_makeover_1792261303` | 77 MB | `better-talker.db` | PRESERVAR (validar) |
| `backup_md_1792264744` | 77 MB | `better-talker.db` | PRESERVAR (validar) |
| `backup_pages_1792258544` | 77 MB | `better-talker.db`, `better-talker.db-wal` | PRESERVAR (validar) |
| `backup_piper_1792263099` | 77 MB | `better-talker.db` | PRESERVAR (validar) |
| `backup_play_1792233827` | 111 MB | `better-talker.db`, `settings.preferences_pb` | PRESERVAR (validar) |
| `backup_ptbr_1792227063` | 111 MB | `better-talker.db`, `settings.preferences_pb` | PRESERVAR (validar) |
| `backup_rc12_1792268767` | 77 MB | `better-talker.db`, `datastore.tar` | PRESERVAR (validar) |
| `backup_rc1_1792257439` | 77 MB | `better-talker.db` | PRESERVAR (validar) |
| `backup_uxs_1792259453` | 77 MB | `better-talker.db` | PRESERVAR (validar) |
| `backups` | 131 MB | `a34-2026-10-31-1449.zip`, `a34-live-2026-10-30.db`, `a34-restore-audit.txt` | PRESERVAR (validar) |

Sugestão: **PRESERVAR** os backups de banco recentes até validação humana;
**ARQUIVAR** (mover para storage frio) os antigos/duplicados; **REMOVER**
somente após autorização explícita. Nada foi movido ou apagado.

### 3.3 Política de retenção de checkpoints

- Existem 33 `backups/automation-checkpoint-*.tar.gz` (~9 MB) gerados antes
  da correção do script.
- Sugestão: manter todos os checkpoints de automação existentes (baixo custo,
  rollback histórico); novos checkpoints passam a ir para
  `<state_dir>/checkpoints/` via `scripts/checkpoint_automation.sh --project
  better-talker`; consolidar mensalmente somente com autorização humana,
  sem apagar o último checkpoint de cada mês.

## 4. Fase 3 — Layout multi-projeto anti-bagunça

**Regra vigente:** `docs/operations/LAYOUT.md`, no modelo **multi-projeto**:
registry `~/.config/better-talker/panel-projects.json` como fonte única;
credencial compartilhada `opencode-password.cred`; plataforma em
`~/.local/state/better-talker/platform/` (`endpoint.json`,
`automation-checkpoints/`, `audits.jsonl`); um diretório por projeto em
`~/.local/state/better-talker/projects/<id>/` (`dispatcher/`, `queue*/`,
`proposals*/`, `escalations*/`, `results/`, `approvals.jsonl`,
`question-waits.json`, `endpoint.json`, `worktrees/{seat-leases.json,worker-1..N/}`,
`mentor/`, `build-locks/`, `checkpoints/`); código/units no `repo_path`.
**Nenhuma migração de estado foi feita** (`state.json`, `panel-projects.json`,
diretórios atuais intactos).

### Auditoria de caminhos (mkdir/mktemp/TemporaryDirectory/absolutos)

- **Corrigido:** `checkpoint_automation.sh` (antes escrevia em
  `repo/../backups/` e incluía `~/.local/share/better-talker/coord_panel.py`;
  agora resolve `repo_path`/`state_dir` pelo registry e grava em
  `<state_dir>/checkpoints/`).
- **Corrigido:** espelho `.opencode/systemd/bt-painel.service` (apontava para
  cópia obsoleta; agora igual à unit instalada que aponta para o repo).
- **Removido:** unit órfã `better-talker-painel.service`.
- **Conformes:** `coord_panel.py` (lê o registry em
  `~/.config/better-talker/panel-projects.json` e `/api/building` já mostra uma
  sala por projeto), `coord_ops.py`, `coord_mentor.py`,
  `coord_dispatcher*.py`, `coord_question_bridge.py`, `coord_build_gate.py`,
  `coord_seat_worktrees.py` (deriva assentos de `state_root(state_path)`) usam
  `BETTER_TALKER_STATE_DIR`/`state_dir` do projeto e testes isolam
  `HOME`/`TMPDIR` via `ci_netguard`.
- **Conformes no estado atual, revisar na migração:** `coord_watcher.py`,
  `coord_checkpoint.py`, `coord_pilot.py`, `coord_dispatcher_shadow.py`,
  `coord_dispatcher.py`, `coord_coordinator.py` têm defaults em
  `~/.local/state/better-talker/...` (dentro do `state_dir` legado do projeto
  `better-talker`; ver Apêndice A).
- **Efêmeros:** `coord_trust_crossuid_harness.py`,
  `coord_trust_crossuid_common.py`, `coord_trust_cross_uid_probe.py` usam
  `/tmp`/`TMPDIR` apenas para staging descartável de teste/probe;
  `coord_pilot_cli.py` define `PROBE_TEMP_RESOURCE` como constante de plano,
  sem criar o caminho.
- **Fora da automação:** `scripts/safe-instrument.sh` e `scripts/stt-wer.sh`
  gravam `qa-results/` no repo e no device ADB; são ferramentas manuais
  host-only, não executadas nesta entrega. `scripts/organizacao/` contém
  one-offs históricos de 10/12/2026; mantidos como histórico.
- **Higiene única:** `coord_ops.py status/archive` é a ferramenta canônica de
  fila/propostas/escalações para `*-arquivo/`; a consolidação pontual de
  `proposals-archive/` foi movimento idêntico e não criou segundo
  arquivador.

## 5. Verificação

- `python3 -m py_compile .opencode/scripts/*.py`: OK; `bash -n
  scripts/checkpoint_automation.sh`: OK; `git diff --check`: limpo.
- 45 arquivos `test_*.py` executados individualmente com `HOME`/`TMPDIR`/
  `XDG_STATE_HOME` isolados e `PYTHONPATH=.opencode/scripts/ci_netguard`:
  28 arquivos passam integralmente (incluindo `test_coord_dispatcher.py`
  118/118, `test_coord_dispatcher_auto.py` 34/34, `test_coord_mentor.py`
  12/12, `test_coord_panel.py` 105/105, `test_coord_ops.py` 12/12,
  `test_coord_trust_service.py` 41/41, `test_coord_checkpoint_kernel.py`
  5/5, `test_supervisor.py` 167/167); 17 arquivos falham localmente apenas
  pela checagem de caminho canônico fixo `/home/guilherme/Documentos/better-talker`
  (no workspace local essa raiz contém `repo/`, enquanto o CI cria symlink
  `/home/guilherme/Documentos/better-talker -> workspace`).
- `ci_discover.py` (piso 564): em namespace isolado com bind do repo no
  caminho canônico + `HOME`/`TMPDIR` isolados, **976 testes**, 969 aprovados;
  os 7 erros restantes são do harness cross-UID de `test_coord_trust_crossuid`
  que não consegue `chown` para UIDs 65533/65534 dentro do user namespace
  local (limitação do ambiente, não do código); esse arquivo executado
  diretamente fora do namespace passa **17/17**.
- `coord_trust_cross_uid_probe.py`: RC=0 (bloqueio de rede/esperado);
  `test_coord_trust_service.py`: 41/41; `test_supervisor.py`: 167/167.
- Checkpoint: execução em registry/estado temporários `RC=0` (146 entradas,
  sem `local/share`, inclui `coord_ops.py`, `coord_mentor.py`,
  `PHASE5_DESIGN.md`, `better-talker-opencode.service`, `LAYOUT.md`); depois
  checkpoint real ao final via script.
- `node --check` em `firestore-tests/test/rules.test.js`,
  `storage-tests/test/rules.test.js` e `public/sw.js`: OK.
- `sha256sum -c` nos manifestos preservados (R15, R4, P53-ACCEL-C e
  backups de estado não tocados): OK.
- Limitações: não houve `sudo`, instalação, serviços novos, merge, push na
  main ou migração de estado; CI do PR executará `coord-python` com
  `unshare`/`setpriv` no runner descartável. `rm -rf` não foi usado em
  worktree; `/tmp/opencode/cleanup-wt` é worktree temporária de trabalho e
  será removida via `git worktree remove` ao final.

## Apêndice A — Checklist de migração futura do better-talker (raiz → `projects/better-talker/`)

Executar **somente** em janela própria com autorização humana; manter
`panel-projects.json` como fonte única e não migrar estado nesta entrega.

1. **Congelar e medir** o estado atual (`state.json`, `approvals.jsonl`,
   `results/`, `mentor/`, `queue/`, `proposals/`, `escalations/`,
   `*-arquivo/`, `worktrees/`, `build-locks/`, `coord-pilot/`, `coord-p12/`,
   `checkpoints/`) e gerar manifesto SHA-256 antes/depois.
2. **Criar** `~/.local/state/better-talker/platform/{endpoint.json,automation-checkpoints/,audits.jsonl}`
   e `~/.local/state/better-talker/projects/better-talker/`; decidir o que
   pertence à plataforma (painel/endpoint/auditoria compartilhada) vs. ao
   projeto (`dispatcher/`, `queue*/`, `proposals*/`, `escalations*/`,
   `results/`, `approvals.jsonl`, `question-waits.json`, `endpoint.json`,
   `worktrees/{seat-leases.json,worker-1..N/}`, `mentor/`, `build-locks/`,
   `checkpoints/`).
3. **Atualizar o registry** `~/.config/better-talker/panel-projects.json`:
   `state_dir: ~/.local/state/better-talker/projects/better-talker` (uma
   única mudança atômica, após backup do registry).
4. **Atualizar units** em `~/.config/systemd/user/` e espelhos em
   `.opencode/systemd/`: definir `Environment=BETTER_TALKER_STATE_DIR=...`
   (ou resolução pelo registry) para `bt-painel`, `better-talker-coordenador`,
   `better-talker-dispatcher-auto`, `better-talker-pr-publisher`,
   `better-talker-opencode` (se aplicável) e revisar a unit sombra; recarregar
   `systemctl --user daemon-reload` só na janela autorizada.
5. **Migrar dados** com parada controlada dos serviços e movimento
   reversível (rename/cópia + hash): `dispatcher/auto.json`,
   `dispatcher/coordinator.json`, `dispatcher/state.json`,
   `dispatcher/pr-state.json`, `*.lock`, `endpoint.json` (projeto vs
   plataforma), `approvals.jsonl`, `question-waits.json`, `mentor/`,
   `worktrees/worker-1..3` e `worktrees/seat-leases.json` (atualizar
   `git worktree repair`/registro após mover), leases/locks, `queue*/`,
   `proposals*/`, `escalations*/`, `results/`, `build-locks/`, `coord-pilot/`,
   `coord-p12/`, `checkpoints/`; preservar `opencode-password.cred` em
   `~/.config/better-talker/` e verificar que não há cópia em
   `~/.local/share/better-talker/`.
6. **Revisar defaults legados** em `coord_watcher.py`, `coord_checkpoint.py`,
   `coord_pilot.py`, `coord_dispatcher*.py`, `coord_coordinator.py` para
   resolverem o registry/`BETTER_TALKER_STATE_DIR` sem caminho fixo.
7. **Validar** reconciliação: contagens antes/depois, `sha256sum` dos dados
   migrados, `coord_ops status`, painel `--once`, dispatcher em shadow/dry-run,
   nenhum serviço iniciado antes da autorização; registrar hashes no relatório
   da janela.
8. **Rollback** documentado: apontar `state_dir` de volta ao caminho legado e
   restaurar backup do registry, sem apagar a cópia nova até validação humana.
