package com.bettertalker.app.ui.components

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import com.bettertalker.app.data.bible.BibleReferenceSpanDetector
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * T2 (polimento visual) — parser/inline: lista ordenada preserva número,
 * `código` vira monoespaçado e os títulos têm níveis distintos.
 */
class MarkdownBlocksTest {

    @Test
    fun ordenadaPreservaNumero() {
        val blocks = parseBlocks("1. primeiro\n2. segundo\n10. décimo")
        assertEquals(3, blocks.size)
        val b = blocks.map { it as MdBlock.Bullet }
        assertEquals(listOf(1, 2, 10), b.map { it.number })
        assertEquals(listOf("primeiro", "segundo", "décimo"), b.map { it.text })
    }

    @Test
    fun bulletComumSegueSemNumero() {
        val b = parseBlocks("- item\n* outro").map { it as MdBlock.Bullet }
        assertEquals(listOf(null, null), b.map { it.number })
    }

    @Test
    fun titulosTemNiveisDistintos() {
        val t = parseBlocks("# Um\n## Dois\n### Três").map { it as MdBlock.Title }
        assertEquals(listOf(1, 2, 3), t.map { it.level })
        assertEquals(listOf("Um", "Dois", "Três"), t.map { it.text })
    }

    @Test
    fun backtickViraMonospace() {
        val a = buildInline("use `codigo` aqui")
        val mono = a.spanStyles.firstOrNull { it.item.fontFamily == FontFamily.Monospace }
        assertNotNull("esperava span mono", mono)
        assertEquals("codigo", a.text.substring(mono!!.start, mono.end))
    }

    @Test
    fun enfaseContinuaFuncionando() {
        val bold = buildInline("**forte**").spanStyles
            .firstOrNull { it.item.fontWeight == FontWeight.Bold }
        assertNotNull("esperava negrito", bold)
        val ital = buildInline("*leve*").spanStyles
            .firstOrNull { it.item.fontStyle == FontStyle.Italic }
        assertNotNull("esperava itálico", ital)
    }

    // ---------- T3: links ----------

    @Test
    fun linkJwViraAnotacaoClicavel() {
        val a = buildInline("Veja [a página](https://wol.jw.org/pt/wol/d/x) agora")
        val links = a.getLinkAnnotations(0, a.length)
        assertEquals(1, links.size)
        val url = (links.first().item as LinkAnnotation.Url).url
        assertEquals("https://wol.jw.org/pt/wol/d/x", url)
        assertTrue(a.text.contains("a página"))
        assertFalse(a.text.contains("wol.jw.org"))
    }

    @Test
    fun linkDeOutroDominioNaoEhClicavel() {
        val a = buildInline("[exemplo](https://exemplo.com/x)")
        assertEquals(0, a.getLinkAnnotations(0, a.length).size)
        assertEquals("exemplo", a.text)
        // Continua sublinhado (era um link), mas inerte.
        assertTrue(a.spanStyles.any { it.item.textDecoration == TextDecoration.Underline })
    }

    @Test
    fun isJwUrlPuro() {
        assertTrue(isJwUrl("https://jw.org/pt"))
        assertTrue(isJwUrl("https://www.jw.org/finder"))
        assertTrue(isJwUrl("https://wol.jw.org/pt/wol/d/x"))
        assertFalse(isJwUrl("https://exemplo.com/jw.org"))
        assertFalse(isJwUrl("https://jw.org.evil.com/x"))
        assertFalse(isJwUrl("http://notjw.org"))
    }

    @Test
    fun linkComEspacoEntreColcheteEParentesesEhReconhecido() {
        // O modelo às vezes emite "[texto] (url)" — toleramos o espaço.
        val a = buildInline("[Site oficial] (https://www.jw.org/pt/)")
        val links = a.getLinkAnnotations(0, a.length)
        assertEquals(1, links.size)
        assertEquals("https://www.jw.org/pt/", (links.first().item as LinkAnnotation.Url).url)
        assertEquals("Site oficial", a.text)
    }

    // ---------- P1: estilo explícito dos links ----------

    @Test
    fun linkJwTemCorExplicitaESublinhado() {
        val a = buildInline("[x](https://jw.org/pt)", linkColor = Color(0xFF1A6FEB))
        val link = a.getLinkAnnotations(0, a.length).first().item as LinkAnnotation.Url
        assertEquals(Color(0xFF1A6FEB), link.styles?.style?.color)
        assertEquals(TextDecoration.Underline, link.styles?.style?.textDecoration)
    }

