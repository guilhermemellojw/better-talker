# BETA-PHYSICAL/P9.1 — matriz P8-1..P8-8

**Composição:** PR #90 `a016cdfd` (ProviderSource) + testes PR #89 `7bdcfcef`/`42bd9726` em worktree exclusivo.
**Main de referência:** `de3f8f48` (PR #86 integrado).
**Status:** testes instrumentados **compilados**; execução física **BLOCKED**; **sem PASS físico**.

## 1. Matriz

| Gate | Teste/harness | Status | Dependência |
|---|---|---|---|
| **P8-1** identidade/assinatura do APK | C: build/sign; hash/cert/versão/ABI | **BLOCKED** | C + autorização |
| **P8-2** Room real + ViewModel/reabertura | `PhysicalViewModelRestartTest`, `PhysicalRoomFixture` | **READY compilado; BLOCKED A34** | A34 |
| **P8-3** CAS | `PhysicalCasRoomTest` + continuação no ViewModel | **READY compilado; BLOCKED A34** | A34 |
| **P8-4** provider fake/history | `PhysicalProviderTest` (histórico, gate, streaming, cancelamento) | **READY compilado; BLOCKED A34** | A34 |
| **P8-5** AI-09 end-to-end | `PhysicalProviderTest` (identidade/escopo/corpus/referente/recriação) | **READY compilado; BLOCKED A34** | A34 |
| **P8-6** UI/cópia/inserção/cancelamento/consentimento | ViewModel copy/insert/cancel; UI Compose pendente | **PARCIAL/BLOCKED** | A34/UI harness |
| **P8-7** update preservando dados | C + instrumentação/UID app | **BLOCKED** | C + dispositivo |
| **P8-8** J05/F8/Palco | host PASS; smoke físico pendente | **BLOCKED físico** | APK + A34 |

## 2. Testes compilados

| Classe | Testes | Cobertura |
|---|---|---|
| `PhysicalCasRoomTest` | 8 | CAS legítimo; dois escritores (1×1, 1×0, payload/proveniência do vencedor); edição; exclusão; desativação; invalidação; reabertura; expected errado |
| `PhysicalViewModelRestartTest` | 5 | persistência/restart; recriação; cópia/inserção; rejeitado; cache×banco; conteúdo |
| `PhysicalProviderTest` | 9 | AI-09 end-to-end/referente após recriação; gate antes do provider; histórico; streaming/cancelamento; conteúdo sem fundamento; continuação concorrente (edição/exclusão/desativação) |
| **Total** | **22** | Room real em arquivo + provider fake único |

## 3. Distinções exigidas

- **CAS isolado no DAO:** `PhysicalCasRoomTest` prova o SQL condicional e a atomicidade.
- **CAS end-to-end no ViewModel:** os três testes de continuação aguardam o estado terminal e provam que edição/exclusão/desativação não são sobrescritas/ressuscitadas.
- **Pure vs Room:** `stillValidAfterProvider` é contrato puro; a prova física é o CAS no Room/dispositivo.
- **Provider fake:** único `FakeProviderSource` via `ProviderSource`; sem segunda infraestrutura.
- **Histórico:** captura integral de `LlmRequest.history`, com rejeitado ausente.
- **Cancelamento:** só após parcial observável; não usar cancelamento antes do streaming como prova.

## 4. Comandos

```bash
# host: compila os testes (sem dispositivo)
./gradlew :app:assemblePublicAppDebugAndroidTest :app:assembleSyncBetaDebugAndroidTest \
  --offline --no-daemon --max-workers=1 --no-build-cache

# física (somente com autorização A34):
./gradlew :app:connectedPublicAppDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.bettertalker.app.beta.physical.PhysicalCasRoomTest
./gradlew :app:connectedPublicAppDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.bettertalker.app.beta.physical.PhysicalViewModelRestartTest
./gradlew :app:connectedPublicAppDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.bettertalker.app.beta.physical.PhysicalProviderTest
```

## 5. Critérios de execução/parada

- Qualquer FAIL/BLOCKED interrompe; não compensar com média/host.
- Room real em arquivo; sem mocks/in-memory em P8-2/P8-3.
- CAS dois escritores: exatamente um `1` e um `0`; payload/proveniência do vencedor.
- AI-09: identidade/referente/`sourceMessageId`/corpus/refs/scope/targetKey corretos; texto persistido/elegível; sem auto-inserção; sem fallback vivo.
- Cancelamento: parcial observável antes do stop; sem final/card/inserção; parcial persistido com proveniência.
- Evidência: SHA/APK, classe/método, timestamp, XML, logcat, hash do banco temporário; sem dados pessoais.
- Zero chamadas pagas; smoke real exige orçamento/autorização separados.

## 6. Bloqueios e autorizações

- **A:** PR #90 publicado; implementação produtiva sob revisão; nenhuma edição de A neste branch.
- **C:** APK assinado do SHA combinado, hash/cert/versão, update/rollback.
- **A34:** autorização física, instalação, `connectedAndroidTest` por classe, backup/restauração.
- **P8-6/7/8:** UI/consentimento, update e Palco físico continuam pendentes.
- **Nenhum PASS físico declarado.**
