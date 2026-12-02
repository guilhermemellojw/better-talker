package com.bettertalker.app.data.voice

import android.content.Context
import com.bettertalker.app.domain.coach.SpeechSessionTimer
import org.junit.Assert.*
import org.junit.Test

/** P40-C.14 — confirmação de fala separa atividade sonora, candidato e fala confirmada. */
class P40C14SpeechConfirmationTest {

    private class FakePoster : SessionPoster {
        val delayed = mutableListOf<Pair<Runnable, Long>>()
        override fun post(r: Runnable) { r.run() }
        override fun postDelayed(r: Runnable, delayMs: Long) { delayed.add(r to delayMs) }
        override fun remove(r: Runnable) { delayed.removeAll { it.first === r } }
    }

    private class FakeEngine(var available: Boolean = true) : SttEngine {
        override val modelState = SttEngine.ModelState.READY
        override val modelSizeBytes = 1L
        var starts = 0; var stops = 0; var cancels = 0; var markReleased = 0
        var readyCb: (() -> Unit)? = null
        var speechStartCb: ((Long) -> Unit)? = null
        var partialCb: ((String) -> Unit)? = null
        var finalCb: ((String) -> Unit)? = null
        var errorCb: ((String) -> Unit)? = null
        var segmentBoundaryCb: (() -> Unit)? = null
        var stopDone: (() -> Unit)? = null
        override fun start(onReady: () -> Unit, onSpeechStart: (Long) -> Unit, onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit, onSegmentBoundary: () -> Unit, onSegmentResult: (String, Long, Boolean) -> Unit) {
            starts++; readyCb = onReady; speechStartCb = onSpeechStart; partialCb = onPartial; finalCb = onFinal; errorCb = onError; segmentBoundaryCb = onSegmentBoundary; onReady()
        }
        override fun pause() {}
        override fun resume() { readyCb?.invoke() }
        override fun stop(onDone: (() -> Unit)?) { stops++; stopDone = onDone }
        override fun cancel() { cancels++ }
        override fun release() {}
        override fun markCaptureReleased() { markReleased++ }
        override fun isAvailable(): Boolean = available
    }

    private val ctx: Context? = null
    private fun localRec(engines: MutableList<FakeEngine>, clockMs: () -> Long): SessionSpeechRecognizer =
        SessionSpeechRecognizer(context = ctx, micCaptureChecker = { null }, poster = FakePoster(), systemSttAvailable = { false }, engineProvider = { FakeEngine().also { engines.add(it) } }, clock = clockMs)