    @Test
    fun linkSemCorExplicitaMantemEstiloPadrao() {
        val a = buildInline("[x](https://jw.org/pt)")
        val link = a.getLinkAnnotations(0, a.length).first().item as LinkAnnotation.Url
        assertNull(link.styles)
    }

    // ---------- T4: parcial puro (streaming) ----------

    @Test
    fun parcialComNegritoIncompletoNaoQuebraNemPerdeTexto() {
        // O parcial do streaming é renderizado como Text puro (sem parser);
        // garantia defensiva: se um texto incompleto passar pelo parser/inline,
        // nada explode e o conteúdo sobrevive (marcadores só somem no par fechado).
        val parcial = "**negrito sem fechar e `code"
        val blocks = parseBlocks(parcial)
        assertEquals(parcial, (blocks.first() as MdBlock.Para).text)
        assertEquals("negrito sem fechar e code", buildInline(parcial).text)
    }

    @Test
    fun negritoIncompletoNaoDeixaRestoEmNegrito() {
        val a = buildInline("**negrito sem fechar")
        assertEquals("negrito sem fechar", a.text)
        assertNull(
            "marcador aberto não pode estilizar o resto",
            a.spanStyles.firstOrNull { it.item.fontWeight == FontWeight.Bold },
        )
    }

    @Test
    fun italicoIncompletoNaoDeixaRestoEmItalico() {
        val a = buildInline("*itálico sem fechar")
        assertEquals("itálico sem fechar", a.text)
        assertNull(a.spanStyles.firstOrNull { it.item.fontStyle == FontStyle.Italic })
    }

    @Test
    fun codeIncompletoNaoDeixaRestoMonoespacado() {
        val a = buildInline("`code sem fechar")
        assertEquals("code sem fechar", a.text)
        assertNull(a.spanStyles.firstOrNull { it.item.fontFamily == FontFamily.Monospace })
    }

    @Test
    fun parcialComTituloPelaMetadeNaoQuebra() {
        val blocks = parseBlocks("## ")
        assertTrue(blocks.first() is MdBlock.Title)
    }

    // ---------- T4: acabamento (divider, código com fundo) ----------

    @Test
    fun dividerEhReconhecidoENaoViraParagrafo() {
        val blocks = parseBlocks("antes\n---\ndepois")
        assertEquals(3, blocks.size)
        assertEquals(MdBlock.Para("antes"), blocks[0])
        assertEquals(MdBlock.Divider, blocks[1])
        assertEquals(MdBlock.Para("depois"), blocks[2])
        // Duas barras não são divider (evita falso-positivo).
        assertTrue(parseBlocks("--").first() is MdBlock.Para)
    }

    @Test
    fun codigoInlineTemFundo() {
        val bg = Color(0xFF123456)
        val a = buildInline("use `x` aqui", codeBackground = bg)
        val span = a.spanStyles.firstOrNull { it.item.fontFamily == FontFamily.Monospace }
        assertNotNull("esperava span mono", span)
        assertEquals(bg, span!!.item.background)
    }

    @Test
    fun codigoInlineSemFundoExplicitoContinuaMono() {
        val a = buildInline("`y`")
        val span = a.spanStyles.firstOrNull { it.item.fontFamily == FontFamily.Monospace }
        assertNotNull("esperava span mono", span)
        assertEquals(Color.Unspecified, span!!.item.background)
    }

    // ---------- #25-fix-b: lista numerada com negrito irregular do LLM ----------

    @Test
    fun parseBlocks_handlesBoldNumberedLists() {
        // Payload real: "**1." sem fechar, "**2. Título.**" fechando cedo.
        val md = """
            **1. Item com negrito aberto.
            **2. Item com negrito fechado.**
            3. Item normal.
        """.trimIndent()

        val blocks = parseBlocks(md)

        assertEquals(3, blocks.size)
        assertTrue(blocks[0] is MdBlock.Bullet)
        assertEquals("Item com negrito aberto.", (blocks[0] as MdBlock.Bullet).text)
        assertEquals(1, (blocks[0] as MdBlock.Bullet).number)

        assertTrue(blocks[1] is MdBlock.Bullet)
        assertEquals("Item com negrito fechado.", (blocks[1] as MdBlock.Bullet).text)
        assertEquals(2, (blocks[1] as MdBlock.Bullet).number)

        assertTrue(blocks[2] is MdBlock.Bullet)
        assertEquals("Item normal.", (blocks[2] as MdBlock.Bullet).text)
        assertEquals(3, (blocks[2] as MdBlock.Bullet).number)
    }

