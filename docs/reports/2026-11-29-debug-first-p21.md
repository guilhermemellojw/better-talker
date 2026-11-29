# DEBUG-FIRST/P21 — STALE/REPLACE e referente AI-09

**Baseline:** beta.3 `134ed8b5aeae04d314d4d920d608b50ef3ab0dad` (84/6.1.1-beta.3). P20: 22/24.
**Metodologia:** D-010 (PR #99) — ciclo debug rápido antes de assinatura oficial; sem release/versão/merge/pago.

## F1 — diagnóstico do timeout
`PhysicalCardApplyTest.alvoAlterado…` chamava `eligibleCardCopyText` sem coletar `vm.messages`. A hidratação de `messagePayloads`/`deliveryProvenance` ocorre no coletor do fluxo; sem ele, `eligibleBound` retorna vazio para **todo** card, inclusive o válido. O APPEND passou no P20 apenas porque o cenário AI-09 chama `awaitHydrated`.

Correção no harness: `awaitHydrated(vm, cardId)` antes de avaliar elegibilidade, nos dois testes de card. Nenhuma verificação de produto foi removida: CAS, consentimento, bloqueio de REPLACE obsoleto e cópia de STALE válido permanecem.

## F2 — diagnóstico da AssertionError
`rewriteProvenanceStored` (`CopilotViewModel.kt:3478`) comparava `stored.sourceMessageId` com `source.sourceMessageId ?: source.messageId` — contrato antigo de autoridade original. Após P16, `sourceMessageId` é o **referente imediato** e `originalSourceMessageId` guarda a autoridade.

Correção: helper puro `DeliveryProvenance.matchesRewritten` usado pelo ViewModel; exige `sourceMessageId == source.messageId`, `originalSourceMessageId` preservado, corpus/refs, escopo, alvo, hash e estado `rejected`. Nenhum consumer antigo do contrato permaneceu (auditoria por busca).

## Testes
`P21DebugFirstTest` 4/4: referente imediato, autoridade original, rejeição da comparação antiga, vínculos rigorosos e negativos de card adulterado/cancelado.
Suíte JVM: **4732 testes, 0 falhas, 0 erros, 3 skipped**. `:app:assemblePublicAppDebugAndroidTest` SUCCESS.

## Entrega
Branch exclusiva `fix/debug-first-p21` para C integrar em `prep/debug-first-integration` e gerar APK **debug** de homologação. Nenhum APK release assinado, bump, ADB, instalação, merge ou LLM pago. D reexecuta os 24 testes no debug antes da assinatura oficial.
