package com.bettertalker.app.data.copilot

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** BETA-DEBUG-FIRST/P21 — contrato de referente AI-09 e negativos de elegibilidade. */
class P21DebugFirstTest {

    private val jo17 = "João 17:17 — Santifica-os por meio da verdade; a tua palavra é a verdade."
    private val r1 = "João 17:17 — A verdade santifica e transforma."
    private val r2 = "João 17:17 — A verdade transforma e santifica."

    private fun source() = DeliveryProvenance.newForMessage(
        messageId = "msg-source", turnId = "turn-1", noteId = "note-1",
        scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(jo17),
        questionRefs = emptyList(), content = jo17, boundAt = 1L,
    )

    private fun rewrite(
        from: DeliveryProvenance, sourceText: String, revised: String, id: String,
    ) = DeliveryProvenance.rewriteFrom(
        source = from, sourceText = sourceText, revisedText = revised,
        messageId = id, turnId = null, noteId = "note-1",
        scopeId = "sec-1", targetKey = "SECTION:sec-1", boundAt = 2L,
    )!!

    @Test
    fun f2ImmediateReferentIsStoredAndOriginalAuthoritySurvives() {
        val first = rewrite(source(), jo17, r1, "msg-r1")
        val second = rewrite(first, r1, r2, "msg-r2")
        assertTrue(first.matchesRewritten("msg-r1", r1, "SECTION:sec-1", "sec-1", source()))
        assertTrue(second.matchesRewritten("msg-r2", r2, "SECTION:sec-1", "sec-1", first))
        assertEquals("msg-source", second.originalSourceMessageId)
        assertNotEquals("msg-source", second.sourceMessageId)
        assertEquals("msg-r1", second.sourceMessageId)
    }

    @Test
    fun f2OldContractComparisonWouldRejectTheSecondRevision() {
        val first = rewrite(source(), jo17, r1, "msg-r1")
        val second = rewrite(first, r1, r2, "msg-r2")
        val legacyExpectation = first.sourceMessageId ?: first.messageId
        assertFalse("a comparação antiga não pode ser usada", second.sourceMessageId == legacyExpectation)
    }

    @Test
    fun f2RewrittenBindingsAreStrict() {
        val first = rewrite(source(), jo17, r1, "msg-r1")
        assertFalse(first.matchesRewritten("msg-r1", r1 + " adulterado", "SECTION:sec-1", "sec-1", source()))
        assertFalse(first.matchesRewritten("msg-r1", r1, "SECTION:outra", "sec-1", source()))
        assertFalse(first.matchesRewritten("msg-r1", r1, "SECTION:sec-1", "outra", source()))
    }

    @Test
    fun f1CardCopyStaysEligibleWhileCancelledStaysBlocked() {
        val raw = "Resposta: <texto-do-card>$jo17</texto-do-card>"
        val card = DeliveryProvenance.newForMessage(
            messageId = "msg-card", turnId = null, noteId = "note-1",
            scopeId = "sec-1", targetKey = "SECTION:sec-1", corpus = listOf(jo17),
            questionRefs = emptyList(), content = jo17, boundAt = 2L,
        )
        assertTrue(card.usableForFinalUse(mapOf("text" to raw)))
        assertFalse(card.usableForFinalUse(mapOf("text" to raw, "cancelled" to "1")))
        assertFalse(card.usableForFinalUse(mapOf("text" to "<texto-do-card>$jo17 ADULTERADO</texto-do-card>")))
    }
}
