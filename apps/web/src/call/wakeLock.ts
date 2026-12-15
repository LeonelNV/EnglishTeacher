/**
 * Keeps the screen on during a call (Screen Wake Lock API), where the browser has it.
 * The browser drops the lock whenever the page is hidden: `reacquire` takes it again
 * when the learner comes back.
 */
export class ScreenWakeLock {
  private sentinel: WakeLockSentinel | null = null
  private wanted = false

  async acquire(): Promise<void> {
    this.wanted = true
    await this.request()
  }

  async reacquire(): Promise<void> {
    if (this.wanted && !this.sentinel) await this.request()
  }

  async release(): Promise<void> {
    this.wanted = false
    const sentinel = this.sentinel
    this.sentinel = null
    await sentinel?.release().catch(() => undefined)
  }

  private async request(): Promise<void> {
    if (!('wakeLock' in navigator) || document.visibilityState !== 'visible') return
    try {
      const sentinel = await navigator.wakeLock.request('screen')
      if (!this.wanted) {
        await sentinel.release()
        return
      }
      this.sentinel = sentinel
      sentinel.addEventListener('release', () => {
        if (this.sentinel === sentinel) this.sentinel = null
      })
    } catch {
      // Not allowed right now (low battery mode, page not active): the screen may dim.
    }
  }
}
