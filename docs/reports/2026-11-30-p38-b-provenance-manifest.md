# P38-B — Manifesto de proveniência

## Identidade do candidato

- **Branch:** `debug/p38-b-consolidated-candidate`
- **HEAD auditado do candidato:** `585925b4e7a626a4db9b1c4b9afce0101fff6db5` (build/validação host executados em `122bd8924af34b4bf3c757b37590137ffe3655c9`; delta HEAD-final apenas documental)
- **Repositório:** `https://github.com/guilhermemellojw/better-talker.git`
- **Worktree de integração:** `/home/guilherme/btwork/qa-b2/p38-b-consolidated-debug`
- **Data de geração:** 2026-11-30

## Bases imutáveis preservadas

| Referência | SHA | Papel |
|---|---|---|
| PR #106 head | `c1e2243bf87220c48efa6236597ed752907849d3` | Base principal do candidato |
| Main observada | `bb8872aa3b815ca76b4bb4b49f858ec5294fa01e` | Main incorporada por merge |
| Merge-base PR106/main | `de3f8f48179aaf501304bc8a7b3ad6490ed095ca` | Ponto de divergência reconfirmado |
| PR #107 head (P36-A) | `a86d94d9c599c0b91776daba6fe7bae1150005a7` | Fonte cherry-picked; **pendente identidade formal/QA D** |
| PR #102 head (P21.1) | `ecfbda0548dfc80175c0b5fe172ca8395ed191b3` | Fonte cherry-picked; **pendente aprovação formal** |

## Commits adicionados pelo candidato (sobre PR106)

| Commit candidato | Mensagem | Origem | Status de homologação |
|---|---|---|---|
| `6fbd8b38` | Merge remote-tracking branch 'origin/main' into debug/p38-b-consolidated-candidate | merge de `origin/main` (`bb8872aa`) | Compatível; docs/ops |
| `7a40b25e` | fix(stage): preserve action labels in landscape `(cherry picked from commit a86d94d9...)` | PR #107 / P36-A | **Pendente identidade formal e QA independente (D)** |
| `122bd892` | DEBUG-FIRST/P21.1: referente persistido e join no teardown `(cherry picked from commit ecfbda05...)` | PR #102 / P21.1 | **Pendente aprovação formal** |

## Artefatos gerados

| Artefato | Caminho | SHA256 |
|---|---|---|
| publicApp debug APK | `/home/guilherme/btwork/qa-b2/p38-b-artifacts/app-publicApp-debug.apk` | `ed0b3d95db4044c50eae5beadf1c998a65ee53bb9fb6b01e931941ebf34a4cac` |
| publicApp debug androidTest APK | `/home/guilherme/btwork/qa-b2/p38-b-artifacts/app-publicApp-debug-androidTest.apk` | `bfe134441a6042ec91f9931cf44399d47d4061892f60522cd286fdd5c8be5536` |
| syncBeta debug APK | `/home/guilherme/btwork/qa-b2/p38-b-artifacts/app-syncBeta-debug.apk` | `d577adfdfded1ef227196dd36d0b6895276b0d9af29d9e91a8ddced98bc61d48` |
| SHA256SUMS | `/home/guilherme/btwork/qa-b2/p38-b-artifacts/SHA256SUMS` | arquivo de checksums |

## Comandos de validação executados

- `./gradlew :app:testPublicAppDebugUnitTest ...` — BUILD SUCCESSFUL, 4752 tests, 0 failures, 0 errors, 3 skipped.
- `./gradlew :app:lintPublicAppDebug ...` — BUILD SUCCESSFUL.
- `./gradlew :app:assemblePublicAppDebug :app:assemblePublicAppDebugAndroidTest ...` — BUILD SUCCESSFUL.
- `./gradlew :app:assembleSyncBetaDebug ...` — BUILD SUCCESSFUL.

## Limites observados

- Sem merge na main.
- Sem merge de PRs originais.
- Sem force-push.
- Sem ADB/validação física neste passo.
- Sem alterações funcionais fora das correções integradas.
- Sem build release, assinatura, bump, tag, publicação, chave real ou chamadas pagas.
- Sem ativação de coordenação automatizada.
