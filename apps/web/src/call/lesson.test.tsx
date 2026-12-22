import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { SUMMARY } from '../analysis/fixtures'
import { SummaryPanel } from '../analysis/SummaryPanel'
import { parseServerMessage, type LessonSummary, type LessonUpdate } from '../ws/protocol'
import { callReducer, initialCallState, type CallState } from './callReducer'
import {
  formatCountdown,
  formatDue,
  latestAttempt,
  parseNextLesson,
  quotes,
  quotesIn,
  reasonText,
  sayingDrill,
  stepIndex,
} from './lesson'
import { DrillCard, LessonCard, LessonPill, RuleCard } from './LessonParts'

const noop = () => undefined

const DRILL: NonNullable<LessonUpdate['drill']> = {
  n: 2,
  skill: 'prepositions',
  type: 'fix',
  shown: "I'm good in cooking.",
  instruction: 'One word is wrong.',
  task_es: 'Una palabra está mal: corrígela.',
  attempt: 2,
}

const WARMUP: LessonUpdate = {
  type: 'lesson.update',
  phase: 'warmup',
  skills: [{ skill: 'prepositions', area: 'grammar', reason: 'weakest', score: 0.3 }],
  starter: false,
  warmup_s: 180,
  warmup_left_s: 125,
  ready: true,
  explanation: null,
  drill: null,
  attempts: [],
  right: 0,
  drills: 4,
}

const PRACTICE: LessonUpdate = {
  ...WARMUP,
  phase: 'practice',
  warmup_left_s: 0,
  explanation: [
    {
      skill: 'prepositions',
      title_es: 'Preposiciones',
      rule_es: 'Algunas palabras llevan una preposición fija.',
      own_examples: true,
      examples: [
        {
          original: 'It depends of the weather',
          correction: 'It depends on the weather',
          explanation_es: 'Se dice "depend on".',
        },
      ],
    },
  ],
  drill: DRILL,
  attempts: [
    {
      n: 1,
      attempt: 1,
      skill: 'prepositions',
      answer: 'It depends on',
      result: 'correct',
      feedback_es: '¡Muy bien!',
    },
    {
      n: 2,
      attempt: 1,
      skill: 'prepositions',
      answer: 'good of cooking',
      result: 'incorrect',
      feedback_es: 'Se dice "good at".',
    },
  ],
  right: 1,
}

describe('lesson helpers', () => {
  it('parses the next lesson and says why the skill was picked', () => {
    const next = parseNextLesson({
      skills: [
        {
          skill: 'articles',
          area: 'grammar',
          reason: 'weakest',
          score: 0.32,
          n_observations: 5,
          next_due: null,
        },
      ],
      starter: false,
      warmup_s: 180,
      drills: 4,
    })
    expect(next?.skills[0]?.skill).toBe('articles')
    expect(parseNextLesson({ skills: 'x' })).toBeNull()
    expect(reasonText({ reason: 'weakest', score: 0.32 })).toBe('Your weakest skill · 32/100')
    expect(reasonText({ reason: 'due', score: 0.7 })).toBe('Due for review')
    expect(reasonText({ reason: 'starter', score: null })).toBe('A common one for Spanish speakers')
  })

  it('formats the countdown and the next review', () => {
    expect(formatCountdown(125)).toBe('2:05')
    expect(formatCountdown(0.2)).toBe('0:01')
    expect(formatCountdown(-3)).toBe('0:00')
    const now = new Date(2026, 11, 21, 22, 0)
    expect(formatDue(new Date(2026, 11, 22, 1, 0).toISOString(), now)).toBe('tomorrow')
    expect(formatDue(new Date(2026, 11, 28, 9, 0).toISOString(), now)).toBe('in 7 days')
    expect(formatDue(new Date(2027, 0, 20, 9, 0).toISOString(), now)).toBe('Jan 20')
  })

  it('shows the last answer only while it is about the drill on screen or the one before', () => {
    expect(latestAttempt(PRACTICE)?.n).toBe(2)
    const drill = {
      n: 4,
      skill: 'prepositions',
      type: 'use' as const,
      shown: 'Q',
      instruction: 'Q',
      task_es: '',
      attempt: 1,
    }
    const later = { ...PRACTICE, drill }
    expect(latestAttempt(later)).toBeNull()
    const done = { ...PRACTICE, phase: 'wrap_up' as const, drill: null, drills: 2 }
    expect(latestAttempt(done)?.n).toBe(2)
    expect(stepIndex('practice')).toBe(2)
  })
})

