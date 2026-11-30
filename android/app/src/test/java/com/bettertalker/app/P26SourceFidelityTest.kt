package com.bettertalker.app

import com.bettertalker.app.data.copilot.OratoryFidelityCheck
import com.bettertalker.app.data.copilot.OratoryGeneration
import com.bettertalker.app.data.copilot.cleanOratoryResponse
import com.bettertalker.app.data.s34.S34RefType
import com.bettertalker.app.data.s34.S34Parser
import com.bettertalker.app.data.s34.S34StructuralRetrieval
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * P26 — dois casos P24.2 com provider fake (zero chamadas pagas).
 *
 * Caso 2: João 17:17 existe na TNM/nota, mas está FORA do escopo do ponto;
 * `Despertai! 12/08` está no S-34, porém sem texto local. Nenhuma afirmação
 * pode ser atribuída à publicação ausente.
 *
 * Caso 3: `Romanos 5:12` fora da lista autorizada do ponto e atribuição indevida
 * a `Despertai! de 12/08` dentro do card. A parte pedagógica válida sobrevive.
 */
class P26SourceFidelityTest {

    private fun spec(): OratoryGeneration.Spec {
        val base = (
            OratoryGeneration.spec(
                OratoryGeneration.Mode.DEVELOPMENT,
                S34Parser.parseS34(S34Fixture.TEXT),
                S34StructuralRetrieval.scopeToSection(
                    S34Parser.parseS34(S34Fixture.TEXT),
                    "sec-2",
                ),
                OratoryGeneration.Action.INSERT,
            ) as OratoryGeneration.Result.Ready
            ).spec
        val current = base.current!!.copy(
            references = listOf(
                OratoryGeneration.RefWithText(
                    S34RefType.BIBLE,
                    "Gên 3:6",
                    "sec-2",
                    "Adão e Eva desobedeceram.",
                ),
                OratoryGeneration.RefWithText(
                    S34RefType.PUBLICATION,
                    "g 12/08 p. 7",
                    "sec-2",
                    null, // referência no S-34 sem conteúdo local verificável
                ),
            ),
        )
        return base.copy(current = current)
    }

    private val extraRefs = listOf("João 17:17") // existe na TNM/nota, fora do ponto

    @Test
    fun caso2_mencaoBibliograficaPendenteNaoEhAfirmacaoFundamentada() {
        val answer = """
            O ponto 2 responde: (1) Adão e Eva escolheram desobedecer (Gên 3:6); (2) com o tempo morreram.
            Sobre João 17:17: ele não aparece no esboço deste ponto. Se quiser usá-lo, use como ponte, não como prova.
            A referência é Despertai! 12/08, mas o texto dela não está disponível — mencione-a como referência do S-34 e siga com o que você tem.
        """.trimIndent()
        val r = OratoryFidelityCheck.check(answer, spec(), extraRefs)

        // uma referência presente no S-34 sem conteúdo é PENDENTE, não inventada
        assertTrue(r.pendingSourceReferences.any { it.contains("Despertai", ignoreCase = true) })
        assertFalse(r.inventedReferences.any { it.contains("Despertai", ignoreCase = true) })
        // João 17:17 é reconhecido como fora do escopo, não como apoio do ponto
        assertTrue(r.outOfScopeReferences.any { it.contains("João 17:17") })
        assertFalse(r.inventedReferences.any { it.contains("João 17:17") })
        // menção bibliográfica sem atribuição não é afirmação fundamentada
        assertTrue(r.unsupportedAttributions.isEmpty())
        assertTrue(r.ok)
    }

    @Test
    fun caso3_atribuicaoIndevidaEhRemovidaEmProsaECard() {
        val raw = """
            Estratégia que sugiro: comece com uma pergunta sobre o ponto 1. No elo 3, leia Romanos 5:12, porque é o texto central.
            Uma ilustração possível: pense numa herança. Não foi culpa deles, mas sentem o efeito.
            <texto-do-card>PONTO 2 — COMO A VIDA ETERNA FOI PERDIDA. Adão transmitiu pecado a todos. Explica: com base em Despertai! de 12/08, que o propósito de Jeová não mudou.</texto-do-card>
        """.trimIndent()
        val original = OratoryFidelityCheck.check(raw, spec(), extraRefs)
        val cleaned = cleanOratoryResponse(raw, spec(), extraRefs)
        assertTrue(original.unsupportedAttributions.isNotEmpty())

        assertFalse(cleaned.text.contains("Romanos 5:12"))
        assertFalse(cleaned.text.contains("com base em Despertai", ignoreCase = true))
        assertTrue(cleaned.text.contains("Estratégia que sugiro"))
        assertTrue(cleaned.text.contains("herança"))
        assertTrue(cleaned.text.contains("Adão transmitiu pecado"))
        assertTrue(cleaned.report.ok)
        assertTrue(cleaned.report.unsupportedAttributions.isEmpty())
    }

    @Test
    fun promptNaoIntroduzArtefatosDeCodificacao() {
        val artifactado = "Explique%o%ponto%2%em%linguagem imples,%como%para%um%estudante%novo"
        val prompt = OratoryGeneration.buildCardPrompt(spec(), artifactado)
        assertTrue(prompt.contains(artifactado))
        assertFalse(prompt.contains("%20"))
    }
}
