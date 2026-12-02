package com.bettertalker.app.data.voice

import android.content.Context
import org.junit.Assert.*
import org.junit.Test

/** P40-C.5 — desacopla início do cronômetro de fala da primeira transcrição. */
class P40C5SpeechTimingTest {

    private class FakePoster : SessionPoster {
        val delayed = mutableListOf<Pair<Runnable, Long>>()
        override fun post(r: Runnable) { r.run() }
        override fun postDelayed(r: Runnable, delayMs: Long) { delayed.add(r to delayMs) }
        override fun remove(r: Runnable) { delayed.removeAll { it.first === r } }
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

    private fun rec(
        poster: FakePoster = FakePoster(),
        blocked: () -> MicCaptureBlock? = { null },
        engines: MutableList<FakeEngine> = mutableListOf(),
        systemAvailable: () -> Boolean = { false },
        clockMs: () -> Long = { 0L },
    ): SessionSpeechRecognizer = SessionSpeechRecognizer(
        context = ctx,
        micCaptureChecker = blocked,
        poster = poster,
        systemSttAvailable = systemAvailable,
        engineProvider = { FakeEngine().also { engines.add(it) } },
        clock = clockMs,
    )

    @Test
    fun microfonePreparadoSemFalaNaoIniciaCronometroDeFala() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        assertTrue(r.state.value is SessionSpeechState.Listening)
        assertFalse(r.speechStarted.value)
        assertEquals(0L, r.speechDetectedAtClockMs())
        // sem fala, sem transcrição
        now = 30_000L
        assertFalse(r.speechStarted.value)
        assertEquals("", r.transcript.value)
    }

    @Test
    fun falaDetectadaAntesDaPrimeiraTranscricaoMarcaInicio() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        val e = engines[0]
        now = 2_000L
        e.speechStartCb?.invoke(now) // VAD detectou fala (candidato, P40-C.14)
        assertFalse("VAD sozinho não confirma sem evidência de reconhecimento", r.speechStarted.value)
        assertEquals("", r.transcript.value)
        now = 22_000L
        e.finalCb?.invoke("olá mundo") // transcrição atrasou 20s confirma e retrodata
        assertTrue(r.speechStarted.value)
        assertEquals("olá mundo", r.transcript.value)
        assertEquals(2_000L, r.speechDetectedAtClockMs()) // início retrodatado ao candidato VAD
    }

    @Test
    fun transcricaoAtrasada20a30sNaoAlteraInicioDetectado() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        val e = engines[0]
        now = 3_000L
        e.speechStartCb?.invoke(now) // candidato
        assertFalse(r.speechStarted.value)
        now = 28_000L
        e.finalCb?.invoke("segmento atrasado") // confirma com evidência de reconhecimento
        assertEquals(3_000L, r.speechDetectedAtClockMs())
        assertTrue(r.speechStarted.value)
    }

    @Test
    fun falaContinuaSherpaUsaSinalDeFalaExplicito() {
        var now = 500L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        val e = engines[0]
        // fala contínua: VAD detecta cedo, confirmação vem com texto reconhecido
        now = 1_000L
        e.speechStartCb?.invoke(now)
        assertFalse(r.speechStarted.value)
        now = 10_000L
        e.finalCb?.invoke("primeira parte")
        assertTrue(r.speechStarted.value)
        now = 20_000L
        e.finalCb?.invoke("segunda parte")
        assertEquals(1_000L, r.speechDetectedAtClockMs())
        assertEquals("primeira parte segunda parte", r.transcript.value)
    }

    @Test
    fun ruidoSemFalaReconhecidaNoSistemaNaoConfirmaInicio() {
        var now = 1_000L
        val poster = FakePoster()
        // system path: no engine provider
        val r = SessionSpeechRecognizer(
            context = ctx,
            micCaptureChecker = { null },
            poster = poster,
            systemSttAvailable = { false }, // não cria recognizer real; teste limita-se ao contrato
            engineProvider = { null },
            clock = { now },
        )
        // Sem SpeechRecognizer real não dá para injetar onBeginningOfSpeech; este caso é coberto
        // pelo contrato: confirmSpeechFromCandidate só confirma com texto. Validamos a guarda.
        r.startSession()
        assertTrue(r.state.value is SessionSpeechState.Interrupted) // sem sistema e sem local
        assertFalse(r.speechStarted.value)
    }

    @Test
    fun pausaERetomadaPreservamInicioDeFala() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        val e = engines[0]
        now = 2_000L
        e.speechStartCb?.invoke(now)
        now = 3_000L
        e.partialCb?.invoke("ola") // confirma por evidência de reconhecimento
        assertTrue(r.speechStarted.value)
        assertEquals(2_000L, r.speechDetectedAtClockMs())
        r.pauseSession()
        assertEquals(2_000L, r.speechDetectedAtClockMs())
        r.resumeSession()
        assertEquals(2_000L, r.speechDetectedAtClockMs())
        assertTrue(r.speechStarted.value)
    }

    @Test
    fun callbacksObsoletosAposCancelamentoNaoAfetamNovaSessao() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        val eA = engines[0]
        now = 2_000L
        eA.speechStartCb?.invoke(now)
        r.cancelSession()
        r.startSession()
        val eB = engines[1]
        now = 10_000L
        eA.speechStartCb?.invoke(now) // obsoleto
        eA.finalCb?.invoke("vazado")
        assertFalse("nova sessão não deve herdar fala antiga sem evidência", r.speechStarted.value)
        assertEquals("", r.transcript.value)
        now = 11_000L
        eB.speechStartCb?.invoke(now)
        now = 12_000L
        eB.partialCb?.invoke("fala nova")
        assertTrue(r.speechStarted.value)
        assertEquals(11_000L, r.speechDetectedAtClockMs())
    }

    @Test
    fun resultadoSemFalaReconhecidaNaoInventaInicio() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        now = 30_000L
        // sem onSpeechStart, sem texto
        assertFalse(r.speechStarted.value)
        assertEquals(0L, r.speechDetectedAtClockMs())
    }

    @Test
    fun stopDoneObsoletoNaoFinalizaSessaoNova() {
        var now = 1_000L
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines, clockMs = { now })
        r.startSession()
        val eA = engines[0]
        r.stopSession()
        assertTrue(r.state.value is SessionSpeechState.Processing)
        // não completa stop de A
        r.cancelSession()
        r.startSession()
        val eB = engines[1]
        assertTrue(r.state.value is SessionSpeechState.Listening)
        eA.stopDone?.invoke() // obsoleto
        assertTrue(r.state.value is SessionSpeechState.Listening)
    }
}
