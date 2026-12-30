package com.bettertalker.app.ui.copilot

import org.junit.Test
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue

/**
 * BL-101 — testes "fail-first": expressam o comportamento que só existe se o
 * guard de esboço de [answerAsk] isentar a leitura direta (`directRead`).
 * Antes da correção, uma leitura direta sem esboço vinculado era barrada por
 * "toque no + e vincule um esboço" e nunca chegava ao corpo determinístico.
 *
 * Como [answerAsk] é `private` e depende de ViewModel/banco, a verificação se
 * dá pelas funções expostas e puras que codificam a regra:
 * [isDirectBibleRead], [planAskAnswer] e [answerAskBody].
 */
class BibleContextOutlineFailFirstTest {

    @Test
    fun leituraDiretaEReconhecidaApenasComVerboDeLeituraERefBiblica() {
        assertTrue(isDirectBibleRead("Leia João 17:17"))
        assertTrue(isDirectBibleRead("leia João 17:17"))
        assertTrue(isDirectBibleRead("Mostre o texto de Mateus 5:3"))
        assertTrue(isDirectBibleRead("O que diz Gênesis 1:1"))

        assertFalse(isDirectBibleRead("fale sobre fé"))                      // sem referência bíblica
        assertFalse(isDirectBibleRead("João 17:17"))                         // sem verbo de leitura
        assertFalse(isDirectBibleRead("estude João 17:17"))                  // verbo não é de leitura direta
        assertFalse(isDirectBibleRead("o que significa a fé?"))              // não é leitura direta
    }

    @Test
    fun leituraDiretaSemEsbohoEntregaApenasOTrechoLiteralENaoOfertaBases() {
        // Fail-first: sem o isento de `directRead` no guard, este caminho
        // nunca era alcançado sem esboço vinculado.
        val bloco = "“Deixo-vos a paz, vos dou a paz” — João 17:17"
        val plano = planAskAnswer(
            topic = "Leia João 17:17",
            directRead = true,
            bibleBlock = bloco,
            thematicHitCount = 0,
            contentHitCount = 0,
            missingDetail = "",
            contentLines = emptyList(),
            missingBases = listOf("publicação-guia vinculada ao esboço"),
            simplify = false,
        )

        assertEquals(bloco.trim(), plano.body)
        assertFalse(plano.postBases)
        // As bases continuam reportadas no plano, mas não são postadas quando
        // a leitura direta está satisfeita.
        assertEquals(listOf("publicação-guia vinculada ao esboço"), plano.bases)
    }

    @Test
    fun leituraDiretaSemTrechoNoTnmNaoInventaETambemNaoPulaTratamentoTematico() {
        val plano = planAskAnswer(
            topic = "Leia João 17:17",
            directRead = true,
            bibleBlock = "",
            thematicHitCount = 0,
            contentHitCount = 0,
            missingDetail = "",
            contentLines = emptyList(),
            missingBases = listOf("qualquer base"),
            simplify = false,
        )

        assertEquals(
            "Não encontrei trechos sobre “Leia João 17:17” nos materiais baixados.",
            plano.body,
        )
        assertTrue(plano.postBases)
    }

    @Test
    fun perguntaTematicaSemEsbohoPermaneceBloqueadaEGanhaOfertaDeBases() {
        // Negativo do critério de aceite: o guard de esboço continua valendo
        // onde a pergunta depende do esboço (directRead == false). Sem matéria
        // temática, não devolve leitura literal e oferta as bases ausentes.
        val plano = planAskAnswer(
            topic = "qual é o propósito da fé",
            directRead = false,
            bibleBlock = "",
            thematicHitCount = 0,
            contentHitCount = 0,
            missingDetail = "",
            contentLines = emptyList(),
            missingBases = listOf("base-1"),
            simplify = false,
        )

        assertEquals(
            "Não encontrei trechos sobre “qual é o propósito da fé” nos materiais baixados.",
            plano.body,
        )
        assertTrue(plano.postBases)
        assertEquals(listOf("base-1"), plano.bases)
    }
}
