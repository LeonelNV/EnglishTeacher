/**
 * WebSocket protocol types (PLAN_V1.md, section 6).
 * Control messages are JSON with a `type` field; audio travels as binary frames.
 */

import { isEmotion, type Emotion } from '../avatar/emotions'

/** Where the browser opened the app (latency by origin on the metrics page). */
export type AppOrigin = 'pc' | 'lan' | 'tailnet' | 'other'

/** Free talk about a topic, a roleplay scene or a lesson (PLAN_V2.md, sections 5 to 7). */
export type CallMode = 'free' | 'roleplay' | 'lesson'

/** A roleplay's level, which the learner picks. */
export type Level = 'A2' | 'B1' | 'B2' | 'C1'

export type ClientMessage =
  | {
      type: 'session.start'
      mode?: CallMode
      topic?: string
      /** The roleplay scene and its level (mode 'roleplay'). */
      scenario_id?: string
      level?: Level
      test?: boolean
      origin?: AppOrigin
      /** False: continue a paused call without Aria speaking (to hang up). */
      reply?: boolean
    }
  /** Typed text in place of speech. */
  | { type: 'user.text'; text: string }
  /**
   * Speech confirmed by the VAD. During a reply (barge-in) it names the interrupted turn and
   * the last sentence whose audio had started (null: none), so unheard text is dropped.
   */
  | { type: 'user.speech_start'; turn_id?: number; played_idx?: number | null }
  /** Sent right after the turn's audio (binary PCM16 16 kHz frame). */
  | { type: 'user.speech_end'; client_ts: number }
  /** Latency the browser saw: its end-of-speech event to the reply's first sound. */
  | { type: 'client.metrics'; turn_id: number; end_to_audio_ms: number }
  | { type: 'session.end' }
  /** The app went to the background: stop for now (resumable), dropping unheard audio. */
  | { type: 'session.pause'; turn_id?: number; played_idx?: number | null }
  | { type: 'pong'; id: number }
  /** Lesson: go straight to the explanation (stops Aria like barge-in). */
  | { type: 'lesson.skip_warmup'; turn_id?: number; played_idx?: number | null }
  /** Lesson: say the current exercise again (only while nobody is talking). */
  | { type: 'lesson.repeat' }

export interface AudioCapabilities {
  /** The server transcribes speech (STT enabled). */
  input: boolean
  /** The server sends spoken replies (TTS enabled). */
  output: boolean
  input_sample_rate: number
  output_sample_rate: number
}

export type Area = 'grammar' | 'vocabulary' | 'fluency'

/** One correction of the learner's answer (`original` is quoted from what they said). */
export interface AnalyzedError {
  area: Area
  skill: string
  original: string
  correction: string
  /** Why, in Spanish. */
  explanation_es: string
  severity: 1 | 2 | 3
}

export interface FluencyStats {
  words: number
  wpm: number | null
  long_pauses: number
  avg_pause_ms: number | null
  fillers: number
  fragments: number
}

/** Background analysis of one answer: all the learner said between two replies. */
export interface AnalysisResult {
  type: 'analysis.result'
  /** The learner turns (transcript.user turn_id) the answer is made of. */
  turn_ids: number[]
  /** False when the analyzer failed: no corrections, but none were checked either. */
  ok: boolean
  /** The literal transcript that was analyzed. */
  transcript: string
  errors: AnalyzedError[]
  well_used: string[]
  /** Null for typed answers. */
  fluency: FluencyStats | null
}

/** A useful phrase of a roleplay scene, with its Spanish translation. */
export interface Phrase {
  en: string
  es: string
}

/** The roleplay part of the call summary. */
export interface RoleplaySummary {
  scenario_id: string
  title_es: string
  level?: Level
  complete: boolean
  goals: { id: string; es: string; met: boolean }[]
  /** The scene's useful phrases the learner never said. */
  phrases: Phrase[]
}

/** A lesson's phases, in order (PLAN_V2.md, section 6.3). */
export type LessonPhase = 'warmup' | 'explanation' | 'practice' | 'wrap_up'

/** How the evaluator rated a drill answer. */
export type DrillResult = 'correct' | 'partially_correct' | 'incorrect' | 'not_an_attempt'

/** Why a skill was chosen: its review is due, it's the weakest, or there's no data yet. */
export type LessonReason = 'due' | 'weakest' | 'starter'

export interface LessonExample {
  original: string
  correction: string
  explanation_es: string
}

/** The whole state of a lesson, sent whenever it changes. */
export interface LessonUpdate {
  type: 'lesson.update'
  phase: LessonPhase
  skills: { skill: string; area: Area; reason: LessonReason; score: number | null }[]
  /** Built from common mistakes of Spanish speakers: no data of the learner's own yet. */
  starter: boolean
  warmup_s: number
  /** Seconds of warm-up left when this was sent (0 after the warm-up). */
  warmup_left_s: number
  /** Added by the app when it arrives: Date.now() at the end of the warm-up. */
  warmup_ends_at?: number
  /**
   * Applies once Aria starts saying this sentence (the reply arrives long before it is
   * heard): the rule card stays until she gets to the first drill.
   */
  starts_at?: { turn_id: number; idx: number }
  /** The plan (explanation and drills) is ready. */
  ready: boolean
  /** The rule card, from the explanation on. */
  explanation:
    | {
        skill: string
        title_es: string
        rule_es: string
        /** The examples are the learner's own errors (else common mistakes). */
        own_examples: boolean
        examples: LessonExample[]
      }[]
    | null
  /** The drill to answer now (null outside the practice). */
  drill: {
    n: number
    skill: string
    type: 'transform' | 'use' | 'fix'
    shown: string
    /** What Aria says to set the task. */
    instruction: string
    /** The task in Spanish (empty in lessons planned before it existed). */
    task_es: string
    /** 1, or 2 for the second (and last) try. */
    attempt: number
  } | null
  attempts: {
    n: number
    attempt: number
    skill: string
    answer: string
    result: DrillResult
    feedback_es: string
  }[]
  /** Drills right on the first try so far. */
  right: number
  drills: number
}

