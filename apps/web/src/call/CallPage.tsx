import { useCallback, useEffect, useReducer, useRef, useState, type SubmitEvent } from 'react'

import { AnswerFeedbackCard } from '../analysis/AnswerFeedbackCard'
import { SummarizingPanel, SummaryPanel } from '../analysis/SummaryPanel'
import { Avatar } from '../avatar/Avatar'
import { avatarPose } from '../avatar/avatarPose'
import { EMOTION_CHIP } from '../avatar/emotionStyle'
import { avatarImageUrl, talkPose } from '../avatar/poses'
import { PhoneIcon, Sparkle } from '../design/icons'
import { NavLinks } from '../views/NavLinks'
import {
  callPhase,
  callReducer,
  feedbackByTurn,
  initialCallState,
  type AnswerFeedback,
  type CallPhase,
  type ChatEntry,
} from './callReducer'
import { VoiceCall } from './voiceCall'

const MAX_MESSAGE = 1000
const NOD_MS = 600
const SHOW_CORRECTIONS_KEY = 'aria.showCorrections'

const PHASE_LABEL: Record<CallPhase, string> = {
  listening: 'Listening',
  user_speaking: 'You are speaking',
  thinking: 'Thinking…',
  speaking: 'Speaking',
}

/** Voice call with the tutor: avatar, status, transcript and a text fallback. */
export function CallPage() {
  const [state, dispatch] = useReducer(callReducer, initialCallState)
  const stateRef = useRef(state)
  const callRef = useRef<VoiceCall | null>(null)
  const listEndRef = useRef<HTMLDivElement | null>(null)
  const [topic, setTopic] = useState('')
  const [draft, setDraft] = useState('')
  const [showTranscript, setShowTranscript] = useState(true)
  const [showCorrections, setShowCorrections] = useState(
    () => localStorage.getItem(SHOW_CORRECTIONS_KEY) !== 'false',
  )
  const [muted, setMuted] = useState(false)
  const nodding = useNod(state.userPauses)
  const audioLevel = useCallback(() => callRef.current?.audioLevel() ?? 0, [])

  useEffect(() => {
    stateRef.current = state
  }, [state])

  useEffect(() => {
    // Loads a local tutor model (Ollama) before the call starts; a no-op for cloud models.
    void fetch('/api/warmup', { method: 'POST' }).catch(() => undefined)
    return () => {
      void callRef.current?.close()
    }
  }, [])

  useEffect(() => {
    listEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [state.entries, state.feedback])

  function startCall(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    dispatch({ type: 'call.connecting' })
    setMuted(false)
    callRef.current = new VoiceCall(dispatch, () => stateRef.current, topic.trim())
  }

  function sendMessage(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = draft.trim()
    if (!text || !callRef.current) return
    callRef.current.sendText(text)
    setDraft('')
  }

  function toggleCorrections() {
    const next = !showCorrections
    setShowCorrections(next)
    localStorage.setItem(SHOW_CORRECTIONS_KEY, String(next))
  }

  function toggleMute() {
    const next = !muted
    setMuted(next)
    void callRef.current?.setMuted(next)
  }

  function continueCall() {
    callRef.current?.continueCall()
  }

  const phase = callPhase(state)
  const inCall = ['active', 'connecting', 'reconnecting', 'paused'].includes(state.status)
  const reconnecting = state.status === 'reconnecting'
  const voiceIn = state.audio?.input ?? false
  const feedback = feedbackByTurn(state)

  return (
    <main className="mx-auto flex h-safe-screen max-w-3xl flex-col px-4 py-5 sm:px-6">
      <header className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h1 className="heading flex items-center gap-2 text-3xl">
            Aria <Sparkle />
          </h1>
          <p className="text-sm text-muted">Voice English tutor</p>
          {/* Leaving the page ends the call: links only between calls. */}
          {!inCall && <NavLinks current="call" />}
        </div>
        {inCall && (
          <div className="flex items-center gap-2">
            {voiceIn && state.status === 'active' && (
              <button
                type="button"
                onClick={toggleMute}
                aria-pressed={muted}
                className="btn btn-quiet px-4 py-2 text-sm"
              >
                {muted ? 'Unmute' : 'Mute'}
              </button>
            )}
            <button
              type="button"
              onClick={() => callRef.current?.hangUp()}
              className="btn btn-danger px-4 py-2 text-sm"
            >
              Hang up
            </button>
          </div>
        )}
      </header>

      {state.status === 'summarizing' ? (
        <SummarizingPanel />
      ) : state.status === 'ended' && state.summary ? (
        <SummaryPanel
          summary={state.summary}
          onNewCall={() => {
            dispatch({ type: 'summary.dismissed' })
          }}
        />
      ) : state.status === 'idle' || state.status === 'ended' ? (
        <StartPanel
          ended={state.status === 'ended'}
          notice={state.status === 'ended' ? state.error : null}
          topic={topic}
          onTopicChange={setTopic}
          onStart={startCall}
        />
      ) : (
        <>
          {state.status === 'paused' ? (
            <PausedPanel
              network={state.pauseReason === 'network'}
              error={state.error}
              onContinue={continueCall}
            />
          ) : (
            <section className="flex flex-col items-center gap-4 py-3" aria-live="polite">
              <div className="stage" data-state={reconnecting ? 'thinking' : phase}>
                <Avatar
                  pose={avatarPose(state, nodding)}
                  level={audioLevel}
                  className="w-44 sm:w-60"
                />
              </div>
              <span
                className="chip"
                data-state={reconnecting ? 'thinking' : phase}
                data-testid="call-phase"
              >
                <span className="chip-dot" />
                {reconnecting
                  ? 'Reconnecting…'
                  : muted && phase === 'listening'
                    ? 'Muted'
                    : PHASE_LABEL[phase]}
              </span>
              {state.audio && !state.audio.input && (
                <p className="text-sm text-muted">Voice input is off on the server: type below.</p>
              )}
            </section>
          )}

          <div className="mb-2 flex justify-end gap-4 text-muted">
            <button
              type="button"
              onClick={toggleCorrections}
              aria-pressed={showCorrections}
              className="link text-sm underline-offset-4 hover:text-ink hover:underline"
            >
              {showCorrections ? 'Hide corrections' : 'Show corrections'}
            </button>
            <button
              type="button"
              onClick={() => {
                setShowTranscript(!showTranscript)
              }}
              className="link text-sm underline-offset-4 hover:text-ink hover:underline"
            >
              {showTranscript ? 'Hide transcript' : 'Show transcript'}
            </button>
          </div>

          <section
            aria-label="Transcript"
            className="card flex-1 space-y-3 overflow-y-auto p-4 sm:p-5"
          >
            {showTranscript &&
              state.entries.map((entry) => (
                <Message
                  key={`${entry.kind}-${String(entry.turnId)}`}
                  entry={entry}
                  feedback={
                    showCorrections && entry.kind === 'user'
                      ? feedback.get(entry.turnId)
                      : undefined
                  }
                />
              ))}
            <div ref={listEndRef} />
          </section>

          {state.error && state.status !== 'paused' && (
            <div
              role="alert"
              className="appear mt-3 flex items-center justify-between rounded-2xl border border-note-line bg-note px-4 py-2 text-sm text-wrong"
            >
              <span>{state.error}</span>
              <button
                type="button"
                aria-label="Dismiss"
                onClick={() => {
                  dispatch({ type: 'error.dismissed' })
                }}
              >
                ✕
              </button>
            </div>
          )}

          <form onSubmit={sendMessage} className="mt-3 flex gap-2">
            <input
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value)
              }}
              maxLength={MAX_MESSAGE}
              disabled={state.status !== 'active'}
              placeholder={voiceIn ? 'Or type in English…' : 'Write in English…'}
              aria-label="Message"
              className="field flex-1"
            />
            <button
              type="submit"
              disabled={state.status !== 'active' || !draft.trim()}
              className="btn btn-primary px-5"
            >
              Send
            </button>
          </form>
        </>
      )}
    </main>
  )
}

