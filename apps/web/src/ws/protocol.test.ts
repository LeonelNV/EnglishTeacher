import { describe, expect, it } from 'vitest'

import { ANALYSIS, SUMMARY } from '../analysis/fixtures'
import { appOrigin, parseServerMessage, sessionUrl } from './protocol'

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

describe('analysis messages', () => {
  it('accepts analysis.result and session.summary', () => {
    expect(parseServerMessage(JSON.stringify(ANALYSIS))).toEqual(ANALYSIS)
    expect(parseServerMessage(JSON.stringify(SUMMARY))).toEqual(SUMMARY)
  })

  it('fills in what an older server leaves out', () => {
    const old: Record<string, unknown> = { ...ANALYSIS }
    delete old.ok
    delete old.well_used
    expect(parseServerMessage(JSON.stringify(old))).toMatchObject({ ok: true, well_used: [] })
  })

  it('rejects malformed analysis messages', () => {
    expect(parseServerMessage('{"type":"analysis.result","turn_ids":1,"errors":[]}')).toBeNull()
    expect(parseServerMessage('{"type":"analysis.result","turn_ids":[1]}')).toBeNull()
    expect(parseServerMessage('{"type":"session.summary","strengths":[]}')).toBeNull()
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

describe('resume and network messages', () => {
  it('adds the call to resume to the URL', () => {
    expect(sessionUrl({ protocol: 'https:', host: 'pc.tail1.ts.net' }, 'abc123')).toBe(
      'wss://pc.tail1.ts.net/ws/session?resume=abc123',
    )
  })

  it('accepts ping and the resume fields', () => {
    expect(parseServerMessage('{"type":"ping","id":3}')).toEqual({ type: 'ping', id: 3 })
    expect(
      parseServerMessage('{"type":"error","message":"no","code":"resume_failed"}'),
    ).toMatchObject({ code: 'resume_failed' })
  })
})

describe('appOrigin', () => {
  it('tells this PC, the local network and Tailscale apart', () => {
    expect(appOrigin('localhost')).toBe('pc')
    expect(appOrigin('127.0.0.1')).toBe('pc')
    expect(appOrigin('[::1]')).toBe('pc')
    expect(appOrigin('192.168.1.40')).toBe('lan')
    expect(appOrigin('10.0.0.5')).toBe('lan')
    expect(appOrigin('172.20.3.1')).toBe('lan')
    expect(appOrigin('172.40.3.1')).toBe('other')
    expect(appOrigin('my-pc.local')).toBe('lan')
    expect(appOrigin('Desktop-1.tail915184.TS.NET')).toBe('tailnet')
    expect(appOrigin('tutor.example')).toBe('other')
  })
})
