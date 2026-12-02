package com.bettertalker.app.data.voice

import android.content.Context
import org.junit.Assert.*
import org.junit.Test

/** P40-C.3 — callbacks obsoletos de engine antiga não podem afetar captura nova. */
class P40C3StaleCallbackTest {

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
        override fun stop(onDone: (() -> Unit)?) { stops++; stopDone = onDone /* não completa automaticamente */ }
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
    ): SessionSpeechRecognizer = SessionSpeechRecognizer(
        context = ctx,
        micCaptureChecker = blocked,
        poster = poster,
        systemSttAvailable = systemAvailable,
        engineProvider = { FakeEngine().also { engines.add(it) } },
    )

    // 1-3. A interrompido/liberado, B criado na retomada, onError atrasado de A não interrompe B.
    @Test
    fun staleErrorFromOldEngineDoesNotInterruptNewEngine() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val r = rec(blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "block") else null }, engines = engines)
        r.startSession()
        val engineA = engines[0]
        assertTrue(r.state.value is SessionSpeechState.Listening)
        // interrupção: libera A
        blocked = true
        r.pauseSession(); r.resumeSession()
        assertTrue(r.state.value is SessionSpeechState.Interrupted)
        assertTrue(engineA.releases >= 1 || engineA.cancels >= 1)
        // restaura e retoma: cria B
        blocked = false
        r.resumeSession()
        val engineB = engines[1]
        assertTrue(r.state.value is SessionSpeechState.Listening)
        assertTrue(r.localEngineActive.value)
        // callback obsoleto de A chega atrasado
        engineA.errorCb?.invoke("erro antigo do motor A")
        assertTrue("B deve continuar ouvindo", r.state.value is SessionSpeechState.Listening)
        assertTrue(r.localEngineActive.value)
        // B ainda funcional
        engineB.finalCb?.invoke("fala de B")
        assertEquals("fala de B", r.transcript.value)
    }

    // 4. onPartial e onFinal atrasados de A não contaminam transcrição/estado.
    @Test
    fun stalePartialAndFinalDoNotContaminate() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val r = rec(blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "block") else null }, engines = engines)
        r.startSession()
        val engineA = engines[0]
        engineA.finalCb?.invoke("legitimo A")
        assertEquals("legitimo A", r.transcript.value)
        blocked = true
        r.pauseSession(); r.resumeSession()
        blocked = false
        r.resumeSession()
        assertTrue(r.state.value is SessionSpeechState.Listening)
        engineA.partialCb?.invoke("parcial velho")
        engineA.finalCb?.invoke("final velho")
        assertEquals("legitimo A", r.transcript.value)
        assertEquals("", r.partial.value)
    }

    // 5. onReady atrasado de A não altera estado nem recria watchdog.
    @Test
    fun staleReadyDoesNotChangeStateOrWatchdog() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val poster = FakePoster()
        val r = rec(poster = poster, blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "block") else null }, engines = engines)
        r.startSession()
        val engineA = engines[0]
        blocked = true
        r.pauseSession(); r.resumeSession() // interrupted
        blocked = false
        r.resumeSession() // B listening
        assertTrue(r.state.value is SessionSpeechState.Listening)
        val delayedBefore = poster.delayed.size
        val watchdogsBefore = poster.delayed.count { it.second == 4000L }
        engineA.readyCb?.invoke()
        assertTrue(r.state.value is SessionSpeechState.Listening)
        val watchdogsAfter = poster.delayed.count { it.second == 4000L }
        assertEquals("não deve recriar watchdog", watchdogsBefore, watchdogsAfter)
        assertEquals("não deve agendar tarefas extras", delayedBefore, poster.delayed.size)
    }

    // 6. Callbacks legítimos de B continuam funcionando.
    @Test
    fun newEngineCallbacksStillWork() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val r = rec(blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "block") else null }, engines = engines)
        r.startSession()
        val engineA = engines[0]
        blocked = true; r.pauseSession(); r.resumeSession()
        blocked = false; r.resumeSession()
        val engineB = engines[1]
        engineB.partialCb?.invoke("parcial B")
        assertEquals("parcial B", r.partial.value)
        engineB.finalCb?.invoke("final B")
        assertEquals("final B", r.transcript.value)
        // onError legitimo de B deve interromper B (comportamento normal)
        engineB.errorCb?.invoke("erro B")
        assertTrue(r.state.value is SessionSpeechState.Interrupted)
    }

    // 7. Cancelamento e início de nova sessão invalidam callbacks anteriores.
    @Test
    fun cancelAndNewSessionInvalidateOldCallbacks() {
        val engines = mutableListOf<FakeEngine>()
        val r = rec(engines = engines)
        r.startSession()
        val engineA = engines[0]
        engineA.finalCb?.invoke("antes")
        r.cancelSession()
        r.startSession()
        val engineB = engines[1]
        assertTrue(r.state.value is SessionSpeechState.Listening)
        engineA.errorCb?.invoke("erro velho")
        engineA.finalCb?.invoke("vazado")
        engineA.readyCb?.invoke()
        assertTrue(r.state.value is SessionSpeechState.Listening)
        assertEquals("transcrição nova sessão não contaminada", "", r.transcript.value)
        engineB.finalCb?.invoke("nova")
        assertEquals("nova", r.transcript.value)
    }

    // 8. Encerramento voluntário preserva resultado final legítimo.
    @Test
    fun voluntaryStopPreservesLegitimateFinalAndIgnoresStaleStopDone() {
        val engines = mutableListOf<FakeEngine>()
        val poster = FakePoster()
        val r = rec(poster = poster, engines = engines)
        r.startSession()
        val engineA = engines[0]
        engineA.finalCb?.invoke("resultado final")
        r.stopSession() // Processing, stopDone capturado
        assertTrue(r.state.value is SessionSpeechState.Processing)
        // resultado legítimo ainda presente na transcrição
        assertEquals("resultado final", r.transcript.value)
        // completa stop de A corretamente
        engineA.stopDone?.invoke()
        // após finalize, transcrição no recognizer pode ser limpa pelo fluxo VM, mas
        // o stopDone obsoleto de uma engine antiga não deve re-finalizar outra sessão.
        // inicia nova sessão e verifica que stopDone antigo de A não a derruba
        r.startSession()
        val engineB = engines[1]
        assertTrue(r.state.value is SessionSpeechState.Listening)
        val staleStopDone = engineA.stopDone // mesmo callback de A
        staleStopDone?.invoke() // obsoleto para B
        assertTrue("B não deve ser afetado por stopDone obsoleto de A", r.state.value is SessionSpeechState.Listening)
        assertTrue(r.localEngineActive.value)
    }
}