/** True for NOD_MS after each new pause inside the learner's turn. */
function useNod(pauses: number): boolean {
  // The pause count whose nod is over: a newer count means "nod now".
  const [settled, setSettled] = useState(pauses)
  useEffect(() => {
    if (pauses === settled) return
    const timer = setTimeout(() => {
      setSettled(pauses)
    }, NOD_MS)
    return () => {
      clearTimeout(timer)
    }
  }, [pauses, settled])
  return pauses !== settled
}

/** A cut-off call: the conversation stays on screen and can be continued. */
function PausedPanel(props: { network: boolean; error: string | null; onContinue: () => void }) {
  return (
    <section
      aria-label="Call paused"
      className="appear flex flex-col items-center gap-3 py-3 text-center"
    >
      <div className="stage" data-state="listening">
        <Avatar pose="idle" className="w-36 sm:w-44" />
      </div>
      <div>
        <h2 className="heading text-xl">Call paused</h2>
        <p className="text-sm text-muted">
          {props.network
            ? 'The connection was lost. Check your network and continue where you left off.'
            : 'Aria is waiting. Continue where you left off.'}
        </p>
        {props.error && <p className="mt-1 text-sm text-wrong">{props.error}</p>}
      </div>
      <button type="button" onClick={props.onContinue} className="btn btn-accent px-6 py-3 text-lg">
        <PhoneIcon /> Continue call
      </button>
    </section>
  )
}

