package com.bettertalker.app.data.voice

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Handler
import androidx.core.content.ContextCompat
import android.os.Looper
import android.util.Log
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineNemoEncDecCtcModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * STT engine baseado em sherpa-onnx ASR (NeMo CTC pt-BR int8).
 *
 * Pipeline: AudioCapture (16 kHz mono) → VadSegmenter → decode por segmento
 * em thread única (OfflineRecognizer é batch e serial).
 *
 * - Modelo sob demanda em filesDir/stt/ (125 MB, CC-BY-NC-4.0).
 * - Callbacks (onPartial/onFinal/onError) postados na main thread.
 * - Fila limitada de segmentos (4) para não estourar memória.
 * - Áudio nunca é gravado em disco.
 */
class SherpaSttEngine(private val context: Context) : SttEngine {

    private val tag = "SherpaStt"
    private val main = Handler(Looper.getMainLooper())
    private val modelDir = File(context.filesDir, "stt")
    private val modelFile = File(modelDir, "model.int8.onnx")
    private val tokensFile = File(modelDir, "tokens.txt")

    private var recognizer: OfflineRecognizer? = null
    private val capture = AudioCapture()
    private var vad = VadSegmenter()

    private val decodeExecutor = Executors.newSingleThreadExecutor { r ->
        Thread(r, "sherpa-decode").apply { isDaemon = true }
    }
    private val queueDepth = AtomicInteger(0)
    private val maxQueueDepth = 4

    private val capturing = AtomicBoolean(false)
    private var stopped = false
    private val generation = AtomicInteger(0)

    /** Chamado quando o modelo termina de carregar (na main). */
    private var readyCb: (() -> Unit)? = null

    private var onSpeechStartCb: (Long) -> Unit = {}
    private var onPartialCb: (String) -> Unit = {}
    private var onFinalCb: (String) -> Unit = {}
    private var onErrorCb: (String) -> Unit = {}
    private var onSegmentBoundaryCb: () -> Unit = {}
    private val speechStartNotified = AtomicBoolean(false)
    private val releaseEpoch = AtomicInteger(0)

    private val transcript = StringBuilder()

    override val modelState: SttEngine.ModelState
        get() = when {
            modelFile.exists() && tokensFile.exists() -> SttEngine.ModelState.READY
            else -> SttEngine.ModelState.NOT_DOWNLOADED
        }

    override val modelSizeBytes: Long
        get() = if (modelFile.exists()) modelFile.length() else 0L

    override fun isAvailable(): Boolean = modelFile.exists() && tokensFile.exists()

    private fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    override fun start(
        onReady: () -> Unit,
        onSpeechStart: (Long) -> Unit,
        onPartial: (String) -> Unit,
        onFinal: (String) -> Unit,
        onError: (String) -> Unit,
        onSegmentBoundary: () -> Unit,
    ) {
        onSpeechStartCb = onSpeechStart
        onPartialCb = onPartial
        onFinalCb = onFinal
        onErrorCb = onError
        onSegmentBoundaryCb = onSegmentBoundary
        this.readyCb = onReady

        if (!isAvailable()) {
            postError("Modelo STT não baixado. Baixe em Configurações → Voz.")
            return
        }
        if (!hasMicPermission()) {
            postError("Permita o microfone para usar o reconhecimento de voz.")
            return
        }
        val gen = generation.incrementAndGet()
        stopped = false
        vad = VadSegmenter()
        speechStartNotified.set(false)
        synchronized(transcript) { transcript.clear() }
        // Carrega o modelo fora da main (2s) e só então abre o microfone.
        decodeExecutor.execute {
            try {
                if (recognizer == null) loadModel()
                if (gen != generation.get()) return@execute
                capturing.set(true)
                capture.onAudioChunk = { shorts, count ->
                    if (capturing.get() && gen == generation.get()) {
                        val floats = capture.shortsToFloats(shorts, count)
                        val segments = vad.feed(floats)
                        if (!speechStartNotified.get() && vad.hasSustainedSpeech) {
                            if (speechStartNotified.compareAndSet(false, true)) {
                                val detectedAtMs = System.nanoTime() / 1_000_000L
                                Log.i(tag, "SpeechStart source=vad_sustained gen=$gen")
                                main.post { if (gen == generation.get()) onSpeechStartCb(detectedAtMs) }
                            }
                        }
                        for (seg in segments) enqueueDecode(seg, gen, releaseEpoch.get())
                        // P40-C.14: novo intervalo acústico => novo candidato possível.
                        if (segments.isNotEmpty() && !vad.hasSustainedSpeech) {
                            speechStartNotified.set(false)
                            main.post { if (gen == generation.get()) onSegmentBoundaryCb() }
                        }
                        // P40-C.14: novo intervalo acústico => novo candidato possível.
                        if (segments.isNotEmpty() && !vad.hasSustainedSpeech) {
                            speechStartNotified.set(false)
                            main.post { if (gen == generation.get()) onSegmentBoundaryCb() }
                        }
                    }
                }
                capture.start()
                main.post { readyCb?.invoke() }
                Log.i(tag, "Started: model=${modelFile.name}")
            } catch (e: Exception) {
                Log.e(tag, "Start failed: ${e.message}")
                postError("Falha ao iniciar STT: ${e.message}")
            }
        }
    }

