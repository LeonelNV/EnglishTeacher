import { describe, expect, it } from 'vitest'

import { parseServerMessage } from '../ws/protocol'
import { callReducer, initialCallState, sceneEnding, type CallState } from './callReducer'
import {
  atLevel,
  goalProgress,
  hintAt,
  parseCatalog,
  pendingHints,
  type Scenario,
} from './roleplay'

const CAFE: Scenario = {
  id: 'cafe',
  title_es: 'Pedir en una cafetería',
  title_en: 'Ordering at a coffee shop',
  user_role_es: 'Eres un cliente.',
  goals: [
    {
      id: 'order_coffee',
      es: 'Pide un café',
      en: 'Order a coffee',
      phrases: [{ en: 'Can I get a latte?', es: '¿Me da un latte?' }],
      from: 'A2',
    },
    {
      id: 'ask_price',
      es: 'Pregunta cuánto es',
      en: 'Ask the price',
      phrases: [
        { en: 'How much is that?', es: '¿Cuánto es?' },
        { en: 'Can I pay by card?', es: '¿Puedo pagar con tarjeta?' },
      ],
      from: 'A2',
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

describe('levels', () => {
  const rush = {
    id: 'in_a_hurry',
    es: 'Di que tienes prisa',
    en: 'Say you are in a hurry',
    phrases: [{ en: "I'm running late.", es: 'Voy tarde.' }],
    from: 'C1' as const,
  }
  const milk = { ...rush, id: 'change_order', from: 'B1' as const }
  const scene: Scenario = { ...CAFE, goals: [CAFE.goals[0], milk, rush, CAFE.goals[1]] }

  it('keep the goals up to the chosen level, in the scene order', () => {
    expect(atLevel(scene, 'A2').goals.map((g) => g.id)).toEqual(['order_coffee', 'ask_price'])
    expect(atLevel(scene, 'B2').goals.map((g) => g.id)).toEqual([
      'order_coffee',
      'change_order',
      'ask_price',
    ])
    expect(atLevel(scene, 'C1').goals).toHaveLength(4)
    expect(goalProgress(atLevel(scene, 'A2'), ['order_coffee'])).toBe('1/2')
  })
})

describe('roleplay messages', () => {
  it('validates the scenes and levels', () => {
    const levels = [{ id: 'A2', hint_after_s: 6 }]
    expect(parseCatalog({ levels, scenarios: [CAFE] })).toEqual({ levels, scenarios: [CAFE] })
    expect(parseCatalog([CAFE])).toBeNull()
    expect(parseCatalog({ levels: [{ id: 'C2' }], scenarios: [CAFE] })).toBeNull()
    expect(parseCatalog({ levels, scenarios: [{ id: 'x' }] })).toBeNull()
  })

  it('keeps the goals met in the call state', () => {
    const ready = parseServerMessage(
      JSON.stringify({
        type: 'session.ready',
        session_id: 's1',
        audio: { input: true, output: true, input_sample_rate: 16000, output_sample_rate: 24000 },
        roleplay: { end_after_s: 2 },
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
    expect(state.endAfterS).toBe(2)
    expect(state.goals).toEqual({ met: ['order_coffee'], complete: false })
    expect(callReducer(state, { type: 'call.connecting' }).goals).toBeNull()
  })

  it('rejects a malformed goals update', () => {
    expect(parseServerMessage(JSON.stringify({ type: 'goals.update', met: 'x' }))).toBeNull()
  })
})

describe('end of the scene', () => {
  const ready = (endAfterS: number): CallState => ({
    ...initialCallState,
    status: 'active',
    endAfterS,
    entries: [
      { kind: 'user', turnId: 3, text: 'Thanks!' },
      { kind: 'tutor', turnId: 4, sentences: [], done: false, interrupted: false },
    ],
  })
  const turnEnd = (state: CallState, closing: boolean) =>
    callReducer(state, {
      type: 'server',
      msg: { type: 'tutor.turn_end', turn_id: 4, ...(closing ? { closing } : {}) },
    })

  it('ends the call once Aria said goodbye and the learner is silent', () => {
    const state = turnEnd(ready(4), true)
    expect(state.closingTurn).toBe(4)
    expect(sceneEnding(state)).toBe(true)
  })

  it('waits while the goodbye plays or the learner talks', () => {
    const state = turnEnd(ready(4), true)
    expect(sceneEnding({ ...state, tutorAudio: { turnId: 4, idx: 0 } })).toBe(false)
    expect(sceneEnding(callReducer(state, { type: 'vad.speech_start' }))).toBe(false)
    const answered = callReducer(callReducer(state, { type: 'vad.speech_end' }), {
      type: 'server',
      msg: { type: 'transcript.user', turn_id: 5, text: 'Bye!' },
    })
    expect(sceneEnding(answered)).toBe(false) // until Aria answers that too
  })

  it('never ends a call that is not closing, or when it is turned off', () => {
    expect(sceneEnding(turnEnd(ready(4), false))).toBe(false)
    expect(sceneEnding(turnEnd(ready(0), true))).toBe(false)
  })
})
