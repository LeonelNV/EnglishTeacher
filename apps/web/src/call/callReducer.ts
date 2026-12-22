import type { Emotion } from '../avatar/emotions'
import type {
  AnalyzedError,
  AudioCapabilities,
  LessonUpdate,
  ServerMessage,
  SessionSummary,
} from '../ws/protocol'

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

/** Corrections for one answer, shown under its last learner message. */
export interface AnswerFeedback {
  turnIds: number[]
  /** False when the analysis failed: nothing to show. */
  ok: boolean
  errors: AnalyzedError[]
  wellUsed: string[]
}

/**
 * `summarizing`: hung up, waiting for the session summary (the mic and audio are off).
 * `paused`: cut off (app in the background, or reconnecting failed); it can be continued.
 * `reconnecting`: the connection dropped and the app is trying again by itself.
 */
export type CallStatus =
  'idle' | 'connecting' | 'active' | 'reconnecting' | 'paused' | 'summarizing' | 'ended'

/** Why a call is paused: the app went to the background, or the network was lost. */
export type PauseReason = 'background' | 'network'

/** What the call screen's status pill shows (the avatar's pose: avatar/avatarPose.ts). */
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
  /** Pauses inside the learner's turns so far (the avatar nods on each new one). */
  userPauses: number
  /** Sentence whose audio is playing right now. */
  tutorAudio: { turnId: number; idx: number } | null
  /** Last sentence that started playing (kept after it ends). */
  lastTutorAudio: { turnId: number; idx: number } | null
  /** Replies cut by barge-in: their late sentences are ignored. */
  interruptedTurns: number[]
  error: string | null
  feedback: AnswerFeedback[]
  /** Arrives after hang-up; null if analysis is off or the call dropped. */
  summary: SessionSummary | null
  pauseReason: PauseReason | null
  /** Current automatic reconnection attempt (1, 2, …) while `reconnecting`. */
  reconnectAttempt: number
  /** Roleplay: the goals met so far (null: not a roleplay, or no update yet). */
  goals: { met: string[]; complete: boolean } | null
  /** Roleplay: the latest reply in which Aria said goodbye at the end of the scene. */
  closingTurn: number | null
  /** Roleplay: seconds of silence after that goodbye before the call ends (0: never). */
  endAfterS: number
  /** Lesson: its phase, rule card, drill and results (null: not a lesson). */
  lesson: LessonUpdate | null
  /** An update waiting for Aria to reach the sentence it starts at (`starts_at`). */
  pendingLesson: LessonUpdate | null
}

export type CallAction =
  | { type: 'call.connecting' }
  | { type: 'call.closed' }
  | { type: 'call.hanging_up' }
  | { type: 'call.paused'; reason: PauseReason }
  | { type: 'call.reconnecting'; attempt: number }
  | { type: 'call.resume_failed'; message: string }
  | { type: 'summary.dismissed' }
  | { type: 'user.sent' }
  /** Lesson: "skip warm-up" was sent; Aria starts explaining next. */
  | { type: 'lesson.skipping' }
  | { type: 'vad.speech_start' }
  | { type: 'vad.speech_end' }
  | { type: 'vad.pause' }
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
  userPauses: 0,
  tutorAudio: null,
  lastTutorAudio: null,
  interruptedTurns: [],
  error: null,
  feedback: [],
  summary: null,
  pauseReason: null,
  reconnectAttempt: 0,
  goals: null,
  closingTurn: null,
  endAfterS: 0,
  lesson: null,
  pendingLesson: null,
}

export function callPhase(state: CallState): CallPhase {
  if (state.userSpeaking) return 'user_speaking'
  if (state.tutorAudio) return 'speaking'
  if (state.waitingForTutor) return 'thinking'
  return 'listening'
}

/**
 * True while the call should end by itself: Aria said goodbye at the end of a roleplay
 * scene, her goodbye finished playing and the learner is silent (CallPage hangs up after
 * `endAfterS` of this).
 */
export function sceneEnding(state: CallState): boolean {
  if (state.closingTurn === null || state.endAfterS <= 0 || state.status !== 'active') {
    return false
  }
  const last = state.entries.at(-1)
  return (
    last?.kind === 'tutor' &&
    last.turnId === state.closingTurn &&
    last.done &&
    state.pendingSends === 0 &&
    callPhase(state) === 'listening'
  )
}

