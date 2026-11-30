package com.bettertalker.app.beta.physical

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.bible.canonicalBibleRefs
import com.bettertalker.app.data.db.AttachmentEntity
import com.bettertalker.app.data.db.PassageEntity
import com.bettertalker.app.data.llm.LlmProvider
import com.bettertalker.app.data.llm.LlmRequest
import com.bettertalker.app.data.llm.LlmResponse
import com.bettertalker.app.data.llm.LlmResponseMeta
import com.bettertalker.app.data.llm.LocalPhase
import com.bettertalker.app.data.llm.LocalProgress
import com.bettertalker.app.data.llm.ProviderFactory
import com.bettertalker.app.data.llm.ProviderSource
import com.bettertalker.app.data.prefs.SettingsStore
import com.bettertalker.app.domain.speech.SectionRole
import com.bettertalker.app.domain.speech.SpeechSection
import com.bettertalker.app.data.copilot.ChatRunState
import com.bettertalker.app.ui.copilot.CopilotViewModel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.atomic.AtomicInteger

/**
 * P31 — leitura bíblica determinística no chat CONTEXTUAL com provider
 * configurado como disponível. Integrado (ViewModel + Room real + fake),
 * não é teste de função pura nem inspeção estática. Zero chamadas pagas.
 */
@RunWith(AndroidJUnit4::class)
class P31DeterministicBibleReadTest {

    private val ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext
    private lateinit var fixture: PhysicalRoomFixture
    private lateinit var fake: AvailableFakeProviderSource

    @Before
    fun setUp() = runBlocking {
        fixture = PhysicalRoomFixture()
        fixture.open()
        fixture.seedNote()
        seedTnm()
        fake = AvailableFakeProviderSource()
    }

    @After
    fun tearDown() {
        fixture.close()
    }

    private fun newVm(): CopilotViewModel =
        CopilotViewModel(ctx, fixture.db, PhysicalRoomFixture.NOTE_ID, null, fake)

    private suspend fun seedTnm() {
        // O índice TNM é endereçado pela chave canônica do catálogo NWT.
        assertTrue(canonicalBibleRefs("Leia João 17:17").contains("Jo 17:17"))
        fixture.db.attachmentDao().upsert(
            AttachmentEntity(
                id = "p31-nwt", noteId = null, fileName = "nwt.epub", kind = "epub",
                sizeBytes = 128L, appPath = "", indexed = true, addedAt = 1L,
                baseSlot = "nwt", status = "ready", error = null, downloadId = -1L,
                sourceUrl = null, sourceType = "bible", symbol = "nwt", sha256 = null,
            ),
        )
        fixture.db.passageDao().insertAll(
            listOf(
                PassageEntity(
                    id = "p31-jo1717", attachmentId = "p31-nwt",
                    text = PhysicalRoomFixture.JO17,
                    normalized = "joao 17 17 santifica os por meio da verdade",
                    ref = "Jo 17:17", ord = 1,
                ),
            ),
        )
    }

    private suspend fun removeTnm() {
        fixture.db.attachmentDao().all().forEach { attachment ->
            fixture.db.passageDao().deleteForAttachment(attachment.id)
            fixture.db.attachmentDao().delete(attachment.id)
        }
    }

    private suspend fun awaitTerminal(vm: CopilotViewModel) {
        withTimeout(10_000) { vm.runState.first { it is ChatRunState.Success } }
    }

    @Test
    fun leituraDiretaComEsbocoNaoChamaProvider() = runBlocking {
        fixture.seedSection("p31-section")
        val vm = newVm()
        vm.setGuideSections(
            listOf(
                SpeechSection(
                    id = "p31-section", noteId = PhysicalRoomFixture.NOTE_ID, order = 1,
                    role = SectionRole.BODY, title = "Ponto A", minutes = 5,
                    contentHtml = "<p>corpo</p>", bibleRefs = emptyList(),
                    publicationRefs = emptyList(), methodPrinciple = null,
                    createdAt = 1L, updatedAt = 1L,
                ),
            ),
        )
        try {
            vm.send("Leia João 17:17")
            awaitTerminal(vm)
            val text = vm.messages.first { list -> list.any { !it.fromMe } }
                .last { !it.fromMe }.text
            assertTrue("trecho literal da TNM", text.contains("Santifica-os"))
            assertEquals("provider disponível não pode ser chamado", 0, fake.calls.get())
        } finally {
            Unit
        }
    }

    @Test
    fun leituraDiretaSemEsbocoNaoChamaProvider() = runBlocking {
        val vm = newVm()
        try {
            vm.send("Leia João 17:17")
            awaitTerminal(vm)
            val text = vm.messages.first { list -> list.any { !it.fromMe } }
                .last { !it.fromMe }.text
            assertTrue(text.contains("Santifica-os"))
            assertEquals(0, fake.calls.get())
        } finally {
            Unit
        }
    }

    @Test
    fun tnmAusenteNaoChamaProviderENaoInventa() = runBlocking {
        removeTnm()
        val vm = newVm()
        try {
            vm.send("Leia João 17:17")
            awaitTerminal(vm)
            val text = vm.messages.first { list -> list.any { !it.fromMe } }
                .last { !it.fromMe }.text
            assertFalse("sem TNM não pode inventar versículo", text.contains("Santifica-os"))
            assertEquals(0, fake.calls.get())
        } finally {
            Unit
        }
    }

    @Test
    fun referenciaInexistenteNaoChamaProviderENaoInventa() = runBlocking {
        val vm = newVm()
        try {
            vm.send("Leia João 99:99")
            awaitTerminal(vm)
            val text = vm.messages.first { list -> list.any { !it.fromMe } }
                .last { !it.fromMe }.text
            assertFalse(text.contains("Santifica-os"))
            assertEquals(0, fake.calls.get())
        } finally {
            Unit
        }
    }

    @Test
    fun explicacaoNaoEhLeituraLiteralEPodeUsarProvider() = runBlocking {
        val vm = newVm()
        try {
            vm.send("Explique João 17:17")
            awaitTerminal(vm)
            assertTrue("explicação não deve ser bloqueada", fake.calls.get() >= 1)
        } finally {
            Unit
        }
    }

    /** Provider fake DISPONÍVEL: useRemoteRoute=true e generate contabiliza. */
    class AvailableFakeProviderSource : ProviderSource {
        val calls = AtomicInteger(0)

        override suspend fun resolveRemote(
            settings: SettingsStore,
            context: Context?,
        ): ProviderFactory.RemoteConfig = ProviderFactory.RemoteConfig(apiKey = "fake-key")

        override fun createFor(
            config: ProviderFactory.RemoteConfig,
            context: Context?,
            effort: String,
        ): LlmProvider = object : LlmProvider {
            override val id = "fake"
            override val model = "fake-model"
            override suspend fun generate(request: LlmRequest): LlmResponse {
                calls.incrementAndGet()
                LocalProgress.set(LocalPhase.Generating)
                LocalProgress.appendPartial("parcial controlado")
                LocalProgress.clearPartial()
                LocalProgress.set(LocalPhase.Idle)
                return LlmResponse(
                    "explicação determinística",
                    LlmResponseMeta("fake", "fake-model", 1L, 1, false),
                )
            }
        }

        override fun useRemoteRoute(config: ProviderFactory.RemoteConfig): Boolean = true
    }
}
