import { describe, expect, it } from 'vitest'

import { clampDrag, isTap, settleSheet, unseenCorrections } from './sheet'

const TRAVEL = 500

describe('bottom sheet', () => {
  it('treats a press that barely moved as a tap', () => {
    expect(isTap(3)).toBe(true)
    expect(isTap(-5)).toBe(true)
    expect(isTap(12)).toBe(false)
  })

  it('opens when dragged up far enough, and stays closed after a short drag', () => {
    expect(settleSheet({ open: false, dy: -200, velocity: -0.1, travel: TRAVEL })).toBe(true)
    expect(settleSheet({ open: false, dy: -60, velocity: -0.1, travel: TRAVEL })).toBe(false)
  })

  it('closes when dragged down far enough, and stays open after a short drag', () => {
    expect(settleSheet({ open: true, dy: 200, velocity: 0.1, travel: TRAVEL })).toBe(false)
    expect(settleSheet({ open: true, dy: 60, velocity: 0.1, travel: TRAVEL })).toBe(true)
  })

  it('follows a quick flick whatever the distance', () => {
    expect(settleSheet({ open: false, dy: -20, velocity: -1.2, travel: TRAVEL })).toBe(true)
    expect(settleSheet({ open: true, dy: 20, velocity: 1.2, travel: TRAVEL })).toBe(false)
  })

  it('does not drag past open or closed', () => {
    expect(clampDrag(false, 80, TRAVEL)).toBe(0) // closed: down goes nowhere
    expect(clampDrag(false, -900, TRAVEL)).toBe(-TRAVEL)
    expect(clampDrag(true, -50, TRAVEL)).toBe(0) // open: up goes nowhere
    expect(clampDrag(true, 120, TRAVEL)).toBe(120)
  })

  it('counts the corrections that arrived while it was closed', () => {
    expect(unseenCorrections(3, 1, false)).toBe(2)
    expect(unseenCorrections(3, 1, true)).toBe(0) // open: they are in view
    expect(unseenCorrections(0, 0, false)).toBe(0)
  })
})
