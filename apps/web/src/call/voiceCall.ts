/**
 * One voice call: WebSocket session + microphone VAD + audio playback. The React page
 * renders `CallState`; this class does the imperative work and reports through `dispatch`.
 *
 * A call outlives its socket (PLAN_V2.md, section 4.3). If the connection drops, it
 * reconnects by itself with `?resume=` and the server continues the same session. On a
 * phone, putting the app in the background (or locking the screen) pauses the call
 * cleanly; "Continue call" resumes it. Hanging up a paused call reconnects just long
 * enough to get the summary.
 */

import type { VoiceInput } from '../audio/mic'
import { isLive, requestMicrophone, stopStream } from '../audio/micStream'
import { float32ToPcm16 } from '../audio/pcm'
import { PauseDetector } from '../audio/pauseDetector'
import { AudioPlayer } from '../audio/player'
import { SessionClient, type ConnectionStatus } from '../ws/client'
import {
  appOrigin,
  sessionUrl,
  type ClientMessage,
  type Level,
  type ServerMessage,
} from '../ws/protocol'
import { activeTutorTurn, type CallAction, type CallState, type PauseReason } from './callReducer'
import { EchoGuard } from './echoGuard'
import { reconnectDelay } from './reconnect'
import { ScreenWakeLock } from './wakeLock'

/**
 * After hang-up the server finishes pending analyses (SUMMARY_WAIT_S, 10 s by default),
 * sends session.summary and closes. Past this, give up on the summary.
 */
export const SUMMARY_TIMEOUT_MS = 15_000

const MIC_UNAVAILABLE = 'The microphone is not available. Check the permission, or type instead.'

/**
 * Phones suspend a page in the background (no microphone, sockets dropped): there the
 * call pauses when hidden. A desktop browser keeps a hidden tab's call going.
 */
function pausesWhenHidden(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches
}

/** What the learner chose on the start screen. */
export type CallSetup =
  | { mode: 'free'; topic: string }
  | { mode: 'roleplay'; scenarioId: string; level: Level }
  | { mode: 'lesson' }

type StartFields = Pick<
  Extract<ClientMessage, { type: 'session.start' }>,
  'mode' | 'topic' | 'scenario_id' | 'level'
>

function startFields(setup: CallSetup): StartFields {
  if (setup.mode === 'roleplay') {
    return { mode: 'roleplay', scenario_id: setup.scenarioId, level: setup.level }
  }
  if (setup.mode === 'lesson') return { mode: 'lesson' }
  return setup.topic ? { mode: 'free', topic: setup.topic } : { mode: 'free' }
}

export class VoiceCall {
  private readonly dispatch: (action: CallAction) => void
  private readonly getState: () => CallState
  private readonly setup: CallSetup
  private readonly player: AudioPlayer
  private readonly wakeLock = new ScreenWakeLock()
  private client: SessionClient | null = null
  /** Set by the first session.ready: from then on the call exists on the server. */
  private sessionId: string | null = null
  /** The current socket is ready: frames can be sent. */
  private live = false
  private paused = false
  private reconnectAttempt = 0
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  /** Reconnecting only to hang up: no reply, session.end right away. */
  private endOnOpen = false
  /**
   * The microphone, asked for in the tap that starts (or continues) the call, until the
   * VAD takes it over. Null when there is none: denied, or not offered (plain http).
   */
  private micStream: MediaStream | null = null
  private vad: VoiceInput | null = null
  /** With a new microphone: ignores it until Aria's first reply was heard. */
  private echoGuard: EchoGuard | null = null
  private micStarting = false
  /** The last request for the microphone failed: say so once the call is up. */
  private micDenied = false
  private muted = false
  private closed = false
  private hungUp = false
  private summaryTimer: ReturnType<typeof setTimeout> | null = null
  /** performance.now() of the last end of speech, until its reply starts sounding. */
  private speechEndAt: number | null = null
  private lastStartedTurn = -1
  /** Pauses inside the learner's turn make the avatar nod. */
  private pauses: PauseDetector | null = null