describe('quotes', () => {
  it('finds what Aria quotes, not apostrophes', () => {
    expect(quotesIn('You said "depends of", but we say “depends on”.')).toEqual([
      'depends of',
      'depends on',
    ])
    expect(quotesIn("We say 'went'. Don't worry, it's fine.")).toEqual(['went'])
    expect(quotes('We say "on".', 'It depends on the weather')).toBe(true)
    expect(quotes('We say "on".', 'I want it')).toBe(false)
    expect(quotes(null, 'x')).toBe(false)
    // Her own question is the drill too (not a quote).
    expect(sayingDrill('What did you do last Saturday?', 'What did you do last Saturday?')).toBe(
      true,
    )
  })
})

describe('lesson messages', () => {
  it('parses lesson.update and keeps it in the call state', () => {
    const msg = parseServerMessage(JSON.stringify(WARMUP))
    expect(msg).toEqual(WARMUP)
    expect(parseServerMessage(JSON.stringify({ type: 'lesson.update', phase: 'x' }))).toBeNull()
    const state = callReducer(initialCallState, { type: 'server', msg: WARMUP })
    expect(state.lesson).toEqual(WARMUP)
  })

  it('keeps the rule card until Aria gets to the first drill', () => {
    const audio = { input: true, output: true, input_sample_rate: 16000, output_sample_rate: 24000 }
    const voice: CallState = { ...initialCallState, audio, lesson: WARMUP }
    const practice: LessonUpdate = { ...PRACTICE, starts_at: { turn_id: 3, idx: 5 } }
    const server = (state: CallState, msg: LessonUpdate) =>
      callReducer(state, { type: 'server', msg })
    const started = (state: CallState, idx: number) =>
      callReducer(state, { type: 'audio.started', turnId: 3, idx })

    let state = server(voice, practice)
    expect(state.lesson).toBe(WARMUP) // the explanation is still playing
    state = callReducer(state, { type: 'server', msg: { type: 'tutor.turn_end', turn_id: 3 } })
    state = started(state, 4)
    expect(state.lesson).toBe(WARMUP)
    state = started(state, 5)
    expect(state.lesson).toBe(practice)
    expect(state.pendingLesson).toBeNull()

    // Heard already, the end of the audio, or a barge-in: due at once.
    expect(server(started(voice, 6), practice).lesson).toBe(practice)
    expect(callReducer(server(voice, practice), { type: 'audio.idle' }).lesson).toBe(practice)
    const cut = callReducer(server(voice, practice), { type: 'barge_in', turnId: 3, playedIdx: 1 })
    expect(cut.lesson).toBe(practice)
    // Text only: at the end of the reply.
    const text = server({ ...voice, audio: { ...audio, input: false, output: false } }, practice)
    const ended = callReducer(text, { type: 'server', msg: { type: 'tutor.turn_end', turn_id: 3 } })
    expect(ended.lesson).toBe(practice)
    // A newer update without starts_at replaces the waiting one.
    expect(server(server(voice, practice), PRACTICE).pendingLesson).toBeNull()
  })

  it('waits for Aria after "skip warm-up" without expecting a transcript', () => {
    const state = callReducer(initialCallState, { type: 'lesson.skipping' })
    expect(state.waitingForTutor).toBe(true)
    expect(state.pendingSends).toBe(0)
  })
})

