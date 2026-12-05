/** Emotion tags used by the tutor. Must match apps/api/app/emotions.py (checked by a test). */
export const EMOTIONS = [
  'neutral',
  'happy',
  'laughing',
  'surprised',
  'curious',
  'thinking',
  'explaining',
  'encouraging',
  'confused',
  'sad',
] as const

export type Emotion = (typeof EMOTIONS)[number]

export function isEmotion(value: unknown): value is Emotion {
  return typeof value === 'string' && (EMOTIONS as readonly string[]).includes(value)
}
