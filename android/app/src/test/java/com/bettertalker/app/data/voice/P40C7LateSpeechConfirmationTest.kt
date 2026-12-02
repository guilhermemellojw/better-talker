package com.bettertalker.app.data.voice

import android.content.Context
import com.bettertalker.app.domain.coach.SpeechSessionTimer
import org.junit.Assert.*
import org.junit.Test

/** P40-C.7 — confirmação tardia de fala durante Processing não pode perder tempo legítimo. */
class P40C7LateSpeechConfirmationTest {

    private class FakePoster : SessionPoster {
        val delayed = mutableListOf<Pair<Runnable, Long>>()
        override fun post(r: Runnable) { r.run() }
        override fun postDelayed(r: Runnable, delayMs: Long) { delayed.add(r to delayMs) }
        override fun remove(r: Runnable) { delayed.removeAll { it.first === r } }
    }

    private class FakeEngine(var available: Boolean = true) : SttEngine {
        override val modelState = SttEngine.ModelState.READY
        override val modelSizeBytes = 1L
        var starts = 0; var stops = 0; var cancels = 0; var releases = 0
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
        override fun resume() { readyCb?.invoke() }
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

    // 1. Detectada 3s, stop 8s, confirmação 10s => 5s.
    @Test
    fun confirmacaoTardiaDuranteProcessingContaIntervaloValido() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 1_000L
        timer.beginListeningAfterPrepare(1_000L)
        now = 8_000L
        timer.setSpeechStopAt(8_000L) // stop antes de entrar em Processing
        now = 10_000L
        timer.beginSpeech(atMs = 3_000L) // confirmação tardia
        assertEquals(5L, timer.speechSeconds())
    }

    @Test
    fun integracaoLocalConfirmacaoTardiaAposStopContaAteStop() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines = engines, clockMs = { now })
        val timer = SpeechSessionTimer { now }
        r.startSession()
        val e = engines[0]
        timer.start()
        now = 1_000L
        timer.beginListeningAfterPrepare(1_000L)
        // fala detectada em 3s, mas callback só chega durante drain/processing
        now = 8_000L
        timer.setSpeechStopAt(8_000L)
        r.stopSession()
        assertTrue(r.state.value is SessionSpeechState.Processing)
        now = 10_000L
        e.speechStartCb?.invoke(3_000L) // candidato tardio, timestamp de detecção preservado
        e.finalCb?.invoke("fala") // confirmação por evidência de reconhecimento
        timer.beginSpeech(r.speechDetectedAtClockMs())
        e.stopDone?.invoke()
        assertEquals(SessionSpeechState.Idle, r.state.value)
        assertEquals(5L, timer.speechSeconds())
        assertEquals("fala", r.transcript.value)
    }

    // 2. Confirmação antes do stop: não duplicar.
    @Test
    fun confirmacaoAntesDoStopNaoDuplica() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 3_000L
        timer.beginSpeech(atMs = 3_000L)
        now = 8_000L
        timer.pause()
        timer.setSpeechStopAt(8_000L)
        now = 10_000L
        timer.beginSpeech(atMs = 3_000L) // chamada tardia idempotente
        assertEquals(5L, timer.speechSeconds())
    }

    // 3. Confirmação durante Processing: não incluir processamento.
    @Test
    fun confirmacaoDuranteProcessingNaoIncluiProcessamento() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 1_000L
        timer.beginListeningAfterPrepare(1_000L)
        now = 8_000L
        timer.setSpeechStopAt(8_000L)
        now = 15_000L // muito depois, em processing
        timer.beginSpeech(atMs = 3_000L)
        now = 20_000L
        assertEquals("não deve crescer após stop", 5L, timer.speechSeconds())
    }

    // 4. Pausas explícitas e preparação excluídas.
    @Test
    fun pausasEPreparacaoExcluidasNaConfirmacaoTardia() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 0L
        timer.beginListeningAfterPrepare(0L)
        now = 2_000L
        timer.pause() // pausa explícita
        now = 4_000L
        timer.resume()
        now = 9_000L
        timer.setSpeechStopAt(9_000L)
        now = 11_000L
        // fala detectada em 1s (antes da pausa), stop 9s, pausa 2s-4s => 6s
        timer.beginSpeech(atMs = 1_000L)
        assertEquals(6L, timer.speechSeconds())
    }

    @Test
    fun preparacaoNaoContaMesmoComConfirmacaoTardia() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 2_000L
        timer.markSpeechStarted(atMs = 2_000L)
        now = 5_000L
        timer.beginListeningAfterPrepare() // só aqui conta
        now = 10_000L
        timer.setSpeechStopAt(10_000L)
        now = 12_000L
        // mark já existia; ensure beginSpeech idempotent
        timer.beginSpeech(atMs = 2_000L)
        assertEquals(5L, timer.speechSeconds())
    }

    // 5. Sessão sem fala: duração zero.
    @Test
    fun sessaoSemFalaTemDuracaoZero() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 8_000L
        timer.setSpeechStopAt(8_000L)
        now = 12_000L
        assertEquals(0L, timer.speechSeconds())
    }

    // 6. Confirmação sem instante temporal válido: não fabricar duração.
    @Test
    fun confirmacaoAposStopSemEvidenciaAnteriorNaoFabricaDuracao() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 8_000L
        timer.setSpeechStopAt(8_000L)
        now = 10_000L
        timer.beginSpeech(atMs = 10_000L) // detectado depois do stop
        assertEquals(0L, timer.speechSeconds())
    }

    // 7. Callback obsoleto após cancelamento: ignorado.
    @Test
    fun callbackObsoletoAposCancelamentoNaoAfetaTimer() {
        var now = 0L
        val engines = mutableListOf<FakeEngine>()
        val r = localRec(engines = engines, clockMs = { now })
        val timer = SpeechSessionTimer { now }
        r.startSession()
        val eA = engines[0]
        timer.start()
        now = 3_000L
        eA.speechStartCb?.invoke(now)
        timer.beginSpeech(r.speechDetectedAtClockMs())
        r.cancelSession()
        timer.reset()
        timer.start()
        now = 8_000L
        timer.setSpeechStopAt(8_000L)
        now = 10_000L
        eA.speechStartCb?.invoke(now) // obsoleto
        eA.finalCb?.invoke("vazado")
        // timer não deve absorver porque recognizer ignorou callback obsoleto
        if (r.speechStarted.value) timer.beginSpeech(r.speechDetectedAtClockMs())
        assertEquals(0L, timer.speechSeconds())
        assertEquals("", r.transcript.value)
    }

    // 8. WPM calculado com duração corrigida.
    @Test
    fun wpmUsaDuracaoCorrigidaDeConfirmacaoTardia() {
        var now = 0L
        val timer = SpeechSessionTimer { now }
        timer.start()
        now = 1_000L
        timer.beginListeningAfterPrepare(1_000L)
        now = 8_000L
        timer.setSpeechStopAt(8_000L)
        now = 10_000L
        timer.beginSpeech(atMs = 3_000L) // 5s de fala
        val speechSec = timer.speechSeconds().toInt()
        assertEquals(5, speechSec)
        val words = 20
        val wpm = if (speechSec > 0) (words * 60) / speechSec else 0
        assertEquals(240, wpm) // 20 palavras em 5s = 240 wpm, não inflado
    }
}
