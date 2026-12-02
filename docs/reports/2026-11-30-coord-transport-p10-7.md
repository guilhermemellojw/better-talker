# COORD-TRANSPORT/P10.7 — final enforcement

**Baseline:** PR #104 `8edc01a3…`. Transporte real desativado; sem POST, merge, deploy, Android ou LLM pago.

| Lacuna | Correção | Teste |
|---|---|---|
| F1 consulta/inserção separadas | tabela `transport_claims` com `PK(mission_id, lease_id)`; `INSERT OR IGNORE` atômico retorna o vencedor; request_id irrelevante | duas instâncias concorrentes com requests distintos: exatamente uma transmite |
| F2 assinatura sobre hashes divergentes | `validate()` compara `receipt_sha256` e `lease_id` assinados com os persistidos; `observe()` exige `confirm_delivery()` prévia | assinatura com hash/lease errados rejeitada; terminal sem confirmação bloqueada |
| F3 restart/prova de PROPOSED | `restore()` reidrata só para observação; `propose_next_mission()` cria envelope PROPOSED sem registro/despacho | restore sem reenvio; próxima missão sem ledger e zero POST |

7/7 testes focais positivos e negativos (`unshare -rn`). Nenhum mock contorna a propriedade testada: a concorrência usa threads reais e o SQLite real; a assinatura é a do signer sintético certificado. CI baseline real 571/167/738 (testes substituídos, não acrescentados).