    private fun loadModel() {
        val config = OfflineRecognizerConfig(
            featConfig = FeatureConfig(sampleRate = 16000, featureDim = 80),
            modelConfig = OfflineModelConfig(
                nemo = OfflineNemoEncDecCtcModelConfig(
                    model = modelFile.absolutePath,
                ),
                tokens = tokensFile.absolutePath,
                numThreads = 1,
                debug = false,
            ),
        )
        recognizer = OfflineRecognizer(null, config)
        Log.i(tag, "Model loaded: ${modelFile.name}")
    }

    private fun enqueueDecode(segment: FloatArray, gen: Int, relEpoch: Int = releaseEpoch.get()) {
        if (queueDepth.get() >= maxQueueDepth) {
            Log.w(tag, "Decode queue full — dropping segment (${segment.size} samples)")
            return
        }
        queueDepth.incrementAndGet()
        decodeExecutor.execute {
            try {
                if (gen != generation.get()) return@execute
                if (relEpoch != releaseEpoch.get()) return@execute
                decodeSegment(segment, gen, relEpoch)
            } catch (e: Exception) {
                Log.e(tag, "Decode failed: ${e.message}")
                postError("Falha ao transcrever um trecho.")
            } finally {
                queueDepth.decrementAndGet()
            }
        }
    }

    private fun decodeSegment(samples: FloatArray, gen: Int, relEpoch: Int) {
        val rec = recognizer ?: return
        val stream = rec.createStream()
        try {
            stream.acceptWaveform(samples, AudioCapture.SAMPLE_RATE)
            rec.decode(stream)
            val text = rec.getResult(stream).text.trim()
            if (text.isNotBlank() && gen == generation.get() && relEpoch == releaseEpoch.get()) {
                synchronized(transcript) {
                    if (transcript.isNotEmpty()) transcript.append(' ')
                    transcript.append(text)
                }
                val full = transcript.toString()
                // onFinal = segmento (o accumulator do Session concatena);
                // onPartial = acumulado (só para indicador).
                main.post {
                    if (gen == generation.get() && relEpoch == releaseEpoch.get()) {
                        onFinalCb(text)
                        onPartialCb(full)
                    }
                }
                Log.i(tag, "Segment decoded: ${text.length} chars")
            }
        } finally {
            stream.release()
        }
    }

    override fun pause() {
        capturing.set(false)
        capture.stop()
        val gen = generation.get()
        val pending = vad.flush()
        if (pending != null) enqueueDecode(pending, gen, releaseEpoch.get())
    }

