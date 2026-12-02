package com.bettertalker.app.domain.coach

import org.junit.Assert.*
import org.junit.Test

/** P40-C.17 — contrato explícito de disponibilidade de métricas temporais Sherpa. */
class P40C17SpeechMetricsContractTest {

    @Test
    fun disponivelCalculaWpmEDuracao() {
        val m = computeSpeechMetrics(
            transcript = "ola mundo este e um teste simples com palavras suficientes para avaliacao basica de fala",
            targetText = "ola mundo teste",
            speechDurationSec = 30,
            sessionDurationSec = 40,
            speechTimingAvailable = true,
        )
        assertTrue(m.speechTimingAvailable)
        assertTrue(m.wpm > 0)
        assertEquals(30, m.speechDurationSec)
        assertEquals(40, m.sessionDurationSec)
    }

    @Test
    fun indisponivelNaoExpoeWpmComoMedicaoConfiavel() {
        val m = computeSpeechMetrics(
            transcript = "ola mundo este e um teste simples com palavras suficientes para avaliacao basica de fala",
            targetText = "ola mundo teste",
            speechDurationSec = 30,
            sessionDurationSec = 40,
            speechTimingAvailable = false,
        )
        assertFalse(m.speechTimingAvailable)
        assertEquals(0, m.wpm)
        assertFalse(m.hasEnoughSpeech)
        // duração não deve ser inventada como zero medido; campo preservado, UI deve tratar indisponibilidade.
        assertEquals(30, m.speechDurationSec)
        assertEquals(40, m.sessionDurationSec)
        assertTrue(m.spokenWords > 0)
    }

    @Test
    fun ausenciaDeFalaMantemSessaoENaoInventaDuracaoDeFala() {
        val m = computeSpeechMetrics(
            transcript = "",
            targetText = "alvo",
            speechDurationSec = 0,
            sessionDurationSec = 60,
            speechTimingAvailable = false,
        )
        assertFalse(m.speechTimingAvailable)
        assertEquals(0, m.spokenWords)
        assertEquals(0, m.wpm)
        assertEquals(60, m.sessionDurationSec)
    }

    @Test
    fun transcricaoValidaSemDuracaoConfiavelPreservaOrientacaoTextual() {
        val m = computeSpeechMetrics(
            transcript = "este e um teste de transcricao valida com palavras suficientes para gerar cobertura e muletas tipo tipo tipo",
            targetText = "teste de transcricao valida com palavras cobertura",
            speechDurationSec = 25,
            sessionDurationSec = 35,
            speechTimingAvailable = false,
        )
        assertFalse(m.speechTimingAvailable)
        assertTrue(m.spokenWords > 0)
        assertTrue(m.coveragePercent > 0)
        assertTrue(m.fillerTotal > 0)

        val fb = buildCoachFeedback(m, targetMinutes = 1, sectionTitles = listOf("Trecho"))
        assertTrue(fb.good.any { it.contains("Transcrição capturada") })
        assertTrue(fb.adjust.any { it.contains("indisponíveis") || it.contains("indisponível") })
        assertFalse("não deve julgar WPM quando indisponível", fb.pattern.contains("wpm", ignoreCase = true))
    }

    @Test
    fun feedbackIndisponivelSemFalaNaoTransformaEmZeroMedido() {
        val m = computeSpeechMetrics("", "alvo", speechDurationSec = 0, sessionDurationSec = 45, speechTimingAvailable = false)
        val fb = buildCoachFeedback(m, targetMinutes = 1)
        assertTrue(fb.adjust.any { it.contains("indisponíveis") || it.contains("Nenhuma fala reconhecida") })
        assertTrue(fb.good.any { it.contains("sessão") || it.contains("Sessão") || it.contains("timer") || it.contains("Timer") })
    }
}
