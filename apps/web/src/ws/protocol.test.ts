import { describe, expect, it } from 'vitest'

import { parseServerMessage, sessionUrl } from './protocol'

describe('parseServerMessage', () => {
  it('accepts known message types', () => {
    expect(parseServerMessage('{"type":"session.ready","session_id":"abc"}')).toEqual({
      type: 'session.ready',
      session_id: 'abc',
    })
    expect(
      parseServerMessage(
        '{"type":"tutor.sentence","turn_id":0,"idx":1,"text":"Hi!","emotion":"happy"}',
      ),
    ).toEqual({ type: 'tutor.sentence', turn_id: 0, idx: 1, text: 'Hi!', emotion: 'happy' })
  })

  it('falls back to neutral for an unknown emotion', () => {
    const msg = parseServerMessage(
      '{"type":"tutor.sentence","turn_id":0,"idx":0,"text":"Hi","emotion":"smiling"}',
    )
    expect(msg).toMatchObject({ emotion: 'neutral' })
  })

  it('rejects invalid JSON, non-objects and unknown types', () => {
    expect(parseServerMessage('not json')).toBeNull()
    expect(parseServerMessage('[1,2]')).toBeNull()
    expect(parseServerMessage('null')).toBeNull()
    expect(parseServerMessage('{"type":"echo"}')).toBeNull()
    expect(parseServerMessage('{"type":42}')).toBeNull()
  })
})

describe('sessionUrl', () => {
  it('uses ws for http and wss for https', () => {
    expect(sessionUrl({ protocol: 'http:', host: 'localhost:5173' })).toBe(
      'ws://localhost:5173/ws/session',
    )
    expect(sessionUrl({ protocol: 'https:', host: 'tutor.example' })).toBe(
      'wss://tutor.example/ws/session',
    )
  })
})
