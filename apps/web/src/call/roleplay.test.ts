import { describe, expect, it } from 'vitest'

import { parseServerMessage } from '../ws/protocol'
import { callReducer, initialCallState } from './callReducer'
import { goalProgress, hintAt, parseScenarios, pendingHints, type Scenario } from './roleplay'

const CAFE: Scenario = {
  id: 'cafe',
  title_es: 'Pedir en una cafetería',
  title_en: 'Ordering at a coffee shop',
  level: 'A2',
  user_role_es: 'Eres un cliente.',
  goals: [
    {
      id: 'order_coffee',
      es: 'Pide un café',
      en: 'Order a coffee',
      phrases: [{ en: 'Can I get a latte?', es: '¿Me da un latte?' }],
    },
    {
      id: 'ask_price',
      es: 'Pregunta cuánto es',
      en: 'Ask the price',
      phrases: [
        { en: 'How much is that?', es: '¿Cuánto es?' },
        { en: 'Can I pay by card?', es: '¿Puedo pagar con tarjeta?' },
      ],
    },
  ],
}

describe('roleplay hints', () => {
  it('start with the first pending goal and cycle through its phrases', () => {
    expect(pendingHints(CAFE, []).map((h) => h.phrase.en)).toEqual([
      'Can I get a latte?',
      'How much is that?',
      'Can I pay by card?',
    ])
    expect(hintAt(CAFE, ['order_coffee'], 0)?.goal.id).toBe('ask_price')
    expect(hintAt(CAFE, ['order_coffee'], 2)?.phrase.en).toBe('How much is that?')
  })

  it('stop once every goal is met', () => {
    expect(hintAt(CAFE, ['order_coffee', 'ask_price'], 0)).toBeNull()
  })

  it('count the goals met', () => {
    expect(goalProgress(CAFE, ['ask_price', 'unknown'])).toBe('1/2')
  })
})

describe('roleplay messages', () => {
  it('validates the scene list', () => {
    expect(parseScenarios([CAFE])).toEqual([CAFE])
    expect(parseScenarios({ cafe: CAFE })).toBeNull()
    expect(parseScenarios([{ id: 'x' }])).toBeNull()
  })

  it('keeps the goals met and the hint delay in the call state', () => {
    const ready = parseServerMessage(
      JSON.stringify({
        type: 'session.ready',
        session_id: 's1',
        audio: { input: true, output: true, input_sample_rate: 16000, output_sample_rate: 24000 },
        roleplay: { hint_after_s: 8 },
      }),
    )
    const update = parseServerMessage(
      JSON.stringify({ type: 'goals.update', met: ['order_coffee'], complete: false }),
    )
    expect(ready && update).toBeTruthy()
    if (!ready || !update) return
    let state = callReducer(initialCallState, { type: 'call.connecting' })
    state = callReducer(state, { type: 'server', msg: ready })
    state = callReducer(state, { type: 'server', msg: update })
    expect(state.hintAfterS).toBe(8)
    expect(state.goals).toEqual({ met: ['order_coffee'], complete: false })
    expect(callReducer(state, { type: 'call.connecting' }).goals).toBeNull()
  })

  it('rejects a malformed goals update', () => {
    expect(parseServerMessage(JSON.stringify({ type: 'goals.update', met: 'x' }))).toBeNull()
  })
})
