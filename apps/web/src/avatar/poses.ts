/**
 * Avatar poses and their images (PLAN_V1.md, section 11). Each pose is one PNG in
 * public/avatar/, all on the same 512×512 transparent canvas so they line up.
 */

import { EMOTIONS, type Emotion } from './emotions'

export type TalkPose = `talk_${Emotion}`
export type AvatarPose = 'idle' | 'listen_idle' | 'listen_nod' | 'thinking' | TalkPose

export const TALK_POSES: readonly TalkPose[] = EMOTIONS.map((e): TalkPose => `talk_${e}`)
export const AVATAR_POSES: readonly AvatarPose[] = [
  'idle',
  'listen_idle',
  'listen_nod',
  'thinking',
  ...TALK_POSES,
]

/** Optional: shown for a moment, now and then, over the calm poses. */
export const BLINK_IMAGE = 'blink'
/** Poses the blink image is drawn from: the others have their own face and hands. */
export const BLINK_POSES: ReadonlySet<AvatarPose> = new Set(['idle', 'listen_idle'])

export function talkPose(emotion: Emotion): TalkPose {
  return `talk_${emotion}`
}

export function isTalkPose(pose: AvatarPose): pose is TalkPose {
  return pose.startsWith('talk_')
}

export function avatarImageUrl(name: string): string {
  return `/avatar/${name}.png`
}
