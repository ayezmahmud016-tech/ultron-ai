# ULTRON Android voice client (Phase 24)

This is the first Android foreground voice-client scaffold for the ULTRON API.

## What is included

- Kotlin Android application module, API 26+ and target SDK 36.
- WebRTC Android dependency from Maven Central: \`io.github.webrtc-sdk:android:150.7871.09\`.
- Owner sign-in against \`POST /v1/auth/login\`.
- Access and rotating refresh tokens encrypted with an AES-GCM key held in Android Keystore.
- Refresh-token rotation before a voice session is started.
- Explicit Android \`RECORD_AUDIO\` runtime permission prompt.
- WebRTC offer creation, ICE gathering, authenticated SDP exchange with
  \`POST /v1/voice/session\`, remote SDP application, and remote audio playback
  through the WebRTC audio device module.
- Local peer shutdown and authenticated server-side hangup request.

## Build

Open the \`android/\` directory in Android Studio with JDK 17 and Android SDK 36.
Let Android Studio provision a compatible Gradle installation, then build the
\`app\` configuration. This repository currently does not include the Gradle
wrapper binary and the Android module has not yet been compiled on a CI runner
or tested on a physical phone.

The WebRTC dependency is the published Maven Central package. See
[webrtc-sdk/android](https://github.com/webrtc-sdk/android) and its current
[release metadata](https://central.sonatype.com/artifact/io.github.webrtc-sdk/android).

## Connect to a deployed ULTRON API

1. Deploy the ULTRON API over HTTPS and configure \`ULTRON_OPENAI_API_KEY\`.
2. Configure \`configure_live_voice_from_environment()\` in the trusted server bootstrap.
3. Enter the HTTPS API base URL in the app, then sign in with the owner account.
4. Tap **Start voice** and grant microphone permission when Android asks.
5. Tap **End voice** when finished.

The API key is never stored in the app. The app stores only owner access/refresh
tokens, encrypted using Android Keystore. The server's owner access token expires
quickly; the app rotates the refresh token before each new voice session.

## Deliberate limitations

- Foreground voice only. No background microphone, wake word, lock-screen launch,
  Smart Wake & Show, or foreground microphone service is enabled.
- No CRM, messaging, camera, file, payment, or device-control tools are attached
  to GPT-Live yet. The voice prompt explicitly says those actions are unavailable.
- The app fetches authenticated ICE server configuration. STUN is the default;
  TURN relay is enabled only after the operator deploys coturn and configures
  `ULTRON_TURN_URLS` and `ULTRON_TURN_SHARED_SECRET` on the API host.
- The foreground service detects default-network changes and performs up to
  eight automatic reconnection attempts with exponential backoff (maximum
  30 seconds). Invalid/expired refresh credentials stop retries and require
  the owner to sign in again. After retry exhaustion, the owner can tap Start
  voice again.
- The current built-in \`marin\` voice is not Bangla-specific. Bangla pronunciation
  and latency must be tested with native speakers before selecting a production
  voice.
- This starter UI is not a polished production dashboard and has no release
  signing configuration.

All API connections from the Android app require HTTPS. Use a trusted TLS endpoint
for development as well as production. Keep server keys in the
server's secret manager, never in Android resources, assets, Gradle files, or APKs.


## User-started microphone foreground service (Phase 25)

The voice connection now runs in a non-exported Android foreground service after
the owner taps **Start voice** and grants the microphone permission. Android shows
an ongoing notification with a Stop action. The service refreshes the owner token
using the server's rotating refresh-token endpoint, keeps the refreshed tokens in
Android Keystore-backed encrypted storage, and owns the WebRTC session even if
the activity is closed. The owner can stop the microphone session from the
notification or the app.

The service declares Android's microphone foreground-service type and required
permissions. Android still controls when a microphone service may start; ULTRON
does not bypass lock-screen, background-start, or permission restrictions.

This is **not an always-listening wake-word system**. It captures audio only after
the owner explicitly starts the foreground voice session. A future local wake-word
engine must be separately designed, tested for battery/privacy, and activated
through explicit OS permissions and a visible user control. Smart Wake & Show is
not implemented yet.


## Wake-word policy foundation (Phase 26)

A tested, fail-closed WakeWordGate now defines the owner opt-in, configured
phrase, confidence threshold, and cooldown checks that must pass before a local
detector is allowed to request a voice session. It defaults to disabled. This is
only the policy gate: no wake-word model, background audio listener, or automatic
wake trigger is wired in yet. The model and device validation steps are tracked
in docs/ANDROID_WAKE_WORD_PLAN.md.


## WebRTC relay configuration (Phase 27)

For networks that block direct peer connectivity, deploy a coturn server and set
these server-only environment variables:

- `ULTRON_TURN_URLS`: comma-separated `turn:` or `turns:` URLs, for example
  `turn:turn.example.com:3478?transport=udp,turns:turn.example.com:5349`.
- `ULTRON_TURN_SHARED_SECRET`: at least 32 random characters, matching coturn's
  `static-auth-secret` when using TURN REST API authentication.
- `ULTRON_TURN_CREDENTIAL_TTL_SECONDS`: optional, 60–3600 seconds (default 600).

The authenticated `GET /v1/voice/ice-servers` endpoint issues short-lived
HMAC-SHA1 REST credentials scoped to a hashed owner identifier. The shared secret
never leaves the server. Keep the endpoint behind HTTPS and configure coturn's
realm and authentication mode to match. Without these variables, the app safely
uses STUN only; it cannot conjure a TURN relay that has not been deployed.


## Android connection recovery (Phase 28)

The microphone foreground service monitors Android's default network using
`ConnectivityManager`. When the active network is lost, it schedules bounded
retries; when a usable network returns, it accelerates the retry. Each attempt
rotates the refresh token, fetches fresh ICE configuration, and creates a new
WebRTC session. Retry delays grow exponentially up to 30 seconds, with eight
attempts per automatic recovery cycle. The owner can manually start another
cycle from the app. The service never bypasses Android microphone or background
execution restrictions.

## TURN deployment

See [deploy/coturn/README.md](../deploy/coturn/README.md) for the Linux coturn
Compose deployment and firewall requirements. This repository cannot deploy
the relay to an unknown cloud host or configure its DNS/firewall. Until that
operator step is completed, the app will use STUN only.
