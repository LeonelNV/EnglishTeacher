import type { Emotion } from '../avatar/emotions'
import type { ServerMessage } from '../ws/protocol'

export interface TutorSentence {
  idx: number
  text: string
  emotion: Emotion
}

export type ChatEntry =
  | { kind: 'user'; turnId: number; text: string }
  | { kind: 'tutor'; turnId: number; sentences: TutorSentence[]; done: boolean }

export type CallStatus = 'idle' | 'connecting' | 'active' | 'ended'

export interface ChatState {
  status: CallStatus
  sessionId: string | null
  entries: ChatEntry[]
  /** True between sending a message (or starting) and the tutor's turn_end. */
  waitingForTutor: boolean
  /** Messages sent whose transcript.user has not arrived yet. */
  pendingSends: number
  error: string | null
}

export type ChatAction =
  | { type: 'call.connecting' }
  | { type: 'call.closed' }
  | { type: 'user.sent' }
  | { type: 'error.dismissed' }
  | { type: 'server'; msg: ServerMessage }

export const initialChatState: ChatState = {
  status: 'idle',
  sessionId: null,
  entries: [],
  waitingForTutor: false,
  pendingSends: 0,
  error: null,
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'call.connecting':
      return { ...initialChatState, status: 'connecting', waitingForTutor: true }
    case 'call.closed':
      return {
        ...state,
        status: state.status === 'idle' ? 'idle' : 'ended',
        waitingForTutor: false,
        pendingSends: 0,
      }
    case 'user.sent':
      return { ...state, waitingForTutor: true, pendingSends: state.pendingSends + 1, error: null }
    case 'error.dismissed':
      return { ...state, error: null }
    case 'server':
      return applyServerMessage(state, action.msg)
  }
}

function applyServerMessage(state: ChatState, msg: ServerMessage): ChatState {
  switch (msg.type) {
    case 'session.ready':
      return { ...state, status: 'active', sessionId: msg.session_id }
    case 'transcript.user':
      return {
        ...state,
        pendingSends: Math.max(0, state.pendingSends - 1),
        entries: [...state.entries, { kind: 'user', turnId: msg.turn_id, text: msg.text }],
      }
    case 'tutor.sentence': {
      const sentence = { idx: msg.idx, text: msg.text, emotion: msg.emotion }
      const last = state.entries.at(-1)
      if (last?.kind === 'tutor' && last.turnId === msg.turn_id) {
        const updated = { ...last, sentences: [...last.sentences, sentence] }
        return { ...state, entries: [...state.entries.slice(0, -1), updated] }
      }
      return {
        ...state,
        entries: [
          ...state.entries,
          { kind: 'tutor', turnId: msg.turn_id, sentences: [sentence], done: false },
        ],
      }
    }
    case 'tutor.turn_end':
      return {
        ...state,
        // A reply interrupted by a new message ends before that message's transcript
        // arrives: keep waiting for the reply to the new message.
        waitingForTutor: state.pendingSends > 0,
        entries: state.entries.map((e) =>
          e.kind === 'tutor' && e.turnId === msg.turn_id ? { ...e, done: true } : e,
        ),
      }
    case 'error':
      // A rejected message never gets a transcript; a failed reply still sends turn_end.
      return { ...state, error: msg.message, pendingSends: 0, waitingForTutor: false }
  }
}
