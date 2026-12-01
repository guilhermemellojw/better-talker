package com.bettertalker.app.domain.coach

/**
 * Relógio puro da sessão de análise: separa tempo total (com pausas) do tempo
 * efetivo de escuta (base do wpm). O clock é injetável para teste.
 */
class SpeechSessionTimer(
    private val clock: () -> Long = { System.nanoTime() / 1_000_000L },
) {
    private data class PauseInterval(val startMs: Long, var endMs: Long)

    private var sessionStartMs: Long = 0L
    private var listeningStartMs: Long = 0L
    private var accumulatedMs: Long = 0L
    private var running: Boolean = false
    private var started: Boolean = false
    private var speechStarted: Boolean = false
    private var speechStopAtMs: Long? = null
    private var analysisReleasedAtMs: Long? = null
    private var explicitPaused: Boolean = false
    private var pauseStartMs: Long = 0L
    private val pauseIntervals = mutableListOf<PauseInterval>()

    val isRunning: Boolean get() = running

    /** Começa o relógio da SESSÃO; o de fala espera a primeira fala. */
    fun start() {
        sessionStartMs = clock()
        listeningStartMs = 0L
        accumulatedMs = 0L
        running = false
        started = true
        speechStarted = false
        speechStopAtMs = null
        analysisReleasedAtMs = null
        explicitPaused = false
        pauseStartMs = 0L
        pauseIntervals.clear()
    }

    /** Marca a primeira fala sem iniciar a contagem (ex.: pausado). */
    fun markSpeechStarted(atMs: Long = clock()) {
        if (speechStarted) return
        speechStarted = true
        listeningStartMs = atMs
    }

    /** Primeira fala: inicia o relógio efetivo de escuta. */
    fun beginSpeech(atMs: Long = clock()) {
        if (!started || speechStarted) return
        speechStarted = true
        listeningStartMs = atMs
        val stop = speechStopAtMs
        if (stop != null) {
            // P40-C.7/C.8: confirmação tardia após stop — clamp no limite inferior de liberação.
            val release = analysisReleasedAtMs
            val from = when {
                release == null -> stop // stop antes da liberação => duração 0
                atMs < release -> release
                else -> atMs
            }
            accumulatedMs = effectiveSpeechMs(from, stop)
            running = false
        } else {
            val release = analysisReleasedAtMs
            val effectiveStart = if (release != null && atMs < release) release else atMs
            listeningStartMs = effectiveStart
            running = !explicitPaused
            if (explicitPaused && pauseStartMs == 0L) pauseStartMs = effectiveStart
        }
    }

    /**
     * Libera a contagem depois da preparação do microfone. Se a primeira fala
     * chegou enquanto o serviço ainda abria, o tempo de fala começa agora
     * (não conta a espera do countdown).
     */
    fun beginListeningAfterPrepare(atMs: Long = clock()) {
        if (!started) return
        if (analysisReleasedAtMs == null) analysisReleasedAtMs = atMs
        if (!speechStarted || running) return
        if (speechStopAtMs != null) return // encerrado: não reinicia
        if (explicitPaused) return
        listeningStartMs = atMs
        running = true
    }

    /** P40-C.8: liberação efetiva da análise (nullable para distinguir de 0). */
    fun markAnalysisReleased(atMs: Long = clock()) {
        if (analysisReleasedAtMs == null) analysisReleasedAtMs = atMs
    }

    /** P40-C.7: limite temporal válido da captura (antes de Processing). */
    fun setSpeechStopAt(atMs: Long) {
        if (speechStopAtMs == null) speechStopAtMs = atMs
        val stop = speechStopAtMs ?: atMs
        if (explicitPaused) {
            closePauseInterval(stop)
        }
        if (running) {
            accumulatedMs += (stop - listeningStartMs).coerceAtLeast(0L)
            running = false
        }
    }

    fun pause() {
        if (explicitPaused) return
        val now = speechStopAtMs?.coerceAtMost(clock()) ?: clock()
        if (running) {
            accumulatedMs += (now - listeningStartMs).coerceAtLeast(0L)
            running = false
        }
        explicitPaused = true
        pauseStartMs = now
    }

    fun resume() {
        if (!explicitPaused) return
        val now = speechStopAtMs?.coerceAtMost(clock()) ?: clock()
        closePauseInterval(now)
        explicitPaused = false
        pauseStartMs = 0L
        if (!started || !speechStarted || speechStopAtMs != null) return
        listeningStartMs = clock()
        running = true
    }

    fun speechSeconds(): Long {
        if (!speechStarted) return 0L
        val stop = speechStopAtMs
        val now = if (stop != null) stop.coerceAtMost(clock()) else clock()
        val extra = if (running) (now - listeningStartMs).coerceAtLeast(0L) else 0L
        return (accumulatedMs + extra) / 1_000L
    }

    fun sessionSeconds(): Long {
        if (!started) return 0L
        return ((clock() - sessionStartMs).coerceAtLeast(0L)) / 1_000L
    }

    fun reset() {
        sessionStartMs = 0L
        listeningStartMs = 0L
        accumulatedMs = 0L
        running = false
        started = false
        speechStarted = false
        speechStopAtMs = null
        analysisReleasedAtMs = null
        explicitPaused = false
        pauseStartMs = 0L
        pauseIntervals.clear()
    }

    private fun closePauseInterval(endMs: Long) {
        if (pauseStartMs <= 0L) return
        val end = endMs.coerceAtLeast(pauseStartMs)
        pauseIntervals += PauseInterval(pauseStartMs, end)
        pauseStartMs = 0L
    }

    private fun effectiveSpeechMs(fromMs: Long, toMs: Long): Long {
        if (toMs <= fromMs) return 0L
        var paused = 0L
        for (interval in pauseIntervals) {
            val overlapStart = maxOf(fromMs, interval.startMs)
            val overlapEnd = minOf(toMs, interval.endMs)
            if (overlapEnd > overlapStart) paused += overlapEnd - overlapStart
        }
        if (explicitPaused && pauseStartMs > 0L) {
            val pauseEnd = speechStopAtMs ?: toMs
            val overlapStart = maxOf(fromMs, pauseStartMs)
            val overlapEnd = minOf(toMs, pauseEnd)
            if (overlapEnd > overlapStart) paused += overlapEnd - overlapStart
        }
        return (toMs - fromMs - paused).coerceAtLeast(0L)
    }
}
