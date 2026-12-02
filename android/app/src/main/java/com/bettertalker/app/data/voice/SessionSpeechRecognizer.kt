package com.bettertalker.app.data.voice

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Estado do STT de sessão do Ensaio. */
sealed interface SessionSpeechState {
    data object Idle : SessionSpeechState

    /** Serviço acionado, mas o microfone ainda não está pronto. */
    data object Preparing : SessionSpeechState
    data object Listening : SessionSpeechState
    data object Paused : SessionSpeechState
    data object Processing : SessionSpeechState
    data class Interrupted(val message: String) : SessionSpeechState
}

/**
 * Acumulador puro de transcrições de sessão.
 *
 * O SpeechRecognizer nativo devolve um segmento por vez; o Ensaio reinicia a
 * escuta e concatena os resultados. Duplicatas exatas (alguns serviços
 * repetem o último segmento) são ignoradas. Pausar/retomar NÃO limpa o texto;
 * só [clear] (descartar/fechar) apaga. Puro/testável.
 */
class SpeechTranscriptAccumulator {
    private val builder = StringBuilder()
    private var lastFinal: String = ""

    fun addFinal(text: String): String {
        val clean = text.trim()
        if (clean.isBlank() || clean.none(Char::isLetterOrDigit) || clean == lastFinal) {
            return transcript()
        }
        if (builder.isNotEmpty()) builder.append(' ')
        builder.append(clean)
        lastFinal = clean
        return transcript()
    }

    fun transcript(): String = builder.toString().trim()

    fun clear() {
        builder.clear()
        lastFinal = ""
    }
}

/** P40-C.2: abstração de posting para testes JVM sem Looper. */
internal interface SessionPoster {
    fun post(r: Runnable)
    fun postDelayed(r: Runnable, delayMs: Long)
    fun remove(r: Runnable)
}

/**
 * STT contínuo por segmentos para o Ensaio (T3-A).
 *
 * Usa o **serviço padrão do sistema** com o intent mínimo — o mesmo caminho
 * dos apps de gravação/conversação que funcionam no aparelho. Não força
 * `EXTRA_PREFER_OFFLINE` nem extras de silêncio (o SODA offline de alguns
 * aparelhos cancelava a sessão com “Mic provider not setup”).
 *
 * - Uma instância de [SpeechRecognizer] é reaproveitada entre segmentos;
 *   criar/destruir a cada `onResults` causava corrida no serviço.
 * - Controle explícito: iniciar → pausar → retomar → parar.
 * - Silêncio reinicia; falha persistente vira [SessionSpeechState.Interrupted]
 *   e preserva a transcrição para Retomar/Parar.
 * - `Result` só é calculado quando o chamador pede [stopSession].
 * - Nada é gravado em disco.
 */
