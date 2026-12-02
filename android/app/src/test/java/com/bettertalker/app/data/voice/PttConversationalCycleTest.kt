package com.bettertalker.app.data.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Ciclo conversacional completo com motor e scheduler fake. */
class PttConversationalCycleTest {

    private class FakeStt : SttEngine {
        var starts = 0
        var stops = 0
        var cancels = 0
        var releases = 0
        private var ready: (() -> Unit)? = null
        private var partial: ((String) -> Unit)? = null
        private var final: ((String) -> Unit)? = null
        private var error: ((String) -> Unit)? = null
        private var done: (() -> Unit)? = null

        override val modelState: SttEngine.ModelState = SttEngine.ModelState.READY
        override val modelSizeBytes: Long = 1L
        override fun start(onReady: () -> Unit, onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit) {
            starts++; ready = onReady; partial = onPartial; final = onFinal; error = onError
        }
        override fun pause() {}
        override fun resume() {}
        override fun stop(onDone: (() -> Unit)?) { stops++; done = onDone }
        override fun cancel() { cancels++ }
        override fun release() { releases++ }
        override fun isAvailable(): Boolean = true
        fun readyNow() = ready?.invoke()
        fun partialNow(text: String) = partial?.invoke(text)
        fun finalNow(text: String) = final?.invoke(text)
        fun doneNow() = done?.invoke()
        fun errorNow(msg: String) = error?.invoke(msg)
    }

    private class FakeProvider(private val stt: FakeStt) : PttEngineProvider {
        override fun create(): PttSelection = PttSelection(stt, PttSttChoice.LOCAL)
    }

    private class FakeScheduler {
        data class Task(val ms: Long, val action: () -> Unit, var cancelled: Boolean = false)
        val tasks = mutableListOf<Task>()
        fun schedule(ms: Long, action: () -> Unit): () -> Unit {
            val t = Task(ms, action)
            tasks += t
            return { t.cancelled = true }
        }
        fun fireLast() {
            val t = tasks.lastOrNull { !it.cancelled } ?: return
            t.cancelled = true
            t.action()
        }
        fun fireAllDue() {
            val due = tasks.filter { !it.cancelled }.toList()
            due.forEach { it.cancelled = true }
            due.forEach { it.action() }
        }
        fun hasActive(): Boolean = tasks.any { !it.cancelled }
    }

    private fun setup(): Triple<FakeStt, FakeScheduler, PttController> {
        val stt = FakeStt()
        val sched = FakeScheduler()
        val c = PttController(FakeProvider(stt), schedule = sched::schedule)
        return Triple(stt, sched, c)
    }

    @Test
    fun autoListenSilenceAfterSpeechFinalizesAndDeliversTranscript() {
        val (stt, sched, c) = setup()
        var transcript = ""
        c.onTranscript = { transcript = it }

        c.pressAuto(silenceMs = 2000, maxListenMs = 15000)
        assertEquals(PttState.Starting, c.state.value)
        stt.readyNow()
        assertEquals(PttState.Listening, c.state.value)

        stt.partialNow("olá")
        stt.finalNow("olá mundo")
        // silence timer fires
        sched.fireLast()
        assertEquals(PttState.Transcribing, c.state.value)
        stt.doneNow()
        assertEquals(PttState.Thinking, c.state.value)
        assertEquals("olá mundo", transcript)

        c.onResponseFinished(spoken = true)
        assertEquals(PttState.Speaking, c.state.value)
        c.onSpeakingFinished()
        assertEquals(PttState.Idle, c.state.value)
    }

    @Test
    fun autoListenMaxListenNoSpeechCancelsCleanly() {
        val (stt, sched, c) = setup()
        var transcript = ""
        var error = ""
        c.onTranscript = { transcript = it }
        c.onError = { error = it }

        c.pressAuto(silenceMs = 2000, maxListenMs = 15000)
        stt.readyNow()
        assertEquals(PttState.Listening, c.state.value)

        // max listen fires with no speech: finaliza para drenar, depois cancela limpo.
        sched.fireAllDue()
        assertEquals(PttState.Transcribing, c.state.value)
        stt.doneNow()
        assertEquals(PttState.Idle, c.state.value)
        assertEquals("", transcript)
        assertEquals("", error)
        assertEquals(1, stt.cancels)
    }

    @Test
    fun autoListenManualCancelStopsCapture() {
        val (stt, _, c) = setup()
        c.pressAuto()
        stt.readyNow()
        c.cancel()
        assertEquals(PttState.Idle, c.state.value)
        assertEquals(1, stt.cancels)
    }

    @Test
    fun autoListenMaxListenWithSpeechReleases() {
        val (stt, sched, c) = setup()
        var transcript = ""
        c.onTranscript = { transcript = it }

        c.pressAuto(silenceMs = 5000, maxListenMs = 10000)
        stt.readyNow()
        stt.finalNow("fala")
        // fire max listen (last active is max? silence also armed)
        sched.tasks.filter { !it.cancelled && it.ms == 10000L }.forEach {
            it.cancelled = true; it.action()
        }
        assertEquals(PttState.Transcribing, c.state.value)
        stt.doneNow()
        assertEquals("fala", transcript)
    }

    @Test
    fun manualPressClearsAutoListenBehavior() {
        val (stt, sched, c) = setup()
        c.press() // manual
        stt.readyNow()
        stt.finalNow("manual")
        assertFalse(sched.hasActive())
        c.release()
        stt.doneNow()
        assertEquals(PttState.Thinking, c.state.value)
    }

    @Test
    fun maxListenRecoversPendingFinalDeliveredDuringStop() {
        val (stt, sched, c) = setup()
        var transcript = ""
        c.onTranscript = { transcript = it }

        c.pressAuto(silenceMs = 5000, maxListenMs = 10000)
        stt.readyNow()
        assertEquals(PttState.Listening, c.state.value)
        // No partial/final yet; max listen fires.
        sched.tasks.filter { !it.cancelled && it.ms == 10000L }.forEach {
            it.cancelled = true; it.action()
        }
        assertEquals(PttState.Transcribing, c.state.value)
        // Engine drains a pending final before done.
        stt.finalNow("fala tardia")
        stt.doneNow()
        assertEquals("fala tardia", transcript)
        assertEquals(PttState.Thinking, c.state.value)
    }

    @Test
    fun startNeverReadyCancelsOnMaxListen() {
        val (stt, sched, c) = setup()
        var transcript = ""
        var error = ""
        c.onTranscript = { transcript = it }
        c.onError = { error = it }

        c.pressAuto(silenceMs = 2000, maxListenMs = 10000)
        assertEquals(PttState.Starting, c.state.value)
        // Engine never signals ready; max listen fires.
        sched.tasks.filter { !it.cancelled && it.ms == 10000L }.forEach {
            it.cancelled = true; it.action()
        }
        assertEquals(PttState.Idle, c.state.value)
        assertEquals("", transcript)
        assertEquals("", error)
    }
}
