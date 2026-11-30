# BETA-QA/P14 — correções dos 4 testes físicos

**Baseline congelado:** `c62520cd153f3942ef47933f9666dbc776888607` (`release/beta-83-final`, app 83 / 6.1.1-beta.2).
**Resultado P13:** 20/24; quatro falhas, todas classificadas como defeito de teste/fixture — nenhuma evidência de defeito produtivo, corrupção, crash ou chamada paga.

## Delta (somente `androidTest`)

| Teste | Causa P13 | Correção |
|---|---|---|
| `cardValidoInsereNoAlvoCorretoSemTocarOutraSecao` | duas seções com `order=1`; índice único `(noteId, order)` | ordens 1 e 2; `assertNotNull` para ambas antes da execução |
| `alvoAlteradoBloqueiaReplaceEMarcaCardStale` | VM não hidratada; proveniência ausente | `awaitCondition { eligibleCardCopyText(...).isNotEmpty() }` antes de editar/replace |
| `ai09EndToEndPreservaIdentidadeEscopoCorpusEPersisteCardElegivel` | assertiva em `request.message`, mas AI-09 usa `customSystemPrompt/customUserPrompt` | valida `PEDIDO DE REESCRITA` e o texto-fonte no prompt efetivo enviado ao provider |
| `ai09ReferenteCorretoAposRecriacaoDoViewModel` | `withTimeout` sobre `AtomicInteger` não espera; referente não hidratado | `awaitCondition` para a requisição e para `deliveryProvenanceFor(firstRevision.id)`; `awaitRequest(1)` antes de localizar a segunda revisão |

Preservadas: asserções de APPEND/REPLACE/STALE/integridade do alvo, identidade do referente, corpus, escopo, proveniência, elegibilidade, ausência de inserção automática, retry e histórico sanitizado. `src/main` não foi modificado.

## Compilação (sem assinatura/ADB/dispositivo)
- `:app:assemblePublicAppDebugAndroidTest` — SUCCESS.
- `:app:assemblePublicAppReleaseAndroidTest -PreleaseInstrumentation=true` — SUCCESS.
- Test APK release compilado: `2dc1dce7c580c23510c0c515d25a403f28bdb167344796805e765e4919ab99fe` (applicationId `com.bettertalker.app.test`, `targetPackage=com.bettertalker.app`). **Não assinado com a chave release**: a assinatura cabe a C.

## Limitações
Nenhuma execução física/ADB nesta rodada; o app principal P11 (`a14118d5…`) não foi reconstruído nem alterado. A versão permanece 83/6.1.1-beta.2. Aguardando C (APK de instrumentação assinado) e D (reexecução 24/24).