class SessionSpeechRecognizer internal constructor(
    private val context: Context?,
    private val micCaptureChecker: () -> MicCaptureBlock? = { context?.let { MicCaptureProbe.check(it) } },
    poster: SessionPoster? = null,
    private val systemSttAvailable: () -> Boolean = {
        context != null && SpeechRecognizer.isRecognitionAvailable(context)
    },
    private val engineProvider: () -> SttEngine? = { null },
    private val clock: () -> Long = { System.nanoTime() / 1_000_000L },
) {

    private val poster: SessionPoster = poster ?: object : SessionPoster {
        private val h by lazy { Handler(Looper.getMainLooper()) }
        override fun post(r: Runnable) { h.post(r) }
        override fun postDelayed(r: Runnable, delayMs: Long) { h.postDelayed(r, delayMs) }
        override fun remove(r: Runnable) { h.removeCallbacks(r) }
    }
    private val accumulator = SpeechTranscriptAccumulator()
    private var recognizer: SpeechRecognizer? = null
    private var activeEngine: SttEngine? = null
    /** P40-C.2: identidade do motor escolhida para esta sessão (F40-1). */
    private enum class SessionEngineChoice { UNSET, LOCAL, SYSTEM }
    private var sessionEngineChoice: SessionEngineChoice = SessionEngineChoice.UNSET
    /** P40-C.3 (F40-C.2-1): geração da captura local vigente; callbacks obsoletos são ignorados. */
    private var localCaptureGeneration: Long = 0L

    private fun invalidateLocalCapture() { localCaptureGeneration++ }
    private var active = false
    private var paused = false
    private var stopRequested = false
    private var retryCount = 0
    private var restartRunnable: Runnable? = null
    private var finalizeRunnable: Runnable? = null
    private var captureWatchdog: Runnable? = null

    private val _state = MutableStateFlow<SessionSpeechState>(SessionSpeechState.Idle)
    val state: StateFlow<SessionSpeechState> = _state.asStateFlow()

    private val _transcript = MutableStateFlow("")
    val transcript: StateFlow<String> = _transcript.asStateFlow()

    /** Parcial do segmento atual (só para indicador; não entra no texto final). */
    private val _partial = MutableStateFlow("")
    val partial: StateFlow<String> = _partial.asStateFlow()

    /** true a partir da primeira fala detectada (não do toque em Analisar). */
    private val _speechStarted = MutableStateFlow(false)
    val speechStarted: StateFlow<Boolean> = _speechStarted.asStateFlow()
    /** Instante monotônico (clock injetável) da fala confirmada; 0 se ainda não detectada. */
    @Volatile private var speechDetectedAtClockMs: Long = 0L
    /** Candidato (onBeginningOfSpeech no sistema) aguardando confirmação por texto. */
    @Volatile private var speechCandidateAtClockMs: Long = 0L
    @Volatile private var speechConfirmationEnabled: Boolean = true
    @Volatile private var speechConfirmationEnabledAtMs: Long = 0L
    @Volatile private var speechConfirmationLatencyMs: Long = -1L
    fun speechDetectedAtClockMs(): Long = speechDetectedAtClockMs
    fun speechConfirmationLatencyMs(): Long = speechConfirmationLatencyMs

    /**
     * P40-C.14: gate de confirmação. Enquanto desabilitado, descarta confirmações
     * (preparação/countdown) para não contaminar início da fala.
     */
    fun setSpeechConfirmationEnabled(enabled: Boolean) {
        val was = speechConfirmationEnabled
        speechConfirmationEnabled = enabled
        if (!enabled) {
            // Limpa apenas candidato; fala já confirmada é preservada.
            speechCandidateAtClockMs = 0L
            speechConfirmationEnabledAtMs = 0L
        } else if (!was) {
            // P40-C.14/C.15/C.16: liberação efetiva - descarta áudio/transcrição pré-liberação.
            speechCandidateAtClockMs = 0L
            speechConfirmationEnabledAtMs = clock()
            if (!_speechStarted.value) {
                accumulator.clear()
                _transcript.value = ""
                _partial.value = ""
            }
            activeEngine?.markCaptureReleased()
        }
    }

    private fun confirmSpeechDetected(atMs: Long = clock()) {
        if (!speechConfirmationEnabled) return
        if (_speechStarted.value) return
        speechDetectedAtClockMs = atMs
        speechConfirmationLatencyMs = (clock() - atMs).coerceAtLeast(0L)
        _speechStarted.value = true
        android.util.Log.i("SessionSTT", "SpeechConfirmed source=direct atMs=$atMs latencyMs=$speechConfirmationLatencyMs")
    }

    private fun confirmSpeechFromCandidate() {
        confirmSpeechFromSegmentCandidate(speechCandidateAtClockMs)
    }

    // P40-C.15: confirmação vinculada ao segmento acústico correspondente.
    private fun confirmSpeechFromSegmentCandidate(segmentCandidateAtMs: Long) {
        if (!speechConfirmationEnabled) return
        if (_speechStarted.value) return
        val now = clock()
        val enabledAt = speechConfirmationEnabledAtMs
        val rawCandidate = segmentCandidateAtMs
        val candidate = when {
            rawCandidate > 0L -> rawCandidate
            enabledAt > 0L -> now // sem candidato: confirma no tempo atual (pós-liberação)
            else -> now
        }
        // Rejeita candidato anterior à liberação ou fora da janela.
        if (enabledAt > 0L && candidate < enabledAt) return
        if (now - candidate !in 0L..SPEECH_CANDIDATE_MAX_AGE_MS) return
        speechCandidateAtClockMs = 0L
        speechDetectedAtClockMs = candidate
        speechConfirmationLatencyMs = if (rawCandidate > 0L) (now - rawCandidate).coerceAtLeast(0L) else -1L
        _speechStarted.value = true
        android.util.Log.i("SessionSTT", "SpeechConfirmed source=segment atMs=$candidate rawCandidate=$rawCandidate latencyMs=$speechConfirmationLatencyMs")
    }

    // P40-C.14: evidência de reconhecimento - evita fragmento espúrio de 1 char, preserva palavras curtas legítimas.
    private fun hasSpeechRecognitionEvidence(text: String): Boolean {
        val trimmed = text.trim()
        val letters = trimmed.count { it.isLetterOrDigit() }
        if (letters >= 2) return true
        if (letters == 1) return trimmed.lowercase() in SINGLE_CHAR_LEGIT_WORDS
        return false
    }

    private fun clearSpeechCandidate() { speechCandidateAtClockMs = 0L }

    /** true quando a sessão atual usa o motor local (sherpa), sem rede. */
    private val _localEngineActive = MutableStateFlow(false)
    val localEngineActive: StateFlow<Boolean> = _localEngineActive.asStateFlow()

    fun startSession() {
        cancelSession()
        val block = micCaptureChecker()
        if (block != null) {
            _state.value = SessionSpeechState.Interrupted(block.message)
            return
        }
        // Motor local (sherpa) se disponível e configurado.
        val engine = runCatching { engineProvider() }.getOrNull()
        if (engine != null && engine.isAvailable()) {
            sessionEngineChoice = SessionEngineChoice.LOCAL
            active = true
            paused = false
            stopRequested = false
            _speechStarted.value = false
            speechDetectedAtClockMs = 0L
            speechCandidateAtClockMs = 0L
            speechConfirmationLatencyMs = -1L
            _state.value = SessionSpeechState.Preparing
            startLocalEngine(engine)
            return
        }
        _localEngineActive.value = false
        sessionEngineChoice = SessionEngineChoice.SYSTEM
        if (!systemSttAvailable()) {
            _state.value = SessionSpeechState.Interrupted(
                "Reconhecimento de voz indisponível neste aparelho."
            )
            return
        }
        active = true
        paused = false
        stopRequested = false
        retryCount = 0
        _speechStarted.value = false
        speechDetectedAtClockMs = 0L
        speechCandidateAtClockMs = 0L
        speechConfirmationEnabledAtMs = 0L
        speechConfirmationLatencyMs = -1L
        // Preparing até onReadyForSpeech: o início da fala não deve ser
        // consumido enquanto o serviço ainda está abrindo o microfone.
        _state.value = SessionSpeechState.Preparing
        // Dá tempo ao serviço anterior de soltar o microfone.
        poster.postDelayed({ if (active && !paused && !stopRequested) startListening() }, START_DELAY_MS)
    }

    /** Pausa sem perder a transcrição; o serviço é liberado. */
    fun pauseSession() {
        val engine = activeEngine
        if (engine != null) {
            paused = true
            active = false
            clearSpeechCandidate()
            removeCaptureWatchdog()
            engine.pause()
            _partial.value = ""
            _state.value = SessionSpeechState.Paused
            return
        }
        if (!active && !paused) return
        paused = true
        active = false
        stopRequested = false
        clearSpeechCandidate()
        removeCaptureWatchdog()
        removeRestart()
        finalizeRunnable?.let(poster::remove)
        finalizeRunnable = null
        runCatching { recognizer?.stopListening() }
        runCatching { recognizer?.cancel() }
        _partial.value = ""
        _state.value = SessionSpeechState.Paused
    }

    /** Retoma a escuta do ponto anterior, mantendo o texto acumulado. */
    fun resumeSession() {
        if (!paused && _state.value !is SessionSpeechState.Interrupted) return
        clearSpeechCandidate()
        val block = micCaptureChecker()
        if (block != null) {
            interruptWith(block.message)
            return
        }
        val engine = activeEngine
        if (engine != null) {
            paused = false
            active = true
            stopRequested = false
            _state.value = SessionSpeechState.Preparing
            engine.resume()
            _state.value = SessionSpeechState.Listening
            startCaptureWatchdog()
            return
        }
        when (sessionEngineChoice) {
            SessionEngineChoice.LOCAL -> resumeLocalEngine()
            SessionEngineChoice.SYSTEM -> resumeSystemEngine()
            SessionEngineChoice.UNSET -> resumeWithFreshSelection()
        }
    }

    /** P40-C.2 (F40-1): recria o motor local escolhido na sessão; sem fallback. */
    private fun resumeLocalEngine() {
        val engine = runCatching { engineProvider() }.getOrNull()
        if (engine == null || !engine.isAvailable()) {
            _localEngineActive.value = false
            interruptWith(LOCAL_ENGINE_UNAVAILABLE_MESSAGE)
            return
        }
        paused = false
        active = true
        stopRequested = false
        retryCount = 0
        _state.value = SessionSpeechState.Preparing
        startLocalEngine(engine)
    }

    /** Retoma pelo reconhecedor do sistema (sessão originalmente system). */
    private fun resumeSystemEngine() {
        paused = false
        active = true
        stopRequested = false
        retryCount = 0
        _localEngineActive.value = false
        _state.value = SessionSpeechState.Preparing
        poster.postDelayed({ if (active && !paused && !stopRequested) startListening() }, START_DELAY_MS)
    }

    /** Início bloqueado antes da seleção: escolhe o motor como startSession faria. */
    private fun resumeWithFreshSelection() {
        val engine = runCatching { engineProvider() }.getOrNull()
        if (engine != null && engine.isAvailable()) {
            paused = false
            active = true
            stopRequested = false
            retryCount = 0
            _state.value = SessionSpeechState.Preparing
            sessionEngineChoice = SessionEngineChoice.LOCAL
            startLocalEngine(engine)
            return
        }
        sessionEngineChoice = SessionEngineChoice.SYSTEM
        resumeSystemEngine()
    }

    /** Liga callbacks e inicia motor local. Não limpa transcrição do recognizer. */
    private fun startLocalEngine(engine: SttEngine) {
        val gen = ++localCaptureGeneration
        activeEngine = engine
        _localEngineActive.value = true
        var segmentResultSeen = false
        engine.start(
            onReady = {
                if (gen != localCaptureGeneration) return@start
                if (active && !paused && !stopRequested) {
                    _state.value = SessionSpeechState.Listening
                    startCaptureWatchdog()
                }
            },
            onSpeechStart = { detectedAtMs ->
                if (gen != localCaptureGeneration) return@start
                // P40-C.14: VAD onset é candidato; confirmação exige evidência de reconhecimento.
                // Atualiza por intervalo acústico enquanto não confirmado (evita retrodatação a ruído antigo).
                if (speechConfirmationEnabled && !_speechStarted.value) {
                    speechCandidateAtClockMs = detectedAtMs
                }
            },
            onPartial = { text ->
                if (gen != localCaptureGeneration) return@start
                if (!speechConfirmationEnabled) return@start
                _partial.value = text
                // Fallback para engines sem onSegmentResult (P40-C.16: não preempta segmento vinculado).
                if (!segmentResultSeen && hasSpeechRecognitionEvidence(text) && !_speechStarted.value && speechCandidateAtClockMs > 0L) {
                    confirmSpeechFromSegmentCandidate(speechCandidateAtClockMs)
                }
            },
            onFinal = { text ->
                if (gen != localCaptureGeneration) return@start
                if (!speechConfirmationEnabled) return@start
                if (text.isNotBlank()) {
                    accumulator.addFinal(text)
                    _transcript.value = accumulator.transcript()
                }
                if (!segmentResultSeen && hasSpeechRecognitionEvidence(text) && !_speechStarted.value && speechCandidateAtClockMs > 0L) {
                    confirmSpeechFromSegmentCandidate(speechCandidateAtClockMs)
                }
            },
            onError = { msg ->
                if (gen != localCaptureGeneration) return@start
                interruptWith(msg)
            },
            onSegmentBoundary = {
                if (gen != localCaptureGeneration) return@start
                // P40-C.14: fim de intervalo acústico sem confirmação -> candidato não pode vazar.
                if (!_speechStarted.value) speechCandidateAtClockMs = 0L
            },
            onSegmentResult = { text, candidateAtMs, _isFinal ->
                if (gen != localCaptureGeneration) return@start
                segmentResultSeen = true
                if (hasSpeechRecognitionEvidence(text)) {
                    if (candidateAtMs > 0L) confirmSpeechFromSegmentCandidate(candidateAtMs)
                    else if (speechCandidateAtClockMs > 0L) confirmSpeechFromCandidate()
                }
            },
        )
    }

    /** Parar explícito: pede o último segmento e finaliza em Idle. */
    fun stopSession() {
        val engine = activeEngine
        if (engine != null) {
            val gen = localCaptureGeneration
            stopRequested = true
            removeCaptureWatchdog()
            _state.value = SessionSpeechState.Processing
            engine.stop { if (gen == localCaptureGeneration) finalizeStopped() }
            return
        }
        if (paused || _state.value is SessionSpeechState.Interrupted) {
            finalizeStopped()
            return
        }
        if (!active) {
            _state.value = SessionSpeechState.Idle
            return
        }
        stopRequested = true
        removeCaptureWatchdog()
        _state.value = SessionSpeechState.Processing
        removeRestart()
        runCatching { recognizer?.stopListening() }
        finalizeRunnable?.let(poster::remove)
        val runnable = Runnable { finalizeStopped() }
        finalizeRunnable = runnable
        poster.postDelayed(runnable, FINALIZE_TIMEOUT_MS)
    }

    /** Cancela sem aproveitar o texto (fechar/descartar resultado). */
    fun cancelSession() {
        invalidateLocalCapture()
        activeEngine?.cancel()
        activeEngine?.release()
        activeEngine = null
        _localEngineActive.value = false
        sessionEngineChoice = SessionEngineChoice.UNSET
        removeCaptureWatchdog()
        removeRestart()
        finalizeRunnable?.let(poster::remove)
        finalizeRunnable = null
        active = false
        paused = false
        stopRequested = false
        destroyRecognizer()
        accumulator.clear()
        _transcript.value = ""
        _partial.value = ""
        _speechStarted.value = false
        speechDetectedAtClockMs = 0L
        speechCandidateAtClockMs = 0L
        speechConfirmationEnabledAtMs = 0L
        speechConfirmationLatencyMs = -1L
        _state.value = SessionSpeechState.Idle
    }

    /** Descarta a transcrição depois de calcular as métricas. */
    fun clearTranscript() {
        accumulator.clear()
        _transcript.value = ""
        _partial.value = ""
    }

    fun destroy() = cancelSession()

    private fun startListening() {
        if (!active || paused || stopRequested) return
        val r = recognizer ?: createRecognizer()
        runCatching { r.startListening(buildIntent()) }.onFailure {
            active = false
            destroyRecognizer()
            _state.value = SessionSpeechState.Interrupted(
                "Não foi possível abrir o microfone. Tente de novo."
            )
        }
    }

    private fun createRecognizer(): SpeechRecognizer {
        val r = SpeechRecognizer.createSpeechRecognizer(context ?: throw IllegalStateException("context required for system STT"))
        r.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {
                if (active && !paused) {
                    _state.value = SessionSpeechState.Listening
                    startCaptureWatchdog()
                }
            }

            override fun onBeginningOfSpeech() {
                // P40-C.5/C.14: candidato temporal; confirmação só com texto reconhecido.
                if (!speechConfirmationEnabled) return
                if (active && !paused && !_speechStarted.value) {
                    speechCandidateAtClockMs = clock()
                }
            }

            override fun onRmsChanged(rmsdB: Float) {}

            override fun onBufferReceived(buffer: ByteArray?) {}

            override fun onEndOfSpeech() {
                if (stopRequested) _state.value = SessionSpeechState.Processing
            }

            override fun onError(error: Int) {
                handleError(error)
            }

            override fun onResults(results: Bundle?) {
                finalizeRunnable?.let(poster::remove)
                finalizeRunnable = null
                val text = results
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                    .orEmpty()
                if (text.isNotBlank()) {
                    accumulator.addFinal(text)
                    _transcript.value = accumulator.transcript()
                    if (hasSpeechRecognitionEvidence(text)) confirmSpeechFromCandidate()
                    retryCount = 0
                }
                _partial.value = ""
                if (stopRequested) {
                    finalizeStopped()
                } else if (active && !paused) {
                    scheduleRestart()
                }
            }

            override fun onPartialResults(partialResults: Bundle?) {
                val text = partialResults
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                    .orEmpty()
                _partial.value = text.trim()
                if (hasSpeechRecognitionEvidence(text)) {
                    confirmSpeechFromCandidate()
                }
            }

            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        recognizer = r
        return r
    }

    private fun buildIntent(): Intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
        putExtra(
            RecognizerIntent.EXTRA_LANGUAGE_MODEL,
            RecognizerIntent.LANGUAGE_MODEL_FREE_FORM,
        )
        putExtra(RecognizerIntent.EXTRA_LANGUAGE, LANGUAGE_TAG)
        putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, LANGUAGE_TAG)
        putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
        putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
    }

    private fun handleError(error: Int) {
        if (stopRequested) {
            finalizeStopped()
            return
        }
        if (!active || paused) return
        android.util.Log.w("SessionSTT", "SpeechRecognizer error=$error retries=$retryCount")
        when (error) {
            SpeechRecognizer.ERROR_NO_MATCH,
            SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> {
                // Silêncio pode ser legítimo (usuário pensando/pausando) ou
                // captura indisponível (P36D-N1). Só interrompe com evidência
                // positiva de indisponibilidade; sem evidência, não bloqueia.
                _partial.value = ""
                val block = micCaptureChecker()
                if (block != null) {
                    interruptWith(block.message)
                    return
                }
                scheduleRestart(RESTART_SILENCE_MS)
            }
            SpeechRecognizer.ERROR_TOO_MANY_REQUESTS -> {
                // Insistir aqui só aumenta o bloqueio do serviço. Interrompe
                // com mensagem clara; o usuário decide quando retomar.
                interrupt(error)
            }
            SpeechRecognizer.ERROR_SERVER_DISCONNECTED,
            SpeechRecognizer.ERROR_NETWORK,
            SpeechRecognizer.ERROR_NETWORK_TIMEOUT,
            SpeechRecognizer.ERROR_SERVER ->
                retryOrInterrupt(error, RESTART_NETWORK_MS, maxRetries = 1)
            SpeechRecognizer.ERROR_RECOGNIZER_BUSY ->
                retryOrInterrupt(error, RESTART_BUSY_MS, maxRetries = 2)
            SpeechRecognizer.ERROR_CLIENT ->
                retryOrInterrupt(error, RESTART_BUSY_MS, maxRetries = 1)
            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS,
            SpeechRecognizer.ERROR_AUDIO -> interrupt(error)
            else -> interrupt(error)
        }
    }

    private fun retryOrInterrupt(error: Int, delayMs: Long, maxRetries: Int) {
        retryCount++
        if (retryCount <= maxRetries) {
            scheduleRestart(delayMs)
        } else {
            interrupt(error)
        }
    }

    private fun interruptWith(message: String) {
        active = false
        paused = false
        clearSpeechCandidate()
        removeCaptureWatchdog()
        removeRestart()
        finalizeRunnable?.let(poster::remove)
        finalizeRunnable = null
        invalidateLocalCapture()
        runCatching { activeEngine?.cancel() }
        runCatching { activeEngine?.release() }
        activeEngine = null
        _localEngineActive.value = false
        destroyRecognizer()
        _partial.value = ""
        _state.value = SessionSpeechState.Interrupted(message)
    }

    private fun interrupt(error: Int) {
        android.util.Log.w("SessionSTT", "interrupted error=$error retries=$retryCount")
        active = false
        paused = false
        clearSpeechCandidate()
        removeRestart()
        finalizeRunnable?.let(poster::remove)
        finalizeRunnable = null
        destroyRecognizer()
        _partial.value = ""
        _state.value = SessionSpeechState.Interrupted(voiceErrorMessage(error))
    }

    private fun scheduleRestart(delayMs: Long = RESTART_MS) {
        if (!active || paused || stopRequested) return
        // P40-C.6 (F2): candidato não confirmado não pode vazar para novo segmento/ciclo.
        clearSpeechCandidate()
        removeRestart()
        // Libera o segmento anterior antes de reutilizar a instância.
        runCatching { recognizer?.cancel() }
        val runnable = Runnable { if (active && !paused && !stopRequested) startListening() }
        restartRunnable = runnable
        poster.postDelayed(runnable, delayMs)
    }

    private fun removeRestart() {
        restartRunnable?.let(poster::remove)
        restartRunnable = null
    }

    /** P40-C.2 (F40-2): sonda periódica segura — só interrompe com evidência positiva. */
    private fun startCaptureWatchdog() {
        removeCaptureWatchdog()
        val runnable = object : Runnable {
            override fun run() {
                if (!active || paused || stopRequested) return
                val block = micCaptureChecker()
                if (block != null) {
                    interruptWith(block.message)
                    return
                }
                if (active && !paused && !stopRequested) {
                    poster.postDelayed(this, CAPTURE_WATCHDOG_MS)
                }
            }
        }
        captureWatchdog = runnable
        poster.postDelayed(runnable, CAPTURE_WATCHDOG_MS)
    }

    private fun removeCaptureWatchdog() {
        captureWatchdog?.let(poster::remove)
        captureWatchdog = null
    }

    private fun finalizeStopped() {
        invalidateLocalCapture()
        activeEngine?.release()
        activeEngine = null
        _localEngineActive.value = false
        sessionEngineChoice = SessionEngineChoice.UNSET
        clearSpeechCandidate()
        removeCaptureWatchdog()
        finalizeRunnable?.let(poster::remove)
        finalizeRunnable = null
        removeRestart()
        stopRequested = false
        active = false
        paused = false
        destroyRecognizer()
        _partial.value = ""
        _state.value = SessionSpeechState.Idle
    }

    private fun destroyRecognizer() {
        runCatching { recognizer?.stopListening() }
        runCatching { recognizer?.cancel() }
        runCatching { recognizer?.destroy() }
        recognizer = null
    }

    // --- P40-C.6: ganchos internos para teste JVM do caminho system (sem SpeechRecognizer real) ---
    internal fun testSetSystemListening() {
        if (active && !paused) _state.value = SessionSpeechState.Listening
    }
    internal fun testSimulateSystemBeginningOfSpeech() {
        if (!speechConfirmationEnabled) return
        if (active && !paused && !_speechStarted.value) {
            speechCandidateAtClockMs = clock()
        }
    }
    internal fun testSimulateSystemPartial(text: String) {
        _partial.value = text.trim()
        if (hasSpeechRecognitionEvidence(text)) confirmSpeechFromCandidate()
    }
    internal fun testSimulateSystemFinal(text: String) {
        if (text.isNotBlank()) {
            accumulator.addFinal(text)
            _transcript.value = accumulator.transcript()
            if (hasSpeechRecognitionEvidence(text)) confirmSpeechFromCandidate()
        }
        _partial.value = ""
        if (stopRequested) finalizeStopped() else if (active && !paused) scheduleRestart()
    }
    internal fun testSimulateSystemError(error: Int) { handleError(error) }
    internal fun testSimulateSystemEndOfSpeech() {
        if (stopRequested) _state.value = SessionSpeechState.Processing
    }

    companion object {
        const val LANGUAGE_TAG = "pt-BR"
        private const val START_DELAY_MS = 300L
        private const val RESTART_MS = 300L
        private const val RESTART_SILENCE_MS = 2_000L
        private const val RESTART_BUSY_MS = 2_000L
        private const val RESTART_NETWORK_MS = 5_000L
        private const val FINALIZE_TIMEOUT_MS = 3_000L
        /** P40-C.2 (F40-1): motor local escolhido na sessão não pôde ser restaurado. */
        internal const val LOCAL_ENGINE_UNAVAILABLE_MESSAGE =
            "O motor de voz local não está disponível. Verifique o modelo local e toque em Retomar."
        private const val CAPTURE_WATCHDOG_MS = 4_000L
        /** P40-C.5: janela máxima para confirmar candidato onBeginningOfSpeech com texto. */
        // Cobre latência de decodificação Sherpa; candidatos obsoletos são limpos por ciclo de vida.
        private const val SPEECH_CANDIDATE_MAX_AGE_MS = 60_000L
        private val SINGLE_CHAR_LEGIT_WORDS = setOf("a", "à", "e", "é", "o", "ó")
    }
}
