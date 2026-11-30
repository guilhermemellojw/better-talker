package com.bettertalker.app

import com.bettertalker.app.ui.copilot.isDirectBibleRead
import com.bettertalker.app.ui.copilot.isProviderExplanationRequest
import com.bettertalker.app.ui.copilot.providerUnavailableExplanationMessage
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** P36 — classificação e mensagem de provider indisponível (puro, apoio ao teste integrado). */
class P36ProviderMessageTest {

    @Test
    fun explicacaoEhClassificadaComoDependenteDeProvider() {
        assertTrue(isProviderExplanationRequest("Explique João 17:17"))
        assertTrue(isProviderExplanationRequest("Explique Joao 17:17"))
        assertTrue(isProviderExplanationRequest("Resuma João 17:17"))
        assertFalse(isProviderExplanationRequest("Leia João 17:17"))
        assertFalse(isDirectBibleRead("Explique João 17:17"))
    }

    @Test
    fun mensagemNaoMencionaEsbocoNemInventaConteudo() {
        val msg = providerUnavailableExplanationMessage()
        assertTrue(msg.contains("configure uma chave", ignoreCase = true))
        assertFalse(msg.contains("esboço", ignoreCase = true))
        assertFalse(msg.contains("vincule", ignoreCase = true))
        assertFalse(msg.contains("Santifica-os", ignoreCase = true))
    }
}
