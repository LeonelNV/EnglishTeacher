import { Avatar } from '../avatar/Avatar'
import { formatDue, RESULT_LABEL } from '../call/lesson'
import { CheckIcon, PhoneIcon, Sparkle } from '../design/icons'
import { formatScore } from '../views/format'
import type { Area, LessonSummary, RoleplaySummary, SessionSummary } from '../ws/protocol'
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
  const {
    stats,
    focus_areas: focus,
    strengths,
    errors_by_area: byArea,
    roleplay,
    lesson,
  } = props.summary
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

      {roleplay && <SceneSummary scene={roleplay} />}
      {lesson && <LessonSummarySection lesson={lesson} />}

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

/** Roleplay: the goals met and pending, and useful phrases to try next time. */
function SceneSummary({ scene }: { scene: RoleplaySummary }) {
  const met = scene.goals.filter((g) => g.met).length
  return (
    <div data-testid="scene-summary">
      <h3 className="heading mb-1 text-lg">
        {scene.complete ? 'Scene complete' : 'Scene goals'}{' '}
        <span className="text-sm font-normal text-muted">
          · {met}/{scene.goals.length}
        </span>
      </h3>
      <p className="mb-2 text-sm text-muted">
        <span lang="es">{scene.title_es}</span>
        {scene.level && ` · ${scene.level}`}
      </p>
      <ul className="space-y-1.5" lang="es">
        {scene.goals.map((g) => (
          <li key={g.id} className="flex items-start gap-2 text-sm">
            <span
              className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full ${
                g.met ? 'bg-fixed text-on-primary' : 'border border-line bg-surface'
              }`}
            >
              {g.met && <CheckIcon className="h-3.5 w-3.5" />}
            </span>
            <span>
              {g.es}
              <span className="sr-only">{g.met ? ' (done)' : ' (pending)'}</span>
            </span>
          </li>
        ))}
      </ul>
      {scene.phrases.length > 0 && (
        <>
          <h4 className="mt-4 mb-2 font-semibold">Phrases to try next time</h4>
          <ul className="space-y-2">
            {scene.phrases.map((p) => (
              <li key={p.en} className="rounded-2xl bg-surface-soft px-3 py-2">
                <p className="font-semibold">“{p.en}”</p>
                <p className="text-sm text-muted" lang="es">
                  {p.es}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}

/** Lesson: drills right, each skill's score before and after, and its next review. */
function LessonSummarySection({ lesson }: { lesson: LessonSummary }) {
  const total = lesson.complete ? lesson.done : lesson.drills
  return (
    <div data-testid="lesson-summary">
      <h3 className="heading mb-1 text-lg">
        {lesson.complete ? 'Lesson complete' : 'Lesson not finished'}{' '}
        <span className="text-sm font-normal text-muted">
          · {lesson.right}/{total} right on the first try
        </span>
      </h3>
      <ul className="mb-3 space-y-2">
        {lesson.skills.map((s) => (
          <li key={s.skill} className="rounded-2xl bg-surface-soft px-3 py-2">
            <p className="font-semibold">
              {skillLabel(s.skill)}
              {s.title_es && (
                <span className="font-normal text-muted" lang="es">
                  {' '}
                  · {s.title_es}
                </span>
              )}
            </p>
            {s.score_after !== null && (
              <p className="text-sm" data-testid="lesson-score-change">
                Score {s.score_before === null ? 'new' : formatScore(s.score_before)} →{' '}
                <span className="font-semibold">{formatScore(s.score_after)}</span>
              </p>
            )}
            {s.next_due && (
              <p className="text-sm text-muted" data-testid="lesson-next-review">
                {s.passed === true && `Moved up to box ${String(s.box)}. `}
                {s.passed === false && 'Back to box 1. '}
                Next review {formatDue(s.next_due)}.
              </p>
            )}
          </li>
        ))}
      </ul>
      {lesson.results.length > 0 && (
        <ol className="space-y-1.5">
          {lesson.results.map((r) => {
            const right = r.first_result === 'correct'
            return (
              <li key={r.n} className="flex items-start gap-2 text-sm" data-result={r.result}>
                <span
                  className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full text-xs font-bold ${
                    right ? 'bg-fixed text-on-primary' : 'border border-line bg-surface text-muted'
                  }`}
                >
                  {right ? <CheckIcon className="h-3.5 w-3.5" /> : r.n}
                </span>
                <span>
                  {r.shown}
                  <span className="block text-muted">
                    {RESULT_LABEL[r.result]}
                    {r.tries > 1 && ' on the second try'}
                    {r.answer && ` · “${r.answer}”`}
                  </span>
                </span>
              </li>
            )
          })}
        </ol>
      )}
    </div>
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
