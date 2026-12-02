package com.bettertalker.app.data.voice

/**
 * Abstração de motor de reconhecimento de fala (STT).
 *
 * Implementações:
 * - SystemSttEngine: usa SpeechRecognizer nativo (atual)
 * - SherpaSttEngine: usa sherpa-onnx ASR (futuro, modelo sob demanda)
 */
interface SttEngine {
    /** Estado do motor. */
    enum class ModelState { NOT_DOWNLOADED, DOWNLOADING, READY, ERROR }

    /** Estado atual do modelo. */
    val modelState: ModelState

    /** Tamanho do modelo em disco (bytes), ou 0 se não baixado. */
    val modelSizeBytes: Long

    /**
     * Inicia a captura de áudio e reconhecimento.
     * @param onSpeechStart atividade de fala detectada (antes da primeira transcrição)
     * @param onPartial callback para resultados parciais
     * @param onFinal callback para resultado final
     * @param onError callback para erros
     */
    fun start(
        onReady: () -> Unit = {},
        onSpeechStart: (Long) -> Unit = {},
        onPartial: (String) -> Unit = {},
        onFinal: (String) -> Unit = {},
        onError: (String) -> Unit = {},
        onSegmentBoundary: () -> Unit = {},
        onSegmentResult: (text: String, candidateAtMs: Long, isFinal: Boolean) -> Unit = { _, _, _ -> },
    )

    /** Pausa a captura (preserva transcrição). */
    fun pause()

    /** Retoma a captura. */
    fun resume()

    /** Para a captura e finaliza. [onDone] é chamado quando a fila esvaziar. */
    fun stop(onDone: (() -> Unit)? = null)

    /** Cancela sem aproveitar o texto. */
    fun cancel()

    /** Libera recursos. */
    fun release()

    /** Verifica se o motor está disponível. */
    fun isAvailable(): Boolean

    /** P40-C.14: descarta áudio/segmentos capturados antes da liberação efetiva da análise. */
    fun markCaptureReleased() {}
}
