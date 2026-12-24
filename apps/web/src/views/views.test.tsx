import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { parseMetrics, parseProfile } from './api'
import { Meter, Sparkline } from './charts'
import { METRICS, PROFILE } from './fixtures'
import { formatMs, formatScore, formatUsd, reviewText } from './format'
import { MetricsView } from './MetricsPage'
import { NavLinks } from './NavLinks'
import { ProfileView } from './ProfilePage'

describe('parsing', () => {
  it('accepts the server views and rejects other shapes', () => {
    expect(parseProfile(PROFILE)).toBe(PROFILE)
    expect(parseMetrics(METRICS)).toBe(METRICS)
    expect(parseProfile({ skills: [] })).toBeNull()
    expect(parseMetrics({ ...METRICS, budget: null })).toBeNull()
    expect(parseProfile('nope')).toBeNull()
  })
})

describe('formats', () => {
  it('rounds milliseconds, dollars and scores', () => {
    expect(formatMs(1679.2)).toBe('1,679 ms')
    expect(formatMs(null)).toBe('—')
    expect(formatUsd(0.009558)).toBe('$0.0096')
    expect(formatUsd(5)).toBe('$5.00')
    expect(formatScore(0.422)).toBe('42')
  })

  it('says when a review is due', () => {
    const now = new Date(2026, 11, 21, 20, 0)
    const at = (day: number, hour: number) => new Date(2026, 11, day, hour).toISOString()
    expect(reviewText(at(21, 9), now)).toBe('Review due')
    expect(reviewText(at(21, 23), now)).toBe('Review today')
    expect(reviewText(at(22, 9), now)).toBe('Review tomorrow')
    expect(reviewText(at(28, 9), now)).toBe('Review in 7 days')
  })
})

describe('charts', () => {
  it('draws the meter as a value out of 100', () => {
    const html = renderToStaticMarkup(<Meter value={0.422} label="Word order score" />)
    expect(html).toContain('role="meter"')
    expect(html).toContain('aria-valuenow="42"')
    expect(html).toContain('width:42.2%')
  })

  it('describes the trend and gives each point a tooltip', () => {
    const html = renderToStaticMarkup(<Sparkline values={[0.5, 0.45, 0.42]} label="Trend" />)
    expect(html).toContain('aria-label="Trend: from 50 to 42 over 3 answers"')
    expect(html).toContain('<title>Answer 3: 42</title>')
    expect(renderToStaticMarkup(<Sparkline values={[0.5]} label="Trend" />)).not.toContain('<svg')
  })
})

describe('NavLinks', () => {
  it('marks the current page', () => {
    const html = renderToStaticMarkup(<NavLinks current="profile" />)
    expect(html).toContain('<a href="/profile" aria-current="page"')
    expect(html).toContain('<a href="/metrics"')
  })
})

describe('ProfileView', () => {
  it('groups skills by what Aria practices, what is in progress and what is strong', () => {
    const html = renderToStaticMarkup(<ProfileView profile={PROFILE} />)
    expect(html).toContain('<span class="font-semibold">Practicing:</span> Word order')
    expect(html).toContain('<span class="font-semibold">Already strong:</span> Simple past')
    // Practicing first and always open; the other groups fold.
    const at = (text: string) => html.indexOf(text)
    expect(at('Practicing (1)</h2>')).toBeGreaterThan(-1)
    expect(at('Practicing (1)</h2>')).toBeLessThan(at('Word order</p>'))
    expect(at('Word order</p>')).toBeLessThan(at('In progress (1)</h2>'))
    expect(at('In progress (1)</h2>')).toBeLessThan(at('Word choice</p>'))
    expect(at('Strong (1)</h2>')).toBeLessThan(at('Simple past</p>'))
    expect(html).not.toContain('<details open=""')
    expect(html).toContain('Grammar · ')
    expect(html).toContain('a meeting very long</del>')
    expect(html).toContain('lang="es"')
    expect(html).toContain('Fluency per call')
  })

  it('says when a skill from a lesson comes back', () => {
    const html = renderToStaticMarkup(<ProfileView profile={PROFILE} />)
    expect(html.match(/Review due/g)).toHaveLength(1) // only the skill with a lesson
    expect(html).toContain('box 2 of 5')
    const none = PROFILE.skills.map((s) => ({ ...s, review: null }))
    expect(
      renderToStaticMarkup(<ProfileView profile={{ ...PROFILE, skills: none }} />),
    ).not.toContain('box')
  })

  it('explains why nothing is shown yet', () => {
    const empty = renderToStaticMarkup(<ProfileView profile={{ ...PROFILE, skills: [] }} />)
    expect(empty).toContain('No analyzed answers yet')
    const early = renderToStaticMarkup(
      <ProfileView profile={{ ...PROFILE, weak: [], strong: [] }} />,
    )
    expect(early).toContain('come up 3 times')
    // Nothing to practice yet: the skills in progress show unfolded.
    expect(early).toContain('<details open=""')
  })
})

