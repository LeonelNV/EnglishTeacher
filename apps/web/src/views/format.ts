/** Number and date formats shared by the profile and metrics views. */

import { formatDue } from '../call/lesson'

/** "en-US-Chirp3-HD-Leda" → "Leda (Google)"; "af_heart" → "Heart (Kokoro)". */
export function voiceName(provider: string, voice: string): string {
  const name = voice.split(/[-_]/).at(-1) ?? voice
  const label = name.charAt(0).toUpperCase() + name.slice(1)
  return `${label} (${provider.charAt(0).toUpperCase()}${provider.slice(1)})`
}

export function formatMs(ms: number | null): string {
  return ms === null ? '—' : `${Math.round(ms).toLocaleString('en-US')} ms`
}

export function formatUsd(usd: number): string {
  return `$${usd.toFixed(usd >= 1 ? 2 : 4)}`
}

/** A 0-1 skill score as a whole number out of 100. */
export function formatScore(score: number): string {
  return String(Math.round(score * 100))
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export function formatNumber(value: number | null, digits = 0): string {
  return value === null ? '—' : value.toFixed(digits)
}

/** "Review due", "Review tomorrow", "Review in 7 days"… */
export function reviewText(nextDue: string, now: Date = new Date()): string {
  return new Date(nextDue) <= now ? 'Review due' : `Review ${formatDue(nextDue, now)}`
}

/** "Free talk", "Roleplay" or "Lesson". */
export function modeLabel(mode: string | undefined): string {
  if (mode === 'roleplay') return 'Roleplay'
  return mode === 'lesson' ? 'Lesson' : 'Free talk'
}
