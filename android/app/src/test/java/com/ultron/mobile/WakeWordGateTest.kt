package com.ultron.mobile

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeWordGateTest {
    @Test
    fun disabledByDefaultAndOwnerOptInRequired() {
        val gate = WakeWordGate()
        assertFalse(gate.isEnabledByOwner())
        assertFalse(gate.acceptDetection("ULTRON", 0.99f, 1_000L))
        gate.setEnabledByOwner(true)
        assertTrue(gate.acceptDetection("ULTRON", 0.99f, 1_000L))
    }

    @Test
    fun onlyConfiguredPhraseAndConfidenceCanTrigger() {
        val gate = WakeWordGate(WakeWordConfig(enabledByOwner = true))
        assertFalse(gate.acceptDetection("JARVIS", 0.99f, 1_000L))
        assertFalse(gate.acceptDetection("ULTRON", 0.74f, 2_000L))
        assertTrue(gate.acceptDetection("ultron", 0.75f, 3_000L))
    }

    @Test
    fun cooldownPreventsRepeatedTriggers() {
        val gate = WakeWordGate(WakeWordConfig(enabledByOwner = true, cooldownMillis = 5_000L))
        assertTrue(gate.acceptDetection("ULTRON", 0.9f, 10_000L))
        assertFalse(gate.acceptDetection("ULTRON", 0.9f, 14_999L))
        assertTrue(gate.acceptDetection("ULTRON", 0.9f, 15_000L))
    }

    @Test
    fun disableImmediatelyBlocksAndResetsGate() {
        val gate = WakeWordGate(WakeWordConfig(enabledByOwner = true))
        assertTrue(gate.acceptDetection("ULTRON", 0.9f, 1_000L))
        gate.setEnabledByOwner(false)
        assertFalse(gate.acceptDetection("ULTRON", 0.9f, 7_000L))
        gate.setEnabledByOwner(true)
        assertTrue(gate.acceptDetection("ULTRON", 0.9f, 7_000L))
    }

    @Test
    fun invalidScoresAndNonMonotonicTimeAreRejected() {
        val gate = WakeWordGate(WakeWordConfig(enabledByOwner = true))
        assertFalse(gate.acceptDetection("ULTRON", Float.NaN, 1_000L))
        assertFalse(gate.acceptDetection("ULTRON", Float.POSITIVE_INFINITY, 1_000L))
        assertTrue(gate.acceptDetection("ULTRON", 0.9f, 2_000L))
        assertFalse(gate.acceptDetection("ULTRON", 0.9f, 1_999L))
    }
}
