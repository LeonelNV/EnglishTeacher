import { AREA_LABEL, skillLabel } from '../analysis/skills'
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
    <main className="mx-auto max-w-3xl px-4 py-6">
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
      <p className="rounded-2xl bg-slate-50 p-6 text-slate-600">
        No analyzed answers yet. Have a call with Aria and your profile will show up here.
      </p>
    )
  }
  const weak = new Set(profile.weak)
  const strong = new Set(profile.strong)
  return (
    <div className="flex flex-col gap-8">
      <dl className="grid grid-cols-3 gap-3">
        <Stat label="Answers analyzed" value={profile.answers_analyzed} />
        <Stat label="Skills seen" value={profile.skills.length} />
        <Stat label="Calls" value={profile.fluency.length} />
      </dl>

      <FocusCard profile={profile} />

      <p className="text-sm text-slate-500">
        Each skill starts at 50. Using it well moves the score up; a mistake moves it down, more for
        a serious one. The line shows the score after each answer; the dashed line is 50.
      </p>

      {AREAS.map((area) => {
        const skills = profile.skills.filter((s) => s.area === area)
        if (skills.length === 0) return null
        return (
          <section key={area} aria-labelledby={`area-${area}`}>
            <h2 id={`area-${area}`} className="mb-2 text-lg font-semibold text-slate-900">
              {AREA_LABEL[area]}
            </h2>
            <ul className="divide-y divide-slate-100 rounded-2xl bg-white shadow-sm ring-1 ring-slate-100">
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
    <section className="rounded-2xl bg-indigo-50 p-4" aria-label="What Aria is working on">
      <h2 className="font-semibold text-slate-900">What Aria is working on</h2>
      {profile.weak.length === 0 && profile.strong.length === 0 ? (
        <p className="mt-1 text-sm text-slate-600">
          Nothing yet: Aria waits until a skill has come up {String(profile.min_observations)} times
          before steering the conversation toward it.
        </p>
      ) : (
        <ul className="mt-1 space-y-1 text-sm text-slate-700">
          {profile.weak.length > 0 && (
            <li>
              <span className="font-medium">Practicing:</span> {names(profile.weak)}
            </li>
          )}
          {profile.strong.length > 0 && (
            <li>
              <span className="font-medium">Already strong:</span> {names(profile.strong)}
            </li>
          )}
        </ul>
      )}
    </section>
  )
}

const TAG_STYLE = {
  Practice: 'bg-amber-100 text-amber-900',
  Strong: 'bg-emerald-100 text-emerald-900',
}

function SkillRow({ skill, tag }: { skill: SkillView; tag: 'Practice' | 'Strong' | null }) {
  const label = skillLabel(skill.skill)
  return (
    <li className="px-4 py-3">
      <div className="flex items-center gap-4">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2 font-medium text-slate-900">
            {label}
            {tag && (
              <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${TAG_STYLE[tag]}`}>
                {tag}
              </span>
            )}
          </p>
          <div className="mt-1.5 flex items-center gap-3">
            <Meter value={skill.score} label={`${label} score`} />
            <span className="w-8 text-right text-sm font-medium text-slate-900 tabular-nums">
              {formatScore(skill.score)}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            {skill.n_observations === 1 ? '1 answer' : `${String(skill.n_observations)} answers`}
          </p>
        </div>
        <Sparkline values={skill.trend} label={`${label} trend`} />
      </div>
      {skill.recent_errors.length > 0 && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer text-slate-500 hover:text-slate-900">
            Recent mistakes
          </summary>
          <ul className="mt-2 space-y-2">
            {skill.recent_errors.map((e) => (
              <li key={e.original}>
                <del className="text-rose-700 decoration-rose-400">{e.original}</del>
                <span aria-hidden className="mx-1.5 text-slate-400">
                  →
                </span>
                <ins className="font-medium text-emerald-800 no-underline">{e.correction}</ins>
                <p lang="es" className="text-slate-600">
                  {e.explanation_es}
                </p>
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
      <h2 id="fluency" className="mb-2 text-lg font-semibold text-slate-900">
        Fluency per call
      </h2>
      <div className="overflow-x-auto rounded-2xl bg-white shadow-sm ring-1 ring-slate-100">
        <table className="w-full text-sm">
          <thead className="text-left text-slate-500">
            <tr>
              <th className="px-4 py-2 font-medium">Call</th>
              <th className="px-4 py-2 text-right font-medium">Answers</th>
              <th className="px-4 py-2 text-right font-medium">Words</th>
              <th className="px-4 py-2 text-right font-medium">Words per minute</th>
              <th className="px-4 py-2 text-right font-medium">Fillers per 100 words</th>
              <th className="px-4 py-2 text-right font-medium">Long pauses</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 tabular-nums">
            {[...profile.fluency].reverse().map((call) => (
              <tr key={call.session_id}>
                <td className="px-4 py-2 text-slate-900">{formatDate(call.started_at)}</td>
                <td className="px-4 py-2 text-right">{call.answers}</td>
                <td className="px-4 py-2 text-right">{call.words}</td>
                <td className="px-4 py-2 text-right">{formatNumber(call.wpm)}</td>
                <td className="px-4 py-2 text-right">
                  {formatNumber(call.fillers_per_100_words, 1)}
                </td>
                <td className="px-4 py-2 text-right">{call.long_pauses}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
