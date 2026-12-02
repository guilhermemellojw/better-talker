package com.bettertalker.app.data.copilot

import org.junit.Assert.*
import org.junit.Test

class PromptBlockMetricsTest {
    @Test
    fun measuresBlocksFromAssembledStrings() {
        val m = PromptBlockMetrics.fromAssembled(
            system = "sys",
            user = "user",
            memory = "mem",
            decisionMemory = "decisions",
            history = "hist",
        )
        assertEquals(3, m.systemChars)
        assertEquals(4, m.userChars)
        assertEquals(7, m.totalChars)
        assertEquals(3, m.blocks["memory"])
        assertEquals(9, m.blocks["decisionMemory"])
        assertEquals(4, m.blocks["history"])
        assertTrue(m.summary().contains("decisionMemory=9"))
    }

    @Test
    fun emptyBlocksAreOmittedFromSummary() {
        val m = PromptBlockMetrics.fromAssembled(system = "s", user = "u")
        assertFalse(m.summary().contains("memory="))
        assertTrue(m.summary().contains("total=2"))
    }
}
