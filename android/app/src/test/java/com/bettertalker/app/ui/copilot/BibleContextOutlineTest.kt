package com.bettertalker.app.ui.copilot

import org.junit.Test
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue

/**
 * BL-101 — testes positivos do critério de aceite: leitura direta no chat da
 * nota funciona sem esboço vinculado; o guard de esboço continua valendo para
 * perguntas dependentes de esboço.
 */
class BibleContextOutlineTest {

    @Test
    fun leituraDiretaFuncionaSemEsbohoVinculado() {
        val bloco = "“A palavra dele é verdade e o teu decreto dura para sempre” — João 17:17"
        val corpo = answerAskBody(
            topic = "Leia João 17:17",
            thematicHitCount = 0,
            contentHitCount = 0,
            bibleBlock = bloco,
            missingDetail = "",
            contentLines = emptyList(),
            simplify = false,
            directRead = true,
        )

        // Leitura direta satisfecha devolve apenas o trecho literal: sem guia,
        // sem bases, sem matéria temática.
        assertEquals(bloco.trim(), corpo)
    }

    @Test
    fun leituraDiretaSemTrechoTnmDevolveRespostaHonesta() {
        val corpo = answerAskBody(
            topic = "Leia João 17:17",
            thematicHitCount = 0,
            contentHitCount = 0,
            bibleBlock = "",
            missingDetail = "",
            contentLines = emptyList(),
            simplify = false,
            directRead = true,
        )

        assertEquals(
            "Não encontrei trechos sobre “Leia João 17:17” nos materiais baixados.",
            corpo,
        )
    }

    @Test
    fun leituraDiretaSatisfazidaNaoOfertaCartaoDeBasesMesmoComBasesPendentes() {
        val plano = planAskAnswer(
            topic = "Leia João 17:17",
            directRead = true,
            bibleBlock = "“texto” — João 17:17",
            thematicHitCount = 0,
            contentHitCount = 0,
            missingDetail = "",
            contentLines = emptyList(),
            missingBases = listOf("base-pendente"),
            simplify = false,
        )

        assertTrue(plano.body.contains("João 17:17"))
        assertFalse(plano.postBases)
    }

    @Test
    fun perguntaTematicaComMateriaRetornaTrechosESugereIdeias() {
        // Perguntas temáticas seguem o fluxo normal (guard continua aplicável
        // quando dependem de esboço/matéria baixada).
        val corpo = answerAskBody(
            topic = "fé",
            thematicHitCount = 1,
            contentHitCount = 2,
            bibleBlock = "",
            missingDetail = "",
            contentLines = listOf("trecho A", "trecho B"),
            simplify = false,
            directRead = false,
        )

        assertTrue(corpo.contains("Sobre “fé”, nos seus materiais:"))
        assertTrue(corpo.contains("\n1. trecho A\n"))
        assertTrue(corpo.contains("\n2. trecho B\n"))
        assertTrue(corpo.contains("Quer que eu gere ideias com isso? Diga a seção."))
    }

    @Test
    fun perguntaTematicaSemMateriaOfertaBases() {
        val plano = planAskAnswer(
            topic = "fé",
            directRead = false,
            bibleBlock = "",
            thematicHitCount = 0,
            contentHitCount = 0,
            missingDetail = "",
            contentLines = emptyList(),
            missingBases = listOf("base-x"),
            simplify = false,
        )

        assertTrue(plano.postBases)
        assertEquals(listOf("base-x"), plano.bases)
    }
}
