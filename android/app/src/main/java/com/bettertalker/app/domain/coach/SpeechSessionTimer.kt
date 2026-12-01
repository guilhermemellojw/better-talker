package com.bettertalker.app.domain.coach

/**
 * Relógio puro da sessão de análise: separa tempo total (com pausas) do tempo
 * efetivo de escuta (base do wpm). O clock é injetável para teste.
 */
class SpeechSessionTimer(
    private val clock: () -> Long = { System.nanoTime() / 1_000_000L },
) {
    private var sessionStartMs: Long = 0L
    private var listeningStartMs: Long = 0L
    private var accumulatedMs: Long = 0L
    private var running: Boolean = false
    private var started: Boolean = false
    private var speechStarted: Boolean = false

    val isRunning: Boolean get() = running

    /** Começa o relógio da SESSÃO; o de fala espera a primeira fala. */
    fun start() {
        sessionStartMs = clock()
        listeningStartMs = 0L
        accumulatedMs = 0L
        running = false
        started = true
        speechStarted = false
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
        running = true
    }

    /**
     * Libera a contagem depois da preparação do microfone. Se a primeira fala
     * chegou enquanto o serviço ainda abria, o tempo de fala começa agora
     * (não conta a espera do countdown).
     */
    fun beginListeningAfterPrepare() {
        if (!started || !speechStarted || running) return
        listeningStartMs = clock()
        running = true
    }

    fun pause() {
        if (!running) return
        accumulatedMs += (clock() - listeningStartMs).coerceAtLeast(0L)
        running = false
    }

    fun resume() {
        if (running || !started || !speechStarted) return
        listeningStartMs = clock()
        running = true
    }

    fun speechSeconds(): Long {
        if (!speechStarted) return 0L
        val extra = if (running) (clock() - listeningStartMs).coerceAtLeast(0L) else 0L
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
    }
}
