package com.bettertalker.app.beta.physical

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.bible.canonicalBibleRefs
import com.bettertalker.app.data.db.AttachmentEntity
import com.bettertalker.app.data.db.OutlineEntity
import com.bettertalker.app.data.db.PassageEntity
import com.bettertalker.app.data.llm.LlmProvider
import com.bettertalker.app.data.llm.LlmRequest
import com.bettertalker.app.data.llm.LlmResponse
import com.bettertalker.app.data.llm.LlmResponseMeta
import com.bettertalker.app.data.llm.ProviderFactory
import com.bettertalker.app.data.llm.ProviderSource
import com.bettertalker.app.data.prefs.SettingsStore
import com.bettertalker.app.data.copilot.ChatRunState
import com.bettertalker.app.ui.copilot.CopilotViewModel
import kotlinx.coroutines.delay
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
 * P36 — matriz integrada de indisponibilidade do provider no chat contextual.
 * ViewModel real + Room real em arquivo + provider fake. Zero chamadas pagas.
 */
@RunWith(AndroidJUnit4::class)
class P36ProviderErrorTest {

    private val ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext
    private lateinit var fixture: PhysicalRoomFixture

    @Before
    fun setUp() = runBlocking {
        fixture = PhysicalRoomFixture()
        fixture.open()
        fixture.seedNote()
        assertTrue(canonicalBibleRefs("Leia João 17:17").contains("Jo 17:17"))
        seedTnm()
    }

    @After
    fun tearDown() {
        fixture.close()
    }

    private suspend fun seedTnm() {
        fixture.db.attachmentDao().upsert(
            AttachmentEntity(
                id = "p36-nwt", noteId = null, fileName = "nwt.epub", kind = "epub",
                sizeBytes = 128L, appPath = "", indexed = true, addedAt = 1L,
                baseSlot = "nwt", status = "ready", error = null, downloadId = -1L,
                sourceUrl = null, sourceType = "bible", symbol = "nwt", sha256 = null,
            ),
        )
        fixture.db.passageDao().insertAll(
            listOf(
                PassageEntity(
                    id = "p36-jo1717", attachmentId = "p36-nwt",
                    text = PhysicalRoomFixture.JO17,
                    normalized = "joao 17 17 santifica os por meio da verdade",
                    ref = "Jo 17:17", ord = 1,
                ),
            ),
        )
    }

    private suspend fun seedOutline() {
        fixture.db.outlineDao().upsert(
            OutlineEntity(
                id = "p36-outline", noteId = PhysicalRoomFixture.NOTE_ID,
                fileName = "p36.docx", title = "Esboço vinculado", totalMinutes = 5,
                sectionsJson = "[]", refsJson = "[]", createdAt = 1L, updatedAt = 1L,
            ),
        )
    }

    private fun vm(available: Boolean): Pair<CopilotViewModel, FakeProvider> {
        val fake = FakeProvider(available)
        return CopilotViewModel(ctx, fixture.db, PhysicalRoomFixture.NOTE_ID, null, fake) to fake
    }

    private suspend fun sendAndWait(vm: CopilotViewModel, text: String): String {
        vm.send(text)
        withTimeout(10_000) { vm.runState.first { it is ChatRunState.Success } }
        return vm.messages.first { list -> list.any { !it.fromMe } }
            .last { !it.fromMe }.text
    }

    @Test
    fun explicacaoComEsbocoProviderIndisponivel() = runBlocking {
        seedOutline()
        val (vm, fake) = vm(available = false)
        val text = sendAndWait(vm, "Explique João 17:17")
        assertTrue("mensagem de provider: $text", text.contains("configure uma chave", ignoreCase = true))
        assertFalse("não pode pedir esboço já vinculado", text.contains("vincule um esboço", ignoreCase = true))
        assertEquals(0, fake.calls.get())
    }

    @Test
    fun explicacaoSemEsbocoProviderIndisponivel() = runBlocking {
        val (vm, fake) = vm(available = false)
        val text = sendAndWait(vm, "Explique João 17:17")
        assertTrue(text.contains("configure uma chave", ignoreCase = true))
        assertFalse(text.contains("vincule um esboço", ignoreCase = true))
        assertEquals(0, fake.calls.get())
    }

    @Test
    fun explicacaoComEsbocoProviderFakeDisponivel() = runBlocking {
        seedOutline()
        val (vm, fake) = vm(available = true)
        val text = sendAndWait(vm, "Explique João 17:17")
        assertTrue("provider fake foi usado", fake.calls.get() >= 1)
        assertFalse(text.contains("configure uma chave", ignoreCase = true))
    }

    @Test
    fun explicacaoSemEsbocoProviderFakeDisponivel() = runBlocking {
        val (vm, fake) = vm(available = true)
        sendAndWait(vm, "Explique João 17:17")
        assertTrue(fake.calls.get() >= 1)
    }

    @Test
    fun leituraDiretaComEsbocoSemProvider() = runBlocking {
        seedOutline()
        val (vm, fake) = vm(available = false)
        val text = sendAndWait(vm, "Leia João 17:17")
        assertTrue("texto literal da TNM", text.contains("Santifica-os"))
        assertEquals(0, fake.calls.get())
    }

    @Test
    fun leituraDiretaSemEsbocoSemProvider() = runBlocking {
        val (vm, fake) = vm(available = false)
        val text = sendAndWait(vm, "Leia João 17:17")
        assertTrue(text.contains("Santifica-os"))
        assertEquals(0, fake.calls.get())
    }

    @Test
    fun fluxoQueDependeDeEsbocoContinuaBloqueado() = runBlocking {
        val (vm, fake) = vm(available = false)
        vm.summarize()
        delay(200)
        assertEquals("resumo não deve ser gerado sem esboço", "", vm.summary.value)
        assertEquals(0, fake.calls.get())
    }

    class FakeProvider(private val available: Boolean) : ProviderSource {
        val calls = AtomicInteger(0)

        override suspend fun resolveRemote(
            settings: SettingsStore,
            context: Context?,
        ): ProviderFactory.RemoteConfig =
            ProviderFactory.RemoteConfig(apiKey = if (available) "fake-key" else "")

        override fun createFor(
            config: ProviderFactory.RemoteConfig,
            context: Context?,
            effort: String,
        ): LlmProvider {
            calls.incrementAndGet()
            return object : LlmProvider {
                override val id = "fake"
                override val model = "fake-model"
                override suspend fun generate(request: LlmRequest): LlmResponse = LlmResponse(
                    "explicação determinística",
                    LlmResponseMeta("fake", "fake-model", 1L, 1, false),
                )
            }
        }

        override fun useRemoteRoute(config: ProviderFactory.RemoteConfig): Boolean = available
    }
}
