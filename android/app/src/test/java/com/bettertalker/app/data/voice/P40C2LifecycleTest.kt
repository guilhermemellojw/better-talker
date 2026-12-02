package com.bettertalker.app.data.voice

import android.content.Context
import org.junit.Assert.*
import org.junit.Test

/**
 * P40-C.2 — ciclo de vida STT com engine fake injetada (F40-1/F40-2).
 * JVM sem Robolectric: poster fake captura postDelayed; contexto não usado no path local.
 */
class P40C2LifecycleTest {

    private class FakePoster : SessionPoster {
        val delayed = mutableListOf<Pair<Runnable, Long>>()
        override fun post(r: Runnable) { r.run() }
        override fun postDelayed(r: Runnable, delayMs: Long) { delayed.add(r to delayMs) }
        override fun remove(r: Runnable) { delayed.removeAll { it.first === r } }
    }

    private class FakeEngine(var available: Boolean = true) : SttEngine {
        override val modelState = SttEngine.ModelState.READY
        override val modelSizeBytes = 1L
        var starts = 0
        var pauses = 0
        var resumes = 0
        var stops = 0
        var cancels = 0
        var releases = 0
        var readyCb: (() -> Unit)? = null
        var speechStartCb: ((Long) -> Unit)? = null
        var partialCb: ((String) -> Unit)? = null
        var finalCb: ((String) -> Unit)? = null
        var errorCb: ((String) -> Unit)? = null
        override fun start(onReady: () -> Unit, onSpeechStart: (Long) -> Unit, onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit, onSegmentBoundary: () -> Unit, onSegmentResult: (String, Long, Boolean) -> Unit) {
            starts++; readyCb = onReady; speechStartCb = onSpeechStart; partialCb = onPartial; finalCb = onFinal; errorCb = onError; onReady()
        }
        override fun pause() { pauses++ }
        override fun resume() { resumes++; readyCb?.invoke() }
        override fun stop(onDone: (() -> Unit)?) { stops++; onDone?.invoke() }
        override fun cancel() { cancels++ }
        override fun release() { releases++ }
        override fun isAvailable(): Boolean = available
    }

    private val ctx: Context? = null

    private fun recognizer(
        poster: FakePoster = FakePoster(),
        blocked: () -> MicCaptureBlock? = { null },
        engines: MutableList<FakeEngine> = mutableListOf(),
        available: () -> Boolean = { true },
        systemAvailable: () -> Boolean = { false },
    ): Triple<SessionSpeechRecognizer, FakePoster, MutableList<FakeEngine>> {
        val rec = SessionSpeechRecognizer(
            context = ctx,
            micCaptureChecker = blocked,
            poster = poster,
            systemSttAvailable = systemAvailable,
            engineProvider = { if (available()) FakeEngine().also { engines.add(it) } else null },
        )
        return Triple(rec, poster, engines)
    }

