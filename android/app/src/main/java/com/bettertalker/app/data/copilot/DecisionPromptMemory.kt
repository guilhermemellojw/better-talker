package com.bettertalker.app.data.copilot

/**
 * Seleção determinística de decisões elegíveis para memória de prompt (P2).
 *
 * Regras preservadas (sem alteração de elegibilidade):
 * - Usa apenas [DecisionRecord.isEligibleForPromptMemory].
 * - Isola por [noteId] e foco de seção ([sectionId]): inclui NOTE e SECTION da seção em foco.
 * - Exclui REMOVED/SUPERSEDED/ORPHANED/PENDING por elegibilidade existente.
 * - Não injeta conteúdo não autorizado: DecisionRecord só existe por fontes explícitas.
 *
 * Observacional/aditivo: o chamador decide se inclui no prompt.
 */
object DecisionPromptMemory {

    const val DEFAULT_BUDGET_CHARS = 900
    const val MAX_ITEMS = 8

    fun selectForPrompt(
        decisions: List<DecisionRecord>,
        noteId: String,
        sectionId: String?,
        wholeNote: Boolean = sectionId == null,
        budgetChars: Int = DEFAULT_BUDGET_CHARS,
        maxItems: Int = MAX_ITEMS,
    ): List<DecisionRecord> {
        if (noteId.isBlank()) return emptyList()
        val eligible = decisions
            .asSequence()
            .filter { it.noteId == noteId && it.isEligibleForPromptMemory() }
            .filter { record ->
                when (record.scope) {
                    DecisionScope.NOTE -> true
                    DecisionScope.SECTION -> when {
                        wholeNote -> true
                        sectionId != null -> record.sectionId == sectionId
                        else -> false
                    }
                }
            }
            .sortedWith(
                compareByDescending<DecisionRecord> { priority(it.kind) }
                    .thenByDescending { it.updatedAt }
                    .thenByDescending { it.createdAt }
                    .thenBy { it.id }
            )
            .toList()

        val out = mutableListOf<DecisionRecord>()
        var used = 0
        for (d in eligible) {
            if (out.size >= maxItems) break
            val line = renderLine(d)
            val cost = line.length + 1
            if (out.isNotEmpty() && used + cost > budgetChars) continue
            out += d
            used += cost
            if (used >= budgetChars) break
        }
        return out
    }

    fun renderBlock(selected: List<DecisionRecord>): String? {
        if (selected.isEmpty()) return null
        return buildString {
            appendLine("## DECISÕES DA NOTA (memória seletiva; elegíveis, isoladas por nota/seção)")
            appendLine("Respeite decisões confirmadas/preferências registradas; não reabra sem pedido explícito do usuário.")
            selected.forEach { appendLine(renderLine(it)) }
        }.trim()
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
        return "- [$kind/$scope] ${d.text.trim()}"
    }

    private fun priority(kind: DecisionKind): Int = when (kind) {
        DecisionKind.CONFIRMED -> 4
        DecisionKind.PREFERENCE -> 3
        DecisionKind.OPEN -> 2
        DecisionKind.REJECTED -> 1
    }
}
