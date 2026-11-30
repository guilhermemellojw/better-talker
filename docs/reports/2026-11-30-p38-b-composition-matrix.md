# P38-B — Matriz de composição do candidato debug consolidado

**Data:** 2026-11-30  
**Branch:** `debug/p38-b-consolidated-candidate`  
**HEAD auditado do candidato:** `585925b4e7a626a4db9b1c4b9afce0101fff6db5` (build/validação host executados em `122bd8924af34b4bf3c757b37590137ffe3655c9`; delta HEAD-final apenas documental)  
**Base de integração:** PR #106 head `c1e2243bf87220c48efa6236597ed752907849d3` + merge `origin/main` `bb8872aa3b815ca76b4bb4b49f858ec5294fa01e`

## Estado reconfirmado (antes de iniciar)

| Item | Valor esperado | Valor observado | Status |
|---|---|---:|---|
| PR #106 head | `c1e2243bf87220c48efa6236597ed752907849d3` | `c1e2243bf87220c48efa6236597ed752907849d3` | OK |
| Main observada | `bb8872aa3b815ca76b4bb4b49f858ec5294fa01e` | `bb8872aa3b815ca76b4bb4b49f858ec5294fa01e` | OK |
| Merge-base | `de3f8f48179aaf501304bc8a7b3ad6490ed095ca` | `de3f8f48179aaf501304bc8a7b3ad6490ed095ca` | OK |
| Ahead/behind (main...PR106) | 33 / 2 | 33 / 2 | OK |
| Arquivos alterados | 64 | 64 | OK |
| PR #106 | Draft, mergeável | Draft, MERGEABLE, CLEAN | OK |

## Matriz de PRs investigados

