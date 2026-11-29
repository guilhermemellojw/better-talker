package com.bettertalker.app.ui.assistant

import com.bettertalker.app.ui.copilot.retrievedBibleBlock
import com.bettertalker.app.ui.copilot.retrieveBibleForAsk
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * BETA-LOCAL/P17 (J05/F8) — fail-first do Assistente global.
 *
 * Antes da correção, "Leia João 17:17" caía em [GlobalRoute.Chat] e seguia
 * para o provider; a resposta era removida pela porta de fidelidade e virava
 * o aviso "afirmações sem fonte local verificável".
 *
 * Estes testes exercitam apenas seams puros: nenhum provider é injetado nem
 * pode ser chamado. A rota local é verificada separadamente em
 * [GlobalIntentRouterTest].
 */
class GlobalBibleReadTest {

    private val literal = "Santifica-os por meio da verdade; a tua palavra é a verdade."

    /** TNM indexada, com o versículo efetivamente recuperável. */
    private fun tnm() = mapOf("João 17:17" to listOf(literal))

    @Test
    fun p17a_joao1717ComTnmRecuperavel_devolveVersiculoLiteral() {
        val read = globalBibleRead("Leia João 17:17", tnm(), missingBases = emptyList())
        assertTrue(read.found)
        assertTrue(read.body.contains(literal))
        assertTrue(read.body.contains("João 17:17"))
        assertTrue(read.bases.isEmpty())
        assertFalse(read.body.contains("Não encontrei"))
        assertFalse(read.body.contains("afirmações sem fonte"))
    }

    @Test
    fun p17b_assistenteGlobalusaRotaLocalAntesDoProvider() {
        val route = GlobalIntentRouter.route("Leia João 17:17", listOf(GlobalNote("n1", "Esperança")))
        assertEquals(GlobalRoute.BibleRead("Leia João 17:17"), route)
        // Somente a rota Chat chama provider; BibleRead é resolvida localmente.
        val read = globalBibleRead(
            (route as GlobalRoute.BibleRead).text, tnm(), emptyList(),
        )
        assertTrue(read.found)
        assertTrue(read.body.contains(literal))
    }

    @Test
    fun p17c_contextoDeNotaMesmoTextoRecuperado() {
        // O mentor contextual usa o mesmo seam J05/P2; a nota não altera a
        // recuperação literal (nenhuma matéria é acrescentada).
        val lines = retrieveBibleForAsk("Leia João 17:17", tnm())
        assertEquals(1, lines.size)
        assertEquals(retrievedBibleBlock(lines).trim(), globalBibleRead(
            "Leia João 17:17", tnm(), emptyList(),
        ).body.trim())
    }

    @Test
    fun p17d_variacoesDeReferenciaNaoInventamEFornecemLiteralQuandoPossivel() {
        val found = globalBibleRead("leia joao 17:17", tnm(), emptyList())
        assertTrue(found.found)
        assertTrue(found.body.contains(literal))

        val poncto = globalBibleRead("Leia Jo 17:17", tnm(), emptyList())
        assertTrue(poncto.found)
        assertTrue(poncto.body.contains(literal))
    }

    @Test
    fun p17e_referenciaInexistente_falhaFechada() {
        val read = globalBibleRead("Leia João 99:99", tnm(), missingBases = listOf("nwt"))
        assertFalse(read.found)
        assertFalse(read.body.contains(literal))
        assertTrue(read.body.contains("Não encontrei"))
        assertTrue(read.bases.contains("nwt"))
    }

    @Test
    fun p17f_tnmAusente_mostraFontePendente() {
        val read = globalBibleRead("Leia João 17:17", emptyMap(), missingBases = listOf("nwt"))
        assertFalse(read.found)
        assertFalse(read.body.contains(literal))
        assertTrue(read.body.contains("Não encontrei trechos"))
        assertEquals(listOf("nwt"), read.bases)
    }

    @Test
    fun p17g_tnmDisponivelMasVersiculoNaoRecuperavel_naoFabricia() {
        val otherVerse = mapOf("João 17:18" to listOf("texto de outro versículo"))
        val read = globalBibleRead("Leia João 17:17", otherVerse, listOf("w"))
        assertFalse(read.found)
        assertFalse(read.body.contains("outro versículo"))
        assertTrue(read.body.contains("Não encontrei"))
        assertEquals(listOf("w"), read.bases)
    }

    @Test
    fun p17h_zeroChamadasAoProvider_porConstrucao() {
        // O cálculo é puro: assinatura não aceita provider, db ou rede.
        // Qualquer resposta vem exclusivamente de textsByReference.
        val a = globalBibleRead("Leia João 17:17", tnm(), emptyList())
        val b = globalBibleRead("Leia João 17:17", tnm(), emptyList())
        assertEquals(a, b)
        assertEquals(literal, tnm()["João 17:17"]!!.single())
    }
}