/** Each analyzed answer, keyed by its last learner turn (where its corrections go). */
export function feedbackByTurn(state: CallState): Map<number, AnswerFeedback> {
  return new Map(state.feedback.map((f) => [f.turnIds.at(-1) ?? -1, f]))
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
    case 'call.hanging_up':
      return {
        ...state,
        status: 'summarizing',
        waitingForTutor: false,
        pendingSends: 0,
        userSpeaking: false,
        tutorAudio: null,
        error: null,
      }
    case 'call.paused':
      return { ...interrupted(state), status: 'paused', pauseReason: action.reason }
    case 'call.reconnecting':
      return { ...interrupted(state), status: 'reconnecting', reconnectAttempt: action.attempt }
    case 'call.resume_failed':
      return {
        ...interrupted(state),
        status: 'ended',
        summary: null,
        pauseReason: null,
        error: action.message,
      }
    case 'summary.dismissed':
      return { ...state, summary: null }
    case 'user.sent':
      return { ...state, waitingForTutor: true, pendingSends: state.pendingSends + 1, error: null }
    case 'lesson.skipping':
      return { ...state, waitingForTutor: true, error: null }
    case 'vad.speech_start':
      return { ...state, userSpeaking: true }
    case 'vad.pause':
      return state.userSpeaking ? { ...state, userPauses: state.userPauses + 1 } : state
    case 'vad.speech_end':
      return {
        ...state,
        userSpeaking: false,
        waitingForTutor: true,
        pendingSends: state.pendingSends + 1,
        error: null,
      }
    case 'audio.started': {
      const playing = { turnId: action.turnId, idx: action.idx }
      const next = { ...state, tutorAudio: playing, lastTutorAudio: playing }
      return reached(playing, state.pendingLesson) ? applyPendingLesson(next) : next
    }
    case 'audio.idle':
      // Everything Aria said has been heard: a waiting update is due.
      return applyPendingLesson({ ...state, tutorAudio: null })
    case 'barge_in':
      return applyPendingLesson(applyBargeIn(state, action.turnId, action.playedIdx))
    case 'error.shown':
      return { ...state, error: action.message }
    case 'error.dismissed':
      return { ...state, error: null }
    case 'server':
      return applyServerMessage(state, action.msg)
  }
}

/** The call stopped mid-way: nothing is playing, pending or being said any more. */
function interrupted(state: CallState): CallState {
  return {
    ...state,
    waitingForTutor: false,
    pendingSends: 0,
    userSpeaking: false,
    tutorAudio: null,
    entries: state.entries.map((e) => (e.kind === 'tutor' && !e.done ? { ...e, done: true } : e)),
  }
}

/** True once `played` is at or past the sentence the update starts at. */
function reached(
  played: { turnId: number; idx: number } | null,
  update: LessonUpdate | null,
): boolean {
  const at = update?.starts_at
  if (!played || !at) return false
  return played.turnId > at.turn_id || (played.turnId === at.turn_id && played.idx >= at.idx)
}

function applyPendingLesson(state: CallState): CallState {
  return state.pendingLesson
    ? { ...state, lesson: state.pendingLesson, pendingLesson: null }
    : state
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
      // Hanging up a paused call reconnects only to get the summary.
      if (state.status === 'summarizing') return state
      return {
        ...state,
        status: 'active',
        sessionId: msg.session_id,
        audio: msg.audio,
        pauseReason: null,
        reconnectAttempt: 0,
        error: null,
        endAfterS: msg.roleplay?.end_after_s ?? 0,
        // A resumed call: Aria speaks first (welcome back, or her answer).
        waitingForTutor: msg.resumed ? true : state.waitingForTutor,
      }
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
    case 'tutor.turn_end': {
      // Without Aria's voice (text only), a waiting update is due at the end of its reply.
      const due = !state.audio?.output && state.pendingLesson?.starts_at?.turn_id === msg.turn_id
      return {
        ...(due ? applyPendingLesson(state) : state),
        // A reply interrupted by a new message ends before that message's transcript
        // arrives: keep waiting for the reply to the new message.
        waitingForTutor: state.pendingSends > 0,
        closingTurn: msg.closing ? msg.turn_id : state.closingTurn,
        entries: state.entries.map((e) =>
          e.kind === 'tutor' && e.turnId === msg.turn_id ? { ...e, done: true } : e,
        ),
      }
    }
    case 'analysis.result': {
      const feedback: AnswerFeedback = {
        turnIds: msg.turn_ids,
        ok: msg.ok,
        errors: msg.errors,
        wellUsed: msg.well_used,
      }
      return { ...state, feedback: [...state.feedback, feedback] }
    }
    case 'session.summary': {
      return { ...state, summary: msg }
    }
    case 'goals.update':
      return { ...state, goals: { met: msg.met, complete: msg.complete } }
    case 'lesson.update':
      if (msg.starts_at && !reached(state.lastTutorAudio, msg)) {
        return { ...state, pendingLesson: msg }
      }
      return { ...state, lesson: msg, pendingLesson: null }
    case 'ping':
      return state // answered by VoiceCall
    case 'error':
      if (state.status === 'summarizing') return state
      // A rejected message never gets a transcript; a failed reply still sends turn_end.
      return { ...state, error: msg.message, pendingSends: 0, waitingForTutor: false }
  }
}
