/**
 * WebSocket protocol types (PLAN_V1.md, section 6).
 * Control messages are JSON with a `type` field; audio travels as binary frames.
 */

import { isEmotion, type Emotion } from '../avatar/emotions'

export type ClientMessage =
  | { type: 'session.start'; topic?: string; test?: boolean }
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

export interface SessionSummary {
  type: 'session.summary'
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
  | { type: 'session.ready'; session_id: string; audio: AudioCapabilities }
  /** turn_id is null (and text empty) when the audio had no intelligible speech. */
  | { type: 'transcript.user'; turn_id: number | null; text: string }
  | { type: 'tutor.sentence'; turn_id: number; idx: number; text: string; emotion: Emotion }
  | { type: 'tutor.turn_end'; turn_id: number }
  | { type: 'error'; message: string }
  | AnalysisResult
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
  if (msg.type === 'tutor.sentence' && !isEmotion(msg.emotion)) {
    return { ...msg, emotion: 'neutral' }
  }
  return msg
}

export function sessionUrl(loc: Pick<Location, 'protocol' | 'host'> = window.location): string {
  const scheme = loc.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${loc.host}/ws/session`
}
