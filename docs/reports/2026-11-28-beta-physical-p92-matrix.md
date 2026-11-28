# BETA-PHYSICAL/P9.2 — matriz definitiva P8-1..P8-8

**Composição:** PR #90 `a016cdfd` (ProviderSource) + testes PR #89 `7bdcfcef`/`42bd9726` + fechamento P9.2
**Base de comparação:** main `de3f8f48` (PR #86 integrado)
**PR Draft:** https://github.com/guilhermemellojw/better-talker/pull/91
**Auditoria de A:** `docs/reports/2026-11-28-beta-provider-a-audit.md`
**Roteiros:** `2026-11-28-beta-physical-p86-script.md`, `2026-11-28-beta-physical-p88-script.md`
**Status:** testes compilados no host; CI PR #91 **5 checks PASS** (build-apk ×2 com androidTest publicApp/syncBeta, coord-python ×2, propose); execução física **BLOCKED**; **sem PASS físico**; **GAP-P86-1 aberto**.

## 1. Matriz

| Gate | Teste/harness | Status | Dependência/bloqueio |
|---|---|---|---|
| **P8-1** identidade/assinatura do APK | C: build/sign; hash/cert/versão/ABI | **BLOCKED** | C + autorização |
| **P8-2** Room real + ViewModel/reabertura | `PhysicalViewModelRestartTest` (5) + fixture | **READY compilado; BLOCKED A34** | A34 |
| **P8-3** CAS | `PhysicalCasRoomTest` (8) + continuação no ViewModel (3) | **READY compilado; BLOCKED A34** | A34 |
| **P8-4** provider fake/history | `PhysicalProviderTest` (histórico, gate, streaming, cancelamento) | **READY compilado; `cancelamento...` deve FALHAR por GAP-P86-1; BLOCKED A fix + A34** | A fix + A34 |
| **P8-5** AI-09 end-to-end | `PhysicalProviderTest` (identidade/escopo/corpus/referente/recriação) | **Métodos AI-09 READY compilados; execução da classe bloqueada pelo GAP; BLOCKED A fix + A34** | A fix + A34 |
| **P8-6** UI/cópia/inserção/consentimento | `PhysicalCardApplyTest` (2) + `PhysicalViewModelRestartTest` + `PhysicalProviderTest` cancelamento + roteiro P8-6 | **PARCIAL: compilado; GAP-P86-1 aberto; BLOCKED A fix + A34** | A/C + A34 |
| **P8-7** update preservando dados | C + instrumentação/UID app | **BLOCKED** | C + dispositivo |
| **P8-8** J05/F8/Palco | roteiro P8-8 + seed `PhysicalUiSeedTest` (opt-in) + host J05/F8 | **SCRIPT/SEED prontos; BLOCKED A34** | APK + A34 |

## 2. Testes e harness

| Classe | Executáveis | Cobertura |
|---|---:|---|
| `PhysicalCasRoomTest` | 8 | CAS real; dois escritores (exatamente 1×`1` e 1×`0`); payload/proveniência do vencedor; edição; exclusão; desativação; invalidação; reabertura; expected errado |
| `PhysicalViewModelRestartTest` | 5 | persistência/restart; recriação; cópia/inserção; rejeitado; cache×banco; conteúdo |
| `PhysicalProviderTest` | 9 | AI-09 end-to-end/referente após recriação; gate antes do provider; histórico; streaming/cancelamento; conteúdo sem fundamento; continuação concorrente (edição/exclusão/desativação) com aviso final e terminal da geração corrente |
| `PhysicalCardApplyTest` | 2 | APPEND no alvo correto sem tocar outra seção; REPLACE bloqueado e card STALE após edição concorrente |
| **Total executável** | **24** | Room real em arquivo + provider fake único |
| `PhysicalUiSeedTest` | **1 opt-in** | seed de cards/mensagens/mapas do Palco para os roteiros manuais; roda só com `-e p8Seed 1`; skipped na suíte normal |

## 3. Fechamento das evidências P9.1

| Item | Evidência | Resultado |
|---|---|---|
| Aviso terminal da continuação concorrente | 3 testes aguardam a mensagem “A mensagem mudou durante a geração; continuação não aplicada.” após o terminal | **coberto** |
| Inelegibilidade da parcial cancelada | teste exige `eligibleCopyText == ""`, `historyTextFor` com placeholder e `insertEligibleTextIntoScope` sem `insertReq` | **GAP-P86-1: teste preparado; produção atual deve falhar até A corrigir** |
| Terminal da geração corrente | teste observa `ChatRunState.Generating` antes de liberar a barreira e exige `Success`/`Cancelled` do turno corrente | **coberto** |

### GAP-P86-1 — parcial cancelada ainda autorizada fora da UI

`persistCancelledTurn` grava `rejected = partialDecision?.allowed == false`. Se o parcial é fundamentado, `rejected=false`; então `eligibleCopyText`/`insertEligibleTextIntoScope` autorizam o texto, e `lastCopilotText()` (usado pelo comando “insira isso”) não ignora `cancelled=1`. A UI `PersistedCancelledItem` não oferece copiar/inserir e o histórico via `readableChatTurn` falha fechado, mas o caminho de comando pode inserir.

**Probe host P9.2:** `p92-cancelled-partial-probe.log` — 1/1 PASS provou que `forCancelledPartial` aceita parcial sem citação, a proveniência fica `rejected=false` e `forResponseCopy` aceita o texto. O defeito é de produção, não do teste.

**Recomendação para A:** marcar todo parcial cancelado como `rejected=true` (ou consultar `cancelled=1` nas rotas de elegibilidade/última resposta). **P8-4/P8-6 não podem PASS enquanto aberto.** O teste P9.2 já captura o contrato esperado; até a correção, executar P8-5 por método (AI-09) e não declarar a classe inteira como PASS.

## 4. Distinções exigidas

- **CAS isolado no DAO:** `PhysicalCasRoomTest` prova SQL condicional/atomicidade.
- **CAS end-to-end no ViewModel:** continuação concorrente relê o payload e exige terminal do turno; edição/exclusão/desativação não são sobrescritas/ressuscitadas.
- **Pure vs Room:** `stillValidAfterProvider` é contrato puro; a prova física é o CAS no Room/dispositivo.
- **Provider fake:** único `FakeProviderSource` via `ProviderSource`; sem segunda infraestrutura; somente androidTest.
- **Histórico:** captura integral de `LlmRequest.history`, com rejeitado ausente.
- **Cancelamento:** só após parcial observável; parcial não pode virar final/card/cópia/inserção.
- **Card apply:** APPEND/REPLACE usam proveniência e hash do alvo; alvo alterado bloqueia REPLACE.
- **Seed P8-6/P8-8:** dados Room sintéticos; não habilita fake no APK público.

## 5. Comandos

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
./gradlew :app:connectedPublicAppDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.bettertalker.app.beta.physical.PhysicalCardApplyTest

# seed manual P8-6/P8-8 (perfil descartável; apaga o banco do app)
adb shell am instrument -w -e p8Seed 1 \
  -e class com.bettertalker.app.beta.physical.PhysicalUiSeedTest \
  <TEST_PACKAGE>/androidx.test.runner.AndroidJUnitRunner
```

## 6. Critérios de execução/parada

- Qualquer FAIL/BLOCKED interrompe; não compensar com média/host/CI.
- Room real em arquivo; sem mocks/in-memory em P8-2/P8-3.
- CAS dois escritores: exatamente um `1` e um `0`; payload/proveniência do vencedor.
- AI-09: identidade/referente/`sourceMessageId`/corpus/refs/scope/targetKey corretos; texto persistido/elegível; sem auto-inserção; sem fallback vivo.
- Cancelamento: parcial observável antes do stop; sem final/card/cópia/inserção; terminal `Cancelled`.
- P8-6: card válido exibe/copia/insere; rejeitado bloqueia; REPLACE exige consentimento; cancelar consentimento não altera; alvo concorrente bloqueia; GAP-P86-1 fechado.
- P8-8: J05 literal/fonte local; F8 recusa segura/0 chamadas; Palco sem geração paga, navegação/retorno/acessibilidade sem crash/ANR.
- Evidência: SHA/APK, classe/método, timestamp, XML, logcat, hash do banco; sem dados pessoais.
- Zero chamadas pagas; smoke real exige orçamento/autorização separados.

## 7. Dependências e handoff

- **A (PR #90):** parecer independente **PASS** com OBS-1 (`MainActivity` fora do seam) e OBS-2 (`ModelViewModel` intencional); GAP-P86-1 requer correção para P8-6.
- **C:** revisão independente dos testes/fixtures; APK assinado do SHA combinado, hash/cert/versão/ABI, update/rollback; seed/DB de homologação se o APK não for instrumentável.
- **A34:** autorização física, instalação, `connectedAndroidTest` por classe, backup/restauração, execução dos roteiros.
- **P8-7:** C/dispositivo; update preservando dados.
- **Orçamento:** 0 chamadas pagas; smoke real exige autorização separada.
- **Nenhum PASS físico ou GO de distribuição é declarado.**
