import { Avatar } from '../avatar/Avatar'
import { PhoneIcon, Sparkle } from '../design/icons'
import type { Area, SessionSummary } from '../ws/protocol'
import { AREA_LABEL, skillLabel } from './skills'

const AREAS: Area[] = ['grammar', 'vocabulary', 'fluency']

/** Shown while the server finishes the last analyses after hang-up. */
export function SummarizingPanel() {
  return (
    <section
      aria-live="polite"
      className="card appear m-auto flex w-full max-w-md flex-col items-center gap-5 p-8"
    >
      <div className="stage" data-state="thinking">
        <Avatar pose="thinking" framed className="w-36 sm:w-40" />
      </div>
      <p className="text-muted">Preparing your summary…</p>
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
      className="card appear m-auto flex w-full max-w-xl flex-col gap-5 overflow-y-auto p-5 sm:p-6"
    >
      <div className="flex items-center gap-4">
        <div className="stage shrink-0" data-state="listening">
          <Avatar pose="talk_happy" framed className="w-20" />
        </div>
        <div>
          <h2 className="heading text-2xl">Call summary</h2>
          <p className="text-sm text-muted">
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
          <h3 className="heading mb-2 text-lg">Focus on</h3>
          <ul className="space-y-3">
            {focus.map((f) => (
              <li key={f.skill} className="rounded-2xl border border-note-line bg-note p-3">
                <p className="font-semibold">
                  {skillLabel(f.skill)}{' '}
                  <span className="text-sm font-normal text-muted">
                    · {f.count === 1 ? 'once' : `${String(f.count)} times`}
                  </span>
                </p>
                <p className="mt-1 text-sm">
                  <del className="text-wrong decoration-wrong/50">{f.example.original}</del>
                  <span aria-hidden className="mx-1.5 text-muted">
                    →
                  </span>
                  <ins className="font-semibold text-fixed no-underline">
                    {f.example.correction}
                  </ins>
                </p>
                <p lang="es" className="text-sm">
                  {f.example.explanation_es}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {strengths.length > 0 && (
        <div>
          <h3 className="heading mb-2 text-lg">You did well</h3>
          <ul className="flex flex-wrap gap-2">
            {strengths.map((s) => (
              <li key={s.skill} className="chip">
                <Sparkle className="h-4 w-4" />
                {skillLabel(s.skill)}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* On a phone the button stays at the bottom of the panel, in thumb reach. */}
      <div className="sticky -bottom-5 -mx-5 -mb-5 bg-surface/95 px-5 pt-2 pb-5 backdrop-blur sm:static sm:m-0 sm:bg-transparent sm:p-0 sm:backdrop-blur-none">
        <button
          type="button"
          onClick={props.onNewCall}
          className="btn btn-accent w-full py-3.5 text-lg sm:mx-auto sm:flex sm:w-auto sm:py-2.5 sm:text-base"
        >
          <PhoneIcon /> New call
        </button>
      </div>
    </section>
  )
}

function Stat({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="rounded-2xl bg-surface-soft p-3">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="heading text-xl tabular-nums">{value}</dd>
    </div>
  )
}
