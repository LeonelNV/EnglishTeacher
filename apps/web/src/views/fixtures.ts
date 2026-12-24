import type { MetricsData, ProfileData } from './api'

export const PROFILE: ProfileData = {
  skills: [
    {
      skill: 'word_order',
      area: 'grammar',
      score: 0.422,
      n_observations: 4,
      trend: [0.475, 0.451, 0.44, 0.422],
      recent_errors: [
        {
          original: 'a meeting very long',
          correction: 'a very long meeting',
          explanation_es: 'En inglés, los adjetivos van antes del sustantivo.',
        },
      ],
      review: { box: 2, next_due: '2026-12-01T12:00:00+00:00' },
    },
    {
      skill: 'past_simple',
      area: 'grammar',
      score: 0.614,
      n_observations: 3,
      trend: [0.575, 0.639, 0.614],
      recent_errors: [],
    },
    {
      skill: 'word_choice',
      area: 'vocabulary',
      score: 0.575,
      n_observations: 1,
      trend: [0.575],
      recent_errors: [],
    },
  ],
  weak: ['word_order'],
  strong: ['past_simple'],
  min_observations: 3,
  fluency: [
    {
      session_id: 's1',
      started_at: '2026-12-10T04:11:33+00:00',
      answers: 8,
      words: 160,
      wpm: 120,
      fillers_per_100_words: 5,
      long_pauses: 3,
    },
  ],
  answers_analyzed: 8,
  review_boxes: 5,
}

export const METRICS: MetricsData = {
  sessions: 1,
  turns: 10,
  latency: [
    { name: 'stt_ms', n: 9, p50: 745.4, p95: 1972.7 },
    { name: 'end_to_first_audio_ms', n: 10, p50: 1679.2, p95: 3193.9 },
    { name: 'client_end_to_audio_ms', n: 0, p50: null, p95: null },
  ],
  per_session: [
    {
      session_id: 's1',
      started_at: '2026-12-10T04:11:33+00:00',
      topic: 'books',
      mode: 'free',
      scene: null,
      test: false,
      turns: 10,
      end_to_first_audio_p50: 1748.8,
      client_end_to_audio_p50: null,
      cost_usd: 0.009558,
      origin: 'tailnet',
      rtt_ms: 84.2,
    },
  ],
  by_origin: [
    {
      origin: 'tailnet',
      sessions: 1,
      turns: 10,
      client_p50: 1950.5,
      client_p95: 2400,
      server_p50: 1748.8,
      rtt_p50: 84.2,
    },
  ],
  lessons: {
    min_words: 300,
    skills: [
      {
        skill: 'word_order',
        lessons: [
          { session_id: 'l1', date: '2026-12-11T04:00:00+00:00', right: 2, drills: 4 },
          { session_id: 'l2', date: '2026-12-14T04:00:00+00:00', right: 3, drills: 4 },
        ],
        before: { words: 400, errors: 5, per_100_words: 1.25 },
        after: { words: 90, errors: 0, per_100_words: null },
      },
    ],
  },
  llm: [
    {
      purpose: 'tutor',
      calls: 11,
      errors: 1,
      p50_total_ms: 798.7,
      p50_first_token_ms: 620.9,
      cost_usd: 0.0038,
    },
  ],
  budget: { spent_usd: 0.88, limit_usd: 5 },
  voices: [
    {
      provider: 'google',
      voice: 'en-US-Chirp3-HD-Leda',
      sentences: 40,
      p50_ms: 652.3,
      p95_ms: 1480,
      errors: 2,
      as_backup: 0,
    },
    {
      provider: 'kokoro',
      voice: 'af_heart',
      sentences: 3,
      p50_ms: 131.4,
      p95_ms: 150,
      errors: 0,
      as_backup: 3,
    },
  ],
  voice_chars: { month: 12345, limit: 900000 },
}
