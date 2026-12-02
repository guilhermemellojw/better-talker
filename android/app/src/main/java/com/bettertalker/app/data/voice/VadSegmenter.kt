package com.bettertalker.app.data.voice

/**
 * VAD (Voice Activity Detection) simples por energia (RMS).
 *
 * Segmenta o áudio em blocos de fala separados por silêncio.
 * Cada bloco é um segmento independente para decodificação.
 *
 * Memória: não acumula segmentos; [feed] devolve o segmento finalizado
 * (ou null). O chamador é responsável por consumir/descartar.
 */
class VadSegmenter(
    /** Limiar de RMS para considerar "fala" (0..1). */
    private val speechThreshold: Float = 0.01f,
    /** Duração mínima de silêncio para cortar segmento (ms). */
    private val silenceDurationMs: Int = 800,
    /** Duração máxima de um segmento (ms). */
    private val maxSegmentMs: Int = 30_000,
    /** Sample rate. */
    private val sampleRate: Int = AudioCapture.SAMPLE_RATE,
) {
    private val silenceSamples = silenceDurationMs * sampleRate / 1000
    private val maxSegmentSamples = maxSegmentMs * sampleRate / 1000
    private val maxRunGapSamples = 250 * sampleRate / 1000 // 250ms: tolera pausas naturais curtas (R1), limita ruído esparso
    private val sustainedSpeechSamples = (sampleRate * 0.4).toInt() // 400ms contíguos para reduzir falso positivo de ruído ambiente

    private val currentSegment = mutableListOf<Float>()
    private var silenceCount = 0
    private var hadSpeech = false
    private var speechSampleCount = 0
    private var speechRunSamples = 0
    private var sustainedReached = false

    /** true se já detectou fala no segmento atual acumulado. */
    val hasSpeech: Boolean get() = hadSpeech

    /** P40-C.11/C.12: evidência sustentada contígua (400ms, gap máximo 250ms) para evitar ruído ambiente. */
    val hasSustainedSpeech: Boolean get() = sustainedReached || speechRunSamples > sustainedSpeechSamples

    /**
     * Alimenta um chunk de áudio. Retorna segmentos finalizados (pode ser >1).
     * Processamento incremental: preserva fronteira de chunk/janela, não inclui cauda
     * pós-corte no segmento finalizado e não descarta amostras restantes.
     */
    fun feed(chunk: FloatArray): List<FloatArray> {
        val finalized = mutableListOf<FloatArray>()
        val windowSize = sampleRate / 50 // 20ms
        var offset = 0
        while (offset < chunk.size) {
            val end = minOf(offset + windowSize, chunk.size)
            // anexa amostras da janela ao segmento atual (incremental)
            for (i in offset until end) currentSegment.add(chunk[i])
            var sumSq = 0.0
            for (i in offset until end) {
                val s = chunk[i].toDouble()
                sumSq += s * s
            }
            val rms = kotlin.math.sqrt(sumSq / (end - offset)).toFloat()
            val windowSamples = end - offset
            if (rms < speechThreshold) {
                silenceCount += windowSamples
                if (silenceCount > maxRunGapSamples) speechRunSamples = 0
            } else {
                silenceCount = 0
                hadSpeech = true
                speechSampleCount += windowSamples
                speechRunSamples += windowSamples
                if (speechRunSamples > sustainedSpeechSamples) sustainedReached = true
            }
            offset = end
            // Finaliza segmento se silêncio suficiente ou tamanho máximo
            if (currentSegment.size >= maxSegmentSamples ||
                (silenceCount >= silenceSamples && currentSegment.size > sampleRate / 2)
            ) {
                if (hadSpeech && speechSampleCount > sampleRate / 4) {
                    finalized.add(currentSegment.toFloatArray())
                }
                currentSegment.clear()
                silenceCount = 0
                hadSpeech = false
                speechSampleCount = 0
                speechRunSamples = 0
                // continua processando o restante do chunk no novo segmento
            }
        }
        return finalized
    }

    /** Compat: primeiro segmento finalizado, ou null. */
    fun feedFirst(chunk: FloatArray): FloatArray? = feed(chunk).firstOrNull()

    /**
     * Finaliza o segmento atual (chamado ao parar/pausar).
     * Retorna o segmento pendente (se houver fala suficiente).
     */
    fun flush(): FloatArray? {
        val out = if (hadSpeech && speechSampleCount > sampleRate / 4) {
            currentSegment.toFloatArray()
        } else null
        currentSegment.clear()
        silenceCount = 0
        hadSpeech = false
        speechSampleCount = 0
        speechRunSamples = 0
        sustainedReached = false
        return out
    }

    /** Limpa o estado sem produzir segmento. */
    fun reset() {
        currentSegment.clear()
        silenceCount = 0
        hadSpeech = false
        speechSampleCount = 0
        speechRunSamples = 0
        sustainedReached = false
    }
}
