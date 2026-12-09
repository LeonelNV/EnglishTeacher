import { describe, expect, it } from 'vitest'

import { PauseDetector } from './pauseDetector'

const FRAME_MS = 32

/** Feeds one probability per frame; returns the times (ms) at which a pause was reported. */
function feed(detector: PauseDetector, probabilities: number[]): number[] {
  return probabilities.flatMap((p, i) => (detector.feed(p, i * FRAME_MS) ? [i * FRAME_MS] : []))
}

describe('PauseDetector', () => {
  const make = () => new PauseDetector(400, 0.35, 0.5)

  it('reports a pause once the silence reaches 400 ms, once per pause', () => {
    const speech = Array<number>(10).fill(0.9)
    const silence = Array<number>(20).fill(0.1) // 640 ms
    const reported = feed(make(), [...speech, ...silence, ...speech, ...silence])
    // Silence starts at frame 10; 400 ms later is frame 10 + 12.5, so frame 23.
    expect(reported).toEqual([(10 + 13) * FRAME_MS, (40 + 13) * FRAME_MS])
  })

  it('ignores short gaps between words', () => {
    const pattern = [0.9, 0.9, 0.9, 0.1, 0.1, 0.1, 0.1, 0.1] // 160 ms gaps
    expect(feed(make(), Array<number[]>(8).fill(pattern).flat())).toEqual([])
  })

  it('does not restart the count on unclear frames', () => {
    const frames = [0.9, ...Array<number>(6).fill(0.1), 0.4, ...Array<number>(8).fill(0.1)]
    expect(feed(make(), frames)).toEqual([14 * FRAME_MS]) // silent since frame 1
  })

  it('reset() starts over', () => {
    const detector = make()
    feed(detector, Array<number>(10).fill(0.1))
    detector.reset()
    expect(detector.feed(0.1, 10_000)).toBe(false)
  })
})
