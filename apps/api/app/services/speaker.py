"""Aria's voice: the configured TTS, with a local backup when it is a cloud voice.

Every sentence is recorded (`SpeechCall`): the metrics view shows each voice's times, and
the characters sent to the cloud voice are counted to stay inside its free tier.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.logging_config import session_id_var, turn_id_var
from app.models import SpeechCall
from app.providers.tts import TTSProvider

log = logging.getLogger(__name__)


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class Speaker:
    """A `TTSProvider`. With a `backup`, it speaks when the main voice fails, for
    `cooldown_s` after that (so an outage doesn't add a timeout to every sentence, and
    the voice doesn't keep changing), and once `monthly_chars` were used this month."""

    def __init__(
        self,
        main: TTSProvider,
        *,
        record: Callable[[SpeechCall], None],
        backup: TTSProvider | None = None,
        chars_since: Callable[[str, datetime], int] | None = None,
        monthly_chars: int = 0,
        cooldown_s: float = 30.0,
    ) -> None:
        self.name = main.name
        self.voice = main.voice
        self.sample_rate = main.sample_rate
        self.parallel = main.parallel
        self.monthly_chars = monthly_chars
        self._main = main
        self._backup = backup
        self._record = record
        self._chars_since = chars_since
        self._cooldown_s = cooldown_s
        self._retry_at = 0.0
        self._one_at_a_time = asyncio.Lock()

    def month_chars(self) -> int:
        """Characters sent to the main voice this month (UTC)."""
        if self._chars_since is None:
            return 0
        return self._chars_since(self.name, month_start(datetime.now(UTC)))

    async def synthesize(self, text: str, speed: float = 1.0) -> bytes:
        if self._backup is None:
            return await self._say(self._main, text, speed)
        reason = "cooldown"
        if time.monotonic() >= self._retry_at:
            try:
                if await asyncio.to_thread(self.month_chars) + len(text) <= self.monthly_chars:
                    return await self._say(self._main, text, speed)
                reason = "limit"
            except Exception as exc:
                reason = "failed"
                self._retry_at = time.monotonic() + self._cooldown_s
                log.warning("main voice failed, using the backup", extra={"error": repr(exc)})
        return await self._say(self._backup, text, speed, reason)

    async def _say(
        self, voice: TTSProvider, text: str, speed: float, backup_reason: str | None = None
    ) -> bytes:
        # Waiting for the sentences before this one is not part of a local voice's time.
        async with contextlib.nullcontext() if voice.parallel else self._one_at_a_time:
            return await self._timed(voice, text, speed, backup_reason)

    async def _timed(
        self, voice: TTSProvider, text: str, speed: float, backup_reason: str | None
    ) -> bytes:
        start = time.perf_counter()
        status, error = "cancelled", None  # unless it finishes: a barge-in cancels it
        try:
            pcm = await voice.synthesize(text, speed)
            status = "ok"
            return pcm
        except Exception as exc:
            status, error = "error", repr(exc)
            raise
        finally:
            call = SpeechCall(
                session_id=session_id_var.get(),
                turn_idx=turn_id_var.get(),
                provider=voice.name,
                voice=voice.voice,
                chars=len(text),
                total_ms=(time.perf_counter() - start) * 1000,
                status=status,
                error=error,
                backup_reason=backup_reason,
            )
            try:
                self._record(call)
            except Exception:
                log.exception("failed to record speech call")
