package com.bettertalker.app.domain.coach

import kotlin.math.abs

/**
 * Feedback local do ensaio. Quatro blocos, linguagem simples, sem nota e
 * sem julgamento. Determinístico e puro/testável — não usa IA.
 */
data class CoachFeedback(
    /** O que você fez bem. */
    val good: List<String>,
    /** O que pode melhorar. */
    val improveWhat: List<String>,
    /** Como melhorar. */
    val howToImprove: List<String>,
    /** O que praticar no próximo ensaio. */
    val nextPractice: String,
)

/** "1 min 20 s" / "20 s" — rótulo humano de duração. Puro. */
fun formatCoachDuration(seconds: Int): String {
    val s = seconds.coerceAtLeast(0)
    return if (s < 60) "${s} s" else "${s / 60} min ${s % 60} s"
}

private fun sectionRef(sectionTitles: List<String>): String {
    val title = sectionTitles.getOrNull(1)?.takeIf { it.isNotBlank() }
        ?: sectionTitles.firstOrNull()?.takeIf { it.isNotBlank() }
    return if (title != null) "“$title”" else "do trecho atual"
}

private fun paceLabel(wpm: Int, targetWpm: Int): String = when {
    wpm > targetWpm + 20 -> "mais rápido que a referência"
    wpm < targetWpm - 20 -> "mais devagar que a referência"
    else -> "próximo da referência"
}

private fun coverageLabel(percent: Int): String = when {
    percent >= 80 -> "Você falou boa parte do que tinha planejado."
    percent >= 60 -> "Você falou parte do que tinha planejado, mas ficou algum conteúdo de fora."
    else -> "Boa parte do que você tinha planejado não apareceu na fala."
}

/**
 * Gera o feedback a partir das métricas. A v1 é global (sem dados por
 * seção); [sectionTitles] só escolhe um trecho para o exercício.
 *
 * Não inventa avaliações quando os dados são insuficientes ou quando a
 * transcrição não é confiável ([SpeechMetrics.hasEnoughSpeech]).
 */
