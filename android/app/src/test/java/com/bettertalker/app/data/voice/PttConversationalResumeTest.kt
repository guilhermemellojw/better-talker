package com.bettertalker.app.data.voice

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PttConversationalResumeTest {

    @Test
    fun resumesOnlyWhenConversationalWalkieIdleAndTtsStopped() {
        assertTrue(
            shouldAutoResumeConversationalTurn(
                conversational = true,
                walkieActive = true,
                pttState = PttState.Idle,
                ttsSpeaking = false,
            )
        )
    }

    @Test
    fun doesNotResumeWhenNotConversational() {
        assertFalse(
            shouldAutoResumeConversationalTurn(
                conversational = false,
                walkieActive = true,
                pttState = PttState.Idle,
                ttsSpeaking = false,
            )
        )
    }

    @Test
    fun doesNotResumeOutsideWalkie() {
        assertFalse(
            shouldAutoResumeConversationalTurn(
                conversational = true,
                walkieActive = false,
                pttState = PttState.Idle,
                ttsSpeaking = false,
            )
        )
    }

    @Test
    fun doesNotResumeWhenPttNotIdle() {
        assertFalse(
            shouldAutoResumeConversationalTurn(
                conversational = true,
                walkieActive = true,
                pttState = PttState.Listening,
                ttsSpeaking = false,
            )
        )
    }

    @Test
    fun doesNotResumeWhileTtsSpeaking() {
        assertFalse(
            shouldAutoResumeConversationalTurn(
                conversational = true,
                walkieActive = true,
                pttState = PttState.Idle,
                ttsSpeaking = true,
            )
        )
    }
}
