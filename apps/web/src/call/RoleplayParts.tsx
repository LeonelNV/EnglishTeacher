/** Roleplay pieces of the call screen: the scene picker, the goals and the hint. */

import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { CheckIcon, ChevronIcon, HintIcon } from '../design/icons'
import type { Loaded } from '../views/api'
import type { Level } from '../ws/protocol'
import {
  atLevel,
  goalProgress,
  LEVELS,
  type Hint,
  type RoleplayCatalog,
  type Scenario,
} from './roleplay'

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

/**
 * The level of the scene: a track with a stop per level and a knob, like a stepped slider.
 * Tap a stop or drag the knob; arrow keys move it one level.
 */
export function LevelSlider(props: { value: Level; onChange: (level: Level) => void }) {
  const stops = useRef<HTMLDivElement | null>(null)
  const index = LEVELS.indexOf(props.value)
  const last = LEVELS.length - 1

  function pick(clientX: number) {
    const box = stops.current?.getBoundingClientRect()
    if (!box || box.width === 0) return
    const share = Math.min(1, Math.max(0, (clientX - box.left) / box.width))
    const next = LEVELS[Math.round(share * last)]
    if (next !== props.value) props.onChange(next)
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const moves: Partial<Record<string, number>> = {
      ArrowRight: index + 1,
      ArrowUp: index + 1,
      ArrowLeft: index - 1,
      ArrowDown: index - 1,
      Home: 0,
      End: last,
    }
    const to = moves[event.key]
    if (to === undefined) return
    event.preventDefault()
    const next = LEVELS[Math.min(last, Math.max(0, to))]
    if (next !== props.value) props.onChange(next)
  }

  return (
    <div className="flex items-center gap-3">
      <span id="level-label" className="text-sm font-medium text-muted">
        Level
      </span>
      <div
        role="slider"
        tabIndex={0}
        aria-labelledby="level-label"
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={index}
        aria-valuetext={props.value}
        onKeyDown={onKeyDown}
        onPointerDown={(event: PointerEvent<HTMLDivElement>) => {
          event.currentTarget.setPointerCapture(event.pointerId)
          pick(event.clientX)
        }}
        onPointerMove={(event: PointerEvent<HTMLDivElement>) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) pick(event.clientX)
        }}
        className="flex h-11 min-w-0 flex-1 cursor-pointer touch-pan-y items-center rounded-full border border-line bg-surface-soft px-5 focus-visible:outline-3 focus-visible:outline-speaking"
      >
        <div ref={stops} className="relative h-full flex-1">
          <span className="absolute inset-x-0 top-1/2 h-0.5 -translate-y-1/2 rounded-full bg-line" />
          {LEVELS.map((lvl, i) => (
            <span
              key={lvl}
              className="absolute top-1/2 h-1.5 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-muted/60"
              style={{ left: `${String((i / last) * 100)}%` }}
            />
          ))}
          <span
            data-testid="level-knob"
            className="absolute top-1/2 h-6 w-6 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary shadow-md transition-[left] duration-150 motion-reduce:transition-none"
            style={{ left: `${String((index / last) * 100)}%` }}
          />
        </div>
      </div>
      <span className="w-7 text-right font-semibold tabular-nums" aria-hidden="true">
        {props.value}
      </span>
    </div>
  )
}

/** The scene list on the start screen (radio buttons). The chosen scene opens with the
 * level slider and its goals at that level. */
export function ScenarioPicker(props: {
  catalog: Loaded<RoleplayCatalog>
  selected: string
  onSelect: (id: string) => void
  level: Level
  onLevelChange: (level: Level) => void
}) {
  const { catalog } = props
  if (catalog.status === 'loading') {
    return <p className="text-sm text-muted">Loading scenes…</p>
  }
  if (catalog.status === 'error') {
    return <p className="text-sm text-wrong">Could not load the scenes. {catalog.message}</p>
  }
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1.5 text-sm font-medium text-muted">Scene</legend>
      {catalog.data.scenarios.map((s) => {
        const checked = s.id === props.selected
        return (
          <div
            key={s.id}
            className={`rounded-2xl border transition-colors has-[input:focus-visible]:outline-3 has-[input:focus-visible]:outline-speaking ${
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
              <span className="block font-semibold">{s.title_en}</span>
              <span className="block text-sm text-muted" lang="es">
                {s.title_es}
              </span>
            </label>
            {checked && (
              <div className="mx-3 mb-3 border-t border-line pt-2" data-testid="scene-details">
                <p className="mb-2 text-sm" lang="es">
                  {s.user_role_es}
                </p>
                <div className="mb-2">
                  <LevelSlider value={props.level} onChange={props.onLevelChange} />
                </div>
                <p className="mb-1 text-xs font-semibold tracking-wide text-muted uppercase">
                  Your goals
                </p>
                <GoalsList scenario={atLevel(s, props.level)} met={[]} />
              </div>
            )}
          </div>
        )
      })}
    </fieldset>
  )
}
