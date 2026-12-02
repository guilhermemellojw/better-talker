package com.bettertalker.app.data.voice

import org.junit.Assert.*
import org.junit.Test
import kotlin.math.PI
import kotlin.math.sin

/**
 * P40-C.12 — R1 (fala fragmentada) e R2 (integridade de segmentos).
 * Fixtures sintéticas para comportamento VAD; não provam reconhecimento de voz humana.
 */
class P40C12VadSegmenterFixTest {
    private val sr = AudioCapture.SAMPLE_RATE
    private fun tone(sec: Double, amp: Float, freq: Double = 200.0): FloatArray {
        val n = (sr * sec).toInt()
        return FloatArray(n) { i -> (amp * sin(2.0 * PI * freq * i / sr)).toFloat() }
    }
    private fun silence(sec: Double) = FloatArray((sr * sec).toInt()) { 0f }

    // R1 fail-first (baseline C.11): 300ms fala + 200ms silêncio + 300ms fala não detectava.
    @Test
    fun r1_fragmentedSpeechDetected() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.3, 0.04f))
        assertFalse(vad.hasSustainedSpeech)
        vad.feed(silence(0.2)) // gap <= 250ms
        vad.feed(tone(0.3, 0.04f))
        assertTrue("fala fragmentada legítima deve ser detectada (R1)", vad.hasSustainedSpeech)
    }

    @Test
    fun r1_fragmentedSpeechMultipleGaps() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.2, 0.04f))
        vad.feed(silence(0.2))
        vad.feed(tone(0.2, 0.04f))
        vad.feed(silence(0.2))
        vad.feed(tone(0.2, 0.04f))
        assertTrue(vad.hasSustainedSpeech)
    }

    @Test
    fun r1_longGapStillResets() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.3, 0.04f))
        vad.feed(silence(0.4)) // > 250ms
        vad.feed(tone(0.3, 0.04f))
        assertFalse("gap > 250ms deve resetar corrida (proteção ruído)", vad.hasSustainedSpeech)
    }

    // R2 fail-first (baseline C.11): cauda pós-corte perdida quando finalização ocorria no meio do chunk.
    @Test
    fun r2_tailPreservedAfterMidChunkCut() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        // 600ms fala + 200ms silêncio (trigger cut ~100ms) + 300ms fala
        val chunk = tone(0.6, 0.04f) + silence(0.2) + tone(0.3, 0.04f)
        val segs = vad.feed(chunk)
        assertTrue("deve finalizar primeiro segmento", segs.isNotEmpty())
        val tail = vad.feed(silence(0.3)).firstOrNull() ?: vad.flush()
        assertNotNull("cauda após corte deve ser preservada", tail)
        assertTrue("cauda deve conter fala", tail!!.any { kotlin.math.abs(it) > 0.01f })
    }

    @Test
    fun r2_multipleFinalizationsInSameChunk() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        // dois segmentos completos no mesmo chunk
        val chunk = tone(0.6, 0.04f) + silence(0.3) + tone(0.6, 0.04f) + silence(0.3)
        val segs = vad.feed(chunk)
        val all = segs.toMutableList()
        vad.flush()?.let { all.add(it) }
        assertTrue("deve produzir >=2 segmentos", all.size >= 2)
    }

    @Test
    fun r2_chunkSizeEquivalence() {
        fun runWithChunkSize(chunkSize: Int): Int {
            val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 200)
            val audio = tone(0.8, 0.04f) + silence(0.4) + tone(0.8, 0.04f) + silence(0.4)
            val segs = mutableListOf<FloatArray>()
            var i = 0
            while (i < audio.size) {
                val end = minOf(i + chunkSize, audio.size)
                segs.addAll(vad.feed(audio.copyOfRange(i, end)))
                i = end
            }
            vad.flush()?.let { segs.add(it) }
            return segs.size
        }
        val a = runWithChunkSize(160)   // 10ms
        val b = runWithChunkSize(1600)  // 100ms
        val c = runWithChunkSize(8000)  // 500ms
        assertEquals("segmentação deve ser equivalente entre tamanhos de chunk", a, b)
        assertEquals(a, c)
    }

    @Test
    fun r2_flushPreservesPendingSpeech() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.6, 0.04f))
        val flushed = vad.flush()
        assertNotNull(flushed)
        assertTrue(flushed!!.isNotEmpty())
    }

    @Test
    fun resetClearsState() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        vad.feed(tone(0.6, 0.04f))
        assertTrue(vad.hasSustainedSpeech)
        vad.reset()
        assertFalse(vad.hasSustainedSpeech)
        assertNull(vad.flush())
    }

    // Obrigatórios do enunciado
    @Test
    fun silencioDigitalObrigatorio() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        vad.feed(silence(2.0))
        assertFalse(vad.hasSustainedSpeech)
        assertNull(vad.flush())
    }

    @Test
    fun ruidoPersistenteAcimaLimiarCaracterizado() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        // Ruído constante acima do limiar é indistinguível de fala por energia pura (limitação conhecida).
        vad.feed(tone(1.0, 0.02f, 100.0))
        // Comportamento caracterizado: VAD baseado em energia pode disparar; não é prova de voz humana.
        assertTrue("limitação conhecida: energia constante acima limiar dispara VAD", vad.hasSustainedSpeech)
    }

    @Test
    fun ruidoFlutuanteAcimaLimiarComGaps() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        // Acima do limiar mas com gaps > 250ms: não deve sustentar.
        repeat(10) {
            vad.feed(tone(0.1, 0.03f, 100.0))
            vad.feed(silence(0.3))
        }
        assertFalse(vad.hasSustainedSpeech)
    }

    @Test
    fun ruidosBrevesGapsInferiores150msAcumulam() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        // Gaps 100ms < 150ms: corrida não reseta (caracterizado). 5x100ms fala com gaps 100ms = 500ms fala em 900ms.
        repeat(5) {
            vad.feed(tone(0.1, 0.03f))
            if (it < 4) vad.feed(silence(0.1))
        }
        // Com gap tolerance 250ms, gaps de 100ms não resetam - sustentação pode ocorrer.
        // Isso é tradeoff R1; documentado como limitação.
        assertTrue(vad.hasSustainedSpeech)
    }

    @Test
    fun ruidosBrevesGapsSuperiores150msNaoSustentam() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        repeat(6) {
            vad.feed(tone(0.1, 0.03f))
            vad.feed(silence(0.3)) // > 250ms efetivamente reseta
        }
        assertFalse(vad.hasSustainedSpeech)
    }

    @Test
    fun falaContinuaCurtaNaoDispara() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.3, 0.04f)) // 300ms < 400ms
        assertFalse(vad.hasSustainedSpeech)
    }

    @Test
    fun falaContinuaDetectada() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.5, 0.04f))
        assertTrue(vad.hasSustainedSpeech)
    }
}
