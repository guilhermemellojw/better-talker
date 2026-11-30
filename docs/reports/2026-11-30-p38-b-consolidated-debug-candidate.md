# P38-B — DEBUG-FIRST / Consolidated Debug Candidate

**Data:** 2026-11-30  
**Branch:** `debug/p38-b-consolidated-candidate`  
**HEAD auditado do candidato:** `585925b4e7a626a4db9b1c4b9afce0101fff6db5` (build/validação host executados em `122bd8924af34b4bf3c757b37590137ffe3655c9`; delta HEAD-final apenas documental)  
**PR Draft:** https://github.com/guilhermemellojw/better-talker/pull/108  
**Status:** candidato consolidado preparado; **sem merge na main**; aguardando auditoria E e validação física D.

## 1. Estratégia de integração

- **Worktree exclusiva:** `/home/guilherme/btwork/qa-b2/p38-b-consolidated-debug` (branch nova `debug/p38-b-consolidated-candidate`).
- **Base escolhida:** PR #106 head `c1e2243bf87220c48efa6236597ed752907849d3`, por conter a maior parte da linhagem DEBUG-FIRST já acumulada e rastreável.
- **Main incorporada:** merge `origin/main` (`bb8872aa3b815ca76b4bb4b49f858ec5294fa01e`) na branch de integração — 2 commits docs/ops compatíveis, sem conflito.
- **Inclusões seletivas:**
  - PR #107 / P36-A (`a86d94d9`) cherry-pick `-x` como `7a40b25e`. **Pendente identidade formal e QA independente (D)**, conforme missão.
  - PR #102 / P21.1 (`ecfbda05`) cherry-pick `-x` como `122bd892`. Continuidade P21; **pendente aprovação formal**.
- **Não usado:** rebase indiscriminado, force-push, reaplicação de patches equivalentes, alteração de branches originais.
- **SHAs homologados preservados** como referências imutáveis; inclusão por merge/cherry-pick rastreável.

## 2. Matriz de PRs e commits

Ver `docs/reports/2026-11-30-p38-b-composition-matrix.md`.

Resumo:
- **Incorporados por ancestralidade em PR106:** #90, #94, #95, #96, #100, #101.
- **Incorporados por patch equivalente:** #92, #93, #97, #98.
- **Parcialmente incorporado:** #91 (8/9; falta e53c8913 docs-only).
- **Substituído por linhagem posterior:** #89.
- **Fora de escopo:** #99 (docs/política D-010).
- **Pendente/integrado com ressalva:** #102 (P21.1, pendente aprovação), #107 (P36-A, pendente identidade formal/QA D).
- **Main-only:** #103/bb8872aa e 4f3f1931 incorporados por merge.

## 3. Correções efetivamente presentes

- **P9/P10 testabilidade:** provider injection, instrumentação Room/CAS/ViewModel/P9.1, release instrumentation opt-in, P101 update integrity (por ancestralidade/patch-equivalência em PR106).
- **P10.2/P16 trust:** elegibilidade de parcial cancelada; elegibilidade de card e referente AI-09.
- **P14 QA:** fix dos 4 testes físicos.
- **P17 UX/local:** Abrir conversa na Biblioteca (P16-D2); leitura bíblica determinística no Assistente global (J05/F8).
- **P21:** STALE e referente AI-09; correção de ordem contextual J05 sem depender de esboço.
- **P21.1 (pendente aprovação):** referente persistido e join no teardown (`122bd892`).
- **P26/P31/P33/P36-C:** fidelidade de fonte, leitura determinística antes do provider, fixture canônica, remoção de ajuste local de heap P33, mensagem coerente quando provider indisponível.
- **P36-A (pendente identidade formal/QA D):** preserva rótulos do Palco em landscape (`7a40b25e`).
- **Main ops:** workflow/docs P9.8 dispatch.

## 4. Correções ausentes ou pendentes

- **PR #107/P36-A:** integrado tecnicamente, mas **não homologado**; aguarda identidade formal e validação física/parecer D.
- **PR #102/P21.1:** integrado tecnicamente; **aprovação formal não confirmada** nesta missão.
- **PR #91 e53c8913:** docs-only (P8-4/P8-5/P8-6 gap clarification) não integrado.
- **PR #99:** docs/política D-010 fora de escopo de produto/testabilidade.
- **PR #89:** não integrado; substituído por linhagem posterior.

## 5. Conflitos e respectivas resoluções

- **Merge `origin/main`:** limpo (ort), apenas 2 arquivos docs/workflow.
- **Cherry-pick PR107 a86d94d9:** limpo, sem conflito.
- **Cherry-pick PR102 ecfbda05:** auto-merge limpo em `CopilotViewModel.kt`; sem conflito semântico.
- **Nenhum conflito funcional** exigindo nova decisão de produto foi encontrado. Não houve resolução silenciosa.

## 6. PR, HEAD e CI

