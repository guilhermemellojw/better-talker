# COORD-TRANSPORT/P10.5 — enforcement

**Baseline:** PR #104 `bb38707b…`. Transporte real desativado; sem POST, merge, deploy, Android ou LLM pago.

| Bloqueador | Correção | Evidência |
|---|---|---|
| F1 assinatura aceita | `AuthenticatedReport.validate()` verifica assinatura OpenSSH real sobre material canônico que vincula `receipt_sha256`, `lease_id`, missão/operação/agente/sessão; aprovador ativo na allowlist | `test_forged_report_signature_is_rejected` |
| F2 receipt arbitrário | `confirm_delivery()` compara `message_id`, `operation_id`, `target_key` e `payload_sha256` com o receipt persistido | `test_wrong_independent_receipt_is_rejected` |
| F3 restart/reenvio | marca `TRANSPORT_ATTEMPT` gravada em `mission_evidence` antes do POST; checagem durável no `transmit()`; `restore()` reidrata só para observação | `test_restart_has_durable_no_resend_and_can_observe` (sem `_transmitted` manual) |
| F4 terminal não autenticado | `observe()` retorna sem transitar quando não há relatório autenticado; assinatura verificada antes de `COMPLETED` | `test_success_requires_authenticated_report` |

Próxima missão permanece sem registro no ledger e sem despacho (`test_next_mission_stays_proposed_without_dispatch`). 7 testes focais; CI baseline 571→572 / 738→739.
