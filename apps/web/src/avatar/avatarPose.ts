/**
 * Which pose the avatar shows, derived from the call state (PLAN_V1.md, section 11):
 *
 *   idle ── call starts ──► listen_idle
 *   listen_idle ── learner pauses > 400 ms while talking ──► listen_nod (600 ms)
 *   learner ends their turn ──► thinking
 *   a sentence starts playing ──► talk_<its emotion>   (changes on every sentence)
 *   audio done ──► listen_idle
 *   learner talks over Aria (barge-in) ──► listen_idle
 *
 * Between two sentences of the same reply (the next one's audio not there yet) she
 * keeps the last talking pose instead of flashing back to "thinking".
 * Without audio output (text replies only) the avatar talks while the reply streams in.
 */

import { activeTutorTurn, type CallState } from '../call/callReducer'
import type { Emotion } from './emotions'
import { talkPose, type AvatarPose } from './poses'

export function avatarPose(state: CallState, nodding: boolean): AvatarPose {
  if (state.status === 'idle' || state.status === 'ended') return 'idle'
  if (state.status === 'summarizing') return 'thinking'
  if (state.userSpeaking) return nodding ? 'listen_nod' : 'listen_idle'
  if (state.tutorAudio) {
    return talkPose(sentenceEmotion(state, state.tutorAudio.turnId, state.tutorAudio.idx))
  }
  const last = state.lastTutorAudio
  if (last && last.turnId === activeTutorTurn(state)) {
    return talkPose(sentenceEmotion(state, last.turnId, last.idx))
  }
  if (state.audio && !state.audio.output) {
    const turnId = activeTutorTurn(state)
    const entry = state.entries.at(-1)
    if (turnId !== null && entry?.kind === 'tutor' && entry.sentences.length > 0) {
      return talkPose(entry.sentences.at(-1)?.emotion ?? 'neutral')
    }
  }
  if (state.waitingForTutor) return 'thinking'
  return 'listen_idle'
}

function sentenceEmotion(state: CallState, turnId: number, idx: number): Emotion {
  const entry = state.entries.find((e) => e.kind === 'tutor' && e.turnId === turnId)
  if (entry?.kind !== 'tutor') return 'neutral'
  return entry.sentences.find((s) => s.idx === idx)?.emotion ?? 'neutral'
}
