# COORD-TRANSPORT/P10.4 — aprovação, destino vivo e relatório autenticado

**Baseline:** PR #104 `824c932e…`; avaliação B/P10.3 `7262880326`. PR #105 (E) preservado, sem alteração. Transporte real desativado; nenhum POST, prompt real, ADB, LLM pago, merge ou deploy.

## Incremento

| Item B | Correção | Arquivo |
|---|---|---|
| 1 — aprovação | `approve()` exige envelope #77 verificado, vinculado à missão/operação e ao digest do snapshot P14B; `claim()` recusa missão sem aprovação | `coord_transport_approval.py`, ponte |
| 2 — destinatário | `claim()` compara `TargetObservation` (ou `lookup_target`) com o alvo autorizado antes do POST; divergência → `UNKNOWN` sem envio | ponte |
| 4 — recebimento | `confirm_delivery()` usa receipt independente (GET-like) com `message_id`, `operation_id` e payload divergentes falhando fechado | ponte |
| 5 — relatório | `AuthenticatedReport.validate()` exige assinatura e missão/operação/agente/sessão corretos antes de `COMPLETED` | `coord_transport_approval.py` |
| 6 — restart | `restore()` reidrata claim do ledger (reserva/lease persistidos) sem reativar transmissão; `transmit()` recusa após restore | ponte |

## Testes
7/7 host-only com `unshare -rn`: aprovação obrigatória, alvo divergente bloqueado, sucesso com receipt independente e relatório autenticado, `UNKNOWN` sem reenvio, restore sem POST, transporte real desativado e relatório divergente. Recorte de 200 testes OK. CI baseline 570→571 / 737→738; guards preservados.

## Ainda depende de execução real (fora desta rodada)
Aprovação humana com chave/allowlist efetiva; adaptador real habilitado por autorização; leitura viva de inbox/mensagens e assinatura de relatório do agente; UID separado/trust store; autorização do mantenedor e A34/ADB.
