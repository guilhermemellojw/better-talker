# MENTOR-EFFICIENCY/P2 — Antes/Depois (atualizado P2.1)

## Esclarecimento do 0/2 do P1
- O P1 comparou a estratégia produtiva atual (RollingSummary derivado do histórico de chat) com uma estratégia seletiva que injetava DecisionRecords elegíveis.
- As 2 decisões relevantes existiam como DecisionRecord no domínio, mas **não estavam nos turnos de chat** e **não eram consultadas/injetadas pelo caminho produtivo**.
- Portanto, 0/2 no braço "atual" reflete um **gap produtivo real** (DecisionMemory elegível não integrado ao prompt), não apenas artefato de benchmark. O benchmark modelou o comportamento produtivo fielmente.
- `DecisionRecord.isEligibleForPromptMemory()` existe no domínio, mas o código declarava que não integrava prompts nesta fase.

## Comparativo antes/depois (P2, benchmark sintético)
| Cenário | total | tokens~ | system | user | memory | decisionMemory | sources | history | relevantes | removida | vazamento nota/seção | factual | pedagógico |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| antes (produtivo atual) | 11851 | 2963 | 8342 | 3507 | 199 | 0 | 2186 | 1360 | 0/2 | false | false/false | true | true |
| depois (P2 seletivo) | 12143 | 3036 | 8634 | 3507 | 199 | 290 | 2186 | 1360 | 2/2 | false | false/false | true | true |

- Delta: **+292 chars (~73 tokens proxy)**. Recuperação de decisões relevantes: **0/2 -> 2/2**.
- `chars/4` é proxy; **não é consumo real do provedor/modelo**. Não mede qualidade semântica de LLM.

## P2.1 — Memory Context Safety (delta focal)
Baseline: `d6c5f2a6606c9e602464ac91871a3c01df27a9b3` (PR #113).

Correções/verificações aplicadas:
- **Arquitetura canônica:** seleção usa apenas `DecisionRecord.isEligibleForPromptMemory()` e `DecisionMemoryRepository` (ledger) como fonte; sem memória paralela. Comparado com #109 (`DecisionPromptMemory` 1C.2.2B0): semânticas de segurança alinhadas (foco nulo => NOTE only, orçamento total, dedupe conservador, fail-open, CancellationException). Nome/API ainda difere do #109 consolidado; reconciliação explícita será necessária no merge/consolidação.
- **Separação de contexto:** bloco rotulado como "memória de usuário; não é evidência factual"; não incluído no corpus de evidência do verificador (`evidenceStableContextBlock` mantém exclusão de memória/abordagem).
- **Foco nulo/incompatível:** não assume whole-note. `wholeNote` só quando `FocusMode.WHOLE` explícito. Em SECTION sem foco resolvido/incompatível, seleciona apenas NOTE (sem vazamento de seção).
- **Troca de nota/seção durante leitura assíncrona:** `selectiveDecisionMemoryBlock` captura expectedNoteId/focus/wholeNote, revalida após leitura async; em divergência retorna null (fail-open).
- **Removidas/substituídas/conflitantes:** removidas/substituídas/órfãs/pending excluídas pela elegibilidade existente. Dedupe conservador por escopo+seção+texto normalizado (mantém mais recente) para evitar duplicação/conflito textual idêntico. Sem mudança de regra de elegibilidade.
- **Orçamento efetivo:** budget total inclui header+itens; seleção só inclui candidato quando bloco renderizado completo cabe no orçamento. Budget pequeno demais => vazio (sem header parcial).
- **CancellationException e logs:** `CancellationException` propagada no loader e no VM; falhas de leitura são fail-open. Log debug contém apenas tamanhos de blocos, sem conteúdo privado/decisões.

## Validação
```bash
cd android
./gradlew :app:testPublicAppDebugUnitTest \
  --tests com.bettertalker.app.data.copilot.DecisionPromptMemoryTest \
  --tests com.bettertalker.app.data.copilot.PromptBlockMetricsTest \
  --tests com.bettertalker.app.data.copilot.MentorContextEfficiencyP2BenchmarkTest
```
Resultado: **BUILD SUCCESSFUL**, 13 testes, 0 falhas.

## Limitações
- Benchmark sintético; não mede qualidade semântica de LLM.
- `chars/4` é proxy, não consumo real do provedor.
- A integração produtiva no VM é aditiva e fail-open; revalidação assíncrona reduz risco de troca de contexto, mas não substitui testes instrumentados end-to-end.
- A API `DecisionPromptMemory` da P2 difere da `DecisionPromptMemory` 1C.2.2B0 do #109; alinhar na consolidação.
