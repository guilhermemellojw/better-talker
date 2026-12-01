package com.bettertalker.app.data.copilot

/**
 * Medição local e observacional de tamanho por bloco de prompt (P2).
 * Não altera montagem, conteúdo ou regras do prompt.
 */
data class PromptBlockMetrics(
    val blocks: Map<String, Int>,
    val systemChars: Int = 0,
    val userChars: Int = 0,
) {
    val totalChars: Int get() = systemChars + userChars
    val estTokensProxy: Int get() = (totalChars + 3) / 4 // proxy chars/4, não tokenização real

    fun summary(): String = buildString {
        append("promptMetrics total=").append(totalChars)
        append(" estTokens~=").append(estTokensProxy)
        append(" system=").append(systemChars)
        append(" user=").append(userChars)
        blocks.entries.filter { it.value > 0 }.forEach { (k, v) ->
            append(' ').append(k).append('=').append(v)
        }
    }

    companion object {
        fun measure(
            system: String,
            user: String,
            blocks: Map<String, Int>,
        ): PromptBlockMetrics = PromptBlockMetrics(
            blocks = blocks.toSortedMap(),
            systemChars = system.length,
            userChars = user.length,
        )

        /** Mede blocos comuns a partir das strings já montadas (sem reconstruir prompt). */
        fun fromAssembled(
            system: String,
            user: String,
            memory: String? = null,
            decisionMemory: String? = null,
            refsInventory: String? = null,
            focusSources: String? = null,
            dossier: String? = null,
            waived: String? = null,
            sources: String? = null,
            noteLens: String? = null,
            questionContext: String? = null,
            blockText: String? = null,
            history: String? = null,
        ): PromptBlockMetrics = measure(
            system = system,
            user = user,
            blocks = linkedMapOf(
                "history" to (history?.length ?: 0),
                "memory" to (memory?.length ?: 0),
                "decisionMemory" to (decisionMemory?.length ?: 0),
                "refsInventory" to (refsInventory?.length ?: 0),
                "focusSources" to (focusSources?.length ?: 0),
                "dossier" to (dossier?.length ?: 0),
                "waived" to (waived?.length ?: 0),
                "sources" to (sources?.length ?: 0),
                "noteLens" to (noteLens?.length ?: 0),
                "questionContext" to (questionContext?.length ?: 0),
                "blockText" to (blockText?.length ?: 0),
            ),
        )
    }
}
