import { describe, expect, it } from 'vitest'

import { float32ToPcm16, HEADER_BYTES, parseAudioFrame } from './pcm'

describe('pcm', () => {
  it('encodes float samples as clipped little-endian PCM16', () => {
    const view = new DataView(float32ToPcm16(new Float32Array([0, 0.5, -1, 2])))
    expect([0, 1, 2, 3].map((i) => view.getInt16(i * 2, true))).toEqual([0, 16384, -32767, 32767])
  })

  it('parses the header and samples of a server audio frame', () => {
    const buffer = new ArrayBuffer(HEADER_BYTES + 4)
    const view = new DataView(buffer)
    view.setUint32(0, 70000, true)
    view.setUint16(4, 3, true)
    view.setInt16(8, 16384, true)
    view.setInt16(10, -32768, true)
    const frame = parseAudioFrame(buffer)
    expect(frame?.turnId).toBe(70000)
    expect(frame?.idx).toBe(3)
    expect(Array.from(frame?.samples ?? [])).toEqual([0.5, -1])
  })

  it('rejects frames shorter than the header', () => {
    expect(parseAudioFrame(new ArrayBuffer(4))).toBeNull()
  })
})
