import { useCallback, useEffect, useReducer, useRef, useState, type SubmitEvent } from 'react'

import { AnswerFeedbackCard } from '../analysis/AnswerFeedbackCard'
import { SummarizingPanel, SummaryPanel } from '../analysis/SummaryPanel'
import { Avatar } from '../avatar/Avatar'
import { avatarPose } from '../avatar/avatarPose'
import { EMOTION_CHIP } from '../avatar/emotionStyle'
import { avatarImageUrl, talkPose } from '../avatar/poses'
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

const PHASE_STYLE: Record<CallPhase, string> = {
  listening: 'bg-emerald-100 text-emerald-800',
  user_speaking: 'bg-sky-100 text-sky-800',
  thinking: 'bg-amber-100 text-amber-800',
  speaking: 'bg-violet-100 text-violet-800',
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

  const phase = callPhase(state)
  const inCall = state.status === 'active' || state.status === 'connecting'
  const voiceIn = state.audio?.input ?? false
  const feedback = feedbackByTurn(state)

  return (
    <main className="mx-auto flex h-screen max-w-3xl flex-col px-4 py-6">
      <header className="mb-4 flex items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Aria</h1>
          <p className="text-sm text-slate-500">Voice English tutor</p>
          {/* Leaving the page ends the call: links only between calls. */}
          {!inCall && <NavLinks current="call" />}
        </div>
        {inCall && (
          <div className="flex items-center gap-2">
            {voiceIn && (
              <button
                type="button"
                onClick={toggleMute}
                aria-pressed={muted}
                className="rounded-full border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                {muted ? 'Unmute' : 'Mute'}
              </button>
            )}
            <button
              type="button"
              onClick={() => callRef.current?.hangUp()}
              className="rounded-full bg-rose-600 px-4 py-2 text-sm font-medium text-white hover:bg-rose-700"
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
          topic={topic}
          onTopicChange={setTopic}
          onStart={startCall}
        />
      ) : (
        <>
          <section className="flex flex-col items-center gap-3 py-4" aria-live="polite">
            <Avatar pose={avatarPose(state, nodding)} level={audioLevel} className="w-64 sm:w-72" />
            <span
              className={`rounded-full px-3 py-1 text-sm font-medium ${PHASE_STYLE[phase]}`}
              data-testid="call-phase"
            >
              {muted && phase === 'listening' ? 'Muted' : PHASE_LABEL[phase]}
            </span>
            {state.audio && !state.audio.input && (
              <p className="text-sm text-slate-500">
                Voice input is off on the server: type below.
              </p>
            )}
          </section>

          <div className="mb-2 flex justify-end gap-4">
            <button
              type="button"
              onClick={toggleCorrections}
              aria-pressed={showCorrections}
              className="text-sm text-slate-500 underline-offset-2 hover:underline"
            >
              {showCorrections ? 'Hide corrections' : 'Show corrections'}
            </button>
            <button
              type="button"
              onClick={() => {
                setShowTranscript(!showTranscript)
              }}
              className="text-sm text-slate-500 underline-offset-2 hover:underline"
            >
              {showTranscript ? 'Hide transcript' : 'Show transcript'}
            </button>
          </div>

          <section
            aria-label="Transcript"
            className="flex-1 space-y-3 overflow-y-auto rounded-2xl bg-slate-50 p-4"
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

          {state.error && (
            <div
              role="alert"
              className="mt-3 flex items-center justify-between rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800"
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
              className="flex-1 rounded-xl border border-slate-300 px-4 py-3 focus:border-slate-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={state.status !== 'active' || !draft.trim()}
              className="rounded-xl bg-slate-900 px-5 py-3 font-medium text-white disabled:opacity-40"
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

function StartPanel(props: {
  ended: boolean
  topic: string
  onTopicChange: (topic: string) => void
  onStart: (event: SubmitEvent<HTMLFormElement>) => void
}) {
  return (
    <form
      onSubmit={props.onStart}
      className="m-auto flex w-full max-w-md flex-col gap-4 rounded-2xl bg-slate-50 p-8"
    >
      <Avatar pose="idle" className="mx-auto w-40" />
      {props.ended && <p className="text-center text-slate-600">Call ended. Start another one?</p>}
      <label className="flex flex-col gap-1 text-sm text-slate-600">
        Topic (optional)
        <input
          value={props.topic}
          onChange={(e) => {
            props.onTopicChange(e.target.value)
          }}
          maxLength={200}
          placeholder="e.g. travel, my job, movies"
          className="rounded-xl border border-slate-300 px-4 py-3 text-base text-slate-900"
        />
      </label>
      <button
        type="submit"
        className="rounded-xl bg-emerald-600 px-5 py-3 font-medium text-white hover:bg-emerald-700"
      >
        Start call
      </button>
      <p className="text-center text-xs text-slate-500">
        Use headphones: from speakers, Aria can hear herself and stop talking.
      </p>
    </form>
  )
}

function Message({ entry, feedback }: { entry: ChatEntry; feedback?: AnswerFeedback }) {
  if (entry.kind === 'user') {
    return (
      <div className="space-y-1.5">
        <div className="flex justify-end">
          <p className="max-w-[80%] rounded-2xl rounded-br-sm bg-slate-900 px-4 py-2 text-white">
            {entry.text}
          </p>
        </div>
        {feedback && <AnswerFeedbackCard feedback={feedback} />}
      </div>
    )
  }
  const lastEmotion = entry.sentences.at(-1)?.emotion ?? 'neutral'
  return (
    <div className="flex items-end gap-2">
      <span className="h-9 w-9 shrink-0 overflow-hidden rounded-full bg-violet-50" aria-hidden>
        <img
          src={avatarImageUrl(talkPose(lastEmotion))}
          alt=""
          className="h-full w-full scale-[1.7] object-cover object-[50%_18%]"
        />
      </span>
      <p className="max-w-[80%] rounded-2xl rounded-bl-sm bg-white px-4 py-2 text-slate-900 shadow-sm">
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
        {entry.interrupted && <span className="text-slate-400"> …</span>}
      </p>
    </div>
  )
}
