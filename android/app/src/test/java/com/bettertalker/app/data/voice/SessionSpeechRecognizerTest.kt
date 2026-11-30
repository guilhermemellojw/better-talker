package com.bettertalker.app.data.voice

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * O acumulador é a parte pura do SessionSpeechRecognizer: pausar/retomar não
 * pode perder o texto; só o descarte explícito limpa.
 */
class SessionSpeechRecognizerTest {

    @Test
    fun pausaERetomadaPreservamTranscricao() {
        val acc = SpeechTranscriptAccumulator()
        acc.addFinal("Primeiro trecho.")
        // "pausa" no app não toca no acumulador; retomar adiciona o próximo.
        acc.addFinal("Segundo trecho.")
        assertEquals("Primeiro trecho. Segundo trecho.", acc.transcript())
    }

    @Test
    fun descarteExplicitoLimpaTranscricao() {
        val acc = SpeechTranscriptAccumulator()
        acc.addFinal("Texto que será descartado.")
        acc.clear()
        assertEquals("", acc.transcript())
    }

    @Test
    fun silencioNaoAdicionaTexto() {
        val acc = SpeechTranscriptAccumulator()
        acc.addFinal("")
        acc.addFinal("— ...")
        assertEquals("", acc.transcript())
    }

    // P36D-N1 — microfone silenciado/revogado externamente: sem fala detectada,
    // erros NO_MATCH/SPEECH_TIMEOUT repetidos não devem manter "Ouvindo…" para sempre.

    @Test
    fun silencioSemFalaDetectadaInterrompeAposLimite() {
        val limit = SessionSpeechRecognizer.SILENT_NO_SPEECH_LIMIT
        assertEquals(false, shouldInterruptAfterSilentNoSpeech(speechStarted = false, silentNoSpeechCount = limit - 1))
        assertEquals(true, shouldInterruptAfterSilentNoSpeech(speechStarted = false, silentNoSpeechCount = limit))
        assertEquals(true, shouldInterruptAfterSilentNoSpeech(speechStarted = false, silentNoSpeechCount = limit + 2))
    }

    @Test
    fun silencioComFalaJaDetectadaNaoInterrompePorEsseGuard() {
        val limit = SessionSpeechRecognizer.SILENT_NO_SPEECH_LIMIT
        assertEquals(false, shouldInterruptAfterSilentNoSpeech(speechStarted = true, silentNoSpeechCount = limit))
        assertEquals(false, shouldInterruptAfterSilentNoSpeech(speechStarted = true, silentNoSpeechCount = limit + 10))
    }

    @Test
    fun mensagemDeSilencioSemFalaEAcionavelENaoMencionaOuvindo() {
        val msg = SessionSpeechRecognizer.SILENT_NO_SPEECH_MESSAGE
        assertEquals(true, msg.contains("microfone", ignoreCase = true))
        assertEquals(true, msg.contains("permitido", ignoreCase = true))
        assertEquals(false, msg.contains("Ouvindo", ignoreCase = true))
        assertEquals(false, msg.contains("Santifica-os", ignoreCase = true))
    }
}