  /**
   * Call from a click handler: the audio context and the microphone prompt need the
   * user gesture. The call connects once the microphone is settled, so the permission
   * prompt never covers Aria's greeting.
   */
  constructor(dispatch: (action: CallAction) => void, getState: () => CallState, setup: CallSetup) {
    this.dispatch = dispatch
    this.getState = getState
    this.setup = setup
    this.player = new AudioPlayer()
    this.player.unlock()
    this.player.onStart = (turnId, idx) => {
      this.onAudioStart(turnId, idx)
    }
    this.player.onIdle = () => {
      dispatch({ type: 'audio.idle' })
      this.echoGuard?.audioIdle()
    }
    document.addEventListener('visibilitychange', this.onVisibilityChange)
    window.addEventListener('online', this.onOnline)
    this.connectWithMicrophone()
  }

  /** Loudness of Aria's voice right now (0-1), for the avatar. */
  audioLevel(): number {
    return this.player.level()
  }

  sendText(text: string): void {
    if (!this.live || !this.client) return
    this.interruptPlayback()
    this.client.send({ type: 'user.text', text })
    this.dispatch({ type: 'user.sent' })
  }

  /** Lesson: skip the rest of the warm-up (Aria stops and starts explaining). */
  skipWarmup(): void {
    if (!this.live || !this.client) return
    const interrupted = this.interruptPlayback()
    this.client.send({
      type: 'lesson.skip_warmup',
      ...(interrupted ? { turn_id: interrupted.turnId, played_idx: interrupted.playedIdx } : {}),
    })
    this.dispatch({ type: 'lesson.skipping' })
  }

  /** Lesson: Aria says the current exercise again. */
  repeatDrill(): void {
    if (!this.live || !this.client) return
    this.client.send({ type: 'lesson.repeat' })
    this.dispatch({ type: 'lesson.skipping' })
  }

  async setMuted(muted: boolean): Promise<void> {
    this.muted = muted
    if (!this.vad) return
    if (muted) await this.vad.pause()
    else await this.vad.resume()
  }

  /** "Continue call" on a paused call. Call from the click: iOS needs the gesture. */
  continueCall(): void {
    if (!this.paused || this.closed || this.hungUp) return
    this.paused = false
    this.player.unlock()
    this.reconnectAttempt = 1
    this.dispatch({ type: 'call.reconnecting', attempt: 1 })
    this.connectWithMicrophone()
  }

  /** Stops the mic and Aria's voice now; the connection stays open for the summary. */
  hangUp(): void {
    if (this.hungUp || this.closed) return
    if (this.sessionId === null) {
      // The call never started on the server: nothing to summarize.
      this.dispatch({ type: 'call.closed' })
      void this.close()
      return
    }
    this.hungUp = true
    this.dispatch({ type: 'call.hanging_up' })
    this.player.stop()
    this.clearReconnect()
    void this.stopMicrophone()
    void this.wakeLock.release()
    if (this.live && this.client) {
      this.client.send({ type: 'session.end' })
    } else {
      // Paused or reconnecting: continue the call without a reply, only to end it.
      this.paused = false
      this.endOnOpen = true
      this.connect()
    }
    this.summaryTimer = setTimeout(() => {
      this.client?.close()
    }, SUMMARY_TIMEOUT_MS)
  }

  async close(): Promise<void> {
    if (this.closed) return
    this.closed = true
    if (this.summaryTimer !== null) clearTimeout(this.summaryTimer)
    this.clearReconnect()
    document.removeEventListener('visibilitychange', this.onVisibilityChange)
    window.removeEventListener('online', this.onOnline)
    this.live = false
    this.client?.close()
    this.client = null
    await this.wakeLock.release()
    await this.stopMicrophone()
    await this.player.close()
  }

  // --- connection -----------------------------------------------------------

  /**
   * Asks for the microphone (if the call has none yet), then connects. getUserMedia is
   * called synchronously here, so it must be reached from a click without an `await`.
   * Without a microphone the call still goes ahead, by text.
   */
  private connectWithMicrophone(): void {
    if (this.vad || (this.micStream && isLive(this.micStream))) {
      this.connect()
      return
    }
    this.micStream = null
    requestMicrophone()
      .then(
        (stream) => {
          if (this.closed || this.hungUp || this.paused) stopStream(stream)
          else this.micStream = stream
          this.micDenied = false
        },
        (error: unknown) => {
          console.error(error)
          // Shown after session.ready, which clears earlier errors.
          this.micDenied = true
        },
      )
      .finally(() => {
        // Hung up while the prompt was open: hangUp() already connected to end it.
        if (!this.closed && !this.hungUp && !this.paused) this.connect()
      })
  }

