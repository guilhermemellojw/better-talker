package com.bettertalker.app.data.copilot

import com.bettertalker.app.data.llm.inSuggestion
import com.bettertalker.app.data.llm.suggestionSpans
import com.bettertalker.app.data.s34.S34RefType
import com.bettertalker.app.data.util.RefCanonicalizer

/**
 * Fase 20-C — verificação objetiva da fidelidade da geração (§§37-39).
 *
 * Contagens, não julgamento: referências citadas que não estão autorizadas,
 * vazamento de referências de outro ponto e números sem apoio literal nas
 * fontes. Não há score global nem "melhor texto" (§51 F20-B).
 *
 * Complementa o F6: aqui é inspeção ESTRUTURAL do texto gerado contra o
 * `Spec` da F20-B; a análise de claims continua sendo a do F6 existente.
 *
 * Puro/testável: sem rede, LLM, banco.
 */
object OratoryFidelityCheck {

    data class Report(
        /** Referências citadas que não pertencem ao contexto autorizado. */
        val inventedReferences: List<String>,
        /** Referências de outros pontos que vazaram para este. */
        val leakedReferences: List<String>,
        /** Números citados sem apoio literal no conteúdo autorizado. */
        val unsupportedNumbers: List<String>,
        /** Referência do S-34 sem conteúdo local: pode ser MENCIONADA como pendente. */
        val pendingSourceReferences: List<String> = emptyList(),
        /** Ref disponível na nota/TNM, mas fora do escopo autorizado do ponto. */
        val outOfScopeReferences: List<String> = emptyList(),
        /** Atribuição de afirmação a fonte pendente/fora de escopo: bloqueante. */
        val unsupportedAttributions: List<String> = emptyList(),
    ) {
        val ok: Boolean
            get() = inventedReferences.isEmpty() && leakedReferences.isEmpty() &&
                unsupportedNumbers.isEmpty() && unsupportedAttributions.isEmpty()
    }

    /** "Tiago 2:17", "João 17:17", "w24.02" — formas que citamos no texto. */
    private val VERSE_RE = Regex("""\b((?:[1-3]\s+)?[A-Za-zÀ-ÿ]+)\s+(\d{1,3})\s*:\s*(\d{1,3})\b""")
    private val PUB_RE = Regex("""\b((?:w|wp|g|gn|be|th|lff)\s*\d{2}(?:[./]\d{1,2})?)\b""", RegexOption.IGNORE_CASE)
    private val NUMBER_RE = Regex("""\b(\d{1,4}(?:[.,]\d{1,2})?)\b""")

    /**
     * Unidades de técnica/estrutura: "4 minutos", "3 passos", "12 falas"
     * não são dados factuais. Anos, tribos, percentuais e alimentos ficam
     * fora de propósito.
     */
    private val TECHNICAL_UNITS = listOf(
        "min", "minuto", "minutos",
        "segundo", "segundos",
        "passo", "passos",
        "bloco", "blocos",
        "ilustração", "ilustrações", "ilustracao", "ilustracoes",
        "exemplo", "exemplos",
        "parte", "partes",
        "ponto", "pontos",
        "palavra", "palavras",
        "frase", "frases",
        "fala", "falas",
        "pergunta", "perguntas",
        "ideia", "ideias",
        "linha", "linhas",
        "tópico", "tópicos", "topico", "topicos",
    )

    /** O número em [endExclusive] é seguido de uma unidade técnica? */
    private fun isTechnicalUnit(text: String, endExclusive: Int): Boolean {
        var i = endExclusive
        while (i < text.length && text[i].isWhitespace()) i++
        if (i >= text.length) return false
        val rest = text.substring(i).lowercase()
        return TECHNICAL_UNITS.any { unit ->
            rest.startsWith(unit) &&
                (rest.length == unit.length || !rest[unit.length].isLetterOrDigit())
        }
    }

