package com.bettertalker.app.ui.components

import androidx.compose.ui.text.LinkAnnotation
import com.bettertalker.app.data.bible.BibleReferenceOccurrence
import com.bettertalker.app.data.bible.BibleReferenceSpanDetector
import com.bettertalker.app.data.publication.PublicationReferenceOccurrence
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** UX-REF-1D — contrato puro do alvo exato (âncora, validação e URI). */
class ReferenceTargetContractTest {

    private fun bibleLinks(
        text: String,
        blockIndex: Int = 0,
    ): List<InlineBibleLink> = bibleDisplayLinks(
        sourceText = text,
        occurrences = BibleReferenceSpanDetector.detect(text),
        blockIndex = blockIndex,
    )

    @Test
    fun alvoBiblicoPreservaOcorrenciaExataEAncora() {
        val text = "Ver Gên 1:26 hoje."
        val link = bibleLinks(text, blockIndex = 2).single()
        assertTrue(link.id.startsWith("b:2:"))
        assertEquals(link.occurrence.start, link.start)
        assertEquals(link.occurrence.endExclusive, link.endExclusive)
        assertEquals(text, link.sourceText)
        assertEquals("Gên 1:26", link.label)

        val target = link.toReferenceTarget(messageId = "msg-42")
        assertTrue(target is ReferenceTarget.Bible)
        val bible = target as ReferenceTarget.Bible
        assertEquals("Gên 1:26", bible.displayLabel)
        assertSame(link.occurrence, bible.occurrence)
        assertEquals(ReferenceAnchor(
            blockIndex = 2,
            occurrenceIndex = link.occurrenceIndex,
            start = link.start,
            endExclusive = link.endExclusive,
            sourceText = text,
            messageId = "msg-42",
        ), bible.anchor)
    }

    @Test
    fun alvoPublicacaoPreservaOcorrenciaExataEAncora() {
        val text = "Achegue-se a Jeová, capítulo 5."
        val occ = PublicationReferenceOccurrence(
            raw = "Achegue-se a Jeová",
            start = text.indexOf("Achegue-se a Jeová"),
            endExclusive = text.indexOf("Achegue-se a Jeová") + "Achegue-se a Jeová".length,
            publicationKey = "lff",
            titleHint = "Achegue-se a Jeová",
            editionKey = null,
        )
        val link = publicationDisplayLinks(text, listOf(occ), blockIndex = 3).single()
        val target = link.toReferenceTarget(messageId = "msg-7")
        assertTrue(target is ReferenceTarget.Publication)
        val pub = target as ReferenceTarget.Publication
        assertEquals("Achegue-se a Jeová", pub.displayLabel)
        assertSame(occ, pub.occurrence)
        assertEquals(ReferenceAnchor(
            blockIndex = 3,
            occurrenceIndex = 0,
            start = occ.start,
            endExclusive = occ.endExclusive,
            sourceText = text,
            messageId = "msg-7",
        ), pub.anchor)
    }

    @Test
    fun spanAdulteradoOuFonteTrocadaNaoGeraAlvoNemLink() {
        val text = "Leia Mateus 24:14 hoje."
        val occurrence = BibleReferenceSpanDetector.detect(text).single()
        val valid = bibleDisplayLinks(text, listOf(occurrence)).single()

        // Texto-fonte/offset/raw adulterados são rejeitados na origem.
        assertTrue(bibleDisplayLinks("Outro texto", listOf(occurrence)).isEmpty())
        assertTrue(bibleDisplayLinks(
            text,
            listOf(occurrence.copy(raw = "Mateus 24:15")),
        ).isEmpty())
        assertTrue(bibleDisplayLinks(
            text,
            listOf(occurrence.copy(start = occurrence.start + 1)),
        ).isEmpty())
        assertFalse(isValidBibleSpan(0, 4, "Mateus", text))

        // Descritor adulterado depois de criado não vira link no buildInline.
        for (tampered in listOf(
            valid.copy(start = valid.start + 1),
            valid.copy(sourceText = "Outro texto"),
            valid.copy(id = "b:9:9"),
            valid.copy(occurrence = valid.occurrence.copy(raw = "Mateus 24:15")),
        )) {
            val annotated = buildInline(text, bibleLinks = listOf(tampered))
            assertEquals(0, annotated.getLinkAnnotations(0, annotated.length).size)
            assertEquals(text, annotated.text)
        }
    }

    @Test
    fun idDuplicadoBiblicoEhDescartadoSemEscolhaArbitraria() {
        val text = "Leia Mateus 24:14 hoje."
        val link = bibleLinks(text).single()
        val annotated = buildInline(text, bibleLinks = listOf(link, link.copy()))
        assertEquals(0, annotated.getLinkAnnotations(0, annotated.length).size)
        assertEquals(text, annotated.text)
    }

    @Test
    fun conflictoBibliaPublicacaoNoMesmoSpanDescartaAmbos() {
        val text = "Achegue-se a Jeová"
        val pubOcc = PublicationReferenceOccurrence(
            raw = text,
            start = 0,
            endExclusive = text.length,
            publicationKey = "lff",
            titleHint = text,
            editionKey = null,
        )
        val pub = publicationDisplayLinks(text, listOf(pubOcc)).single()
        val bibleOcc = BibleReferenceOccurrence(
            raw = text,
            start = 0,
            endExclusive = text.length,
            book = "Mateus",
            chapter = 1,
            verses = listOf(1),
            chapterOnly = false,
            canonicalRefs = listOf("Mateus 1:1"),
        )
        val bible = bibleDisplayLinks(text, listOf(bibleOcc)).single()
        val annotated = buildInline(
            text,
            bibleLinks = listOf(bible),
            publicationLinks = listOf(pub),
        )
        assertEquals(0, annotated.getLinkAnnotations(0, annotated.length).size)
        assertEquals(text, annotated.text)
    }

    @Test
    fun uriResolveSomentePeloMapaDeAlvosDaMensagem() {
        val text = "Leia Mateus 24:14 hoje."
        val link = bibleLinks(text).single()
        val target = link.toReferenceTarget()
        val targets = mapOf(link.id to target)

        assertSame(target, referenceTargetFromUri(bibleLinkUri(link.id), targets))
        assertNull(referenceTargetFromUri(bibleLinkUri("b:0:99"), targets))
        assertNull(referenceTargetFromUri("bettertalker-bible://open?i=", targets))
        assertNull(referenceTargetFromUri("https://jw.org", targets))
        // Mesmo raw em outro id não é reconstruído por redetecção.
        assertNull(referenceTargetFromUri(
            "bettertalker-bible://open?ref=" + link.occurrence.raw,
            targets,
        ))
    }

    @Test
    fun uriRenderizadaApontaParaIdDoAlvoExato() {
        val text = "Leia Mateus 24:14 hoje."
        val link = bibleLinks(text).single()
        val annotated = buildInline(text, bibleLinks = listOf(link))
        val rendered = annotated.getLinkAnnotations(0, annotated.length).single()
        val url = (rendered.item as LinkAnnotation.Url).url
        assertEquals(bibleLinkUri(link.id), url)
        assertEquals(link.id, referenceIdFromUri(url))
        assertEquals(
            link.toReferenceTarget(),
            referenceTargetFromUri(url, mapOf(link.id to link.toReferenceTarget())),
        )
    }
}
