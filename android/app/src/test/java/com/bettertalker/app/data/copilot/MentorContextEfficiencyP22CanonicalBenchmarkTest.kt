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
 * MENTOR-EFFICIENCY/P2.2 — benchmark sobre memória canônica #109 (1C.2.2B0).
 * Não altera arquitetura canônica; mede recuperação/orçamento/isolamento/estado/supressão.
 */
class MentorContextEfficiencyP22CanonicalBenchmarkTest {

    private data class Row(
        val name: String,
        val totalChars: Int,
        val systemChars: Int,
        val userChars: Int,
        val decisionChars: Int,
        val included: Int,
        val omitted: Int,
        val stale: Int,
        val suppressLegacy: Boolean,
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

    private fun sectionDecision(id: String, noteId: String, sectionId: String, text: String, state: DecisionState = DecisionState.ACTIVE, link: SectionLink = SectionLink.VALID, kind: DecisionKind = DecisionKind.CONFIRMED, application: ApplicationState = ApplicationState.NOT_APPLIED, updatedAt: Long = 100L, removedAt: Long? = if (state == DecisionState.REMOVED) 100L else null) =
        DecisionRecord(id = id, noteId = noteId, scope = DecisionScope.SECTION, kind = kind, decisionState = state, sectionLink = link, applicationState = application, text = text, source = DecisionSource.EXPLICIT_USER, sectionId = sectionId, originalSectionId = sectionId, sectionTitleSnapshot = "S $sectionId", sectionRoleSnapshot = SectionRole.BODY, sectionOrderSnapshot = 1, sectionContentHashSnapshot = "h-$sectionId", originalSectionTitleSnapshot = "S $sectionId", originalSectionRoleSnapshot = SectionRole.BODY, originalSectionOrderSnapshot = 1, originalSectionContentHashSnapshot = "h-$sectionId", appliedAt = if (application != ApplicationState.NOT_APPLIED) 90L else null, appliedHash = if (application != ApplicationState.NOT_APPLIED) "h-$sectionId" else null, createdAt = 10L, updatedAt = updatedAt, removedAt = removedAt)

    private fun noteDecision(id: String, noteId: String, text: String, state: DecisionState = DecisionState.ACTIVE, kind: DecisionKind = DecisionKind.CONFIRMED, application: ApplicationState = ApplicationState.NOT_APPLIED, updatedAt: Long = 100L, removedAt: Long? = if (state == DecisionState.REMOVED) 100L else null) =
        DecisionRecord(id = id, noteId = noteId, scope = DecisionScope.NOTE, kind = kind, decisionState = state, sectionLink = SectionLink.NOT_APPLICABLE, applicationState = application, text = text, source = DecisionSource.EXPLICIT_USER, appliedAt = if (application != ApplicationState.NOT_APPLIED) 90L else null, appliedHash = if (application != ApplicationState.NOT_APPLIED) "h-note" else null, createdAt = 10L, updatedAt = updatedAt, removedAt = removedAt)

    private fun build(history: List<ChatTurn>, pack: ContextPack, memory: String?, decisionBlock: String?, lens: String, stableExtra: String?): DeepSeekPrompts = buildDeepSeekPrompts(
        message = "Desenvolva o ponto com fidelidade e aplicação prática.",
        history = history, isFirstMessage = false, pack = pack,
        blockTitle = "Ponto 1", blockMinutes = 5, blockText = "Texto do bloco. ".repeat(60),
        legacyPassages = emptyList(), structural = null, oratory = null,
        contextBlock = listOfNotNull(memory, decisionBlock, stableExtra).filter { it.isNotBlank() }.joinToString("\n\n").ifBlank { null },
        userContextBlock = lens, longText = false,
    )

    @Test
    fun canonicalMemoryBenchmark() {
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
            sectionDecision("d7", "noteA", "s2", "aplicar exemplo concreto", kind = DecisionKind.CONFIRMED, application = ApplicationState.STALE, updatedAt = 185),
        )
        val relevant = listOf("manter tom pastoral", "usar pergunta retórica na abertura")
        val leaks = listOf("SEC:decisão de outra seção", "NOTE:decisão de outra nota")
        val removed = listOf("evitar estatística sem fonte", "decisão substituída")

        val beforeMemory = renderMemoryBlock(buildRollingSummary(history, "Ponto 1"))
        val before = build(history, p, beforeMemory, null, lens, stable)

        val canonical = DecisionPromptMemory.build(
            decisions = decisions,
            noteId = "noteA",
            focusSectionId = "s2",
            wholeNote = false,
            maxChars = DecisionPromptMemory.MAX_CHAT_CHARS,
        )
        val after = build(history, p, beforeMemory, canonical.block, lens, stable)

        fun row(name: String, prompts: DeepSeekPrompts, res: DecisionPromptMemoryResult?): Row {
            val total = prompts.system + "\n\n" + prompts.user
            return Row(
                name = name,
                totalChars = total.length, systemChars = prompts.system.length, userChars = prompts.user.length,
                decisionChars = res?.characters ?: 0, included = res?.includedCount ?: 0, omitted = res?.omittedCount ?: 0,
                stale = res?.staleCount ?: 0, suppressLegacy = res?.suppressLegacyApproach ?: false,
                relevantPresent = relevant.count { total.contains(it) }, relevantTotal = relevant.size,
                hasRemoved = removed.any { total.contains(it) },
                crossNoteLeak = leaks.any { it.startsWith("NOTE:") && total.contains(it.removePrefix("NOTE:")) },
                crossSectionLeak = leaks.any { it.startsWith("SEC:") && total.contains(it.removePrefix("SEC:")) },
                hasFactual = total.contains("FONTES DE CONTEÚDO") && total.contains("Fonte factual 1"),
                hasPedagogical = total.contains("ORIENTAÇÕES DE ORATÓRIA") || total.contains("BE 1"),
            )
        }
        val beforeRow = row("antes (sem memória canônica)", before, null)
        val afterRow = row("depois (#109 canônico)", after, canonical)

        val report = buildString {
            appendLine("# MENTOR-EFFICIENCY/P2.2 — Benchmark memória canônica #109")
            appendLine()
            appendLine("| Cenário | total | tokens~ | decisionChars | included | omitted | stale | suppressLegacy | relevantes | removida | vazamento nota/seção | factual | pedagógico |")
            appendLine("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
            listOf(beforeRow, afterRow).forEach { r ->
                appendLine("| ${r.name} | ${r.totalChars} | ${r.estTokens} | ${r.decisionChars} | ${r.included} | ${r.omitted} | ${r.stale} | ${r.suppressLegacy} | ${r.relevantPresent}/${r.relevantTotal} | ${r.hasRemoved} | ${r.crossNoteLeak}/${r.crossSectionLeak} | ${r.hasFactual} | ${r.hasPedagogical} |")
            }
            appendLine()
            appendLine("- Delta total: ${afterRow.totalChars - beforeRow.totalChars} chars (~${(afterRow.totalChars - beforeRow.totalChars + 3)/4} tokens proxy).")
            appendLine("- Recuperação relevantes: ${beforeRow.relevantPresent}/${beforeRow.relevantTotal} -> ${afterRow.relevantPresent}/${afterRow.relevantTotal}.")
            appendLine("- suppressLegacyApproach: ${canonical.suppressLegacyApproach}; available=${canonical.available}.")
            appendLine("- Limitação: proxy chars/4; não consumo real; não qualidade semântica de LLM.")
        }
        File("build/reports").mkdirs()
        File("build/reports/mentor-efficiency-p22-canonical.md").writeText(report)
        println(report)

        assertEquals(0, beforeRow.relevantPresent)
        assertTrue(afterRow.relevantPresent >= 2)
        assertFalse(afterRow.hasRemoved)
        assertFalse(afterRow.crossNoteLeak)
        assertFalse(afterRow.crossSectionLeak)
        assertTrue(afterRow.hasFactual)
        assertTrue(afterRow.hasPedagogical)
        assertTrue(canonical.available)
        assertTrue(canonical.suppressLegacyApproach)
        assertEquals(1, canonical.staleCount)
    }
}
