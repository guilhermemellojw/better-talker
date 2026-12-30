package com.bettertalker.app.domain.coach

import kotlin.math.abs

/**
 * Feedback local do ensaio (T3-A). Quatro blocos, um exercício, sem nota e
 * sem julgamento. Puro/testável.
 *
 * [transcriptReliable] = false quando a transcrição não é confiável o
 * bastante para afirmar cobertura, termos ou muletas. Numericamente
 * derivado de STT são estimativas, nunca fatos verificados: os blocos
 * trazem orientações acionáveis e a ressalva explícita de que o texto
 * transcrito não foi verificado.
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
    val title = sectionTitles.firstOrNull { it.isNotBlank() }
    return if (title != null) "“$title”" else "o trecho atual"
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
    val lowWpm = (target - 20).coerceAtLeast(0)
    val highWpm = target + 20
    val coveragePercent = metrics.coveragePercent.coerceIn(0, 100)
    val hasSpeech = metrics.spokenWords > 0
    // A transcrição só sustenta ritmo (wpm), cobertura e muletas quando a
    // amostra é suficiente e há fala reconhecida; o tempo medido pelo
    // relógio continua válido independentemente do STT.
    val transcriptReliable = metrics.hasEnoughSpeech && hasSpeech
    // Amostra curta/STT que perdeu fala: não julgar ritmo nem cobertura.
    if (!metrics.hasEnoughSpeech) {
        return CoachFeedback(
            good = listOf(
                if (hasSpeech) "Você concluiu esta tentativa de ensaio."
                else "Não há fala analisável nesta amostra.",
            ),
            adjust = listOf(
                "Pouca fala capturada (${formatCoachDuration(metrics.speechDurationSec)}). " +
                    "A transcrição não está confiável: não avalie palavras, " +
                    "cobertura ou muletas com base nela.",
                "Se quiser uma análise de texto, grave 30 s do início, perto " +
                    "do microfone, em ambiente silencioso.",
            ),
            pattern = "A amostra foi curta ou o reconhecimento perdeu fala; " +
                "o texto transcrito não é confiável.",
            exercise = "Grave 30 s do início, perto do microfone, e pare ao terminar.",
            transcriptReliable = false,
        )
    }
    val tooFast = transcriptReliable && metrics.wpm > highWpm
    val tooSlow = transcriptReliable && metrics.wpm > 0 && metrics.wpm < lowWpm
    val targetSec = targetMinutes.coerceAtLeast(0) * 60
    // Ensaio de um trecho: cobertura do texto completo e “abaixo da meta”
    // não se aplicam (o usuário parou de propósito).
    val partial = targetSec > 0 && metrics.speechDurationSec < targetSec / 2
    val lowCoverage = transcriptReliable && !partial && coveragePercent < 80
    val manyFillers = transcriptReliable && metrics.fillerTotal > 2
    val tooLong = hasSpeech && targetSec > 0 && metrics.speechDurationSec > targetSec + 30
    val tooShort = !partial && hasSpeech && targetSec > 0 &&
        metrics.speechDurationSec < targetSec - 30
    val topFiller = metrics.fillerCounts.maxByOrNull { it.value }
    val ref = sectionRef(sectionTitles)

    val good = buildList {
        if (hasSpeech && metrics.wpm > 0 && metrics.wpm in lowWpm..highWpm) {
            add(
                "O ritmo ficou dentro da faixa de referência " +
                    "(${lowWpm}–${highWpm} wpm, estimado pela transcrição: " +
                    "${metrics.wpm} wpm). Se a transcrição não corresponder ao que " +
                    "você disse, desconsidere este ponto."
            )
        }
        if (!partial && hasSpeech && coveragePercent >= 80) {
            add(
                "A transcrição registrou os pontos principais do texto " +
                    "($coveragePercent% de cobertura estimada, sujeita à " +
                    "qualidade do reconhecimento)."
            )
        }
        if (!partial && hasSpeech && targetSec > 0 &&
            abs(metrics.speechDurationSec - targetSec) <= 30
        ) {
            add("Tempo próximo da meta (${formatCoachDuration(metrics.speechDurationSec)}).")
        }
        if (hasSpeech && partial) {
            add(
                "Ensaio parcial: ${formatCoachDuration(metrics.speechDurationSec)} " +
                    "de uma meta de ${formatCoachDuration(targetSec)}."
            )
        }
        if (hasSpeech && metrics.fillerTotal <= 2) {
            add("Poucas muletas registradas na transcrição.")
        }
        if (isEmpty()) {
            add(
                if (hasSpeech) "Não foi possível identificar um ponto positivo " +
                    "confiável nesta amostra; confira a transcrição antes de " +
                    "usar as orientações abaixo."
                else "Não há fala analisável nesta amostra."
            )
        }
    }

    val adjust = buildList {
        add(
            "A transcrição não está confiável para verificar palavras, " +
                "cobertura ou muletas; confira o que você realmente disse " +
                "antes de aplicar estas orientações."
        )
        if (!hasSpeech) {
            add("Não recebi fala suficiente para analisar. Verifique o microfone e tente de novo.")
        }
        if (tooFast) {
            add(
                "Pela transcrição, o ritmo ficou acima da faixa de referência " +
                    "(~${metrics.wpm} wpm, estimativa). Se estiver confortável, " +
                    "mantenha; para clarear, pause entre os pontos."
            )
        }
        if (tooSlow) {
            add(
                "Pela transcrição, o ritmo ficou abaixo da faixa de referência " +
                    "(~${metrics.wpm} wpm, estimativa). Se estiver confortável, " +
                    "mantenha; se quiser, reduza pausas longas."
            )
        }
        if (lowCoverage) {
            val missing = metrics.missingTerms.take(3).joinToString(", ")
            add(
                "A transcrição não registrou cerca de ${100 - coveragePercent}% " +
                    "do texto (estimativa)" +
                    (if (missing.isNotBlank()) "; confira se disse: $missing." else ".")
            )
        }
        if (manyFillers && topFiller != null) {
            add(
                "A transcrição registrou “${topFiller.key}” ${topFiller.value} " +
                    "vezes (estimativa); se corresponder ao que você disse, " +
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
        !hasSpeech -> "O reconhecimento não retornou texto; a transcrição não está confiável."
        tooFast -> "Pela transcrição, o ritmo ficou acima da faixa de referência; " +
            "confira se ela corresponde à sua fala."
        tooSlow -> "Pela transcrição, o ritmo ficou abaixo da faixa de referência; " +
            "confira se ela corresponde à sua fala."
        lowCoverage -> "Pela transcrição, partes do texto não apareceram; " +
            "a transcrição pode ter perdido fala."
        manyFillers -> "Pela transcrição, houve repetição de muletas; " +
            "confira se ela corresponde à sua fala."
        partial -> "Ensaio parcial focado no trecho; a cobertura do texto completo não se aplica."
        tooLong -> "O ensaio passou da meta de duração (tempo medido localmente)."
        tooShort -> "O ensaio ficou abaixo da meta de duração (tempo medido localmente)."
        else -> "Não há um padrão de ritmo ou cobertura que se possa afirmar " +
            "com segurança a partir desta transcrição; use as orientações como referência."
    }

    val exercise = when {
        !hasSpeech -> "Verifique o microfone e grave 30 segundos do início."
        tooFast -> "Grave 1 min sobre $ref e faça uma pausa curta a cada frase."
        tooSlow -> "Leia $ref em voz alta uma vez, sem pausas longas; se o ritmo " +
            "estiver confortável, ele está certo para você."
        lowCoverage -> "Releia o trecho e diga com suas palavras: " +
            "${metrics.missingTerms.firstOrNull() ?: "a ideia central"}; " +
            "confira a transcrição antes de concluir que algo faltou."
        manyFillers && topFiller != null ->
            "Grave 1 min e, se a transcrição estiver correta, troque cada " +
                "“${topFiller.key}” por uma pausa curta."
        tooLong -> "Grave 1 min sobre $ref e termine ao concluir o ponto, sem repetir ideias."
        tooShort -> "Grave 1 min sobre $ref e desenvolva o ponto principal com um exemplo."
        partial -> "Continue do ponto onde parou ou grave 1 min do próximo trecho."
        else -> "Grave 1 min sobre $ref em ritmo confortável e confira a transcrição " +
            "antes de avaliar o resultado."
    }

    // A transcrição é uma estimativa do reconhecimento de fala: mesmo com
    // fala detectada, não sustenta afirmações de cobertura, termos ou muletas
    // sem ressalva explícita nos blocos e no sinal para UI/TTS.
    return CoachFeedback(
        good = good,
        adjust = adjust,
        pattern = pattern,
        exercise = exercise,
        transcriptReliable = false,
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
    // O adjust/padrão de buildCoachFeedback já trazem a ressalva ("não está
    // confiável"); só acrescentá-la para feedbacks montados sem ela, sem
    // repetir o que já será falado.
    val warningPhrases = listOf("não está confiável", "não é confiável", "não confiável")
    val transcriptWarningMentioned =
        (feedback.good + feedback.adjust + feedback.pattern + feedback.exercise).any { text ->
            warningPhrases.any { text.contains(it) }
        }
    if (!feedback.transcriptReliable && !transcriptWarningMentioned) {
        append(" A transcrição não está confiável e não foi verificada.")
    }
    append(" Exercício. ")
    append(feedback.exercise)
}