    @Test
    fun preparacaoCountdownSilencioNaoConfirmaFala() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        val timer = SpeechSessionTimer { now }
        r.startSession(); timer.start()
        r.setSpeechConfirmationEnabled(false) // preparação/countdown
        val e = engines[0]
        now = 2_000L; e.speechStartCb?.invoke(now) // transiente
        now = 3_000L; e.partialCb?.invoke("") // sem texto
        now = 5_000L
        assertFalse(r.speechStarted.value)
        assertEquals(0L, timer.speechSeconds())
        // liberação
        now = 6_000L
        r.setSpeechConfirmationEnabled(true)
        timer.beginListeningAfterPrepare(6_000L)
        now = 33_000L
        assertFalse("silêncio após liberação não deve confirmar", r.speechStarted.value)
        assertEquals(0L, timer.speechSeconds())
    }

    @Test
    fun eventosAntesDaLiberacaoNaoContaminamDepoisDaLiberacao() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        val timer = SpeechSessionTimer { now }
        r.startSession(); timer.start()
        r.setSpeechConfirmationEnabled(false)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 2_000L; e.partialCb?.invoke("ruido") // antes da liberação
        assertFalse(r.speechStarted.value)
        now = 5_000L
        r.setSpeechConfirmationEnabled(true)
        timer.beginListeningAfterPrepare(5_000L)
        // candidato antigo foi limpo; nova fala confirma no momento correto
        now = 8_000L; e.speechStartCb?.invoke(8_000L)
        now = 9_000L; e.partialCb?.invoke("fala real")
        assertTrue(r.speechStarted.value)
        assertEquals(8_000L, r.speechDetectedAtClockMs())
        timer.beginSpeech(r.speechDetectedAtClockMs())
        now = 14_000L
        assertEquals(6L, timer.speechSeconds())
    }

    @Test
    fun ruidoSemPalavrasNaoConfirmaFala() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        val timer = SpeechSessionTimer { now }
        r.startSession(); timer.start(); timer.beginListeningAfterPrepare(0L)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L) // VAD
        now = 2_000L; e.finalCb?.invoke("") // segmento sem texto
        now = 3_000L; e.finalCb?.invoke("   ")
        now = 74_000L
        assertFalse("ruído sem reconhecimento não deve confirmar", r.speechStarted.value)
        assertEquals(0L, timer.speechSeconds())
    }

    @Test
    fun falaContinuaEFragmentadaPreservaInicioECronometro() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        val timer = SpeechSessionTimer { now }
        r.startSession(); timer.start(); timer.beginListeningAfterPrepare(0L)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 2_000L; e.partialCb?.invoke("ola")
        timer.beginSpeech(r.speechDetectedAtClockMs())
        now = 5_000L; e.finalCb?.invoke("ola mundo")
        now = 7_000L; e.speechStartCb?.invoke(7_000L) // fragmento - já confirmado, não move
        now = 8_000L; e.finalCb?.invoke("continuacao")
        now = 12_000L
        assertEquals(1_000L, r.speechDetectedAtClockMs())
        assertEquals(11L, timer.speechSeconds())
        assertTrue(r.transcript.value.contains("ola mundo"))
    }

    @Test
    fun falaCurtaSeguidaDeStopContaAteStop() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        val timer = SpeechSessionTimer { now }
        r.startSession(); timer.start(); timer.beginListeningAfterPrepare(0L)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 2_000L; e.partialCb?.invoke("oi")
        timer.beginSpeech(r.speechDetectedAtClockMs())
        now = 3_500L
        timer.setSpeechStopAt(3_500L)
        r.stopSession()
        e.finalCb?.invoke("oi")
        e.stopDone?.invoke()
        assertTrue("fala curta deve contar até stop", timer.speechSeconds() in 2L..3L)
    }

    @Test
    fun pausaERetomadaNaoContaminamComEventosAntigos() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        val timer = SpeechSessionTimer { now }
        r.startSession(); timer.start(); timer.beginListeningAfterPrepare(0L)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 2_000L; e.partialCb?.invoke("fala")
        timer.beginSpeech(r.speechDetectedAtClockMs())
        now = 5_000L; timer.pause(); r.pauseSession(); r.setSpeechConfirmationEnabled(false)
        now = 20_000L // pausa longa com ruído
        e.speechStartCb?.invoke(10_000L) // obsoleto durante pausa
        assertTrue(r.speechDetectedAtClockMs() == 1_000L)
        r.setSpeechConfirmationEnabled(false)
        r.resumeSession()
        now = 21_000L
        r.setSpeechConfirmationEnabled(true); timer.resume()
        now = 23_000L; e.speechStartCb?.invoke(23_000L)
        now = 24_000L; e.partialCb?.invoke("voltei")
        assertEquals("início original preservado", 1_000L, r.speechDetectedAtClockMs())
    }

    // P40-C.14 Final Delivery Gate
    @Test
    fun liberacaoDescartaAudioPreReleaseNoMotor() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        r.startSession(); r.setSpeechConfirmationEnabled(false)
        now = 5_000L
        r.setSpeechConfirmationEnabled(true)
        assertEquals(1, engines[0].markReleased)
        assertFalse(r.speechStarted.value)
    }

    @Test
    fun candidatoAntigoDeRuidoNaoRetrodataFalaReal() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        val timer = SpeechSessionTimer { now }
        r.startSession(); timer.start(); timer.beginListeningAfterPrepare(0L)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L) // ruído
        now = 2_000L; e.finalCb?.invoke("") // segmento sem texto
        e.segmentBoundaryCb?.invoke() // intervalo acústico terminou sem confirmação
        now = 5_000L; e.speechStartCb?.invoke(5_000L) // fala real
        now = 6_000L; e.partialCb?.invoke("fala real")
        assertTrue(r.speechStarted.value)
        assertEquals("não deve retrodatadar ao ruído antigo", 5_000L, r.speechDetectedAtClockMs())
    }

    @Test
    fun fragmentoEspurioDeUmCaractereNaoConfirmaMasPalavraCurtaLegitimaConfirma() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        r.startSession(); r.setSpeechConfirmationEnabled(true)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 2_000L; e.partialCb?.invoke("x")
        assertFalse("fragmento espúrio não confirma", r.speechStarted.value)
        now = 3_000L; e.partialCb?.invoke("é")
        assertTrue("palavra curta legítima confirma", r.speechStarted.value)
        assertEquals(1_000L, r.speechDetectedAtClockMs())
    }

    @Test
    fun latenciaDeConfirmacaoEhMedida() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        r.startSession(); r.setSpeechConfirmationEnabled(true)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 3_500L; e.partialCb?.invoke("teste")
        assertTrue(r.speechStarted.value)
        assertEquals(2500L, r.speechConfirmationLatencyMs())
    }
}
