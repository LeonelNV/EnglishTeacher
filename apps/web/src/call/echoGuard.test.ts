import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ECHO_GUARD_MAX_MS, EchoGuard } from './echoGuard'

describe('EchoGuard', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('waits for the whole first reply to be heard', () => {
    const open = vi.fn()
    const guard = new EchoGuard(open)
    guard.audioIdle() // a gap: the next sentence hasn't arrived
    expect(guard.active).toBe(true)
    guard.replySent(true)
    expect(guard.active).toBe(true)
    guard.audioIdle()
    expect(guard.active).toBe(false)
    vi.advanceTimersByTime(ECHO_GUARD_MAX_MS)
    guard.audioIdle()
    expect(open).toHaveBeenCalledTimes(1)
  })

  it('opens at the end of a reply without audio', () => {
    const open = vi.fn()
    new EchoGuard(open).replySent(false)
    expect(open).toHaveBeenCalledTimes(1)
  })

  it('opens by itself if the first reply never ends', () => {
    const open = vi.fn()
    const guard = new EchoGuard(open)
    vi.advanceTimersByTime(ECHO_GUARD_MAX_MS)
    expect(open).toHaveBeenCalledTimes(1)
    expect(guard.active).toBe(false)
  })

  it('does not listen after being cancelled', () => {
    const open = vi.fn()
    const guard = new EchoGuard(open)
    guard.cancel()
    vi.advanceTimersByTime(ECHO_GUARD_MAX_MS)
    guard.replySent(false)
    expect(open).not.toHaveBeenCalled()
  })
})
