"""Audio formats on the WebSocket (PLAN_V1.md, section 6).

Up: the learner's turn as raw PCM16 little-endian, mono, 16 kHz.
Down: one binary frame per tutor sentence: an 8-byte header (uint32 turn_id,
uint16 idx, uint16 reserved, little-endian) followed by PCM16 LE mono at
`TTS_SAMPLE_RATE`.
"""

import struct

import numpy as np
import numpy.typing as npt

STT_SAMPLE_RATE = 16_000
TTS_SAMPLE_RATE = 24_000
HEADER = struct.Struct("<IHH")
# 90 s of 16 kHz PCM16: longer turns are rejected.
MAX_TURN_BYTES = 90 * STT_SAMPLE_RATE * 2

Float32Array = npt.NDArray[np.float32]


def pcm16_to_float32(pcm: bytes) -> Float32Array:
    return np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0


def float32_to_pcm16(samples: Float32Array) -> bytes:
    clipped = np.clip(samples, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def pack_audio_frame(turn_id: int, idx: int, pcm: bytes) -> bytes:
    return HEADER.pack(turn_id, idx, 0) + pcm


def unpack_audio_frame(frame: bytes) -> tuple[int, int, bytes]:
    turn_id, idx, _ = HEADER.unpack_from(frame)
    return turn_id, idx, frame[HEADER.size :]


def resample(samples: Float32Array, src_rate: int, dst_rate: int) -> Float32Array:
    """Linear resampling: good enough for speech recognition and test fixtures."""
    if src_rate == dst_rate or len(samples) == 0:
        return samples
    positions = np.arange(0, len(samples), src_rate / dst_rate)
    resampled: Float32Array = np.interp(positions, np.arange(len(samples)), samples).astype(
        np.float32
    )
    return resampled
