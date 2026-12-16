/** Microphone + voice activity detection in the browser (Silero VAD via @ricky0123/vad-web). */

import { MicVAD } from '@ricky0123/vad-web'

import { isLive, requestMicrophone, setEnabled, stopStream } from './micStream'

/**
 * Tuned for a conversation rather than dictation: the defaults wait 1.4 s of silence
 * before ending a turn. Learners pause a lot ("um", looking for a word), so 900 ms
 * keeps most of those pauses inside the turn. When a turn still ends mid-sentence,
 * the server notices ("so right now I'm...") and waits a little longer
 * (TURN_HOLD_S); if the learner goes on, it answers both parts together.
 */
/** A pause this long inside a turn makes the avatar nod (the turn ends at 900 ms). */
export const NOD_PAUSE_MS = 400

export const VAD_SETTINGS = {
  positiveSpeechThreshold: 0.5,
  negativeSpeechThreshold: 0.35,
  redemptionMs: 900,
  minSpeechMs: 250,
  preSpeechPadMs: 300,
}

export interface VoiceHandlers {
  /** First frame that sounds like speech (may still be a misfire). */
  onSpeechMaybe: () => void
  /** Speech confirmed (lasted `minSpeechMs`): barge-in happens here. */
  onSpeechStart: () => void
  onMisfire: () => void
  /** 16 kHz mono samples in [-1, 1]. */
  onSpeechEnd: (audio: Float32Array) => void
  /** Speech probability of every frame (~32 ms), for pause detection. */
  onFrame: (speechProbability: number) => void
}

/** The running microphone of a call. It owns the stream it was given. */
export interface VoiceInput {
  /** Mute: the track is disabled, not stopped, so unmuting asks for nothing. */
  pause: () => Promise<void>
  resume: () => Promise<void>
  /** Stops the VAD and gives the microphone back. */
  destroy: () => Promise<void>
}

/**
 * Starts the VAD on a stream the call already has (see micStream.ts). If the system
 * ended the track while muted, unmuting asks for a new one.
 */
export async function startVoiceInput(
  handlers: VoiceHandlers,
  stream: MediaStream,
): Promise<VoiceInput> {
  let current = stream
  const vad = await MicVAD.new({
    model: 'v5',
    baseAssetPath: '/vad/',
    onnxWASMBasePath: '/vad/',
    ...VAD_SETTINGS,
    getStream: () => Promise.resolve(current),
    pauseStream: (paused) => {
      setEnabled(paused, false)
      return Promise.resolve()
    },
    resumeStream: async (paused) => {
      if (isLive(paused)) {
        setEnabled(paused, true)
        return paused
      }
      stopStream(paused)
      current = await requestMicrophone()
      return current
    },
    onSpeechStart: handlers.onSpeechMaybe,
    onSpeechRealStart: handlers.onSpeechStart,
    onVADMisfire: handlers.onMisfire,
    onSpeechEnd: handlers.onSpeechEnd,
    onFrameProcessed: (probabilities) => {
      handlers.onFrame(probabilities.isSpeech)
    },
    startOnLoad: true,
  })
  return {
    pause: () => vad.pause(),
    resume: () => vad.start(),
    destroy: async () => {
      await vad.destroy()
      stopStream(current)
    },
  }
}