- **PR:** https://github.com/guilhermemellojw/better-talker/pull/108 (Draft)
- **HEAD auditado do candidato:** `585925b4e7a626a4db9b1c4b9afce0101fff6db5` (build/validação host executados em `122bd8924af34b4bf3c757b37590137ffe3655c9`; delta HEAD-final apenas documental)
- **Base PR:** `main`
- **CI:** checks iniciados no momento da abertura; acompanhar no PR. Nenhum check falho conhecido localmente no host.

## 7. Testes e regressões

### JVM completa (host)

Comando: `./gradlew :app:testPublicAppDebugUnitTest --no-daemon --max-workers=1 -Dorg.gradle.jvmargs='-Xmx4096m -XX:MaxMetaspaceSize=1024m -XX:+UseSerialGC' -Dkotlin.daemon.jvmargs='-Xmx2048m -XX:MaxMetaspaceSize=512m' -Pkotlin.compiler.execution.strategy=in-process`

- **Resultado:** BUILD SUCCESSFUL
- **Contagem:** **4752 tests, 0 failures, 0 errors, 3 skipped**

### Testes/regressões solicitadas (evidência no conjunto JVM)

| Área | Evidência | Resultado |
|---|---|---|
| Fidelidade P26 | `BetaTrustSourceFidelityTest` (11) | 11/0/0/0 |
| Leitura bíblica global | `GlobalBibleReadTest` (8), `GlobalIntentRouterTest` (17) | 25/0/0/0 |
| Canonicalização P33 | `P33BibleRefCanonicalizationTest` (2) | 2/0/0/0 |
| Testes P36 | `P36ProviderMessageTest` (2) | 2/0/0/0 |
| Regressão landscape P36-A | `HubCurrentNoteLandscapeTest` (androidTest, compilado no APK de instrumentação) | compilado; **validação física pendente D** |
| P21.1 referente/teardown | `P21_1ImmediateReferentTest` (3) | 3/0/0/0 |
| Trust/cancelled P10.2 | `CancelledEligibilityTest` (6) | 6/0/0/0 |
| Proveniência P2 | `DeliveryProvenanceTest` (9), `BetaTrustP2FailFirstTest` (10) | 19/0/0/0 |

### Lint / Builds

- `:app:lintPublicAppDebug` — **BUILD SUCCESSFUL**
- `:app:assemblePublicAppDebug :app:assemblePublicAppDebugAndroidTest` — **BUILD SUCCESSFUL**
- `:app:assembleSyncBetaDebug` — **BUILD SUCCESSFUL**

## 8. Artefatos e hashes

Ver `docs/reports/2026-11-30-p38-b-provenance-manifest.md` e `/home/guilherme/btwork/qa-b2/p38-b-artifacts/SHA256SUMS`.

| Artefato | SHA256 |
|---|---|
| `app-publicApp-debug.apk` | `ed0b3d95db4044c50eae5beadf1c998a65ee53bb9fb6b01e931941ebf34a4cac` |
| `app-publicApp-debug-androidTest.apk` | `bfe134441a6042ec91f9931cf44399d47d4061892f60522cd286fdd5c8be5536` |
| `app-syncBeta-debug.apk` | `d577adfdfded1ef227196dd36d0b6895276b0d9af29d9e91a8ddced98bc61d48` |

## 9. Riscos residuais

- **P36-A/PR107 não homologado:** correção integrada tecnicamente, mas a missão exige identidade formal e validação independente D antes de homologar. Risco de regressão visual/device-specific permanece até QA física.
- **PR102/P21.1 sem aprovação formal explícita:** testes locais verdes e cherry-pick limpo, mas falta sinal formal de aprovação na trilha desta missão.
- **CI do PR 108:** deve ser confirmado verde antes de homologação do candidato.
- **Validação física não executada:** sem ADB/device nesta missão; cenários instrumentados/visuais dependem de D.
- **Consolidação ampla:** PR106 já carrega grande volume de mudanças; risco de integração é mitigado por matriz, patch-id, JVM completa verde e builds verdes, mas auditoria E é necessária.
- **PR99 D-010 não incluído:** política/docs fora do escopo; não afeta binário, mas pode ser relevante para governança.

## 10. Parecer

**Parecer técnico para homologação do debug integrado: GO condicionado.**

Condições para GO final:
1. CI do PR #108 totalmente verde.
2. Auditoria E aprovada.
3. Validação física D aprovada, incluindo P36-A landscape e regressões críticas do candidato.
4. Decisão explícita sobre status de aprovação de PR102/P21.1.

**Parecer para release: NO-GO.** Nenhuma autorização de release, merge na main, bump, tag, assinatura ou publicação.


## Addendum P39-B — Fechamento de identidade (D/E)

### CI final (HEAD 585925b4)
- PR #108: Draft, OPEN, MERGEABLE.
- `build-apk` / Android run **46491004952** (`https://github.com/guilhermemellojw/better-talker/actions/runs/46491004952`) — **completed/success**, headSha `585925b4e7a626a4db9b1c4b9afce0101fff6db5`.
- `coord-python` (push/PR contextos no PR) — **SUCCESS**.
- `propose` — **SUCCESS**.
- Cross-UID descartável (manual, SHA certificado) — **SKIPPED** (manual, esperado).

