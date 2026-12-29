package com.bettertalker.app.data.copilot

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * BL-096 — provas negativas do contrato de elegibilidade de card/cópia.
 *
 * Cobre os dois lados: proveniência elegível autoriza card e cópia com o texto
 * canônico; parcial cancelado/rejeitado nunca autoriza; hash divergente
 * (conteúdo adulterado) nunca autoriza.
 */
class CardEligibilityTest {

    private val messageId = "msg-1"
    private val turnId = "turn-1"
    private val noteId = "note-1"
    private val scopeId = "scope-1"
    private val targetKey = "card-1"
    private val canonicalText = "Conteúdo canônico do card."
    private val boundAt = 1_700_000_000_000L

    private fun eligible(
        content: String = canonicalText,
        scopeId: String? = this.scopeId,
        targetKey: String? = this.targetKey,
    ): DeliveryProvenance = DeliveryProvenance.newForMessage(
        messageId = messageId,
        turnId = turnId,
        noteId = noteId,
        scopeId = scopeId,
        targetKey = targetKey,
        corpus = listOf("corpus-1"),
        questionRefs = listOf("ref-1"),
        content = content,
        boundAt = boundAt,
    )

    @Test
    fun elegivelAutorizaCardECopiaComTextoCanonico() {
        val provenance = eligible()

        assertFalse(provenance.rejected)
        assertTrue(provenance.binds(canonicalText))
        assertTrue(provenance.authorizesCard(noteId, targetKey, canonicalText, scopeId))
        assertTrue(provenance.authorizesMessage(noteId, canonicalText, scopeId))
    }

    @Test
    fun elegivelNaoAutorizaOutroTextoNotaAlvoOuEscopo() {
        val provenance = eligible()

        assertFalse(provenance.authorizesCard(noteId, targetKey, "outro texto", scopeId))
        assertFalse(provenance.authorizesCard("outra-nota", targetKey, canonicalText, scopeId))
        assertFalse(provenance.authorizesCard(noteId, "outro-card", canonicalText, scopeId))
        assertFalse(provenance.authorizesCard(noteId, targetKey, canonicalText, "outro-escopo"))
        assertFalse(provenance.authorizesCard(noteId, targetKey, canonicalText, null))
        assertFalse(provenance.authorizesMessage(noteId, "outro texto", scopeId))
        assertFalse(provenance.authorizesMessage("outra-nota", canonicalText, scopeId))
        assertFalse(provenance.authorizesMessage(noteId, canonicalText, "outro-escopo"))
        assertFalse(provenance.authorizesMessage(noteId, canonicalText, null))

        val semEscopo = eligible(scopeId = null)
        assertFalse(semEscopo.authorizesCard(noteId, targetKey, canonicalText, scopeId))
        assertFalse(semEscopo.authorizesMessage(noteId, canonicalText, scopeId))
        assertTrue(semEscopo.authorizesCard(noteId, targetKey, canonicalText, null))
        assertTrue(semEscopo.authorizesMessage(noteId, canonicalText, null))
    }

    @Test
    fun provenienciaSemAlvoNaoAutorizaCardComAlvoNulo() {
        val semAlvo = eligible(targetKey = null)

        assertTrue(semAlvo.binds(canonicalText))
        assertFalse(semAlvo.authorizesCard(noteId, null, canonicalText, scopeId))
        assertTrue(semAlvo.authorizesMessage(noteId, canonicalText, scopeId))
    }

    @Test
    fun canceladoNuncaAutorizaIndependenteDoGate() {
        for (gateAllowed in listOf(true, false, null)) {
            assertTrue(cancelledPartialRejected(gateAllowed))

            val provenance = cancelledPartialProvenance(
                messageId = messageId,
                turnId = turnId,
                noteId = noteId,
                scopeId = scopeId,
                corpus = listOf("corpus-1"),
                questionRefs = listOf("ref-1"),
                content = canonicalText,
                boundAt = boundAt,
                gateAllowed = gateAllowed,
            )

            assertTrue(provenance.rejected)
            assertFalse(provenance.authorizesCard(noteId, null, canonicalText, scopeId))
            assertFalse(provenance.authorizesMessage(noteId, canonicalText, scopeId))
            val comAlvo = provenance.copy(targetKey = targetKey)
            assertTrue(comAlvo.rejected)
            assertFalse(comAlvo.authorizesCard(noteId, targetKey, canonicalText, scopeId))
            assertNull(provenance.withTargetKey(targetKey, authorized = true))
            assertNull(provenance.continueFrom(canonicalText, "$canonicalText revisado", boundAt + 1))
            assertNull(
                DeliveryProvenance.rewriteFrom(
                    source = provenance,
                    sourceText = canonicalText,
                    revisedText = "revisado",
                    messageId = "msg-2",
                    turnId = turnId,
                    noteId = noteId,
                    scopeId = scopeId,
                    targetKey = targetKey,
                    boundAt = boundAt + 1,
                    explicitTargetChange = true,
                ),
            )

            val restaurado = DeliveryProvenance.fromPayload(provenance.toPayload())
            assertNotNull(restaurado)
            assertTrue(restaurado!!.rejected)
            assertFalse(restaurado.authorizesCard(noteId, null, canonicalText, scopeId))
            assertFalse(restaurado.authorizesMessage(noteId, canonicalText, scopeId))
            val restauradoComAlvo = restaurado.copy(targetKey = targetKey)
            assertTrue(restauradoComAlvo.rejected)
            assertFalse(restauradoComAlvo.authorizesCard(noteId, targetKey, canonicalText, scopeId))
        }
    }