    @Test
    fun parseBlocks_negritoNoMeioDoItemPermanece() {
        // "1. **Título** — resto": negrito legítimo do texto NÃO é removido.
        val blocks = parseBlocks("1. **Título** — resto do item.")
        val b = blocks.first() as MdBlock.Bullet
        assertEquals("**Título** — resto do item.", b.text)
    }

    @Test
    fun parseBlocks_negritoFechadoNoMeioDoItem_preservaTitulo() {
        // Payload real: "**2. Contraste de esforço.** 〈sugestão〉..." — o `**`
        // fechou no meio; o parser reabre envolvendo o título (resto normal,
        // sem negrito vazando).
        val blocks = parseBlocks("**2. Contraste de esforço.** resto normal.")
        val b = blocks.first() as MdBlock.Bullet
        assertEquals(2, b.number)
        assertEquals("**Contraste de esforço.** resto normal.", b.text)
    }

    // ---------- UX-REF-1A2: links bíblicos ----------

    @Test
    fun linkBiblicoPreservaTextoEAnotacao() {
        val text = "Leia Mateus 24:14 hoje."
        val start = text.indexOf("Mateus 24:14")
        val occurrence = BibleReferenceSpanDetector.detect(text).first()
        val link = bibleDisplayLinks(text, listOf(occurrence)).single()
        val a = buildInline(text, bibleLinks = listOf(link))
        assertEquals(text, a.text)
        val rendered = a.getLinkAnnotations(0, a.length).single()
        assertEquals(start, rendered.start)
        assertEquals(start + "Mateus 24:14".length, rendered.end)
        assertEquals(
            bibleLinkUri(link.id),
            (rendered.item as LinkAnnotation.Url).url,
        )
        assertTrue((rendered.item as LinkAnnotation.Url).url.startsWith(BIBLE_LINK_URI_PREFIX))
        assertEquals(occurrence, link.occurrence)
        assertEquals(text, link.sourceText)
        assertEquals(0, link.blockIndex)
        assertEquals(0, link.occurrenceIndex)
    }

    @Test
    fun linkBiblicoEmNegritoMantemEstilo() {
        val text = "**Mateus 24:14**"
        val link = bibleDisplayLinks(
            text,
            BibleReferenceSpanDetector.detect(text),
        ).single()
        val a = buildInline(text, bibleLinks = listOf(link))
        assertEquals("Mateus 24:14", a.text)
        val rendered = a.getLinkAnnotations(0, a.length).single()
        assertEquals(0, rendered.start)
        assertEquals(12, rendered.end)
        assertTrue(
            (rendered.item as LinkAnnotation.Url).url.startsWith(BIBLE_LINK_URI_PREFIX),
        )
        assertTrue(a.spanStyles.any { it.item.fontWeight == FontWeight.Bold })
    }

    @Test
    fun multiplosLinksBiblicosNaMesmaLinha() {
        val text = "Mateus 24:14 e Salmo 37:10, 11."
        val occs = BibleReferenceSpanDetector.detect(text)
        val bibleLinks = bibleDisplayLinks(text, occs)
        assertEquals(2, bibleLinks.size)
        val a = buildInline(text, bibleLinks = bibleLinks)
        val links = a.getLinkAnnotations(0, a.length)
        assertEquals(2, links.size)
        assertEquals(
            bibleLinkUri(bibleLinks[0].id),
            (links[0].item as LinkAnnotation.Url).url,
        )
        assertEquals(
            bibleLinkUri(bibleLinks[1].id),
            (links[1].item as LinkAnnotation.Url).url,
        )
    }

    @Test
    fun linkBiblicoCoexisteComLinkJw() {
        val text = "Veja [a página](https://jw.org) e Mateus 24:14."
        val link = bibleDisplayLinks(
            text,
            BibleReferenceSpanDetector.detect(text),
        ).single()
        val a = buildInline(text, bibleLinks = listOf(link))
        val links = a.getLinkAnnotations(0, a.length)
        assertEquals(2, links.size)
        assertEquals(2, links.count { it.item is LinkAnnotation.Url })
        assertTrue(links.any { (it.item as LinkAnnotation.Url).url == "https://jw.org" })
        assertTrue(
            links.any {
                (it.item as LinkAnnotation.Url).url.startsWith(BIBLE_LINK_URI_PREFIX)
            },
        )
        assertEquals("Veja a página e Mateus 24:14.", a.text)
    }

    @Test
    fun semLinkBiblicoTextoPermaneceIgual() {
        val a = buildInline("Mateus 24:14")
        assertEquals("Mateus 24:14", a.text)
        assertEquals(0, a.getLinkAnnotations(0, a.length).size)
    }
}