  private connect(): void {
    this.live = false
    const client: SessionClient = new SessionClient(
      {
        onStatus: (status) => {
          // 'connecting' comes from inside the constructor, before `client` is set.
          if (status !== 'connecting' && client === this.client) this.onStatus(client, status)
        },
        onMessage: (msg) => {
          if (client === this.client) this.onMessage(client, msg)
        },
        onAudio: (frame) => {
          if (client === this.client && this.live && !this.hungUp) this.player.enqueue(frame)
        },
      },
      sessionUrl(window.location, this.sessionId ?? undefined),
    )
    this.client = client
  }

  private onStatus(client: SessionClient, status: ConnectionStatus): void {
    if (status === 'open') {
      const start: ClientMessage = {
        type: 'session.start',
        origin: appOrigin(window.location.hostname),
        // A resumed call keeps its mode, topic and scene (stored on the server).
        ...(this.sessionId === null ? startFields(this.setup) : {}),
        ...(isTestRun() ? { test: true } : {}),
        ...(this.endOnOpen ? { reply: false } : {}),
      }
      client.send(start)
      if (this.endOnOpen) client.send({ type: 'session.end' })
      return
    }
    // closed
    this.live = false
    if (this.closed || this.paused) return
    if (this.hungUp || this.sessionId === null) {
      // After the summary (or a call that never got going): the call is over.
      this.dispatch({ type: 'call.closed' })
      void this.close()
      return
    }
    this.reconnectLater()
  }

