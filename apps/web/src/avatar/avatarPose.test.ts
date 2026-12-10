import { describe, expect, it } from 'vitest'

import { callReducer, initialCallState, type CallAction, type CallState } from '../call/callReducer'
import type { ServerMessage } from '../ws/protocol'
import { avatarPose } from './avatarPose'
import { EMOTIONS } from './emotions'
import { AVATAR_POSES, BLINK_IMAGE, TALK_POSES } from './poses'

const server = (msg: ServerMessage): CallAction => ({ type: 'server', msg })
const AUDIO = { input: true, output: true, input_sample_rate: 16000, output_sample_rate: 24000 }

function run(actions: CallAction[], state: CallState = initialCallState): CallState {
  return actions.reduce(callReducer, state)
}

/** Follows a call action by action and records each pose change. */
function poses(actions: CallAction[]): string[] {
  let state = initialCallState
  const seen: string[] = [avatarPose(state, false)]
  for (const action of actions) {
    state = callReducer(state, action)
    const pose = avatarPose(state, false)
    if (seen.at(-1) !== pose) seen.push(pose)
  }
  return seen
}

const greeting: CallAction[] = [
  { type: 'call.connecting' },
  server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
  server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'Hey!', emotion: 'happy' }),
  { type: 'audio.started', turnId: 0, idx: 0 },
  server({ type: 'tutor.sentence', turn_id: 0, idx: 1, text: 'How are you?', emotion: 'curious' }),
  server({ type: 'tutor.turn_end', turn_id: 0 }),
  { type: 'audio.started', turnId: 0, idx: 1 },
  { type: 'audio.idle' },
]

describe('avatarPose', () => {
  it('follows a voice exchange, changing emotion when each sentence starts playing', () => {
    expect(
      poses([
        ...greeting,
        { type: 'vad.speech_start' },
        { type: 'vad.speech_end' },
        server({ type: 'transcript.user', turn_id: 1, text: 'Good!' }),
        server({ type: 'tutor.sentence', turn_id: 2, idx: 0, text: 'Nice.', emotion: 'laughing' }),
        // The server sends turn_end after the last audio frame, so playback has started.
        { type: 'audio.started', turnId: 2, idx: 0 },
        server({ type: 'tutor.turn_end', turn_id: 2 }),
        { type: 'audio.idle' },
        { type: 'call.closed' },
      ]),
    ).toEqual([
      'idle',
      'thinking', // connecting, then the greeting is being written
      'talk_happy', // only once its audio starts, not when the text arrives
      'talk_curious',
      'listen_idle',
      'thinking', // the learner's turn ended
      'talk_laughing',
      'listen_idle',
      'idle',
    ])
  })

  it('keeps talking between two sentences of the same reply', () => {
    const gap = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'Hey!', emotion: 'happy' }),
      { type: 'audio.started', turnId: 0, idx: 0 },
      { type: 'audio.idle' }, // the second sentence's audio has not arrived yet
    ])
    expect(avatarPose(gap, false)).toBe('talk_happy')
    const done = run([server({ type: 'tutor.turn_end', turn_id: 0 })], gap)
    expect(avatarPose(done, false)).toBe('listen_idle')
  })

  it('nods only while the learner is talking', () => {
    const talking = run([...greeting, { type: 'vad.speech_start' }])
    expect(avatarPose(talking, true)).toBe('listen_nod')
    expect(avatarPose(talking, false)).toBe('listen_idle')
    const afterTurn = callReducer(talking, { type: 'vad.speech_end' })
    expect(avatarPose(afterTurn, true)).toBe('thinking')
  })

  it('goes back to listening at once on barge-in', () => {
    const state = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: AUDIO }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'Hey!', emotion: 'happy' }),
      { type: 'audio.started', turnId: 0, idx: 0 },
    ])
    expect(avatarPose(state, false)).toBe('talk_happy')
    const cut = run(
      [{ type: 'barge_in', turnId: 0, playedIdx: 0 }, { type: 'vad.speech_start' }],
      state,
    )
    expect(avatarPose(cut, false)).toBe('listen_idle')
  })

  it('talks while the reply streams in when there is no audio output', () => {
    const noVoice = { ...AUDIO, output: false }
    const streaming = run([
      { type: 'call.connecting' },
      server({ type: 'session.ready', session_id: 's1', audio: noVoice }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 0, text: 'Hmm.', emotion: 'thinking' }),
      server({ type: 'tutor.sentence', turn_id: 0, idx: 1, text: 'Wow!', emotion: 'surprised' }),
    ])
    expect(avatarPose(streaming, false)).toBe('talk_surprised')
    const done = callReducer(streaming, server({ type: 'tutor.turn_end', turn_id: 0 }))
    expect(avatarPose(done, false)).toBe('listen_idle')
  })

  it('thinks while the summary is prepared', () => {
    const state = run([...greeting, { type: 'call.hanging_up' }])
    expect(avatarPose(state, false)).toBe('thinking')
    expect(avatarPose(callReducer(state, { type: 'call.closed' }), false)).toBe('idle')
  })

  it('counts pauses only inside the learner turn', () => {
    let state = run([...greeting, { type: 'vad.pause' }])
    expect(state.userPauses).toBe(0)
    state = run([{ type: 'vad.speech_start' }, { type: 'vad.pause' }, { type: 'vad.pause' }], state)
    expect(state.userPauses).toBe(2)
    state = run([{ type: 'vad.speech_end' }, { type: 'vad.pause' }], state)
    expect(state.userPauses).toBe(2)
  })
})

describe('avatar images', () => {
  it('has a talk pose per emotion', () => {
    expect(TALK_POSES).toEqual(EMOTIONS.map((e) => `talk_${e}`))
  })

  it('every pose has its PNG in public/avatar', () => {
    const files = Object.keys(import.meta.glob('../../public/avatar/*.png')).map((path) =>
      path.replace(/^.*\//, ''),
    )
    const missing = [...AVATAR_POSES, BLINK_IMAGE].filter((name) => !files.includes(`${name}.png`))
    expect(missing).toEqual([])
  })
})
