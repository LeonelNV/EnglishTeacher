/** Lesson mode (PLAN_V2.md, section 6): what the next lesson teaches and how to show it. */

import type { Area, DrillResult, LessonPhase, LessonReason, LessonUpdate } from '../ws/protocol'

/** A skill the next lesson teaches (GET /api/lesson/next). */
export interface LessonChoice {
  skill: string
  area: Area
  reason: LessonReason
  /** 0-1; null when there is not enough data yet (a common mistake). */
  score: number | null
  n_observations: number
  next_due: string | null
}

export interface NextLesson {
  skills: LessonChoice[]
  starter: boolean
  warmup_s: number
  drills: number
}

export function parseNextLesson(data: unknown): NextLesson | null {
  if (typeof data !== 'object' || data === null) return null
  const next = data as Partial<NextLesson>
  if (!Array.isArray(next.skills) || typeof next.warmup_s !== 'number') return null
  if (typeof next.drills !== 'number') return null
  return {
    skills: next.skills,
    starter: next.starter === true,
    warmup_s: next.warmup_s,
    drills: next.drills,
  }
}

/** Why Aria picked the skill, for the start screen. */
export function reasonText(choice: Pick<LessonChoice, 'reason' | 'score'>): string {
  if (choice.reason === 'due') return 'Due for review'
  if (choice.reason === 'starter') return 'A common one for Spanish speakers'
  return choice.score === null
    ? 'Your weakest skill'
    : `Your weakest skill · ${String(Math.round(choice.score * 100))}/100`
}

export const LESSON_STEPS: { phase: LessonPhase; label: string }[] = [
  { phase: 'warmup', label: 'Warm-up' },
  { phase: 'explanation', label: 'Explanation' },
  { phase: 'practice', label: 'Practice' },
  { phase: 'wrap_up', label: 'Wrap-up' },
]

export function stepIndex(phase: LessonPhase): number {
  return LESSON_STEPS.findIndex((s) => s.phase === phase)
}

/** "2:05" */
export function formatCountdown(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds))
  return `${String(Math.floor(s / 60))}:${String(s % 60).padStart(2, '0')}`
}

export const DRILL_TYPE_LABEL: Record<'transform' | 'use' | 'fix', string> = {
  transform: 'Change the sentence',
  use: 'Answer using it',
  fix: 'Fix the mistake',
}

export const RESULT_LABEL: Record<DrillResult, string> = {
  correct: 'Correct',
  partially_correct: 'Almost',
  incorrect: 'Not yet',
  not_an_attempt: 'Skipped',
}

/** The latest graded answer, if it belongs to the drill on screen or the one just done. */
export function latestAttempt(lesson: LessonUpdate): LessonUpdate['attempts'][number] | null {
  const last = lesson.attempts.at(-1)
  if (!last) return null
  const current = lesson.drill?.n ?? lesson.drills + 1
  return last.n === current || last.n === current - 1 ? last : null
}

/** "tomorrow", "in 3 days", or a date past two weeks. */
export function formatDue(iso: string, now: Date = new Date()): string {
  const due = new Date(iso)
  const days = Math.round((startOfDay(due) - startOfDay(now)) / 86_400_000)
  if (days <= 0) return 'today'
  if (days === 1) return 'tomorrow'
  if (days <= 14) return `in ${String(days)} days`
  return due.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
}

// "double", “curly” or 'single' quotes; apostrophes (don't) are not quotes. The same
// rule as the server's, which says quoted text apart (apps/api/app/services/speech.py).
const QUOTE = /"([^"]+)"|“([^”]+)”|(?<![\w'])'([^']+)'(?![\w'])/g

/** The text Aria quotes in a sentence. */
export function quotesIn(text: string): string[] {
  return [...text.matchAll(QUOTE)].map((m) =>
    ((m.slice(1) as (string | undefined)[]).find(Boolean) ?? '').trim(),
  )
}

function words(text: string): string {
  return (text.toLowerCase().match(/[a-z0-9']+/g) ?? []).join(' ')
}

/** True if `sentence` (what Aria is saying) quotes `text`, or a part of it. */
export function quotes(sentence: string | null, text: string): boolean {
  const target = words(text)
  if (!sentence || !target) return false
  return quotesIn(sentence).some((q) => {
    const quoted = words(q)
    return quoted !== '' && (quoted === target || ` ${target} `.includes(` ${quoted} `))
  })
}

/** True while Aria is saying the drill: its sentence as a quote, or her question. */
export function sayingDrill(sentence: string | null, shown: string): boolean {
  if (!sentence) return false
  return quotes(sentence, shown) || (words(shown) !== '' && words(sentence).includes(words(shown)))
}
