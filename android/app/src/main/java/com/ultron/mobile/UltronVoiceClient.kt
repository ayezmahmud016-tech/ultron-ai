package com.ultron.mobile

import android.content.Context
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import org.webrtc.AudioSource
import org.webrtc.AudioTrack
import org.webrtc.DataChannel
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpReceiver
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine

class UltronVoiceClient(
    context: Context,
    private val api: UltronApiClient,
    private val onStatus: (String) -> Unit
) {
    private val appContext = context.applicationContext
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var factory: PeerConnectionFactory? = null
    private var peer: PeerConnection? = null
    private var audioSource: AudioSource? = null
    private var audioTrack: AudioTrack? = null
    private var activeSessionId: String? = null
    private var activeBaseUrl: String? = null
    private var activeAccessToken: String? = null
    private val stopping = AtomicBoolean(false)

    fun start(baseUrl: String, accessToken: String) {
        if (peer != null) {
            onStatus("Voice session is already active")
            return
        }
        scope.launch {
            try {
                startInternal(baseUrl, accessToken)
            } catch (error: Exception) {
                releasePeer()
                val sessionId = activeSessionId
                val baseUrl = activeBaseUrl
                val token = activeAccessToken
                if (sessionId != null && baseUrl != null && token != null) {
                    try {
                        withContext(Dispatchers.IO) { api.endVoiceSession(baseUrl, token, sessionId) }
                    } catch (_: Exception) {
                        // The local peer is closed; server-side cleanup can be retried.
                    }
                }
                activeSessionId = null
                activeBaseUrl = null
                activeAccessToken = null
                onStatus("Voice connection failed: ${error.message ?: "unknown error"}")
            }
        }
    }

    private suspend fun startInternal(baseUrl: String, accessToken: String) {
        onStatus("Preparing microphone connection…")
        if (factory == null) {
            PeerConnectionFactory.initialize(
                PeerConnectionFactory.InitializationOptions.builder(appContext).createInitializationOptions()
            )
            factory = PeerConnectionFactory.builder().createPeerConnectionFactory()
        }
        val gatheringComplete = CompletableDeferred<Unit>()
        val serverConfig = withContext(Dispatchers.IO) {
            api.getIceServers(baseUrl, accessToken)
        }
        val iceServers = serverConfig.map { server ->
            val builder = PeerConnection.IceServer.builder(server.urls)
            if (server.username != null && server.credential != null) {
                builder.setUsername(server.username)
                builder.setPassword(server.credential)
            }
            builder.createIceServer()
        }
        val configuration = PeerConnection.RTCConfiguration(iceServers)
        val observer = object : PeerConnection.Observer {
            override fun onSignalingChange(state: PeerConnection.SignalingState) {}
            override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) {
                onStatus("Voice connection: ${state.name.lowercase()}")
            }
            override fun onStandardizedIceConnectionChange(state: PeerConnection.IceConnectionState) {}
            override fun onConnectionChange(state: PeerConnection.PeerConnectionState) {
                onStatus("Voice connection: ${state.name.lowercase()}")
            }
            override fun onIceConnectionReceivingChange(receiving: Boolean) {}
            override fun onIceGatheringChange(state: PeerConnection.IceGatheringState) {
                if (state == PeerConnection.IceGatheringState.COMPLETE && !gatheringComplete.isCompleted) {
                    gatheringComplete.complete(Unit)
                }
            }
            override fun onIceCandidate(candidate: IceCandidate) {}
            override fun onIceCandidatesRemoved(candidates: Array<IceCandidate>) {}
            override fun onAddStream(stream: MediaStream) {}
            override fun onRemoveStream(stream: MediaStream) {}
            override fun onDataChannel(channel: DataChannel) {}
            override fun onRenegotiationNeeded() {}
            override fun onAddTrack(receiver: RtpReceiver, mediaStreams: Array<MediaStream>) {}
            override fun onTrack(transceiver: RtpTransceiver) {}
            override fun onIceCandidateError(event: org.webrtc.IceCandidateErrorEvent) {}
            override fun onSelectedCandidatePairChanged(event: org.webrtc.CandidatePairChangeEvent) {}
        }
        val connection = factory?.createPeerConnection(configuration, observer)
            ?: error("Could not create WebRTC peer connection")
        peer = connection
        val source = factory!!.createAudioSource(MediaConstraints())
        audioSource = source
        val track = factory!!.createAudioTrack("ultron-microphone", source)
        audioTrack = track
        track.setEnabled(true)
        connection.addTrack(track, listOf("ultron-audio-stream"))

        val offer = createOffer(connection)
        setLocalDescription(connection, offer)
        onStatus("Preparing secure voice session…")
        withTimeout(35_000) { gatheringComplete.await() }
        val localSdp = connection.localDescription?.description
            ?: error("WebRTC did not produce a local SDP offer")
        val answer = withContext(Dispatchers.IO) {
            api.createVoiceSession(baseUrl, accessToken, localSdp)
        }
        activeSessionId = answer.sessionId
        activeBaseUrl = baseUrl
        activeAccessToken = accessToken
        setRemoteDescription(connection, SessionDescription(SessionDescription.Type.ANSWER, answer.sdpAnswer))
        onStatus("ULTRON voice connected · ${answer.model} · ${answer.voice}")
    }

    private suspend fun createOffer(connection: PeerConnection): SessionDescription =
        suspendCancellableCoroutine { continuation ->
            connection.createOffer(object : SdpObserver {
                override fun onCreateSuccess(description: SessionDescription) {
                    if (continuation.isActive) continuation.resume(description)
                }
                override fun onSetSuccess() {}
                override fun onCreateFailure(error: String) {
                    if (continuation.isActive) continuation.resumeWithException(IllegalStateException(error))
                }
                override fun onSetFailure(error: String) {}
            }, MediaConstraints())
        }

    private suspend fun setLocalDescription(connection: PeerConnection, description: SessionDescription) {
        suspendCancellableCoroutine<Unit> { continuation ->
            connection.setLocalDescription(object : SdpObserver {
                override fun onCreateSuccess(value: SessionDescription) {}
                override fun onSetSuccess() {
                    if (continuation.isActive) continuation.resume(Unit)
                }
                override fun onCreateFailure(error: String) {}
                override fun onSetFailure(error: String) {
                    if (continuation.isActive) continuation.resumeWithException(IllegalStateException(error))
                }
            }, description)
        }
    }

    private suspend fun setRemoteDescription(connection: PeerConnection, description: SessionDescription) {
        suspendCancellableCoroutine<Unit> { continuation ->
            connection.setRemoteDescription(object : SdpObserver {
                override fun onCreateSuccess(value: SessionDescription) {}
                override fun onSetSuccess() {
                    if (continuation.isActive) continuation.resume(Unit)
                }
                override fun onCreateFailure(error: String) {}
                override fun onSetFailure(error: String) {
                    if (continuation.isActive) continuation.resumeWithException(IllegalStateException(error))
                }
            }, description)
        }
    }

    fun stop(onComplete: (() -> Unit)? = null) {
        if (!stopping.compareAndSet(false, true)) return
        scope.launch {
            val sessionId = activeSessionId
            val baseUrl = activeBaseUrl
            val token = activeAccessToken
            releasePeer()
            if (sessionId != null && baseUrl != null && token != null) {
                try {
                    withContext(Dispatchers.IO) { api.endVoiceSession(baseUrl, token, sessionId) }
                    onStatus("Voice session ended")
                } catch (_: Exception) {
                    onStatus("Voice ended locally; server session cleanup needs retry")
                }
            } else {
                onStatus("Voice stopped")
            }
            activeSessionId = null
            activeBaseUrl = null
            activeAccessToken = null
            stopping.set(false)
            onComplete?.invoke()
        }
    }

    private fun releasePeer() {
        audioTrack?.setEnabled(false)
        peer?.close()
        peer?.dispose()
        audioTrack?.dispose()
        audioSource?.dispose()
        peer = null
        audioTrack = null
        audioSource = null
    }
}
