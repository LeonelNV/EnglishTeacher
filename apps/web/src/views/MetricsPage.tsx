import { useState } from 'react'

import { parseMetrics, useJson, type MetricsData } from './api'
import { formatDate, formatMs, formatUsd } from './format'
import { PageHeader } from './NavLinks'
import { LoadState, Stat } from './parts'

const RANGES = [5, 10, 20, 0] as const // 0 = every call
type Range = (typeof RANGES)[number]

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

const PURPOSE_LABEL: Record<string, string> = {
  tutor: 'Tutor (Aria)',
  analyzer: 'Error analysis',
  history_summary: 'Memory summary',
}

/** /metrics: latency percentiles and LLM usage over the last calls. */
export function MetricsPage() {
  const [range, setRange] = useState<Range>(10)
  const metrics = useJson(`/api/metrics?sessions=${String(range)}`, parseMetrics)
  return (
    <main className="mx-auto max-w-3xl px-4 py-6">
      <PageHeader current="metrics" subtitle="Latency and usage" />
      <div role="group" aria-label="Calls to include" className="mb-6 flex items-center gap-2">
        <span className="text-sm text-slate-500">Last</span>
        {RANGES.map((r) => (
          <button
            key={r}
            type="button"
            aria-pressed={r === range}
            onClick={() => {
              setRange(r)
            }}
            className={`rounded-full px-3 py-1 text-sm ${
              r === range
                ? 'bg-indigo-600 text-white'
                : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            {r === 0 ? 'All' : r}
          </button>
        ))}
        <span className="text-sm text-slate-500">calls</span>
      </div>
      {metrics.status === 'ready' ? (
        <MetricsView metrics={metrics.data} />
      ) : (
        <LoadState loaded={metrics} />
      )}
    </main>
  )
}

export function MetricsView({ metrics }: { metrics: MetricsData }) {
  if (metrics.sessions === 0) {
    return (
      <p className="rounded-2xl bg-slate-50 p-6 text-slate-600">
        No measured calls yet. Latency is recorded on every answer from Aria.
      </p>
    )
  }
  const { budget } = metrics
  return (
    <div className="flex flex-col gap-8">
      <dl className="grid grid-cols-3 gap-3">
        <Stat label="Calls" value={metrics.sessions} />
        <Stat label="Answers from Aria" value={metrics.turns} />
        <Stat
          label="LLM spend (all time)"
          value={`${formatUsd(budget.spent_usd)} of ${formatUsd(budget.limit_usd)}`}
        />
      </dl>

      <Table
        title="Latency per stage"
        note="p50: half of Aria's answers were at least this fast. p95: all but the slowest 5%."
        head={['Stage', 'p50', 'p95', 'Answers']}
        rows={metrics.latency.map((s) => ({
          key: s.name,
          strong: END_TO_END.has(s.name),
          cells: [STAGE_LABEL[s.name] ?? s.name, formatMs(s.p50), formatMs(s.p95), s.n],
        }))}
      />

      <Table
        title="Per call"
        note="Median wait from the end of your answer to Aria's first sound."
        head={['Call', 'Topic', 'Answers', 'Server p50', 'Browser p50', 'Cost']}
        textColumns={2}
        rows={metrics.per_session.map((s) => ({
          key: s.session_id,
          cells: [
            formatDate(s.started_at),
            s.topic ?? '—',
            s.turns,
            formatMs(s.end_to_first_audio_p50),
            formatMs(s.client_end_to_audio_p50),
            formatUsd(s.cost_usd),
          ],
        }))}
      />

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

interface Row {
  key: string
  strong?: boolean
  cells: (string | number)[]
}

/** A titled table: the first `textColumns` columns are text, the rest numbers
 * (right-aligned). */
function Table(props: {
  title: string
  note: string
  head: string[]
  rows: Row[]
  textColumns?: number
}) {
  const id = `table-${props.title.toLowerCase().replaceAll(' ', '-')}`
  const align = (i: number) => (i >= (props.textColumns ?? 1) ? 'text-right' : '')
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="text-lg font-semibold text-slate-900">
        {props.title}
      </h2>
      <p className="mb-2 text-sm text-slate-500">{props.note}</p>
      <div className="overflow-x-auto rounded-2xl bg-white shadow-sm ring-1 ring-slate-100">
        <table className="w-full text-sm">
          <thead className="text-left text-slate-500">
            <tr>
              {props.head.map((h, i) => (
                <th key={h} className={`px-4 py-2 font-medium ${align(i)}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 tabular-nums">
            {props.rows.map((row) => (
              <tr
                key={row.key}
                className={row.strong ? 'font-semibold text-slate-900' : 'text-slate-700'}
              >
                {row.cells.map((cell, i) => (
                  <td key={i} className={`px-4 py-2 ${align(i)}`}>
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
