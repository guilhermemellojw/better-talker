package com.bettertalker.app.domain.coach

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * P40-C.9 — confirmação de fala durante pausa explícita.
 * Cobre o timer real; o encaminhamento do StageViewModel é verificado por inspeção
 * (collector Paused -> beginSpeech) e não é reivindicado aqui como integração completa de VM.
 */
class P40C9PausedSpeechConfirmationTest {

    // 1. Release 2s, detecção 3s, pausa 5s, confirmação 6s, retomada 8s, stop 10s: 4s.
    @Test
    fun confirmacaoDurantePausaPreservaIntervaloAnterior() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 5_000L
        t.pause()
        now = 6_000L
        t.beginSpeech(atMs = 3_000L) // confirmação durante pausa
        now = 8_000L
        t.resume()
        now = 10_000L
        t.pause()
        t.setSpeechStopAt(10_000L)
        assertEquals(4L, t.speechSeconds())
    }

    // 2. Mesmo cenário, confirmação somente após retomada: 4s.
    @Test
    fun confirmacaoAposRetomadaPreservaIntervaloAnterior() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 5_000L
        t.pause()
        now = 8_000L
        t.resume()
        now = 9_000L
        t.beginSpeech(atMs = 3_000L) // confirmação após retomada
        now = 10_000L
        t.pause()
        t.setSpeechStopAt(10_000L)
        assertEquals(4L, t.speechSeconds())
    }

    // 3. Mesmo cenário, confirmação após stop: 4s.
    @Test
    fun confirmacaoAposStopPreservaIntervaloAnterior() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 5_000L
        t.pause()
        now = 8_000L
        t.resume()
        now = 10_000L
        t.pause()
        t.setSpeechStopAt(10_000L)
        now = 12_000L
        t.beginSpeech(atMs = 3_000L) // confirmação tardia após stop
        assertEquals(4L, t.speechSeconds())
    }

    // 4. Stop durante pausa: preservar somente os 2s legítimos anteriores.
    @Test
    fun stopDurantePausaPreservaSomenteIntervaloAnterior() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 5_000L
        t.pause()
        now = 6_000L
        t.setSpeechStopAt(6_000L) // stop durante pausa
        now = 7_000L
        t.beginSpeech(atMs = 3_000L)
        assertEquals(2L, t.speechSeconds())
    }

    // 5. Confirmação duplicada: não somar novamente.
    @Test
    fun confirmacaoDuplicadaNaoSomaNovamente() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 5_000L
        t.pause()
        now = 6_000L
        t.beginSpeech(atMs = 3_000L)
        now = 7_000L
        t.beginSpeech(atMs = 3_000L) // duplicada
        now = 8_000L
        t.resume()
        now = 10_000L
        t.pause()
        t.setSpeechStopAt(10_000L)
        assertEquals(4L, t.speechSeconds())
    }

    // 6. Validar WPM com computeSpeechMetrics produtivo.
    @Test
    fun wpmUsaComputeSpeechMetricsProdutivo() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 5_000L
        t.pause()
        now = 6_000L
        t.beginSpeech(atMs = 3_000L)
        now = 8_000L
        t.resume()
        now = 10_000L
        t.pause()
        t.setSpeechStopAt(10_000L)
        val speechSec = t.speechSeconds().toInt()
        assertEquals(4, speechSec)
        val metrics = computeSpeechMetrics(
            transcript = "uma duas tres quatro cinco seis sete oito",
            targetText = "uma duas tres quatro cinco seis sete oito",
            speechDurationSec = speechSec,
            sessionDurationSec = t.sessionSeconds().toInt(),
        )
        assertEquals(4, metrics.speechDurationSec)
        assertEquals(120, metrics.wpm) // 8 palavras em 4s = 120 wpm
    }

    // 7. Regressões C7/C8 (cenários-chave representativos).
    @Test
    fun regressaoC7ConfirmacaoTardiaAposStop() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 1_000L
        t.beginListeningAfterPrepare(1_000L)
        now = 8_000L
        t.setSpeechStopAt(8_000L)
        now = 10_000L
        t.beginSpeech(atMs = 3_000L)
        assertEquals(5L, t.speechSeconds())
    }

    @Test
    fun regressaoC8ClampLiberacao() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 5_000L
        t.beginListeningAfterPrepare(5_000L)
        now = 10_000L
        t.setSpeechStopAt(10_000L)
        now = 12_000L
        t.beginSpeech(atMs = 2_000L)
        assertEquals(5L, t.speechSeconds())
    }
}