function StartPanel(props: {
  ended: boolean
  notice: string | null
  topic: string
  onTopicChange: (topic: string) => void
  onStart: (event: SubmitEvent<HTMLFormElement>) => void
}) {
  return (
    <form
      onSubmit={props.onStart}
      className="card appear m-auto flex w-full max-w-md flex-col gap-5 p-6 sm:p-8"
    >
      <div className="stage mx-auto" data-state="listening">
        <Avatar pose="idle" className="w-36 sm:w-40" />
      </div>
      <div className="text-center">
        <h2 className="heading text-2xl">
          {props.ended ? 'Call ended. Another one?' : 'Ready when you are'}
        </h2>
        <p className="text-muted">Talk with Aria about anything, in English.</p>
        {props.notice && <p className="mt-2 text-sm text-wrong">{props.notice}</p>}
      </div>
      <label className="flex flex-col gap-1.5 text-sm font-medium text-muted">
        Topic (optional)
        <input
          value={props.topic}
          onChange={(e) => {
            props.onTopicChange(e.target.value)
          }}
          maxLength={200}
          placeholder="e.g. travel, my job, movies"
          className="field text-base"
        />
      </label>
      <button type="submit" className="btn btn-accent py-3.5 text-lg">
        <PhoneIcon /> Start call
      </button>
      <p className="text-center text-xs text-muted">
        On a computer, use headphones: from its speakers, Aria can hear herself and stop talking.
        Phones cancel the echo.
      </p>
    </form>
  )
}

function Message({ entry, feedback }: { entry: ChatEntry; feedback?: AnswerFeedback }) {
  if (entry.kind === 'user') {
    return (
      <div className="appear space-y-1.5">
        <div className="flex justify-end">
          <p className="bubble-user max-w-[85%] px-4 py-2.5 sm:max-w-[80%]">{entry.text}</p>
        </div>
        {feedback && <AnswerFeedbackCard feedback={feedback} />}
      </div>
    )
  }
  const lastEmotion = entry.sentences.at(-1)?.emotion ?? 'neutral'
  return (
    <div className="appear flex items-end gap-2">
      <span className="h-9 w-9 shrink-0 overflow-hidden rounded-full bg-primary-soft" aria-hidden>
        <img
          src={avatarImageUrl(talkPose(lastEmotion))}
          alt=""
          className="h-full w-full scale-[1.7] object-cover object-[50%_18%]"
        />
      </span>
      <p className="bubble-aria max-w-[85%] px-4 py-2.5 sm:max-w-[80%]">
        {entry.sentences.map((s) => (
          <span key={s.idx} className="mr-1">
            <span
              className={`mr-1 rounded px-1.5 py-0.5 align-middle text-[10px] font-medium uppercase ${EMOTION_CHIP[s.emotion]}`}
            >
              {s.emotion}
            </span>
            {s.text}
          </span>
        ))}
        {entry.interrupted && <span className="text-muted"> …</span>}
      </p>
    </div>
  )
}
