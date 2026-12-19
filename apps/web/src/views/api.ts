/** Read-only views of the learning profile and the latency metrics (apps/api/app/routes.py). */

import { useEffect, useState } from 'react'

import type { Area } from '../ws/protocol'

export interface RecentError {
  original: string
  correction: string
  explanation_es: string
}

export interface SkillView {
  skill: string
  area: Area
  score: number
  n_observations: number
  /** Score after each observation, oldest first (the last ones only). */
  trend: number[]
  recent_errors: RecentError[]
}

/** A call's mode, and its roleplay scene (missing from servers before v2 phase 3). */
export interface CallModeInfo {
  mode?: 'free' | 'roleplay'
  scene?: string | null
  /** A roleplay's level (A2…C1). */
  level?: string | null
}

export interface FluencyCall extends CallModeInfo {
  session_id: string
  started_at: string
  answers: number
  words: number
  wpm: number | null
  fillers_per_100_words: number | null
  long_pauses: number
}

export interface ProfileData {
  skills: SkillView[]
  /** What the tutor is told to practice, and what it need not push. */
  weak: string[]
  strong: string[]
  min_observations: number
  fluency: FluencyCall[]
  answers_analyzed: number
}

export interface LatencyStat {
  name: string
  n: number
  p50: number | null
  p95: number | null
}

export interface SessionMetrics extends CallModeInfo {
  session_id: string
  started_at: string
  topic: string | null
  /** A benchmark or test run: shown, but not part of the profile. */
  test: boolean
  turns: number
  end_to_first_audio_p50: number | null
  client_end_to_audio_p50: number | null
  cost_usd: number
  /** Where the app was opened (null: calls before v2). */
  origin?: string | null
  /** Median network round trip of the call (ms). */
  rtt_ms?: number | null
}

/** End-to-end latency of the calls made from one origin (PC, local network, Tailscale). */
export interface OriginLatency {
  origin: string
  sessions: number
  turns: number
  client_p50: number | null
  client_p95: number | null
  server_p50: number | null
  rtt_p50: number | null
}

export interface LlmUsage {
  purpose: string
  calls: number
  errors: number
  p50_total_ms: number | null
  p50_first_token_ms: number | null
  cost_usd: number
}

export interface MetricsData {
  sessions: number
  turns: number
  latency: LatencyStat[]
  per_session: SessionMetrics[]
  /** Missing from servers before v2. */
  by_origin?: OriginLatency[]
  llm: LlmUsage[]
  budget: { spent_usd: number; limit_usd: number }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function hasArrays(data: Record<string, unknown>, keys: string[]): boolean {
  return keys.every((key) => Array.isArray(data[key]))
}

/** Checks the shape the views rely on; the server is trusted for the rest. */
export function parseProfile(data: unknown): ProfileData | null {
  if (!isObject(data) || !hasArrays(data, ['skills', 'weak', 'strong', 'fluency'])) return null
  return data as unknown as ProfileData
}

export function parseMetrics(data: unknown): MetricsData | null {
  if (!isObject(data) || !hasArrays(data, ['latency', 'per_session', 'llm'])) return null
  if (!isObject(data.budget)) return null
  return data as unknown as MetricsData
}

export type Loaded<T> =
  { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: T }

type Result<T> = { status: 'error'; message: string } | { status: 'ready'; data: T }

/** GETs `url` and validates the JSON; reloads when `url` changes. */
export function useJson<T>(url: string, parse: (data: unknown) => T | null): Loaded<T> {
  const [result, setResult] = useState<{ url: string; value: Result<T> } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const settle = (value: Result<T>) => {
      if (!controller.signal.aborted) setResult({ url, value })
    }
    fetch(url, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`The server answered ${String(response.status)}.`)
        const data = parse(await response.json())
        if (data === null) throw new Error('The server sent an unexpected answer.')
        settle({ status: 'ready', data })
      })
      .catch((error: unknown) => {
        settle({
          status: 'error',
          message: error instanceof Error ? error.message : 'Could not load the data.',
        })
      })
    return () => {
      controller.abort()
    }
  }, [url, parse])

  // A result for a previous url means the new one is still loading.
  return result?.url === url ? result.value : { status: 'loading' }
}
