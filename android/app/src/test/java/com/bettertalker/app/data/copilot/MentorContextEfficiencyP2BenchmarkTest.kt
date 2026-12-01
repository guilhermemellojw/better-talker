package com.bettertalker.app.data.copilot

import com.bettertalker.app.data.domain.ContextPack
import com.bettertalker.app.data.domain.EvidenceSource
import com.bettertalker.app.data.domain.SourceType
import com.bettertalker.app.data.domain.TrainingCategory
import com.bettertalker.app.domain.speech.SectionRole
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import kotlin.math.max

/**
 * MENTOR-EFFICIENCY/P2 — antes/depois, local e determinístico.
 *
 * Não modifica prompts produtivos, gates TRUST ou regras de elegibilidade.
 * Mede tamanho/composição/seleção; NÃO mede qualidade semântica de LLM.
 */
class MentorContextEfficiencyP2BenchmarkTest {

    private data class Row(
        val name: String,
        val totalChars: Int,
        val systemChars: Int,
        val userChars: Int,
        val memoryChars: Int,
        val decisionMemoryChars: Int,
        val sourcesChars: Int,
        val historyChars: Int,
        val relevantPresent: Int,
        val relevantTotal: Int,
        val hasRemoved: Boolean,
        val crossNoteLeak: Boolean,
        val crossSectionLeak: Boolean,
        val hasFactual: Boolean,
        val hasPedagogical: Boolean,
    ) { val estTokens: Int get() = (totalChars + 3) / 4 }

    private fun evidence(id: String, ref: String, text: String, type: SourceType = SourceType.CONTENT, training: TrainingCategory = TrainingCategory.UNKNOWN) =
        EvidenceSource(id = id, reference = ref, text = text, sourceType = type, publication = "pub-$id", section = "sec-$id", paragraph = 1, page = 1, trainingCategory = training)

    private fun pack(content: Int, training: Int, longText: Int = 220): ContextPack = ContextPack(
        contentSources = (1..content).map { i -> evidence("c$i", "Fonte factual $i §$i", "Texto factual ${i}. ".repeat(max(1, longText / 24))) },
        trainingSources = (1..training).map { i -> evidence("t$i", "BE $i", "Orientação pedagógica ${i}. ".repeat(max(1, longText / 32)), type = SourceType.TRAINING, training = TrainingCategory.DELIVERY) },
    )

    private fun turns(count: Int): List<ChatTurn> = (1..count).map { i ->
        val fromMe = i % 2 == 1
        val base = if (fromMe) "Usuário turno $i: preciso melhorar o ponto com aplicação prática e fidelidade às fontes."
        else "Copilot turno $i: sugiro manter a ideia central, usar um exemplo concreto e fechar com aplicação clara."
        ChatTurn(fromMe = fromMe, text = base)
    }

    private fun sectionDecision(id: String, noteId: String, sectionId: String, text: String, state: DecisionState = DecisionState.ACTIVE, link: SectionLink = SectionLink.VALID, kind: DecisionKind = DecisionKind.CONFIRMED, updatedAt: Long = 100L, removedAt: Long? = if (state == DecisionState.REMOVED) 100L else null) =
        DecisionRecord(id = id, noteId = noteId, scope = DecisionScope.SECTION, kind = kind, decisionState = state, sectionLink = link, applicationState = ApplicationState.NOT_APPLIED, text = text, source = DecisionSource.EXPLICIT_USER, sectionId = sectionId, originalSectionId = sectionId, sectionTitleSnapshot = "S $sectionId", sectionRoleSnapshot = SectionRole.BODY, sectionOrderSnapshot = 1, sectionContentHashSnapshot = "h-$sectionId", originalSectionTitleSnapshot = "S $sectionId", originalSectionRoleSnapshot = SectionRole.BODY, originalSectionOrderSnapshot = 1, originalSectionContentHashSnapshot = "h-$sectionId", createdAt = 10L, updatedAt = updatedAt, removedAt = removedAt)

    private fun noteDecision(id: String, noteId: String, text: String, state: DecisionState = DecisionState.ACTIVE, kind: DecisionKind = DecisionKind.CONFIRMED, updatedAt: Long = 100L, removedAt: Long? = if (state == DecisionState.REMOVED) 100L else null) =
        DecisionRecord(id = id, noteId = noteId, scope = DecisionScope.NOTE, kind = kind, decisionState = state, sectionLink = SectionLink.NOT_APPLICABLE, applicationState = ApplicationState.NOT_APPLIED, text = text, source = DecisionSource.EXPLICIT_USER, createdAt = 10L, updatedAt = updatedAt, removedAt = removedAt)

