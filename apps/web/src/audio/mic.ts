/** Microphone + voice activity detection in the browser (Silero VAD via @ricky0123/vad-web). */

import { MicVAD } from '@ricky0123/vad-web'

/**
 * Tuned for a conversation rather than dictation: the defaults wait 1.4 s of silence
 * before ending a turn. 600 ms keeps short pauses inside the turn while answering
 * sooner; a longer pause still works, the server answers both parts together.
 */
export const VAD_SETTINGS = {
  positiveSpeechThreshold: 0.5,
  negativeSpeechThreshold: 0.35,
  redemptionMs: 600,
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
    startOnLoad: true,
  })
}
