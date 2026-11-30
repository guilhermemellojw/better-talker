package com.bettertalker.app.data.copilot

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** DEBUG-FIRST/P21.1 — texto persistido do referente imediato e negativos. */
class P21_1ImmediateReferentTest {

    private val original = "João 17:17 — Santifica-os por meio da verdade; a tua palavra é a verdade."
    private val revision = "João 17:17 — A verdade santifica e transforma."

    private fun source() = DeliveryProvenance.newForMessage(
        messageId = "msg-source", turnId = "turn-1", noteId = "note-1",
        scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(original),
        questionRefs = emptyList(), content = original, boundAt = 1L,
    )

    @Test
    fun persistedRevisionPayloadIsTheImmediateReferentText() {
        val first = DeliveryProvenance.rewriteFrom(
            source = source(), sourceText = original, revisedText = revision,
            messageId = "msg-r1", turnId = "turn-2", noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", boundAt = 2L,
        )!!
        val payload = mapOf("text" to "Resposta: <texto-do-card>$revision</texto-do-card>")
        assertEquals(revision, payload.contentForProvenance())
        assertTrue(first.binds(payload.contentForProvenance()))
        assertFalse(first.binds(original))
        val second = DeliveryProvenance.rewriteFrom(
            source = first, sourceText = revision,
            revisedText = "João 17:17 — A verdade transforma e santifica.",
            messageId = "msg-r2", turnId = "turn-3", noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", boundAt = 3L,
        )!!
        assertEquals("msg-r1", second.sourceMessageId)
        assertNotEquals("msg-source", second.sourceMessageId)
        assertEquals("msg-source", second.originalSourceMessageId)
    }

    @Test
    fun tamperedRevisionPayloadIsRejected() {
        val first = DeliveryProvenance.rewriteFrom(
            source = source(), sourceText = original, revisedText = revision,
            messageId = "msg-r1", turnId = "turn-2", noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", boundAt = 2L,
        )!!
        val tampered = mapOf(
            "text" to "Resposta: <texto-do-card>$revision ADULTERADO</texto-do-card>",
        )
        assertFalse(first.usableForFinalUse(tampered))
    }

    @Test
    fun rejectedReferentNeverBecomesSource() {
        val rejected = source().copy(rejected = true)
        org.junit.Assert.assertNull(
            DeliveryProvenance.rewriteFrom(
                source = rejected, sourceText = original, revisedText = revision,
                messageId = "msg-r", turnId = null, noteId = "note-1",
                scopeId = "sec-1", targetKey = "SECTION:sec-1", boundAt = 2L,
            ),
        )
    }
}
