import { describe, expect, it } from 'vitest'

import type { ServerMessage } from '../ws/protocol'
import { chatReducer, initialChatState, type ChatAction, type ChatState } from './chatReducer'

const server = (msg: ServerMessage): ChatAction => ({ type: 'server', msg })

function run(actions: ChatAction[], state: ChatState = initialChatState): ChatState {
  return actions.reduce(chatReducer, state)
}

describe('chatReducer', () => {
  it('builds a conversation from server messages', () => {
    const state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1' }),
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
      server({ type: 'session.ready', session_id: 's1' }),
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
    const after = chatReducer(state, server({ type: 'tutor.turn_end', turn_id: 4 }))
    expect(after.waitingForTutor).toBe(false)
  })

  it('records errors and marks the call ended when closed', () => {
    let state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1' }),
      server({ type: 'error', message: 'boom' }),
    ])
    expect(state.error).toBe('boom')
    state = run([{ type: 'error.dismissed' }, { type: 'call.closed' }], state)
    expect(state.error).toBeNull()
    expect(state.status).toBe('ended')
  })
})
