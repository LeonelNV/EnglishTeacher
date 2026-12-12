/** Small inline charts for the profile: a score meter and a score trend line. */

import { formatScore } from './format'

/** A 0-1 score as a bar on a lighter track of the same hue. */
export function Meter(props: { value: number; label: string }) {
  const pct = Math.min(100, Math.max(0, props.value * 100))
  return (
    <div
      role="meter"
      aria-label={props.label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
      className="h-2.5 w-full overflow-hidden rounded-full bg-primary-soft"
    >
      <div
        className="h-full rounded-full bg-primary transition-[width] duration-500"
        style={{ width: `${pct.toFixed(1)}%` }}
      />
    </div>
  )
}

const WIDTH = 104
const HEIGHT = 40
const PAD = 4

/**
 * Score after each observation, on a fixed 0-100 scale so skills compare honestly.
 * The dashed line is the starting score (50); hovering a point shows its value.
 */
export function Sparkline(props: { values: number[]; label: string }) {
  const { values } = props
  if (values.length < 2) {
    return (
      <span style={{ width: WIDTH }} className="shrink-0 text-center text-xs text-muted">
        —
      </span>
    )
  }
  const x = (i: number) => PAD + (i * (WIDTH - 2 * PAD)) / (values.length - 1)
  const y = (v: number) => PAD + (1 - v) * (HEIGHT - 2 * PAD)
  const points = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')
  const last = values.length - 1
  const first = values[0] ?? 0
  const end = values[last] ?? 0
  return (
    <svg
      role="img"
      aria-label={`${props.label}: from ${formatScore(first)} to ${formatScore(end)} over ${String(values.length)} answers`}
      viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
      width={WIDTH}
      height={HEIGHT}
      className="shrink-0 overflow-visible"
    >
      <line
        x1={PAD}
        x2={WIDTH - PAD}
        y1={y(0.5)}
        y2={y(0.5)}
        className="stroke-line"
        strokeDasharray="2 3"
        strokeWidth={1}
      />
      <polyline
        points={points}
        fill="none"
        className="stroke-listening"
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      <circle
        cx={x(last)}
        cy={y(end)}
        r={4}
        className="fill-primary stroke-surface"
        strokeWidth={2}
      />
      {values.map((v, i) => (
        // Hit targets larger than the line, with the value as a native tooltip.
        <circle key={i} cx={x(i)} cy={y(v)} r={6} fill="transparent">
          <title>{`Answer ${String(i + 1)}: ${formatScore(v)}`}</title>
        </circle>
      ))}
    </svg>
  )
}
