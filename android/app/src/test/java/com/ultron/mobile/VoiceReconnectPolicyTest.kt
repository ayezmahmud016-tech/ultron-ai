package com.ultron.mobile

import org.junit.Assert.assertEquals
import org.junit.Test

class VoiceReconnectPolicyTest {
    @Test fun retriesUseExponentialBackoffAndCapAtThirtySeconds() {
        assertEquals(1L, VoiceReconnectPolicy.delaySeconds(1))
        assertEquals(2L, VoiceReconnectPolicy.delaySeconds(2))
        assertEquals(4L, VoiceReconnectPolicy.delaySeconds(3))
        assertEquals(8L, VoiceReconnectPolicy.delaySeconds(4))
        assertEquals(16L, VoiceReconnectPolicy.delaySeconds(5))
        assertEquals(30L, VoiceReconnectPolicy.delaySeconds(6))
        assertEquals(30L, VoiceReconnectPolicy.delaySeconds(8))
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsAttemptZero() {
        VoiceReconnectPolicy.delaySeconds(0)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsAttemptBeyondLimit() {
        VoiceReconnectPolicy.delaySeconds(9)
    }
}
