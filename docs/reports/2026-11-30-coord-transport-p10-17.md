# COORD-TRANSPORT/P10.17 — fechamento semântico F3-A/F6

**Status:** candidato Draft em PR #104. Sem transporte real, sem merge, sem dispatch, sem Android/LLM pago.

## Baseline
- `fdd2fbbb0e06ca55bef733b9289f49fefb312e2e` (P10.15, CI verde 601/167/768+41)
- Bloqueadores: B/P10.16 `7289414163`, S/P11.7 `7289348281`
- Fail-first: `docs/logs/p1017-fail-first.log`

## F3-A — verificação assimétrica original (sem segredo do assinante)
- `coord_p14b.py`: `ReconciliationPort` agora verifica atestação por `cas.verify_openssh_signature` usando apenas `ApproverKey` pública (`approver`), namespace `bt-coord-attestation-v1`; sem `key=bytes`, sem recomputação `sha256(key+digest)`, sem `synthetic-attestor` fixo. Assinatura fica em `sign_attestation(...)` (responsabilidade do assinante, chave privada descartável).
- `coord_ledger.py`: `reconcile_signed` persiste `attestation_signature_b64` e `attestation` originais no payload RECONCILE; `reconciliation_sha256` cobre o payload integral.
- `coord_transport_bridge.py`: `_verified_authenticated_completion` exige assinatura original verificável (`attestation_signature_b64` + `attestation`), decodifica, confere `attestation_signature_sha256`, reconstrói `ExpectedReconciliation` e chama `verifier.verify_reconciliation` com a assinatura original. Sem `_recompute_attestation_signature`, sem `verifier.key`. Evidência legada sem assinatura original verificável falha fechado.
- `coord_p14b.py`/store: `_reconcile` assina com `SyntheticSigner` (assinante) e verifica via porta pública; verificador não recebe chave privada.

## F6 — disputa efetiva no `transmit()` produtivo
- `test_coord_transport_bridge.py::test_transmit_concorrente_com_barreira_deterministica`: remove `BarrierBridge`/override de `transmit()`. Usa `CountingTransport(SimulatedTransport)` apenas como dependência sintética de contagem; afirma `b1.transmit.__func__ is SupervisedTransportBridge.transmit` (e b2). Duas instâncias compartilham o mesmo claim; start barrier sincroniza disputa; exatamente 1 transmissão, 1 entrada no transporte, vencedor único. Estável 10/10.
- `test_leases_distintos_nao_permitem_duas_transmissoes`: determinístico; caso válido = 1 transmissão produtiva; lease divergente = 0 transmissões adicionais com erro específico `claim não titular|sem reenvio`.
- `test_lease_invalido_zero_transmissoes_erro_especifico` e forjas hash/lease preservadas.

## Testes novos P10.17 (F3-A)
`test_coord_transport_p1015.py::P1017F3ATests`: assinatura válida verificada sem chave privada; adulterada fail-closed; autoridade divergente fail-closed; chave pública incorreta fail-closed; recuperação após restart com verificador apenas-público; legado sem assinatura original fail-closed.

## Verificação
- Focal: 43/43 PASS (`test_coord_transport_bridge`, `test_coord_transport_p1013`, `test_coord_transport_p1015`).
- P14B/autoridade/ledger: 16/25/88 PASS (conforme suites executadas localmente).
- S P11.3-5: 11/7 PASS contra worktree (p113real/p114/p115).
- Discover: 607 PASS; trust: 41 PASS; supervisor: 167 PASS. CI baselines atualizados para 607/167/774.

## Risco residual / fora de escopo
- Exactly-once OpenCode não garantido; contrato = tentativa única + observação independente + UNKNOWN sem reenvio.
- Precondições operacionais reais inalteradas (P9-REAL-APPROVAL, chave/allowlist real, sessão viva, UID/rede, janela, credencial, 1 POST).
