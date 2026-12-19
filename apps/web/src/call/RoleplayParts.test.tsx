import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { SUMMARY } from '../analysis/fixtures'
import { SummaryPanel } from '../analysis/SummaryPanel'
import type { Scenario } from './roleplay'
import { GoalsCard, GoalsPill, HintCard, ScenarioPicker } from './RoleplayParts'

const noop = () => undefined

const SCENE = (id: string, level: Scenario['level']): Scenario => ({
  id,
  title_es: `Escena ${id}`,
  title_en: `Scene ${id}`,
  level,
  user_role_es: `Tu papel en ${id}.`,
  goals: [
    { id: 'a', es: 'Pide algo', en: 'Order', phrases: [{ en: 'Can I get it?', es: '¿Me lo da?' }] },
    { id: 'b', es: 'Paga', en: 'Pay', phrases: [{ en: 'Here you go.', es: 'Aquí tiene.' }] },
  ],
})

describe('ScenarioPicker', () => {
  it('lists every scene with its level and opens the chosen one', () => {
    const html = renderToStaticMarkup(
      <ScenarioPicker
        scenarios={{ status: 'ready', data: [SCENE('one', 'A2'), SCENE('two', 'B2')] }}
        selected="two"
        onSelect={noop}
      />,
    )
    expect(html).toContain('Scene one')
    expect(html).toContain('B2')
    expect(html.match(/data-testid="scene-details"/g)).toHaveLength(1)
    expect(html).toContain('Tu papel en two.')
    expect(html).not.toContain('Tu papel en one.')
  })

  it('says when the scenes could not load', () => {
    const html = renderToStaticMarkup(
      <ScenarioPicker
        scenarios={{ status: 'error', message: 'Boom.' }}
        selected=""
        onSelect={noop}
      />,
    )
    expect(html).toContain('Could not load the scenes. Boom.')
  })
})

describe('goals and hints', () => {
  it('show the progress and which goals are done', () => {
    const pill = renderToStaticMarkup(
      <GoalsPill scenario={SCENE('x', 'A2')} met={['a']} complete={false} />,
    )
    expect(pill).toContain('Goals 1/2')
    const card = renderToStaticMarkup(
      <GoalsCard
        scenario={SCENE('x', 'A2')}
        met={['a', 'b']}
        complete
        canHint={false}
        onHint={noop}
      />,
    )
    expect(card).toContain('Scene complete')
    expect(card.match(/data-done="true"/g)).toHaveLength(2)
  })

  it('shows a phrase with its translation', () => {
    const scene = SCENE('x', 'A2')
    const html = renderToStaticMarkup(
      <HintCard
        hint={{ goal: scene.goals[1], phrase: scene.goals[1].phrases[0] }}
        onClose={noop}
      />,
    )
    expect(html).toContain('Paga')
    expect(html).toContain('“Here you go.”')
    expect(html).toContain('Aquí tiene.')
  })
})

describe('roleplay summary', () => {
  it('lists the goals and the phrases to try next time', () => {
    const html = renderToStaticMarkup(
      <SummaryPanel
        summary={{
          ...SUMMARY,
          roleplay: {
            scenario_id: 'x',
            title_es: 'Pedir en una cafetería',
            complete: false,
            goals: [
              { id: 'a', es: 'Pide algo', met: true },
              { id: 'b', es: 'Paga', met: false },
            ],
            phrases: [{ en: 'How much is that?', es: '¿Cuánto es?' }],
          },
        }}
        onNewCall={noop}
      />,
    )
    expect(html).toContain('Scene goals')
    expect(html).toContain('1/2')
    expect(html).toContain('Phrases to try next time')
    expect(html).toContain('¿Cuánto es?')
  })

  it('is left out of a free-talk summary', () => {
    const html = renderToStaticMarkup(<SummaryPanel summary={SUMMARY} onNewCall={noop} />)
    expect(html).not.toContain('scene-summary')
  })
})
