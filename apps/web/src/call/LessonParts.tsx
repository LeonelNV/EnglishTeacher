/**
 * Lesson pieces of the call screen: what Aria picked (start screen), the phases with the
 * warm-up countdown, the rule card and the drill card.
 */

import { useEffect, useState } from 'react'

import { skillLabel } from '../analysis/skills'
import { CheckIcon, ChevronIcon } from '../design/icons'
import { useJson } from '../views/api'
import type { DrillResult, LessonUpdate } from '../ws/protocol'
import {
  DRILL_TYPE_LABEL,
  formatCountdown,
  latestAttempt,
  LESSON_STEPS,
  parseNextLesson,
  quotes,
  reasonText,
  RESULT_LABEL,
  sayingDrill,
  stepIndex,
} from './lesson'

/** Start screen: the skill Aria picked for the next lesson, and why. */
export function LessonPicker() {
  // Fetched each time the start screen shows: the last lesson may have changed the choice.
  const next = useJson('/api/lesson/next', parseNextLesson)
  if (next.status === 'loading') {
    return <p className="text-sm text-muted">Choosing what to practice…</p>
  }
  if (next.status === 'error') {
    return (
      <p role="alert" className="text-sm text-wrong">
        {next.message}
      </p>
    )
  }
  const { skills, starter, warmup_s: warmup, drills } = next.data
  const minutes = Math.round(warmup / 60)
  return (
    <section
      aria-label="Next lesson"
      data-testid="lesson-picker"
      className="rounded-2xl border border-line bg-surface-soft p-4"
    >
      <p className="text-xs font-semibold tracking-wide text-muted uppercase">Aria picked</p>
      {skills.map((choice) => (
        <div key={choice.skill} className="mt-1">
          <p className="heading text-xl">{skillLabel(choice.skill)}</p>
          <p className="text-sm text-muted">{reasonText(choice)}</p>
        </div>
      ))}
      <p className="mt-3 text-sm">
        {minutes > 0 ? `A ${String(minutes)}-minute warm-up chat, ` : 'A short warm-up chat, '}a
        quick explanation with {starter ? 'common mistakes' : 'your own mistakes'}, then {drills}{' '}
        spoken exercises.
      </p>
      {starter && (
        <p className="mt-2 rounded-xl border border-note-line bg-note px-3 py-2 text-sm">
          There isn't enough data from your calls yet, so this lesson uses common mistakes of
          Spanish speakers.
        </p>
      )}
    </section>
  )
}

/** The current time, every second while `active`. */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => {
      setNow(Date.now())
    }, 1000)
    return () => {
      clearInterval(timer)
    }
  }, [active])
  return now
}

/** What the warm-up line says: time left, or what happens next. */
function WarmupStatus({ lesson }: { lesson: LessonUpdate }) {
  const endsAt = lesson.warmup_ends_at
  const now = useNow(endsAt !== undefined)
  const left = endsAt === undefined ? lesson.warmup_left_s : (endsAt - now) / 1000
  if (left > 0) return <span className="tabular-nums">{formatCountdown(left)} left</span>
  return (
    <span>{lesson.ready ? 'The lesson starts after your answer' : 'Preparing the lesson…'}</span>
  )
}

/** The four phases, with the current one highlighted. */
function Steps({ lesson }: { lesson: LessonUpdate }) {
  const current = stepIndex(lesson.phase)
  return (
    <ol className="flex items-center gap-1.5" aria-label="Lesson phases">
      {LESSON_STEPS.map((step, i) => {
        const done = i < current
        const now = i === current
        return (
          <li
            key={step.phase}
            aria-current={now ? 'step' : undefined}
            className={`flex min-w-0 flex-1 flex-col items-center gap-1 text-center text-[11px] font-semibold ${
              now ? 'text-ink' : 'text-muted'
            }`}
          >
            <span
              className={`h-1.5 w-full rounded-full ${
                done ? 'bg-fixed' : now ? 'bg-primary' : 'bg-line'
              }`}
            />
            {step.label}
          </li>
        )
      })}
    </ol>
  )
}

