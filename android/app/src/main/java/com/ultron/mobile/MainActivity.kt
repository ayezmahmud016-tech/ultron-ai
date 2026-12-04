package com.ultron.mobile

import android.Manifest
import android.os.Bundle
import android.text.InputType
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    private lateinit var tokenStore: SecureTokenStore
    private lateinit var api: UltronApiClient
    private lateinit var voice: UltronVoiceClient
    private lateinit var serverField: EditText
    private lateinit var usernameField: EditText
    private lateinit var passwordField: EditText
    private lateinit var statusText: TextView
    private var tokens: OwnerTokens? = null
    private val settings by lazy { getSharedPreferences("ultron_app_settings", MODE_PRIVATE) }

    private val microphonePermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) startVoice()
        else showStatus("Microphone permission is required for a voice session.")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        tokenStore = SecureTokenStore(this)
        api = UltronApiClient()
        tokens = tokenStore.load()
        voice = UltronVoiceClient(this, api) { message -> runOnUiThread { showStatus(message) } }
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
            setOnClickListener { voice.stop() }
        }
        val logout = Button(this).apply {
            text = "Sign out"
            setOnClickListener {
                voice.stop()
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
        val current = tokens ?: run {
            showStatus("Sign in first.")
            return
        }
        val baseUrl = serverField.text.toString().trim()
        if (baseUrl.isBlank()) {
            showStatus("Enter your ULTRON server URL.")
            return
        }
        lifecycleScope.launch {
            try {
                showStatus("Refreshing secure owner session…")
                val refreshed = withContext(Dispatchers.IO) {
                    api.refresh(baseUrl, current.refreshToken)
                }
                tokenStore.save(refreshed)
                tokens = refreshed
                voice.start(baseUrl, refreshed.accessToken)
            } catch (_: Exception) {
                tokenStore.clear()
                tokens = null
                showStatus("Owner session expired. Sign in again.")
            }
        }
    }

    private fun showStatus(message: String) {
        statusText.text = message
    }

    override fun onDestroy() {
        voice.stop()
        super.onDestroy()
    }
}
