import { describe, expect, it } from 'vitest'

import type { ServerMessage } from '../ws/protocol'
import {
  activeTutorTurn,
  callPhase,
  callReducer,
  initialCallState,
  type CallAction,
  type CallState,
} from './callReducer'

const server = (msg: ServerMessage): CallAction => ({ type: 'server', msg })

function run(actions: CallAction[], state: CallState = initialCallState): CallState {
  return actions.reduce(callReducer, state)
}

const AUDIO = { input: true, output: true, input_sample_rate: 16000, output_sample_rate: 24000 }

describe('callReducer', () => {
  it('builds a conversation from server messages', () => {
    const state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'Hey!', emotion: 'happy' }),
      server({
        type: 'tutor.sentence',
        turn_id: 0,
        idx: 1,
        text: 'How are you?',
        emotion: 'curious',
      }),
      server({ type: 'tutor.turn_end', turn_id: 0 }),
      { type: 'user.sent' },
      server({ type: 'transcript.user', turn_id: 1, text: 'Good!' }),
    ])
    expect(state.status).toBe('active')
    expect(state.sessionId).toBe('s1')
    expect(state.waitingForTutor).toBe(true)
    expect(state.entries).toEqual([
      {
        kind: 'tutor',
        turnId: 0,
        done: true,
        interrupted: false,
        sentences: [
          { idx: 0, text: 'Hey!', emotion: 'happy' },
          { idx: 1, text: 'How are you?', emotion: 'curious' },
        ],
      },
      { kind: 'user', turnId: 1, text: 'Good!' },
    ])
  })

  it('keeps waiting when an interrupted turn ends after the new user message', () => {
    const state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'tutor.turn_end', turn_id: 0 }),
      { type: 'user.sent' },
      server({ type: 'transcript.user', turn_id: 1, text: 'tell me a story' }),
      server({
        type: 'tutor.sentence',
        turn_id: 2,
        idx: 0,
        text: 'Once...',
        emotion: 'explaining',
      }),
      { type: 'user.sent' },
      server({ type: 'tutor.turn_end', turn_id: 2 }), // interrupted turn
      server({ type: 'transcript.user', turn_id: 3, text: 'stop' }),
    ])
    expect(state.waitingForTutor).toBe(true)
    const after = callReducer(state, server({ type: 'tutor.turn_end', turn_id: 4 }))
    expect(after.waitingForTutor).toBe(false)
  })

  it('records errors and marks the call ended when closed', () => {
    let state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'error', message: 'boom' }),
    ])
    expect(state.error).toBe('boom')
    state = run([{ type: 'error.dismissed' }, { type: 'call.closed' }], state)
    expect(state.error).toBeNull()
    expect(state.status).toBe('ended')
  })

  it('follows the phases of a voice turn', () => {
    let state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
    ])
    expect(callPhase(state)).toBe('thinking') // waiting for the greeting
    state = run(
      [
        server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'Hi!', emotion: 'happy' }),
        { type: 'audio.started', turnId: 0, idx: 0 },
        server({ type: 'tutor.turn_end', turn_id: 0 }),
      ],
      state,
    )
    expect(callPhase(state)).toBe('speaking') // audio still playing after turn_end
    state = callReducer(state, { type: 'audio.idle' })
    expect(callPhase(state)).toBe('listening')
    state = callReducer(state, { type: 'vad.speech_start' })
    expect(callPhase(state)).toBe('user_speaking')
    state = callReducer(state, { type: 'vad.speech_end' })
    expect(callPhase(state)).toBe('thinking')
    state = callReducer(state, server({ type: 'transcript.user', turn_id: null, text: '' }))
    expect(callPhase(state)).toBe('listening') // nothing intelligible: no reply coming
    expect(state.entries).toHaveLength(1)
  })

  it('keeps only heard sentences after barge-in and ignores late ones', () => {
    let state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'One.', emotion: 'happy' }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 1, text: 'Two.', emotion: 'curious' }),
      { type: 'audio.started', turnId: 0, idx: 0 },
    ])
    expect(activeTutorTurn(state)).toBe(0)
    state = run(
      [
        { type: 'barge_in', turnId: 0, playedIdx: 0 },
        server({ type: 'tutor.sentence', turn_id: 0, idx: 2, text: 'Three.', emotion: 'happy' }),
      ],
      state,
    )
    expect(state.entries).toEqual([
      {
        kind: 'tutor',
        turnId: 0,
        done: true,
        interrupted: true,
        sentences: [{ idx: 0, text: 'One.', emotion: 'happy' }],
      },
    ])
    expect(state.tutorAudio).toBeNull()
    expect(activeTutorTurn(state)).toBeNull()
  })

  it('removes a reply that was interrupted before any of it played', () => {
    const state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'One.', emotion: 'happy' }),
      { type: 'barge_in', turnId: 0, playedIdx: null },
    ])
    expect(state.entries).toEqual([])
  })
})
