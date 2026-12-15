/**
 * The microphone stream of a call, kept apart from the VAD (which is loaded on demand).
 *
 * iOS shows its permission prompt over whatever is playing, and asks again every time a
 * page calls getUserMedia after the previous tracks were stopped. So a call asks once,
 * from the tap that starts it (before Aria says anything), keeps that one stream for the
 * whole call and mutes by disabling the track instead of stopping it.
 */

export const MIC_CONSTRAINTS: MediaStreamConstraints = {
  audio: {
    channelCount: 1,
    echoCancellation: true,
    autoGainControl: true,
    noiseSuppression: true,
  },
}

/**
 * Asks for the microphone. Call it straight from a click handler, before any `await`:
 * getUserMedia must start inside the user gesture.
 */
export function requestMicrophone(): Promise<MediaStream> {
  // Undefined outside a secure context (plain http on the LAN).
  const devices = navigator.mediaDevices as MediaDevices | undefined
  if (!devices?.getUserMedia) {
    return Promise.reject(new Error('getUserMedia is not available here'))
  }
  return devices.getUserMedia(MIC_CONSTRAINTS)
}

/** Every track still delivers audio (not stopped by us or by the system). */
export function isLive(stream: MediaStream): boolean {
  const tracks = stream.getAudioTracks()
  return tracks.length > 0 && tracks.every((track) => track.readyState === 'live')
}

/** Mute or unmute without giving the microphone back (no new permission prompt). */
export function setEnabled(stream: MediaStream, enabled: boolean): void {
  for (const track of stream.getTracks()) track.enabled = enabled
}

/** Gives the microphone back: the browser's "in use" indicator goes away. */
export function stopStream(stream: MediaStream): void {
  for (const track of stream.getTracks()) track.stop()
}
