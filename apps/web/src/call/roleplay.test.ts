import { describe, expect, it } from 'vitest'

import { parseServerMessage } from '../ws/protocol'
import { callReducer, initialCallState, sceneEnding, type CallState } from './callReducer'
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