/** Computer: the lesson beside Aria (skill, phases, warm-up time and "Skip warm-up"). */
export function LessonCard(props: { lesson: LessonUpdate; canSkip: boolean; onSkip: () => void }) {
  const { lesson } = props
  return (
    <section aria-label="Lesson" className="card flex flex-col gap-3 p-4" data-testid="lesson-card">
      <div>
        <p className="text-xs font-semibold tracking-wide text-muted uppercase">Lesson</p>
        <p className="font-semibold">{lesson.skills.map((s) => skillLabel(s.skill)).join(' + ')}</p>
      </div>
      <Steps lesson={lesson} />
      {lesson.phase === 'warmup' && (
        <>
          <p className="text-sm text-muted">
            Warm-up chat · <WarmupStatus lesson={lesson} />
          </p>
          <button
            type="button"
            onClick={props.onSkip}
            disabled={!props.canSkip}
            className="btn btn-quiet px-4 text-sm"
          >
            Skip warm-up
          </button>
        </>
      )}
      {lesson.phase === 'practice' && (
        <p className="text-sm text-muted" data-testid="lesson-score">
          {lesson.right} right on the first try so far
        </p>
      )}
      {lesson.phase === 'wrap_up' && (
        <p className="flex items-center gap-1.5 text-sm font-semibold text-fixed">
          <CheckIcon /> Practice done · {lesson.right}/{lesson.drills} on the first try
        </p>
      )}
    </section>
  )
}

/** Phone: a pill with the phase (it opens the rule card) and "Skip" in the warm-up. */
export function LessonPill(props: { lesson: LessonUpdate; canSkip: boolean; onSkip: () => void }) {
  const { lesson } = props
  const [open, setOpen] = useState(false)
  const label = LESSON_STEPS[stepIndex(lesson.phase)]?.label ?? ''
  const hasRule = lesson.explanation !== null
  return (
    <div className="flex w-full max-w-sm flex-col items-center gap-2">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => {
            setOpen(!open)
          }}
          disabled={!hasRule}
          aria-expanded={hasRule ? open : undefined}
          data-testid="lesson-pill"
          className="chip min-h-11 shadow-card disabled:opacity-100"
        >
          <span>
            {label}
            {lesson.phase === 'warmup' && (
              <>
                {' · '}
                <WarmupStatus lesson={lesson} />
              </>
            )}
            {lesson.phase === 'practice' && lesson.drill && (
              <> · {`${String(lesson.drill.n)}/${String(lesson.drills)}`}</>
            )}
          </span>
          {hasRule && (
            <>
              <span className="text-muted">Rule</span>
              <ChevronIcon className={`h-4 w-4 text-muted ${open ? '' : 'rotate-180'}`} />
            </>
          )}
        </button>
        {lesson.phase === 'warmup' && (
          <button
            type="button"
            onClick={props.onSkip}
            disabled={!props.canSkip}
            className="chip min-h-11 shadow-card disabled:opacity-45"
          >
            Skip
          </button>
        )}
      </div>
      {open && hasRule && <RuleCard lesson={lesson} />}
    </div>
  )
}

