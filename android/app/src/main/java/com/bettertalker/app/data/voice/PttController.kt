package com.bettertalker.app.data.voice

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Controlador do push-to-talk: liga a [PttMachine] aos motores reais.
 *
 * - [press] abre o microfone (local ou fallback); [release] finaliza e
 *   entrega a transcrição; [cancel] descarta e libera o microfone.
 * - Nunca mantém escuta sem o botão pressionado.
 * - O motor é criado uma vez e reaproveitado; [dispose] libera o modelo.
 * - Callbacks são mutáveis porque a tela dona (nota/foco) pode mudar sem
 *   recriar o motor.
 */
class PttController(
    private val engines: PttEngineProvider,
    private val schedule: ((delayMs: Long, action: () -> Unit) -> (() -> Unit))? = null,
) {
    private val machine = PttMachine()
    private val _state = MutableStateFlow<PttState>(PttState.Idle)
    val state: StateFlow<PttState> = _state.asStateFlow()

    private val _partial = MutableStateFlow("")
    val partial: StateFlow<String> = _partial.asStateFlow()

    private val _choice = MutableStateFlow<PttSttChoice?>(null)
    val choice: StateFlow<PttSttChoice?> = _choice.asStateFlow()

    /** Texto final pronto para enviar ao fio da nota. */
    var onTranscript: (String) -> Unit = {}

    /** Erro humano para snackbar; nunca stack/HTTP. */
    var onError: (String) -> Unit = {}

    /** A UI deve parar o TTS antes de abrir o microfone (barge-in). */
    var onStopSpeaking: () -> Unit = {}

    /** A UI deve cancelar a geração em andamento antes de abrir o microfone. */
    var onStopThinking: () -> Unit = {}

    private var selection: PttSelection? = null
    private var engine: SttEngine? = null
    private var voiceTurn = false
    private var disposed = false
    private val transcript = StringBuilder()

    private var autoListen = false
    private var autoSilenceMs = 2_500L
    private var autoMaxListenMs = 15_000L
    private var cancelSilenceTimer: (() -> Unit)? = null
    private var cancelMaxListenTimer: (() -> Unit)? = null

    fun press() {
        pressInternal(auto = false)
    }

    /**
     * Retomada conversacional: escuta sem segurar PTT e finaliza automaticamente
     * por silêncio ou limite máximo. Preserva cancelamento manual.
     */
    fun pressAuto(
        silenceMs: Long = 2_500L,
        maxListenMs: Long = 15_000L,
    ) {
        autoSilenceMs = silenceMs
        autoMaxListenMs = maxListenMs
        pressInternal(auto = true)
    }

    private fun pressInternal(auto: Boolean) {
        if (disposed) return
        val previous = machine.state
        if (!machine.press()) return
        autoListen = auto
        sync()
        if (previous == PttState.Speaking) {
            runCatching { onStopSpeaking() }
        }
        if (previous == PttState.Thinking) {
            runCatching { onStopThinking() }
        }
        clearAutoTimers()
        transcript.clear()
        _partial.value = ""
        val sel = selection ?: engines.create()?.also {
            selection = it
            _choice.value = it.choice
        }
        val eng = sel?.engine
        if (eng == null) {
            fail("Reconhecimento de voz indisponível neste aparelho.")
            return
        }
        engine = eng
        eng.start(
            onReady = {
                if (!disposed && machine.state == PttState.Starting) {
                    machine.engineReady()
                    sync()
                    if (autoListen) armMaxListenTimer()
                }
            },
            onPartial = { text ->
                if (!disposed && machine.state == PttState.Listening) {
                    _partial.value = text
                    if (autoListen) armSilenceTimer()
                }
            },
            onFinal = { text ->
                if (!disposed) {
                    appendTranscript(text)
                    if (autoListen && machine.state == PttState.Listening) armSilenceTimer()
                }
            },
            onError = { message ->
                if (!disposed && machine.state != PttState.Idle) fail(message)
            },
        )
    }

    fun release() {
        if (disposed) return
        clearAutoTimers()
        when (machine.state) {
            // Soltou antes de o microfone abrir: não há fala para aproveitar.
            PttState.Starting -> cancel()
            PttState.Listening -> {
                machine.release()
                sync()
                val eng = engine
                if (eng == null) {
                    fail("Reconhecimento de voz indisponível neste aparelho.")
                    return
                }
                eng.stop {
                    if (disposed || machine.state != PttState.Transcribing) return@stop
                    val text = transcript.toString().trim()
                    if (text.isBlank()) {
                        if (autoListen) {
                            cancelAutoListenNoSpeech()
                        } else {
                            fail("Não entendi — tente falar mais perto do microfone.")
                        }
                    } else {
                        voiceTurn = true
                        autoListen = false
                        _partial.value = ""
                        runCatching { onTranscript(text) }
                        machine.transcriptReady()
                        sync()
                    }
                }
            }
            else -> Unit
        }
    }

    fun cancel() {
        if (disposed) return
        val wasSpeaking = machine.state == PttState.Speaking
        clearAutoTimers()
        autoListen = false
        machine.cancel()
        sync()
        engine?.cancel()
        transcript.clear()
        _partial.value = ""
        voiceTurn = false
        if (wasSpeaking) runCatching { onStopSpeaking() }
    }

    /** Chamado pela UI quando o turno do Copilot terminou. */
    fun onResponseFinished(spoken: Boolean) {
        if (!voiceTurn || machine.state != PttState.Thinking) return
        machine.responseFinished(spoken)
        sync()
        if (!spoken) voiceTurn = false
    }

    fun onSpeakingStarted() {
        if (!voiceTurn) return
        machine.ttsStarted()
        sync()
    }

    fun onSpeakingFinished() {
        if (!voiceTurn) return
        machine.ttsFinished()
        sync()
        if (machine.state == PttState.Idle) voiceTurn = false
    }

    /** Limpa erro/turno sem abrir microfone. */
    fun reset() {
        if (disposed) return
        machine.reset()
        sync()
        voiceTurn = false
        _partial.value = ""
    }

    fun dispose() {
        if (disposed) return
        disposed = true
        val wasSpeaking = machine.state == PttState.Speaking
        clearAutoTimers()
        autoListen = false
        machine.cancel()
        sync()
        engine?.cancel()
        engine = null
        selection = null
        _choice.value = null
        transcript.clear()
        _partial.value = ""
        voiceTurn = false
        runCatching { engines.release() }
        if (wasSpeaking) runCatching { onStopSpeaking() }
    }

    private fun armSilenceTimer() {
        cancelSilenceTimer?.invoke()
        val sched = schedule ?: return
        cancelSilenceTimer = sched(autoSilenceMs) {
            if (disposed || !autoListen || machine.state != PttState.Listening) return@sched
            if (transcript.isNotBlank() || _partial.value.trim().isNotBlank()) {
                release()
            } else {
                cancelAutoListenNoSpeech()
            }
        }
    }

    private fun armMaxListenTimer() {
        cancelMaxListenTimer?.invoke()
        val sched = schedule ?: return
        cancelMaxListenTimer = sched(autoMaxListenMs) {
            if (disposed || !autoListen || machine.state != PttState.Listening) return@sched
            if (transcript.isNotBlank() || _partial.value.trim().isNotBlank()) {
                release()
            } else {
                cancelAutoListenNoSpeech()
            }
        }
    }

    private fun clearAutoTimers() {
        cancelSilenceTimer?.invoke()
        cancelSilenceTimer = null
        cancelMaxListenTimer?.invoke()
        cancelMaxListenTimer = null
    }

    private fun cancelAutoListenNoSpeech() {
        clearAutoTimers()
        autoListen = false
        engine?.cancel()
        machine.reset()
        sync()
        transcript.clear()
        _partial.value = ""
        voiceTurn = false
    }

    private fun appendTranscript(text: String) {
        val clean = text.trim()
        if (clean.isEmpty()) return
        if (transcript.isNotEmpty()) transcript.append(' ')
        transcript.append(clean)
    }

    private fun fail(message: String) {
        // Segurança: erro no meio da escuta não pode deixar o microfone aberto.
        clearAutoTimers()
        autoListen = false
        engine?.cancel()
        machine.fail(message)
        sync()
        runCatching { onError(message) }
    }

    private fun sync() {
        _state.value = machine.state
    }
}
