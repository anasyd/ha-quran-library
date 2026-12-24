"""Exercise one isolated Sendspin group with synthetic FFmpeg audio."""

import asyncio
import tempfile
import wave
from pathlib import Path

from aiohttp import web
from aiosendspin.client.client import SendspinClient
from aiosendspin.models.player import AudioCodec, ClientHelloPlayerSupport, SupportedAudioFormat
from aiosendspin.models.types import Roles
from aiosendspin.noise.keys import Identity
from aiosendspin.noise.trust_store import InMemoryClientPairingStore, InMemoryServerPairingStore
from aiosendspin.server.server import SendspinServer

from experimental.sendspin.playback import GroupPlayback


async def wait_for(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.02)


async def probe():
    decoder = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
        "-i", "sine=frequency=440:duration=1", "-ar", "48000", "-ac", "2",
        "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    pcm, errors = await decoder.communicate()
    assert decoder.returncode == 0, errors.decode()
    assert len(pcm) == 192_000 and any(pcm)

    server = SendspinServer(
        asyncio.get_running_loop(), Identity.generate(), "Sendspin probe",
        pairing_store=InMemoryServerPairingStore(),
    )
    app = web.Application()
    app.router.add_get("/probe", server.on_client_connect)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    port = runner.addresses[0][1]

    players = []
    received = []
    try:
        for name in ("Probe A", "Probe B"):
            player = SendspinClient(
                Identity.generate(), name, [Roles.PLAYER],
                pairing_store=InMemoryClientPairingStore(),
                player_support=ClientHelloPlayerSupport(
                    supported_formats=[SupportedAudioFormat(AudioCodec.PCM, 2, 48000, 16)],
                    buffer_capacity=384_000,
                ),
            )
            players.append(player)
            packets = []
            received.append(packets)
            player.add_audio_chunk_listener(
                lambda timestamp, payload, _format, _ahead, sink=packets:
                sink.append((timestamp, payload))
            )
            await player.set_unpaired_access(enabled=True)
            await server.approve_unpaired(player.identity.peer_id)
            await player.connect(f"ws://127.0.0.1:{port}/probe")

        await wait_for(lambda: len(server.connected_clients) == 2)
        first, second = server.connected_clients
        await first.group.add_client(second)
        adapter = GroupPlayback(first.group)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "tone.wav"
            with wave.open(str(source), "wb") as file:
                file.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
                file.writeframes(pcm)

            playback = asyncio.create_task(adapter.play(source))
            await wait_for(lambda: first.group.has_active_stream)
            try:
                await adapter.play(source)
            except RuntimeError as error:
                assert "already has a playback session" in str(error)
            else:
                raise AssertionError("Overlapping playback was accepted")
            playback.cancel()
            try:
                await playback
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError("Playback cancellation was lost")
            assert not first.group.has_active_stream

            await adapter.play(source)
            assert not first.group.has_active_stream
        try:
            await wait_for(
                lambda: all(sum(len(data) for _, data in sink if any(data)) >= len(pcm) for sink in received)
            )
        except TimeoutError as error:
            delivered = [sum(len(data) for _, data in sink if any(data)) for sink in received]
            raise AssertionError(f"Delivered PCM bytes per client: {delivered}") from error
        received = [
            [(timestamp, data) for timestamp, data in sink if any(data)] for sink in received
        ]
        assert received[0] == received[1], "Player timestamps or payloads differ"
        assert b"".join(data for _, data in received[0]) == pcm
        print(f"PASS: 2 players, {len(received[0])} identical timestamped packets, {len(pcm)} PCM bytes each")
    finally:
        for player in players:
            await player.disconnect()
        await server.close()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(probe())
