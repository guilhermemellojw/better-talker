# COORD-TRANSPORT/P10.11 — fechamento técnico final

Baseline `8d3c8458…`; parecer B/P10.10 `7282660097`. Transporte real desativado; sem POST, merge, deploy, Android ou LLM pago.

| Item | Correção | Testes |
|---|---|---|
| F1 aprovação | quatro ramos separados: expiração, revogação efetiva, revogação futura e recuperação válida; reutilização de aprovação consumida rejeitada; semântica temporal documentada (`revoked_at <= now` falha fechado; timestamp ausente fail-closed) | 4 testes |
| F3 supervisor | `supervisor_propose_next()` lê `state=COMPLETED` e a atestação assinada persistida (`attestation_signature_sha256` + `authority_id`) do ledger; fluxo integrado: relatório autenticado → reconciliação → supervisor → PROPOSED sem autorização/reserva/POST | 2 testes |
| F4 UNIQUE | `transport_claims.mission_id` PRIMARY KEY; rebuild fail-closed de banco legado com duplicidades, sem exclusão silenciosa; concorrência, leases distintos e restart | 2 testes |
| F6 cobertura | corrida completa de `transmit()` restaurada com barreira determinística; forja de hash e forja de lease em testes separados | 3 testes |

17 testes focais (9 anteriores + 8 novos). Contagem real da suíte: 581 discover + 167 supervisor = 748. Nenhuma funcionalidade nova; nenhum mock contorna a propriedade testada (a barreira apenas sincroniza ambos os concorrentes no ponto de decisão).
