package com.bettertalker.app.data.voice

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.sin
import kotlin.math.PI

/**
 * P40-C.11 — robustez do VAD contra falso início por ruído ambiente (F-D5-1).
 * Fixtures sintéticas representativas; não substituem teste físico.
 */
class P40C11VadSegmenterTest {

    private val sr = AudioCapture.SAMPLE_RATE

    private fun tone(seconds: Double, amp: Float, freq: Double = 200.0): FloatArray {
        val n = (sr * seconds).toInt()
        return FloatArray(n) { i -> (amp * sin(2.0 * PI * freq * i / sr)).toFloat() }
    }

    private fun silence(seconds: Double) = FloatArray((sr * seconds).toInt()) { 0f }

    // 1. Silêncio digital.
    @Test
    fun silencioDigitalNaoDispara() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        vad.feed(silence(3.0))
        assertFalse(vad.hasSustainedSpeech)
        assertNull(vad.flush())
    }

    // 2. Ruído ambiente persistente (flutuante ao redor do limiar) — não deve sustentar corrida contígua.
    @Test
    fun ruidoAmbienteFlutuanteNaoDispara() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        // Alterna 100ms acima do limiar e 300ms abaixo (> gap 250ms do C.12), por 5s
        repeat(12) {
            vad.feed(tone(0.1, 0.012f, 100.0)) // acima limiar
            vad.feed(tone(0.3, 0.003f, 100.0)) // abaixo limiar, gap > 250ms
        }
        assertFalse("ruído flutuante com gaps não deve sustentar 400ms contíguos", vad.hasSustainedSpeech)
    }

    // 3. Ruídos breves repetidos.
    @Test
    fun ruidosBrevesRepetidosNaoSustentam() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        repeat(10) {
            vad.feed(tone(0.08, 0.03f)) // 80ms burst
            assertFalse(vad.hasSustainedSpeech)
            vad.feed(silence(0.25)) // 250ms gap > 150ms
        }
        assertFalse(vad.hasSustainedSpeech)
    }

    // 4. Fala legítima em volume baixo e normal.
    @Test
    fun falaLegitimaVolumeBaixoDispara() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        vad.feed(tone(0.3, 0.015f)) // baixo, 300ms - insuficiente
        assertFalse(vad.hasSustainedSpeech)
        vad.feed(tone(0.2, 0.015f)) // +200ms = 500ms
        assertTrue(vad.hasSustainedSpeech)
    }

    @Test
    fun falaLegitimaVolumeNormalDispara() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        vad.feed(tone(0.5, 0.05f))
        assertTrue(vad.hasSustainedSpeech)
    }

    // 5. Fala contínua antes da primeira transcrição final: start antecipado por VAD.
    @Test
    fun falaContinuaDisparaAntesDeSegmentoFinal() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.5, 0.04f)) // 500ms fala, sem silêncio de corte
        assertTrue("deve disparar antes do corte de segmento por silêncio", vad.hasSustainedSpeech)
    }

    // 6. Ensaio curto seguido de stop (flush).
    @Test
    fun ensaioCurtoSeguidoDeFlushProduzSegmento() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 800)
        vad.feed(tone(0.6, 0.04f))
        assertTrue(vad.hasSustainedSpeech)
        val seg = vad.flush()
        assertTrue(seg != null && seg.isNotEmpty())
    }

    // 7. Pausa e retomada (reset entre sessões captura).
    @Test
    fun pausaRetomadaResetNaoVazaEstado() {
        val vad = VadSegmenter(speechThreshold = 0.01f, silenceDurationMs = 100)
        vad.feed(tone(0.5, 0.04f))
        assertTrue(vad.hasSustainedSpeech)
        vad.reset()
        assertFalse(vad.hasSustainedSpeech)
        assertNull(vad.flush())
        // após reset, silêncio não dispara
        vad.feed(silence(1.0))
        assertFalse(vad.hasSustainedSpeech)
    }
}
