"""Exercise saved file lookup after restart with an expired HA catalogue."""

import asyncio
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch, MagicMock
import custom_components.quran_library as q


async def test():
    with TemporaryDirectory() as root:
        folder = Path(root) / "Quran"
        folder.mkdir()
        code = "sample/r1"
        (folder / "sample-r1-001.mp3").write_bytes(b"mock")
        (folder / "sample-r1-002.mp3").touch()
        (folder / "sample-r1-003.mp3").symlink_to(folder / "sample-r1-001.mp3")
        catalog = {"recordings": [dict(code=code, numbers=[1, 2, 3])], "chapters": []}
        hass = SimpleNamespace(
            config=SimpleNamespace(media_dirs={"local": root}),
            data={},
            async_add_executor_job=AsyncMock(side_effect=lambda f, *args: f(*args)),
        )
        store = MagicMock()
        store.async_load = AsyncMock(
            side_effect=[{"time": 1, "catalog": catalog}, None, None]
        )
        with (
            patch.object(q, "register_voice", new=AsyncMock()),
            patch.object(q, "Store", return_value=store),
            patch.object(q, "async_get_clientsession", return_value=None),
            patch.object(q.panel_custom, "async_register_panel", new=AsyncMock()),
            patch.object(q, "async_sign_path", side_effect=lambda h, p, t: p),
        ):
            await q.async_setup_entry(
                hass, SimpleNamespace(data={"directory": "local"})
            )
            lib = hass.data[q.DOMAIN]
            assert lib.inventory() == {code: [1]}
            assert await lib.catalog() == catalog
            out = await lib.playback(code, 1, True)
            assert out["local"] and out["url"] == "/media/local/Quran/sample-r1-001.mp3"
            assert (await lib.playback(code, 1))[
                "media_id"
            ] == "media-source://media_source/local/Quran/sample-r1-001.mp3"
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc",
                    "-t",
                    "1",
                    "-y",
                    str(folder / "sample-r1-001.mp3"),
                ],
                check=True,
            )
            local = await lib.playback(code, 1)
            assert 0.9 < local["duration"] < 1.2, local
            print("Local MP3 duration passed")
            print("Offline restart, browser and speaker media lookup passed")


asyncio.run(test())