    /**
     * Inspeciona [generatedText] contra o [spec]. `authorizedText` é o texto
     * das fontes de conteúdo disponíveis (Bíblia/publicações/section body);
     * números que não aparecem lá são reportados.
     *
     * [extraAuthorizedRefs] são refs que o turno também recebeu (ex.: o dossiê
     * da NOTA injetado no prompt) mas não pertencem ao S-34. Sem elas, uma
     * citação legítima do dossiê aparecia como "referência sem apoio"
     * (falso positivo medido na A34: Gênesis 5:5).
     */
    fun check(
        generatedText: String,
        spec: OratoryGeneration.Spec,
        extraAuthorizedRefs: List<String> = emptyList(),
    ): Report {
        // F2 — escopo de refs por modo: `spec.next` entra no corpus do
        // gate factual/fidelidade apenas no TRANSITION (o prompt
        // `buildCardPrompt` apresenta refs de outro tópico apenas lá).
        val allowedRefs = when (spec.mode) {
            com.bettertalker.app.data.copilot.OratoryGeneration.Mode.TRANSITION ->
                spec.current?.references.orEmpty().map { it.label } +
                    spec.next?.references.orEmpty().map { it.label }
            else -> spec.current?.references.orEmpty().map { it.label }
        }
        val leaked = spec.orderedSections
            .filter { it.sectionId != spec.current?.sectionId }
            .map { it.sectionId }

        // Referências autorizadas normalizadas. O rótulo é a LINHA do S-34
        // ("Leia Tiago 2:17."), então a citação do modelo ("Tiago 2:17") é
        // autorizada por CONTERÇÃO, não por igualdade.
        // #16-fix-f: ranges do S-34 ("Jó 38:31-33") autorizam também os
        // versículos individuais que o modelo cita (38:31, 38:32, 38:33).
        val specAllowedRefs = allowedRefs
        val extraAllowedRefs = extraAuthorizedRefs.filter { it.isNotBlank() }
        fun keysOf(list: List<String>) =
            (list + list.flatMap { RefCanonicalizer.expandRanges(it) }).map { normalizeRef(it) }
        val specAllowedKeys = keysOf(specAllowedRefs)
        val extraAllowedKeys = keysOf(extraAllowedRefs)
        val allowedKeys = specAllowedKeys + extraAllowedKeys

        val invented = mutableListOf<String>()
        val leakedRefs = mutableListOf<String>()
        val outOfScopeRefs = mutableListOf<String>()
        val unsupportedAttrs = mutableListOf<String>()
        // T2 — vazamento de referência do ponto seguinte DENTRO de 〈sugestão〉
        // não é falha factual (criação pode citar a conexão), mas referência
        // inventada e número sem apoio continuam contando (regra de ouro).
        val spans = suggestionSpans(generatedText)
        for (m in VERSE_RE.findAll(generatedText)) {
            val key = normalizeRef(m.value)
            // #16-fix-a: contenção bidirecional — cobre tanto o rótulo longo
            // contendo a citação quanto a citação abreviada do modelo.
            if (!allowedKeys.any { it.contains(key) || key.contains(it) }) {
                val other = belongsToOtherSection(m.value, spec)
                if (other && inSuggestion(m.range.first, spans)) continue
                if (other) {
                    leakedRefs += m.value
                } else if (extraAllowedKeys.any { it.contains(key) || key.contains(it) }) {
                    outOfScopeRefs += m.value
                    if (attributesClaim(generatedText, m.value)) unsupportedAttrs += m.value
                } else {
                    invented += m.value
                }
            } else if (!specAllowedKeys.any { it.contains(key) || key.contains(it) }) {
                // Referência do dossiê fora do ponto: citar como contexto é
                // legítimo, atribuir afirmação a ela não.
                outOfScopeRefs += m.value
                if (attributesClaim(generatedText, m.value)) unsupportedAttrs += m.value
            }
        }
        for (m in PUB_RE.findAll(generatedText)) {
            val key = normalizeRef(m.value)
            if (!allowedKeys.any { it.contains(key) || key.contains(it) }) {
                val other = belongsToOtherSection(m.value, spec)
                if (other && inSuggestion(m.range.first, spans)) continue
                if (other) {
                    leakedRefs += m.value
                } else if (isPendingPublication(m.value, spec)) {
                    // pendente: menção bibliográfica é permitida
                    if (attributesClaim(generatedText, m.value)) unsupportedAttrs += m.value
                } else if (extraAllowedKeys.any { it.contains(key) || key.contains(it) }) {
                    outOfScopeRefs += m.value
                    if (attributesClaim(generatedText, m.value)) unsupportedAttrs += m.value
                } else {
                    invented += m.value
                }
            } else if (!specAllowedKeys.any { it.contains(key) || key.contains(it) }) {
                outOfScopeRefs += m.value
                if (attributesClaim(generatedText, m.value)) unsupportedAttrs += m.value
            }
        }
        val pendingRefs = pendingPublicationMentions(generatedText, spec)
        for (ref in pendingRefs) {
            if (attributesClaim(generatedText, ref)) unsupportedAttrs += ref
        }

        // Números: só os que existem no conteúdo autorizado contam como apoiados.
        // 2.2: números dentro de uma ref bíblica ("Efésios 4:22") são metadado
        // da ref, não dado factual; a ref em si continua checada acima.
        val verseRanges = VERSE_RE.findAll(generatedText).map { it.range }.toList()
        val unsupported = NUMBER_RE.findAll(generatedText)
            .filter { m -> verseRanges.none { m.range.first in it } }
            .filter { m -> !isTechnicalUnit(generatedText, m.range.last + 1) }
            .filter { m ->
                // #16-fix-a: número precedido de contexto de prosa
                // ("versículo 32", "capítulo 3") não é dado inventado.
                val before = generatedText.substring(0, m.range.first)
                    .lowercase().replace('í', 'i').replace('á', 'a')
                    .filter { it.isLetterOrDigit() || it == ' ' }
                    .takeLast(24)
                !NUMBER_PROSE_CONTEXT.containsMatchIn(before)
            }
            .map { it.groupValues[1] }
            .filter { n -> n.length > 1 && !isAuthorizedNumber(n, spec, generatedText) }
            .distinct()
            .toList()

        return Report(
            invented.distinct(),
            leakedRefs.distinct(),
            unsupported,
            (pendingRefs + pendingRefs.filter { isPendingPublication(it, spec) }).distinct(),
            outOfScopeRefs.distinct(),
            unsupportedAttrs.distinct(),
        )
    }

