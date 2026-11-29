package com.bettertalker.app.beta.physical

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.copilot.CardCapturedFrom
import com.bettertalker.app.data.copilot.CardOrigin
import com.bettertalker.app.data.copilot.CardPayload
import com.bettertalker.app.data.copilot.CardStatus
import com.bettertalker.app.data.copilot.CardSuggestedAction
import com.bettertalker.app.data.copilot.cardTargetForSection
import com.bettertalker.app.data.db.ChatEntity
import com.bettertalker.app.data.util.ChatCodec
import com.bettertalker.app.ui.copilot.CopilotViewModel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * BETA-PHYSICAL/P9.2 — P8-6 no nível ViewModel/Room: aplicação de card no
 * alvo correto e bloqueio de REPLACE quando o alvo mudou depois da geração.
 *
 * A exibição do card, o diálogo de consentimento e o cancelamento do
 * consentimento são exercitados pelo roteiro físico P8-6 (Compose real).
 * Aqui a prova é a decisão de escrita, com Room real em arquivo.
 */
@RunWith(AndroidJUnit4::class)
class PhysicalCardApplyTest {

    private lateinit var fixture: PhysicalRoomFixture
    private val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    private val noteId = PhysicalRoomFixture.NOTE_ID
    private val sectionId = "p8-card-target"
    private val otherSectionId = "p8-card-other"
    private val cardId = "p8-card-msg"
    private val originalHtml = "<p>corpo original do alvo</p>"
    private val otherHtml = "<p>outra seção permanece intacta</p>"
    private val cardText = PhysicalRoomFixture.JO17

    @Before
    fun setUp() = runBlocking {
        fixture = PhysicalRoomFixture()
        fixture.open()
        fixture.seedNote()
        // P14 — ordens distintas: (noteId, order) é índice único no Room.
        fixture.seedSection(sectionId, contentHtml = originalHtml, order = 1)
        fixture.seedSection(otherSectionId, contentHtml = otherHtml, order = 2)
        assertNotNull("alvo existe", fixture.db.speechSectionDao().get(sectionId))
        assertNotNull("outra seção existe", fixture.db.speechSectionDao().get(otherSectionId))
    }

    @After
    fun tearDown() {
        fixture.close()
    }

    private fun newStore(): ViewModelStore = ViewModelStore()

    private fun createVm(store: ViewModelStore): CopilotViewModel {
        val factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T =
                CopilotViewModel(ctx, fixture.db, noteId) as T
        }
        return ViewModelProvider(store, factory)[CopilotViewModel::class.java]
    }

    private suspend fun awaitCondition(
        timeoutMs: Long = 10_000,
        condition: suspend () -> Boolean,
    ) {
        withTimeout(timeoutMs) {
            while (!condition()) delay(10)
        }
    }

    /** P21 — a coleta de `messages` dispara a hidratação de proveniência. */
    private suspend fun awaitHydrated(vm: CopilotViewModel, id: String) {
        withTimeout(10_000) {
            vm.messages.first { list -> list.any { it.id == id } }
        }
    }

    private suspend fun payloadOf(id: String): CardPayload? =
        fixture.message(id)?.let { CardPayload.fromMap(ChatCodec.unescMap(it.payload)) }

    private suspend fun seedCard(suggestedAction: CardSuggestedAction): ChatEntity {
        val target = cardTargetForSection(
            sectionId = sectionId,
            label = "Ponto A",
            contentHtml = originalHtml,
            capturedFrom = CardCapturedFrom.ACTIVE_BLOCK,
            capturedAt = 1L,
        )
        val provenance = fixture.validProvenance(
            cardId,
            text = cardText,
            scopeId = sectionId,
            targetKey = "SECTION:$sectionId",
        )
        val card = CardPayload(
            targetKind = target.kind,
            targetId = target.id,
            targetLabel = target.displayLabel,
            baseHash = target.baseHash,
            capturedFrom = target.capturedFrom,
            capturedAt = target.capturedAt,
            turnId = "turn-card",
            origin = CardOrigin.CHAT,
            summary = cardText,
            gateMessageId = cardId,
            status = CardStatus.AVAILABLE,
            suggestedAction = suggestedAction,
        )
        return fixture.seedCardMessage(
            cardId,
            cardText,
            provenance,
            card,
            noteId = noteId,
            sectionId = sectionId,
            createdAt = 1L,
        )
    }

    @Test
    fun cardValidoInsereNoAlvoCorretoSemTocarOutraSecao() = runBlocking {
        seedCard(CardSuggestedAction.APPEND)
        val store = newStore()
        val vm = createVm(store)
        try {
            awaitHydrated(vm, cardId)
            vm.appendCard(cardId)
            awaitCondition {
                fixture.db.speechSectionDao().get(sectionId)!!
                    .contentHtml.contains("Santifica-os")
            }

            val target = fixture.db.speechSectionDao().get(sectionId)!!
            val other = fixture.db.speechSectionDao().get(otherSectionId)!!
            assertTrue("texto do card entrou no alvo", target.contentHtml.contains("Santifica-os"))
            assertEquals("outra seção não pode ser alterada", otherHtml, other.contentHtml)
            assertEquals(CardStatus.APPLIED, payloadOf(cardId)?.status)
            assertNotNull("proveniência do card permanece persistida", fixture.provenanceOf(fixture.message(cardId)))
        } finally {
            store.clear()
        }
    }

    @Test
    fun alvoAlteradoBloqueiaReplaceEMarcaCardStale() = runBlocking {
        seedCard(CardSuggestedAction.REPLACE)
        val store = newStore()
        val vm = createVm(store)
        try {
            // P21 — a condição observável é a hidratação do fluxo de mensagens;
            // sem ela, a elegibilidade não pode ser avaliada.
            awaitHydrated(vm, cardId)
            awaitCondition { vm.eligibleCardCopyText(cardId, cardText).isNotEmpty() }
            val edited = "<p>corpo editado concorrentemente</p>"
            val current = fixture.db.speechSectionDao().get(sectionId)!!
            fixture.db.speechSectionDao().upsert(current.copy(contentHtml = edited, updatedAt = 2L))

            vm.replaceCard(cardId)
            awaitCondition { payloadOf(cardId)?.status == CardStatus.STALE }

            val target = fixture.db.speechSectionDao().get(sectionId)!!
            assertEquals("REPLACE obsoleto não pode sobrescrever o alvo", edited, target.contentHtml)
            assertEquals(CardStatus.STALE, payloadOf(cardId)?.status)
            assertTrue(
                "card obsoleto continua legível para cópia/APPEND manual",
                vm.eligibleCardCopyText(cardId, cardText).isNotEmpty(),
            )
        } finally {
            store.clear()
        }
    }
}