| PR | Título | Base | Head | Estado | Classificação | Evidência / observação |
|---:|---|---|---|---|---|---|
| #89 | test(physical): instrumentação P9 — Room, CAS e ViewModel (Draft) | `feat/beta-integration-p4` | `42bd9726a228` | OPEN Draft | **Substituído por correção posterior** | 0/2 commits em PR106. PR106 inclui linhagem P9/P9.1 distinta (`526bbf43...8e0c28f5`, `d56d7a34`, etc.) que cobre o mesmo escopo de instrumentação com evolução posterior. Não reaplicar. |
| #90 | BETA-TESTABILITY/P10 — provider injection para testes instrumentados | `main` | `a016cdfd4387` | OPEN Draft | **Já incorporado por ancestralidade** | Commit `a016cdfd` presente em PR106. |
| #91 | test(physical): P9.1 — ProviderSource, AI-09 e CAS (Draft) | `feat/beta-testability-provider-injection` | `e53c89136dbd` | OPEN Draft | **Parcialmente incorporado por ancestralidade** | 8/9 commits em PR106. Faltante: `e53c8913` (docs: distingue bloqueio P8-4/P8-5/P8-6 do GAP, 2 arquivos docs). Baixo risco, docs-only; não integrado neste candidato por não ser correção de produto/testabilidade. |
| #92 | BETA-TESTABILITY/P10.1 — instrumentação sobre release | `main` | `d993e49bf596` | OPEN Draft | **Já incorporado por patch equivalente** | `a016cdfd` em PR106; `d993e49b` patch-id idêntico a `83469602` em PR106 (`39ff25bc...`). |
| #93 | BETA-TRUST/P10.2 — cancelada nunca é elegível | `feat/beta-testability-release-instrumentation` | `2cbc8d7625e7` | OPEN Draft | **Já incorporado por patch equivalente** | Patch-id de `2cbc8d76` idêntico a `6c77dbbd` em PR106 (`f865c288...`). |
| #94 | BETA-RELEASE/P10.2 — P101 update integrity (Draft) | `test/beta-physical-p91-provider-instrumentation` | `d8b769470e13` | OPEN Draft | **Já incorporado por ancestralidade** | 3/3 commits em PR106 (`83469602`, `338d1f5f`, `d8b76947`). |
| #95 | BETA-QA/P14 — fix dos 4 testes físicos | `release/beta-83-final` | `02491822cbf5` | OPEN Draft | **Já incorporado por ancestralidade** | Commit `02491822` em PR106. |
| #96 | BETA-TRUST/P16 — elegibilidade de card e referente AI-09 | `fix/physical-tests-p14` | `943458986b65` | OPEN Draft | **Já incorporado por ancestralidade** | Commit `94345898` em PR106. |
| #97 | BETA-UX/P17 — Abrir conversa na Biblioteca (P16-D2) | `fix/physical-tests-p14` | `f8f067c45d4f` | OPEN Draft | **Já incorporado por patch equivalente** | Todos 4 commits têm patch-id correspondente em PR106: `7c5b33a1==a93aa256`, `c13ddbc6==dac9f2b0`, `b5912c5f==645723ae`, `f8f067c4==70c311dd`. |
| #98 | BETA-LOCAL/P17 (J05/F8) — leitura bíblica determinística no Assistente global | `fix/physical-tests-p14` | `fea86e094446` | OPEN Draft | **Já incorporado por patch equivalente** | Patch-id de `fea86e09` idêntico a `41b42d86` em PR106 (`00106408...`). |
| #99 | docs: oficializar DEBUG FIRST e homologação release consolidada (D-010) | `main` | `3d11090c43de` | OPEN (não draft) | **Fora de escopo (docs/política)** | Não é correção de produto/testabilidade. Não incluído no candidato. Pode ser avaliado separadamente. |
| #100 | DEBUG-FIRST/P21 — STALE e referente AI-09 | `prep/debug-first-integration` | `772458b9bbae` | MERGED (prep/debug-first-integration) | **Já incorporado por ancestralidade** | Commits `66edb461`, `772458b9` e merge `ef13181f` presentes em PR106. |
| #101 | BETA-LOCAL/P21 (P20-D1) — leitura bíblica contextual não depende de esboço | `prep/beta-3-combined` | `7ec59bdfd211` | OPEN Draft | **Já incorporado por ancestralidade** | Commit `7ec59bdf` presente em PR106. |
| #102 | DEBUG-FIRST/P21.1 — referente persistido e teardown | `prep/debug-first-integration` | `ecfbda0548df` | OPEN Draft | **Pendente de aprovação; integrado neste candidato como correção de continuidade P21** | Não estava em PR106. Cherry-pick limpo (`122bd892`) aplicado no candidato. PR aberto como Draft; aprovação formal não confirmada nesta missão. Requer validação QA/auditoria. |
| #106 | DEBUG-FIRST/P36-C — mensagem coerente quando provider indisponível (P35-D2) | `main` | `c1e2243bf872` | OPEN Draft | **Base do candidato** | Usado como base de integração. Contém 33 commits incluindo correções P9/P10/P14/P16/P17/P21/P26/P31/P33/P36-C e artefatos de beta/testabilidade. |
| #107 | DEBUG-FIRST/P36-A — rótulos do Palco completos em landscape | `fix/deterministic-bible-read-p31` | `a86d94d9c599` | OPEN Draft | **Identidade de P36-A candidata; integrado como pendente de QA independente** | Cherry-pick limpo (`7a40b25e`). Missão autoriza inclusão como pendente de QA independente, desde que explicitamente registrado. **Não homologado** antes do parecer D. |

## Commits exclusivos da main observada

| Commit | Mensagem | Classificação | Ação |
|---|---|---|---|
| `4f3f1931` | docs(ops): habilita dispatch P9 na main e registra handoff P9.8 | Compatível, docs/ops | Incorporado via merge `origin/main` (merge commit `6fbd8b38`). |
| `bb8872aa` | COORD-OPS/P9.8: register manual disposable pilot workflow (#103) | Compatível, docs/ops | Incorporado via merge `origin/main` (merge commit `6fbd8b38`). |

## Outros itens observados (sem integração)

| Item | Observação | Classificação |
|---|---|---|
| PR #103 | Mergeado na main como `bb8872aa` | Já incorporado por ancestralidade na main; trazido pelo merge da main. |
| PR #99 docs D-010 | Aberto, não-draft | Fora de escopo (política/documentação). |
| e53c8913 (cauda PR91) | Docs clarificação P8-4/P8-5/P8-6 | Fora de escopo de produto/testabilidade; não integrado. |
| Coordenação automatizada / experimentos | Não inspecionados para integração | **Fora de escopo** por instrução explícita. |

## Conclusão da matriz

- Nenhum PR listado foi reaplicado cegamente.
- Patch-equivalências foram confirmadas por `git patch-id` quando o commit não estava por ancestralidade.
- O candidato consolidado inclui PR106 + main + PR107 (P36-A, pendente QA) + PR102 (P21.1, pendente aprovação). A inclusão de PR102 e PR107 está explicitamente sinalizada como não-homologada.
