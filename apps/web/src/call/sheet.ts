/**
 * The transcript's bottom sheet on a phone: closed it shows a strip (the last line and
 * new corrections); dragged or tapped open it covers the call down to the controls.
 */

/** Height of the closed strip, in px (the stage keeps this much free at the bottom). */
export const SHEET_PEEK_PX = 68

/** Below this movement a press on the handle is a tap, not a drag. */
const TAP_PX = 6
/** A flick faster than this (px/ms) settles the sheet in its direction. */
const FLICK_SPEED = 0.5
/** Dragged this share of its height, the sheet goes to the other side. */
const SNAP_SHARE = 0.25

export interface SheetGesture {
  open: boolean
  /** Vertical movement of the drag, px (down is positive). */
  dy: number
  /** Speed at release, px/ms (down is positive). */
  velocity: number
  /** Distance between the open and closed positions, px. */
  travel: number
}

/** A press that barely moved: the button's click opens or closes the sheet. */
export function isTap(dy: number): boolean {
  return Math.abs(dy) < TAP_PX
}

/** Where the sheet goes when the finger lifts after a drag. */
export function settleSheet(g: SheetGesture): boolean {
  if (g.velocity > FLICK_SPEED) return false
  if (g.velocity < -FLICK_SPEED) return true
  const threshold = Math.max(40, g.travel * SNAP_SHARE)
  return g.open ? g.dy < threshold : -g.dy >= threshold
}

/** Drag offset limited to the sheet's travel (no pulling past open or closed). */
export function clampDrag(open: boolean, dy: number, travel: number): number {
  return open ? Math.min(Math.max(dy, 0), travel) : Math.max(Math.min(dy, 0), -travel)
}

/** Corrections that arrived while the sheet was closed. */
export function unseenCorrections(total: number, seen: number, open: boolean): number {
  return open ? 0 : Math.max(0, total - seen)
}