### Delta build SHA vs HEAD final
- Build/validação host: `122bd8924af34b4bf3c757b37590137ffe3655c9`.
- HEAD auditado: `585925b4e7a626a4db9b1c4b9afce0101fff6db5`.
- `git diff --name-status 122bd892..585925b4` contém apenas documentação: `docs/reports/2026-11-30-p38-b-SHA256SUMS.txt`, `composition-matrix.md`, `consolidated-debug-candidate.md`, `provenance-manifest.md`, `reproduction.md`.
- Nenhum arquivo de produto/teste/build foi alterado após 122bd892.

### Metadados de build / rastreabilidade dos APKs
- `android/app/build.gradle` não injeta SHA git, dirty state, timestamp VCS ou BuildConfig de commit. Não há `vcsInfo`/`includeSourceContext`.
- Inspeção dos APKs existentes: sem strings de SHA git embutidas nos dex (`122bd892/585925b4/ea4b2f04/3d0de2dc/GIT_SHA/BUILD_SHA` não encontrados).
- `aapt2 dump badging`: `com.bettertalker.app.debug`, `versionCode=84`, `versionName=6.1.1-beta.3-debug`.
- Assinatura debug (apksigner v2): Signer #1 `C=US, O=Android, CN=Android Debug`, SHA-256 cert `1389b756e137d59de009375ba366e0bc41318fbca5cf1d427adc39246dfd62a8`.
- Conclusão: os APKs gerados em 122bd892 são rastreáveis e adequados para o HEAD 585925b4, pois o delta é exclusivamente documental. **Não gerar novos APKs apenas para alterar SHA documental.**

### Identidade inequívoca para D/E
- **Candidato auditado (HEAD):** `585925b4e7a626a4db9b1c4b9afce0101fff6db5`
- **SHA de compilação/validação host:** `122bd8924af34b4bf3c757b37590137ffe3655c9`
- **PR:** https://github.com/guilhermemellojw/better-talker/pull/108 (Draft)
- **Branch:** `debug/p38-b-consolidated-candidate`
- **Worktree:** `/home/guilherme/btwork/qa-b2/p38-b-consolidated-debug`
- **Artefatos locais (absolutos):**
  - `/home/guilherme/btwork/qa-b2/p38-b-artifacts/app-publicApp-debug.apk` — SHA256 `ed0b3d95db4044c50eae5beadf1c998a65ee53bb9fb6b01e931941ebf34a4cac`
  - `/home/guilherme/btwork/qa-b2/p38-b-artifacts/app-publicApp-debug-androidTest.apk` — SHA256 `bfe134441a6042ec91f9931cf44399d47d4061892f60522cd286fdd5c8be5536`
  - `/home/guilherme/btwork/qa-b2/p38-b-artifacts/app-syncBeta-debug.apk` — SHA256 `d577adfdfded1ef227196dd36d0b6895276b0d9af29d9e91a8ddced98bc61d48`
  - `/home/guilherme/btwork/qa-b2/p38-b-artifacts/SHA256SUMS`
- **Assinatura debug:** Android Debug, cert SHA-256 `1389b756e137d59de009375ba366e0bc41318fbca5cf1d427adc39246dfd62a8`.

### Delta de versão 82 → 84 vs main (sem bump nesta missão)
- `origin/main`: publicApp `versionCode 82` / `6.1.1-beta.1`, syncBeta `81` / `6.1.0-syncbeta`.
- Candidato: publicApp `versionCode 84` / `6.1.1-beta.3`, syncBeta `81` / `6.1.0-syncbeta`.
- Delta herdado da linhagem já integrada em PR106: beta.2 (83) e beta.3 (84), commits de release presentes na ancestralidade (`c62520cd`/linhagem beta.2, `134ed8b5` beta.3). **Nenhum bump realizado na P38-B/P39-B.** O delta é pré-existente ao candidato consolidado e deve ser tratado pela coordenação de release, não por esta missão.

### releaseInstrumentation
- `releaseInstrumentation` permanece **opt-in** (`-PreleaseInstrumentation=true`, default ausente/false). Sem opt-in, `testBuildType` permanece `debug`.
- Com opt-in: apenas `testBuildType 'release'` e, se segredo disponível, assinatura do test APK com chave release para homologação; `debuggable` do release permanece `false`; sem flags/runtime/BuildConfig/exported activities adicionados. `ProviderSource` fake restrito a source sets de teste.
- **Não modifica segurança/composição da release padrão**.

### Parecer de prontidão
- **Prontidão para encaminhamento a D e E: GO**, com ressalvas já registradas: P36-A aguarda QA independente D (identidade formal recebida); P21.1 autorizado para homologação debug com aprovação funcional condicionada a E/D.
- **Sem novos commits produtivos**, sem rebase/force-push/merge/bump/release/ADB/chave real/chamadas pagas.
- Candidato preservado para E e D.
