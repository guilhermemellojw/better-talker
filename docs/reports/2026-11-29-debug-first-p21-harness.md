# DEBUG-FIRST/P21.1 — diagnóstico focal dos dois restantes (Agente A)

**Base:** `fix/debug-first-p21` @ `772458b9` · **Delta:** somente `androidTest` + este relatório.  
**Sem:** assinatura release, bump de versão, merge, produção alterada, LLM pago, limpeza de dados reais.

## 1. AI-09 — `PhysicalProviderTest.kt:280`: falha de harness

**Sintoma:** `customUserPrompt` da "segunda revisão" não continha `A verdade santifica`.

**Causa raiz:** o teste cria a segunda revisão com `fake2` (`createVm(store2, fake2)`), mas lia o pedido com `awaitRequest(1)`, helper fixado no campo `fake` (provider do VM1). O helper devolvia `fake.requests[0]` — o **primeiro** pedido, cujo prompt traz o texto original. Evidência no logcat: o card da primeira revisão é emitido antes da asserção e o da segunda somente depois da falha. O contrato de recuperação do referente não foi alterado.

**Correção mínima:** `awaitRequest(count, provider = fake)` passa a aceitar o provider; o teste de restart chama `awaitRequest(1, fake2)`. Todas as asserções de identidade, autoridade original, corpus/refs/escopo/alvo, elegibilidade e ausência de auto-inserção permanecem intactas.

**Resultado físico (A34, debug):** `ai09ReferenteCorretoAposRecriacaoDoViewModel` **PASS**; `PhysicalProviderTest` **9/9**.

## 2. Teardown — `PhysicalViewModelRestartTest`: falha de harness

**Sintoma:** `IllegalStateException: connection pool has been closed` em `AttachmentDao.baseReady` durante `PhysicalRoomFixture.close()` no `@After`.

**Causa raiz:** `ViewModelStore.clear()` cancela `viewModelScope` de forma cooperativa; uma consulta Room (`baseReady`, despachada para IO) ainda estava em voo quando o `@After` fechou o banco. O stack mostra `StandaloneCoroutine{Cancelling}` e `RoomDatabase.close()` no `tearDown` — ordem de finalização do teste, não defeito de produção.

**Correção mínima:** helper `clearStoreAndAwait(store, vm)` aguarda `vm.viewModelScope.coroutineContext[Job].isCompleted` antes do `db.close()`, aplicado a todos os cinco testes da classe. As asserções de cópia/inserção/rejeição/hidratação/cache continuam as mesmas.

**Resultado físico (A34, debug):** método previously crashado **PASS**; `PhysicalViewModelRestartTest` **5/5**.

## 3. Evidências

- `:app:assemblePublicAppDebugAndroidTest` **BUILD SUCCESSFUL**; APK de teste debug `c8bd6971da0aeb78022e66c3c0fadf01459b3ae149d2f14e21e1c9979c555eac` instalado somente em `com.bettertalker.app.debug.test`.
- Focais: AI-09 **1/1**, restart **1/1**.
- Classes: `PhysicalCardApplyTest` **2/2**, `PhysicalProviderTest` **9/9**, `PhysicalViewModelRestartTest` **5/5** — 16/16 no aparelho.
- Host: `P21DebugFirstTest` PASS; nenhuma alteração em `src/main`.

## 4. Coordenação com C

`prep/debug-first-integration` @ `575221b6` já incorporou PR #100 (STALE/referente) e PR #101 (J05). Este delta é **somente de harness** e não duplica nenhuma dessas correções; pode ser integrado por C sem conflito de produção. Release `com.bettertalker.app` e seus dados não foram tocados.