fun buildCoachFeedback(
    metrics: SpeechMetrics,
    targetMinutes: Int,
    sectionTitles: List<String> = emptyList(),
): CoachFeedback {
    val target = metrics.targetWpm
    val hasSpeech = metrics.spokenWords > 0
    // Amostra curta/STT que perdeu fala: não julgar ritmo nem cobertura.
    val reliable = hasSpeech && metrics.hasEnoughSpeech
    val ref = sectionRef(sectionTitles)
    val hasTarget = targetMinutes > 0
    val targetSec = targetMinutes * 60
    val partial = reliable && hasTarget &&
        metrics.speechDurationSec < targetSec / 2
    val tooFast = reliable && metrics.wpm > target + 20
    val tooSlow = reliable && metrics.wpm < target - 20
    val lowCoverage = reliable && !partial && metrics.coveragePercent < 80
    val manyFillers = reliable && metrics.fillerTotal >= 3
    val tooLong = reliable && hasTarget && metrics.speechDurationSec > targetSec + 30
    val tooShort = reliable && hasTarget && !partial &&
        metrics.speechDurationSec < targetSec - 30
    val topFiller = metrics.fillerCounts.maxByOrNull { it.value }

    if (!reliable) {
        val what = when {
            !hasSpeech ->
                "Não deu para entender sua fala neste ensaio."
            metrics.spokenWords < SpeechMetrics.MIN_RELIABLE_WORDS ->
                "Só foi possível captar ${metrics.spokenWords} " +
                    (if (metrics.spokenWords == 1) "palavra" else "palavras") +
                    ". É pouco para avaliar ritmo ou conteúdo."
            metrics.speechDurationSec <= 0 ->
                "A duração da fala não ficou disponível neste ensaio."
            metrics.speechDurationSec < SpeechMetrics.MIN_RELIABLE_SECONDS ->
                "A fala captada foi muito curta (${formatCoachDuration(metrics.speechDurationSec)})."
            else ->
                "A fala captada ficou confusa ou incompleta, então não dá para avaliar com segurança."
        }
        return CoachFeedback(
            good = listOf(
                "Você concluiu o ensaio e o tempo foi registrado.",
            ),
            improveWhat = listOf(what),
            howToImprove = listOf(
                "Fale perto do microfone, em um lugar mais silencioso e em frases completas.",
                "Se puder, faça um teste curto antes de começar o ensaio inteiro.",
            ),
            nextPractice = "Grave 30 segundos do início de $ref, perto do microfone, e confira o resultado.",
        )
    }

    val good = buildList {
        add("Você conseguiu praticar por ${formatCoachDuration(metrics.speechDurationSec)}.")
        when {
            tooFast -> add("O ritmo medido ficou mais rápido que a referência para esse tipo de fala.")
            tooSlow -> add("Você falou com calma, em um ritmo mais pausado.")
            else -> add("Seu ritmo ficou próximo da referência para esse tipo de fala.")
        }
        if (metrics.coveragePercent >= 80) {
            add(coverageLabel(metrics.coveragePercent))
        }
        if (metrics.fillerTotal == 0) {
            add("A transcrição não detectou palavras de enchimento comuns como “né”, “tipo” ou “então”.")
        } else if (!manyFillers) {
            add("A transcrição detectou poucas palavras de enchimento.")
        }
        if (partial) {
            add("Você fez um ensaio parcial, focado em um trecho.")
        }
        if (metrics.sessionDurationSec - metrics.speechDurationSec >= 5) {
            add("Você fez pausas durante o ensaio — isso é normal ao praticar.")
        }
    }

    val improveWhat = buildList {
        if (tooFast) {
            add("Seu ritmo ficou mais rápido que a referência para esse tipo de fala.")
        }
        if (tooSlow) {
            add("Seu ritmo ficou mais devagar que a referência para esse tipo de fala.")
        }
        if (lowCoverage) {
            val missing = metrics.missingTerms.take(3).joinToString(", ")
            add(
                coverageLabel(metrics.coveragePercent) +
                    if (missing.isNotBlank()) " Faltou mencionar: $missing." else ""
            )
        }
        if (manyFillers && topFiller != null) {
            add(
                "A transcrição detectou “${topFiller.key}” ${topFiller.value} " +
                    (if (topFiller.value == 1) "vez" else "vezes") + "."
            )
        }
        if (tooLong) {
            add(
                "O ensaio passou do tempo planejado em " +
                    "${formatCoachDuration(metrics.speechDurationSec - targetSec)}."
            )
        }
        if (tooShort && !partial) {
            add(
                "O ensaio ficou ${formatCoachDuration(targetSec - metrics.speechDurationSec)} " +
                    "mais curto que o tempo planejado."
            )
        }
    }

    val howToImprove = buildList {
        if (tooFast) {
            add("Faça uma pausa curta ao fim de cada frase antes de começar a próxima.")
            add("Respire e conte “um” mentalmente nos pontos importantes.")
        }
        if (tooSlow) {
            add("Tente falar como se estivesse explicando o assunto para alguém conhecido.")
            add("Se o ritmo estiver confortável para você, não precisa forçar mudança.")
        }
        if (lowCoverage) {
            val missing = metrics.missingTerms.firstOrNull()
            add("Antes de falar, olhe os pontos principais do trecho e diga um por um.")
            if (missing != null) {
                add("No próximo ensaio, tente incluir a ideia de “$missing” com suas palavras.")
            }
        }
        if (manyFillers && topFiller != null) {
            add("Quando sentir vontade de dizer “${topFiller.key}”, faça silêncio por 1 segundo.")
        }
        if (tooLong) {
            add("Separe as ideias principais e corte repetições ou exemplos extras.")
        }
        if (tooShort && !partial) {
            add("Escolha um ponto do trecho e explique com um exemplo simples.")
        }
        if (isEmpty()) {
            add("Continue com o mesmo cuidado: ritmo, pausas e conteúdo ficaram equilibrados.")
        }
    }

    val nextPractice = when {
        tooFast -> "Grave 1 minuto de $ref e faça uma pausa curta ao fim de cada frase."
        tooSlow -> "Grave 1 minuto de $ref falando como numa conversa natural, sem pausas longas."
        lowCoverage -> "Grave 1 minuto de $ref e tente incluir: " +
            "${metrics.missingTerms.take(2).joinToString(", ").ifBlank { "a ideia central do trecho" }}."
        manyFillers && topFiller != null ->
            "Grave 1 minuto e, quando vier vontade de dizer “${topFiller.key}”, troque por silêncio."
        tooLong -> "Grave 1 minuto só com as ideias principais de $ref, sem repetir."
        tooShort && !partial -> "Grave 1 minuto de $ref e acrescente um exemplo simples para completar a ideia."
        partial -> "Continue do ponto onde parou e grave 1 minuto do próximo trecho."
        else -> "Grave 1 minuto de $ref e tente manter o mesmo ritmo e clareza."
    }

    return CoachFeedback(
        good = good,
        improveWhat = improveWhat,
        howToImprove = howToImprove,
        nextPractice = nextPractice,
    )
}

