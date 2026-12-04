package com.ultron.mobile

data class WakeWordConfig(
    val enabledByOwner: Boolean = false,
    val phrase: String = "ULTRON",
    val minimumConfidence: Float = 0.75f,
    val cooldownMillis: Long = 5_000L
) {
    init {
        require(phrase.isNotBlank() && phrase.length <= 64)
        require(minimumConfidence in 0.0f..1.0f)
        require(cooldownMillis in 0L..300_000L)
    }
}

/**
 * A fail-closed gate between a local detector and any action that opens a Live
 * microphone session. This class does not capture audio or perform recognition.
 */
class WakeWordGate(config: WakeWordConfig = WakeWordConfig()) {
    @Volatile
    private var enabled = config.enabledByOwner
    private val phrase = config.phrase.trim()
    private val threshold = config.minimumConfidence
    private val cooldown = config.cooldownMillis
    private var lastTriggerElapsedMillis: Long? = null

    @Synchronized
    fun setEnabledByOwner(value: Boolean) {
        enabled = value
        if (!value) lastTriggerElapsedMillis = null
    }

    fun isEnabledByOwner(): Boolean = enabled

    @Synchronized
    fun acceptDetection(
        detectedPhrase: String,
        confidence: Float,
        elapsedRealtimeMillis: Long
    ): Boolean {
        if (!enabled) return false
        if (detectedPhrase.trim().equals(phrase, ignoreCase = true).not()) return false
        if (!confidence.isFinite() || confidence < threshold || confidence > 1.0f) return false
        if (elapsedRealtimeMillis < 0L) return false

        val previous = lastTriggerElapsedMillis
        if (previous != null) {
            if (elapsedRealtimeMillis < previous) return false
            if (elapsedRealtimeMillis - previous < cooldown) return false
        }

        lastTriggerElapsedMillis = elapsedRealtimeMillis
        return true
    }
}
