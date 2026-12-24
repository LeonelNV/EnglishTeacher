/**
 * Keeps Aria from hearing herself at the start of a call.
 *
 * Echo cancellation (iOS above all) learns the speaker's sound while something plays:
 * during the first seconds of a new microphone it can let Aria's own voice through, and
 * the VAD takes it for the learner. So the microphone is ignored until the first reply
 * has been heard in full. After that, the learner can interrupt as usual.
 */

/** Listen anyway after this long, whatever happened to the first reply. */
export const ECHO_GUARD_MAX_MS = 20_000

export class EchoGuard {
  private readonly onOpen: () => void
  private readonly timer: ReturnType<typeof setTimeout>
  private turnEnded = false
  private guarding = true

  constructor(onOpen: () => void) {
    this.onOpen = onOpen
    this.timer = setTimeout(() => {
      this.open()
    }, ECHO_GUARD_MAX_MS)
  }

  /** The microphone must be ignored. */
  get active(): boolean {
    return this.guarding
  }

  /** The server sent the whole reply. `playing`: some of its audio is still to be heard. */
  replySent(playing: boolean): void {
    this.turnEnded = true
    if (!playing) this.open()
  }

  /** Nothing is playing: the end of the reply, or a gap before its next sentence. */
  audioIdle(): void {
    if (this.turnEnded) this.open()
  }

  /** Drops the guard without listening (the microphone is going away). */
  cancel(): void {
    this.guarding = false
    clearTimeout(this.timer)
  }

  private open(): void {
    if (!this.guarding) return
    this.cancel()
    this.onOpen()
  }
}