    @Test
    fun rejeitadoNuncaAutorizaCardNemCopia() {
        val rejected = DeliveryProvenance.newForMessage(
            messageId = messageId,
            turnId = turnId,
            noteId = noteId,
            scopeId = scopeId,
            targetKey = targetKey,
            corpus = listOf("corpus-1"),
            questionRefs = listOf("ref-1"),
            content = canonicalText,
            boundAt = boundAt,
            rejected = true,
        )

        assertTrue(rejected.rejected)
        assertFalse(rejected.authorizesCard(noteId, targetKey, canonicalText, scopeId))
        assertFalse(rejected.authorizesMessage(noteId, canonicalText, scopeId))
        assertNull(rejected.withTargetKey("card-2", authorized = true))
        assertNull(rejected.continueFrom(canonicalText, "$canonicalText revisado", boundAt + 1))
        assertNull(
            DeliveryProvenance.rewriteFrom(
                source = rejected,
                sourceText = canonicalText,
                revisedText = "revisado",
                messageId = "msg-2",
                turnId = turnId,
                noteId = noteId,
                scopeId = scopeId,
                targetKey = targetKey,
                boundAt = boundAt + 1,
                explicitTargetChange = true,
            ),
        )
    }

    @Test
    fun hashDivergenteNuncaAutorizaCardNemCopia() {
        val provenance = eligible()
        val tamperedText = "$canonicalText adulterado"

        assertFalse(provenance.binds(tamperedText))
        assertFalse(provenance.authorizesCard(noteId, targetKey, tamperedText, scopeId))
        assertFalse(provenance.authorizesMessage(noteId, tamperedText, scopeId))

        val divergingHash = provenance.copy(contentSha256 = "0".repeat(64))
        assertFalse(divergingHash.binds(canonicalText))
        assertFalse(divergingHash.authorizesCard(noteId, targetKey, canonicalText, scopeId))
        assertFalse(divergingHash.authorizesMessage(noteId, canonicalText, scopeId))
        assertNull(divergingHash.continueFrom(canonicalText, "novo", boundAt + 1))
        assertNull(
            DeliveryProvenance.rewriteFrom(
                source = divergingHash,
                sourceText = canonicalText,
                revisedText = "revisado",
                messageId = "msg-2",
                turnId = turnId,
                noteId = noteId,
                scopeId = scopeId,
                targetKey = targetKey,
                boundAt = boundAt + 1,
            ),
        )
    }

    @Test
    fun payloadAdulteradoFalhaFechadoAntesDeAutorizar() {
        val provenance = eligible()
        val payload = provenance.toPayload()

        val restored = DeliveryProvenance.fromPayload(payload)
        assertNotNull(restored)
        assertEquals(provenance, restored)
        assertTrue(restored!!.authorizesCard(noteId, targetKey, canonicalText, scopeId))
        assertTrue(restored.authorizesMessage(noteId, canonicalText, scopeId))

        val tamperedJson = payload.mapValues { (key, value) ->
            if (key == DeliveryProvenance.KEY) {
                value.replace("\"card-1\"", "\"card-2\"")
            } else {
                value
            }
        }
        assertNull(DeliveryProvenance.fromPayload(tamperedJson))

        val tamperedEnvelope = payload + (DeliveryProvenance.KEY_SHA256 to "0".repeat(64))
        assertNull(DeliveryProvenance.fromPayload(tamperedEnvelope))

        val missingEnvelope = payload - DeliveryProvenance.KEY_SHA256
        assertNull(DeliveryProvenance.fromPayload(missingEnvelope))
    }

    @Test
    fun revalidacaoPosProviderFalhaFechadoParaTextoAdulterado() {
        val expected = eligible()
        val payload = expected.toPayload() + "text".to<String, String>(canonicalText)

        assertEquals(expected, expected.stillValidAfterProvider(expected, payload, canonicalText))
        assertEquals(expected, expected.stillValidAfterProvider(expected, payload))

        val tamperedPayload = expected.toPayload() + "text".to<String, String>("$canonicalText adulterado")
        assertNull(expected.stillValidAfterProvider(expected, tamperedPayload, canonicalText))
        assertNull(expected.stillValidAfterProvider(expected, tamperedPayload))
    }
}
