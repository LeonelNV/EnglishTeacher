import { AREA_LABEL, skillLabel } from '../analysis/skills'
import { Sparkle } from '../design/icons'
import type { Area } from '../ws/protocol'
import { parseProfile, useJson, type ProfileData, type SkillView } from './api'
import { Meter, Sparkline } from './charts'
import { formatDate, formatNumber, formatScore } from './format'
import { PageHeader } from './NavLinks'
import { LoadState, Stat } from './parts'

const AREAS: Area[] = ['grammar', 'vocabulary', 'fluency']

/** /profile: skill scores with their trend, and fluency per call. */
export function ProfilePage() {
  const profile = useJson('/api/profile', parseProfile)
  return (
    <main className="mx-auto max-w-3xl px-4 py-5 sm:px-6">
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
      </p>

      {AREAS.map((area) => {
        const skills = profile.skills.filter((s) => s.area === area)
        if (skills.length === 0) return null
        return (
          <section key={area} aria-labelledby={`area-${area}`}>
            <h2 id={`area-${area}`} className="heading mb-2 text-xl">
              {AREA_LABEL[area]}
            </h2>
            <ul className="card divide-y divide-line/70 overflow-hidden">
              {skills.map((skill) => (
                <SkillRow
                  key={skill.skill}
                  skill={skill}
                  tag={
                    weak.has(skill.skill) ? 'Practice' : strong.has(skill.skill) ? 'Strong' : null
                  }
                />
              ))}
            </ul>
          </section>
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

const TAG_STYLE = {
  Practice: 'bg-thinking/40 text-ink',
  Strong: 'bg-good-soft text-fixed',
}

function SkillRow({ skill, tag }: { skill: SkillView; tag: 'Practice' | 'Strong' | null }) {
  const label = skillLabel(skill.skill)
  return (
    <li className="px-4 py-3.5">
      <div className="flex items-center gap-4">
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 font-semibold">
            {label}
            {tag && (
              <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${TAG_STYLE[tag]}`}>
                {tag}
              </span>
            )}
          </p>
          <div className="mt-2 flex items-center gap-3">
            <Meter value={skill.score} label={`${label} score`} />
            <span className="heading w-8 text-right tabular-nums">{formatScore(skill.score)}</span>
          </div>
          <p className="mt-1 text-xs text-muted">
            {skill.n_observations === 1 ? '1 answer' : `${String(skill.n_observations)} answers`}
          </p>
        </div>
        <Sparkline values={skill.trend} label={`${label} trend`} />
      </div>
      {skill.recent_errors.length > 0 && (
        <details className="mt-2 text-sm">
          <summary className="link cursor-pointer text-muted hover:text-ink">
            Recent mistakes
          </summary>
          <ul className="mt-2 space-y-2 rounded-2xl border border-note-line bg-note p-3">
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
      <div className="card overflow-x-auto">
        <table className="data-table w-full text-sm">
          <thead className="text-left text-muted">
            <tr>
              <th className="px-4 py-2.5 font-semibold">Call</th>
              <th className="px-4 py-2.5 text-right font-semibold">Answers</th>
              <th className="px-4 py-2.5 text-right font-semibold">Words</th>
              <th className="px-4 py-2.5 text-right font-semibold">Words per minute</th>
              <th className="px-4 py-2.5 text-right font-semibold">Fillers per 100 words</th>
              <th className="px-4 py-2.5 text-right font-semibold">Long pauses</th>
            </tr>
          </thead>
          <tbody className="tabular-nums [&>tr]:border-t [&>tr]:border-line/70">
            {[...profile.fluency].reverse().map((call) => (
              <tr key={call.session_id}>
                <td className="px-4 py-2.5">{formatDate(call.started_at)}</td>
                <td className="px-4 py-2.5 text-right">{call.answers}</td>
                <td className="px-4 py-2.5 text-right">{call.words}</td>
                <td className="px-4 py-2.5 text-right">{formatNumber(call.wpm)}</td>
                <td className="px-4 py-2.5 text-right">
                  {formatNumber(call.fillers_per_100_words, 1)}
                </td>
                <td className="px-4 py-2.5 text-right">{call.long_pauses}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
