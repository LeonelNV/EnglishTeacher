/**
 * WebSocket protocol types (PLAN_V1.md, section 6).
 * Control messages are JSON with a `type` field; audio travels as binary frames.
 */

import { isEmotion, type Emotion } from '../avatar/emotions'

export type ClientMessage =
  | { type: 'session.start'; topic?: string }
  /** Phase 1 only: typed text in place of transcribed speech. */
  | { type: 'user.text'; text: string }
  | { type: 'user.speech_start' }
  | { type: 'user.speech_end'; client_ts: number }
  | { type: 'session.end' }

export type ServerMessage =
  | { type: 'session.ready'; session_id: string }
  | { type: 'transcript.user'; turn_id: number; text: string }
  | { type: 'tutor.sentence'; turn_id: number; idx: number; text: string; emotion: Emotion }
  | { type: 'tutor.turn_end'; turn_id: number }
  | { type: 'error'; message: string }

const SERVER_TYPES = new Set<string>([
  'session.ready',
  'transcript.user',
  'tutor.sentence',
  'tutor.turn_end',
  'error',
])

/** Parses a text frame from the server; returns null if it is not a known message. */
export function parseServerMessage(raw: string): ServerMessage | null {
  let data: unknown
  try {
    data = JSON.parse(raw)
  } catch {
    return null
  }
  if (typeof data !== 'object' || data === null || !('type' in data)) return null
  const { type } = data
  if (typeof type !== 'string' || !SERVER_TYPES.has(type)) return null
  const msg = data as ServerMessage
  if (msg.type === 'tutor.sentence' && !isEmotion(msg.emotion)) {
    return { ...msg, emotion: 'neutral' }
  }
  return msg
}

export function sessionUrl(loc: Pick<Location, 'protocol' | 'host'> = window.location): string {
  const scheme = loc.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${loc.host}/ws/session`
}
