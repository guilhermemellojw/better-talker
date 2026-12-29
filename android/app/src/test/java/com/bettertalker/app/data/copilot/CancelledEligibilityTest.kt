package com.bettertalker.app.data.copilot

import com.google.common.truth.Truth.assertThat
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
            assertThat(cancelledPartialRejected(gate)).isTrue()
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
            assertThat(provenance.rejected).isTrue()
            assertThat(provenance.authorizesMessage("note-1", "parcial cancelado qualquer")).isFalse()
            assertThat(
                provenance.authorizesCard("note-1", null, "parcial cancelado qualquer"),
            ).isFalse()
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

        assertThat(provenance.rejected).isTrue()
        // authorizesMessage falha fechado quando rejected == true
        assertThat(provenance.authorizesMessage("note-1", content)).isFalse()
        // authorizesCard falha fechado quando rejected == true
        assertThat(provenance.authorizesCard("note-1", null, content)).isFalse()
        // Nenhum caminho de continuação/reescrita/troca de alvo alcança
        assertThat(provenance.withTargetKey("target-1", authorized = true)).isNull()
        assertThat(provenance.continueFrom(content, "$content mais", boundAt = 2L)).isNull()
        assertThat(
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
        ).isNull()
        // Persistência/recarga mantém a rejeição
        val payload = provenance.toPayload()
        val reloaded = DeliveryProvenance.fromPayload(payload)
        assertThat(reloaded?.rejected).isTrue()
        assertThat(reloaded?.authorizesMessage("note-1", content)).isFalse()
        assertThat(provenance.stillValidAfterProvider(provenance, payload)).isNull()
    }

    @Test
    fun cancelledTurnUiStateMarksCancelled() {
        val state = TurnUiState(
            turnId = "turn-1",
            phase = TurnPhase.STREAMING,
            partialText = "texto parcial",
        ).cancelled()

        assertThat(state.phase).isEqualTo(TurnPhase.CANCELLED)
        assertThat(state.isTerminal).isTrue()
        assertThat(state.isLive).isFalse()
    }

    @Test
    fun cancelledPayloadCarriesCancelledFlag() {
        val state = TurnUiState(
            turnId = "turn-1",
            phase = TurnPhase.CANCELLED,
            partialText = "texto parcial",
        )
        val payload = state.cancelledPayload()

        assertThat(payload["cancelled"]).isEqualTo("1")
        assertThat(payload["partial"]).isEqualTo("1")
        assertThat(payload["text"]).isEqualTo("texto parcial")
    }
}
