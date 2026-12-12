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
      <p className="appear text-right text-xs font-medium text-fixed" data-testid="feedback-ok">
        ✓ No corrections{used && <span className="text-muted"> · Well used: {used}</span>}
      </p>
    )
  }
  return (
    <div className="appear flex justify-end">
      <ul
        aria-label="Corrections"
        className="max-w-[85%] space-y-2 rounded-2xl border border-note-line bg-note px-4 py-3 text-sm sm:max-w-[80%]"
      >
        {feedback.errors.map((e, i) => (
          <li key={`${String(i)}-${e.original}`}>
            <p>
              <del className="text-wrong decoration-wrong/50">{e.original}</del>
              <span aria-hidden className="mx-1.5 text-muted">
                →
              </span>
              <ins className="font-semibold text-fixed no-underline">{e.correction}</ins>
            </p>
            <p lang="es">{e.explanation_es}</p>
            <p className="text-xs text-muted">{skillLabel(e.skill)}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}
