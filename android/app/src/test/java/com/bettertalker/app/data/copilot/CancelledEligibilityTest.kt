package com.bettertalker.app.data.copilot

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * BL-093 — Prova negativa: parcial cancelado nunca é elegível.
 *
 * Critério de aceite: toda parcial cancelada nasce `rejected=true` e nenhum
 * caminho de inserção a alcança. Esta prova FALHA sem a correção: exercita
 * `cancelledPartialRejected` e `cancelledPartialProvenance`, a fábrica pura
 * chamada por `persistCancelledTurn` (CopilotViewModel), cujo resultado antigo
 * (`gateAllowed == false`) deixava o parcial cancelado elegível quando o gate
 * permitia ou não decidia.
 */
class CancelledEligibilityTest {

    @Test
    fun cancelledPartialIsRejectedRegardlessOfGateDecision() {
        // Prova negativa contra a expressão antiga
        // `partialDecision?.allowed == false`: com gate permitindo (true) ou
        // ausente (null), um parcial cancelado nasceria elegível sem a correção.
        listOf(true, false, null).forEach { gate ->
            assertTrue(cancelledPartialRejected(gate))
            val provenance = cancelledPartialProvenance(
                messageId = "msg-$gate",
                turnId = "turn-1",
                noteId = "note-1",
                scopeId = null,
                corpus = emptyList(),
                questionRefs = emptyList(),
                content = "parcial cancelado qualquer",
                boundAt = 1L,
                gateAllowed = gate,
            )
            assertTrue(provenance.rejected)
            assertFalse(provenance.authorizesMessage("note-1", "parcial cancelado qualquer"))
            assertFalse(
                provenance.authorizesCard("note-1", null, "parcial cancelado qualquer"),
            )
        }
    }

    @Test
    fun cancelledPartialIsRejectedInProvenance() {
        val content = "parcial cancelado qualquer"
        val provenance = cancelledPartialProvenance(
            messageId = "msg-1",
            turnId = "turn-1",
            noteId = "note-1",
            scopeId = null,
            corpus = emptyList(),
            questionRefs = emptyList(),
            content = content,
            boundAt = 1L,
            gateAllowed = true, // gate permitindo não reabilita o cancelado
        )

        assertTrue(provenance.rejected)
        // authorizesMessage falha fechado quando rejected == true
        assertFalse(provenance.authorizesMessage("note-1", content))
        // authorizesCard falha fechado quando rejected == true
        assertFalse(provenance.authorizesCard("note-1", null, content))
        // Nenhum caminho de continuação/reescrita/troca de alvo alcança
        assertNull(provenance.withTargetKey("target-1", authorized = true))
        assertNull(provenance.continueFrom(content, "$content mais", boundAt = 2L))
        assertNull(
            DeliveryProvenance.rewriteFrom(
                source = provenance,
                sourceText = content,
                revisedText = "texto revisado",
                messageId = "msg-2",
                turnId = "turn-1",
                noteId = "note-1",
                scopeId = null,
                targetKey = null,
                boundAt = 2L,
            ),
        )
        // Persistência/recarga mantém a rejeição
        val payload = provenance.toPayload()
        val reloaded = DeliveryProvenance.fromPayload(payload)
        assertTrue(reloaded?.rejected == true)
        assertEquals(false, reloaded?.authorizesMessage("note-1", content))
        assertNull(provenance.stillValidAfterProvider(provenance, payload))
    }

    @Test
    fun cancelledTurnUiStateMarksCancelled() {
        val state = TurnUiState(
            turnId = "turn-1",
            phase = TurnPhase.STREAMING,
            partialText = "texto parcial",
        ).cancelled()

        assertEquals(TurnPhase.CANCELLED, state.phase)
        assertTrue(state.isTerminal)
        assertFalse(state.isLive)
    }

    @Test
    fun cancelledPayloadCarriesCancelledFlag() {
        val state = TurnUiState(
            turnId = "turn-1",
            phase = TurnPhase.CANCELLED,
            partialText = "texto parcial",
        )
        val payload = state.cancelledPayload()

        assertEquals("1", payload["cancelled"])
        assertEquals("1", payload["partial"])
        assertEquals("texto parcial", payload["text"])
    }
}
