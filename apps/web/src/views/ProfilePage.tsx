import { AREA_LABEL, skillLabel } from '../analysis/skills'
import { ChevronIcon, Sparkle } from '../design/icons'
import { parseProfile, useJson, type ProfileData, type SkillView } from './api'
import { Meter, Sparkline } from './charts'
import { formatDate, formatNumber, formatScore, reviewText } from './format'
import { PageHeader, TAB_BAR_ROOM } from './NavLinks'
import { CallMode, DataTable, LoadState, Stat } from './parts'

type Group = 'practice' | 'progress' | 'strong'

const GROUPS: { key: Group; title: string; note: string }[] = [
  {
    key: 'practice',
    title: 'Practicing',
    note: 'Aria steers the conversation toward these.',
  },
  { key: 'progress', title: 'In progress', note: 'Seen in your answers, lowest score first.' },
  { key: 'strong', title: 'Strong', note: 'You use these well.' },
]

function groupOf(skill: string, weak: Set<string>, strong: Set<string>): Group {
  return weak.has(skill) ? 'practice' : strong.has(skill) ? 'strong' : 'progress'
}

/** /profile: skill scores with their trend, and fluency per call. */
export function ProfilePage() {
  const profile = useJson('/api/profile', parseProfile)
  return (
    <main className={`mx-auto max-w-3xl px-4 pt-5 sm:px-6 ${TAB_BAR_ROOM}`}>
      <PageHeader current="profile" subtitle="Your learning profile" />
      {profile.status === 'ready' ? (
        <ProfileView profile={profile.data} />
      ) : (
        <LoadState loaded={profile} />
      )}
    </main>
  )
}

export function ProfileView({ profile }: { profile: ProfileData }) {
  if (profile.skills.length === 0) {
    return (
      <p className="card appear p-6 text-muted">
        No analyzed answers yet. Have a call with Aria and your profile will show up here.
      </p>
    )
  }
  const weak = new Set(profile.weak)
  const strong = new Set(profile.strong)
  return (
    <div className="appear flex flex-col gap-8">
      <dl className="grid grid-cols-3 gap-3">
        <Stat label="Answers analyzed" value={profile.answers_analyzed} />
        <Stat label="Skills seen" value={profile.skills.length} />
        <Stat label="Calls" value={profile.fluency.length} />
      </dl>

      <FocusCard profile={profile} />

      <p className="text-sm text-muted">
        Each skill starts at 50. Using it well moves the score up; a mistake moves it down, more for
        a serious one. The line shows the score after each answer; the dashed line is 50.
        {profile.skills.some((s) => s.review) &&
          ' Skills from your lessons come back for review: each lesson you pass moves the skill up a box, and higher boxes wait longer.'}
      </p>

      {GROUPS.map((group) => {
        const skills = profile.skills
          .filter((s) => groupOf(s.skill, weak, strong) === group.key)
          .sort((x, y) => x.score - y.score)
        if (skills.length === 0) return null
        const list = (
          <ul className="card divide-y divide-line/70 overflow-hidden">
            {skills.map((skill) => (
              <SkillRow key={skill.skill} skill={skill} boxes={profile.review_boxes} />
            ))}
          </ul>
        )
        const title = `${group.title} (${String(skills.length)})`
        if (group.key === 'practice') {
          return (
            <section key={group.key} aria-labelledby={`group-${group.key}`}>
              <h2 id={`group-${group.key}`} className="heading mb-1 text-xl">
                {title}
              </h2>
              <p className="mb-2 text-sm text-muted">{group.note}</p>
              {list}
            </section>
          )
        }
        return (
          <details
            key={group.key}
            // With nothing to practice yet, the rest is what there is to see.
            open={group.key === 'progress' && profile.weak.length === 0}
            className="group/skills"
          >
            <summary className="link flex min-h-11 cursor-pointer list-none items-center gap-2 [&::-webkit-details-marker]:hidden">
              <ChevronIcon className="h-5 w-5 -rotate-90 text-muted transition-transform group-open/skills:rotate-0" />
              <h2 className="heading text-xl">{title}</h2>
            </summary>
            <p className="mb-2 text-sm text-muted">{group.note}</p>
            {list}
          </details>
        )
      })}

      {profile.fluency.length > 0 && <FluencyTable profile={profile} />}
    </div>
  )
}

