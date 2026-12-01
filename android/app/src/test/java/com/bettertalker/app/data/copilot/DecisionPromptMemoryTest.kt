package com.bettertalker.app.data.copilot

import com.bettertalker.app.domain.speech.SectionRole
import org.junit.Assert.*
import org.junit.Test

class DecisionPromptMemoryTest {

    private fun sectionDecision(
        id: String, noteId: String, sectionId: String, text: String,
        state: DecisionState = DecisionState.ACTIVE,
        link: SectionLink = SectionLink.VALID,
        kind: DecisionKind = DecisionKind.CONFIRMED,
        updatedAt: Long = 100L,
        removedAt: Long? = if (state == DecisionState.REMOVED) 100L else null,
        candidateSectionId: String? = null,
    ) = DecisionRecord(
        id = id, noteId = noteId, scope = DecisionScope.SECTION, kind = kind,
        decisionState = state, sectionLink = link, applicationState = ApplicationState.NOT_APPLIED,
        text = text, source = DecisionSource.EXPLICIT_USER,
        sectionId = sectionId, originalSectionId = sectionId,
        candidateSectionId = candidateSectionId,
        sectionTitleSnapshot = "S", sectionRoleSnapshot = SectionRole.BODY,
        sectionOrderSnapshot = 1, sectionContentHashSnapshot = "h-$sectionId",
        originalSectionTitleSnapshot = "S", originalSectionRoleSnapshot = SectionRole.BODY,
        originalSectionOrderSnapshot = 1, originalSectionContentHashSnapshot = "h-$sectionId",
        createdAt = 10L, updatedAt = updatedAt, removedAt = removedAt,
    )

    private fun noteDecision(
        id: String, noteId: String, text: String,
        state: DecisionState = DecisionState.ACTIVE,
        kind: DecisionKind = DecisionKind.CONFIRMED,
        updatedAt: Long = 100L,
        removedAt: Long? = if (state == DecisionState.REMOVED) 100L else null,
    ) = DecisionRecord(
        id = id, noteId = noteId, scope = DecisionScope.NOTE, kind = kind,
        decisionState = state, sectionLink = SectionLink.NOT_APPLICABLE,
        applicationState = ApplicationState.NOT_APPLIED, text = text,
        source = DecisionSource.EXPLICIT_USER,
        createdAt = 10L, updatedAt = updatedAt, removedAt = removedAt,
    )

    @Test
    fun selectsEligibleDecisionsForNoteAndSection() {
        val decisions = listOf(
            noteDecision("n1", "noteA", "manter tom pastoral", updatedAt = 300),
            sectionDecision("s1", "noteA", "sec1", "usar pergunta retórica", updatedAt = 290),
            sectionDecision("s2", "noteA", "sec2", "outra seção", updatedAt = 280),
            noteDecision("nB", "noteB", "outra nota", updatedAt = 270),
        )
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "noteA", "sec1", wholeNote = false)
        assertEquals(listOf("n1", "s1"), selected.map { it.id })
    }

    @Test
    fun excludesRemovedSupersededOrphanedAndPending() {
        val decisions = listOf(
            sectionDecision("a", "n", "s", "ok"),
            sectionDecision("b", "n", "s", "removida", state = DecisionState.REMOVED),
            sectionDecision("c", "n", "s", "substituída", state = DecisionState.SUPERSEDED),
            sectionDecision("d", "n", "s", "órfã", link = SectionLink.ORPHANED),
            sectionDecision("e", "n", "s", "pendente", link = SectionLink.PENDING_RECONFIRMATION, candidateSectionId = "s2"),
        )
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "n", "s", wholeNote = false)
        assertEquals(listOf("a"), selected.map { it.id })
        val block = DecisionPromptMemory.renderBlock(selected).orEmpty()
        assertFalse(block.contains("removida"))
        assertFalse(block.contains("substituída"))
        assertFalse(block.contains("órfã"))
        assertFalse(block.contains("pendente"))
    }

    @Test
    fun wholeNoteIncludesAllSectionsButNoCrossNoteLeak() {
        val decisions = listOf(
            noteDecision("n1", "noteA", "nota"),
            sectionDecision("s1", "noteA", "sec1", "sec1"),
            sectionDecision("s2", "noteA", "sec2", "sec2"),
            sectionDecision("x", "noteB", "sec1", "outra nota"),
        )
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "noteA", null, wholeNote = true)
        assertEquals(listOf("n1", "s1", "s2"), selected.map { it.id }.sorted())
    }

    @Test
    fun budgetLimitsSelectionButKeepsAtLeastOne() {
        val decisions = (1..10).map { i ->
            noteDecision("d$i", "n", "decisão $i", updatedAt = 100L + i)
        }
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "n", null, wholeNote = true, budgetChars = 60)
        assertTrue(selected.isNotEmpty())
        assertTrue(selected.size < decisions.size)
        // first item always allowed; subsequent respect budget
        assertTrue(selected.size <= 3)
    }

    @Test
    fun renderBlockIsNullWhenEmpty() {
        assertNull(DecisionPromptMemory.renderBlock(emptyList()))
    }
}
