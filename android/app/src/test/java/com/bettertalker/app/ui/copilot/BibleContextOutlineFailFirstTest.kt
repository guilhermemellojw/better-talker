package com.bettertalker.app.ui.copilot

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * DEBUG FIRST (D-010) — reprodução P20-D1 na baseline beta.3.
 *
 * No chat vinculado à nota, `answerAsk` avalia `needOutline()` ANTES de
 * identificar a leitura bíblica direta. Assim, "Leia João 17:17" numa nota
 * sem esboço é respondida com "vincule um esboço" mesmo com TNM indexada.
 */
class BibleContextOutlineFailFirstTest {
    @Test
    fun debugFirst_guardDeEsbocoNaoPodeAntecederLeituraDireta() {
        val candidates = listOf(
            File("app/src/main/java/com/bettertalker/app/ui/copilot/CopilotViewModel.kt"),
            File("src/main/java/com/bettertalker/app/ui/copilot/CopilotViewModel.kt"),
            File(System.getProperty("user.dir"), "app/src/main/java/com/bettertalker/app/ui/copilot/CopilotViewModel.kt"),
        )
        val file = candidates.firstOrNull { it.isFile }
            ?: error("CopilotViewModel.kt não encontrado em: $candidates")
        val source = file.readText()
        val start = source.indexOf("private suspend fun answerAsk(")
        val end = source.indexOf("private suspend fun ", start + 1)
        assertTrue("answerAsk não encontrado", start >= 0)
        val body = if (end > start) source.substring(start, end) else source.substring(start)
        val guard = body.indexOf("needOutline()")
        val read = body.indexOf("askRequiresOutline(topic)")
        assertTrue("gate de leitura direta não encontrado", read >= 0)
        assertTrue(
            "P20-D1: guard de esboço (offset $guard) deve vir DEPOIS do " +
                "gate de leitura direta (offset $read)",
            guard > read,
        )
    }
}
