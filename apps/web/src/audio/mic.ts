/** Microphone + voice activity detection in the browser (Silero VAD via @ricky0123/vad-web). */

import { MicVAD } from '@ricky0123/vad-web'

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

export async function startVoiceInput(handlers: VoiceHandlers): Promise<MicVAD> {
  return MicVAD.new({
    model: 'v5',
    baseAssetPath: '/vad/',
    onnxWASMBasePath: '/vad/',
    ...VAD_SETTINGS,
    onSpeechStart: handlers.onSpeechMaybe,
    onSpeechRealStart: handlers.onSpeechStart,
    onVADMisfire: handlers.onMisfire,
    onSpeechEnd: handlers.onSpeechEnd,
    onFrameProcessed: (probabilities) => {
      handlers.onFrame(probabilities.isSpeech)
    },
    startOnLoad: true,
  })
}
