/**
 * Reconnecting after a dropped connection (PLAN_V2.md, section 4.3): a few quick tries,
 * then slower ones, about 30 s in all. After that the call stays paused and the learner
 * can continue it by hand (the server keeps it for RESUME_WINDOW_S).
 */
export const RECONNECT_DELAYS_MS = [1000, 2000, 4000, 8000, 8000, 8000]

/** Wait before reconnection attempt `attempt` (1 = the first); null: give up. */
export function reconnectDelay(attempt: number): number | null {
  if (!Number.isInteger(attempt) || attempt < 1) return null
  return RECONNECT_DELAYS_MS[attempt - 1] ?? null
}
