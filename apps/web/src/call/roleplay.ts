/** Roleplay scenes (PLAN_V2.md, section 7): the scene list, goals and hints. */

import type { Level, Phrase } from '../ws/protocol'

/** The levels the learner can pick, easiest first (apps/api/app/levels.yaml). */
export const LEVELS: readonly Level[] = ['A2', 'B1', 'B2', 'C1']
/** The level preselected the first time. */
export const DEFAULT_LEVEL: Level = 'B1'

export interface ScenarioGoal {
  id: string
  /** What the learner sees, in Spanish. */
  es: string
  en: string
  /** Useful phrases for this goal: the hints. */
  phrases: Phrase[]
  /** The first level that has this goal. */
  from: Level
}

/** A scene as GET /api/scenarios gives it (apps/api/app/scenarios/*.yaml), with the
 * goals of every level. */
export interface Scenario {
  id: string
  title_es: string
  title_en: string
  /** The learner's role, in Spanish. */
  user_role_es: string
  goals: ScenarioGoal[]
}

export interface LevelInfo {
  id: Level
  /** A hint shows by itself after this many seconds of silence (0: only on request). */
  hint_after_s: number
}

/** GET /api/scenarios: the scenes and the levels to play them at. */
export interface RoleplayCatalog {
  levels: LevelInfo[]
  scenarios: Scenario[]
}

export function isLevel(value: unknown): value is Level {
  return LEVELS.includes(value as Level)
}

/** The scene as played at `level`: only the goals that level has. */
export function atLevel(scenario: Scenario, level: Level): Scenario {
  const top = LEVELS.indexOf(level)
  return { ...scenario, goals: scenario.goals.filter((g) => LEVELS.indexOf(g.from) <= top) }
}

export interface Hint {
  goal: ScenarioGoal
  phrase: Phrase
}

export function parseCatalog(data: unknown): RoleplayCatalog | null {
  if (typeof data !== 'object' || data === null) return null
  const { levels, scenarios } = data as Partial<RoleplayCatalog>
  if (!Array.isArray(levels) || !Array.isArray(scenarios)) return null
  const ok =
    levels.every((l: unknown) => isLevel((l as LevelInfo | null)?.id)) &&
    scenarios.every(
      (s: unknown) =>
        typeof s === 'object' &&
        s !== null &&
        typeof (s as Scenario).id === 'string' &&
        Array.isArray((s as Scenario).goals),
    )
  return ok ? { levels, scenarios } : null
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
