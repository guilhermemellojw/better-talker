# COORD-TRANSPORT/P10.9 — fechamento da ponte supervisionada

Baseline `5bff34a0…`; parecer B/P10.8 `7276437016`. Transporte real desativado; sem POST, merge, deploy, Android ou LLM pago.

| Item | Correção | Teste |
|---|---|---|
| F1 aprovação persistente | `transport_approvals` com JSON canônico + SHA-256; vincula missão/operação/digest/autoridade; `restore()` revalida assinatura persistida, expiração, revogação e autoridade ativa | `test_aprovacao_persistida_e_revalidada_no_restart` (inclusive adulteração) |
| F2 receipt independente | `confirm_delivery()` obtém `operation_status()` do transporte (GET/inbox real do adaptador), reconstrói o JSON canônico e compara ao `receipt_sha256` persistido; chamador não pode fornecer confirmação arbitrária isolada | `test_sucesso_com_receipt_independente` |
| F3 supervisor | `propose_next_mission()` exige `previous_state=COMPLETED` lido do ledger e `authenticated=True`; sem autorização/despacho implícitos | `test_supervisor_exige_estado_e_autenticacao` |
| F4 unicidade | titularidade do claim por `mission_id` (não por lease); leases distintos não geram duas transmissões | `test_leases_distintos_nao_permitem_duas_transmissoes` (threads reais) |
| F5 regressões | seis testes restaurados | autorização, alvo, timeout/UNKNOWN, transporte desabilitado, sucesso com receipt, relatório divergente |

9 testes focais; contagem real da suíte 573 discover + 167 supervisor = 740. Nenhum ajuste artificial: seis novos testes sobre 567 anteriores.
