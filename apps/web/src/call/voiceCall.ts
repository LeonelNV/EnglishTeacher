/**
 * One voice call: WebSocket session + microphone VAD + audio playback. The React page
 * renders `CallState`; this class does the imperative work and reports through `dispatch`.
 */

import type { MicVAD } from '@ricky0123/vad-web'

import { float32ToPcm16 } from '../audio/pcm'
import { PauseDetector } from '../audio/pauseDetector'
import { AudioPlayer } from '../audio/player'
import { SessionClient } from '../ws/client'
import type { ClientMessage, ServerMessage } from '../ws/protocol'
import { activeTutorTurn, type CallAction, type CallState } from './callReducer'

/**
 * After hang-up the server finishes pending analyses (SUMMARY_WAIT_S, 10 s by default),
 * sends session.summary and closes. Past this, give up on the summary.
 */
export const SUMMARY_TIMEOUT_MS = 15_000

export class VoiceCall {
  private readonly dispatch: (action: CallAction) => void
  private readonly getState: () => CallState
  private readonly client: SessionClient
  private readonly player: AudioPlayer
  private vad: MicVAD | null = null
  private muted = false
  private closed = false
  private hungUp = false
  private summaryTimer: ReturnType<typeof setTimeout> | null = null
  /** performance.now() of the last end of speech, until its reply starts sounding. */
  private speechEndAt: number | null = null
  private lastStartedTurn = -1
  /** Pauses inside the learner's turn make the avatar nod. */
  private pauses: PauseDetector | null = null

  /** Call from a click handler: the audio context needs a user gesture. */
  constructor(dispatch: (action: CallAction) => void, getState: () => CallState, topic: string) {
    this.dispatch = dispatch
    this.getState = getState
    this.player = new AudioPlayer()
    this.player.onStart = (turnId, idx) => {
      this.onAudioStart(turnId, idx)
    }
    this.player.onIdle = () => {
      dispatch({ type: 'audio.idle' })
    }
    this.client = new SessionClient({
      onStatus: (status) => {
        if (status === 'open') {
          this.client.send({
            type: 'session.start',
            ...(topic ? { topic } : {}),
            ...(isTestRun() ? { test: true } : {}),
          })
        } else if (status === 'closed') {
          dispatch({ type: 'call.closed' })
          void this.close()
        }
      },
      onMessage: (msg) => {
        this.onMessage(msg)
      },
      onAudio: (frame) => {
        if (!this.hungUp) this.player.enqueue(frame)
      },
    })
  }

  /** Loudness of Aria's voice right now (0-1), for the avatar. */
  audioLevel(): number {
    return this.player.level()
  }

  sendText(text: string): void {
    this.interruptPlayback()
    this.client.send({ type: 'user.text', text })
    this.dispatch({ type: 'user.sent' })
  }

  async setMuted(muted: boolean): Promise<void> {
    this.muted = muted
    if (!this.vad) return
    if (muted) await this.vad.pause()
    else await this.vad.start()
  }

  /** Stops the mic and Aria's voice now; the connection stays open for the summary. */
  hangUp(): void {
    if (!this.client.open) {
      void this.close()
      return
    }
    if (this.hungUp) return
    this.hungUp = true
    this.client.send({ type: 'session.end' })
    this.dispatch({ type: 'call.hanging_up' })
    this.player.stop()
    void this.vad?.destroy()
    this.vad = null
    this.summaryTimer = setTimeout(() => {
      this.client.close()
    }, SUMMARY_TIMEOUT_MS)
  }

  async close(): Promise<void> {
    if (this.closed) return
    this.closed = true
    if (this.summaryTimer !== null) clearTimeout(this.summaryTimer)
    this.client.close()
    await this.vad?.destroy()
    await this.player.close()
  }

  private onMessage(msg: ServerMessage): void {
    if (msg.type === 'session.ready') {
      this.player.sampleRate = msg.audio.output_sample_rate
      if (msg.audio.input) void this.startMicrophone()
    }
    this.dispatch({ type: 'server', msg })
  }

  private async startMicrophone(): Promise<void> {
    try {
      // Loaded on demand: the VAD brings onnxruntime-web (~0.5 MB of JS).
      const { startVoiceInput, VAD_SETTINGS, NOD_PAUSE_MS } = await import('../audio/mic')
      this.pauses = new PauseDetector(
        NOD_PAUSE_MS,
        VAD_SETTINGS.negativeSpeechThreshold,
        VAD_SETTINGS.positiveSpeechThreshold,
      )
      const vad = await startVoiceInput({
        onSpeechMaybe: () => {
          this.player.duck()
        },
        onMisfire: () => {
          this.player.unduck()
        },
        onSpeechStart: () => {
          this.onSpeechStart()
        },
        onSpeechEnd: (audio) => {
          this.onSpeechEnd(audio)
        },
        onFrame: (probability) => {
          this.onFrame(probability)
        },
      })
      if (this.closed || this.hungUp) {
        await vad.destroy()
        return
      }
      this.vad = vad
      if (this.muted) await vad.pause()
    } catch (error) {
      console.error(error)
      this.dispatch({
        type: 'error.shown',
        message: 'The microphone is not available. Check the permission, or type instead.',
      })
    }
  }

  private onSpeechStart(): void {
    const interrupted = this.interruptPlayback()
    const msg: ClientMessage = interrupted
      ? {
          type: 'user.speech_start',
          turn_id: interrupted.turnId,
          played_idx: interrupted.playedIdx,
        }
      : { type: 'user.speech_start' }
    this.client.send(msg)
    this.pauses?.reset()
    this.dispatch({ type: 'vad.speech_start' })
  }

  private onFrame(probability: number): void {
    if (!this.getState().userSpeaking) return
    if (this.pauses?.feed(probability, performance.now())) this.dispatch({ type: 'vad.pause' })
  }

  private onSpeechEnd(audio: Float32Array): void {
    this.client.sendBinary(float32ToPcm16(audio))
    this.client.send({ type: 'user.speech_end', client_ts: Date.now() })
    this.speechEndAt = performance.now()
    this.dispatch({ type: 'vad.speech_end' })
  }

  /**
   * Barge-in: stops the tutor's audio and works out which reply was cut and how much of
   * it was heard. Returns null when the tutor was not answering.
   */
  private interruptPlayback(): { turnId: number; playedIdx: number | null } | null {
    const position = this.player.stop()
    const turnId = position?.turnId ?? activeTutorTurn(this.getState())
    this.speechEndAt = null
    if (turnId === null) return null
    const playedIdx = position?.turnId === turnId ? position.playedIdx : null
    this.dispatch({ type: 'barge_in', turnId, playedIdx })
    return { turnId, playedIdx }
  }

  private onAudioStart(turnId: number, idx: number): void {
    this.dispatch({ type: 'audio.started', turnId, idx })
    if (turnId === this.lastStartedTurn) return
    this.lastStartedTurn = turnId
    if (this.speechEndAt !== null) {
      const ms = performance.now() - this.speechEndAt
      this.speechEndAt = null
      this.client.send({ type: 'client.metrics', turn_id: turnId, end_to_audio_ms: ms })
    }
  }
}

/** `?test` in the page URL (end-to-end tests): the call never changes the profile. */
function isTestRun(): boolean {
  return new URLSearchParams(window.location.search).has('test')
}
