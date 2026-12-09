import type { Emotion } from './emotions'

/** Colors of the emotion tag shown next to each sentence in the transcript. */
export const EMOTION_CHIP: Record<Emotion, string> = {
  neutral: 'bg-slate-100 text-slate-600',
  happy: 'bg-amber-100 text-amber-800',
  laughing: 'bg-yellow-100 text-yellow-800',
  surprised: 'bg-orange-100 text-orange-800',
  curious: 'bg-sky-100 text-sky-800',
  thinking: 'bg-indigo-100 text-indigo-800',
  explaining: 'bg-teal-100 text-teal-800',
  encouraging: 'bg-emerald-100 text-emerald-800',
  confused: 'bg-purple-100 text-purple-800',
  sad: 'bg-blue-100 text-blue-800',
}
