import { useState } from 'react'

import { skillLabel } from '../analysis/skills'
import { parseMetrics, useJson, type LessonSkill, type MetricsData } from './api'
import { formatDate, formatMs, formatNumber, formatUsd, voiceName } from './format'
import { PageHeader, TAB_BAR_ROOM } from './NavLinks'
import { CallMode, DataTable, LoadState, Stat, type TableRow } from './parts'

const RANGES = [5, 10, 20, 0] as const // 0 = every call
type Range = (typeof RANGES)[number]

const MODES = [
  { mode: '', label: 'All' },
  { mode: 'free', label: 'Free talk' },
  { mode: 'roleplay', label: 'Roleplay' },
  { mode: 'lesson', label: 'Lesson' },
] as const
type ModeFilter = (typeof MODES)[number]['mode']

const STAGE_LABEL: Record<string, string> = {
  stt_ms: 'Speech to text',
  llm_first_token_ms: 'LLM first token',
  llm_first_sentence_ms: 'LLM first sentence',
  tts_first_audio_ms: 'Text to speech, first audio',
  end_to_first_audio_ms: 'You stop → Aria speaks (server)',
  client_end_to_audio_ms: 'You stop → Aria speaks (browser)',
}

// The two end-to-end measures: what the learner actually waits.
const END_TO_END = new Set(['end_to_first_audio_ms', 'client_end_to_audio_ms'])

const ORIGIN_LABEL: Record<string, string> = {
  pc: 'This PC',
  lan: 'Local network',
  tailnet: 'Tailscale',
  other: 'Other',
  unknown: 'Before v2',
}

function originLabel(origin: string | null | undefined): string {
  const key = origin ?? 'unknown'
  return key in ORIGIN_LABEL ? ORIGIN_LABEL[key] : key
}

const PURPOSE_LABEL: Record<string, string> = {
  tutor: 'Tutor (Aria)',
  analyzer: 'Error analysis',
  history_summary: 'Memory summary',
  goals: 'Roleplay goals',
  lesson_plan: 'Lesson plan',
  drill_eval: 'Exercise grading',
}

/** /metrics: latency percentiles and LLM usage over the last calls. */
export function MetricsPage() {
  const [range, setRange] = useState<Range>(10)
  const [mode, setMode] = useState<ModeFilter>('')
  const query = `sessions=${String(range)}${mode ? `&mode=${mode}` : ''}`
  const metrics = useJson(`/api/metrics?${query}`, parseMetrics)
  return (
    <main className={`mx-auto max-w-3xl px-4 lg:max-w-5xl pt-5 sm:px-6 ${TAB_BAR_ROOM}`}>
      <PageHeader current="metrics" subtitle="Latency and usage" />
      <div
        role="group"
        aria-label="Calls to include"
        className="mb-6 flex flex-wrap items-center gap-2"
      >
        <span className="text-sm text-muted">Last</span>
        {RANGES.map((r) => (
          <button
            key={r}
            type="button"
            aria-pressed={r === range}
            onClick={() => {
              setRange(r)
            }}
            className={`btn px-3.5 py-1 text-sm ${r === range ? 'btn-primary' : 'btn-quiet'}`}
          >
            {r === 0 ? 'All' : r}
          </button>
        ))}
        <span className="text-sm text-muted">calls</span>
      </div>
      <div role="group" aria-label="Kind of call" className="-mt-3 mb-6 flex flex-wrap gap-2">
        {MODES.map((m) => (
          <button
            key={m.mode}
            type="button"
            aria-pressed={m.mode === mode}
            onClick={() => {
              setMode(m.mode)
            }}
            className={`btn px-3.5 py-1 text-sm ${m.mode === mode ? 'btn-primary' : 'btn-quiet'}`}
          >
            {m.label}
          </button>
        ))}
      </div>
      {metrics.status === 'ready' ? (
        <MetricsView metrics={metrics.data} mode={mode} />
      ) : (
        <LoadState loaded={metrics} />
      )}
    </main>
  )
}

