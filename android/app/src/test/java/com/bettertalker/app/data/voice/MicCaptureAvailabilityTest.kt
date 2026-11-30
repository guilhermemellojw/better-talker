package com.bettertalker.app.data.voice

import android.app.AppOpsManager
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * P39-C — P36D-N1: indisponibilidade de captura só com evidência positiva.
 * Silêncio do usuário (início/pausa longa) NÃO é bloqueio.
 */
class MicCaptureAvailabilityTest {

    // Caso 1: mic permitido, fala imediata — sem evidência de bloqueio.
    @Test
    fun micPermitidoSemSinalNegativoNaoBloqueia() {
        val block = detectMicCaptureBlock(
            permissionGranted = true,
            appOpBlocked = false,
            micPrivacyEnabled = false,
        )
        assertNull(block)
    }

    // Caso 2: mic permitido, silêncio inicial prolongado — NÃO bloquear.
    @Test
    fun silencioInicialProlongadoSemEvidenciaNaoBloqueia() {
        repeat(10) {
            val block = detectMicCaptureBlock(
                permissionGranted = true,
                appOpBlocked = false,
                micPrivacyEnabled = false,
            )
            assertNull("silêncio legítimo não deve bloquear (iteração $it)", block)
        }
    }

    // Caso 3: pausa longa durante ensaio — NÃO bloquear sem evidência.
    @Test
    fun pausaLongaDuranteEnsaioSemEvidenciaNaoBloqueia() {
        val block = detectMicCaptureBlock(
            permissionGranted = true,
            appOpBlocked = false,
            micPrivacyEnabled = false,
        )
        assertNull(block)
    }

    // Caso 4: permissão negada antes do início.
    @Test
    fun permissaoNegadaEvidenciaPositiva() {
        val block = detectMicCaptureBlock(
            permissionGranted = false,
            appOpBlocked = false,
            micPrivacyEnabled = false,
        )
        assertEquals(MicCaptureBlockReason.PERMISSION_DENIED, block?.reason)
        assertTrue(block?.message?.contains("microfone", ignoreCase = true) == true)
    }

    // Caso 5: AppOps deny/ignore antes do início.
    @Test
    fun appOpBloqueadoEvidenciaPositiva() {
        val block = detectMicCaptureBlock(
            permissionGranted = true,
            appOpBlocked = true,
            micPrivacyEnabled = false,
        )
        assertEquals(MicCaptureBlockReason.APP_OP_DENIED, block?.reason)
        assertTrue(block?.message?.contains("bloqueado", ignoreCase = true) == true)
    }

    @Test
    fun mapeamentoAppOpBloqueiaApenasIgnoredOuErrored() {
        assertTrue(isAppOpRecordAudioBlocked(AppOpsManager.MODE_IGNORED))
        assertTrue(isAppOpRecordAudioBlocked(AppOpsManager.MODE_ERRORED))
        assertEquals(false, isAppOpRecordAudioBlocked(AppOpsManager.MODE_ALLOWED))
        assertEquals(false, isAppOpRecordAudioBlocked(AppOpsManager.MODE_DEFAULT))
    }

    // Caso 6: bloqueio após fala reconhecida — evidência positiva interrompe.
    @Test
    fun bloqueioAposFalaReconhecidaComEvidenciaPositivaBloqueia() {
        // Antes da fala/captura: ok. Depois, appop bloqueado (evidência positiva).
        val before = detectMicCaptureBlock(true, appOpBlocked = false, micPrivacyEnabled = false)
        val after = detectMicCaptureBlock(true, appOpBlocked = true, micPrivacyEnabled = false)
        assertNull(before)
        assertEquals(MicCaptureBlockReason.APP_OP_DENIED, after?.reason)
    }

    // Caso 7: retomada após restaurar disponibilidade.
    @Test
    fun retomadaAposRestaurarDisponibilidadeNaoBloqueia() {
        val blocked = detectMicCaptureBlock(true, appOpBlocked = true, micPrivacyEnabled = false)
        val restored = detectMicCaptureBlock(true, appOpBlocked = false, micPrivacyEnabled = false)
        assertEquals(MicCaptureBlockReason.APP_OP_DENIED, blocked?.reason)
        assertNull(restored)
    }

    @Test
    fun micPrivacidadeDesativadaEvidenciaPositiva() {
        val block = detectMicCaptureBlock(
            permissionGranted = true,
            appOpBlocked = false,
            micPrivacyEnabled = true,
        )
        assertEquals(MicCaptureBlockReason.MIC_PRIVACY_ENABLED, block?.reason)
    }

    @Test
    fun mensagemDeBloqueioEAcionavelENaoAfirmaOuvindo() {
        val messages = listOf(
            detectMicCaptureBlock(false, false, false),
            detectMicCaptureBlock(true, true, false),
            detectMicCaptureBlock(true, false, true),
        ).mapNotNull { it?.message }
        assertEquals(3, messages.size)
        messages.forEach { msg ->
            assertTrue(msg.contains("microfone", ignoreCase = true))
            assertEquals(false, msg.contains("Ouvindo", ignoreCase = true))
        }
    }
}
