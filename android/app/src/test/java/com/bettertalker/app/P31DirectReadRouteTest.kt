package com.bettertalker.app

import com.bettertalker.app.ui.copilot.askRequiresOutline
import com.bettertalker.app.ui.copilot.isDirectBibleRead
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** P31 — classificador que precede o roteamento remoto (apoio ao teste integrado). */
class P31DirectReadRouteTest {

    @Test
    fun leituraDiretaEhClassificadaAntesDoProvider() {
        assertTrue(isDirectBibleRead("Leia João 17:17"))
        assertTrue(isDirectBibleRead("Leia Jo 17:17"))
        assertTrue(isDirectBibleRead("Leia João 17:17 da TNM"))
        assertFalse(askRequiresOutline("Leia João 17:17"))
    }

    @Test
    fun explicacaoNaoEhLeituraLiteral() {
        assertFalse(isDirectBibleRead("Explique João 17:17"))
        assertTrue(askRequiresOutline("Explique João 17:17"))
    }
}
