/** Readable names for the analyzer's skills (apps/api/app/services/skills.py). */

import type { Area } from '../ws/protocol'

const SKILL_LABEL: Record<string, string> = {
  articles: 'Articles',
  prepositions: 'Prepositions',
  verb_tense: 'Verb tenses',
  past_simple: 'Simple past',
  past_simple_irregular: 'Irregular past',
  present_perfect: 'Present perfect',
  present_continuous: 'Present continuous',
  future_forms: 'Future forms',
  third_person_s: 'Third person -s',
  subject_verb_agreement: 'Subject-verb agreement',
  missing_subject: 'Missing subject',
  plurals: 'Plurals',
  countable_uncountable: 'Countable and uncountable',
  pronouns: 'Pronouns',
  possessives: 'Possessives',
  word_order: 'Word order',
  questions: 'Questions',
  negation: 'Negation',
  modal_verbs: 'Modal verbs',
  gerund_infinitive: 'Gerund or infinitive',
  comparatives: 'Comparatives',
  conditionals: 'Conditionals',
  relative_clauses: 'Relative clauses',
  word_choice: 'Word choice',
  false_friends: 'False friends',
  collocations: 'Collocations',
  phrasal_verbs: 'Phrasal verbs',
  idioms: 'Idioms',
  word_form: 'Word form',
  unnatural_phrasing: 'Natural phrasing',
  incomplete_sentence: 'Complete sentences',
  other_grammar: 'Other grammar',
  other_vocabulary: 'Other vocabulary',
  other_fluency: 'Other fluency',
}

export const AREA_LABEL: Record<Area, string> = {
  grammar: 'Grammar',
  vocabulary: 'Vocabulary',
  fluency: 'Fluency',
}

/** A skill's name; unknown ids are made readable ("some_skill" → "Some skill"). */
export function skillLabel(skill: string): string {
  const known = SKILL_LABEL[skill]
  if (known) return known
  const words = skill.replaceAll('_', ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}
