import type { CallModeInfo, Loaded } from './api'
import { modeLabel } from './format'

/** A labeled number, as in the call summary. */
export function Stat(props: { label: string; value: number | string }) {
  return (
    <div className="card p-3 sm:p-4">
      <dt className="text-xs leading-snug text-muted">{props.label}</dt>
      <dd className="heading text-lg tabular-nums sm:text-2xl">{props.value}</dd>
    </div>
  )
}

/** What a view shows while its data loads or when it failed. */
export function LoadState(props: { loaded: Loaded<unknown> }) {
  if (props.loaded.status === 'error') {
    return (
      <p role="alert" className="appear rounded-2xl border border-note-line bg-note p-4 text-wrong">
        Could not load this page. {props.loaded.message}
      </p>
    )
  }
  return (
    <p aria-live="polite" className="text-muted">
      Loading…
    </p>
  )
}

export interface TableRow {
  key: string
  strong?: boolean
  cells: React.ReactNode[]
}

/**
 * A table on a computer; on a phone each row becomes a block (its first cell as the
 * title, the rest as label: value), so nothing runs off the screen. The first
 * `textColumns` columns are text, the rest numbers (right-aligned in the table).
 */
export function DataTable(props: {
  label: string
  head: string[]
  rows: TableRow[]
  textColumns?: number
  /** The column (by index) that may wrap, for long labels; the rest stays on one line. */
  wrap?: number
}) {
  const align = (i: number) =>
    `${i >= (props.textColumns ?? 1) ? 'text-right' : ''} ${i === props.wrap ? 'wrap' : ''}`
  return (
    <>
      <div className="card hidden overflow-x-auto md:block">
        <table className="data-table w-full text-sm" aria-label={props.label}>
          <thead className="text-left text-muted">
            <tr>
              {props.head.map((h, i) => (
                <th key={h} className={`px-4 py-2.5 font-semibold ${align(i)}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="tabular-nums [&>tr]:border-t [&>tr]:border-line/70">
            {props.rows.map((row) => (
              <tr key={row.key} className={row.strong ? 'bg-surface-soft font-semibold' : ''}>
                {row.cells.map((cell, i) => (
                  <td key={i} className={`px-4 py-2.5 ${align(i)}`}>
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul
        aria-label={props.label}
        className="card divide-y divide-line/70 overflow-hidden md:hidden"
      >
        {props.rows.map((row) => (
          <li key={row.key} className={`px-4 py-3 ${row.strong ? 'bg-surface-soft' : ''}`}>
            <p className="font-semibold">{row.cells[0]}</p>
            <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-1 text-sm tabular-nums">
              {row.cells.slice(1).map((cell, i) => (
                <div key={props.head[i + 1]} className="flex min-w-0 justify-between gap-2">
                  <dt className="min-w-0 text-muted">{props.head[i + 1]}</dt>
                  <dd className={`text-right ${row.strong ? 'font-semibold' : ''}`}>{cell}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
    </>
  )
}

/** "Free talk" with its topic, or "Roleplay" with its scene, on a second line. */
export function CallMode({ call }: { call: CallModeInfo & { topic?: string | null } }) {
  const detail = call.mode === 'roleplay' ? call.scene : call.topic
  return (
    <span>
      {modeLabel(call.mode)}
      {call.mode === 'roleplay' && call.level && ` · ${call.level}`}
      {detail && <span className="block text-xs text-muted">{detail}</span>}
    </span>
  )
}
