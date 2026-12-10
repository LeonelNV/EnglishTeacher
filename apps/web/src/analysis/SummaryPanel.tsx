import { Avatar } from '../avatar/Avatar'
import type { Area, SessionSummary } from '../ws/protocol'
import { AREA_LABEL, skillLabel } from './skills'

const AREAS: Area[] = ['grammar', 'vocabulary', 'fluency']

/** Shown while the server finishes the last analyses after hang-up. */
export function SummarizingPanel() {
  return (
    <section
      aria-live="polite"
      className="m-auto flex w-full max-w-md flex-col items-center gap-4 rounded-2xl bg-slate-50 p-8"
    >
      <Avatar pose="thinking" className="w-40" />
      <p className="text-slate-600">Preparing your summary…</p>
    </section>
  )
}

/** End-of-call summary: stats, what to work on (with an example), strengths. */
export function SummaryPanel(props: { summary: SessionSummary; onNewCall: () => void }) {
  const { stats, focus_areas: focus, strengths, errors_by_area: byArea } = props.summary
  const empty = stats.answers === 0

  return (
    <section
      aria-label="Call summary"
      className="m-auto flex w-full max-w-xl flex-col gap-5 overflow-y-auto rounded-2xl bg-slate-50 p-6"
    >
      <div className="flex items-center gap-4">
        <Avatar pose="talk_happy" className="w-20 shrink-0" />
        <div>
          <h2 className="text-xl font-semibold text-slate-900">Call summary</h2>
          <p className="text-sm text-slate-500">
            {empty ? 'Not enough to summarize this time.' : 'Here is how it went.'}
          </p>
        </div>
      </div>

      {!empty && (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4" data-testid="summary-stats">
          <Stat label="Answers" value={stats.answers} />
          <Stat label="Words" value={stats.words} />
          <Stat label="Words per minute" value={stats.wpm === null ? '—' : Math.round(stats.wpm)} />
          <Stat label="Fillers" value={stats.fillers} />
          <Stat label="Long pauses" value={stats.long_pauses} />
          {AREAS.map((area) => (
            <Stat key={area} label={`${AREA_LABEL[area]} corrections`} value={byArea[area]} />
          ))}
        </dl>
      )}

      {focus.length > 0 && (
        <div>
          <h3 className="mb-2 font-semibold text-slate-900">Focus on</h3>
          <ul className="space-y-3">
            {focus.map((f) => (
              <li key={f.skill} className="rounded-xl bg-white p-3 shadow-sm">
                <p className="font-medium text-slate-900">
                  {skillLabel(f.skill)}{' '}
                  <span className="text-sm font-normal text-slate-500">
                    · {f.count === 1 ? 'once' : `${String(f.count)} times`}
                  </span>
                </p>
                <p className="mt-1 text-sm">
                  <del className="text-rose-700 decoration-rose-400">{f.example.original}</del>
                  <span aria-hidden className="mx-1.5 text-slate-400">
                    →
                  </span>
                  <ins className="font-medium text-emerald-800 no-underline">
                    {f.example.correction}
                  </ins>
                </p>
                <p lang="es" className="text-sm text-slate-700">
                  {f.example.explanation_es}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {strengths.length > 0 && (
        <div>
          <h3 className="mb-2 font-semibold text-slate-900">You did well</h3>
          <ul className="flex flex-wrap gap-2">
            {strengths.map((s) => (
              <li
                key={s.skill}
                className="rounded-full bg-emerald-100 px-3 py-1 text-sm text-emerald-800"
              >
                {skillLabel(s.skill)}
              </li>
            ))}
          </ul>
        </div>
      )}

      <button
        type="button"
        onClick={props.onNewCall}
        className="self-center rounded-xl bg-emerald-600 px-5 py-3 font-medium text-white hover:bg-emerald-700"
      >
        New call
      </button>
    </section>
  )
}

function Stat({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="rounded-xl bg-white p-3 shadow-sm">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-lg font-semibold text-slate-900">{value}</dd>
    </div>
  )
}
