package com.ultron.mobile

import android.Manifest
import android.content.Intent
import android.os.Bundle
import android.os.Build
import android.text.InputType
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    private lateinit var tokenStore: SecureTokenStore
    private lateinit var api: UltronApiClient
    private lateinit var serverField: EditText
    private lateinit var usernameField: EditText
    private lateinit var passwordField: EditText
    private lateinit var statusText: TextView
    private var tokens: OwnerTokens? = null
    private val settings by lazy { getSharedPreferences("ultron_app_settings", MODE_PRIVATE) }

    private val microphonePermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) requestNotificationPermissionOrStart()
        else showStatus("Microphone permission is required for a voice session.")
    }

    private val notificationPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {
        startVoiceService()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        tokenStore = SecureTokenStore(this)
        api = UltronApiClient()
        tokens = tokenStore.load()
        buildScreen()
    }

    private fun buildScreen() {
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(36, 48, 36, 36)
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        }
        val title = TextView(this).apply {
            text = "ULTRON"
            textSize = 30f
        }
        statusText = TextView(this).apply {
            text = if (tokens == null) "Sign in to your ULTRON server." else "Owner session available."
            textSize = 16f
        }
        serverField = EditText(this).apply {
            hint = "ULTRON server URL (https://...)"
            setSingleLine(true)
            setText(settings.getString("server_url", ""))
        }
        usernameField = EditText(this).apply {
            hint = "Owner username"
            setSingleLine(true)
            setText(settings.getString("owner_username", ""))
        }
        passwordField = EditText(this).apply {
            hint = "Owner password"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setSingleLine(true)
        }
        val login = Button(this).apply {
            text = "Sign in"
            setOnClickListener { login() }
        }
        val start = Button(this).apply {
            text = "Start voice"
            setOnClickListener {
                if (tokens == null) showStatus("Sign in first.")
                else microphonePermission.launch(Manifest.permission.RECORD_AUDIO)
            }
        }
        val stop = Button(this).apply {
            text = "End voice"
            setOnClickListener { stopVoiceService() }
        }
        val logout = Button(this).apply {
            text = "Sign out"
            setOnClickListener {
                stopVoiceService()
                tokenStore.clear()
                tokens = null
                showStatus("Signed out.")
            }
        }
        layout.addView(title)
        layout.addView(statusText)
        layout.addView(serverField)
        layout.addView(usernameField)
        layout.addView(passwordField)
        layout.addView(login)
        layout.addView(start)
        layout.addView(stop)
        layout.addView(logout)
        setContentView(layout)
    }

    private fun login() {
        val baseUrl = serverField.text.toString().trim()
        val username = usernameField.text.toString().trim()
        val password = passwordField.text.toString()
        if (baseUrl.isBlank() || username.isBlank() || password.isBlank()) {
            showStatus("Enter the server URL, username, and password.")
            return
        }
        showStatus("Signing in…")
        lifecycleScope.launch {
            try {
                val result = withContext(Dispatchers.IO) { api.login(baseUrl, username, password) }
                tokenStore.save(result)
                settings.edit()
                    .putString("server_url", baseUrl)
                    .putString("owner_username", username)
                    .apply()
                tokens = result
                passwordField.text.clear()
                showStatus("Signed in. Tap Start voice when ready.")
            } catch (error: Exception) {
                showStatus("Sign-in failed: ${error.message ?: "server unavailable"}")
            }
        }
    }

    private fun startVoice() {
        if (tokens == null || tokenStore.load() == null) {
            showStatus("Sign in first.")
            return
        }
        val baseUrl = serverField.text.toString().trim()
        if (baseUrl.isBlank()) {
            showStatus("Enter your ULTRON server URL.")
            return
        }
        settings.edit().putString("server_url", baseUrl).apply()
        showStatus("Starting visible microphone service…")
        val intent = Intent(this, UltronVoiceForegroundService::class.java).apply {
            action = UltronVoiceForegroundService.ACTION_START
        }
        ContextCompat.startForegroundService(this, intent)
    }

    private fun requestNotificationPermissionOrStart() {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            android.content.pm.PackageManager.PERMISSION_GRANTED) {
            notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            startVoice()
        }
    }

    private fun startVoiceService() {
        startVoice()
    }

    private fun stopVoiceService() {
        val intent = Intent(this, UltronVoiceForegroundService::class.java).apply {
            action = UltronVoiceForegroundService.ACTION_STOP
        }
        startService(intent)
        showStatus("Voice stop requested.")
    }

    private fun showStatus(message: String) {
        statusText.text = message
    }

    override fun onDestroy() {
        super.onDestroy()
    }
}
