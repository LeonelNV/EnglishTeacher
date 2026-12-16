/**
 * /avatar-debug: force each pose by hand, simulate Aria's voice for the bounce, and
 * check which images loaded (PLAN_V1.md, phase 3).
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import { Avatar, type AssetStatus } from './Avatar'
import { AVATAR_POSES, BLINK_IMAGE, TALK_POSES, avatarImageUrl, type AvatarPose } from './poses'

const CALM_POSES: AvatarPose[] = ['idle', 'listen_idle', 'listen_nod', 'thinking']
const NOD_MS = 600

/** A short scripted exchange: [pose, how long it lasts in ms]. */
const DEMO: [AvatarPose, number][] = [
  ['idle', 800],
  ['listen_idle', 1200],
  ['listen_nod', NOD_MS],
  ['listen_idle', 1000],
  ['thinking', 1200],
  ['talk_happy', 1800],
  ['talk_curious', 1800],
  ['listen_idle', 1000],
]

export function AvatarDebugPage() {
  const [pose, setPose] = useState<AvatarPose>('listen_idle')
  const [volume, setVolume] = useState(0.6)
  const [voiceLike, setVoiceLike] = useState(true)
  const [blink, setBlink] = useState(true)
  const [assets, setAssets] = useState<Record<string, AssetStatus>>({})
  const timers = useRef<ReturnType<typeof setTimeout>[]>([])
  const volumeRef = useRef(volume)
  const voiceLikeRef = useRef(voiceLike)

  useEffect(() => {
    volumeRef.current = volume
    voiceLikeRef.current = voiceLike
  }, [volume, voiceLike])

  useEffect(
    () => () => {
      clearTimers(timers.current)
    },
    [],
  )

  // Speech-like loudness: syllables (~5 per second) with some variation.
  const level = useCallback(() => {
    const v = volumeRef.current
    if (!voiceLikeRef.current) return v
    const t = performance.now() / 1000
    const syllables = Math.abs(Math.sin(t * Math.PI * 5)) * (0.6 + 0.4 * Math.sin(t * 1.3))
    return v * syllables
  }, [])

  function show(next: AvatarPose) {
    clearTimers(timers.current)
    setPose(next)
    if (next === 'listen_nod') {
      timers.current.push(
        setTimeout(() => {
          setPose('listen_idle')
        }, NOD_MS),
      )
    }
  }

  function playDemo() {
    clearTimers(timers.current)
    let at = 0
    for (const [step, ms] of DEMO) {
      timers.current.push(
        setTimeout(() => {
          setPose(step)
        }, at),
      )
      at += ms
    }
  }

  const missing = Object.entries(assets).filter(([, s]) => s === 'missing').length

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <header className="mb-6 flex items-baseline justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Avatar debug</h1>
          <p className="text-sm text-slate-500">
            Force each pose; images come from <code>public/avatar/</code>.
          </p>
        </div>
        <a href="/" className="text-sm text-slate-500 underline-offset-2 hover:underline">
          Back to the call
        </a>
      </header>

      <div className="grid gap-8 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <section className="flex flex-col items-center gap-3">
          <Avatar
            pose={pose}
            level={level}
            blink={blink}
            onAssetStatus={setAssets}
            className="w-full max-w-sm rounded-3xl bg-slate-50"
          />
          <p className="text-sm text-slate-500">In the call:</p>
          <div className="stage" data-state="listening">
            <Avatar pose={pose} level={level} blink={blink} framed className="w-48" />
          </div>
          <p className="font-mono text-sm text-slate-600" data-testid="debug-pose">
            {pose}
          </p>
        </section>

        <section className="space-y-6">
          <PoseGroup title="Listening" poses={CALM_POSES} current={pose} onPick={show} />
          <PoseGroup title="Talking" poses={TALK_POSES} current={pose} onPick={show} />

          <div className="space-y-2">
            <h2 className="text-sm font-semibold text-slate-700">While talking</h2>
            <label className="flex items-center gap-3 text-sm text-slate-600">
              Loudness
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={volume}
                onChange={(e) => {
                  setVolume(Number(e.target.value))
                }}
              />
              <span className="w-10 font-mono">{volume.toFixed(2)}</span>
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <input
                type="checkbox"
                checked={voiceLike}
                onChange={(e) => {
                  setVoiceLike(e.target.checked)
                }}
              />
              Vary it like speech
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <input
                type="checkbox"
                checked={blink}
                onChange={(e) => {
                  setBlink(e.target.checked)
                }}
              />
              Blink while listening (idle, listen_idle)
            </label>
          </div>

          <button
            type="button"
            onClick={playDemo}
            className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white"
          >
            Play a short exchange
          </button>

          <div>
            <h2 className="mb-2 text-sm font-semibold text-slate-700">
              Images{' '}
              <span className="font-normal text-slate-500">
                ({missing ? `${String(missing)} missing: placeholder shown` : 'all found'})
              </span>
            </h2>
            <ul className="grid grid-cols-3 gap-2 sm:grid-cols-5">
              {[...AVATAR_POSES, BLINK_IMAGE].map((name) => (
                <li
                  key={name}
                  className="flex flex-col items-center rounded-lg border border-slate-200 p-1"
                >
                  {assets[name] === 'missing' ? (
                    <div className="flex aspect-square w-full items-center justify-center text-xs text-rose-600">
                      missing
                    </div>
                  ) : (
                    <img src={avatarImageUrl(name)} alt="" className="aspect-square w-full" />
                  )}
                  <span className="truncate font-mono text-[10px] text-slate-600">{name}.png</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </div>
    </main>
  )
}

function PoseGroup(props: {
  title: string
  poses: readonly AvatarPose[]
  current: AvatarPose
  onPick: (pose: AvatarPose) => void
}) {
  return (
    <div>
      <h2 className="mb-2 text-sm font-semibold text-slate-700">{props.title}</h2>
      <div className="flex flex-wrap gap-2">
        {props.poses.map((pose) => (
          <button
            key={pose}
            type="button"
            data-pose={pose}
            aria-pressed={props.current === pose}
            onClick={() => {
              props.onPick(pose)
            }}
            className={`rounded-full border px-3 py-1 font-mono text-xs ${
              props.current === pose
                ? 'border-slate-900 bg-slate-900 text-white'
                : 'border-slate-300 text-slate-700 hover:bg-slate-50'
            }`}
          >
            {pose}
          </button>
        ))}
      </div>
    </div>
  )
}

function clearTimers(list: ReturnType<typeof setTimeout>[]) {
  for (const t of list) clearTimeout(t)
  list.length = 0
}
