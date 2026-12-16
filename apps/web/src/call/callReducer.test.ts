import { describe, expect, it } from 'vitest'

import { ANALYSIS, SUMMARY } from '../analysis/fixtures'
import type { ServerMessage } from '../ws/protocol'
import {
  activeTutorTurn,
  callPhase,
  callReducer,
  feedbackByTurn,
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

describe('analysis and summary', () => {
  const inCall: CallAction[] = [
    { type: 'call.connecting' },
    server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
  ]

  it("puts an answer's corrections under its last learner turn", () => {
    const state = run([
      ...inCall,
      server(ANALYSIS),
      server({ ...ANALYSIS, turn_ids: [4], ok: false, errors: [] }),
    ])
    const byTurn = feedbackByTurn(state)
    expect([...byTurn.keys()]).toEqual([2, 4])
    expect(byTurn.get(2)).toEqual({
      turnIds: [1, 2],
      ok: true,
      errors: ANALYSIS.errors,
      wellUsed: ['present_continuous'],
    })
    expect(byTurn.get(4)?.ok).toBe(false)
  })

  it('waits for the summary after hang-up and keeps it once the call closes', () => {
    let state = run([...inCall, { type: 'vad.speech_start' }, { type: 'call.hanging_up' }])
    expect(state.status).toBe('summarizing')
    expect(state.userSpeaking).toBe(false)
    expect(callPhase(state)).toBe('listening')
    // A late error from the cancelled reply is not shown on the summary screen.
    state = run([server({ type: 'error', message: 'oops' }), server(SUMMARY)], state)
    expect(state.error).toBeNull()
    state = run([{ type: 'call.closed' }], state)
    expect(state.status).toBe('ended')
    expect(state.summary).toEqual(SUMMARY)
    state = run([{ type: 'summary.dismissed' }], state)
    expect(state.summary).toBeNull()
  })

  it('ends without a summary when the server closes without one', () => {
    const state = run([...inCall, { type: 'call.hanging_up' }, { type: 'call.closed' }])
    expect(state.status).toBe('ended')
    expect(state.summary).toBeNull()
  })

  it('starts the next call clean', () => {
    const state = run([
      ...inCall,
      server(ANALYSIS),
      server(SUMMARY),
      { type: 'call.closed' },
      { type: 'call.connecting' },
    ])
    expect(state.feedback).toEqual([])
    expect(state.summary).toBeNull()
  })
})

describe('paused and resumed calls', () => {
  const inCall = (): CallState =>
    run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'Hey!', emotion: 'happy' }),
      { type: 'audio.started', turnId: 0, idx: 0 },
    ])

  it('pausing stops everything in flight but keeps the conversation', () => {
    const state = run([{ type: 'call.paused', reason: 'background' }], inCall())
    expect(state.status).toBe('paused')
    expect(state.pauseReason).toBe('background')
    expect(state.tutorAudio).toBeNull()
    expect(state.waitingForTutor).toBe(false)
    expect(state.entries).toHaveLength(1)
    expect(state.entries[0]).toMatchObject({ kind: 'tutor', done: true })
    expect(state.sessionId).toBe('s1')
  })

  it('reconnects, then continues the same call', () => {
    const dropped = run([{ type: 'call.reconnecting', attempt: 2 }], inCall())
    expect(dropped.status).toBe('reconnecting')
    expect(dropped.reconnectAttempt).toBe(2)
    const back = run(
      [server({ type: 'session.ready', session_id: 's1', resumed: true, audio: AUDIO })],
      dropped,
    )
    expect(back.status).toBe('active')
    expect(back.reconnectAttempt).toBe(0)
    expect(back.waitingForTutor).toBe(true) // Aria welcomes the learner back
    expect(back.entries).toHaveLength(1)
  })

  it('hanging up a paused call waits for the summary, not a new conversation', () => {
    const state = run(
      [
        { type: 'call.paused', reason: 'network' },
        { type: 'call.hanging_up' },
        server({ type: 'session.ready', session_id: 's1', resumed: true, audio: AUDIO }),
      ],
      inCall(),
    )
    expect(state.status).toBe('summarizing')
  })

  it('a call that can no longer be resumed ends with a message', () => {
    const state = run(
      [
        { type: 'call.paused', reason: 'background' },
        { type: 'call.resume_failed', message: 'x' },
      ],
      inCall(),
    )
    expect(state.status).toBe('ended')
    expect(state.error).toBe('x')
    expect(state.summary).toBeNull()
  })
})
