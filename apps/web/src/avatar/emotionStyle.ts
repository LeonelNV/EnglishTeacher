import type { Emotion } from './emotions'

/** Placeholder visuals until the avatar arrives (phase 3). */
export const EMOTION_STYLE: Record<Emotion, { face: string; chip: string }> = {
  neutral: { face: '🙂', chip: 'bg-slate-100 text-slate-600' },
  happy: { face: '😊', chip: 'bg-amber-100 text-amber-800' },
  laughing: { face: '😄', chip: 'bg-yellow-100 text-yellow-800' },
  surprised: { face: '😮', chip: 'bg-orange-100 text-orange-800' },
  curious: { face: '🤔', chip: 'bg-sky-100 text-sky-800' },
  thinking: { face: '💭', chip: 'bg-indigo-100 text-indigo-800' },
  explaining: { face: '🗣️', chip: 'bg-teal-100 text-teal-800' },
  encouraging: { face: '💪', chip: 'bg-emerald-100 text-emerald-800' },
  confused: { face: '😕', chip: 'bg-purple-100 text-purple-800' },
  sad: { face: '😢', chip: 'bg-blue-100 text-blue-800' },
}