/**
 * Resumo amigável das métricas para pessoas com pouca familiaridade técnica.
 * Não inventa ritmo/cobertura quando a amostra é insuficiente ou pouco confiável.
 * Não penaliza ensaio parcial pela cobertura do texto completo.
 */
fun buildFriendlyMetricLines(
    metrics: SpeechMetrics,
    targetMinutes: Int = 0,
): List<String> = buildList {
    val speechDurationLabel = if (metrics.speechDurationSec > 0) {
        formatCoachDuration(metrics.speechDurationSec)
    } else {
        "não disponível"
    }
    add(
        "Tempo falando: $speechDurationLabel" +
            " · Tempo total do ensaio: ${formatCoachDuration(metrics.sessionDurationSec)}"
    )
    if (!metrics.hasEnoughSpeech) {
        val words = metrics.spokenWords
        add(
            "Foi possível entender pouco da fala neste ensaio" +
                if (words > 0) " ($words " + (if (words == 1) "palavra captada" else "palavras captadas") + ")."
                else "."
        )
        add("Por isso, não dá para avaliar ritmo e conteúdo com segurança agora.")
        return@buildList
    }

    val hasTarget = targetMinutes > 0
    val targetSec = targetMinutes * 60
    val partial = hasTarget &&
        metrics.speechDurationSec < targetSec / 2

    val pace = when {
        metrics.wpm > metrics.targetWpm + 20 -> "mais rápido que a referência"
        metrics.wpm < metrics.targetWpm - 20 -> "mais devagar que a referência"
        else -> "próximo da referência"
    }
    add("Ritmo: $pace para esse tipo de fala.")

    if (partial) {
        add("Conteúdo: ensaio parcial — a cobertura do texto completo não foi avaliada.")
    } else {
        val coverage = when {
            metrics.coveragePercent >= 80 -> "você cobriu boa parte do que planejou"
            else -> "faltou parte do que você planejou"
        }
        add("Conteúdo: $coverage.")
        if (metrics.coveragePercent < 80 && metrics.missingTerms.isNotEmpty()) {
            add("Pontos que não apareceram na transcrição: ${metrics.missingTerms.joinToString(", ")}.")
        }
    }

    if (metrics.fillerTotal > 0) {
        val detail = metrics.fillerCounts.entries.joinToString(", ") { "${it.key} (${it.value}x)" }
        add("Palavras de enchimento detectadas na transcrição: ${metrics.fillerTotal} — $detail.")
    } else {
        add("Palavras de enchimento detectadas na transcrição: nenhuma.")
    }
}

/** Texto corrido para o TTS do feedback (sem markdown). Puro/testável. */
fun coachFeedbackSpeech(feedback: CoachFeedback): String = buildString {
    append("O que você fez bem. ")
    append(feedback.good.joinToString(" "))
    if (feedback.improveWhat.isNotEmpty()) {
        append(" O que pode melhorar. ")
        append(feedback.improveWhat.joinToString(" "))
    }
    if (feedback.howToImprove.isNotEmpty()) {
        append(" Como melhorar. ")
        append(feedback.howToImprove.joinToString(" "))
    }
    append(" O que praticar no próximo ensaio. ")
    append(feedback.nextPractice)
}