describe('MetricsView', () => {
  it('shows percentiles per stage, per call and per LLM purpose', () => {
    const html = renderToStaticMarkup(<MetricsView metrics={METRICS} />)
    expect(html).toContain('You stop → Aria speaks (server)')
    expect(html).toContain('1,679 ms')
    expect(html).toContain('books')
    expect(html).toContain('Tutor (Aria)')
    expect(html).toContain('$0.8800 of $5.00')
  })

  it('compares the voices and shows the characters used this month', () => {
    const html = renderToStaticMarkup(<MetricsView metrics={METRICS} />)
    expect(html).toContain('Leda (Google)')
    expect(html).toContain('Heart (Kokoro)')
    expect(html).toContain('12,345 of 900,000 characters')
    const local = renderToStaticMarkup(<MetricsView metrics={{ ...METRICS, voice_chars: null }} />)
    expect(local).not.toContain('this month')
    const old = { ...METRICS, voices: undefined, voice_chars: undefined }
    expect(renderToStaticMarkup(<MetricsView metrics={old} />)).not.toContain('Leda')
  })

  it('tags benchmark and test runs', () => {
    const [call] = METRICS.per_session
    const tagged = { ...METRICS, per_session: [{ ...call, test: true }] }
    expect(renderToStaticMarkup(<MetricsView metrics={METRICS} />)).not.toContain('>Test</span>')
    expect(renderToStaticMarkup(<MetricsView metrics={tagged} />)).toContain('>Test</span>')
  })

  it('compares latency by where the call was made from', () => {
    const html = renderToStaticMarkup(<MetricsView metrics={METRICS} />)
    expect(html).toContain('By where you called from')
    expect(html).toContain('Tailscale')
    expect(html).toContain('1,951 ms')
    expect(html).toContain('84 ms')
    // A server before v2 sends no by_origin: the table is left out.
    const old = { ...METRICS, by_origin: undefined }
    expect(renderToStaticMarkup(<MetricsView metrics={old} />)).not.toContain(
      'By where you called from',
    )
  })

  it('shows how the lessons go, except when filtering other calls', () => {
    const html = renderToStaticMarkup(<MetricsView metrics={METRICS} />)
    expect(html).toContain('50% → 75%')
    expect(html).toContain('1.25')
    expect(html).toContain('Not enough calls yet')
    expect(renderToStaticMarkup(<MetricsView metrics={METRICS} mode="roleplay" />)).not.toContain(
      '50% → 75%',
    )
    const none = { ...METRICS, lessons: { min_words: 300, skills: [] } }
    expect(renderToStaticMarkup(<MetricsView metrics={none} />)).not.toContain('Lessons</h2>')
    expect(renderToStaticMarkup(<MetricsView metrics={none} mode="lesson" />)).toContain(
      'No lesson with exercises yet',
    )
    const old = { ...METRICS, lessons: undefined }
    expect(renderToStaticMarkup(<MetricsView metrics={old} />)).not.toContain('Lessons</h2>')
  })

  it('has an empty state', () => {
    const html = renderToStaticMarkup(<MetricsView metrics={{ ...METRICS, sessions: 0 }} />)
    expect(html).toContain('No measured calls yet')
  })
})

describe('call modes', () => {
  it('shows the mode with the topic or the scene', () => {
    const roleplay = {
      ...METRICS.per_session[0],
      session_id: 's2',
      mode: 'roleplay' as const,
      scene: 'Ordering at a restaurant',
      level: 'C1',
      topic: null,
    }
    const html = renderToStaticMarkup(
      <MetricsView metrics={{ ...METRICS, per_session: [...METRICS.per_session, roleplay] }} />,
    )
    expect(html).toContain('Free talk<span class="block text-xs text-muted">books</span>')
    expect(html).toContain(
      'Roleplay · C1<span class="block text-xs text-muted">Ordering at a restaurant',
    )
  })

  it('treats calls from before the modes as free talk', () => {
    const old = { ...METRICS.per_session[0], mode: undefined, scene: undefined }
    const html = renderToStaticMarkup(<MetricsView metrics={{ ...METRICS, per_session: [old] }} />)
    expect(html).toContain('Free talk')
  })
})
