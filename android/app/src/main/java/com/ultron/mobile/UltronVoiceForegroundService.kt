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

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var tokenStore: SecureTokenStore
    private lateinit var api: UltronApiClient
    private var voice: UltronVoiceClient? = null
    private var connecting = false
    private var stopRequested = false
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onCreate() {
        super.onCreate()
        tokenStore = SecureTokenStore(this)
        api = UltronApiClient()
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> requestStop()
            else -> startVoice()
        }
        return START_NOT_STICKY
    }

    private fun startVoice() {
        if (connecting || voice != null) return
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
            } catch (_: Exception) {
                connecting = false
                updateNotification("Sign in again or check the server connection")
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }
    }

    private fun onVoiceStatus(message: String) {
        mainHandler.post {
            updateNotification(message)
            when {
                message.startsWith("ULTRON voice connected") -> {
                    connecting = false
                    if (stopRequested) stopVoice()
                }
                message.startsWith("Voice connection failed") -> {
                    connecting = false
                    voice = null
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                }
            }
        }
    }

    private fun requestStop() {
        if (connecting) {
            stopRequested = true
            updateNotification("Stopping after connection setup completes…")
            return
        }
        stopVoice()
    }

    private fun stopVoice() {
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
        voice?.stop()
        voice = null
        serviceScope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
