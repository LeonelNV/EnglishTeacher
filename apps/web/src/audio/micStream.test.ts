import { afterEach, describe, expect, it, vi } from 'vitest'

import { MIC_CONSTRAINTS, isLive, requestMicrophone, setEnabled, stopStream } from './micStream'

function fakeTrack(readyState: MediaStreamTrackState = 'live') {
  const track = {
    readyState,
    enabled: true,
    stop: vi.fn(() => {
      track.readyState = 'ended'
    }),
  }
  return track
}

function fakeStream(...tracks: ReturnType<typeof fakeTrack>[]): MediaStream {
  return {
    getTracks: () => tracks,
    getAudioTracks: () => tracks,
  } as unknown as MediaStream
}

describe('requestMicrophone', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('calls getUserMedia synchronously, inside the user gesture', () => {
    const stream = fakeStream(fakeTrack())
    const getUserMedia = vi.fn(() => Promise.resolve(stream))
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })

    const request = requestMicrophone()

    // Before any await: iOS only shows the prompt from within the tap.
    expect(getUserMedia).toHaveBeenCalledWith(MIC_CONSTRAINTS)
    return expect(request).resolves.toBe(stream)
  })

  it('rejects where the browser offers no microphone (plain http)', async () => {
    vi.stubGlobal('navigator', {})
    await expect(requestMicrophone()).rejects.toThrow('not available')
  })

  it('passes on a denied permission', async () => {
    const denied = new DOMException('denied', 'NotAllowedError')
    vi.stubGlobal('navigator', {
      mediaDevices: { getUserMedia: () => Promise.reject(denied) },
    })
    await expect(requestMicrophone()).rejects.toBe(denied)
  })
})

describe('the call stream', () => {
  it('mutes by disabling the track, keeping the microphone', () => {
    const track = fakeTrack()
    const stream = fakeStream(track)

    setEnabled(stream, false)
    expect(track.enabled).toBe(false)
    expect(track.stop).not.toHaveBeenCalled()
    expect(isLive(stream)).toBe(true)

    setEnabled(stream, true)
    expect(track.enabled).toBe(true)
  })

  it('is no longer live once stopped', () => {
    const track = fakeTrack()
    const stream = fakeStream(track)

    stopStream(stream)

    expect(track.stop).toHaveBeenCalled()
    expect(isLive(stream)).toBe(false)
  })

  it('is not live without audio tracks or with an ended one', () => {
    expect(isLive(fakeStream())).toBe(false)
    expect(isLive(fakeStream(fakeTrack(), fakeTrack('ended')))).toBe(false)
  })
})
