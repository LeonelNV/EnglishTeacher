import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { SUMMARY } from '../analysis/fixtures'
import { SummaryPanel } from '../analysis/SummaryPanel'
import { atLevel, type RoleplayCatalog, type Scenario } from './roleplay'
import { GoalsCard, GoalsPill, HintCard, LevelSlider, ScenarioPicker } from './RoleplayParts'

const noop = () => undefined

const SCENE = (id: string): Scenario => ({
  id,
  title_es: `Escena ${id}`,
  title_en: `Scene ${id}`,
  user_role_es: `Tu papel en ${id}.`,
  goals: [
    {
      id: 'a',
      es: 'Pide algo',
      en: 'Order',
      phrases: [{ en: 'Can I get it?', es: '¿Me lo da?' }],
      from: 'A2',
    },
    {
      id: 'b',
      es: 'Paga',
      en: 'Pay',
      phrases: [{ en: 'Here you go.', es: 'Aquí tiene.' }],
      from: 'A2',
    },
    {
      id: 'c',
      es: 'Quéjate con tacto',
      en: 'Complain politely',
      phrases: [{ en: 'Sorry, but…', es: 'Perdón, pero…' }],
      from: 'C1',
    },
  ],
})

const CATALOG: RoleplayCatalog = {
  levels: [{ id: 'A2', hint_after_s: 6 }],
  scenarios: [SCENE('one'), SCENE('two')],
}

describe('ScenarioPicker', () => {
  it('opens the chosen scene with the level slider and the goals of that level', () => {
    const picker = (level: 'A2' | 'C1') =>
      renderToStaticMarkup(
        <ScenarioPicker
          catalog={{ status: 'ready', data: CATALOG }}
          selected="two"
          onSelect={noop}
          level={level}
          onLevelChange={noop}
        />,
      )
    const html = picker('A2')
    expect(html).toContain('Scene one')
    expect(html.match(/data-testid="scene-details"/g)).toHaveLength(1)
    expect(html).toContain('Tu papel en two.')
    expect(html).not.toContain('Tu papel en one.')
    expect(html.match(/role="slider"/g)).toHaveLength(1)
    expect(html).not.toContain('Quéjate con tacto') // a C1 goal
    expect(picker('C1')).toContain('Quéjate con tacto')
  })

  it('says when the scenes could not load', () => {
    const html = renderToStaticMarkup(
      <ScenarioPicker
        catalog={{ status: 'error', message: 'Boom.' }}
        selected=""
        onSelect={noop}
        level="B1"
        onLevelChange={noop}
      />,
    )
    expect(html).toContain('Could not load the scenes. Boom.')
  })
})

describe('LevelSlider', () => {
  it('is a slider with the level as its value and the knob on its stop', () => {
    const html = renderToStaticMarkup(<LevelSlider value="B2" onChange={noop} />)
    expect(html).toContain('aria-valuenow="2"')
    expect(html).toContain('aria-valuetext="B2"')
    expect(html).toContain('aria-valuemax="3"')
    // 4 stops, the knob on the third: 2/3 of the way.
    expect(html).toMatch(/data-testid="level-knob"[^>]*left:66\.6/)
  })
})

describe('goals and hints', () => {
  it('show the progress and which goals are done', () => {
    const pill = renderToStaticMarkup(
      <GoalsPill scenario={atLevel(SCENE('x'), 'A2')} met={['a']} complete={false} />,
    )
    expect(pill).toContain('Goals 1/2')
    const card = renderToStaticMarkup(
      <GoalsCard
        scenario={atLevel(SCENE('x'), 'A2')}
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
    const scene = SCENE('x')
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
            level: 'C1',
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
    expect(html).toContain('Pedir en una cafetería</span> · C1')
    expect(html).toContain('Phrases to try next time')
    expect(html).toContain('¿Cuánto es?')
  })

  it('is left out of a free-talk summary', () => {
    const html = renderToStaticMarkup(<SummaryPanel summary={SUMMARY} onNewCall={noop} />)
    expect(html).not.toContain('scene-summary')
  })
})
