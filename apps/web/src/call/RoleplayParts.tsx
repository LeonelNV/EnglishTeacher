/** Roleplay pieces of the call screen: the scene picker, the goals and the hint. */

import { useState } from 'react'

import { CheckIcon, ChevronIcon, HintIcon } from '../design/icons'
import type { Loaded } from '../views/api'
import { goalProgress, type Hint, type Scenario } from './roleplay'

/** The scene's goals, with a check on the ones met. */
export function GoalsList(props: { scenario: Scenario; met: readonly string[] }) {
  return (
    <ul className="space-y-1.5" lang="es">
      {props.scenario.goals.map((goal) => {
        const done = props.met.includes(goal.id)
        return (
          <li key={goal.id} className="flex items-start gap-2 text-sm" data-done={done}>
            <span
              className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full ${
                done ? 'bg-fixed text-on-primary' : 'border border-line bg-surface'
              }`}
            >
              {done && <CheckIcon className="h-3.5 w-3.5" />}
            </span>
            <span className={done ? 'text-muted line-through decoration-muted/40' : ''}>
              {goal.es}
              <span className="sr-only">{done ? ' (done)' : ' (pending)'}</span>
            </span>
          </li>
        )
      })}
    </ul>
  )
}

function ProgressLabel(props: { scenario: Scenario; met: readonly string[]; complete: boolean }) {
  return props.complete ? (
    <>
      <CheckIcon /> Scene complete
    </>
  ) : (
    <>Goals {goalProgress(props.scenario, props.met)}</>
  )
}

/** Phone: a pill with the progress that opens the goals list. */
export function GoalsPill(props: {
  scenario: Scenario
  met: readonly string[]
  complete: boolean
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className="flex w-full max-w-sm flex-col items-center gap-2">
      <button
        type="button"
        onClick={() => {
          setOpen(!open)
        }}
        aria-expanded={open}
        data-testid="goals-pill"
        className={`chip min-h-11 shadow-card ${props.complete ? 'bg-good-soft text-fixed' : ''}`}
      >
        <ProgressLabel {...props} />
        <ChevronIcon className={`h-4 w-4 text-muted ${open ? '' : 'rotate-180'}`} />
      </button>
      {open && (
        <div className="card appear w-full p-4">
          <p className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">
            {props.scenario.title_en}
          </p>
          <GoalsList scenario={props.scenario} met={props.met} />
        </div>
      )}
    </div>
  )
}

/** Computer: the goals beside Aria, with the hint button. */
export function GoalsCard(props: {
  scenario: Scenario
  met: readonly string[]
  complete: boolean
  canHint: boolean
  onHint: () => void
}) {
  return (
    <section aria-label="Goals" className="card flex flex-col gap-3 p-4">
      <div>
        <p className="text-xs font-semibold tracking-wide text-muted uppercase">
          {props.scenario.title_en}
        </p>
        <p
          className={`flex items-center gap-1.5 text-sm font-semibold ${
            props.complete ? 'text-fixed' : ''
          }`}
          data-testid="goals-progress"
        >
          <ProgressLabel {...props} />
        </p>
      </div>
      <GoalsList scenario={props.scenario} met={props.met} />
      <button
        type="button"
        onClick={props.onHint}
        disabled={!props.canHint}
        className="btn btn-quiet px-4 text-sm"
      >
        <HintIcon className="h-5 w-5" /> Hint
      </button>
    </section>
  )
}

/** A useful phrase for the next pending goal, with its translation. */
export function HintCard(props: { hint: Hint; onClose: () => void }) {
  return (
    <aside
      aria-label="Hint"
      aria-live="polite"
      className="appear flex w-full max-w-sm items-start gap-3 rounded-2xl border border-[#f3e2a8] bg-[#fffbea] py-3 pr-1 pl-4 shadow-card"
    >
      <HintIcon className="mt-0.5 h-5 w-5 shrink-0 text-[#b88a00]" />
      <div className="min-w-0 flex-1">
        <p className="text-xs text-muted" lang="es">
          {props.hint.goal.es}
        </p>
        <p className="font-semibold">“{props.hint.phrase.en}”</p>
        <p className="text-sm text-muted" lang="es">
          {props.hint.phrase.es}
        </p>
      </div>
      <button
        type="button"
        aria-label="Close hint"
        onClick={props.onClose}
        className="grid h-11 w-11 shrink-0 place-items-center rounded-full text-muted"
      >
        ✕
      </button>
    </aside>
  )
}

const LEVEL_STYLE: Record<Scenario['level'], string> = {
  A2: 'bg-good-soft text-fixed',
  B1: 'bg-primary-soft text-primary',
  B2: 'bg-note text-wrong',
}

/** The scene list on the start screen (radio buttons). */
export function ScenarioPicker(props: {
  scenarios: Loaded<Scenario[]>
  selected: string
  onSelect: (id: string) => void
}) {
  const { scenarios } = props
  if (scenarios.status === 'loading') {
    return <p className="text-sm text-muted">Loading scenes…</p>
  }
  if (scenarios.status === 'error') {
    return <p className="text-sm text-wrong">Could not load the scenes. {scenarios.message}</p>
  }
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1.5 text-sm font-medium text-muted">Scene</legend>
      {scenarios.data.map((s) => {
        const checked = s.id === props.selected
        return (
          <div
            key={s.id}
            className={`rounded-2xl border transition-colors has-focus-visible:outline-3 has-focus-visible:outline-speaking ${
              checked ? 'border-primary bg-primary-soft/60' : 'border-line bg-surface'
            }`}
          >
            <label className="block cursor-pointer p-3">
              <input
                type="radio"
                name="scenario"
                value={s.id}
                checked={checked}
                onChange={() => {
                  props.onSelect(s.id)
                }}
                className="sr-only"
              />
              <span className="flex items-center gap-2">
                <span className="min-w-0 flex-1 font-semibold">{s.title_en}</span>
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${LEVEL_STYLE[s.level]}`}
                >
                  {s.level}
                </span>
              </span>
              <span className="block text-sm text-muted" lang="es">
                {s.title_es}
              </span>
            </label>
            {checked && (
              <div className="mx-3 mb-3 border-t border-line pt-2" data-testid="scene-details">
                <p className="mb-1.5 text-sm" lang="es">
                  {s.user_role_es}
                </p>
                <p className="mb-1 text-xs font-semibold tracking-wide text-muted uppercase">
                  Your goals
                </p>
                <GoalsList scenario={s} met={[]} />
              </div>
            )}
          </div>
        )
      })}
    </fieldset>
  )
}
