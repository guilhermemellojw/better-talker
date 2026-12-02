package com.bettertalker.app.domain.coach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SpeechCoachTest {

    private fun metrics(
        speechSec: Int = 60,
        sessionSec: Int = speechSec,
        spokenWords: Int = 130,
        wpm: Int = 130,
        coverage: Int = 90,
        missing: List<String> = emptyList(),
        fillers: Map<String, Int> = emptyMap(),
    ) = SpeechMetrics(
        speechDurationSec = speechSec,
        sessionDurationSec = sessionSec,
        spokenWords = spokenWords,
        wpm = wpm,
        coveragePercent = coverage,
        missingTerms = missing,
        fillerCounts = fillers,
    )

    @Test
    fun ritmoRapidoDaOrientacaoSimples() {
        val f = buildCoachFeedback(metrics(wpm = 160), targetMinutes = 1)
        assertTrue(f.improveWhat.any { it.contains("rápido") })
        assertTrue(f.howToImprove.any { it.contains("pausa curta") })
        assertTrue(f.nextPractice.contains("pausa curta"))
        assertFalse(f.improveWhat.any { it.contains("wpm", ignoreCase = true) })
    }

    @Test
    fun ritmoLentoDaOrientacaoSimples() {
        val f = buildCoachFeedback(metrics(wpm = 100), targetMinutes = 1)
        assertTrue(f.improveWhat.any { it.contains("devagar") })
        assertTrue(f.howToImprove.any { it.contains("conversa") || it.contains("confortável") })
        assertTrue(f.nextPractice.contains("conversa natural") || f.nextPractice.contains("ritmo"))
    }

    @Test
    fun tudoOkDaFeedbackPositivoEProximoPasso() {
        val f = buildCoachFeedback(metrics(), targetMinutes = 1)
        assertTrue(f.good.isNotEmpty())
        assertTrue(f.improveWhat.isEmpty())
        assertTrue(f.howToImprove.any { it.contains("Continue") || it.contains("equilibrados") })
        assertTrue(f.nextPractice.contains("Grave 1 minuto"))
    }

    @Test
    fun pausasNaoPenalizamORitmo() {
        val f = buildCoachFeedback(
            metrics(speechSec = 60, sessionSec = 120),
            targetMinutes = 1,
        )
        assertTrue(f.good.any { it.contains("pausas") })
        assertFalse(f.improveWhat.any { it.contains("devagar") })
    }

    @Test
    fun coberturaBaixaExplicaOQueFaltouESugereComoMelhorar() {
        val f = buildCoachFeedback(
            metrics(coverage = 50, missing = listOf("caminho", "estreito")),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("caminho") })
        assertTrue(f.howToImprove.any { it.contains("pontos principais") || it.contains("caminho") })
        assertTrue(f.nextPractice.contains("caminho"))
        assertFalse(f.improveWhat.any { it.contains("%") })
    }

    @Test
    fun muletasViramOrientacaoSemJulgamento() {
        val f = buildCoachFeedback(
            metrics(fillers = mapOf("né" to 3)),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("né") && it.contains("3") })
        assertTrue(f.howToImprove.any { it.contains("silêncio") || it.contains("pausa") })
        assertTrue(f.nextPractice.contains("né"))
    }

    @Test
    fun tempoLongoECurtoAjustamMetaComLinguagemSimples() {
        val long = buildCoachFeedback(metrics(speechSec = 340), targetMinutes = 5)
        assertTrue(long.improveWhat.any { it.contains("passou do tempo planejado") })
        assertTrue(long.howToImprove.any { it.contains("ideias principais") || it.contains("repetições") })

        val short = buildCoachFeedback(metrics(speechSec = 240), targetMinutes = 5)
        assertTrue(short.improveWhat.any { it.contains("mais curto") })
        assertTrue(short.howToImprove.any { it.contains("exemplo") || it.contains("ponto") })
    }

    @Test
    fun ensaioParcialNaoCobraCoberturaDoTextoCompleto() {
        val f = buildCoachFeedback(
            metrics(
                speechSec = 45,
                spokenWords = 80,
                wpm = 120,
                coverage = 5,
                missing = listOf("vida", "eterna"),
            ),
            targetMinutes = 32,
        )
        assertTrue(f.good.any { it.contains("parcial", ignoreCase = true) })
        assertFalse(f.improveWhat.any { it.contains("Faltou cobrir") || it.contains("não apareceu") })
        assertFalse(f.improveWhat.any { it.contains("mais curto que o tempo planejado") })
        assertTrue(f.nextPractice.contains("Continue do ponto") || f.nextPractice.contains("próximo trecho"))
    }

    @Test
    fun semFalaNaoInventaAvaliacao() {
        val f = buildCoachFeedback(
            metrics(spokenWords = 0, wpm = 0, coverage = 0),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("Não deu para entender") || it.contains("fala") })
        assertTrue(f.howToImprove.any { it.contains("microfone") || it.contains("silencioso") })
        assertTrue(f.nextPractice.contains("30 segundos"))
        assertFalse(f.improveWhat.any { it.contains("rápido") || it.contains("devagar") })
    }

    @Test
    fun capturaDe37PalavrasEm45sNaoViraDevagar() {
        // Caso real: 37 palavras / 45 s = 49 wpm; amostra não confiável.
        val f = buildCoachFeedback(
            metrics(speechSec = 45, spokenWords = 37, wpm = 49, coverage = 5),
            targetMinutes = 32,
        )
        assertTrue(f.improveWhat.any { it.contains("pouco") || it.contains("não dá para avaliar") })
        assertFalse(f.improveWhat.any { it.contains("devagar") })
        assertFalse(f.improveWhat.any { it.contains("cobriu") })
    }

    @Test
    fun amostraCurtaNaoDizQueEstaDevagar() {
        val f = buildCoachFeedback(
            metrics(spokenWords = 8, wpm = 40, coverage = 10),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("pouco") || it.contains("avaliar") })
        assertFalse(f.improveWhat.any { it.contains("devagar") })
    }

    @Test
    fun exercicioUsaTituloDaSegundaSecao() {
        val f = buildCoachFeedback(
            metrics(wpm = 160),
            targetMinutes = 1,
            sectionTitles = listOf("Introdução", "O caminho para a vida"),
        )
        assertTrue(f.nextPractice.contains("O caminho para a vida"))
    }

    @Test
    fun textoParaTtsTemOsQuatroBlocos() {
        val speech = coachFeedbackSpeech(buildCoachFeedback(metrics(), targetMinutes = 1))
        assertTrue(speech.contains("O que você fez bem"))
        assertTrue(speech.contains("O que pode melhorar") || speech.contains("Como melhorar"))
        assertTrue(speech.contains("Como melhorar"))
        assertTrue(speech.contains("O que praticar no próximo ensaio"))
    }

    @Test
    fun formatDuracaoHumana() {
        assertEquals("20 s", formatCoachDuration(20))
        assertEquals("1 min 20 s", formatCoachDuration(80))
    }

    @Test
    fun friendlyMetricLinesSemJargaoTecnicoQuandoConfiavel() {
        val lines = buildFriendlyMetricLines(metrics())
        assertTrue(lines.any { it.contains("Tempo falando") })
        assertTrue(lines.any { it.contains("Ritmo:") })
        assertTrue(lines.any { it.contains("Conteúdo:") })
        assertFalse(lines.any { it.contains("wpm", ignoreCase = true) })
        assertFalse(lines.any { it.contains("Cobertura do texto alvo") })
    }

    @Test
    fun friendlyMetricLinesNaoInventamQuandoNaoConfiavel() {
        val lines = buildFriendlyMetricLines(metrics(spokenWords = 5, wpm = 30, coverage = 10))
        assertTrue(lines.any { it.contains("não dá para avaliar ritmo e conteúdo com segurança") })
        assertFalse(lines.any { it.contains("Ritmo: bom") })
        assertFalse(lines.any { it.contains("Conteúdo: você cobriu") })
    }
}