export function MetricsView({ metrics, mode = '' }: { metrics: MetricsData; mode?: ModeFilter }) {
  const lessons = mode === '' || mode === 'lesson' ? metrics.lessons : undefined
  if (metrics.sessions === 0) {
    return (
      <div className="appear flex flex-col gap-8">
        <p className="card p-6 text-muted">
          No measured calls yet. Latency is recorded on every answer from Aria.
        </p>
        {lessons && lessons.skills.length > 0 && <LessonsTable lessons={lessons} />}
      </div>
    )
  }
  const { budget } = metrics
  return (
    <div className="appear flex flex-col gap-8">
      <dl className="grid grid-cols-3 gap-3">
        <Stat label="Calls" value={metrics.sessions} />
        <Stat label="Answers from Aria" value={metrics.turns} />
        <Stat
          label="LLM spend (all time)"
          value={`${formatUsd(budget.spent_usd)} of ${formatUsd(budget.limit_usd)}`}
        />
      </dl>

      {lessons && (lessons.skills.length > 0 || mode === 'lesson') && (
        <LessonsTable lessons={lessons} />
      )}

      <Table
        title="Latency per stage"
        wrap={0}
        note="p50: half of Aria's answers were at least this fast. p95: all but the slowest 5%."
        head={['Stage', 'p50', 'p95', 'Answers']}
        rows={metrics.latency.map((s) => ({
          key: s.name,
          strong: END_TO_END.has(s.name),
          cells: [STAGE_LABEL[s.name] ?? s.name, formatMs(s.p50), formatMs(s.p95), s.n],
        }))}
      />

      {metrics.by_origin && metrics.by_origin.length > 0 && (
        <Table
          title="By where you called from"
          note="You stop → Aria speaks, as the browser measured it (it includes the network) and as the server did (it doesn't). Network: median round trip between the browser and the server; on Tailscale it tells home from away."
          head={['From', 'Calls', 'Answers', 'Browser p50', 'Browser p95', 'Server p50', 'Network']}
          rows={metrics.by_origin.map((o) => ({
            key: o.origin,
            cells: [
              originLabel(o.origin),
              o.sessions,
              o.turns,
              formatMs(o.client_p50),
              formatMs(o.client_p95),
              formatMs(o.server_p50),
              formatMs(o.rtt_p50),
            ],
          }))}
        />
      )}

      <Table
        title="Per call"
        note="Median wait from the end of your answer to Aria's first sound. Test: a benchmark or test run, left out of your profile."
        head={['Call', 'Mode', 'From', 'Answers', 'Server p50', 'Browser p50', 'Network', 'Cost']}
        textColumns={3}
        wrap={1}
        rows={metrics.per_session.map((s) => ({
          key: s.session_id,
          cells: [
            formatDate(s.started_at),
            <span key="mode" className="inline-flex items-center gap-2">
              <CallMode call={s} />
              {s.test && (
                <span className="rounded-full bg-surface-soft px-2 py-0.5 text-xs font-semibold text-muted">
                  Test
                </span>
              )}
            </span>,
            originLabel(s.origin),
            s.turns,
            formatMs(s.end_to_first_audio_p50),
            formatMs(s.client_end_to_audio_p50),
            formatMs(s.rtt_ms ?? null),
            formatUsd(s.cost_usd),
          ],
        }))}
      />

      {metrics.voices && metrics.voices.length > 0 && (
        <Table
          title="Voices"
          note={voiceNote(metrics.voice_chars)}
          head={['Voice', 'Sentences', 'p50', 'p95', 'Errors', 'As backup']}
          rows={metrics.voices.map((v) => ({
            key: `${v.provider}-${v.voice}`,
            cells: [
              voiceName(v.provider, v.voice),
              v.sentences,
              formatMs(v.p50_ms),
              formatMs(v.p95_ms),
              v.errors,
              v.as_backup,
            ],
          }))}
        />
      )}

      <Table
        title="LLM calls"
        note="Calls made during these calls. Times count successful calls only."
        head={['Purpose', 'Calls', 'Errors', 'p50 total', 'p50 first token', 'Cost']}
        rows={metrics.llm.map((u) => ({
          key: u.purpose,
          cells: [
            PURPOSE_LABEL[u.purpose] ?? u.purpose,
            u.calls,
            u.errors,
            formatMs(u.p50_total_ms),
            formatMs(u.p50_first_token_ms),
            formatUsd(u.cost_usd),
          ],
        }))}
      />
    </div>
  )
}

function voiceNote(chars: MetricsData['voice_chars']): string {
  const note = 'Time to make the audio of each sentence.'
  if (!chars) return note
  return `${note} As backup: sentences the local voice spoke because the cloud one couldn't. Cloud voice this month: ${chars.month.toLocaleString('en-US')} of ${chars.limit.toLocaleString('en-US')} characters, then the local voice takes over.`
}

const LESSONS_SHOWN = 6

/** "50% → 75%": right on the first try, one value per lesson (the last ones). */
function firstTries(skill: LessonSkill): string {
  const shown = skill.lessons
    .slice(-LESSONS_SHOWN)
    .map((l) => `${String(Math.round((l.right / l.drills) * 100))}%`)
  return (skill.lessons.length > LESSONS_SHOWN ? '… ' : '') + shown.join(' → ')
}

function rate(value: number | null): string {
  return value === null ? 'Not enough calls yet' : formatNumber(value, 2)
}

function LessonsTable({ lessons }: { lessons: NonNullable<MetricsData['lessons']> }) {
  if (lessons.skills.length === 0) {
    return (
      <section aria-labelledby="table-lessons">
        <h2 id="table-lessons" className="heading text-xl">
          Lessons
        </h2>
        <p className="text-sm text-muted">No lesson with exercises yet.</p>
      </section>
    )
  }
  return (
    <Table
      title="Lessons"
      note={`All your lessons. First try: exercises right on the first try, lesson by lesson. Mistakes: how many of that skill you made per 100 words in free talk and roleplay, before and after its first lesson; each side needs ${String(lessons.min_words)} words.`}
      head={['Skill', 'First try', 'Mistakes before', 'Mistakes after']}
      rows={lessons.skills.map((s) => ({
        key: s.skill,
        cells: [
          skillLabel(s.skill),
          firstTries(s),
          rate(s.before.per_100_words),
          rate(s.after.per_100_words),
        ],
      }))}
    />
  )
}

/** A titled table with a note under the title. */
function Table(props: {
  title: string
  note: string
  head: string[]
  rows: TableRow[]
  textColumns?: number
  wrap?: number
}) {
  const id = `table-${props.title.toLowerCase().replaceAll(' ', '-')}`
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="heading text-xl">
        {props.title}
      </h2>
      <p className="mb-2 text-sm text-muted">{props.note}</p>
      <DataTable
        label={props.title}
        head={props.head}
        rows={props.rows}
        textColumns={props.textColumns}
        wrap={props.wrap}
      />
    </section>
  )
}