    /** Publicação ausente do acervo: rótulo do S-34 sem texto recuperado. */
    private fun isPendingPublication(label: String, spec: OratoryGeneration.Spec): Boolean {
        val date = dateOf(label) ?: return false
        return spec.current?.references.orEmpty().any { ref ->
            ref.text == null && ref.type != S34RefType.BIBLE && dateOf(ref.label) == date
        }
    }

    private fun dateOf(label: String): String? =
        Regex("""(\d{1,2})\s*[/\-.]\s*(\d{1,2})""").find(label)?.let {
            "${it.groupValues[1].padStart(2, '0')}/${it.groupValues[2].padStart(2, '0')}"
        }

    /** Detecta "Despertai! 12/08" / "Despertai! de 12/08" e nomes análogos. */
    private fun pendingPublicationMentions(
        text: String,
        spec: OratoryGeneration.Spec,
    ): List<String> {
        if (spec.current?.references.orEmpty().none { it.text == null && it.type != S34RefType.BIBLE }) {
            return emptyList()
        }
        val named = Regex(
            """(?i)\b(?:despertai!?|sentinela|awake!?|watchtower)[^.\n]{0,60}?\d{1,2}\s*/\s*\d{1,2}\b""",
        ).findAll(text).map { it.value.trim() }.toList()
        val coded = PUB_RE.findAll(text).map { it.value.trim() }
            .filter { isPendingPublication(it, spec) }.toList()
        return (named + coded).distinct()
    }

    private val ATTRIBUTION_RE = Regex(
        "(?i)(com base em|segundo|de acordo com|baseado em|conforme|afirma|mostra|ensina|prova|demonstra|texto central)",
    )

    /** A referência [token] está numa sentença que atribui conteúdo a ela? */
    private fun attributesClaim(text: String, token: String): Boolean {
        if (token.isBlank()) return false
        val index = text.indexOf(token, ignoreCase = true)
        if (index < 0) return false
        // Não dividir em '!' porque nomes como "Despertai!" contêm o sinal.
        val start = maxOf(text.lastIndexOf('.', index), text.lastIndexOf('\n', index)) + 1
        val candidates = listOf(
            text.indexOf('.', index + token.length),
            text.indexOf('\n', index + token.length),
        ).filter { it >= 0 }
        val end = candidates.minOrNull() ?: text.length
        val window = text.substring(start, end)
        return ATTRIBUTION_RE.containsMatchIn(window)
    }

