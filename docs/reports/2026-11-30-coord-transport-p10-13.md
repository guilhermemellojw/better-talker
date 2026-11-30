# COORD-TRANSPORT/P10.13 — conexão produtiva do supervisor

Baseline `faf7f22a…` (P10.11); parecer B/P10.12 `7283808313`; GAP-S113-01 (S, P11.3).
Candidato **`7d75eee9d30e7c0881fb18a198701fe4f1023be5`**. PR #104 Draft. Transporte real desativado; sem POST real, credencial, merge, deploy, Android, LLM pago. Não amplia permissão do supervisor; não ativa ASSISTED/DELEGATED. Sem arquitetura paralela. F1–F5 já certificados não repetidos.

## F3 — Integração produtiva (não só helper)

- Ponto de entrada executável existente identificado: `coord_pilot_cli.py` `main()` / `run()`. B/CLI check; nenhum `coord_supervisor.py`; supervisor SHADOW só `coord_checkpoint.py`. **Não** se cria módulo paralelo nem se amplia `.opencode/agents/supervisor.md`.
- `coord_pilot_cli.propose_next(...)` (produção, chamado por `main` comando `propose-next`) conecta efetivamente a **`supervisor_propose_next()`**. `supervisor_propose_next()` permanece intacto, lendo `COMPLETED` + `RECONCILE` com `attestation_signature_sha256` + `authority_id` do ledger.
- Integração testada pelo **ponto de entrada real** (`coord_pilot_cli.propose_next`), **sem invocar `supervisor_propose_next` diretamente** no teste.
- **Deduplicação persistente** `supervisor_proposals` (PK `proposal_key = completed_mission_id + \x1f + mission_id`, `proposal_json` + `proposal_sha256`): uma única proposta por relatório autenticado terminal; `INSERT OR IGNORE` atômico. Reprocessamento / concorrência / restart → mesma proposta; `supervisor_proposals`=1. Integridade do JSON verificada.
- **PROPOSED sem autorização, reserva ou transmissão implícitas**: sem `missions`, `authorizations`, `reservations`, `transport_claims`, sem POST; `_assert_next_clean` falha fechado; `DisabledRealTransport`; `authorization_reference=PROPOSED-…`. A persistência da proposta não é autorização.

## F6 — Concorrência produtiva

- **`transmit()` produtivo intacto** (corpo original; não sobrescrito). Duas instâncias `SupervisedTransportBridge` concorrentes; `_acquire_claim` atômico (`UNIQUE(mission_id)`).
- **Barreira numa dependência de teste**: `BarrierTransport(cc.SimulatedTransport)`, não `SupervisedTransportBridge`; `SupervisedTransportBridge.transmit` idêntico. **Uma única tentativa sintética** (`len(transport_calls)==1`, `synced_calls==1`, `sum==1`).
- Forja de hash e forja de lease em **métodos independentes** (`test_forja_de_hash_falha_fechado`, `test_forja_de_lease_falha_fechado`).

## Cobertura residual

- **Migração legada válida** `transport_claims` sem UNIQUE: rebuild atômico, **preservação integral das linhas** + histórico `mission_evidence`, `mission_id TEXT PRIMARY KEY`, nada descartado; duplicidade legada falha fechado sem exclusão silenciosa.
- **`revoked_at` ausente ou malformado → falha fechada** (`ApprovalError`). Sem timestamp válido = revogação imediata, nunca autorização. (semântica `revoked_at <= now` invalida; revogação futura não — inalterada.)

## Testes / contadores

- Focais P10.13: 8 novos + F6/F-forja restaurados. `test_coord_transport_bridge` 18 + `test_coord_transport_p1013` 8.
- S P11.3 (inalterados, não enfraquecidos): **11/11 OK**, incl. `test_gap_supervisor_propose_next_sem_chamador_no_fluxo`. **GAP-S113-01 fechado** reproduzível.
- CI contagem real: **discover=590 + supervisor=167 + trust=41; total=757** (supervisor 167 inalterado; discover 581→590). Baseline `ci_discover` 52 erros de ambiente inalterados (inalterados vs `faf7f22a`).
- Logs: `docs/logs/p1013-focal.log`, `docs/logs/p1013-s113-p11-3.log`, `docs/logs/p1013-discover.log`. CI no SHA (ver handoff).

## Matriz P10.3 — separação final

**1. Propriedades técnicas certificadas (sintético/fixture)**
- F1–F5 (P10.8/P10.9/P10.10/P10.11) preservadas. `supervisor_propose_next()` + conexão `coord_pilot_cli propose-next`, estado/auth do ledger, dedup persistente, PROPOSED sem efeito implícito. UNIQUE `mission_id`, migração preserva histórico. `transmit()` atômico, UNKNOWN sem reenvio, receipt independente, forjas. `revoked_at` ausente/malformado fail-closed.

**2. Bloqueadores técnicos efetivamente restantes** — nenhum novo. Chave/allowlist sintética; transporte real desabilitado; sem UID/rede/HTTP observado no delta.

**3. Precondições exclusivamente operacionais** — `P9-REAL-APPROVAL`, janela autorizada + aparelho, sessão OpenCode viva, credencial experimental, UID separado, trust store inacessível, teto de custo, um POST com evidência sanitizada. **Não é GO para comunicação real.**
