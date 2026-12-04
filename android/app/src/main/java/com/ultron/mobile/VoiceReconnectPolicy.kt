package com.ultron.mobile

object VoiceReconnectPolicy {
    const val MAX_ATTEMPTS = 8
    const val MAX_DELAY_SECONDS = 30L

    fun delaySeconds(attempt: Int): Long {
        require(attempt in 1..MAX_ATTEMPTS) { "Attempt must be between 1 and $MAX_ATTEMPTS" }
        return minOf(MAX_DELAY_SECONDS, 1L shl (attempt - 1))
    }
}