    /**
     * #16-fix-c: número com apoio real NÃO é dado inventado quando:
     * 1) faz parte de código de estudo ("S-34", "S-38") no texto;
     * 2) é ano derivado de publicação do spec ("w11" → "2011", "g14" → "2014");
     * 3) aparece no conteúdo autorizado (corpo, subpontos, refs, fontes).
     * Puro/testável.
     */
    fun isAuthorizedNumber(number: String, spec: OratoryGeneration.Spec, text: String): Boolean {
        if (number.isBlank()) return true
        // 1) código de estudo/apostila: o dígito é identificador, não dado.
        if (Regex("""(?i)(?:^|[^\p{L}\d])s-""" + Regex.escape(number) + """\b""")
                .containsMatchIn(text)) return true
        // 2) anos expandidos das publicações citadas no spec.
        if (number in publicationYears(spec)) return true
        // 3) conteúdo autorizado do turno (comportamento anterior preservado).
        return authorizedCorpus(spec).contains(number)
    }

    /**
     * Conteúdo autorizado do turno: corpo, subpontos, rótulos das refs
     * ("(Jó 38:31-33)"), textos das refs e fontes — com os ranges
     * expandidos (#16-fix-f: o "32" dentro de "31-33" é autorizado).
     */
    private fun authorizedCorpus(spec: OratoryGeneration.Spec): String = buildString {
        append(spec.current?.content.orEmpty()).append(' ')
        // 2.1: as refs das subseções já entram em current.references via
        // buildSpec; aqui os próprios índices dos subpontos também são
        // autorizados ("ideias 7–11").
        spec.current?.subsections?.forEachIndexed { index, sub ->
            append(index + 1).append(' ').append(sub).append(' ')
        }
        spec.current?.references?.forEach { r -> append(r.label).append(' ') }
        spec.current?.references?.forEach { r -> r.text?.let { append(it).append(' ') } }
        spec.contentSources.forEach { append(it.text).append(' ') }
        append(RefCanonicalizer.expandRanges(toString()).joinToString(" "))
    }

    /**
     * Anos que as publicações do spec autorizam ("w11 1/7" → 2011,
     * "g14 5/15" → 2014): o modelo expande o código para a data por extenso.
     */
    private fun publicationYears(spec: OratoryGeneration.Spec): Set<String> {
        val labels = buildList {
            spec.current?.references?.forEach { add(it.label) }
            spec.contentSources.forEach { add(it.reference); add(it.label) }
        }
        return labels.flatMap { label ->
            Regex("""(?i)\b[a-z]{1,2}(\d{2})\b""").findAll(label)
                .map { "20" + it.groupValues[1] }
                .toList()
        }.toSet()
    }

    /**
     * #16-fix-a: contexto de prosa que NÃO é dado — "versículo 32",
     * "capítulo 3", "página 12" (o número pertence à ref, não é invenção).
     */
    private val NUMBER_PROSE_CONTEXT =
        Regex("(versiculo|versiculos|cap|capitulo|pag|pagina)\\s*$")

    /**
     * #16-fix-f: canonicalização movida para [RefCanonicalizer] (compartilhada
     * com o verificador). Mantém o nome local para os call sites.
     */
    private fun normalizeRef(text: String): String = RefCanonicalizer.canonicalBook(text)

    /** A referência citada pertence a OUTRO ponto do esboço? */
    private fun belongsToOtherSection(cited: String, spec: OratoryGeneration.Spec): Boolean {
        val key = normalizeRef(cited)
        // Nota: só o ponto SEGUINTE expõe referências no Spec; vazamento de
        // outros pontos aparece como "inventada" — o relatório distingue os
        // dois rótulos, mas ambos são falha de fidelidade.
        // Sem o texto completo dos outros pontos no Spec, usamos o rótulo
        // conhecido das referências que a estrutura expõe: vazamento só é
        // detectável quando o ponto seguinte/traversal traz suas referências.
        // F20-F1: os rótulos precisam da MESMA normalização da chave — antes
        // eram comparados crus ("Leia Hebreus 10:23." nunca contém
        // "hebreus1023"), o que tornava `leaked` inalcançável e classificava
        // tudo como invenção. Reproduzido em teste puro, sem rede.
        val otherLabels = buildList {
            spec.next?.references?.forEach { add(normalizeRef(it.label)) }
        }
        return otherLabels.any { n -> n.contains(key) || key.contains(n) }
    }

    /** Tipos presentes no texto gerado — útil para o relatório de aceitação. */
    fun citedTypes(generatedText: String): Set<S34RefType> {
        val out = mutableSetOf<S34RefType>()
        if (VERSE_RE.containsMatchIn(generatedText)) out += S34RefType.BIBLE
        if (PUB_RE.containsMatchIn(generatedText)) out += S34RefType.PUBLICATION
        return out
    }
}
