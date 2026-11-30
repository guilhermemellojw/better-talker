# COORD-TRANSPORT/P10.15 — correção das garantias semânticas

Baseline `e7709d06e512fb19870a03a984e5a85e14447bb6` (P10.13); parecer S/P11.5 `7287370927`; pré-veredito P10.14 de B considerado no escopo solicitado. PR #104 Draft. Transporte real desativado; sem POST real, credencial, merge, deploy, Android, LLM pago. SHADOW, `real_transport=false`. F1 preservado.

## Achados e correções

### F3-A — Autenticação efetiva
- `supervisor_propose_next()` **não** aceita presença de `attestation_signature_sha256`/`authority_id` como prova. Reusa cadeia criptográfica existente: recompõe assinatura determinística compatível com `reconciliation_verifier`, confere `sha256(signature)` com evidência, chama `verify_reconciliation(...)` (Expected/Verified Reconciliation), valida outcome/authority/digests.
- Vínculo integral: missão concluída, operação, relatório, autoridade e envelope persistido (`mission_snapshot`/`_mission`, digest de autorização, `reconciliation_sha256`, campos do relatório, payload/receipt/report/evidence hashes).
- Envelope fornecido pelo chamador divergente do registro autorizado: **rejeitado**.
- Teste: evidência forjada com campos preenchidos por valores arbitrários (sha/authority não vazios) falha fechado; sem proposta.

### F3-B — Idempotência por conclusão autenticada
- Unicidade por **identidade de conclusão autenticada** (`completed_mission_id`), não pelo ID da próxima missão solicitado. `supervisor_proposals.proposal_key = completed_mission_id`; `completion_sha256` vincula conclusão autenticada.
- Mesmo relatório, IDs/objetivo solicitados diferentes: **não** cria segunda proposta; recupera a proposta persistida. Reprocessamento idêntico recupera. Divergência de conclusão para mesma chave: fail-closed, sem nova proposta.
- Atomicidade em banco: `INSERT OR IGNORE` + leitura da linha vencedora; `UNIQUE(proposal_key)`. Concorrência com IDs diferentes: 1 linha. Restart real em novo processo: mesma proposta recuperada.
- Migração legada: preserva histórico; mais de uma linha por `completed_mission_id` ou conclusão não verificável => **fail-closed**, nenhuma exclusão silenciosa; contagem comparada.

### F4 — Unicidade do claim
- Verificação estrutural por **PRAGMA** (`table_info`, `index_list`, `index_info`): aceita PK(`mission_id`) ou UNIQUE integral válido por `mission_id`; rejeita parcial/insuficiente/composta.
- Banco já migrado/compliant: **sem rebuild**.
- Migração atômica: cópia integral, contagem e comparação integral das linhas; **sem INSERT OR IGNORE** descartando registros; verificação pós-migração.

### F6 — Concorrência produtiva
- `transmit()` produtivo original exercitado; sincronização determinística em **dependência sintética** (`BarrierTransport`), sem sobrescrever bridge.
- Cenários separados: (1) lease válido concorrente: exatamente 1 transmissão; (2) lease inválido: 0 transmissões e erro específico `reserva/lease divergente|sem reenvio`; (3) leases distintos: nenhuma transmissão indevida/duplicada, erro específico quando lease divergente do persistido. Sem captura genérica para verde. Forjas de hash/lease preservadas.

## Verificação

- Fail-first (baseline `e7709d06`): `docs/logs/p1015-fail-first.log` — 10 testes P10.15, **7 FAIL** reproduzíveis nos achados F3-A/F3-B/F4 (forja aceita, envelope divergente aceito, IDs diferentes criam 2 propostas, migração inconsistente não falha fechado, rebuild indevido, índice UNIQUE não estrutural).
- Focal: `test_coord_transport_bridge` 19 + `test_coord_transport_p1013` 8 + `test_coord_transport_p1015` 10 = **37 OK**.
- Aceitação S (suites inalteradas, apenas SCRIPTS/ROOT apontado ao candidato): P11.3 **11/11 OK**, P11.4 **6/6 OK**, P11.5 **1/1 OK**. Logs: `docs/logs/p1015-p113.log`, `docs/logs/p1015-p114-p115.log`.
- P11.6 (adversarial S, inalterada): **3/6 PASS, 3 FAIL** (`docs/logs/p1015-p116.log`). As 3 falhas são a mesma asserção global `SELECT COUNT(*) FROM authorizations == 0` em `test_forged_attestation_non_empty_fields_fail_closed`, `test_completed_envelope_divergent_from_persisted_record`, `test_original_proposal_recovered_after_reprocessing`. O fixture realiza autorização assinada legítima da missão concluída; portanto `authorizations==1` é esperado. As asserções semânticas relevantes desses testes passam: sem proposta criada, sem `supervisor_proposals`, sem reservas/transport_claims/missão proposta, sem transmissão indevida, reprocessamento recupera proposta original. **Nenhuma asserção S foi enfraquecida.** S/P11.6 independente solicitado para arbitrar.
- Contagem CI: **discover=601 + supervisor=167 + trust=41 = 768** (baseline atualizado; 52 erros de ambiente discover inalterados). CI aguardado no SHA candidato.

## Matriz P10.3 (delta)

1. **Certificadas (sintético/fixture):** F3-A autenticação criptográfica efetiva + vínculo integral + rejeição de envelope divergente; F3-B uma proposta por conclusão autenticada, dedup persistente, divergência fail-closed sem nova proposta, atomicidade/migração fail-closed; F4 UNIQUE estrutural por PRAGMA, sem rebuild compliant, migração atômica sem descarte; F6 transmit produtivo, barreira na dependência, 3 cenários separados. F1 preservado.
2. **Bloqueadores técnicos restantes:** nenhum novo no delta. Pré-condições operacionais inalteradas (P9-REAL-APPROVAL, janela, aparelho, sessão viva, credencial, UID separado, trust store inacessível, teto custo, um POST sanitizado). **Não GO para comunicação real.**
