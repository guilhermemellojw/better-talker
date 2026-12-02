package com.bettertalker.app.data.voice

import android.content.Context
import org.junit.Assert.*
import org.junit.Test

/** P40-C.6 — precisão temporal: VAD sustentado (F1) e candidatos system inválidos (F2). */
class P40C6TimingPrecisionTest {

    private class FakePoster : SessionPoster {
        val delayed = mutableListOf<Pair<Runnable, Long>>()
        override fun post(r: Runnable) { r.run() }
        override fun postDelayed(r: Runnable, delayMs: Long) { delayed.add(r to delayMs) }
        override fun remove(r: Runnable) { delayed.removeAll { it.first === r } }
        fun drainByDelay(delayMs: Long) {
            val items = delayed.filter { it.second == delayMs }.toList()
            delayed.removeAll { it.second == delayMs }
            items.forEach { it.first.run() }
        }
    }

    private class FakeEngine(var available: Boolean = true) : SttEngine {
        override val modelState = SttEngine.ModelState.READY
        override val modelSizeBytes = 1L
        var starts = 0; var stops = 0; var cancels = 0; var releases = 0; var resumes = 0
        var readyCb: (() -> Unit)? = null
        var speechStartCb: ((Long) -> Unit)? = null
        var partialCb: ((String) -> Unit)? = null
        var finalCb: ((String) -> Unit)? = null
        var errorCb: ((String) -> Unit)? = null
        var stopDone: (() -> Unit)? = null
        override fun start(onReady: () -> Unit, onSpeechStart: (Long) -> Unit, onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit, onSegmentBoundary: () -> Unit, onSegmentResult: (String, Long, Boolean) -> Unit) {
            starts++; readyCb = onReady; speechStartCb = onSpeechStart; partialCb = onPartial; finalCb = onFinal; errorCb = onError; onReady()
        }
        override fun pause() {}
        override fun resume() { resumes++; readyCb?.invoke() }
        override fun stop(onDone: (() -> Unit)?) { stops++; stopDone = onDone }
        override fun cancel() { cancels++ }
        override fun release() { releases++ }
        override fun isAvailable(): Boolean = available
    }

    private val ctx: Context? = null

    private fun localRec(
        poster: FakePoster = FakePoster(),
        engines: MutableList<FakeEngine> = mutableListOf(),
        clockMs: () -> Long = { 0L },
    ): SessionSpeechRecognizer = SessionSpeechRecognizer(
        context = ctx,
        micCaptureChecker = { null },
        poster = poster,
        systemSttAvailable = { false },
        engineProvider = { FakeEngine().also { engines.add(it) } },
        clock = clockMs,
    )

    private fun systemRec(
        poster: FakePoster = FakePoster(),
        clockMs: () -> Long = { 0L },
    ): SessionSpeechRecognizer = SessionSpeechRecognizer(
        context = ctx,
        micCaptureChecker = { null },
        poster = poster,
        systemSttAvailable = { true },
        engineProvider = { null },
        clock = clockMs,
    )

