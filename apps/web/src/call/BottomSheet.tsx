import { useId, useRef, useState, type PointerEvent, type ReactNode } from 'react'

import { clampDrag, isTap, settleSheet, SHEET_PEEK_PX } from './sheet'

interface Drag {
  startY: number
  lastY: number
  lastT: number
  velocity: number
  travel: number
}

/**
 * A sheet that rises from the bottom of its (relative) container. Closed, only its
 * handle shows (`peek`); a tap or a drag up opens it, a drag down or Escape closes it.
 * The content is inert while closed.
 */
export function BottomSheet(props: {
  label: string
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The handle's content while closed. */
  peek: ReactNode
  /** The handle's content while open. */
  heading: ReactNode
  /** Extra controls next to the handle, while open. */
  actions?: ReactNode
  children: ReactNode
}) {
  const { open, onOpenChange } = props
  const contentId = useId()
  const sheetRef = useRef<HTMLElement | null>(null)
  const drag = useRef<Drag | null>(null)
  // A drag ends with a click on the handle: that click must not toggle again.
  const swallowClick = useRef(false)
  const [offset, setOffset] = useState<number | null>(null)

  function onPointerDown(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) return
    const height = sheetRef.current?.getBoundingClientRect().height ?? 0
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = {
      startY: event.clientY,
      lastY: event.clientY,
      lastT: event.timeStamp,
      velocity: 0,
      travel: Math.max(0, height - SHEET_PEEK_PX),
    }
    swallowClick.current = false
  }

  function onPointerMove(event: PointerEvent<HTMLButtonElement>) {
    const d = drag.current
    if (!d) return
    const dt = event.timeStamp - d.lastT
    if (dt > 0) d.velocity = (event.clientY - d.lastY) / dt
    d.lastY = event.clientY
    d.lastT = event.timeStamp
    const dy = event.clientY - d.startY
    if (!isTap(dy)) setOffset(clampDrag(open, dy, d.travel))
  }

  function onPointerUp(event: PointerEvent<HTMLButtonElement>) {
    const d = drag.current
    drag.current = null
    setOffset(null)
    if (!d) return
    const dy = event.clientY - d.startY
    if (isTap(dy)) return // the click that follows toggles it
    swallowClick.current = true
    const next = settleSheet({ open, dy, velocity: d.velocity, travel: d.travel })
    if (next !== open) onOpenChange(next)
  }

  function onPointerCancel() {
    drag.current = null
    setOffset(null)
  }

  const base = open ? '0px' : `(100% - ${String(SHEET_PEEK_PX)}px)`
  const transform =
    offset === null
      ? `translateY(calc(${base}))`
      : `translateY(calc(${base} + ${String(offset)}px))`

  return (
    <section
      ref={sheetRef}
      aria-label={props.label}
      data-open={open}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && open) onOpenChange(false)
      }}
      className="absolute inset-x-0 top-6 bottom-0 z-10 flex flex-col rounded-t-[1.75rem] border border-b-0 border-[#efe8f8] bg-surface shadow-[0_-6px_20px_-10px_rgb(107_79_187/0.35)]"
      style={{
        transform,
        transition: offset === null ? 'transform 300ms cubic-bezier(0.2, 0.8, 0.2, 1)' : 'none',
      }}
    >
      <div className="flex items-start">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={contentId}
          onClick={() => {
            if (swallowClick.current) {
              swallowClick.current = false
              return
            }
            onOpenChange(!open)
          }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerCancel}
          className="flex min-w-0 flex-1 touch-none flex-col items-center gap-1.5 px-5 pt-2 pb-2 text-left select-none focus-visible:outline-3 focus-visible:outline-speaking"
          style={{ height: SHEET_PEEK_PX }}
        >
          <span aria-hidden className="h-1.5 w-10 shrink-0 rounded-full bg-line" />
          <span className="flex w-full min-w-0 items-center gap-2">
            {open ? props.heading : props.peek}
          </span>
        </button>
        {open && props.actions}
      </div>
      <div
        id={contentId}
        inert={!open}
        className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-4 pb-4"
      >
        {props.children}
      </div>
    </section>
  )
}
