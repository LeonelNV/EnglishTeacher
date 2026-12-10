import type { AnswerFeedback } from '../call/callReducer'
import { skillLabel } from './skills'

/**
 * Corrections for one answer, under the learner's message: what they said (struck
 * through) → what a fluent speaker would say, and why in Spanish. Nothing if the
 * analysis failed; a small check when there was nothing to correct.
 */
export function AnswerFeedbackCard({ feedback }: { feedback: AnswerFeedback }) {
  if (!feedback.ok) return null
  if (feedback.errors.length === 0) {
    const used = feedback.wellUsed.map(skillLabel).join(', ')
    return (
      <p className="text-right text-xs text-emerald-700" data-testid="feedback-ok">
        ✓ No corrections{used && <span className="text-slate-500"> · Well used: {used}</span>}
      </p>
    )
  }
  return (
    <div className="flex justify-end">
      <ul
        aria-label="Corrections"
        className="max-w-[80%] space-y-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm"
      >
        {feedback.errors.map((e, i) => (
          <li key={`${String(i)}-${e.original}`}>
            <p>
              <del className="text-rose-700 decoration-rose-400">{e.original}</del>
              <span aria-hidden className="mx-1.5 text-slate-400">
                →
              </span>
              <ins className="font-medium text-emerald-800 no-underline">{e.correction}</ins>
            </p>
            <p lang="es" className="text-slate-700">
              {e.explanation_es}
            </p>
            <p className="text-xs text-slate-400">{skillLabel(e.skill)}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}
