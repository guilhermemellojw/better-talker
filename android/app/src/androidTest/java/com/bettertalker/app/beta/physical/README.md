# BETA-PHYSICAL/P9.2 — instrumentação (D)

**Composição:** PR #90 `a016cdfd` + testes PR #89 + fechamento P9.2
**Ownership:** D = `androidTest`/fixtures; A = injeção `ProviderSource`; C = pipeline/APK.
**Sem edição de código produtivo/build.** Nenhum ADB/connectedAndroidTest nesta rodada.
**P9.2:** 24 testes executáveis + 1 seed opt-in; **sem PASS físico**.

## Testes de Room/CAS independentes

| Classe | Cenário | Arquivo |
|---|---|---|
| `PhysicalCasRoomTest` | CAS legítimo, edição concorrente, exclusão, desativação, invalidação de proveniência, dois escritores, reabertura de arquivo, expected errado | `androidTest/.../beta/physical/PhysicalCasRoomTest.kt` |
| `PhysicalViewModelRestartTest` | persistência/reabertura, recriação de ViewModel, cópia/inserção, rejeitado, cache × banco, conteúdo após restart | `androidTest/.../beta/physical/PhysicalViewModelRestartTest.kt` |
| `PhysicalCardApplyTest` | APPEND no alvo correto sem tocar outra seção; REPLACE bloqueado/card STALE após edição concorrente | `androidTest/.../beta/physical/PhysicalCardApplyTest.kt` |
| `PhysicalRoomFixture` | Room real em arquivo, seed de nota/seção/card/proveniência, payload, reabrir/limpar | `androidTest/.../beta/physical/PhysicalRoomFixture.kt` |
| `PhysicalUiSeedTest` | **opt-in** (`-e p8Seed 1`): seed de cards/mensagens/mapas do Palco para os roteiros P8-6/P8-8; skipped na suíte normal | `androidTest/.../beta/physical/PhysicalUiSeedTest.kt` |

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
- cancelamento somente após parcial observável; terminal `Cancelled`; parcial não copiável/inserível (GAP-P86-1);
- conteúdo sem fundamento não persiste/não vira card;
- continuação concorrente com edição/exclusão/desativação, aviso final persistido e terminal do turno corrente.

Esperas por `messages`/`runState`/DB/`CompletableDeferred`; sem sleeps fixos. O teste de P9.2 captura o contrato de que a parcial cancelada não pode ser copiada/inserida; a produção atual do PR #90 ainda autoriza parcial fundamentado fora da UI (`GAP-P86-1`), então P8-6 fica bloqueado até A corrigir.

## Comandos

```bash
# compila o APK de testes (host, sem dispositivo)
./gradlew :app:assemblePublicAppDebugAndroidTest \
  --offline --no-daemon --max-workers=1 --no-build-cache

# SOMENTE com autorização física/A34:
./gradlew :app:connectedPublicAppDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.bettertalker.app.beta.physical.PhysicalCasRoomTest
./gradlew :app:connectedPublicAppDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.bettertalker.app.beta.physical.PhysicalCardApplyTest

# Seed manual P8-6/P8-8 (perfil descartável; apaga o banco do app):
adb shell am instrument -w -e p8Seed 1 \
  -e class com.bettertalker.app.beta.physical.PhysicalUiSeedTest \
  <TEST_PACKAGE>/androidx.test.runner.AndroidJUnitRunner
```

## Critérios

- PASS exige execução no A34, não compilação; qualquer FAIL/BLOCKED interrompe.
- Evidência: XML JUnit, logcat, hash do banco temporário, timestamps; sem dados pessoais.
- Zero chamadas pagas no plano; provider fake/local.
- Não declarar PASS físico com base em compilação/host-only.