    // 1. Motor local → bloqueio → restauração → retomada local.
    @Test
    fun localBlockRestoreResumesLocal() {
        var blocked = true
        val engines = mutableListOf<FakeEngine>()
        val (rec, _, _) = recognizer(blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "bloqueado") else null }, engines = engines)
        rec.startSession()
        assertTrue(rec.state.value is SessionSpeechState.Interrupted)
        assertFalse(rec.localEngineActive.value)
        blocked = false
        rec.resumeSession()
        assertTrue("deve retomar local", rec.state.value is SessionSpeechState.Listening)
        assertTrue(rec.localEngineActive.value)
        assertEquals(1, engines.size) // motor local recriado na retomada
        assertEquals(1, engines[0].starts)
    }

    // 2. Motor local indisponível na retomada → mensagem coerente, sem fallback silencioso.
    @Test
    fun localUnavailableOnResumeNoSilentFallback() {
        var blocked = true
        var localAvailable = true
        val engines = mutableListOf<FakeEngine>()
        val (rec, _, _) = recognizer(
            blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "bloqueado") else null },
            engines = engines,
            available = { localAvailable },
        )
        rec.startSession() // blocked before selection
        blocked = false
        localAvailable = true
        rec.resumeSession() // selects local
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        assertTrue(rec.localEngineActive.value)
        // now interrupt by capture block
        blocked = true
        // simulate watchdog detection by directly resuming while blocked? easier: call resumeSession while blocked
        rec.pauseSession()
        rec.resumeSession() // blocked
        assertTrue(rec.state.value is SessionSpeechState.Interrupted)
        assertFalse(rec.localEngineActive.value)
        // restore availability but local model unavailable
        blocked = false
        localAvailable = false
        rec.resumeSession()
        val st = rec.state.value
        assertTrue("deve interromper com mensagem, sem fallback", st is SessionSpeechState.Interrupted)
        assertEquals(SessionSpeechRecognizer.LOCAL_ENGINE_UNAVAILABLE_MESSAGE, (st as SessionSpeechState.Interrupted).message)
        assertFalse(rec.localEngineActive.value)
        // no system recognizer was started (no crash, no fallback) - engines only the one created before
        assertEquals(1, engines.size)
    }

    // 3. Motor do sistema → bloqueio → retomada do sistema.
    @Test
    fun systemBlockRestoreResumesSystemNotLocal() {
        var blocked = false
        var localAvailable = false
        val engines = mutableListOf<FakeEngine>()
        val poster = FakePoster()
        val (rec, _, _) = recognizer(
            poster = poster,
            blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "bloqueado") else null },
            engines = engines,
            available = { localAvailable },
            systemAvailable = { true },
        )
        rec.startSession() // chooses system because no local engine
        assertEquals(SessionSpeechState.Preparing, rec.state.value)
        assertFalse(rec.localEngineActive.value)
        // block and resume
        blocked = true
        rec.pauseSession()
        rec.resumeSession()
        assertTrue(rec.state.value is SessionSpeechState.Interrupted)
        blocked = false
        localAvailable = true // even if local becomes available, session chose SYSTEM
        rec.resumeSession()
        assertEquals("deve manter system, sem trocar para local", SessionSpeechState.Preparing, rec.state.value)
        assertFalse(rec.localEngineActive.value)
        assertEquals("não deve criar engine local", 0, engines.size)
    }

    // 4. Início bloqueado → restauração → seleção correta do motor.
    @Test
    fun blockedStartThenRestoreSelectsCorrectEngine() {
        var blocked = true
        val engines = mutableListOf<FakeEngine>()
        val (rec, _, _) = recognizer(
            blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.MIC_PRIVACY_ENABLED, "privacidade") else null },
            engines = engines,
            available = { true },
        )
        rec.startSession()
        assertTrue(rec.state.value is SessionSpeechState.Interrupted)
        assertEquals(0, engines.size)
        blocked = false
        rec.resumeSession()
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        assertTrue(rec.localEngineActive.value)
        assertEquals(1, engines.size)
    }

    // 5. Preservação da transcrição.
    @Test
    fun transcriptPreservedAcrossBlockAndResume() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val (rec, _, _) = recognizer(
            blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "bloqueado") else null },
            engines = engines,
        )
        rec.startSession()
        val e1 = engines[0]
        e1.finalCb?.invoke("Primeiro trecho")
        assertEquals("Primeiro trecho", rec.transcript.value)
        // block mid-session
        blocked = true
        rec.pauseSession()
        rec.resumeSession() // blocked
        assertTrue(rec.state.value is SessionSpeechState.Interrupted)
        assertEquals("transcrição preservada na interrupção", "Primeiro trecho", rec.transcript.value)
        blocked = false
        rec.resumeSession()
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        assertEquals("transcrição preservada após retomar", "Primeiro trecho", rec.transcript.value)
        engines[1].finalCb?.invoke("Segundo trecho")
        assertEquals("Primeiro trecho Segundo trecho", rec.transcript.value)
    }

    // 6. Estado localEngineActive coerente.
    @Test
    fun localEngineActiveCoherent() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val (rec, _, _) = recognizer(
            blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "bloqueado") else null },
            engines = engines,
        )
        assertFalse(rec.localEngineActive.value)
        rec.startSession()
        assertTrue(rec.localEngineActive.value)
        rec.pauseSession()
        assertTrue("pausa local mantém engine ativa", rec.localEngineActive.value)
        blocked = true
        rec.resumeSession()
        assertTrue(rec.state.value is SessionSpeechState.Interrupted)
        assertFalse("interrompido sem engine ativa", rec.localEngineActive.value)
        blocked = false
        rec.resumeSession()
        assertTrue(rec.localEngineActive.value)
        rec.stopSession()
        assertFalse(rec.localEngineActive.value)
    }

    // 7. Silêncio legítimo sem interrupção indevida.
    @Test
    fun legitimateSilenceDoesNotInterrupt() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val poster = FakePoster()
        val (rec, _, _) = recognizer(
            poster = poster,
            blocked = { if (blocked) null else null }, // never blocked
            engines = engines,
        )
        rec.startSession()
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        // simulate watchdog ticks with no positive evidence
        val watchdogs = poster.delayed.filter { it.second == 4000L }.toList()
        assertTrue("watchdog agendado", watchdogs.isNotEmpty())
        // run watchdog manually
        watchdogs.first().first.run()
        assertTrue("silêncio legítimo não interrompe", rec.state.value is SessionSpeechState.Listening)
        assertTrue(rec.localEngineActive.value)
    }

    // 8. Regressão: pause/resume/stop local sem vazamento.
    @Test
    fun localPauseResumeStopLifecycle() {
        val engines = mutableListOf<FakeEngine>()
        val (rec, _, _) = recognizer(engines = engines)
        rec.startSession()
        val e = engines[0]
        assertEquals(1, e.starts)
        rec.pauseSession()
        assertEquals(1, e.pauses)
        assertTrue(rec.state.value is SessionSpeechState.Paused)
        rec.resumeSession()
        assertEquals(1, e.resumes)
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        rec.stopSession()
        assertEquals(1, e.stops)
        assertFalse(rec.localEngineActive.value)
    }

    // F40-2 / matriz 6: bloqueio após fala reconhecida (evidência positiva) interrompe.
    @Test
    fun blockAfterSpeechRecognizedInterruptsWithPositiveEvidence() {
        var blocked = false
        val engines = mutableListOf<FakeEngine>()
        val poster = FakePoster()
        val (rec, _, _) = recognizer(
            poster = poster,
            blocked = { if (blocked) MicCaptureBlock(MicCaptureBlockReason.APP_OP_DENIED, "bloqueado") else null },
            engines = engines,
        )
        rec.startSession()
        engines[0].finalCb?.invoke("fala detectada")
        assertEquals("fala detectada", rec.transcript.value)
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        blocked = true
        // watchdog detecta evidência positiva mesmo após fala
        val watchdog = poster.delayed.firstOrNull { it.second == 4000L }?.first
        assertNotNull(watchdog)
        watchdog!!.run()
        val st = rec.state.value
        assertTrue(st is SessionSpeechState.Interrupted)
        assertEquals("bloqueado", (st as SessionSpeechState.Interrupted).message)
        assertEquals("fala detectada", rec.transcript.value)
        assertFalse(rec.localEngineActive.value)
    }

    // F40-2: silêncio legítimo prolongado sem evidência positiva não interrompe.
    @Test
    fun prolongedLegitimateSilenceNoPositiveEvidenceDoesNotInterrupt() {
        val engines = mutableListOf<FakeEngine>()
        val poster = FakePoster()
        val (rec, _, _) = recognizer(poster = poster, blocked = { null }, engines = engines)
        rec.startSession()
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        repeat(5) {
            val wd = poster.delayed.lastOrNull { it.second == 4000L }?.first ?: return@repeat
            poster.delayed.removeAll { it.first === wd }
            wd.run()
        }
        assertTrue(rec.state.value is SessionSpeechState.Listening)
        assertFalse(rec.localEngineActive.value == false)
    }
}
