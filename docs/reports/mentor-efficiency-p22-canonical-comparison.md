# MENTOR-EFFICIENCY/P2.2 — Comparação canônica #109 vs #113

## Baselines
- **#109 canônico:** `c1fa4fc6c7541f43420da48e6e22b68264db152a` (PR #109, candidato consolidado)
- **#113 experimental:** `d61921639a6785c2fc3a9589ce193ba5bf64020a` (PR #113, draft)
- Worktree experimental: `/tmp/opencode/bt-mentor-p22` (baseada em #109; nenhuma alteração aplicada ao PR #109)

## 1) Benchmark sobre memória canônica #109

Executado na worktree #109 com benchmark adaptado à API canônica (`DecisionPromptMemory.build/loadDecisionPromptMemory`, `DecisionPromptMemoryResult`):

```bash
cd /tmp/opencode/bt-mentor-p22/android
./gradlew :app:testPublicAppDebugUnitTest \
  --tests com.bettertalker.app.data.copilot.MentorContextEfficiencyP22CanonicalBenchmarkTest
```

Resultado: **BUILD SUCCESSFUL**.

| Cenário | total | tokens~ | decisionChars | included | omitted | stale | suppressLegacy | relevantes | removida | vazamento nota/seção | factual | pedagógico |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| antes (sem memória canônica) | 12067 | 3017 | 0 | 0 | 0 | 0 | false | 0/2 | false | false/false | true | true |
| depois (#109 canônico) | 12507 | 3127 | 438 | 3 | 0 | 1 | true | 2/2 | false | false/false | true | true |

- Delta: +440 chars (~110 tokens proxy). **Proxy, não consumo real. Não mede qualidade semântica de LLM.**
- Recuperação: 0/2 -> 2/2. Sem removida/substituída, sem vazamento nota/seção, factual/pedagógico preservados.
- Sinais canônicos: `available=true`, `suppressLegacyApproach=true`, `staleCount=1`, application state exposto.

## 2) Comparação #109 canônico vs #113

| Dimensão | #109 canônico | #113 P2/P2.1 | Veredito |
|---|---|---|---|
| Arquitetura | `DecisionPromptMemory` 1C.2.2B0 + `DecisionPromptMemoryResult` + `loadDecisionPromptMemory` integrado no `CopilotViewModel` | `DecisionPromptMemory`/`loadSelectiveDecisionPromptMemory` próprio, API diferente, integração aditiva paralela | **#109 é a arquitetura madura; #113 duplica** |
| Recuperação relevantes | 2/2 (benchmark canônico) | 2/2 (benchmark P2) | Equivalente no objetivo; #109 já entrega |
| Orçamento | Total renderizado <= `maxChars` (MAX_CHAT_CHARS=1400) | Total renderizado <= budget (DEFAULT 900), efetivo no P2.1 | Ambos efetivos; #109 mais integrado e com budget maior padrão |
| Isolamento | wholeNote => NOTE+all sections; focus => NOTE+focus; sem foco e não whole => NOTE only | P2.1 corrigiu para mesmo comportamento seguro | Equivalente após P2.1 |
| Removidas/substituídas/órfãs/pending | Excluídas por `isEligibleForPromptMemory()` | Idem | Equivalente |
| Application state | Renderiza estado de aplicação (NOT_APPLIED/APPLIED/STALE), conta stale | Não expõe application state | **#109 superior** |
| Supressão legado | `suppressLegacyApproach` quando ledger tem registros/disponibilidade | Não integra suppressLegacyApproach | **#109 superior** |
| Falha de leitura | `unavailable()` + supressão conservadora do legado; CancellationException propaga | fail-open retorna null; CancellationException propaga | #109 mais conservador/integrado |
| Dedupe | Conservador por escopo+seção+texto normalizado, mantém mais recente | P2.1 adicionou dedupe similar | Equivalente |
| Async note/section change | Carga por turno em variável local; menor janela | P2.1 revalida após leitura async e retorna null em divergência | **P2.1 tem defesa adicional pequena** (não comprovada como bug em #109) |
| Observabilidade por bloco | Não possui `PromptBlockMetrics` | `PromptBlockMetrics` (chars por bloco, proxy tokens) | **Ganho novo comprovado e reaproveitável do #113** |
| Testes | Cobertura canônica existente em #109 | PromptBlockMetricsTest + benchmark adaptável | Reaproveitar complementares |

## 3) Ganhos novos comprovados (reaproveitáveis)

1. **`PromptBlockMetrics`** + `PromptBlockMetricsTest`: utilitário observacional local por bloco (chars/tokens proxy), sem alteração de prompt/comportamento. Não conflita com #109. **Reaproveitar.**
2. **Benchmark comparativo adaptado à API canônica** (`MentorContextEfficiencyP22CanonicalBenchmarkTest`): evidência reproduzível de recuperação/orçamento/isolamento/application/suppressLegacy sobre #109. **Reaproveitar como teste/evidência.**
3. **Defesa async revalidação foco/nota após leitura** (P2.1): ganho defensivo pequeno. #109 carrega por turno; risco é baixo. Pode ser considerado como hardening compatível se comprovada janela real, mas **não bloquear #109** por isso.

## 4) Não reaproveitar / superseder

- **Não reaproveitar** `DecisionPromptMemory` do #113 nem sua API (`selectForPrompt/renderBlock/loadSelectiveDecisionPromptMemory`) — conflita/duplica a arquitetura canônica 1C.2.2B0 do #109.
- **Não reaproveitar** a integração VM do #113 que injeta bloco paralelo — #109 já integra `loadDecisionPromptMemory` com `suppressLegacyApproach` e pontos produtivos.
- **Superseder #113 como proposta de arquitetura de memória.** Manter #113 apenas como histórico de experimento/benchmark; o reaproveitamento útil deve ser extraído como delta mínimo compatível com #109.

## 5) Delta mínimo compatível com #109 (proposta)

Sem alterar #109 neste PR; delta proposto para aplicação futura compatível com canônico:

- Adicionar `PromptBlockMetrics.kt` (observacional).
- Adicionar `PromptBlockMetricsTest.kt`.
- Adicionar `MentorContextEfficiencyP22CanonicalBenchmarkTest.kt` (adaptado à API canônica #109).
- Opcional, se desejado: hardening de revalidação nota/foco pós-leitura async no `loadDecisionPromptMemory`/chamador, somente com prova de janela e sem mudar contrato.

## 6) Recomendação

**Supersessão arquitetural do #113 pelo #109**, com **reaproveitamento pontual** de `PromptBlockMetrics` e benchmark canônico. Não abrir outra arquitetura de memória. Não alterar #109.

## Reprodução
```bash
# baseline #109
cd /tmp/opencode/bt-mentor-p22/android
./gradlew :app:testPublicAppDebugUnitTest \
  --tests com.bettertalker.app.data.copilot.PromptBlockMetricsTest \
  --tests com.bettertalker.app.data.copilot.MentorContextEfficiencyP22CanonicalBenchmarkTest
```
