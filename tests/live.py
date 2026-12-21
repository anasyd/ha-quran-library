"""Optional network check. Saves one MP3 in temporary storage only."""

import asyncio
import sys
import tempfile
from pathlib import Path

import aiohttp

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components/quran_library")
)
from catalog import Library


async def main():
    async with aiohttp.ClientSession() as session:
        with tempfile.TemporaryDirectory() as folder:
            lib = Library(session, Path(folder))
            data = await lib.catalog()
            code = "abdulaziz-turki/r1"
            print(
                len({k.split("/")[0] for k in lib.records}),
                "reciters",
                len(lib.records),
                "recordings",
                len(data["chapters"]),
                "chapters",
            )
            audio = await lib.audio(code, 1)
            await asyncio.to_thread(lib.save, code, 1, audio)
            assert lib.saved(code) == [1]
            print("MP3 saved", next(Path(folder).iterdir()).stat().st_size)


asyncio.run(main())
