# BETA-TRUST/P16 — elegibilidade de card e referente AI-09

**Baselines:** produção P11 `c62520cd…` (app 83/6.1.1-beta.2, `a14118d5…` inalterado); testes PR #95 `02491822…`. P15: 21/24.

## F1 — cópia de card (defeito de produto)
`DeliveryProvenance` é gravado sobre o **texto extraído** do card (`<texto-do-card>…</texto-do-card>`), mas `usableForFinalUse`/`eligibleBound` comparavam o payload integral. Resultado: `eligibleCardCopyText` vazio, inclusive para card STALE válido.

Correção: `Map<String,String>.contentForProvenance()` normaliza o payload ao texto canônico do contrato. Usado em `usableForFinalUse` e `eligibleBound`. Hash, identidade, nota, escopo, alvo, corpus/refs, cancelamento, `rejected` e adulteração continuam verificados. `applyCard` também bloqueia explicitamente payload cancelado; STALE segue copiável, mas REPLACE obsoleto continua bloqueado.

## F2 — referente AI-09 após recriação
`rewriteFrom` preservava `sourceMessageId = source.sourceMessageId ?: source.messageId`, isto é, sempre a autoridade original; a segunda revisão não apontava para a revisão imediata.

Correção: `sourceMessageId` passa a ser o **referente imediato** (`source.messageId`); novo campo persistido `originalSourceMessageId` preserva a autoridade original. Harness: respostas distintas nas duas gerações, verificação do prompt efetivo (`A verdade santifica` no `customUserPrompt` da segunda revisão), nova identidade persistida e texto gerado distinto.

## Fail-first e verificação
`P16CardReferentTest` 4/4 (canonicalidade, adulteração, cancelamento, dois níveis de revisão) — antes da correção: `contentForProvenance` e `originalSourceMessageId` inexistentes.
JVM: **4712 testes, 0 falhas, 0 erros, 0 skipped** (4708 anteriores + 4). `:app:assemblePublicAppDebugAndroidTest` e `:app:assemblePublicAppReleaseAndroidTest -PreleaseInstrumentation=true` SUCCESS.

Test APK release compilado (sem assinatura): `7bec041f6ec619acf2fac7e8720e963e3636f2e6b683e46e166be26316015c5f`, `targetPackage=com.bettertalker.app`. C deve assinar com o certificado release original; D reexecuta os 24 testes.

Sem ADB, instalação, versão, assinatura, merge, release ou LLM pago. Não autocertificando.
