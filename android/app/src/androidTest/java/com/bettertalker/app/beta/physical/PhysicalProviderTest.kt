package com.bettertalker.app.beta.physical

import android.content.Context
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
import com.bettertalker.app.data.copilot.ChatRunState
import com.bettertalker.app.data.copilot.DeliveryProvenance
import com.bettertalker.app.data.copilot.cardTargetForSection
import com.bettertalker.app.data.copilot.extractCardText
import com.bettertalker.app.data.copilot.readableChatTurn
import com.bettertalker.app.data.db.ChatEntity
import com.bettertalker.app.data.db.SpeechSectionEntity
import com.bettertalker.app.data.llm.LlmProvider
import com.bettertalker.app.data.llm.LlmRequest
import com.bettertalker.app.data.llm.LlmResponse
import com.bettertalker.app.data.llm.LlmResponseMeta
import com.bettertalker.app.data.llm.LocalPhase
import com.bettertalker.app.data.llm.LocalProgress
import com.bettertalker.app.data.llm.ProviderFactory
import com.bettertalker.app.data.llm.ProviderSource
import com.bettertalker.app.data.prefs.SettingsStore
import com.bettertalker.app.data.util.ChatCodec
import com.bettertalker.app.domain.speech.SectionRole
import com.bettertalker.app.domain.speech.SpeechSection
import com.bettertalker.app.ui.copilot.CopilotViewModel
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * BETA-PHYSICAL/P9.1 — testes instrumentados com ProviderSource real (PR #90).
 *
 * Sem rede/LLM real: o único provider é o FakeProviderSource. Esperas são
 * condições observáveis (flows/DB/CompletableDeferred), não sleeps fixos.
 */
@RunWith(AndroidJUnit4::class)
class PhysicalProviderTest {

    private lateinit var fixture: PhysicalRoomFixture
    private lateinit var fake: FakeProviderSource
    private val ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext
    private val noteId = PhysicalRoomFixture.NOTE_ID
    private val sectionId = "p9-provider-section"
    private val sourceId = "p9-provider-source"
    private val sourceText = PhysicalRoomFixture.JO17
    private val sectionHtml = "<p>corpo original</p>"
    private val revisionText = "João 17:17 — A verdade santifica e transforma."

    @Before
    fun setUp() = runBlocking {
        fixture = PhysicalRoomFixture()
        fixture.open()
        fixture.seedNote()
        fixture.seedSection(sectionId, contentHtml = sectionHtml)
        fake = FakeProviderSource()
    }

    @After
    fun tearDown() {
        fixture.close()
    }

    private fun newStore() = ViewModelStore()

    private fun createVm(store: ViewModelStore, source: ProviderSource = fake): CopilotViewModel {
        val factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T =
                CopilotViewModel(ctx, fixture.db, noteId, null, source) as T
        }
        return ViewModelProvider(store, factory)[CopilotViewModel::class.java]
    }

    private fun section(): SpeechSection = SpeechSection(
        id = sectionId, noteId = noteId, order = 1, role = SectionRole.BODY,
        title = "Ponto A", minutes = 5, contentHtml = sectionHtml,
        bibleRefs = emptyList(), publicationRefs = emptyList(),
        methodPrinciple = null, createdAt = 1L, updatedAt = 1L,
    )

    private suspend fun awaitCondition(timeoutMs: Long = 10_000, condition: suspend () -> Boolean) {
        withTimeout(timeoutMs) {
            while (!condition()) delay(10)
        }
    }

    private suspend fun awaitHydrated(vm: CopilotViewModel, id: String) {
        withTimeout(10_000) {
            vm.messages.first { list -> list.any { it.id == id } }
        }
    }

    private suspend fun awaitTerminal(vm: CopilotViewModel) {
        withTimeout(10_000) {
            vm.runState.first { it.isTerminal }
        }
    }

    /** P9.2 — aviso final da continuação concorrente, persistido no fio. */
    private suspend fun awaitContinuationWarning() {
        awaitCondition {
            fixture.db.chatDao().all(noteId).any {
                fixture.textOf(it).contains(
                    "A mensagem mudou durante a geração; continuação não aplicada.",
                )
            }
        }
    }

    private suspend fun awaitRequest(
        count: Int = 1,
        provider: FakeProviderSource = fake,
    ): LlmRequest {
        awaitCondition { provider.calls.get() >= count }
        return provider.requests[count - 1]
    }

    private suspend fun prepareFocusedVm(store: ViewModelStore, source: ProviderSource = fake): CopilotViewModel {
        val vm = createVm(store, source)
        awaitHydrated(vm, sourceId)
        vm.setGuideSections(listOf(section()))
        vm.selectFocusSection(sectionId)
        withTimeout(10_000) { vm.chatScope.first { it == sectionId } }
        return vm
    }

    private suspend fun seedSource(rejected: Boolean = false): DeliveryProvenance {
        val prov = fixture.validProvenance(
            sourceId, text = sourceText, scopeId = sectionId,
            targetKey = "SECTION:$sectionId",
        ).copy(rejected = rejected)
        val target = cardTargetForSection(
            sectionId = sectionId, label = "Ponto A", contentHtml = sectionHtml,
            capturedFrom = CardCapturedFrom.ACTIVE_BLOCK, capturedAt = 1L,
        )
        val card = CardPayload(
            targetKind = target.kind, targetId = target.id,
            targetLabel = target.displayLabel, baseHash = target.baseHash,
            capturedFrom = target.capturedFrom, capturedAt = target.capturedAt,
            turnId = "turn-source", origin = CardOrigin.CHAT, summary = sourceText,
            gateMessageId = sourceId, status = CardStatus.AVAILABLE,
            suggestedAction = CardSuggestedAction.REPLACE,
        )
        fixture.seedCardMessage(
            sourceId, sourceText, prov, card,
            noteId = noteId, sectionId = sectionId, createdAt = 1L,
        )
        return prov
    }

    private suspend fun awaitRevision(source: String): ChatEntity {
        var found: ChatEntity? = null
        withTimeout(10_000) {
            while (found == null) {
                found = fixture.db.chatDao().all(noteId).firstOrNull { e ->
                    e.id != source && fixture.provenanceOf(e)?.sourceMessageId == source
                }
                if (found == null) delay(10)
            }
        }
        return found!!
    }

    private fun response(text: String = "ok"): LlmResponse = LlmResponse(
        text,
        LlmResponseMeta(
            providerId = "fake", model = "fake-model", durationMs = 1L,
            attempts = 1, offline = false, finishReason = "stop",
        ),
    )

    @Test
    fun ai09EndToEndPreservaIdentidadeEscopoCorpusEPersisteCardElegivel() = runBlocking {
        val sourceProv = seedSource()
        fake.response = response("<texto-do-card>$revisionText</texto-do-card>")
        val store = newStore()
        val vm = prepareFocusedVm(store)
        try {
            vm.send("Revise o rascunho acima, mais curto")
            val request = awaitRequest()
            // P14 — AI-09 envia a revisão em customSystemPrompt/customUserPrompt;
            // `message` é intencionalmente vazia. Validar o prompt efetivo.
            val prompts = listOf(
                request.customSystemPrompt.orEmpty(),
                request.customUserPrompt.orEmpty(),
            )
            assertTrue("pedido de revisão no prompt efetivo",
                prompts.any { it.contains("PEDIDO DE REESCRITA", ignoreCase = true) })
            assertTrue("texto-fonte no prompt efetivo",
                prompts.any { it.contains(sourceText.take(40), ignoreCase = true) })
            val revised = awaitRevision(sourceId)
            awaitTerminal(vm)
            assertEquals(1, fake.calls.get())

            val stored = fixture.provenanceOf(revised)
            assertNotNull(stored)
            assertEquals("identidade exata da fonte", sourceId, stored!!.sourceMessageId)
            assertEquals("scope preservado", sectionId, stored.scopeId)
            assertEquals("targetKey preservado", "SECTION:$sectionId", stored.targetKey)
            assertEquals("corpus original preservado", sourceProv.corpus, stored.corpus)
            assertEquals("questionRefs preservados", sourceProv.questionRefs, stored.questionRefs)

            val delivered = extractCardText(fixture.textOf(revised))
            assertNotNull(delivered)
            assertTrue(delivered!!.contains("A verdade santifica"))
            assertEquals(
                "texto revisado elegível para cópia de card",
                delivered,
                vm.eligibleCardCopyText(revised.id, delivered),
            )
            assertNull("nenhuma inserção automática", vm.insertReq.value)
            assertEquals(
                "seção não foi alterada automaticamente",
                sectionHtml,
                fixture.db.speechSectionDao().get(sectionId)!!.contentHtml,
            )
            assertEquals(
                "proveniência relida do banco",
                sourceId,
                vm.deliveryProvenanceFor(revised.id)!!.sourceMessageId,
            )
        } finally {
            store.clear()
        }
    }

    @Test
    fun ai09ReferenteCorretoAposRecriacaoDoViewModel() = runBlocking {
        seedSource()
        fake.response = response("<texto-do-card>$revisionText</texto-do-card>")
        val store1 = newStore()
        val vm1 = prepareFocusedVm(store1)
        val firstRevision: ChatEntity
        try {
            vm1.send("Revise o rascunho acima, mais curto")
            awaitRequest()
            firstRevision = awaitRevision(sourceId)
            awaitTerminal(vm1)
        } finally {
            store1.clear()
        }

        val secondRevisionText = "João 17:17 — A verdade transforma e santifica."
        val fake2 = FakeProviderSource().also {
            it.response = response("<texto-do-card>$secondRevisionText</texto-do-card>")
        }
        val store2 = newStore()
        val vm2 = createVm(store2, fake2)
        try {
            awaitHydrated(vm2, firstRevision.id)
            // P14 — aguarda também a proveniência hidratada da revisão anterior;
            // sem isso o referente ainda não está disponível para o router.
            awaitCondition { vm2.deliveryProvenanceFor(firstRevision.id) != null }
            vm2.setGuideSections(listOf(section()))
            vm2.selectFocusSection(sectionId)
            withTimeout(10_000) { vm2.chatScope.first { it == sectionId } }

            vm2.send("Revise o rascunho acima, mais curto")
            // A segunda revisão roda no VM2 com outro provider; ler `fake`
            // aqui devolveria o primeiro pedido (do VM1).
            val secondRequest = awaitRequest(1, fake2)
            assertTrue("segunda revisão recebeu o texto do referente imediato",
                secondRequest.customUserPrompt.orEmpty().contains("A verdade santifica"))
            val second = awaitRevision(firstRevision.id)
            awaitTerminal(vm2)

            val stored = fixture.provenanceOf(second)
            assertNotNull(stored)
            assertEquals("referente após recriação é a revisão anterior",
                firstRevision.id, stored!!.sourceMessageId)
            assertEquals("autoridade original preservada", sourceId, stored.originalSourceMessageId)
            assertNotEquals("nova identidade persistida", firstRevision.id, second.id)
            assertTrue("texto da segunda revisão é o efetivamente gerado",
                extractCardText(fixture.textOf(second))!!.contains("transforma e santifica"))
            assertEquals(sectionId, stored.scopeId)
            assertEquals("SECTION:$sectionId", stored.targetKey)
            assertTrue(stored.corpus.contains(PhysicalRoomFixture.JO17))
            assertTrue(vm2.eligibleCardCopyText(
                second.id, extractCardText(fixture.textOf(second))!!,
            ).isNotBlank())
        } finally {
            store2.clear()
        }
    }

    @Test
    fun fonteRejeitadaBloqueiaAntesDoProvider() = runBlocking {
        seedSource(rejected = true)
        val store = newStore()
        val vm = prepareFocusedVm(store)
        try {
            val before = fake.calls.get()
            vm.send("Revise o rascunho acima")
            awaitCondition {
                fixture.db.chatDao().all(noteId).any { e ->
                    val t = fixture.textOf(e)
                    t.contains("Fonte rejeitada") || t.contains("nenhuma revisão")
                }
            }
            assertEquals("gate deve bloquear antes do provider", before, fake.calls.get())
        } finally {
            store.clear()
        }
    }

    @Test
    fun historicoEnviadoAoProviderNaoContemRejeitado() = runBlocking {
        val good = "Conteúdo histórico válido e fundamentado."
        fixture.seedMessage("m-good", good, fixture.validProvenance("m-good", text = good), createdAt = 1L)
        val bad = "A Bíblia diz: “Deus promete que nunca haverá guerra"
        fixture.seedMessage(
            "m-bad", bad,
            fixture.validProvenance("m-bad", text = bad).copy(rejected = true),
            createdAt = 2L,
        )
        val store = newStore()
        val vm = createVm(store)
        try {
            awaitHydrated(vm, "m-good")
            fake.response = response("ok")
            vm.send("Pergunta nova")
            val request = awaitRequest()
            assertTrue("histórico válido presente",
                request.history.any { it.text.contains("fundamentado") })
            assertFalse("conteúdo rejeitado não pode ir ao provider",
                request.history.any { it.text.contains("Deus promete") })
            awaitTerminal(vm)
        } finally {
            store.clear()
        }
    }

    @Test
    fun cancelamentoSomenteAposParcialObservavelNaoPersisteFinal() = runBlocking {
        fake.gate = CompletableDeferred()
        fake.response = response("final não deve aparecer")
        val store = newStore()
        val vm = createVm(store)
        try {
            vm.send("Pergunta")
            withTimeout(10_000) { fake.streamingStarted.await() }
            withTimeout(10_000) {
                vm.activeTurn.first { it?.partialText?.contains("parcial controlado") == true }
            }
            assertTrue(LocalProgress.partialText.value.contains("parcial controlado"))
            assertTrue(
                "terminal deve pertencer à geração corrente (Generating observado)",
                vm.runState.value is ChatRunState.Generating,
            )

            vm.stopGeneration()
            fake.gate!!.complete(Unit)
            awaitTerminal(vm)
            assertEquals(1, fake.calls.get())
            assertTrue(
                "cancelamento deve terminar em Cancelled, sem regredir para Success",
                vm.runState.value is ChatRunState.Cancelled,
            )
            awaitCondition {
                fixture.db.chatDao().all(noteId).any {
                    ChatCodec.unescMap(it.payload)["cancelled"] == "1"
                }
            }

            val cancelled = fixture.db.chatDao().all(noteId).first {
                ChatCodec.unescMap(it.payload)["cancelled"] == "1"
            }
            val cancelledText = ChatCodec.unescMap(cancelled.payload)["text"].orEmpty()
            assertTrue("parcial cancelado persistido", cancelledText.isNotBlank())
            assertFalse("resposta final não pode ser persistida",
                fixture.db.chatDao().all(noteId).any {
                    val m = ChatCodec.unescMap(it.payload)
                    m["cancelled"] != "1" && m["text"].orEmpty().contains("final não deve aparecer")
                })
            assertEquals(
                "parcial cancelada não pode ser copiada",
                "",
                vm.eligibleCopyText(cancelled.id, cancelledText),
            )
            assertEquals(
                "parcial cancelada não pode entrar no histórico",
                "[conteúdo histórico sem fonte verificável]",
                vm.historyTextFor(
                    cancelled.id,
                    readableChatTurn("text", cancelled.payload),
                    fromMe = false,
                ),
            )
            vm.insertEligibleTextIntoScope(cancelled.id, cancelledText)
            assertNull("parcial cancelada não pode ser inserida", vm.insertReq.value)
            assertTrue("cancelado não pode criar card acionável",
                fixture.db.chatDao().all(noteId).none {
                    ChatCodec.unescMap(it.payload)["cardTargetKind"] != null
                })
        } finally {
            fake.gate?.complete(Unit)
            LocalProgress.clearPartial()
            LocalProgress.set(LocalPhase.Idle)
            store.clear()
        }
    }

    @Test
    fun conteudoSemFundamentoNaoPersisteCitacaoNemCard() = runBlocking {
        fake.response = response(
            "A Bíblia diz: “Deus promete que nunca haverá guerra”.<texto-do-card>“Deus promete que nunca haverá guerra”</texto-do-card>",
        )
        val store = newStore()
        val vm = createVm(store)
        try {
            vm.send("Pergunta")
            awaitRequest()
            awaitTerminal(vm)
            awaitCondition {
                fixture.db.chatDao().all(noteId).isNotEmpty()
            }
            val all = fixture.db.chatDao().all(noteId)
            assertFalse("citação sem fundamento não pode persistir",
                all.any { fixture.textOf(it).contains("Deus promete") })
            assertTrue("citação sem fundamento não pode ser copiada",
                all.all { vm.eligibleCopyText(it.id, "Deus promete que nunca haverá guerra").isEmpty() })
            assertNull("nada pode ser auto-inserido", vm.insertReq.value)
            assertTrue("card sem fundamento não pode existir",
                all.none { ChatCodec.unescMap(it.payload)["cardTargetKind"] != null })
        } finally {
            store.clear()
        }
    }

    @Test
    fun continuacaoConcorrenteComEdicaoNaoSobrescreve() = runBlocking {
        val text = "Conteúdo original para continuação."
        fixture.seedMessage(
            "m-cont-edit", text,
            fixture.validProvenance("m-cont-edit", text = text),
            createdAt = 1L,
        )
        fake.gate = CompletableDeferred()
        fake.response = response(" trecho final")
        val store = newStore()
        val vm = createVm(store)
        try {
            awaitHydrated(vm, "m-cont-edit")
            vm.continueGeneration("m-cont-edit")
            withTimeout(10_000) { fake.streamingStarted.await() }
            assertTrue(
                "terminal deve pertencer à geração corrente (Generating observado)",
                vm.runState.value is ChatRunState.Generating,
            )
            val row = fixture.message("m-cont-edit")!!
            fixture.db.chatDao().updateMessagePayload(
                "m-cont-edit", fixture.invalidatedPayload(row, "edição concorrente"),
            )
            fake.gate!!.complete(Unit)
            awaitTerminal(vm)
            assertEquals(1, fake.calls.get())
            assertTrue(vm.runState.value is ChatRunState.Success)
            awaitContinuationWarning()
            assertEquals("edição concorrente", fixture.textOf(fixture.message("m-cont-edit")))
            assertNull(fixture.provenanceOf(fixture.message("m-cont-edit")))
            awaitCondition { vm.eligibleCopyText("m-cont-edit", "edição concorrente").isEmpty() }
            assertNull(vm.insertReq.value)
        } finally {
            fake.gate?.complete(Unit)
            store.clear()
        }
    }

    @Test
    fun continuacaoConcorrenteComExclusaoNaoRessuscita() = runBlocking {
        val text = "Conteúdo original para exclusão."
        fixture.seedMessage(
            "m-cont-delete", text,
            fixture.validProvenance("m-cont-delete", text = text),
            createdAt = 1L,
        )
        fake.gate = CompletableDeferred()
        fake.response = response(" trecho final")
        val store = newStore()
        val vm = createVm(store)
        try {
            awaitHydrated(vm, "m-cont-delete")
            vm.continueGeneration("m-cont-delete")
            withTimeout(10_000) { fake.streamingStarted.await() }
            assertTrue(
                "terminal deve pertencer à geração corrente (Generating observado)",
                vm.runState.value is ChatRunState.Generating,
            )
            fixture.db.chatDao().delete("m-cont-delete")
            fake.gate!!.complete(Unit)
            awaitTerminal(vm)
            assertEquals(1, fake.calls.get())
            assertTrue(vm.runState.value is ChatRunState.Success)
            awaitContinuationWarning()
            assertNull("mensagem excluída não pode ressuscitar", fixture.message("m-cont-delete"))
            awaitCondition { vm.eligibleCopyText("m-cont-delete", text).isEmpty() }
            assertTrue(vm.eligibleCopyText("m-cont-delete", text).isEmpty())
        } finally {
            fake.gate?.complete(Unit)
            store.clear()
        }
    }

    @Test
    fun continuacaoConcorrenteComDesativacaoNaoRessuscita() = runBlocking {
        val text = "Conteúdo original para desativação."
        fixture.seedMessage(
            "m-cont-deactivate", text,
            fixture.validProvenance("m-cont-deactivate", text = text),
            createdAt = 1L,
        )
        fake.gate = CompletableDeferred()
        fake.response = response(" trecho final")
        val store = newStore()
        val vm = createVm(store)
        try {
            awaitHydrated(vm, "m-cont-deactivate")
            vm.continueGeneration("m-cont-deactivate")
            withTimeout(10_000) { fake.streamingStarted.await() }
            assertTrue(
                "terminal deve pertencer à geração corrente (Generating observado)",
                vm.runState.value is ChatRunState.Generating,
            )
            fixture.db.chatDao().deactivateMessage("m-cont-deactivate")
            fake.gate!!.complete(Unit)
            awaitTerminal(vm)
            assertEquals(1, fake.calls.get())
            assertTrue(vm.runState.value is ChatRunState.Success)
            awaitContinuationWarning()
            val row = fixture.message("m-cont-deactivate")
            assertNotNull(row)
            assertFalse("mensagem desativada não pode ressuscitar", row!!.isActive)
            assertEquals(text, fixture.textOf(row))
            awaitCondition { vm.eligibleCopyText("m-cont-deactivate", text).isEmpty() }
            assertTrue(vm.eligibleCopyText("m-cont-deactivate", text).isEmpty())
        } finally {
            fake.gate?.complete(Unit)
            store.clear()
        }
    }

    /** Único fake de provider; espelha o contrato P10. */
    class FakeProviderSource : ProviderSource {
        val requests = CopyOnWriteArrayList<LlmRequest>()
        val calls = AtomicInteger(0)
        val streamingStarted = CompletableDeferred<Unit>()
        @Volatile var gate: CompletableDeferred<Unit>? = null
        @Volatile var failWith: Throwable? = null
        @Volatile var response: LlmResponse = LlmResponse(
            "resposta determinística",
            LlmResponseMeta("fake", "fake-model", 1L, 1, false),
        )

        override suspend fun resolveRemote(settings: SettingsStore, context: Context?): ProviderFactory.RemoteConfig =
            ProviderFactory.RemoteConfig(apiKey = "fake-key")

        override fun createFor(
            config: ProviderFactory.RemoteConfig,
            context: Context?,
            effort: String,
        ): LlmProvider = object : LlmProvider {
            override val id = "fake"
            override val model = "fake-model"
            override suspend fun generate(request: LlmRequest): LlmResponse {
                calls.incrementAndGet()
                requests += request
                LocalProgress.set(LocalPhase.Generating)
                LocalProgress.appendPartial("parcial controlado")
                streamingStarted.complete(Unit)
                try {
                    gate?.await()
                    failWith?.let { throw it }
                    return response
                } finally {
                    LocalProgress.clearPartial()
                    LocalProgress.set(LocalPhase.Idle)
                }
            }
        }

        override fun useRemoteRoute(config: ProviderFactory.RemoteConfig): Boolean = true
    }
}
