# Android local wake-word and Smart Wake design

## Phase 26 target

Add an optional, fully on-device wake-word listener that can start or resume an
ULTRON voice session after the owner explicitly enables it. The listener must not
send microphone audio to a cloud service before the local wake-word detector fires.

## Candidate engine

Use **sherpa-onnx keyword spotting** as the first engine candidate:

- Its official project documents Android and Kotlin support and includes a native
  Android keyword-spotting example.
- Its open-vocabulary keyword spotter accepts owner-selected phrases without
  retraining the acoustic model; the phrase is tokenized using the selected
  model's tokens and lexicon.
- The project code is Apache-2.0, but every selected pretrained model has its own
  license and must be checked separately before it is bundled or distributed.

References:
- https://github.com/k2-fsa/sherpa-onnx
- https://k2-fsa.github.io/sherpa/onnx/kws/index.html
- https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html
- https://k2-fsa.github.io/sherpa/onnx/android/index.html

The openWakeWord Android port was also reviewed. Its code is Apache-2.0, but
the pretrained wake-word models described by that port are CC BY-NC-SA 4.0.
Do not bundle those pretrained models in a commercial or mixed-use ULTRON build
without a separate license review. A model's license is independent of the
runtime's code license.

## Initial phrase and language coverage

- Candidate English wake phrase: ULTRON.
- Do not activate it until the English model's phoneme/token representation is
  generated and false-positive testing is complete.
- The available documented KWS models cover English and/or Chinese. They are not
  validated Bangla wake-word models. Bangla remains the conversational default,
  but Bangla wake-word detection requires a separately validated model.
- Keep the wake phrase configurable and allow the owner to disable it.

## Runtime and privacy rules

1. Wake-word detection runs locally on the phone, using a dedicated low-power
   audio capture loop and bounded ring buffer.
2. Do not open a GPT-Live session or upload pre-wake audio before local detection.
3. After a confirmed wake event, start/resume the visible microphone foreground
   service and connect the owner-authenticated Live session.
4. Keep an ongoing notification, Android microphone privacy indicator, explicit
   disable control, and a physical stop path in the app.
5. Do not capture camera, location, or unrelated audio. Do not record or retain
   ambient audio by default.
6. Android may stop or restrict background work due to user force-stop, battery
   management, OS policy, permission revocation, or device-specific restrictions.
   ULTRON must report that state rather than claim it is always listening.
7. Smart Wake & Show may wake the display and prepare an allowed destination only
   where Android permits. It must never bypass the lock screen, biometrics, PIN,
   app authentication, or MFA.

## Acceptance tests before enabling by default

- Verify the selected model license and redistribute only permitted assets.
- Test owner phrase pronunciation, different accents, Bangla-accented English,
  television/audio playback, background noise, and similar-sounding words.
- Measure false activations per hour and missed detections across multiple devices.
- Measure idle battery use and thermal impact during at least an overnight test.
- Confirm microphone notification, stop action, permission revocation, and
  force-stop behavior.
- Keep the feature opt-in until false-positive and battery thresholds are met.


## Model licensing note

On 26 October 2026, an upstream sherpa-onnx maintainer confirmed in issue
https://github.com/k2-fsa/sherpa-onnx/issues/3802 that the GigaSpeech English
KWS model and the newer Chinese-English KWS model use Apache-2.0. The English
model archive also includes its own README license statement. Keep that notice
with any model files shipped by ULTRON. The training-data provenance and terms
should remain documented separately; do not infer dataset rights from the
runtime's license alone.
