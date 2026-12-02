package com.bettertalker.app.ui.stage

import com.bettertalker.app.data.voice.SpeechTranscriptAccumulator
import com.bettertalker.app.domain.coach.CoachFeedback
import com.bettertalker.app.domain.coach.SpeechMetrics
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AnalysisStateTest {

    private fun metrics() = SpeechMetrics(
        speechDurationSec = 60,
        sessionDurationSec = 60,
        spokenWords = 130,
        wpm = 130,
        coveragePercent = 90,
    )

    private fun feedback() = CoachFeedback(
        good = listOf("Ritmo bom."),
        improveWhat = emptyList(),
        howToImprove = listOf("Continue assim."),
        nextPractice = "Grave 1 min.",
    )

    @Test
    fun rotulosDosEstados() {
        assertNull(analysisStateLabel(AnalysisState.Idle))
        assertEquals("Preparando microfone…", analysisStateLabel(AnalysisState.Preparing))
        assertEquals("Ouvindo…", analysisStateLabel(AnalysisState.Listening))
        assertEquals("Pausado", analysisStateLabel(AnalysisState.Paused))
        assertEquals("Analisando…", analysisStateLabel(AnalysisState.Processing))
        assertEquals(
            "Resultado pronto",
            analysisStateLabel(AnalysisState.Result(metrics(), feedback())),
        )
        assertEquals(
            "Serviço de voz interrompeu",
            analysisStateLabel(AnalysisState.Interrupted("sem microfone")),
        )
    }

    @Test
    fun analiseAtivaIncluiPreparacaoEscutaPausaInterrupcaoEProcessamento() {
        assertTrue(isAnalysisActive(AnalysisState.Preparing))
        assertTrue(isAnalysisActive(AnalysisState.Listening))
        assertTrue(isAnalysisActive(AnalysisState.Paused))
        assertTrue(isAnalysisActive(AnalysisState.Interrupted("sem serviço")))
        assertTrue(isAnalysisActive(AnalysisState.Processing))
        org.junit.Assert.assertFalse(isAnalysisActive(AnalysisState.Idle))
    }

    @Test
    fun resultadoCarregaMetricasFeedbackEAvisoOpcional() {
        val result = AnalysisState.Result(metrics(), feedback(), warning = "STT parcial")
        assertEquals(130, result.metrics.wpm)
        assertEquals(listOf("Continue assim."), result.feedback.howToImprove)
        assertEquals("STT parcial", result.warning)
    }

    @Test
    fun acumuladorConcatenaSegmentosEDeduplica() {
        val acc = SpeechTranscriptAccumulator()
        assertEquals("", acc.transcript())
        acc.addFinal("Primeiro segmento.")
        acc.addFinal("Segundo segmento.")
        acc.addFinal("Segundo segmento.")
        assertEquals("Primeiro segmento. Segundo segmento.", acc.transcript())
        acc.clear()
        assertEquals("", acc.transcript())
    }

    @Test
    fun acumuladorIgnoraVazioEPontuacao() {
        val acc = SpeechTranscriptAccumulator()
        acc.addFinal("  ")
        acc.addFinal("— ...")
        assertEquals("", acc.transcript())
        acc.addFinal("")
        assertEquals("", acc.transcript())
    }
}
