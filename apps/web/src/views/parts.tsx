import type { Loaded } from './api'

/** A labeled number, as in the call summary. */
export function Stat(props: { label: string; value: number | string }) {
  return (
    <div className="rounded-xl bg-white p-3 shadow-sm ring-1 ring-slate-100">
      <dt className="text-xs text-slate-500">{props.label}</dt>
      <dd className="text-lg font-semibold text-slate-900 tabular-nums">{props.value}</dd>
    </div>
  )
}

/** What a view shows while its data loads or when it failed. */
export function LoadState(props: { loaded: Loaded<unknown> }) {
  if (props.loaded.status === 'error') {
    return (
      <p role="alert" className="rounded-2xl bg-rose-50 p-4 text-rose-800">
        Could not load this page. {props.loaded.message}
      </p>
    )
  }
  return (
    <p aria-live="polite" className="text-slate-500">
      Loading…
    </p>
  )
}