    private fun build(
        history: List<ChatTurn>,
        pack: ContextPack,
        memory: String?,
        decisionMemory: String?,
        lens: String,
        stableExtra: String?,
    ): DeepSeekPrompts = buildDeepSeekPrompts(
        message = "Desenvolva o ponto com fidelidade e aplicação prática.",
        history = history, isFirstMessage = false, pack = pack,
        blockTitle = "Ponto 1", blockMinutes = 5, blockText = "Texto do bloco. ".repeat(60),
        legacyPassages = emptyList(), structural = null, oratory = null,
        contextBlock = listOfNotNull(memory, decisionMemory, stableExtra).filter { it.isNotBlank() }.joinToString("\n\n").ifBlank { null },
        userContextBlock = lens, longText = false,
    )

    private fun row(name: String, prompts: DeepSeekPrompts, memory: String?, decisionMemory: String?, pack: ContextPack, history: List<ChatTurn>, relevant: List<String>, leaks: List<String>, removed: List<String>): Row {
        val total = prompts.system + "\n\n" + prompts.user
        return Row(
            name = name,
            totalChars = total.length, systemChars = prompts.system.length, userChars = prompts.user.length,
            memoryChars = memory.orEmpty().length, decisionMemoryChars = decisionMemory.orEmpty().length,
            sourcesChars = serializePackStable(pack).length, historyChars = recentHistory(history).length,
            relevantPresent = relevant.count { total.contains(it) }, relevantTotal = relevant.size,
            hasRemoved = removed.any { total.contains(it) },
            crossNoteLeak = leaks.any { it.startsWith("NOTE:") && total.contains(it.removePrefix("NOTE:")) },
            crossSectionLeak = leaks.any { it.startsWith("SEC:") && total.contains(it.removePrefix("SEC:")) },
            hasFactual = total.contains("FONTES DE CONTEÚDO") && total.contains("Fonte factual 1"),
            hasPedagogical = total.contains("ORIENTAÇÕES DE ORATÓRIA") || total.contains("BE 1"),
        )
    }

    @Test
    fun beforeAfterSelectiveDecisionMemory() {
        val history = turns(30)
        val lens = buildNoteLensBlock("Discurso sintético", listOf(NoteLensSection("s1", "Introdução", 3), NoteLensSection("s2", "Ponto 1", 5)), focusId = "s2", whole = false)
        val p = pack(6, 3, 260)
        val stable = "Dossiê sintético do ponto. ".repeat(40)

        val decisions = listOf(
            noteDecision("d1", "noteA", "manter tom pastoral", updatedAt = 200),
            sectionDecision("d2", "noteA", "s2", "usar pergunta retórica na abertura", updatedAt = 190),
            sectionDecision("d3", "noteA", "s2", "evitar estatística sem fonte", state = DecisionState.REMOVED, updatedAt = 180),
            sectionDecision("d4", "noteA", "s2", "decisão substituída", state = DecisionState.SUPERSEDED, updatedAt = 170),
            sectionDecision("d5", "noteA", "s1", "decisão de outra seção", updatedAt = 160),
            noteDecision("d6", "noteB", "decisão de outra nota", updatedAt = 150),
        )
        val relevant = listOf("manter tom pastoral", "usar pergunta retórica na abertura")
        val leaks = listOf("SEC:decisão de outra seção", "NOTE:decisão de outra nota")
        val removed = listOf("evitar estatística sem fonte", "decisão substituída")

        // ANTES: comportamento produtivo atual - apenas RollingSummary do histórico.
        // As decisões confirmadas existem no DecisionMemory (domínio), mas não são
        // injetadas no prompt produtivo. RollingSummary não as conhece porque não
        // estão nos turnos de chat; logo 0/2 relevantes recuperadas.
        val beforeMemory = renderMemoryBlock(buildRollingSummary(history, "Ponto 1"))
        val before = build(history, p, beforeMemory, null, lens, stable)
        val beforeRow = row("antes (produtivo atual)", before, beforeMemory, null, p, history, relevant, leaks, removed)

        // DEPOIS: aditivo e seguro - inclui seleção seletiva de DecisionMemory elegível,
        // filtrada por noteId/sectionId e isEligibleForPromptMemory(), com orçamento.
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "noteA", "s2", wholeNote = false, budgetChars = 300)
        val afterDecisionMemory = DecisionPromptMemory.renderBlock(selected)
        val after = build(history, p, beforeMemory, afterDecisionMemory, lens, stable)
        val afterRow = row("depois (P2 seletivo)", after, beforeMemory, afterDecisionMemory, p, history, relevant, leaks, removed)

