package com.bettertalker.app.data.copilot

import com.bettertalker.app.domain.speech.SectionRole
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import kotlin.coroutines.cancellation.CancellationException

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
    fun nullOrIncompatibleFocusDoesNotAssumeWholeNote() {
        val decisions = listOf(
            noteDecision("n1", "noteA", "nota", updatedAt = 300),
            sectionDecision("s1", "noteA", "sec1", "sec1", updatedAt = 290),
            sectionDecision("s2", "noteA", "sec2", "sec2", updatedAt = 280),
        )
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "noteA", sectionId = null, wholeNote = false)
        assertEquals(listOf("n1"), selected.map { it.id }) // sem vazamento de seção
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
        assertEquals(setOf("n1", "s1", "s2"), selected.map { it.id }.toSet())
    }

    @Test
    fun effectiveBudgetIncludesHeaderAndNeverExceedsBudget() {
        val decisions = (1..10).map { i ->
            noteDecision("d$i", "n", "decisão $i sobre o ponto", updatedAt = 100L + i)
        }
        val budget = 220
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "n", null, wholeNote = true, budgetChars = budget)
        val rendered = DecisionPromptMemory.renderBlock(selected)
        if (rendered != null) assertTrue("rendered=${rendered.length} budget=$budget", rendered.length <= budget)
        assertTrue(selected.size < decisions.size)
    }

    @Test
    fun tooSmallBudgetReturnsEmptyNotPartialHeader() {
        val decisions = listOf(noteDecision("d1", "n", "decisão", updatedAt = 100L))
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "n", null, wholeNote = true, budgetChars = 40)
        assertTrue(selected.isEmpty())
        assertNull(DecisionPromptMemory.renderBlock(selected))
    }

    @Test
    fun dedupeConservativeByScopeSectionNormalizedText() {
        val decisions = listOf(
            noteDecision("d1", "n", "  Manter  tom pastoral  ", updatedAt = 100L),
            noteDecision("d2", "n", "manter tom pastoral", updatedAt = 200L),
        )
        val selected = DecisionPromptMemory.selectForPrompt(decisions, "n", null, wholeNote = true)
        assertEquals(listOf("d2"), selected.map { it.id }) // mais recente
    }

    @Test
    fun loadPreservesCancellationException() {
        try {
            runBlocking {
                loadSelectiveDecisionPromptMemory("n", "s", wholeNote = false) {
                    throw CancellationException("cancelled")
                }
            }
            fail("expected CancellationException")
        } catch (_: CancellationException) {
            // ok
        }
    }

    @Test
    fun loadFailureIsFailOpen() = runBlocking {
        val block = loadSelectiveDecisionPromptMemory("n", "s", wholeNote = false) {
            error("db down")
        }
        assertNull(block)
    }

    @Test
    fun renderBlockIsNullWhenEmpty() {
        assertNull(DecisionPromptMemory.renderBlock(emptyList()))
    }
}