function FocusCard({ profile }: { profile: ProfileData }) {
  const names = (skills: string[]) => skills.map(skillLabel).join(', ')
  return (
    <section
      className="rounded-card border border-line bg-surface-soft p-4 sm:p-5"
      aria-label="What Aria is working on"
    >
      <h2 className="heading flex items-center gap-2 text-lg">
        <Sparkle className="h-4 w-4" /> What Aria is working on
      </h2>
      {profile.weak.length === 0 && profile.strong.length === 0 ? (
        <p className="mt-1 text-sm text-muted">
          Nothing yet: Aria waits until a skill has come up {String(profile.min_observations)} times
          before steering the conversation toward it.
        </p>
      ) : (
        <ul className="mt-1 space-y-1 text-sm">
          {profile.weak.length > 0 && (
            <li>
              <span className="font-semibold">Practicing:</span> {names(profile.weak)}
            </li>
          )}
          {profile.strong.length > 0 && (
            <li>
              <span className="font-semibold">Already strong:</span> {names(profile.strong)}
            </li>
          )}
        </ul>
      )}
    </section>
  )
}

function SkillRow({ skill, boxes }: { skill: SkillView; boxes?: number }) {
  const label = skillLabel(skill.skill)
  return (
    <li className="px-4 py-3.5">
      <div className="flex items-center gap-4">
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{label}</p>
          <div className="mt-2 flex items-center gap-3">
            <Meter value={skill.score} label={`${label} score`} />
            <span className="heading w-8 text-right tabular-nums">{formatScore(skill.score)}</span>
          </div>
          <p className="mt-1 text-xs text-muted">
            {AREA_LABEL[skill.area]} ·{' '}
            {skill.n_observations === 1 ? '1 answer' : `${String(skill.n_observations)} answers`}
          </p>
          {skill.review && (
            <p className="mt-0.5 text-xs text-muted">
              <span className="font-semibold text-ink">{reviewText(skill.review.next_due)}</span> ·
              box {skill.review.box}
              {boxes !== undefined && ` of ${String(boxes)}`}
            </p>
          )}
        </div>
        <Sparkline values={skill.trend} label={`${label} trend`} />
      </div>
      {skill.recent_errors.length > 0 && (
        <details className="group/errors mt-1 text-sm">
          <summary className="link flex min-h-11 cursor-pointer list-none items-center gap-1 text-muted hover:text-ink [&::-webkit-details-marker]:hidden">
            <ChevronIcon className="h-4 w-4 -rotate-90 transition-transform group-open/errors:rotate-0" />
            Recent mistakes
          </summary>
          <ul className="space-y-2 rounded-2xl border border-note-line bg-note p-3">
            {skill.recent_errors.map((e) => (
              <li key={e.original}>
                <del className="text-wrong decoration-wrong/50">{e.original}</del>
                <span aria-hidden className="mx-1.5 text-muted">
                  →
                </span>
                <ins className="font-semibold text-fixed no-underline">{e.correction}</ins>
                <p lang="es">{e.explanation_es}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </li>
  )
}

function FluencyTable({ profile }: { profile: ProfileData }) {
  return (
    <section aria-labelledby="fluency">
      <h2 id="fluency" className="heading mb-2 text-xl">
        Fluency per call
      </h2>
      <DataTable
        label="Fluency per call"
        textColumns={2}
        wrap={1}
        head={[
          'Call',
          'Mode',
          'Answers',
          'Words',
          'Words per minute',
          'Fillers per 100 words',
          'Long pauses',
        ]}
        rows={[...profile.fluency].reverse().map((call) => ({
          key: call.session_id,
          cells: [
            formatDate(call.started_at),
            <CallMode key="mode" call={call} />,
            call.answers,
            call.words,
            formatNumber(call.wpm),
            formatNumber(call.fillers_per_100_words, 1),
            call.long_pauses,
          ],
        }))}
      />
    </section>
  )
}
