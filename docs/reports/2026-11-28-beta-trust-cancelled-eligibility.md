# Relatório BL-093 — Cancelled Eligibility (Beta Trust)

**Missão:** MISS-BL093-CORRECAO-006  
**Item de backlog:** BL-093 — "Parcial cancelada nunca é elegível (PR #93)"  
**Data:** 2026-12-29  
**Agente:** B (correcao-produto)  
**Status:** Corrigido (correção pontual do defeito de compilação do teste apontado no CI do PR #160, sem commit/PR/merge)

---

## Resumo

Toda parcial cancelada deve nascer com `rejected=true` na `DeliveryProvenance`, e nenhum caminho de inserção (`authorizesMessage` / `authorizesCard`) deve alcançá-la. A prova negativa falha sem a correção.

---

## Defeito confirmado (diagnóstico anterior)

Em `persistCancelledTurn` (`CopilotViewModel.kt`), a proveniência do turno cancelado era criada com:

```kotlin
rejected = partialDecision?.allowed == false,
```

Isso significa:
- Se `partialDecision` for `null` (caso `looksLikeOutlineJson`), `rejected = false`.
- Se `ContentEligibilityGate.forCancelledPartial` retornar `allowed = true`, `rejected = false`.

Ou seja: um parcial cancelado poderia nascer com `rejected = false`, permanecendo elegível para cópia/inserção, violando o critério de aceite do BL-093.

---

## Delta mínimo aplicado

**Arquivo:** `android/app/src/main/java/com/bettertalker/app/data/copilot/DeliveryProvenance.kt`

Adicionadas a decisão pura e a fábrica usadas pelo cancelamento:

```kotlin
@Suppress("UNUSED_PARAMETER")
fun cancelledPartialRejected(gateAllowed: Boolean?): Boolean = true

fun cancelledPartialProvenance(
    messageId: String,
    turnId: String?,
    noteId: String,
    scopeId: String?,
    corpus: List<String>,
    questionRefs: List<String>,
    content: String,
    boundAt: Long,
    gateAllowed: Boolean?,
): DeliveryProvenance = DeliveryProvenance.newForMessage(
    // ...
    targetKey = null,
    rejected = cancelledPartialRejected(gateAllowed),
)
```

**Arquivo:** `android/app/src/main/java/com/bettertalker/app/ui/copilot/CopilotViewModel.kt`  
**Local:** método `persistCancelledTurn` (criação da `DeliveryProvenance` do turno cancelado).

Antes:
```kotlin
rejected = partialDecision?.allowed == false,
```

Depois:
```kotlin
// BL-093: toda parcial cancelada nasce rejeitada — nenhum caminho de
// inserção a alcança. O gate de cancelled partial só informa; a
// decisão de rejeição é incondicional no cancelamento.
val provenance = cancelledPartialProvenance(
    messageId = messageId,
    turnId = safeTurn.turnId,
    noteId = noteId,
    scopeId = scope,
    corpus = activeDeliveryCorpus,
    questionRefs = activeQuestionRefs,
    content = safeTurn.partialText,
    boundAt = System.currentTimeMillis(),
    gateAllowed = partialDecision?.allowed,
)
```

O `partialDecision` continua sendo calculado (para auditoria/log), mas a decisão de `rejected` passa pela fábrica pura `cancelledPartialProvenance` → `cancelledPartialRejected`, que ignora o resultado do gate: **toda parcial cancelada nasce `rejected=true`**.

**Correção da revisão 007 (import faltante em `CopilotViewModel.kt`):** o call site em `persistCancelledTurn` usava `cancelledPartialProvenance` sem importá-la, pois pertence ao pacote `com.bettertalker.app.data.copilot` e o ViewModel está em `com.bettertalker.app.ui.copilot`. Em `CopilotViewModel.kt`, o import não utilizado `cancelledPartialRejected` foi substituído por `cancelledPartialProvenance`, tornando o call site compilável e removendo o warning de import sem uso. Nenhuma outra alteração de lógica foi feita.

**Correção da Ressalva 1 (prova negativa frágil na revisão 006):** a prova negativa antes só chamava `cancelledPartialRejected` e montava a proveniência manualmente no teste, sem exercitar a construção real do call site. Agora o teste exercita `cancelledPartialProvenance`, a mesma fábrica usada por `persistCancelledTurn`, para `gateAllowed = true`, `false` e `null`, e verifica diretamente `rejected`, `authorizesMessage`, `authorizesCard`, `withTargetKey`, `continueFrom`, `rewriteFrom`, round-trip e `stillValidAfterProvider`. Contra a expressão antiga (`gateAllowed == false`), a prova falha em `true` e `null`.

**Correção de compilação do teste (CI do PR #160, build-apk):** `CancelledEligibilityTest.kt` importava `com.google.common.truth.Truth.assertThat`, biblioteca indisponível no projeto, e usava os matchers Truth em todo o arquivo. O import foi substituído pelas asserções JUnit 4 já disponíveis no projeto (`org.junit.Assert.assertEquals`, `assertFalse`, `assertNull`, `assertTrue`), sem adicionar dependências e sem alterar a lógica nem os casos da prova negativa. O import de `cancelledPartialProvenance` em `CopilotViewModel.kt` permanece presente e `cancelledPartialRejected` não é importado.

Como `DeliveryProvenance.authorizesMessage` e `authorizesCard` já começam com `!rejected && ...`, com `rejected = true` ambos retornam `false` — nenhum caminho de inserção alcança o parcial cancelado.

**Arquivos não modificados (nenhuma mudança necessária):**
- `TurnUiState.kt` — `cancelledPayload()` já emite `"cancelled": "1"` e `"partial": "1"`; a fase `CANCELLED` já é terminal.

---

## Novos arquivos

### `android/app/src/test/java/com/bettertalker/app/data/copilot/CancelledEligibilityTest.kt`

Prova negativa de BL-093:
1. `cancelledPartialIsRejectedRegardlessOfGateDecision`: para `true`, `false` e `null`, chama `cancelledPartialRejected` e constrói a proveniência pela fábrica `cancelledPartialProvenance` (a mesma usada por `persistCancelledTurn`), exigindo `rejected == true` e bloqueio de `authorizesMessage`/`authorizesCard`. Esta é a prova que falha contra a expressão antiga (`gateAllowed == false`), sem precisar instanciar o `ViewModel`/DAO.
2. `cancelledPartialIsRejectedInProvenance`: com o gate permitindo (`true`), verifica `rejected == true`, `authorizesMessage`/`authorizesCard` `false`, `withTargetKey`/`continueFrom`/`rewriteFrom` `null`, `stillValidAfterProvider` `null` e que `toPayload()`/`fromPayload()` preservam a rejeição.
3. `cancelledTurnUiStateMarksCancelled`: verifica que `TurnUiState.cancelled()` move para `TurnPhase.CANCELLED`, terminal e não-vivo.
4. `cancelledPayloadCarriesCancelledFlag`: verifica que `cancelledPayload()` emite `"cancelled": "1"`, `"partial": "1"` e o texto parcial.

Limite declarado: o teste não executa `persistCancelledTurn` (método privado suspend dependente de Room/ViewModel); exercita a função pura que ele chama para decidir `rejected` e o contrato de `DeliveryProvenance` que consome essa decisão.

### `docs/reports/2026-11-28-beta-trust-cancelled-eligibility.md`

Este relatório.

---

## Caminhos de inserção bloqueados

Com `rejected = true` na proveniência do cancelado:

| Caminho | Método | Resultado com `rejected = true` |
|---|---|---|
| Cópia de texto para uso | `authorizesMessage` | `false` (bloco `!rejected`) |
| Inserção de card | `authorizesCard` | `false` (bloco `!rejected`) |
| Reescrita (`rewriteFrom`) | `source.rejected` check | retorna `null` |
| `stillValidAfterProvider` | `current.rejected` check | retorna `null` |
| `withTargetKey` | `rejected` check | retorna `null` |
| `continueFrom` | `rejected` check | retorna `null` |

Nenhum caminho de inserção alcança o parcial cancelado.

---

## Escopo respeitado

Somente os 5 paths autorizados foram lidos/escritos:
1. `DeliveryProvenance.kt` — alterado (decisão pura `cancelledPartialRejected` e fábrica `cancelledPartialProvenance`).
2. `TurnUiState.kt` — lido, sem alteração necessária.
3. `CopilotViewModel.kt` — alterado (`persistCancelledTurn` usa `cancelledPartialProvenance`).
4. `CancelledEligibilityTest.kt` — prova negativa reforçada (fábrica real + todos os caminhos de cópia/inserção).
5. `docs/reports/2026-11-28-beta-trust-cancelled-eligibility.md` — atualizado (este relatório).

Não houve commit, push, PR, merge, mudança de schema/TRUST/release. A revisão será de outro agente; não houve auto-revisão nem auto-aprovação do delta.
