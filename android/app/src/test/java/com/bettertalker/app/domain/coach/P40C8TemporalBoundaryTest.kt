package com.bettertalker.app.domain.coach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** P40-C.8 — fechamento de limites temporais (F3-R1). */
class P40C8TemporalBoundaryTest {

    // 1. Detecção 2s, liberação 5s, stop 10s, confirmação 12s: duração 5s.
    @Test
    fun lateConfirmClampsToReleaseBoundary() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 5_000L
        t.beginListeningAfterPrepare(5_000L)
        now = 10_000L
        t.setSpeechStopAt(10_000L)
        now = 12_000L
        t.beginSpeech(atMs = 2_000L) // detecção antes da liberação
        assertEquals(5L, t.speechSeconds())
    }

    // 2. Mesmo cenário com confirmação antes do stop.
    @Test
    fun normalConfirmClampsToReleaseBoundary() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 5_000L
        t.beginListeningAfterPrepare(5_000L)
        now = 7_000L
        t.beginSpeech(atMs = 2_000L) // confirmação antes do stop, mas antes da liberação
        now = 10_000L
        t.pause()
        t.setSpeechStopAt(10_000L)
        assertEquals(5L, t.speechSeconds())
    }

    // 3. Stop antes da liberação: duração zero.
    @Test
    fun stopBeforeReleaseYieldsZero() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 3_000L
        t.setSpeechStopAt(3_000L)
        now = 4_000L
        t.beginSpeech(atMs = 2_000L)
        assertEquals(0L, t.speechSeconds())
    }

    // 4. Liberação sem countdown.
    @Test
    fun releaseWithoutCountdownSetsLowerBound() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 5_000L
        t.markAnalysisReleased(5_000L)
        t.beginListeningAfterPrepare(5_000L) // caminho sem countdown pode chamar também
        now = 6_000L
        t.beginSpeech(atMs = 1_000L)
        now = 10_000L
        t.pause()
        t.setSpeechStopAt(10_000L)
        assertEquals(5L, t.speechSeconds())
    }

    // 5. Silêncio inicial após liberação.
    @Test
    fun silenceAfterReleaseDoesNotCountUntilSpeech() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 5_000L
        t.beginListeningAfterPrepare(5_000L)
        now = 8_000L
        t.beginSpeech(atMs = 8_000L) // fala só em 8s
        now = 12_000L
        t.pause()
        t.setSpeechStopAt(12_000L)
        assertEquals(4L, t.speechSeconds())
    }

    // 6. Confirmação legítima durante pausa explícita.
    @Test
    fun lateConfirmDuringExplicitPausePreservesPrePauseInterval() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 5_000L
        t.pause() // pausa explícita em 5s
        now = 8_000L
        t.resume()
        now = 10_000L
        t.setSpeechStopAt(10_000L)
        now = 12_000L
        t.beginSpeech(atMs = 3_000L) // confirmação tardia; fala legítima 3-5 e 8-10 = 4s
        assertEquals(4L, t.speechSeconds())
    }

    // 7. Retomada e encerramento.
    @Test
    fun resumeAndStopPreserveBoundaries() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 1_000L
        t.beginListeningAfterPrepare(1_000L)
        now = 2_000L
        t.beginSpeech(atMs = 2_000L)
        now = 4_000L
        t.pause()
        now = 6_000L
        t.resume()
        now = 9_000L
        t.pause()
        t.setSpeechStopAt(9_000L)
        assertEquals(5L, t.speechSeconds()) // 2-4 + 6-9
    }

    // 8. Confirmações duplicadas.
    @Test
    fun duplicateConfirmationsDoNotDoubleCount() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 2_000L
        t.beginListeningAfterPrepare(2_000L)
        now = 3_000L
        t.beginSpeech(atMs = 3_000L)
        now = 7_000L
        t.beginSpeech(atMs = 3_000L) // duplicada
        t.pause()
        t.setSpeechStopAt(7_000L)
        assertEquals(4L, t.speechSeconds())
    }

    // 9. Reset e nova sessão.
    @Test
    fun resetClearsReleaseAndStopBoundaries() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 5_000L
        t.beginListeningAfterPrepare(5_000L)
        now = 10_000L
        t.setSpeechStopAt(10_000L)
        t.beginSpeech(atMs = 2_000L)
        assertEquals(5L, t.speechSeconds())
        t.reset()
        assertEquals(0L, t.speechSeconds())
        assertEquals(0L, t.sessionSeconds())
        assertFalse(t.isRunning)
        // nova sessão não deve herdar limites
        now = 20_000L
        t.start()
        now = 21_000L
        t.beginListeningAfterPrepare(21_000L)
        now = 22_000L
        t.beginSpeech(atMs = 22_000L)
        now = 25_000L
        t.pause()
        t.setSpeechStopAt(25_000L)
        assertEquals(3L, t.speechSeconds())
    }

    // 10. Métricas usando computeSpeechMetrics produtivo.
    @Test
    fun metricsUseProductiveComputeSpeechMetrics() {
        var now = 0L
        val t = SpeechSessionTimer { now }
        t.start()
        now = 5_000L
        t.beginListeningAfterPrepare(5_000L)
        now = 10_000L
        t.setSpeechStopAt(10_000L)
        now = 12_000L
        t.beginSpeech(atMs = 2_000L) // clamp para 5s
        val speechSec = t.speechSeconds().toInt()
        val metrics = computeSpeechMetrics(
            transcript = "uma duas tres quatro cinco seis sete oito nove dez",
            targetText = "uma duas tres quatro cinco seis sete oito nove dez",
            speechDurationSec = speechSec,
            sessionDurationSec = t.sessionSeconds().toInt(),
        )
        assertEquals(5, metrics.speechDurationSec)
        assertTrue(metrics.wpm > 0)
        assertEquals(120, metrics.wpm) // 10 palavras em 5s = 120 wpm
    }
}