    // F1 — ruído isolado/curto não deve iniciar cronômetro de fala.
    @Test
    fun ruidoIsoladoNaoSustentaInicioDeFala() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        val noise = FloatArray(1600) { 0.5f } // 100ms < 250ms
        val seg = vad.feed(noise).firstOrNull()
        assertNull(seg)
        assertTrue(vad.hasSpeech)
        assertFalse("ruído curto não deve atingir evidência sustentada", vad.hasSustainedSpeech)
    }

    @Test
    fun atividadeSustentadaIniciaSemAguardarDecodificacao() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        // 500ms de fala contínua (8000 amostras a 16kHz) > 400ms (C.11)
        val speech = FloatArray(8000) { 0.5f }
        val seg = vad.feed(speech).firstOrNull()
        assertNull("não deve finalizar segmento só por fala sustentada", seg)
        assertTrue(vad.hasSustainedSpeech)
    }

    @Test
    fun sherpaNaoDisparaSpeechStartComRuidoCurto() {
        // P40-C.14: onset VAD é candidato; confirmação exige evidência de reconhecimento.
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines = engines, clockMs = { now })
        r.startSession()
        val e = engines[0]
        now = 5_000L
        assertFalse(r.speechStarted.value)
        now = 6_000L
        e.speechStartCb?.invoke(now) // candidato VAD
        assertFalse("VAD sem texto não confirma fala", r.speechStarted.value)
        now = 7_000L
        e.partialCb?.invoke("fala real")
        assertTrue(r.speechStarted.value)
        assertEquals(6_000L, r.speechDetectedAtClockMs())
    }

    // F2 — candidato system não confirmado não contamina novo segmento.
    @Test
    fun candidatoNaoConfirmadoNaoContaminaNovoSegmento() {
        var now = 1_000L
        val poster = FakePoster()
        val r = systemRec(poster = poster, clockMs = { now })
        r.startSession()
        r.testSetSystemListening()
        now = 2_000L
        r.testSimulateSystemBeginningOfSpeech() // candidato
        now = 3_000L
        r.testSimulateSystemError(android.speech.SpeechRecognizer.ERROR_NO_MATCH) // reinício
        // candidato deve ter sido invalidado; texto no novo ciclo não pode retrodatar para 2s
        now = 8_000L
        r.testSetSystemListening()
        r.testSimulateSystemPartial("texto real")
        assertTrue(r.speechStarted.value)
        assertEquals("não deve usar candidato antigo", 8_000L, r.speechDetectedAtClockMs())
    }

    @Test
    fun pausaExplicitaInvalidaCandidatoNaoConfirmado() {
        var now = 1_000L
        val poster = FakePoster()
        val r = systemRec(poster = poster, clockMs = { now })
        r.startSession()
        r.testSetSystemListening()
        now = 2_000L
        r.testSimulateSystemBeginningOfSpeech()
        r.pauseSession()
        r.resumeSession()
        r.testSetSystemListening()
        now = 9_000L
        r.testSimulateSystemPartial("fala depois")
        assertEquals(9_000L, r.speechDetectedAtClockMs())
    }

    @Test
    fun interrupcaoInvalidaCandidatoNaoConfirmado() {
        var now = 1_000L
        val poster = FakePoster()
        val r = systemRec(poster = poster, clockMs = { now })
        r.startSession()
        r.testSetSystemListening()
        now = 2_000L
        r.testSimulateSystemBeginningOfSpeech()
        r.testSimulateSystemError(android.speech.SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS)
        assertTrue(r.state.value is SessionSpeechState.Interrupted)
        // retomar em estado interrompido com sistema: startListening será postDelayed; só validamos que candidato não vaza
        assertFalse(r.speechStarted.value)
    }

    @Test
    fun falaConfirmadaPreservaInicioNaPausaERetomada() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines = engines, clockMs = { now })
        r.startSession()
        val e = engines[0]
        now = 2_000L
        e.speechStartCb?.invoke(now)
        now = 3_000L
        e.partialCb?.invoke("fala")
        assertTrue(r.speechStarted.value)
        assertEquals(2_000L, r.speechDetectedAtClockMs())
        r.pauseSession()
        now = 20_000L
        r.resumeSession()
        now = 21_000L
        e.speechStartCb?.invoke(now) // não deve mover início confirmado
        e.finalCb?.invoke("tarde")
        assertEquals(2_000L, r.speechDetectedAtClockMs())
        assertEquals("tarde", r.transcript.value)
    }

    @Test
    fun primeiraTranscricaoTardiaNaoDistorceDuracaoConfirmada() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines = engines, clockMs = { now })
        r.startSession()
        val e = engines[0]
        now = 1_000L
        e.speechStartCb?.invoke(now)
        assertFalse(r.speechStarted.value)
        now = 25_000L
        e.finalCb?.invoke("fim tardio")
        assertEquals(1_000L, r.speechDetectedAtClockMs())
        assertTrue(r.speechStarted.value)
    }

    @Test
    fun candidatoConfirmadoNaoEInvalidadoPorReinicio() {
        var now = 1_000L
        val poster = FakePoster()
        val r = systemRec(poster = poster, clockMs = { now })
        r.startSession()
        r.testSetSystemListening()
        now = 2_000L
        r.testSimulateSystemBeginningOfSpeech()
        now = 3_000L
        r.testSimulateSystemPartial("ola") // confirma em 2s
        assertEquals(2_000L, r.speechDetectedAtClockMs())
        now = 4_000L
        r.testSimulateSystemError(android.speech.SpeechRecognizer.ERROR_NO_MATCH) // reinício de segmento
        assertEquals("confirmado deve ser preservado", 2_000L, r.speechDetectedAtClockMs())
    }

    @Test
    fun ruidoSemFalaReconhecidaNoSistemaNaoConfirma() {
        var now = 1_000L
        val poster = FakePoster()
        val r = systemRec(poster = poster, clockMs = { now })
        r.startSession()
        r.testSetSystemListening()
        now = 2_000L
        r.testSimulateSystemBeginningOfSpeech() // ruído/sinal sem texto
        now = 5_000L
        r.testSimulateSystemError(android.speech.SpeechRecognizer.ERROR_NO_MATCH)
        now = 12_000L
        r.testSetSystemListening()
        r.testSimulateSystemPartial("fala real")
        assertTrue(r.speechStarted.value)
        assertEquals("deve confirmar no texto real, não no candidato de ruído", 12_000L, r.speechDetectedAtClockMs())
    }

    @Test
    fun finalizacaoInvalidaCandidatoNaoConfirmado() {
        var now = 1_000L
        val poster = FakePoster()
        val r = systemRec(poster = poster, clockMs = { now })
        r.startSession()
        r.testSetSystemListening()
        now = 2_000L
        r.testSimulateSystemBeginningOfSpeech()
        r.stopSession() // vai para Processing
        // finalize pelo timeout/caminho de system - simula final sem texto
        r.testSimulateSystemFinal("")
        assertFalse(r.speechStarted.value)
        assertEquals(0L, r.speechDetectedAtClockMs())
    }
}
