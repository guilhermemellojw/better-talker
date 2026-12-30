package com.bettertalker.app.domain.coach

import kotlin.math.abs

/**
 * Feedback local do ensaio (T3-A). Quatro blocos, um exercício, sem nota e
 * sem julgamento. Puro/testável.
 *
 * [transcriptReliable] = false quando a transcrição não é confiável o
 * bastante para afirmar cobertura, termos ou muletas: os blocos então
 * trazem apenas orientações acionáveis de ritmo/tempo e a ressalva de
 * que o texto não foi verificado.
 */
data class CoachFeedback(
    val good: List<String>,
    val adjust: List<String>,
    val pattern: String,
    val exercise: String,
    val transcriptReliable: Boolean = true,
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

/**
 * Gera o feedback a partir das métricas. A v1 é global (sem dados por
 * seção); [sectionTitles] só escolhe um trecho para o exercício.
 */
fun buildCoachFeedback(
    metrics: SpeechMetrics,
    targetMinutes: Int,
    sectionTitles: List<String> = emptyList(),
): CoachFeedback {
    val target = metrics.targetWpm
    val hasSpeech = metrics.spokenWords > 0
    // A transcrição só sustenta cobertura, termos e muletas quando a
    // amostra é suficiente; ritmo e tempo usam o relógio e a contagem de
    // palavras da amostra, e continuam válidos. Nunca apresentar número
    // derivado do texto como fato quando a transcrição não é confiável.
    val transcriptReliable = metrics.hasEnoughSpeech
    val targetSec = targetMinutes.coerceAtLeast(0) * 60
    // Ensaio de um trecho: cobertura do texto completo e “abaixo da meta”
    // não se aplicam (o usuário parou de propósito).
    val partial = targetSec > 0 && metrics.speechDurationSec < targetSec / 2
    val tooFast = metrics.wpm > target + 20
    val tooSlow = metrics.wpm > 0 && metrics.wpm < target - 20
    // Cobertura e muletas dependem do texto transcrito; só entram quando
    // a transcrição é confiável.
    val lowCoverage = transcriptReliable && !partial && metrics.coveragePercent < 80
    val manyFillers = transcriptReliable && metrics.fillerTotal > 2
    val tooLong = hasSpeech && targetSec > 0 && metrics.speechDurationSec > targetSec + 30
    val tooShort = !partial && hasSpeech && targetSec > 0 &&
        metrics.speechDurationSec < targetSec - 30
    val topFiller = metrics.fillerCounts.maxByOrNull { it.value }
    val ref = sectionRef(sectionTitles)

    val good = buildList {
        if (hasSpeech && abs(metrics.wpm - target) <= 20) {
            add(
                "Ritmo dentro da faixa de referência " +
                    "(${target - 20}–${target + 20} wpm; você fez ${metrics.wpm})."
            )
        }
        if (transcriptReliable && !partial && hasSpeech && metrics.coveragePercent >= 80) {
            add("Boa cobertura do texto (${metrics.coveragePercent}%).")
        }
        if (!partial && hasSpeech && targetSec > 0 &&
            abs(metrics.speechDurationSec - targetSec) <= 30
        ) {
            add("Tempo próximo da meta (${formatCoachDuration(metrics.speechDurationSec)}).")
        }
        if (partial) {
            add(
                "Ensaio parcial: ${formatCoachDuration(metrics.speechDurationSec)} " +
                    "de uma meta de ${formatCoachDuration(targetSec)}."
            )
        }
        if (transcriptReliable && hasSpeech && metrics.fillerTotal <= 2) {
            add("Poucas muletas.")
        }
        if (!transcriptReliable && hasSpeech) {
            add("O tempo de fala foi preservado; ritmo e duração continuam acompanhados.")
        }
        if (hasSpeech && metrics.sessionDurationSec > metrics.speechDurationSec + 5) {
            add("As pausas ficaram fora do ritmo — o wpm considera só o tempo de fala.")
        }
        if (isEmpty()) {
            add(
                if (hasSpeech) "Você concluiu o ensaio e já tem dados para ajustar."
                else "O timer continuou rodando mesmo sem transcrição."
            )
        }
    }

    val adjust = buildList {
        if (!hasSpeech) {
            add("Não recebi fala suficiente para analisar. Verifique o microfone e tente de novo.")
        }
        if (tooFast) {
            add(
                "Ritmo acima da faixa de referência (~${metrics.wpm} wpm). " +
                    "Se estiver confortável, mantenha; para clarear, pause entre os pontos."
            )
        }
        if (tooSlow) {
            add(
                "Ritmo abaixo da faixa de referência (~${metrics.wpm} wpm). " +
                    "Se estiver confortável, mantenha; se quiser, reduza pausas longas."
            )
        }
        if (!transcriptReliable) {
            val duration = if (hasSpeech) {
                " (tempo de fala: ${formatCoachDuration(metrics.speechDurationSec)})"
            } else {
                ""
            }
            add(
                "A transcrição deste ensaio não está confiável$duration; " +
                    "palavras, cobertura do texto, termos e muletas não foram avaliados. " +
                    "Para uma análise de texto, grave de novo perto do microfone, " +
                    "em ambiente silencioso."
            )
        }
        if (lowCoverage) {
            val missing = metrics.missingTerms.take(3).joinToString(", ")
            add(
                "Faltou cobrir ${100 - metrics.coveragePercent}% do texto" +
                    if (missing.isNotBlank()) "; verifique: $missing." else "."
            )
        }
        if (manyFillers && topFiller != null) {
            add(
                "Você repetiu “${topFiller.key}” ${topFiller.value} vezes; " +
                    "tente substituir por uma pausa."
            )
        }
        if (tooLong) {
            add(
                "O ensaio passou da meta em " +
                    "${formatCoachDuration(metrics.speechDurationSec - targetSec)}; corte repetições."
            )
        }
        if (tooShort) {
            add(
                "O ensaio ficou ${formatCoachDuration(targetSec - metrics.speechDurationSec)} " +
                    "abaixo da meta; desenvolva melhor o ponto."
            )
        }
    }

    val pattern = when {
        !hasSpeech -> "O reconhecimento não retornou texto; o timer foi preservado."
        tooFast -> "No geral, o ritmo ficou acima da faixa de referência."
        tooSlow -> "No geral, o ritmo ficou abaixo da faixa de referência."
        lowCoverage -> "No geral, partes do texto não apareceram na fala."
        manyFillers -> "As muletas aparecem mais nos trechos improvisados."
        partial -> "Ensaio parcial focado no trecho; a cobertura do texto completo não se aplica."
        transcriptReliable -> "No geral, ritmo e cobertura ficaram consistentes."
        else -> "No geral, o ritmo foi acompanhado; a cobertura do texto " +
            "não foi avaliada porque a transcrição não está confiável."
    }

    val exercise = when {
        !hasSpeech -> "Verifique o microfone e grave 30 segundos do início."
        tooFast -> "Grave 1 min de $ref e faça uma pausa curta a cada frase."
        tooSlow -> "Leia $ref em voz alta uma vez, sem pausas longas; se o ritmo " +
            "estiver confortável, ele está certo para você."
        lowCoverage -> "Releia o trecho e diga com suas palavras: " +
            "${metrics.missingTerms.firstOrNull() ?: "a ideia central"}."
        manyFillers && topFiller != null ->
            "Grave 1 min e troque cada “${topFiller.key}” por uma pausa de 1 segundo."
        partial -> "Continue do ponto onde parou ou grave 1 min do próximo trecho."
        !transcriptReliable ->
            "Grave 1 min de $ref perto do microfone, em ambiente silencioso, " +
                "para que o texto seja capturado; enquanto isso, mantenha o ritmo."
        else -> "Grave 1 min de $ref e mantenha o mesmo ritmo."
    }

    return CoachFeedback(
        good = good,
        adjust = adjust,
        pattern = pattern,
        exercise = exercise,
        transcriptReliable = transcriptReliable,
    )
}

/** Texto corrido para o TTS do feedback (sem markdown). Puro/testável. */
fun coachFeedbackSpeech(feedback: CoachFeedback): String = buildString {
    append("O que foi bem. ")
    append(feedback.good.joinToString(" "))
    if (feedback.adjust.isNotEmpty()) {
        append(" O que ajustar. ")
        append(feedback.adjust.joinToString(" "))
    }
    append(" Padrão observado. ")
    append(feedback.pattern)
    append(" Exercício. ")
    append(feedback.exercise)
}
