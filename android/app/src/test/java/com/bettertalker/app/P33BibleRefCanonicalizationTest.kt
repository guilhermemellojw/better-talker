package com.bettertalker.app

import com.bettertalker.app.data.bible.canonicalBibleRefs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * P33 — causa raiz do NO-GO P32: o índice TNM usa a chave canônica do
 * catálogo NWT ("Jo 17:17"), não o rótulo humano ("João 17:17"). O fixture
 * integrado semeou o rótulo, então `biblePassages` canonicalizou a pergunta
 * e não encontrou a passagem — falha fechada correta, sem texto literal.
 */
class P33BibleRefCanonicalizationTest {

    @Test
    fun joaoEhCanonizadoParaChaveDoIndiceTnm() {
        assertEquals(listOf("Jo 17:17"), canonicalBibleRefs("João 17:17"))
        assertEquals(listOf("Jo 17:17"), canonicalBibleRefs("Leia João 17:17"))
    }

    @Test
    fun referenciaInexistenteContinuaSemTexto() {
        assertEquals(listOf("Jo 99:99"), canonicalBibleRefs("Leia João 99:99"))
        assertTrue("Jo 99:99" !in canonicalBibleRefs("Leia João 17:17"))
    }
}
