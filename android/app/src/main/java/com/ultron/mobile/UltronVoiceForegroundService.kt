package com.ultron.mobile

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Build
import android.os.IBinder
import android.os.Handler
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class UltronVoiceForegroundService : Service() {
    companion object {
        const val ACTION_START = "com.ultron.mobile.action.START_VOICE"
        const val ACTION_STOP = "com.ultron.mobile.action.STOP_VOICE"
        private const val CHANNEL_ID = "ultron_voice_session"
        private const val NOTIFICATION_ID = 4101
    }

    private lateinit var connectivityManager: ConnectivityManager
    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onLost(network: Network) {
            if (sessionEstablished && !stopRequested) mainHandler.post {
                scheduleReconnect("Internet connection lost")
            }
        }
        override fun onAvailable(network: Network) {
            if (reconnectAttempts > 0 && !stopRequested) mainHandler.post {
                if (!connecting) {
                    mainHandler.removeCallbacks(reconnectRunnable)
                    reconnectScheduled = false
                    reconnectRunnable.run()
                }
            }
        }
        override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) {
            if (capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                reconnectAttempts > 0 && !stopRequested) mainHandler.post {
                if (!connecting) {
                    mainHandler.removeCallbacks(reconnectRunnable)
                    reconnectScheduled = false
                    reconnectRunnable.run()
                }
            }
        }
    }
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var tokenStore: SecureTokenStore
    private lateinit var api: UltronApiClient
    private var voice: UltronVoiceClient? = null
    private var connecting = false
    private var stopRequested = false
    private var reconnectAttempts = 0
    private var reconnectScheduled = false
    private var sessionEstablished = false
    private val mainHandler = Handler(Looper.getMainLooper())
    private val reconnectRunnable = Runnable {
        reconnectScheduled = false
        val oldClient = voice
        if (oldClient == null) startVoice() else {
            voice = null
            oldClient.stop { if (!stopRequested) startVoice() }
        }
    }

    override fun onCreate() {
        super.onCreate()
        tokenStore = SecureTokenStore(this)
        api = UltronApiClient()
        connectivityManager = getSystemService(ConnectivityManager::class.java)
        try { connectivityManager.registerDefaultNetworkCallback(networkCallback) } catch (_: Exception) { }
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> requestStop()
            else -> {
                reconnectAttempts = 0
                startVoice()
            }
        }
        return START_NOT_STICKY
    }

    private fun startVoice() {
        if (connecting || voice != null || stopRequested) return
        mainHandler.removeCallbacks(reconnectRunnable)
        reconnectScheduled = false
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED) {
            stopSelf()
            return
        }
        connecting = true
        showForeground("Starting secure voice session…")
        serviceScope.launch {
            try {
                val baseUrl = getSharedPreferences("ultron_app_settings", MODE_PRIVATE)
                    .getString("server_url", null)
                    ?.trim()
                    ?.takeIf { it.isNotEmpty() }
                    ?: error("Server URL is not configured")
                val savedTokens = tokenStore.load() ?: error("Owner sign-in is required")
                val refreshed = withContext(Dispatchers.IO) {
                    api.refresh(baseUrl, savedTokens.refreshToken)
                }
                if (stopRequested) {
                    connecting = false
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                    return@launch
                }
                tokenStore.save(refreshed)
                val client = UltronVoiceClient(this@UltronVoiceForegroundService, api) { message ->
                    onVoiceStatus(message)
                }
                voice = client
                client.start(baseUrl, refreshed.accessToken)
            } catch (error: Exception) {
                connecting = false
                val message = error.message.orEmpty()
                if (message.contains("(401)") || message.contains("(403)") || message.contains("Owner sign-in is required")) {
                    updateNotification("Sign in again to restore ULTRON voice")
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                } else scheduleReconnect("Server connection interrupted")
            }
        }
    }

    private fun onVoiceStatus(message: String) {
        mainHandler.post {
            updateNotification(message)
            when {
                message.startsWith("ULTRON voice connected") -> {
                    connecting = false
                    sessionEstablished = true
                    reconnectAttempts = 0
                    mainHandler.removeCallbacks(reconnectRunnable)
                    reconnectScheduled = false
                    if (stopRequested) stopVoice()
                }
                message.startsWith("Voice connection: connected") || message.startsWith("Voice connection: completed") -> {
                    sessionEstablished = true
                    reconnectAttempts = 0
                    mainHandler.removeCallbacks(reconnectRunnable)
                    reconnectScheduled = false
                }
                message.startsWith("Voice connection: disconnected") || message.startsWith("Voice connection: failed") || message.startsWith("Voice connection failed") -> {
                    connecting = false
                    if (!stopRequested) scheduleReconnect("Voice network interrupted")
                }
            }
        }
    }

    private fun scheduleReconnect(reason: String) {
        if (stopRequested || reconnectScheduled) return
        if (reconnectAttempts >= VoiceReconnectPolicy.MAX_ATTEMPTS) {
            updateNotification("Voice reconnect paused. Open ULTRON and tap Start voice.")
            voice?.stop()
            voice = null
            sessionEstablished = false
            return
        }
        reconnectAttempts += 1
        val delaySeconds = VoiceReconnectPolicy.delaySeconds(reconnectAttempts)
        reconnectScheduled = true
        updateNotification("$reason · retry $reconnectAttempts/${VoiceReconnectPolicy.MAX_ATTEMPTS} in $delaySeconds s")
        mainHandler.postDelayed(reconnectRunnable, delaySeconds * 1000L)
    }

    private fun requestStop() {
        stopRequested = true
        mainHandler.removeCallbacks(reconnectRunnable)
        reconnectScheduled = false
        if (connecting) {
            stopRequested = true
            updateNotification("Stopping after connection setup completes…")
            return
        }
        stopVoice()
    }

    private fun stopVoice() {
        mainHandler.removeCallbacks(reconnectRunnable)
        reconnectScheduled = false
        sessionEstablished = false
        val client = voice
        if (client == null) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }
        voice = null
        client.stop {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "ULTRON voice session",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Visible status while ULTRON is using the microphone"
                setShowBadge(false)
            }
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun notification(text: String): Notification {
        val stopIntent = Intent(this, UltronVoiceForegroundService::class.java).apply {
            action = ACTION_STOP
        }
        val stopPendingIntent = PendingIntent.getService(
            this,
            4102,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val openIntent = Intent(this, MainActivity::class.java)
        val openPendingIntent = PendingIntent.getActivity(
            this,
            4103,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("ULTRON voice")
            .setContentText(text)
            .setContentIntent(openPendingIntent)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(android.R.drawable.ic_media_pause, "Stop", stopPendingIntent)
            .build()
    }

    private fun showForeground(text: String) {
        val current = notification(text)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                current,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            )
        } else {
            startForeground(NOTIFICATION_ID, current)
        }
    }

    private fun updateNotification(text: String) {
        val manager = getSystemService(NotificationManager::class.java)
        manager.notify(NOTIFICATION_ID, notification(text))
    }

    override fun onDestroy() {
        mainHandler.removeCallbacks(reconnectRunnable)
        try { connectivityManager.unregisterNetworkCallback(networkCallback) } catch (_: Exception) { }
        voice?.stop()
        voice = null
        serviceScope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
