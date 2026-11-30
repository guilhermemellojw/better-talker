package com.bettertalker.app.data.copilot

/**
 * Remove do texto gerado as sentenças que citam referências/números sem
 * apoio. O card nunca deve ser publicado com uma ref inventada; em vez de
 * mostrar um aviso e manter o texto, o conteúdo ofensor sai.
 *
 * Puro/testável: não conhece LLM, UI ou banco.
 */
internal fun removeUnsupportedFidelitySentences(
    text: String,
    report: OratoryFidelityCheck.Report,
): String {
    val tokens = (
        report.inventedReferences + report.leakedReferences + report.unsupportedNumbers +
            report.unsupportedAttributions
        ).map { it.trim() }
        .filter { it.isNotEmpty() }
        .distinct()
    if (tokens.isEmpty()) return text

    fun unsupported(segment: String): Boolean =
        tokens.any { token -> segment.contains(token, ignoreCase = true) }

    // Mantém a estrutura de parágrafos; dentro de cada linha, remove só as
    // sentenças ofensoras. Uma linha sem pontuação e com ref cai inteira.
    val kept = text.lines().mapNotNull { line ->
        if (line.isBlank()) return@mapNotNull line
        val cleaned = line
            .split(Regex("""(?<=[.?…])\s+"""))
            .filterNot(::unsupported)
            .joinToString(" ")
            .trim()
        cleaned.ifBlank { null }
    }
    return kept.joinToString("\n").trim()
}


/**
 * P26 — limpa a RESPOSTA INTEIRA (prosa + card), não só o bloco do card.
 * Referências pendentes podem ser mencionadas como bibliografia; atribuir a
 * elas uma afirmação é removido. Mantém o restante do texto pedagógico.
 */
internal data class CleanedOratoryResponse(
    val text: String,
    val report: OratoryFidelityCheck.Report,
)

internal fun cleanOratoryResponse(
    raw: String,
    spec: OratoryGeneration.Spec,
    extraAuthorizedRefs: List<String> = emptyList(),
): CleanedOratoryResponse {
    val report = OratoryFidelityCheck.check(raw, spec, extraAuthorizedRefs)
    val openTag = "<texto-do-card>"
    val closeTag = "</texto-do-card>"
    val open = raw.indexOf(openTag)
    val cleaned = if (open < 0) {
        removeUnsupportedFidelitySentences(raw, report)
    } else {
        val start = open + openTag.length
        val close = raw.indexOf(closeTag, start)
        if (close < 0) {
            removeUnsupportedFidelitySentences(raw, report)
        } else {
            val before = removeUnsupportedFidelitySentences(raw.substring(0, open), report)
            val card = removeUnsupportedFidelitySentences(raw.substring(start, close), report)
            val after = removeUnsupportedFidelitySentences(
                raw.substring(close + closeTag.length), report,
            )
            if (card.isBlank()) {
                listOf(before, after).filter { it.isNotBlank() }.joinToString("\n").trim()
            } else {
                listOf(before, openTag + card + closeTag, after)
                    .filter { it.isNotBlank() }.joinToString("\n").trim()
            }
        }
    }
    return CleanedOratoryResponse(
        text = cleaned,
        report = OratoryFidelityCheck.check(cleaned, spec, extraAuthorizedRefs),
    )
}
