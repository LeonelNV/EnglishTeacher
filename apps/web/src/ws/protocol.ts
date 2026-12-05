/**
 * WebSocket protocol types (PLAN_V1.md, section 6).
 * Control messages are JSON with a `type` field; audio travels as binary frames.
 */

export type ClientMessage =
  | { type: 'session.start'; topic?: string }
  | { type: 'user.speech_start' }
  | { type: 'user.speech_end'; client_ts: number }
  | { type: 'session.end' }

/** Server messages implemented so far (phase 0: echo). Extended phase by phase. */
export type ServerMessage =
  | { type: 'session.ready'; session_id: string }
  | { type: 'echo'; payload: ClientMessage }
  | { type: 'echo.binary'; size: number }
  | { type: 'error'; message: string }

const SERVER_TYPES = new Set<ServerMessage['type']>([
  'session.ready',
  'echo',
  'echo.binary',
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
  if (typeof type !== 'string' || !SERVER_TYPES.has(type as ServerMessage['type'])) return null
  return data as ServerMessage
}

export function sessionUrl(loc: Pick<Location, 'protocol' | 'host'> = window.location): string {
  const scheme = loc.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${loc.host}/ws/session`
}
