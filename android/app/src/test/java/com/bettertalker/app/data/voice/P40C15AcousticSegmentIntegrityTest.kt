package com.bettertalker.app.data.voice

import android.content.Context
import com.bettertalker.app.domain.coach.SpeechSessionTimer
import org.junit.Assert.*
import org.junit.Test

/** P40-C.15 — integridade de segmento acústico, ordenação assíncrona e atomicidade de liberação. */
class P40C15AcousticSegmentIntegrityTest {

    private class FakePoster : SessionPoster {
        val delayed = mutableListOf<Pair<Runnable, Long>>()
        override fun post(r: Runnable) { r.run() }
        override fun postDelayed(r: Runnable, delayMs: Long) { delayed.add(r to delayMs) }
        override fun remove(r: Runnable) { delayed.removeAll { it.first === r } }
    }

    private class FakeEngine(var available: Boolean = true) : SttEngine {
        override val modelState = SttEngine.ModelState.READY
        override val modelSizeBytes = 1L
        var starts = 0; var markReleased = 0
        var readyCb: (() -> Unit)? = null
        var speechStartCb: ((Long) -> Unit)? = null
        var partialCb: ((String) -> Unit)? = null
        var finalCb: ((String) -> Unit)? = null
        var errorCb: ((String) -> Unit)? = null
        var segmentBoundaryCb: (() -> Unit)? = null
        var segmentResultCb: ((String, Long, Boolean) -> Unit)? = null
        var stopDone: (() -> Unit)? = null
        override fun start(onReady: () -> Unit, onSpeechStart: (Long) -> Unit, onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit, onSegmentBoundary: () -> Unit, onSegmentResult: (String, Long, Boolean) -> Unit) {
            starts++; readyCb = onReady; speechStartCb = onSpeechStart; partialCb = onPartial; finalCb = onFinal; errorCb = onError; segmentBoundaryCb = onSegmentBoundary; segmentResultCb = onSegmentResult; onReady()
        }
        override fun pause() {}
        override fun resume() { readyCb?.invoke() }
        override fun stop(onDone: (() -> Unit)?) { stopDone = onDone }
        override fun cancel() {}
        override fun release() {}
        override fun markCaptureReleased() { markReleased++ }
        override fun isAvailable(): Boolean = available
    }

    private val ctx: Context? = null
    private fun localRec(engines: MutableList<FakeEngine>, clockMs: () -> Long): SessionSpeechRecognizer =
        SessionSpeechRecognizer(context = ctx, micCaptureChecker = { null }, poster = FakePoster(), systemSttAvailable = { false }, engineProvider = { FakeEngine().also { engines.add(it) } }, clock = clockMs)

    private fun systemRec(poster: FakePoster = FakePoster(), clockMs: () -> Long = { 0L }): SessionSpeechRecognizer =
        SessionSpeechRecognizer(context = ctx, micCaptureChecker = { null }, poster = poster, systemSttAvailable = { true }, engineProvider = { null }, clock = clockMs)

    // Finding 1: após finalização interna, novo intervalo sustentado deve rearme candidato.
    @Test
    fun vadRearmeiaCandidatoAposFinalizacaoInternaComFalaNova() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 200)
        val speech = FloatArray(8000) { 0.5f } // 500ms fala
        val silence = FloatArray(6400) { 0.0f } // 400ms silêncio >= 200ms
        val speech2 = FloatArray(8000) { 0.5f } // nova fala sustentada no mesmo feed
        val chunk = speech + silence + speech2
        val segments = vad.feed(chunk)
        assertTrue("deve emitir segmento finalizado", segments.isNotEmpty())
        assertTrue("novo intervalo sustentado após finalização deve ser detectável", vad.hasSustainedSpeech)
    }

    // Finding 2: resultado assíncrono de segmento pré-liberação não confirma após liberação.
    @Test
    fun resultadoSegmentoPreReleaseNaoConfirmaAposLiberacao() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        r.startSession(); r.setSpeechConfirmationEnabled(false)
        now = 5_000L
        r.setSpeechConfirmationEnabled(true) // liberação em 5s
        val e = engines[0]
        // resultado tardio de segmento capturado antes da liberação
        now = 6_000L
        e.segmentResultCb?.invoke("fala antiga", 3_000L, true)
        assertFalse("segmento pré-liberação não deve confirmar", r.speechStarted.value)
        assertEquals(0L, r.speechDetectedAtClockMs())
    }

    // Finding 2: confirmação vinculada ao segmento correto, não ao candidato mutável atual.
    @Test
    fun confirmacaoVinculadaAoSegmentoCorretoComOrdenacaoAssincrona() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        r.startSession(); r.setSpeechConfirmationEnabled(true)
        val e = engines[0]
        // segmento A: onset 1s
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 2_000L; e.segmentBoundaryCb?.invoke() // A terminou sem confirmação
        // segmento B: onset 5s
        now = 5_000L; e.speechStartCb?.invoke(5_000L)
        now = 6_000L; e.segmentResultCb?.invoke("fala b", 5_000L, true)
        assertTrue(r.speechStarted.value)
        assertEquals("deve usar candidato do segmento B", 5_000L, r.speechDetectedAtClockMs())
        assertEquals(1000L, r.speechConfirmationLatencyMs())
    }

    // Finding 2: resultado tardio do segmento antigo pode confirmar com seu próprio candidato se válido.
    @Test
    fun resultadoTardioDeSegmentoValidoConfirmaComCandidatoDoSegmento() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        r.startSession(); r.setSpeechConfirmationEnabled(true)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        now = 2_000L; e.segmentBoundaryCb?.invoke()
        // decode atrasado do segmento A chega depois do boundary
        now = 4_000L; e.segmentResultCb?.invoke("fala tardia", 1_000L, true)
        assertTrue(r.speechStarted.value)
        assertEquals(1_000L, r.speechDetectedAtClockMs())
    }

    // Finding 3: onResults do sistema não confirma fragmento espúrio de 1 char.
    @Test
    fun sistemaOnResultsNaoConfirmaFragmentoEspurio() {
        var now = 0L
        val poster = FakePoster()
        val r = systemRec(poster = poster, clockMs = { now })
        r.startSession(); r.setSpeechConfirmationEnabled(true)
        r.testSetSystemListening()
        now = 2_000L
        r.testSimulateSystemFinal("x")
        assertFalse("fragmento espúrio não deve confirmar", r.speechStarted.value)
        now = 3_000L
        r.testSimulateSystemFinal("oi")
        assertTrue(r.speechStarted.value)
    }

    // Finding 4: markCaptureReleased é invocado e estado pré-liberação é limpo.
    @Test
    fun markCaptureReleasedLimpaEstadoPreRelease() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines) { now }
        r.startSession(); r.setSpeechConfirmationEnabled(false)
        val e = engines[0]
        now = 1_000L; e.speechStartCb?.invoke(1_000L)
        assertEquals(0L, r.speechDetectedAtClockMs())
        now = 5_000L
        r.setSpeechConfirmationEnabled(true)
        assertEquals(1, e.markReleased)
        // candidato antigo não deve ser confirmável
        now = 6_000L
        e.segmentResultCb?.invoke("ruido", 1_000L, true)
        assertFalse(r.speechStarted.value)
    }
}
