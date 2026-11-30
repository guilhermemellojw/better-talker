package com.bettertalker.app.beta.physical

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.copilot.CardCapturedFrom
import com.bettertalker.app.data.copilot.CardOrigin
import com.bettertalker.app.data.copilot.CardPayload
import com.bettertalker.app.data.copilot.CardStatus
import com.bettertalker.app.data.copilot.CardSuggestedAction
import com.bettertalker.app.data.copilot.cardTargetForSection
import com.bettertalker.app.data.prefs.SettingsStore
import com.bettertalker.app.domain.speech.TribunaCapsule
import com.bettertalker.app.domain.speech.TribunaCue
import com.bettertalker.app.domain.speech.TribunaCueKind
import com.bettertalker.app.domain.speech.toJson
import kotlinx.coroutines.runBlocking
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * BETA-PHYSICAL/P9.2 — seed OPT-IN para os roteiros manuais P8-6/P8-8.
 *
 * NÃO roda na suíte normal: exige `-e p8Seed 1`. Não habilita provider fake
 * no APK público; apenas grava dados sintéticos no Room do app. O banco do
 * app é APAGADO ao abrir — usar somente perfil descartável/backup.
 *
 * Comando (futuro, somente com autorização A34):
 * adb shell am instrument -w -e p8Seed 1 \
 *   -e class com.bettertalker.app.beta.physical.PhysicalUiSeedTest \
 *   com.bettertalker.app.test/androidx.test.runner.AndroidJUnitRunner
 */
@RunWith(AndroidJUnit4::class)
class PhysicalUiSeedTest {

    private val ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext
    private val noteId = "p8-ui-note"
    private val validSectionId = "p8-ui-valid"
    private val staleSectionId = "p8-ui-stale"
    private val validText = PhysicalRoomFixture.JO17
    private val rejectedText = "A Bíblia diz: “Deus promete que nunca haverá guerra”."

    @Test
    fun seedP86AndP88ForManualRun() = runBlocking {
        assumeTrue(
            "seed manual exige -e p8Seed 1",
            InstrumentationRegistry.getArguments().getString("p8Seed") == "1",
        )
        val fixture = PhysicalRoomFixture(dbName = "better-talker.db", ctx = ctx)
        fixture.open() // apaga o banco atual: perfil descartável + backup obrigatórios
        fixture.seedNote(noteId, title = "QA-P8-6/P8-8 — S-34")

        val validHtml = "<p>$validText</p>"
        val staleHtml = "<p>Corpo atual do segundo ponto, editado depois da geração.</p>"
        fixture.seedSection(
            sectionId = validSectionId,
            noteId = noteId,
            contentHtml = validHtml,
            title = "A ORGANIZAÇÃO DE JEOVÁ É UNIDA",
            order = 1,
            tribunaJson = palcoMap(validSectionId, "A união vem de Jeová e alcança céu e terra."),
        )
        fixture.seedSection(
            sectionId = staleSectionId,
            noteId = noteId,
            contentHtml = staleHtml,
            title = "PONTO 2 — APLICAÇÃO",
            order = 2,
            tribunaJson = palcoMap(staleSectionId, "A união prática exige humildade e perdão."),
        )

        seedCard(
            fixture, "p8-ui-card-valid", validSectionId, validHtml,
            CardSuggestedAction.REPLACE,
        )
        // baseHash de uma versão antiga: ao carregar, o card fica STALE.
        seedCard(
            fixture, "p8-ui-card-stale", staleSectionId,
            "<p>Versão antiga do segundo ponto.</p>",
            CardSuggestedAction.REPLACE,
        )
        fixture.seedMessage(
            "p8-ui-valid-text", validText,
            fixture.validProvenance("p8-ui-valid-text", text = validText),
        )
        fixture.seedMessage(
            "p8-ui-rejected", rejectedText,
            fixture.rejectedProvenance("p8-ui-rejected", text = rejectedText),
        )

        SettingsStore(ctx).setLastNoteId(noteId)
        fixture.closeKeepingData()
    }

    private suspend fun seedCard(
        fixture: PhysicalRoomFixture,
        cardId: String,
        sectionId: String,
        targetHtml: String,
        action: CardSuggestedAction,
    ) {
        val target = cardTargetForSection(
            sectionId = sectionId,
            label = "Ponto",
            contentHtml = targetHtml,
            capturedFrom = CardCapturedFrom.ACTIVE_BLOCK,
            capturedAt = 1L,
        )
        val provenance = fixture.validProvenance(
            cardId,
            text = validText,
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
            turnId = "turn-$cardId",
            origin = CardOrigin.CHAT,
            summary = validText,
            gateMessageId = cardId,
            status = CardStatus.AVAILABLE,
            suggestedAction = action,
        )
        fixture.seedCardMessage(
            cardId,
            validText,
            provenance,
            card,
            noteId = noteId,
            sectionId = sectionId,
            createdAt = 2L,
        )
    }

    /** Mapa válido (v2) para abrir o Palco sem chamar LLM pago. */
    private fun palcoMap(sectionId: String, idea: String): String = TribunaCapsule(
        sectionId = sectionId,
        mainIdea = idea,
        bibleRef = "Sal 103:20",
        anchorPhrase = "Jeová valoriza a ordem e a união.",
        transition = "Essa união também alcança a Terra.",
        timeMinutes = 5,
        cueSheetVersion = 2,
        keyTerms = listOf("ordem", "união", "humildade"),
        cues = listOf(
            TribunaCue(
                kind = TribunaCueKind.HOOK,
                text = "Você já observou como o céu é organizado?",
            ),
            TribunaCue(
                kind = TribunaCueKind.SCRIPTURE,
                text = "Os servos celestiais servem a Jeová organizados.",
                refs = listOf("Sal 103:20"),
            ),
            TribunaCue(
                kind = TribunaCueKind.APPLICATION,
                text = "Unidade prática: ceder, falar com gentileza, perdoar.",
            ),
            TribunaCue(
                kind = TribunaCueKind.TRANSITION,
                text = "A união não é estática; a organização avança.",
            ),
        ),
    ).toJson()
}
