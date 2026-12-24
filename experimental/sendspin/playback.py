"""Optional FFmpeg playback for an explicitly owned, preconfigured Sendspin group."""

import asyncio
from pathlib import Path

from aiosendspin.server.audio import AudioFormat
from aiosendspin.server.group import SendspinGroup


_SAMPLE_RATE = 48_000
_FRAME_BYTES = 4
_CHUNK_BYTES = 9_600
_BUFFER_US = 500_000
_IO_TIMEOUT = 10


class GroupPlayback:
    """Run one session at a time on a dedicated group.

    The caller owns server setup, client selection and exclusive use of the group.
    Cancel the task awaiting play() to stop playback and release the session.
    """

    def __init__(self, group: SendspinGroup, *, ffmpeg: str = "ffmpeg") -> None:
        self._group = group
        self._ffmpeg = ffmpeg
        self._playing = False

    async def play(self, source: str | Path) -> None:
        """Decode a trusted local file or URL and play through natural EOF."""
        if self._playing or self._group.has_active_stream:
            raise RuntimeError("Sendspin group already has a playback session")
        clients = tuple(self._group.clients)
        if not clients or any(not client.is_connected for client in clients):
            raise RuntimeError("Sendspin group must contain connected players")

        self._playing = True
        decoder = None
        stream = None
        try:
            decoder = await asyncio.create_subprocess_exec(
                self._ffmpeg, "-nostdin", "-v", "error", "-i", str(source),
                "-vn", "-ac", "2", "-ar", str(_SAMPLE_RATE),
                "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                limit=2 * _CHUNK_BYTES,
            )
            assert decoder.stdout is not None
            pcm = await self._read_chunk(decoder.stdout)
            if not pcm:
                code = await asyncio.wait_for(decoder.wait(), _IO_TIMEOUT)
                raise RuntimeError(f"FFmpeg produced no audio (exit code {code})")

            stream = self._group.start_stream()
            audio_format = AudioFormat(sample_rate=_SAMPLE_RATE, channels=2, bit_depth=16)
            silence = bytes(_CHUNK_BYTES)
            for _ in range(20):
                stream.prepare_audio(silence, audio_format)
                await stream.commit_audio()
                await stream.sleep_to_limit_buffer(_BUFFER_US)

            while pcm:
                if tuple(self._group.clients) != clients or any(
                    not client.is_connected for client in clients
                ):
                    raise RuntimeError("Sendspin group membership or connection changed")
                if len(pcm) % _FRAME_BYTES:
                    raise RuntimeError("FFmpeg produced an incomplete PCM frame")
                stream.prepare_audio(pcm, audio_format)
                start_us = await stream.commit_audio()
                end_us = start_us + len(pcm) * 1_000_000 // (_FRAME_BYTES * _SAMPLE_RATE)
                await stream.sleep_to_limit_buffer(_BUFFER_US)
                pcm = await self._read_chunk(decoder.stdout)

            code = await asyncio.wait_for(decoder.wait(), _IO_TIMEOUT)
            if code:
                raise RuntimeError(f"FFmpeg exited with code {code}")
            await stream.flush_audio()
            await asyncio.sleep(max(0, end_us - stream.now_us()) / 1_000_000)
        finally:
            try:
                if stream is not None and not stream.is_stopped:
                    await self._group.stop()
            finally:
                try:
                    if decoder is not None and decoder.returncode is None:
                        try:
                            decoder.kill()
                        except ProcessLookupError:
                            pass
                    if decoder is not None:
                        # Drain any paused stdout pipe so the child transport can close.
                        assert decoder.stdout is not None
                        while await decoder.stdout.read(_CHUNK_BYTES):
                            pass
                        await decoder.wait()
                finally:
                    self._playing = False

    @staticmethod
    async def _read_chunk(stdout: asyncio.StreamReader) -> bytes:
        try:
            return await asyncio.wait_for(stdout.readexactly(_CHUNK_BYTES), _IO_TIMEOUT)
        except asyncio.IncompleteReadError as error:
            return error.partial
