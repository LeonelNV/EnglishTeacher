/** Roleplay scenes (PLAN_V2.md, section 7): the scene list, goals and hints. */

import type { Phrase } from '../ws/protocol'

export interface ScenarioGoal {
  id: string
  /** What the learner sees, in Spanish. */
  es: string
  en: string
  /** Useful phrases for this goal: the hints. */
  phrases: Phrase[]
}

/** A scene as GET /api/scenarios gives it (apps/api/app/scenarios/*.yaml). */
export interface Scenario {
  id: string
  title_es: string
  title_en: string
  level: 'A2' | 'B1' | 'B2'
  /** The learner's role, in Spanish. */
  user_role_es: string
  goals: ScenarioGoal[]
}

export interface Hint {
  goal: ScenarioGoal
  phrase: Phrase
}

export function parseScenarios(data: unknown): Scenario[] | null {
  if (!Array.isArray(data)) return null
  const ok = data.every(
    (s: unknown) =>
      typeof s === 'object' &&
      s !== null &&
      typeof (s as Scenario).id === 'string' &&
      Array.isArray((s as Scenario).goals),
  )
  return ok ? (data as Scenario[]) : null
}

/** The hints for the goals still pending, in the scene's order: every phrase of the first
 * pending goal, then the next goal's. */
export function pendingHints(scenario: Scenario, met: readonly string[]): Hint[] {
  return scenario.goals
    .filter((goal) => !met.includes(goal.id))
    .flatMap((goal) => goal.phrases.map((phrase) => ({ goal, phrase })))
}

/** The `n`-th hint (it cycles), or null once every goal is met. */
export function hintAt(scenario: Scenario, met: readonly string[], n: number): Hint | null {
  const hints = pendingHints(scenario, met)
  return hints.length ? hints[n % hints.length] : null
}

/** "2/4": goals met over goals in the scene. */
export function goalProgress(scenario: Scenario, met: readonly string[]): string {
  const done = scenario.goals.filter((g) => met.includes(g.id)).length
  return `${String(done)}/${String(scenario.goals.length)}`
}
