/** Sample analysis messages for tests. */

import type { AnalysisResult, SessionSummary } from '../ws/protocol'

export const ANALYSIS: AnalysisResult = {
  type: 'analysis.result',
  turn_ids: [1, 2],
  ok: true,
  transcript: 'It depends of what I am doing.',
  errors: [
    {
      area: 'grammar',
      skill: 'prepositions',
      original: 'depends of',
      correction: 'depends on',
      explanation_es: 'En inglés se dice "depend on".',
      severity: 1,
    },
  ],
  well_used: ['present_continuous'],
  fluency: { words: 7, wpm: 120, long_pauses: 1, avg_pause_ms: 900, fillers: 0, fragments: 2 },
}

export const SUMMARY: SessionSummary = {
  type: 'session.summary',
  strengths: [{ skill: 'present_continuous', area: 'grammar', count: 3 }],
  focus_areas: [
    {
      skill: 'prepositions',
      area: 'grammar',
      count: 2,
      example: {
        original: 'depends of',
        correction: 'depends on',
        explanation_es: 'En inglés se dice "depend on".',
      },
    },
  ],
  errors_by_area: { grammar: 2, vocabulary: 1, fluency: 0 },
  stats: {
    answers: 5,
    words: 80,
    avg_words_per_answer: 16,
    wpm: 112.4,
    long_pauses: 3,
    avg_pause_ms: 850,
    fillers: 4,
  },
}
