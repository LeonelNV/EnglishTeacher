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
}

/** /metrics: latency percentiles and LLM usage over the last calls. */
export function MetricsPage() {
  const [range, setRange] = useState<Range>(10)
  const metrics = useJson(`/api/metrics?sessions=${String(range)}`, parseMetrics)
  return (
    <main className="mx-auto max-w-3xl px-4 py-5 sm:px-6">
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
      <p className="card appear p-6 text-muted">
        No measured calls yet. Latency is recorded on every answer from Aria.
      </p>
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

      <Table
        title="Latency per stage"
        wrapFirst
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
        head={['Call', 'Topic', 'From', 'Answers', 'Server p50', 'Browser p50', 'Network', 'Cost']}
        textColumns={3}
        rows={metrics.per_session.map((s) => ({
          key: s.session_id,
          cells: [
            formatDate(s.started_at),
            <span key="topic" className="flex items-center gap-2">
              {s.topic ?? '—'}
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
  cells: React.ReactNode[]
}

/** A titled table: the first `textColumns` columns are text, the rest numbers
 * (right-aligned). */
function Table(props: {
  title: string
  note: string
  head: string[]
  rows: Row[]
  textColumns?: number
  /** Let the first column wrap (long labels) while the rest stays on one line. */
  wrapFirst?: boolean
}) {
  const id = `table-${props.title.toLowerCase().replaceAll(' ', '-')}`
  const align = (i: number) =>
    `${i >= (props.textColumns ?? 1) ? 'text-right' : ''} ${i === 0 && props.wrapFirst ? 'wrap' : ''}`
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="heading text-xl">
        {props.title}
      </h2>
      <p className="mb-2 text-sm text-muted">{props.note}</p>
      <div className="card overflow-x-auto">
        <table className="data-table w-full text-sm">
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
    </section>
  )
}
