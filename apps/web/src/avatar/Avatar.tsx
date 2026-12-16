/**
 * Aria's avatar: one PNG per pose, stacked, with a short crossfade between poses
 * (PLAN_V1.md, section 11). While she talks it bounces with the loudness of her
 * voice; while listening it blinks now and then (if blink.png exists). A missing image
 * shows a placeholder, so the call works before (or without) the art.
 */

import { useEffect, useRef, useState } from 'react'

import {
  AVATAR_POSES,
  BLINK_IMAGE,
  BLINK_POSES,
  avatarImageUrl,
  isTalkPose,
  type AvatarPose,
} from './poses'

export type AssetStatus = 'loading' | 'loaded' | 'missing'

interface AvatarProps {
  pose: AvatarPose
  /** Loudness of Aria's voice (0-1), read on every animation frame while she talks. */
  level?: () => number
  blink?: boolean
  /**
   * Inside the call's circle (.stage): bigger and lower, her body cut by the circle's
   * edge instead of ending above it. Above the middle nothing is cut, so the marks
   * around her head ("?", "!") still show.
   */
  framed?: boolean
  className?: string
  /** For the debug page: which images loaded and which fell back to a placeholder. */
  onAssetStatus?: (status: Record<string, AssetStatus>) => void
}

const IMAGES = [...AVATAR_POSES, BLINK_IMAGE]
const BLINK_MS = 150
const BLINK_EVERY_MS: [number, number] = [3000, 6000]
const BOUNCE_PX = 8

export function Avatar({
  pose,
  level,
  blink = true,
  framed = false,
  className = '',
  onAssetStatus,
}: AvatarProps) {
  const [status, setStatus] = useState<Record<string, AssetStatus>>(() =>
    Object.fromEntries(IMAGES.map((name) => [name, 'loading'])),
  )
  const blinking = useBlink(blink && BLINK_POSES.has(pose) && status[BLINK_IMAGE] === 'loaded')
  const bounceRef = useRef<HTMLDivElement | null>(null)
  const talking = isTalkPose(pose)

  useEffect(() => {
    onAssetStatus?.(status)
  }, [status, onAssetStatus])

  useEffect(() => {
    const el = bounceRef.current
    if (!el || !talking || !level || prefersReducedMotion()) return
    let smoothed = 0
    let frame = requestAnimationFrame(function step() {
      smoothed = smoothed * 0.6 + level() * 0.4
      el.style.transform = `translateY(${(-smoothed * BOUNCE_PX).toFixed(2)}px)`
      frame = requestAnimationFrame(step)
    })
    return () => {
      cancelAnimationFrame(frame)
      el.style.transform = ''
    }
  }, [talking, level])

  function mark(name: string, value: AssetStatus) {
    setStatus((current) => (current[name] === value ? current : { ...current, [name]: value }))
  }

  return (
    <div
      className={`relative aspect-square ${framed ? 'avatar-framed' : ''} ${className}`}
      role="img"
      aria-label={`Aria (${pose.replace('_', ' ')})`}
      data-testid="avatar"
      data-pose={pose}
    >
      <div className={`absolute inset-0 ${framed ? 'avatar-framed-art' : ''}`}>
        <div ref={bounceRef} className="absolute inset-0">
          {/* The nod animation restarts every time the class comes back. */}
          <div className={`absolute inset-0 ${pose === 'listen_nod' ? 'avatar-nod' : ''}`}>
            {IMAGES.map((name) => {
              const visible = name === BLINK_IMAGE ? blinking : name === pose
              const fade = name === BLINK_IMAGE ? '' : 'transition-opacity duration-150'
              const opacity = visible ? 'opacity-100' : 'opacity-0'
              if (status[name] === 'missing') {
                return name === BLINK_IMAGE ? null : (
                  <Placeholder key={name} name={name} className={`${fade} ${opacity}`} />
                )
              }
              return (
                <img
                  key={name}
                  src={avatarImageUrl(name)}
                  alt=""
                  draggable={false}
                  decoding="async"
                  onLoad={() => {
                    mark(name, 'loaded')
                  }}
                  onError={() => {
                    mark(name, 'missing')
                  }}
                  className={`absolute inset-0 h-full w-full select-none object-contain ${fade} ${opacity}`}
                />
              )
            })}
          </div>
        </div>
      </div>
    </div>
  )
}

/** True for a moment every few seconds while `enabled`. */
function useBlink(enabled: boolean): boolean {
  const [blinking, setBlinking] = useState(false)
  useEffect(() => {
    if (!enabled) return
    let timer: ReturnType<typeof setTimeout>
    const schedule = () => {
      const [min, max] = BLINK_EVERY_MS
      timer = setTimeout(
        () => {
          setBlinking(true)
          timer = setTimeout(() => {
            setBlinking(false)
            schedule()
          }, BLINK_MS)
        },
        min + Math.random() * (max - min),
      )
    }
    schedule()
    return () => {
      clearTimeout(timer)
      setBlinking(false)
    }
  }, [enabled])
  return enabled && blinking
}

function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function Placeholder({ name, className }: { name: string; className: string }) {
  return (
    <div className={`absolute inset-0 flex items-center justify-center ${className}`}>
      <div className="flex aspect-square w-4/5 items-center justify-center rounded-full border-4 border-dashed border-slate-300 bg-slate-100 p-4 text-center font-mono text-sm text-slate-500">
        {name}
      </div>
    </div>
  )
}
