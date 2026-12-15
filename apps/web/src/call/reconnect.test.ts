import { describe, expect, it } from 'vitest'

import { RECONNECT_DELAYS_MS, reconnectDelay } from './reconnect'

describe('reconnectDelay', () => {
  it('backs off, then gives up after about 30 seconds', () => {
    expect([1, 2, 3, 4].map(reconnectDelay)).toEqual([1000, 2000, 4000, 8000])
    expect(reconnectDelay(RECONNECT_DELAYS_MS.length + 1)).toBeNull()
    const total = RECONNECT_DELAYS_MS.reduce((a, b) => a + b, 0)
    expect(total).toBeGreaterThanOrEqual(25_000)
    expect(total).toBeLessThanOrEqual(35_000)
  })

  it('rejects attempts that are not 1, 2, 3…', () => {
    expect(reconnectDelay(0)).toBeNull()
    expect(reconnectDelay(1.5)).toBeNull()
  })
})