    override fun resume() {
        if (!isAvailable()) {
            postError("Modelo STT não baixado.")
            return
        }
        if (!hasMicPermission()) {
            postError("Permita o microfone para usar o reconhecimento de voz.")
            return
        }
        val gen = generation.get()
        vad = VadSegmenter()
        speechStartNotified.set(false)
        stopped = false
        if (recognizer == null) {
            decodeExecutor.execute {
                try {
                    loadModel()
                    if (gen != generation.get()) return@execute
                    capturing.set(true)
                    capture.onAudioChunk = { shorts, count ->
                        if (capturing.get() && gen == generation.get()) {
                            val floats = capture.shortsToFloats(shorts, count)
                            val segments = vad.feed(floats)
                            if (!speechStartNotified.get() && vad.hasSustainedSpeech) {
                                if (speechStartNotified.compareAndSet(false, true)) {
                                    val detectedAtMs = System.nanoTime() / 1_000_000L
                                    Log.i(tag, "SpeechStart source=vad_sustained gen=$gen")
                                    main.post { if (gen == generation.get()) onSpeechStartCb(detectedAtMs) }
                                }
                            }
                            for (seg in segments) enqueueDecode(seg, gen, releaseEpoch.get())
                        }
                    }
                    capture.start()
                    main.post { readyCb?.invoke() }
                } catch (e: Exception) {
                    postError("Falha ao carregar o modelo: ${e.message}")
                }
            }
        } else {
            capturing.set(true)
            capture.onAudioChunk = { shorts, count ->
                if (capturing.get() && gen == generation.get()) {
                    val floats = capture.shortsToFloats(shorts, count)
                    val segments = vad.feed(floats)
                    if (!speechStartNotified.get() && vad.hasSustainedSpeech) {
                        if (speechStartNotified.compareAndSet(false, true)) {
                            val detectedAtMs = System.nanoTime() / 1_000_000L
                            Log.i(tag, "SpeechStart source=vad_sustained gen=$gen")
                            main.post { if (gen == generation.get()) onSpeechStartCb(detectedAtMs) }
                        }
                    }
                    for (seg in segments) enqueueDecode(seg, gen, releaseEpoch.get())
                    // P40-C.14: novo intervalo acústico => novo candidato possível.
                    if (segments.isNotEmpty() && !vad.hasSustainedSpeech) {
                        speechStartNotified.set(false)
                        main.post { if (gen == generation.get()) onSegmentBoundaryCb() }
                    }
                }
            }
            capture.start()
            main.post { readyCb?.invoke() }
        }
    }

    override fun stop(onDone: (() -> Unit)?) {
        if (stopped) {
            main.post { onDone?.invoke() }
            return
        }
        stopped = true
        capturing.set(false)
        capture.stop()
        val gen = generation.get()
        val pending = vad.flush()
        if (pending != null) enqueueDecode(pending, gen, releaseEpoch.get())
        // Espera a fila esvaziar (última frase) em thread separada, com timeout.
        Thread {
            val deadline = System.currentTimeMillis() + 15_000
            while (queueDepth.get() > 0 && System.currentTimeMillis() < deadline) {
                Thread.sleep(50)
            }
            Log.i(tag, "Stopped: transcript=${transcript.length} chars")
            main.post { onDone?.invoke() }
        }.start()
    }

    override fun cancel() {
        generation.incrementAndGet()
        stopped = true
        capturing.set(false)
        capture.stop()
        vad.reset()
        synchronized(transcript) { transcript.clear() }
        Log.i(tag, "Cancelled")
    }

    override fun markCaptureReleased() {
        // P40-C.14: descarta áudio/segmentos anteriores à liberação efetiva.
        releaseEpoch.incrementAndGet()
        vad.reset()
        speechStartNotified.set(false)
        synchronized(transcript) { transcript.clear() }
        Log.i(tag, "CaptureReleased: pre-release audio discarded")
    }

    override fun release() {
        cancel()
        decodeExecutor.shutdown()
        recognizer?.release()
        recognizer = null
        Log.i(tag, "Released")
    }

    private fun postError(msg: String) {
        Log.e(tag, msg)
        main.post { onErrorCb(msg) }
    }
}
