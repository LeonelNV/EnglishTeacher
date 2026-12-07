import type { Emotion } from '../avatar/emotions'
import type { AudioCapabilities, ServerMessage } from '../ws/protocol'

export interface TutorSentence {
  idx: number
  text: string
  emotion: Emotion
}

export type ChatEntry =
  | { kind: 'user'; turnId: number; text: string }
  | {
      kind: 'tutor'
      turnId: number
      sentences: TutorSentence[]
      done: boolean
      /** Cut by barge-in: only the sentences the learner heard are kept. */
      interrupted: boolean
    }

export type CallStatus = 'idle' | 'connecting' | 'active' | 'ended'

/** What the call screen shows (and, in phase 3, what the avatar does). */
export type CallPhase = 'listening' | 'user_speaking' | 'thinking' | 'speaking'

export interface CallState {
  status: CallStatus
  sessionId: string | null
  audio: AudioCapabilities | null
  entries: ChatEntry[]
  /** True from the learner's turn (or the call start) until the reply's turn_end. */
  waitingForTutor: boolean
  /** Turns sent (text or audio) whose transcript.user has not arrived yet. */
  pendingSends: number
  userSpeaking: boolean
  /** Sentence whose audio is playing right now. */
  tutorAudio: { turnId: number; idx: number } | null
  /** Replies cut by barge-in: their late sentences are ignored. */
  interruptedTurns: number[]
  error: string | null
}

export type CallAction =
  | { type: 'call.connecting' }
  | { type: 'call.closed' }
  | { type: 'user.sent' }
  | { type: 'vad.speech_start' }
  | { type: 'vad.speech_end' }
  | { type: 'audio.started'; turnId: number; idx: number }
  | { type: 'audio.idle' }
  | { type: 'barge_in'; turnId: number; playedIdx: number | null }
  | { type: 'error.shown'; message: string }
  | { type: 'error.dismissed' }
  | { type: 'server'; msg: ServerMessage }

export const initialCallState: CallState = {
  status: 'idle',
  sessionId: null,
  audio: null,
  entries: [],
  waitingForTutor: false,
  pendingSends: 0,
  userSpeaking: false,
  tutorAudio: null,
  interruptedTurns: [],
  error: null,
}

export function callPhase(state: CallState): CallPhase {
  if (state.userSpeaking) return 'user_speaking'
  if (state.tutorAudio) return 'speaking'
  if (state.waitingForTutor) return 'thinking'
  return 'listening'
}

/** The reply still being generated, if any (its turn_end has not arrived). */
export function activeTutorTurn(state: CallState): number | null {
  const last = state.entries.findLast((e) => e.kind === 'tutor')
  return last && !last.done ? last.turnId : null
}

export function callReducer(state: CallState, action: CallAction): CallState {
  switch (action.type) {
    case 'call.connecting':
      return { ...initialCallState, status: 'connecting', waitingForTutor: true }
    case 'call.closed':
      return {
        ...state,
        status: state.status === 'idle' ? 'idle' : 'ended',
        waitingForTutor: false,
        pendingSends: 0,
        userSpeaking: false,
        tutorAudio: null,
      }
    case 'user.sent':
      return { ...state, waitingForTutor: true, pendingSends: state.pendingSends + 1, error: null }
    case 'vad.speech_start':
      return { ...state, userSpeaking: true }
    case 'vad.speech_end':
      return {
        ...state,
        userSpeaking: false,
        waitingForTutor: true,
        pendingSends: state.pendingSends + 1,
        error: null,
      }
    case 'audio.started':
      return { ...state, tutorAudio: { turnId: action.turnId, idx: action.idx } }
    case 'audio.idle':
      return { ...state, tutorAudio: null }
    case 'barge_in':
      return applyBargeIn(state, action.turnId, action.playedIdx)
    case 'error.shown':
      return { ...state, error: action.message }
    case 'error.dismissed':
      return { ...state, error: null }
    case 'server':
      return applyServerMessage(state, action.msg)
  }
}

function applyBargeIn(state: CallState, turnId: number, playedIdx: number | null): CallState {
  const entries = state.entries.flatMap((e): ChatEntry[] => {
    if (e.kind !== 'tutor' || e.turnId !== turnId) return [e]
    const heard = e.sentences.filter((s) => playedIdx !== null && s.idx <= playedIdx)
    return heard.length ? [{ ...e, sentences: heard, done: true, interrupted: true }] : []
  })
  return {
    ...state,
    entries,
    tutorAudio: null,
    interruptedTurns: [...state.interruptedTurns, turnId],
  }
}

function applyServerMessage(state: CallState, msg: ServerMessage): CallState {
  switch (msg.type) {
    case 'session.ready':
      return { ...state, status: 'active', sessionId: msg.session_id, audio: msg.audio }
    case 'transcript.user': {
      const pendingSends = Math.max(0, state.pendingSends - 1)
      if (msg.turn_id === null) {
        // Nothing intelligible was heard: no reply is coming for it.
        return { ...state, pendingSends, waitingForTutor: pendingSends > 0 }
      }
      return {
        ...state,
        pendingSends,
        entries: [...state.entries, { kind: 'user', turnId: msg.turn_id, text: msg.text }],
      }
    }
    case 'tutor.sentence': {
      if (state.interruptedTurns.includes(msg.turn_id)) return state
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
          {
            kind: 'tutor',
            turnId: msg.turn_id,
            sentences: [sentence],
            done: false,
            interrupted: false,
          },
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
