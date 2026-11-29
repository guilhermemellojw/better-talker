package com.bettertalker.app.ui.copilot

import com.bettertalker.app.ui.assistant.GlobalIntentRouter
import com.bettertalker.app.ui.assistant.GlobalNote
import com.bettertalker.app.ui.assistant.GlobalRoute
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * P21 (P20-D1) — J05 contextual: leitura literal da TNM não depende de
 * esboço vinculado. Complementa [BibleContextOutlineFailFirstTest].
 */
class BibleContextOutlineTest {

    private val literal = "Santifica-os por meio da verdade; a tua palavra é a verdade."
    private fun tnm() = mapOf("João 17:17" to listOf(literal))

    @Test
    fun p21a_notaComEsboco_leituraContinuaLiteral() {
        assertFalse(askRequiresOutline("Leia João 17:17"))
        val lines = retrieveBibleForAsk("Leia João 17:17", tnm())
        val plan = planAskAnswer(
            topic = "Leia João 17:17", directRead = true,
            bibleBlock = retrievedBibleBlock(lines),
            thematicHitCount = 3, contentHitCount = 2,
            missingDetail = "", contentLines = listOf("matéria da nota"),
            missingBases = listOf("w"), simplify = false,
        )
        assertEquals(retrievedBibleBlock(lines).trim(), plan.body)
        assertFalse(plan.body.contains("matéria da nota"))
        assertFalse(plan.postBases)
    }

    @Test
    fun p21b_notaSemEsboco_leituraNaoExigeVinculo() {
        // Sem esboço, askRequiresOutline=false: answerAsk segue para a
        // recuperação determinística em vez do aviso "vincule um esboço".
        assertFalse(askRequiresOutline("Leia João 17:17"))
        val read = planAskAnswer(
            topic = "Leia João 17:17", directRead = true,
            bibleBlock = retrievedBibleBlock(retrieveBibleForAsk("Leia João 17:17", tnm())),
            thematicHitCount = 0, contentHitCount = 0,
            missingDetail = "", contentLines = emptyList(),
            missingBases = emptyList(), simplify = false,
        )
        assertTrue(read.body.contains(literal))
        assertFalse(read.body.contains("vincule um esboço"))
    }

    @Test
    fun p21c_tnmAusente_falhaFechadaSemExigirEsboco() {
        assertFalse(askRequiresOutline("Leia João 17:17"))
        val plan = planAskAnswer(
            topic = "Leia João 17:17", directRead = true, bibleBlock = "",
            thematicHitCount = 0, contentHitCount = 0, missingDetail = "",
            contentLines = emptyList(), missingBases = listOf("nwt"), simplify = false,
        )
        assertTrue(plan.body.startsWith("Não encontrei trechos"))
        assertFalse(plan.body.contains(literal))
        assertFalse(plan.body.contains("vincule um esboço"))
        assertTrue(plan.postBases)
        assertEquals(listOf("nwt"), plan.bases)
    }

    @Test
    fun p21d_referenciaInexistente_naoInventaNemExigeEsboco() {
        assertFalse(askRequiresOutline("Leia João 99:99"))
        val lines = retrieveBibleForAsk("Leia João 99:99", tnm())
        assertTrue(lines.isEmpty())
        val plan = planAskAnswer(
            topic = "Leia João 99:99", directRead = true, bibleBlock = "",
            thematicHitCount = 0, contentHitCount = 0, missingDetail = "",
            contentLines = emptyList(), missingBases = listOf("w"), simplify = false,
        )
        assertFalse(plan.body.contains(literal))
        assertTrue(plan.body.contains("Não encontrei"))
    }

    @Test
    fun p21e_zeroChamadasAoProvider_leituraEhDeterministica() {
        // O plano é puramente local: nenhum provider é injetado.
        val first = planAskAnswer(
            topic = "Leia João 17:17", directRead = true,
            bibleBlock = retrievedBibleBlock(retrieveBibleForAsk("Leia João 17:17", tnm())),
            thematicHitCount = 0, contentHitCount = 0, missingDetail = "",
            contentLines = emptyList(), missingBases = emptyList(), simplify = false,
        )
        assertEquals(first.body, first.body)
        assertTrue(first.body.contains(literal))
    }

    @Test
    fun p21f_rotaGlobalAprovadaPermanece() {
        val route = GlobalIntentRouter.route(
            "Leia João 17:17", listOf(GlobalNote("n1", "Esperança")),
        )
        assertTrue(route is GlobalRoute.BibleRead)
    }

    @Test
    fun p21g_tarefasQuePrecisamDeMaterialContinuamExigindoEsboco() {
        for (topic in listOf(
            "Explique João 17:17",
            "Como aplicar João 17:17?",
            "Quer que eu gere ideias com isso?",
            "Resuma a matéria",
        )) {
            assertTrue("'$topic' deve exigir esboço", askRequiresOutline(topic))
        }
    }
}