/** The rule in Spanish with the examples (error → correction). */
export function RuleCard({
  lesson,
  compact = false,
  speaking = null,
}: {
  lesson: LessonUpdate
  compact?: boolean
  /** The sentence Aria is saying: the example she quotes lights up. */
  speaking?: string | null
}) {
  if (!lesson.explanation) return null
  return (
    <div className="flex w-full max-w-sm flex-col gap-2">
      {lesson.explanation.map((card) => (
        <section
          key={card.skill}
          aria-label="Rule"
          data-testid="rule-card"
          // On a phone it leaves room for Aria below; the rest scrolls.
          className={`card appear overflow-y-auto p-4 ${compact ? 'max-h-[34vh]' : 'max-h-[45vh]'}`}
        >
          <p className="text-xs font-semibold tracking-wide text-muted uppercase">
            {skillLabel(card.skill)}
          </p>
          <h3 className="heading text-lg" lang="es">
            {card.title_es}
          </h3>
          <p className="text-sm" lang="es">
            {card.rule_es}
          </p>
          {card.examples.length > 0 && (
            <>
              <p className="mt-3 mb-1 text-xs font-semibold text-muted">
                {card.own_examples ? 'From your calls' : 'Common mistakes'}
              </p>
              <ul className="space-y-2">
                {card.examples.map((e) => {
                  const quoted = quotes(speaking, e.original) || quotes(speaking, e.correction)
                  return (
                    <li
                      key={e.original}
                      data-speaking={quoted || undefined}
                      className={`-mx-2 rounded-lg px-2 py-1 text-sm transition-colors ${quoted ? 'bg-primary-soft' : ''}`}
                    >
                      <del className="text-wrong decoration-wrong/50">{e.original}</del>
                      <span aria-hidden className="mx-1.5 text-muted">
                        →
                      </span>
                      <ins className="font-semibold text-fixed no-underline">{e.correction}</ins>
                      <span className="block text-muted" lang="es">
                        {e.explanation_es}
                      </span>
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </section>
      ))}
    </div>
  )
}

const RESULT_STYLE: Record<DrillResult, string> = {
  correct: 'bg-good-soft text-fixed',
  partially_correct: 'bg-note text-ink',
  incorrect: 'bg-note text-wrong',
  not_an_attempt: 'bg-surface-soft text-muted',
}

/** The drill to answer now, and how the last answer went. */
export function DrillCard(props: {
  lesson: LessonUpdate
  /** The sentence Aria is saying: the drill lights up while she says it. */
  speaking?: string | null
  /** "Repeat": only while nobody is talking. */
  canRepeat?: boolean
  onRepeat?: () => void
}) {
  const { lesson, speaking = null } = props
  const drill = lesson.drill
  const last = latestAttempt(lesson)
  const saying = drill !== null && sayingDrill(speaking, drill.shown)
  if (!drill && !last) return null
  return (
    <section
      aria-label="Exercise"
      aria-live="polite"
      data-testid="drill-card"
      className="card appear flex w-full max-w-sm flex-col gap-2 p-4"
    >
      {drill && (
        <>
          <p className="flex justify-between gap-2 text-xs font-semibold tracking-wide text-muted uppercase">
            <span>
              Exercise {drill.n} of {lesson.drills}
            </span>
            <span>{DRILL_TYPE_LABEL[drill.type]}</span>
          </p>
          {(drill.task_es || drill.instruction) && (
            <p className="text-sm text-muted" lang={drill.task_es ? 'es' : 'en'}>
              {drill.task_es || drill.instruction}
            </p>
          )}
          <p
            data-testid="drill-sentence"
            data-speaking={saying || undefined}
            className={`heading -mx-2 rounded-lg px-2 py-1 text-xl transition-colors ${saying ? 'bg-primary-soft' : ''}`}
          >
            {drill.shown}
          </p>
          <div className="flex items-center justify-between gap-2">
            {drill.attempt > 1 ? (
              <p className="text-sm font-semibold text-primary">Second try: say it again</p>
            ) : (
              <span />
            )}
            {props.onRepeat && (
              <button
                type="button"
                onClick={props.onRepeat}
                disabled={!props.canRepeat}
                className="btn btn-quiet px-4 text-sm"
              >
                Repeat
              </button>
            )}
          </div>
        </>
      )}
      {last && (
        <div
          className={`rounded-xl px-3 py-2 text-sm ${RESULT_STYLE[last.result]}`}
          data-testid="drill-result"
          data-result={last.result}
        >
          <p className="font-semibold">
            {last.n === drill?.n ? 'Your answer' : `Exercise ${String(last.n)}`}:{' '}
            {RESULT_LABEL[last.result]}
          </p>
          {last.answer && <p className="text-muted">“{last.answer}”</p>}
          {last.feedback_es && <p lang="es">{last.feedback_es}</p>}
        </div>
      )}
    </section>
  )
}
