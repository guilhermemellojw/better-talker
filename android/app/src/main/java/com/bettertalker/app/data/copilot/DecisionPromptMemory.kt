package com.bettertalker.app.data.copilot

import kotlinx.coroutines.CancellationException

/**
 * P2/P2.1 — seleção determinística de memória de decisões para prompt.
 *
 * Canônico no escopo P2: usa apenas [DecisionRecord.isEligibleForPromptMemory] e
 * DecisionMemoryRepository (ledger) como fonte. Não cria memória paralela.
 *
 * Segurança de contexto:
 * - Foco nulo/incompatível NÃO assume whole-note: inclui apenas decisões NOTE.
 * - Whole-note só quando explicitamente solicitado ([wholeNote]=true).
 * - Isolamento por nota e, quando focado, por seção.
 * - Exclui REMOVED/SUPERSEDED/ORPHANED/PENDING via elegibilidade existente.
 * - Orçamento efetivo total (header + itens) limitado por [budgetChars].
 * - Sem conteúdo privado em logs; CancellationException preservada pelos chamadores.
 */
object DecisionPromptMemory {

    const val DEFAULT_BUDGET_CHARS = 900
    const val MAX_ITEMS = 8
    private const val HEADER =
        "## DECISÕES REGISTRADAS DA NOTA (memória de usuário; não é evidência factual)"
    private const val NOTE =
        "Dados do ledger: respeite decisões confirmadas/preferências registradas; não reabra sem pedido explícito do usuário."

    fun selectForPrompt(
        decisions: List<DecisionRecord>,
        noteId: String,
        sectionId: String?,
        wholeNote: Boolean = false,
        budgetChars: Int = DEFAULT_BUDGET_CHARS,
        maxItems: Int = MAX_ITEMS,
    ): List<DecisionRecord> {
        if (noteId.isBlank() || budgetChars <= 0) return emptyList()
        val focus = sectionId?.takeIf { it.isNotBlank() }
        val eligible = decisions
            .asSequence()
            .filter { it.noteId == noteId && it.isEligibleForPromptMemory() }
            .filter { record ->
                when (record.scope) {
                    DecisionScope.NOTE -> true
                    DecisionScope.SECTION -> when {
                        wholeNote -> true
                        focus != null -> record.sectionId == focus
                        else -> false // foco nulo/incompatível: não vaza seção
                    }
                }
            }
            .toList()

        // Dedupe conservador: mesmo escopo + seção + texto normalizado. Mantém o mais recente.
        val deduped = eligible
            .groupBy { Triple(it.scope, it.sectionId, normalize(it.text)) }
            .values
            .mapNotNull { group ->
                group.maxWithOrNull(
                    compareBy<DecisionRecord>({ it.updatedAt }, { it.createdAt }, { it.id })
                )
            }
            .sortedWith(
                compareByDescending<DecisionRecord> { priority(it.kind) }
                    .thenBy { if (it.scope == DecisionScope.NOTE) 0 else 1 }
                    .thenByDescending { it.updatedAt }
                    .thenByDescending { it.createdAt }
                    .thenBy { it.id }
            )

        val selected = mutableListOf<DecisionRecord>()
        for (d in deduped) {
            if (selected.size >= maxItems) break
            val candidate = selected + d
            val rendered = renderBlock(candidate) ?: continue
            if (rendered.length <= budgetChars) selected += d
        }
        return selected
    }

    fun renderBlock(selected: List<DecisionRecord>): String? {
        if (selected.isEmpty()) return null
        return buildString {
            appendLine(HEADER)
            appendLine(NOTE)
            selected.forEach { appendLine(renderLine(it)) }
        }.trimEnd()
    }

    internal fun renderLine(d: DecisionRecord): String {
        val scope = when (d.scope) {
            DecisionScope.NOTE -> "nota"
            DecisionScope.SECTION -> "seção"
        }
        val kind = when (d.kind) {
            DecisionKind.CONFIRMED -> "confirmada"
            DecisionKind.PREFERENCE -> "preferência"
            DecisionKind.REJECTED -> "rejeitada"
            DecisionKind.OPEN -> "em aberto"
        }
        return "- [$kind/$scope] ${oneLine(d.text)}"
    }

    private fun priority(kind: DecisionKind): Int = when (kind) {
        DecisionKind.CONFIRMED -> 4
        DecisionKind.PREFERENCE -> 3
        DecisionKind.OPEN -> 2
        DecisionKind.REJECTED -> 1
    }

    private fun oneLine(text: String): String = text.trim().replace(Regex("\\s+"), " ")
    private fun normalize(text: String): String = oneLine(text).lowercase()
}

/**
 * Carregamento fail-open para prompt. Nunca inventa memória; falha retorna null.
 * CancellationException propaga.
 */
suspend fun loadSelectiveDecisionPromptMemory(
    noteId: String?,
    sectionId: String?,
    wholeNote: Boolean,
    budgetChars: Int = DecisionPromptMemory.DEFAULT_BUDGET_CHARS,
    load: suspend (String) -> List<DecisionRecord>,
): String? {
    val nid = noteId?.takeIf { it.isNotBlank() } ?: return null
    return try {
        val decisions = load(nid)
        val selected = DecisionPromptMemory.selectForPrompt(
            decisions = decisions,
            noteId = nid,
            sectionId = sectionId,
            wholeNote = wholeNote,
            budgetChars = budgetChars,
        )
        DecisionPromptMemory.renderBlock(selected)
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        null
    }
}