  /** The connection dropped mid-call: try again, then leave the call paused. */
  private reconnectLater(): void {
    this.client = null
    if (document.visibilityState === 'hidden' && pausesWhenHidden()) {
      this.enterPaused('background')
      return
    }
    if (this.reconnectAttempt === 0) {
      // The server can't be told what was heard; the transcript keeps the full reply.
      this.player.stop()
      this.speechEndAt = null
    }
    this.reconnectAttempt += 1
    const delay = reconnectDelay(this.reconnectAttempt)
    if (delay === null) {
      this.enterPaused('network')
      return
    }
    this.dispatch({ type: 'call.reconnecting', attempt: this.reconnectAttempt })
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null
      this.connect()
    }, delay)
  }

  private readonly onOnline = (): void => {
    // Back on the network: don't wait for the rest of the back-off.
    if (this.reconnectTimer === null) return
    this.clearReconnect()
    this.connect()
  }

  private clearReconnect(): void {
    if (this.reconnectTimer !== null) clearTimeout(this.reconnectTimer)
    this.reconnectTimer = null
  }

  private readonly onVisibilityChange = (): void => {
    if (document.visibilityState === 'visible') {
      if (this.live) void this.wakeLock.reacquire()
      return
    }
    if (pausesWhenHidden()) this.pauseForBackground()
  }

  /** The app went to the background: tell the server what was heard, then stop. */
  private pauseForBackground(): void {
    if (this.closed || this.hungUp || this.paused || this.sessionId === null) return
    const interrupted = this.interruptPlayback()
    if (this.live && this.client) {
      this.client.send({
        type: 'session.pause',
        ...(interrupted ? { turn_id: interrupted.turnId, played_idx: interrupted.playedIdx } : {}),
      })
    }
    this.enterPaused('background')
  }

  private enterPaused(reason: PauseReason): void {
    this.paused = true
    this.live = false
    this.reconnectAttempt = 0
    this.clearReconnect()
    const client = this.client
    this.client = null
    client?.close()
    this.player.stop()
    this.speechEndAt = null
    void this.stopMicrophone()
    void this.wakeLock.release()
    this.dispatch({ type: 'call.paused', reason })
  }

  private onMessage(client: SessionClient, msg: ServerMessage): void {
    if (msg.type === 'ping') {
      client.send({ type: 'pong', id: msg.id })
      return
    }
    if (msg.type === 'error' && msg.code === 'resume_failed') {
      this.dispatch({ type: 'call.resume_failed', message: msg.message })
      void this.close()
      return
    }
    if (msg.type === 'session.ready') {
      this.sessionId = msg.session_id
      this.live = true
      this.reconnectAttempt = 0
      this.player.sampleRate = msg.audio.output_sample_rate
      if (!this.hungUp) {
        void this.wakeLock.acquire()
        if (!msg.audio.input) {
          // No speech recognition on the server: the call is by text, give the mic back.
          if (this.micStream) stopStream(this.micStream)
          this.micStream = null
        } else if (this.micStream && !this.vad && !this.micStarting) {
          this.echoGuard?.cancel()
          this.echoGuard = new EchoGuard(() => {
            void this.listenAfresh()
          })
          void this.startMicrophone(this.micStream)
        }
      }
    }
    if (msg.type === 'tutor.turn_end') this.echoGuard?.replySent(this.player.playing)
    if (msg.type === 'lesson.update' && msg.phase === 'warmup') {
      // The countdown runs on this device's clock from when the update arrived.
      this.dispatch({
        type: 'server',
        msg: { ...msg, warmup_ends_at: Date.now() + msg.warmup_left_s * 1000 },
      })
      return
    }
    this.dispatch({ type: 'server', msg })
    if (msg.type === 'session.ready' && msg.audio.input && this.micDenied && !this.hungUp) {
      this.micDenied = false
      this.dispatch({ type: 'error.shown', message: MIC_UNAVAILABLE })
    }
  }

  // --- microphone -----------------------------------------------------------

  private async startMicrophone(stream: MediaStream): Promise<void> {
    this.micStarting = true
    try {
      // Loaded on demand: the VAD brings onnxruntime-web (~0.5 MB of JS).
      const { startVoiceInput, VAD_SETTINGS, NOD_PAUSE_MS } = await import('../audio/mic')
      this.pauses = new PauseDetector(
        NOD_PAUSE_MS,
        VAD_SETTINGS.negativeSpeechThreshold,
        VAD_SETTINGS.positiveSpeechThreshold,
      )
      const vad = await startVoiceInput(
        {
          onSpeechMaybe: () => {
            if (this.live && !this.echoGuard?.active) this.player.duck()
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
        },
        stream,
      )
      // The VAD owns the stream now (it stops it on destroy).
      if (this.micStream === stream) this.micStream = null
      if (this.closed || this.hungUp || this.paused) {
        await vad.destroy()
        return
      }
      this.vad = vad
      if (this.muted) await vad.pause()
    } catch (error) {
      console.error(error)
      this.dispatch({ type: 'error.shown', message: MIC_UNAVAILABLE })
    } finally {
      this.micStarting = false
    }
  }

  /**
   * The echo guard is over: forget what the VAD was hearing (it may be Aria's echo). If
   * the learner is already talking, it notices again within a moment.
   */
  private async listenAfresh(): Promise<void> {
    const vad = this.vad
    if (!vad || this.muted) return
    await vad.pause()
    // Meanwhile the learner may have muted, or the call may have paused or ended.
    if (this.vad === vad && !this.isMuted()) await vad.resume()
  }

  private isMuted(): boolean {
    return this.muted
  }

  /**
   * Gives the microphone back (paused call or hang-up). "Continue call" asks for it
   * again from its tap, and a new VAD starts on the resumed session.
   */
  private async stopMicrophone(): Promise<void> {
    this.echoGuard?.cancel()
    this.echoGuard = null
    const vad = this.vad
    this.vad = null
    if (this.micStream) stopStream(this.micStream)
    this.micStream = null
    await vad?.destroy()
  }

  private onSpeechStart(): void {
    // Reconnecting: what the learner says now can't be sent. Their next turn will be.
    if (!this.live || !this.client || this.echoGuard?.active) return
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
    if (!this.live || !this.client || !this.getState().userSpeaking) return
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
    if (this.speechEndAt !== null && this.live && this.client) {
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
