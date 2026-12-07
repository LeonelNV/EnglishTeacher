/**
 * Audio formats on the WebSocket (PLAN_V1.md, section 6; mirrors apps/api/app/audio.py).
 * Up: PCM16 little-endian mono 16 kHz. Down: 8-byte header (uint32 turn_id, uint16 idx,
 * uint16 reserved, little-endian) + PCM16 LE mono at the sample rate from session.ready.
 */

export const HEADER_BYTES = 8

export interface AudioFrame {
  turnId: number
  idx: number
  samples: Float32Array
}

export function float32ToPcm16(samples: Float32Array): ArrayBuffer {
  const buffer = new ArrayBuffer(samples.length * 2)
  const view = new DataView(buffer)
  samples.forEach((sample, i) => {
    const clipped = Math.max(-1, Math.min(1, sample))
    view.setInt16(i * 2, Math.round(clipped * 32767), true)
  })
  return buffer
}

/** Returns null for a frame too short to carry the header. */
export function parseAudioFrame(data: ArrayBuffer): AudioFrame | null {
  if (data.byteLength < HEADER_BYTES) return null
  const view = new DataView(data)
  const count = Math.floor((data.byteLength - HEADER_BYTES) / 2)
  const samples = new Float32Array(count)
  for (let i = 0; i < count; i++) {
    samples[i] = view.getInt16(HEADER_BYTES + i * 2, true) / 32768
  }
  return { turnId: view.getUint32(0, true), idx: view.getUint16(4, true), samples }
}
