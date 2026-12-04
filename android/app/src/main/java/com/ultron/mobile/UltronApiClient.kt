package com.ultron.mobile

import android.net.Uri
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class IceServerConfig(
    val urls: List<String>,
    val username: String?,
    val credential: String?
)

data class VoiceSessionAnswer(
    val sessionId: String,
    val sdpAnswer: String,
    val model: String,
    val voice: String
)

class UltronApiClient {
    private val jsonType = "application/json; charset=utf-8".toMediaType()
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(35, TimeUnit.SECONDS)
        .callTimeout(45, TimeUnit.SECONDS)
        .build()

    private fun endpoint(baseUrl: String, path: String): String {
        val base = baseUrl.trim().trimEnd('/')
        val uri = Uri.parse(base)
        require(uri.scheme == "https") {
            "Use HTTPS for the ULTRON server"
        }
        require(uri.host != null && uri.userInfo == null) {
            "Enter a valid ULTRON server URL"
        }
        return "$base$path"
    }

    private fun execute(request: Request): JSONObject {
        http.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IllegalStateException("ULTRON server request failed (${response.code})")
            }
            val body = response.body?.string()
                ?: throw IllegalStateException("ULTRON server returned an empty response")
            return JSONObject(body)
        }
    }

    fun login(baseUrl: String, username: String, password: String): OwnerTokens {
        val payload = JSONObject()
            .put("username", username)
            .put("password", password)
            .toString()
            .toRequestBody(jsonType)
        val request = Request.Builder()
            .url(endpoint(baseUrl, "/v1/auth/login"))
            .post(payload)
            .build()
        val json = execute(request)
        return OwnerTokens(json.getString("access_token"), json.getString("refresh_token"))
    }

    fun refresh(baseUrl: String, refreshToken: String): OwnerTokens {
        val payload = JSONObject().put("refresh_token", refreshToken).toString().toRequestBody(jsonType)
        val request = Request.Builder()
            .url(endpoint(baseUrl, "/v1/auth/refresh"))
            .post(payload)
            .build()
        val json = execute(request)
        return OwnerTokens(json.getString("access_token"), json.getString("refresh_token"))
    }

    fun getIceServers(baseUrl: String, accessToken: String): List<IceServerConfig> {
        val request = Request.Builder()
            .url(endpoint(baseUrl, "/v1/voice/ice-servers"))
            .header("Authorization", "Bearer $accessToken")
            .get()
            .build()
        val json = execute(request)
        val array = json.getJSONArray("ice_servers")
        return (0 until array.length()).map { index ->
            val item = array.getJSONObject(index)
            val urlsValue = item.get("urls")
            val urls = when (urlsValue) {
                is org.json.JSONArray -> (0 until urlsValue.length()).map { urlsValue.getString(it) }
                is String -> listOf(urlsValue)
                else -> emptyList()
            }
            require(urls.isNotEmpty()) { "ULTRON returned an empty ICE server list" }
            IceServerConfig(
                urls = urls,
                username = item.optString("username").takeIf { it.isNotBlank() && it != "null" },
                credential = item.optString("credential").takeIf { it.isNotBlank() && it != "null" }
            )
        }
    }

    fun createVoiceSession(baseUrl: String, accessToken: String, sdpOffer: String): VoiceSessionAnswer {
        val payload = JSONObject().put("sdp_offer", sdpOffer).toString().toRequestBody(jsonType)
        val request = Request.Builder()
            .url(endpoint(baseUrl, "/v1/voice/session"))
            .header("Authorization", "Bearer $accessToken")
            .post(payload)
            .build()
        val json = execute(request)
        return VoiceSessionAnswer(
            sessionId = json.getString("session_id"),
            sdpAnswer = json.getString("sdp_answer"),
            model = json.getString("model"),
            voice = json.getString("voice")
        )
    }

    fun endVoiceSession(baseUrl: String, accessToken: String, sessionId: String) {
        val request = Request.Builder()
            .url(endpoint(baseUrl, "/v1/voice/session/${Uri.encode(sessionId)}"))
            .header("Authorization", "Bearer $accessToken")
            .delete()
            .build()
        execute(request)
    }
}