/** The lesson part of the call summary. */
export interface LessonSummary {
  /** The practice was finished. */
  complete: boolean
  starter: boolean
  right: number
  done: number
  drills: number
  skills: {
    skill: string
    area: Area
    reason: LessonReason
    title_es: string | null
    score_before: number | null
    score_after: number | null
    /** Spaced review: the skill's box and next review (null: none yet). */
    box: number | null
    next_due: string | null
    /** Null: the practice wasn't finished. */
    passed: boolean | null
  }[]
  results: {
    n: number
    skill: string
    shown: string
    result: DrillResult
    first_result: DrillResult
    tries: number
    answer: string
  }[]
}

export interface SessionSummary {
  type: 'session.summary'
  /** Roleplay calls only. */
  roleplay?: RoleplaySummary
  /** Lesson calls only. */
  lesson?: LessonSummary
  strengths: { skill: string; area: Area | ''; count: number }[]
  focus_areas: {
    skill: string
    area: Area
    count: number
    example: { original: string; correction: string; explanation_es: string }
  }[]
  errors_by_area: Record<Area, number>
  stats: {
    answers: number
    words: number
    avg_words_per_answer: number | null
    wpm: number | null
    long_pauses: number
    avg_pause_ms: number | null
    fillers: number
  }
}

export type ServerMessage =
  /** `resumed`: the socket continues an earlier call (opened with ?resume=). */
  | {
      type: 'session.ready'
      session_id: string
      resumed?: boolean
      audio: AudioCapabilities
      /** Roleplay and lessons: seconds of silence before the call ends by itself once
       * Aria said goodbye (0: never). When a hint shows depends on the level. */
      roleplay?: { end_after_s?: number }
    }
  /** turn_id is null (and text empty) when the audio had no intelligible speech. */
  | { type: 'transcript.user'; turn_id: number | null; text: string }
  | { type: 'tutor.sentence'; turn_id: number; idx: number; text: string; emotion: Emotion }
  /** `closing`: Aria closed the roleplay scene in this reply (the app hangs up after it). */
  | { type: 'tutor.turn_end'; turn_id: number; closing?: boolean }
  /** `code` 'resume_failed': the call can't be continued (unknown or too old). */
  | { type: 'error'; message: string; code?: string }
  /** Network round trip: answer with a pong right away. */
  | { type: 'ping'; id: number }
  | AnalysisResult
  /** Roleplay: the goals met so far (ids, in order) after each learner answer. */
  | { type: 'goals.update'; met: string[]; complete: boolean }
  | LessonUpdate
  /** Sent after session.end, before the server closes the connection. */
  | SessionSummary

const SERVER_TYPES = new Set<string>([
  'session.ready',
  'transcript.user',
  'tutor.sentence',
  'tutor.turn_end',
  'error',
  'analysis.result',
  'session.summary',
  'ping',
  'goals.update',
  'lesson.update',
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
  if (msg.type === 'analysis.result') {
    if (!Array.isArray(msg.turn_ids) || !Array.isArray(msg.errors)) return null
    return {
      ...msg,
      ok: (data as { ok?: unknown }).ok !== false, // missing: an older server, results are real
      well_used: Array.isArray(msg.well_used) ? msg.well_used : [],
    }
  }
  if (msg.type === 'session.summary') {
    const ok = Array.isArray(msg.strengths) && Array.isArray(msg.focus_areas)
    return ok && typeof msg.stats === 'object' ? msg : null
  }
  if (msg.type === 'goals.update') {
    const complete = (data as { complete?: unknown }).complete === true
    return Array.isArray(msg.met) ? { ...msg, complete } : null
  }
  if (msg.type === 'lesson.update') {
    const ok = Array.isArray(msg.skills) && Array.isArray(msg.attempts)
    return ok && typeof msg.phase === 'string' ? msg : null
  }
  if (msg.type === 'tutor.sentence' && !isEmotion(msg.emotion)) {
    return { ...msg, emotion: 'neutral' }
  }
  return msg
}

/** The session socket's URL; `resume`: the id of a cut-off call to continue. */
export function sessionUrl(
  loc: Pick<Location, 'protocol' | 'host'> = window.location,
  resume?: string,
): string {
  const scheme = loc.protocol === 'https:' ? 'wss' : 'ws'
  const query = resume ? `?resume=${encodeURIComponent(resume)}` : ''
  return `${scheme}://${loc.host}/ws/session${query}`
}

/**
 * Where the app was opened from: this PC, the local network (a private IP), or
 * Tailscale (`*.ts.net`, a phone at home or away).
 */
export function appOrigin(hostname: string): AppOrigin {
  const host = hostname.toLowerCase().replace(/^\[|\]$/g, '')
  if (host === 'localhost' || host === '::1' || host.startsWith('127.')) return 'pc'
  if (host.endsWith('.ts.net')) return 'tailnet'
  if (
    /^10\./.test(host) ||
    /^192\.168\./.test(host) ||
    /^172\.(1[6-9]|2\d|3[01])\./.test(host) ||
    host.endsWith('.local')
  ) {
    return 'lan'
  }
  return 'other'
}
