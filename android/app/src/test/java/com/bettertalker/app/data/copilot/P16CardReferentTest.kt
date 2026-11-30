package com.bettertalker.app.data.copilot

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** BETA-TRUST/P16 — fail-first de F1 (canonicalidade do card) e F2 (referente AI-09). */
class P16CardReferentTest {

    private val jo17 = "João 17:17 — Santifica-os por meio da verdade; a tua palavra é a verdade."
    private val revised = "João 17:17 — A verdade santifica e transforma."

    private fun source() = DeliveryProvenance.newForMessage(
        messageId = "msg-source", turnId = "turn-1", noteId = "note-1",
        scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(jo17),
        questionRefs = emptyList(), content = jo17, boundAt = 1L,
    )

    @Test
    fun f1CardPayloadIsCanonicalizedForProvenance() {
        val raw = "Resposta: <texto-do-card>$jo17</texto-do-card>"
        assertEquals(jo17, mapOf("text" to raw).contentForProvenance())
        val bound = DeliveryProvenance.newForMessage(
            messageId = "msg-card", turnId = null, noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(jo17),
            questionRefs = emptyList(), content = jo17, boundAt = 2L,
        )
        assertTrue("cópia do card deve ser elegível", bound.usableForFinalUse(mapOf("text" to raw)))
    }

    @Test
    fun f1AdulteratedCardStillBlocked() {
        val bound = DeliveryProvenance.newForMessage(
            messageId = "msg-card", turnId = null, noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(jo17),
            questionRefs = emptyList(), content = jo17, boundAt = 2L,
        )
        val tampered = "Resposta: <texto-do-card>$jo17 ADULTERADO</texto-do-card>"
        assertFalse(bound.usableForFinalUse(mapOf("text" to tampered)))
    }

    @Test
    fun f1CancelledCardStillBlocked() {
        val bound = DeliveryProvenance.newForMessage(
            messageId = "msg-card", turnId = null, noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(jo17),
            questionRefs = emptyList(), content = jo17, boundAt = 2L,
        )
        val cancelled = mapOf(
            "text" to "<texto-do-card>$jo17</texto-do-card>",
            "cancelled" to "1", "partial" to "1",
        )
        assertFalse(bound.usableForFinalUse(cancelled))
    }

    @Test
    fun f2SecondRevisionPointsToImmediateReferentAndKeepsOriginalAuthority() {
        val first = DeliveryProvenance.rewriteFrom(
            source = source(), sourceText = jo17, revisedText = revised,
            messageId = "msg-r1", turnId = "turn-2", noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", boundAt = 3L,
        )!!
        assertEquals("msg-source", first.sourceMessageId)
        val second = DeliveryProvenance.rewriteFrom(
            source = first, sourceText = revised,
            revisedText = "João 17:17 — A verdade transforma e santifica.",
            messageId = "msg-r2", turnId = "turn-3", noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", boundAt = 4L,
        )!!
        assertEquals("referente imediato", first.messageId, second.sourceMessageId)
        assertEquals("autoridade original", "msg-source", second.originalSourceMessageId)
        assertNotEquals(first.messageId, second.messageId)
        assertTrue(second.binds("João 17:17 — A verdade transforma e santifica."))
    }
}
