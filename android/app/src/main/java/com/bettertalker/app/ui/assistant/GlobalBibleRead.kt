package com.bettertalker.app.ui.assistant

import com.bettertalker.app.data.repo.CopilotRepository
import com.bettertalker.app.data.util.RefDetector
import com.bettertalker.app.ui.copilot.planAskAnswer
import com.bettertalker.app.ui.copilot.retrievedBibleBlock
import com.bettertalker.app.ui.copilot.retrieveBibleForAsk

/**
 * BETA-LOCAL/P17 (J05/F8) — leitura literal de texto bíblico no Assistente
 * global.
 *
 * O caminho do mentor contextual já resolve "Leia João 17:17" antes de
 * qualquer matéria temática ([com.bettertalker.app.ui.copilot.answerAskBody]).
 * O Assistente global, porém, roteava texto livre direto para o provider,
 * onde a resposta era removida pela porta de fidelidade e virava o aviso
 * "afirmações sem fonte local verificável".
 *
 * Este seam reutiliza EXATAMENTE as funções J05/P2 existentes — sem tocar em
 * `CopilotViewModel` (que pertence ao PR #96) — e devolve apenas texto
 * recuperado da TNM indexada. Nenhum versículo é embutido, nenhuma outra
 * tradução é consultada e nenhum LLM participa da decisão.
 */

/** Resposta determinística: corpo já pronto e bases ausentes (se houver). */
data class GlobalBibleReply(
    val body: String,
    val bases: List<String>,
    val found: Boolean,
)

/**
 * Pureza: o cálculo depende somente do texto recuperado e das bases faltantes.
 * Não há provider, nem rede, nem conhecimento bíblico externo.
 */
internal fun globalBibleRead(
    topic: String,
    textsByReference: Map<String, List<String>>,
    missingBases: List<String>,
): GlobalBibleReply {
    val lines = retrieveBibleForAsk(topic, textsByReference)
    val block = retrievedBibleBlock(lines)
    val plan = planAskAnswer(
        topic = topic,
        directRead = true,
        bibleBlock = block,
        thematicHitCount = 0,
        contentHitCount = 0,
        missingDetail = "",
        contentLines = emptyList(),
        missingBases = if (block.isNotBlank()) emptyList() else missingBases,
        simplify = false,
    )
    return GlobalBibleReply(
        body = plan.body,
        bases = if (plan.postBases) plan.bases else emptyList(),
        found = block.isNotBlank(),
    )
}

/** Seam substituível em testes host-only. */
fun interface GlobalBibleReader {
    suspend fun read(topic: String): GlobalBibleReply
}

/**
 * Implementação de produção: TNM indexada (`baseReady("nwt")`) via mesmo
 * repositório usado pelo mentor. Ausência de arquivo, índice ou versículo
 * continua produzindo falha fechada em [globalBibleRead].
 */
class RoomGlobalBibleReader(
    private val repo: CopilotRepository,
) : GlobalBibleReader {
    override suspend fun read(topic: String): GlobalBibleReply {
        val textsByReference = RefDetector.detectBible(topic).take(2)
            .associate { ref ->
                val reference = "${ref.label} ${ref.chapter}:${ref.verse}"
                reference to repo.biblePassages(reference, 2).map { it.passage.text }
            }
        return globalBibleRead(topic, textsByReference, repo.missingBases())
    }
}
