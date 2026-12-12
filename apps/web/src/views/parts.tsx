import type { Loaded } from './api'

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
