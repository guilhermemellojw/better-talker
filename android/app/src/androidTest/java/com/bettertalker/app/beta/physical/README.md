# BETA-PHYSICAL/P9 — instrumentação (D)

**Baseline:** PR #86 `901d74fbf1f9120bd35be534a8d9ca9c3a8f32fd`
**Ownership:** D = `androidTest`/fixtures; A = injeção `ProviderSource`; C = pipeline/APK.
**Sem edição de código produtivo/build.** Nenhum ADB/connectedAndroidTest nesta rodada.

## Testes de Room/CAS independentes

| Classe | Cenário | Arquivo |
|---|---|---|
| `PhysicalCasRoomTest` | CAS legítimo, edição concorrente, exclusão, desativação, invalidação de proveniência, dois escritores, reabertura de arquivo, expected errado | `androidTest/.../beta/physical/PhysicalCasRoomTest.kt` |
| `PhysicalViewModelRestartTest` | persistência/reabertura, recriação de ViewModel, cópia/inserção, rejeitado, cache × banco, conteúdo após restart | `androidTest/.../beta/physical/PhysicalViewModelRestartTest.kt` |
| `PhysicalRoomFixture` | Room real em arquivo, seed de nota/chat/proveniência, payload, reabrir/limpar | `androidTest/.../beta/physical/PhysicalRoomFixture.kt` |

- Room **em arquivo** (`Room.databaseBuilder(ctx, AppDatabase::class.java, dbName)`), nunca in-memory/mocks.
- Concorrência com `CountDownLatch` + `ExecutorService`; o teste de dois escritores parte simultaneamente e exige exatamente um CAS vencedor.
- `ViewModelStore.clear()` recria o ViewModel; o banco é fechado/reaberto em testes de arquivo.
- Cache é observado via `messages`/`eligibleCopyText` após edição do payload.

## Provider tests (PR #90 integrado)

`PhysicalProviderTest` usa o único `FakeProviderSource` via `ProviderSource` do PR #90. Cobre:

- histórico capturado sem conteúdo rejeitado;
- fonte rejeitada bloqueia **antes** do provider;
- AI-09 end-to-end (identidade, `sourceMessageId`, corpus, escopo/alvo, card elegível, sem auto-inserção);
- referente correto após recriação do ViewModel;
- cancelamento somente após parcial observável;
- conteúdo sem fundamento não persiste/não vira card;
- continuação concorrente com edição/exclusão/desativação.

Esperas por `messages`/`runState`/DB/`CompletableDeferred`; sem sleeps fixos.

## Comandos

```bash
# compila o APK de testes (host, sem dispositivo)
./gradlew :app:assemblePublicAppDebugAndroidTest \
  --offline --no-daemon --max-workers=1 --no-build-cache

# SOMENTE com autorização física/A34:
./gradlew :app:connectedPublicAppDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.bettertalker.app.beta.physical.PhysicalCasRoomTest
```

## Critérios

- PASS exige execução no A34, não compilação; qualquer FAIL/BLOCKED interrompe.
- Evidência: XML JUnit, logcat, hash do banco temporário, timestamps; sem dados pessoais.
- Zero chamadas pagas no plano; provider fake/local.
- Não declarar PASS físico com base em compilação/host-only.
