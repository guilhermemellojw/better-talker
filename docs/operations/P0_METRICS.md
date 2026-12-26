# Métricas dos cortes P0 — automação dos agentes (P54)

Baseline registrado em 26/12/2026 (missão M2), antes do corte de contexto
(M3/M4). Objetivo: medir o ganho dos cortes P0 com números, não achismo —
sem telemetria nova, sem dashboard, sem script. Se a medição virar projeto,
ela vira o próximo vazamento.

## Método de medição

Três números por missão, coletados nas próprias missões reais:

| Métrica | Como medir |
|---|---|
| **Tokens de recuperação/missão** | Somar os bytes dos docs de leitura obrigatória da sessão ÷ 4 ≈ tokens. Para o supervisor S: os 5 docs do manifesto. Para A–E: a lista do handoff. Registrar também os tokens totais da sessão quando o host expuser. |
| **Chamadas de recuperação** | Contar as chamadas de leitura de contexto antes da primeira ação útil da missão (páginas do manifesto, reads de docs). Contagem manual no relatório da missão. |
| **Execuções de CI por PR** | Na aba Actions (ou `gh run list --branch <branch>`): contar runs por workflow por SHA. |

## Baseline (antes dos cortes)

Medido no clone na main `797f04f` e no GitHub, em 26/12/2026:

| Item | Baseline |
|---|---|
| Supervisor S — docs de governança relidos por retomada | 5 docs, **107 KB, ~27 mil tokens** |
| Supervisor S — tamanho da página de recuperação | **16 linhas** (`CONTEXT_PAGE_MAX_LINES`, `coord_checkpoint.py:43`) |
| Supervisor S — chamadas de recuperação por retomada | **~55 chamadas** sequenciais antes de raciocinar |
| Agentes A–E — leitura obrigatória por retomada | **~144 KB, ~36 mil tokens** (o revisor paga de novo) |
| CI antes da M1 — `coord-python` | **2× por SHA** em PR (push + pull_request; evidência: PR #119, duas execuções success) |
| CI antes da M1 — `android-build` | **2× por SHA** em PR (push em todas as branches + pull_request) |

## Medição da M1 (corte de CI)

PR #120, commit `5f86e6cc`, conferido em 26/12/2026 às 11:16 (America/Sao_Paulo)
via check runs do GitHub: **4 checks, um de cada** — sem duplicata por SHA.

| Check | Estado na conferência |
|---|---|
| `coord-python` | concluído — **failure** (causa a investigar fora da M2) |
| `host-only` | em andamento |
| `build-apk` | em andamento |
| Cross-UID descartável (manual, SHA certificado) | concluído — skipped (esperado: é manual) |

Atualizar esta tabela com o resultado final quando os checks concluírem.

## Registro de missões

Uma linha por missão medida:

| Data | Missão | Agente | Tokens de recuperação | Chamadas de recuperação | Runs de CI por SHA | Tempo até primeira ação útil |
|---|---|---|---|---|---|---|
| 2026-12-26 | M1 — CI enxuto (PR #120) | coordenação | — | — | 1× por workflow (4 checks, sem duplicata) | — |

## Antes/depois (preencher na M5)

| Métrica | Antes (baseline) | Depois (M5) | Ganho |
|---|---|---|---|
| Tokens de recuperação — supervisor S | ~27 mil | | |
| Tokens de recuperação — agentes A–E | ~36 mil | | |
| Chamadas de recuperação — supervisor S | ~55 | | |
| Runs de CI por SHA — `coord-python` | 2× | 1× (M1, PR #120) | −50% |
| Runs de CI por SHA — `android-build` | 2× | 1× (M1, PR #120) | −50% |