describe('lesson parts', () => {
  it('shows the warm-up time left and the skip button', () => {
    const html = renderToStaticMarkup(<LessonCard lesson={WARMUP} canSkip onSkip={noop} />)
    expect(html).toContain('Prepositions')
    expect(html).toContain('2:05 left')
    expect(html).toContain('Skip warm-up')
    expect(html).toContain('aria-current="step"')
    const over = renderToStaticMarkup(
      <LessonCard lesson={{ ...WARMUP, warmup_left_s: 0, ready: false }} canSkip onSkip={noop} />,
    )
    expect(over).toContain('Preparing the lesson…')
  })

  it('shows the drill, its second try and the last feedback', () => {
    const html = renderToStaticMarkup(<DrillCard lesson={PRACTICE} />)
    expect(html).toContain('Exercise 2 of 4')
    expect(html).toContain('Fix the mistake')
    expect(html).toContain('I&#x27;m good in cooking.')
    expect(html).toContain('Second try')
    expect(html).toContain('data-result="incorrect"')
    expect(html).toContain('Se dice &quot;good at&quot;.')
    expect(renderToStaticMarkup(<DrillCard lesson={WARMUP} />)).toBe('')
  })

  it('shows the task in Spanish and a Repeat button that waits for silence', () => {
    const html = renderToStaticMarkup(
      <DrillCard lesson={PRACTICE} canRepeat={false} onRepeat={noop} />,
    )
    expect(html).toContain('lang="es">Una palabra está mal: corrígela.')
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Repeat<\/button>/)
    const ready = renderToStaticMarkup(<DrillCard lesson={PRACTICE} canRepeat onRepeat={noop} />)
    expect(ready).not.toContain('disabled')
    // No task_es (an older plan): the English task.
    const old = { ...PRACTICE, drill: { ...DRILL, task_es: '' } }
    expect(renderToStaticMarkup(<DrillCard lesson={old} />)).toContain('One word is wrong.')
  })

  it('lights up the drill and the example Aria is quoting', () => {
    const drill = renderToStaticMarkup(
      <DrillCard lesson={PRACTICE} speaking={'One word is wrong. "I\'m good in cooking."'} />,
    )
    expect(drill).toContain('data-speaking="true"')
    expect(
      renderToStaticMarkup(<DrillCard lesson={PRACTICE} speaking="Next one." />),
    ).not.toContain('data-speaking')
    const rule = renderToStaticMarkup(
      <RuleCard lesson={PRACTICE} speaking={'You said "it depends of the weather".'} />,
    )
    expect(rule).toContain('data-speaking="true"')
  })

  it('shows the rule with the learner’s own examples', () => {
    const html = renderToStaticMarkup(<RuleCard lesson={PRACTICE} />)
    expect(html).toContain('Preposiciones')
    expect(html).toContain('From your calls')
    expect(html).toContain('<del')
    expect(html).toContain('It depends on the weather')
    expect(renderToStaticMarkup(<RuleCard lesson={WARMUP} />)).toBe('')
  })

  it('phone pill: phase with the drill count, and skip only in the warm-up', () => {
    const practice = renderToStaticMarkup(<LessonPill lesson={PRACTICE} canSkip onSkip={noop} />)
    expect(practice).toContain('Practice · 2/4')
    expect(practice).toContain('Rule')
    expect(practice).not.toContain('Skip')
    const warmup = renderToStaticMarkup(<LessonPill lesson={WARMUP} canSkip onSkip={noop} />)
    expect(warmup).toContain('Warm-up · <span class="tabular-nums">2:05 left</span>')
    expect(warmup).toContain('Skip')
  })
})

describe('lesson summary', () => {
  const lesson: LessonSummary = {
    complete: true,
    starter: false,
    right: 3,
    done: 4,
    drills: 4,
    skills: [
      {
        skill: 'prepositions',
        area: 'grammar',
        reason: 'weakest',
        title_es: 'Preposiciones',
        score_before: 0.3,
        score_after: 0.42,
        box: 2,
        next_due: new Date(Date.now() + 3 * 86_400_000).toISOString(),
        passed: true,
      },
    ],
    results: [
      {
        n: 1,
        skill: 'prepositions',
        shown: 'It depends of the weather.',
        result: 'correct',
        first_result: 'correct',
        tries: 1,
        answer: 'It depends on the weather',
      },
      {
        n: 2,
        skill: 'prepositions',
        shown: "I'm good in cooking.",
        result: 'correct',
        first_result: 'incorrect',
        tries: 2,
        answer: "I'm good at cooking",
      },
    ],
  }

  it('shows drills right, the score change and the next review', () => {
    const html = renderToStaticMarkup(
      <SummaryPanel summary={{ ...SUMMARY, lesson }} onNewCall={noop} />,
    )
    expect(html).toContain('Lesson complete')
    expect(html).toContain('3/4 right on the first try')
    expect(html).toContain('Score 30 → <span class="font-semibold">42</span>')
    expect(html).toContain('Moved up to box 2. Next review in 3 days.')
    expect(html).toContain('Correct on the second try')
  })
})