        val report = buildString {
            appendLine("# MENTOR-EFFICIENCY/P2 — Antes/Depois")
            appendLine()
            appendLine("## Esclarecimento do 0/2 do P1")
            appendLine("- O P1 comparou a estratégia produtiva atual (RollingSummary derivado do histórico de chat) com uma estratégia seletiva que injetava DecisionRecords elegíveis.")
            appendLine("- As 2 decisões relevantes existiam como DecisionRecord no domínio, mas **não estavam nos turnos de chat** e **não eram consultadas/injetadas pelo caminho produtivo**.")
            appendLine("- Portanto, 0/2 no braço 'atual' reflete um **gap produtivo real** (DecisionMemory elegível não integrado ao prompt), não apenas artefato de benchmark. O benchmark modelou o comportamento produtivo fielmente.")
            appendLine("- `DecisionRecord.isEligibleForPromptMemory()` existe no domínio, mas o código declarava que não integrava prompts nesta fase.")
            appendLine()
            appendLine("## Comparativo antes/depois")
            appendLine("| Cenário | total | tokens~ | system | user | memory | decisionMemory | sources | history | relevantes | removida | vazamento nota/seção | factual | pedagógico |")
            appendLine("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
            listOf(beforeRow, afterRow).forEach { r ->
                appendLine("| ${r.name} | ${r.totalChars} | ${r.estTokens} | ${r.systemChars} | ${r.userChars} | ${r.memoryChars} | ${r.decisionMemoryChars} | ${r.sourcesChars} | ${r.historyChars} | ${r.relevantPresent}/${r.relevantTotal} | ${r.hasRemoved} | ${r.crossNoteLeak}/${r.crossSectionLeak} | ${r.hasFactual} | ${r.hasPedagogical} |")
            }
            appendLine()
            val delta = afterRow.totalChars - beforeRow.totalChars
            appendLine("## Delta")
            appendLine("- Delta total: ${delta} chars (~${(delta+3)/4} tokens proxy).")
            appendLine("- Recuperação de decisões relevantes: ${beforeRow.relevantPresent}/${beforeRow.relevantTotal} -> ${afterRow.relevantPresent}/${afterRow.relevantTotal}.")
            appendLine("- Isolamento/removidas/factual/pedagógico preservados: ${!afterRow.hasRemoved && !afterRow.crossNoteLeak && !afterRow.crossSectionLeak && afterRow.hasFactual && afterRow.hasPedagogical}.")
            appendLine()
            appendLine("## Block metrics (depois)")
            val metrics = PromptBlockMetrics.fromAssembled(
                system = after.system, user = after.user,
                memory = beforeMemory, decisionMemory = afterDecisionMemory,
                sources = serializePackStable(p), history = recentHistory(history),
                noteLens = lens, blockText = "Texto do bloco. ".repeat(60),
            )
            appendLine("```")
            appendLine(metrics.summary())
            appendLine("```")
            appendLine()
            appendLine("## Limitações")
            appendLine("- `chars/4` é proxy; não é consumo real do provedor/modelo.")
            appendLine("- Não mede qualidade semântica de LLM.")
            appendLine("- O incremento adiciona contexto pequeno e elegível; não trunca instruções essenciais nem altera elegibilidade.")
        }
        File("build/reports").mkdirs()
        File("build/reports/mentor-efficiency-p2-before-after.md").writeText(report)
        println(report)

        assertEquals(0, beforeRow.relevantPresent)
        assertEquals(2, afterRow.relevantPresent)
        assertFalse(afterRow.hasRemoved)
        assertFalse(afterRow.crossNoteLeak)
        assertFalse(afterRow.crossSectionLeak)
        assertTrue(afterRow.hasFactual)
        assertTrue(afterRow.hasPedagogical)
        assertTrue(afterRow.decisionMemoryChars > 0)
        // Aditivo e pequeno: não deve inflar descontroladamente
        assertTrue(afterRow.totalChars - beforeRow.totalChars < 600)
    }
}
