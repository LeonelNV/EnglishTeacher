/**
 * Plays the tutor's audio sentence by sentence, in arrival order (Web Audio API).
 *
 * Barge-in: `duck()` lowers the volume as soon as the VAD hears something; `stop()`
 * silences it once the speech is confirmed and reports what had started playing, so
 * the server can drop the unheard sentences. Late frames of a stopped turn are ignored.
 *
 * `level()` is the loudness of what is playing right now, for the avatar's bounce.
 */

import type { AudioFrame } from './pcm'

export interface PlaybackPosition {
  turnId: number
  /** Last sentence whose audio started playing; null if none of the turn had started. */
  playedIdx: number | null
}

interface Queued {
  turnId: number
  idx: number
  buffer: AudioBuffer
}

const DUCKED_GAIN = 0.25
/** Speech RMS is ~0.05-0.2: this maps it to roughly 0.3-1. */
const LEVEL_SCALE = 5

export class AudioPlayer {
  onStart: (turnId: number, idx: number) => void = () => undefined
  onIdle: () => void = () => undefined

  private readonly ctx: AudioContext
  private readonly gain: GainNode
  private readonly analyser: AnalyserNode
  private readonly levelBuffer: Float32Array<ArrayBuffer>
  private queue: Queued[] = []
  private current: { turnId: number; idx: number; source: AudioBufferSourceNode } | null = null
  private readonly stoppedTurns = new Set<number>()

  /** Sample rate of the incoming PCM (from session.ready). */
  sampleRate = 24000

  /** Create it inside a user gesture (the click on "Start call"), or it starts suspended. */
  constructor() {
    this.ctx = new AudioContext()
    this.gain = this.ctx.createGain()
    this.analyser = this.ctx.createAnalyser()
    this.analyser.fftSize = 512
    this.levelBuffer = new Float32Array(this.analyser.fftSize)
    this.gain.connect(this.analyser)
    this.analyser.connect(this.ctx.destination)
  }

  /**
   * iOS plays Web Audio only after a user gesture, and suspends it in the background.
   * Call from the click that starts or continues the call: resumes the context and
   * plays a silent sample, which unlocks the audio on iOS.
   */
  unlock(): void {
    void this.ctx.resume().catch(() => undefined)
    const source = this.ctx.createBufferSource()
    source.buffer = this.ctx.createBuffer(1, 1, this.ctx.sampleRate)
    source.connect(this.ctx.destination)
    source.start()
  }

  /** Loudness of the audio playing now, 0 (silence) to 1 (very loud speech). */
  level(): number {
    if (!this.current) return 0
    this.analyser.getFloatTimeDomainData(this.levelBuffer)
    let sum = 0
    for (const sample of this.levelBuffer) sum += sample * sample
    const rms = Math.sqrt(sum / this.levelBuffer.length)
    return Math.min(1, rms * LEVEL_SCALE)
  }

  get playing(): boolean {
    return this.current !== null || this.queue.length > 0
  }

  enqueue(frame: AudioFrame): void {
    if (this.stoppedTurns.has(frame.turnId) || frame.samples.length === 0) return
    const buffer = this.ctx.createBuffer(1, frame.samples.length, this.sampleRate)
    buffer.copyToChannel(new Float32Array(frame.samples), 0)
    this.queue.push({ turnId: frame.turnId, idx: frame.idx, buffer })
    if (!this.current) this.playNext()
  }

  duck(): void {
    this.gain.gain.setTargetAtTime(DUCKED_GAIN, this.ctx.currentTime, 0.02)
  }

  unduck(): void {
    this.gain.gain.setTargetAtTime(1, this.ctx.currentTime, 0.05)
  }

  /** Stops everything; returns what was playing (or queued), null if nothing was. */
  stop(): PlaybackPosition | null {
    const position: PlaybackPosition | null = this.current
      ? { turnId: this.current.turnId, playedIdx: this.current.idx }
      : this.queue[0]
        ? { turnId: this.queue[0].turnId, playedIdx: null }
        : null
    if (position) this.stoppedTurns.add(position.turnId)
    if (this.current) {
      this.current.source.onended = null
      this.current.source.stop()
    }
    this.current = null
    this.queue = []
    this.gain.gain.cancelScheduledValues(this.ctx.currentTime)
    this.gain.gain.setValueAtTime(1, this.ctx.currentTime)
    if (position) this.onIdle()
    return position
  }

  async close(): Promise<void> {
    this.stop()
    await this.ctx.close()
  }

  private playNext(): void {
    const next = this.queue.shift()
    if (!next) {
      this.current = null
      this.onIdle()
      return
    }
    const source = this.ctx.createBufferSource()
    source.buffer = next.buffer
    source.connect(this.gain)
    source.onended = () => {
      this.playNext()
    }
    this.current = { turnId: next.turnId, idx: next.idx, source }
    source.start()
    this.onStart(next.turnId, next.idx)
  }
}
