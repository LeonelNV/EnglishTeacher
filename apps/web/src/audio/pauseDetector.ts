/**
 * Notices short pauses inside the learner's turn, so the avatar can nod ("I'm still
 * listening") before the VAD decides the turn is over (its 900 ms of silence).
 *
 * Fed with the VAD's speech probability for every frame (~32 ms); reports once per
 * pause, when the silence reaches `pauseMs`.
 */

export class PauseDetector {
  private silentSince: number | null = null
  private reported = false
  private readonly pauseMs: number
  private readonly silenceBelow: number
  private readonly speechAbove: number

  constructor(pauseMs: number, silenceBelow: number, speechAbove: number) {
    this.pauseMs = pauseMs
    this.silenceBelow = silenceBelow
    this.speechAbove = speechAbove
  }

  /** Returns true when this frame completes a pause. */
  feed(speechProbability: number, nowMs: number): boolean {
    if (speechProbability >= this.speechAbove) {
      this.reset()
      return false
    }
    if (speechProbability >= this.silenceBelow) return false // unclear: keep counting
    this.silentSince ??= nowMs
    if (!this.reported && nowMs - this.silentSince >= this.pauseMs) {
      this.reported = true
      return true
    }
    return false
  }

  reset(): void {
    this.silentSince = null
    this.reported = false
  }
}
