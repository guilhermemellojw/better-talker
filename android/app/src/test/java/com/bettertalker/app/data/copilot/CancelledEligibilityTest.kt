package com.bettertalker.app.data.copilot

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** BETA-TRUST/P10.2 — GAP-P86-1: parcial cancelada nunca é conteúdo final. */
class CancelledEligibilityTest {

    private val jo17 = "João 17:17 — Santifica-os por meio da verdade; a tua palavra é a verdade."

    private fun source(rejected: Boolean = false) = DeliveryProvenance.newForMessage(
        messageId = "msg-1", turnId = "turn-1", noteId = "note-1",
        scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(jo17),
        questionRefs = emptyList(), content = jo17, boundAt = 1L, rejected = rejected,
    )

    private fun payload(cancelled: Boolean = false, text: String = jo17) = buildMap {
        put("text", text)
        put("origin", "COPILOT")
        if (cancelled) {
            put("cancelled", "1")
            put("partial", "1")
        }
    }

    @Test
    fun groundedCancelledPartialIsNotUsable() {
        val p = payload(cancelled = true)
        assertTrue(p.isCancelledTurn())
        assertFalse("fundamentada, mas cancelada: não pode ser copiada/inserida",
            source(rejected = false).usableForFinalUse(p))
    }

    @Test
    fun rejectedCancelledPartialIsNotUsable() {
        assertFalse(source(rejected = true).usableForFinalUse(payload(cancelled = true)))
    }

    @Test
    fun legacyCancelledWithoutRejectedIsNotUsable() {
        // Versões anteriores gravaram cancelled=1 com rejected=false.
        val legacy = source(rejected = false).toPayload().toMutableMap().apply {
            put("cancelled", "1")
            put("partial", "1")
            put("text", jo17)
        }
        assertFalse("registro legado cancelado deve falhar fechado",
            DeliveryProvenance.fromPayload(legacy)!!.usableForFinalUse(legacy))
    }

    @Test
    fun partialFlagAloneIsEnoughToBlock() {
        val p = mapOf("text" to jo17, "partial" to "1")
        assertTrue(p.isCancelledTurn())
        assertFalse(source().usableForFinalUse(p))
    }

    @Test
    fun completeValidResponseRemainsUsable() {
        val p = payload()
        assertFalse(p.isCancelledTurn())
        assertTrue(source().usableForFinalUse(p))
    }

    @Test
    fun contentHashMismatchBlocks() {
        assertFalse(source().usableForFinalUse(payload(text = "$jo17 adulterado")))
    }
}
