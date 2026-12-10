import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { AnswerFeedback } from '../call/callReducer'
import { AnswerFeedbackCard } from './AnswerFeedbackCard'
import { SUMMARY } from './fixtures'
import { skillLabel } from './skills'
import { SummaryPanel } from './SummaryPanel'

const noop = () => undefined

const FEEDBACK: AnswerFeedback = {
  turnIds: [1],
  ok: true,
  errors: [
    {
      area: 'grammar',
      skill: 'prepositions',
      original: 'depends of',
      correction: 'depends on',
      explanation_es: 'En inglés se dice "depend on".',
      severity: 1,
    },
  ],
  wellUsed: [],
}

describe('skillLabel', () => {
  it('names known skills and makes unknown ids readable', () => {
    expect(skillLabel('past_simple_irregular')).toBe('Irregular past')
    expect(skillLabel('other_grammar')).toBe('Other grammar')
    expect(skillLabel('reported_speech')).toBe('Reported speech')
  })
})

describe('AnswerFeedbackCard', () => {
  it('strikes through what was said and shows the correction and the reason in Spanish', () => {
    const html = renderToStaticMarkup(<AnswerFeedbackCard feedback={FEEDBACK} />)
    expect(html).toContain('<del class="text-rose-700 decoration-rose-400">depends of</del>')
    expect(html).toContain('depends on</ins>')
    expect(html).toContain('lang="es"')
    expect(html).toContain('Prepositions')
  })

  it('shows a check and the skills used well when there is nothing to correct', () => {
    const html = renderToStaticMarkup(
      <AnswerFeedbackCard
        feedback={{ ...FEEDBACK, errors: [], wellUsed: ['present_perfect', 'questions'] }}
      />,
    )
    expect(html).toContain('No corrections')
    expect(html).toContain('Present perfect, Questions')
  })

  it('shows nothing when the analysis failed', () => {
    const html = renderToStaticMarkup(
      <AnswerFeedbackCard feedback={{ ...FEEDBACK, ok: false, errors: [] }} />,
    )
    expect(html).toBe('')
  })
})

describe('SummaryPanel', () => {
  it('shows stats, what to focus on with an example, and strengths', () => {
    const html = renderToStaticMarkup(<SummaryPanel summary={SUMMARY} onNewCall={noop} />)
    expect(html).toContain('Words per minute')
    expect(html).toContain('>112<') // rounded
    expect(html).toContain('Prepositions')
    expect(html).toContain('2 times')
    expect(html).toContain('depends of</del>')
    expect(html).toContain('You did well')
    expect(html).toContain('Present continuous')
    expect(html).toContain('New call')
  })

  it('says so when no answer was analyzed', () => {
    const empty = {
      ...SUMMARY,
      strengths: [],
      focus_areas: [],
      stats: { ...SUMMARY.stats, answers: 0 },
    }
    const html = renderToStaticMarkup(<SummaryPanel summary={empty} onNewCall={noop} />)
    expect(html).toContain('Not enough to summarize this time.')
    expect(html).not.toContain('Words per minute')
    expect(html).not.toContain('Focus on')
  })
})
