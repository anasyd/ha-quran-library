"""MP3Quran catalogue and local downloads. Never accept a client-supplied URL."""

import asyncio
import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.parse import urlsplit, urljoin
import aiohttp
import requests

API = "https://api.mp3quran.net"
CODE = re.compile(r"[a-zA-Z0-9_-]+/r[0-9]+")
RESERVE = 256 * 1024 * 1024


def safe_url(url):
    p = urlsplit(url)
    if (
        p.scheme != "https"
        or not (p.hostname or "").endswith(".mp3quran.net")
        or p.username
        or p.password
        or p.port not in (None, 443)
        or not p.path.lower().endswith(".mp3")
    ):
        raise ValueError("Unsupported recording address")
    return url


def filename(code, n):
    if not CODE.fullmatch(code) or not 1 <= n <= 114:
        raise ValueError("Invalid recording")
    return f"{code.replace('/', '-')}-{n:03}.mp3"


class Library:
    def __init__(self, session, folder):
        self.session = session
        self.folder = folder
        self.cache = None
        self.cache_store = None
        self.stale = False
        self.lock = asyncio.Lock()
        self.task = None
        self.progress = {}
        self.records = {}

    async def get(self, path):
        if not path.startswith("/v4/"):
            raise ValueError("Unexpected catalogue path")
        async with self.session.get(
            API + path, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=30)
        ) as res:
            if res.status != 200:
                raise ValueError(f"MP3Quran returned HTTP {res.status}")
            return await res.json()

    async def pages(self, resource):
        path = f"/v4/{resource}?limit=100"
        rows = []
        seen = set()
        while path:
            if path in seen or len(seen) >= 100:
                raise ValueError("Invalid catalogue pagination")
            seen.add(path)
            page = await self.get(path)
            rows.extend(page["data"])
            path = page.get("links", {}).get("next")
        return rows

    async def catalog(self, refresh=False):
        if self.cache and not refresh:
            return self.cache[1]
        async with self.lock:
            if self.cache and not refresh:
                return self.cache[1]
            try:
                out = await self._fetch_catalog()
            except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError):
                if not self.cache:
                    raise
                self.stale = True
                self.cache = (time.monotonic() + 120, self.cache[1])
                return self.cache[1]
            self.stale = False
            self.records = {r["code"]: r for r in out["recordings"]}
            self.cache = (time.monotonic() + 3600, out)
            if self.cache_store:
                self.cache_store.async_delay_save(
                    lambda: {"time": time.time(), "catalog": out}, 2
                )
            return out

    async def restore(self, store):
        self.cache_store = store
        saved = await store.async_load()
        if not saved or not saved.get("catalog"):
            return
        out = saved["catalog"]
        self.records = {r["code"]: r for r in out["recordings"]}
        age = max(0, time.time() - saved["time"])
        self.cache = (time.monotonic() + 3600 - age, out)

    async def _fetch_catalog(self):
        people, recs, chapters = await asyncio.gather(
            self.pages("reciters"),
            self.pages("recitations"),
            self.get("/v4/surahs"),
        )
        names = {p["code"]: p.get("name_latin") or p["name"] for p in people}
        records = {
            r["code"]: dict(
                code=r["code"],
                name=names.get(r["reciter"]["code"]) or r["reciter"]["name"],
                arabic=r["reciter"]["name"],
                style=r.get("style") or "",
                reading=", ".join(w["code"].replace("_", " ") for w in r["riwayahs"]),
                numbers=r["coverage"]["surahs"],
            )
            for r in recs
            if CODE.fullmatch(r["code"])
        }
        out = {
            "recordings": list(records.values()),
            "chapters": [
                {
                    "n": s["number"],
                    "name": s["code"].replace("-", " ").title(),
                    "arabic": s["name"],
                }
                for s in chapters["data"]
            ],
        }
        if not records or len(out["chapters"]) != 114:
            raise ValueError("Incomplete MP3Quran catalogue")
        return out

    async def audio(self, code, n):
        filename(code, n)
        await self.catalog()
        if n not in self.records.get(code, {}).get("numbers", []):
            raise ValueError("Recording unavailable")
        row = (await self.get(f"/v4/recitations/{code}/surahs/{n}"))["data"]
        if row["surah"] != n:
            raise ValueError("Unexpected chapter")
        audio = row["files"]["original"]
        safe_url(audio["url"])
        return {**audio, "duration_ms": row.get("duration_ms")}

    def local(self, code, n):
        if not self.folder or self.folder.is_symlink():
            return False
        path = self.folder / filename(code, n)
        return not path.is_symlink() and path.is_file() and path.stat().st_size > 0

    def duration(self, code, n):
        """Read a local MP3 header in the executor when the decoder is available."""
        try:
            from mutagen.mp3 import MP3, error
        except ImportError:
            return 0
        try:
            if self.local(code, n):
                return MP3(self.folder / filename(code, n)).info.length
        except (error, OSError, ValueError):
            pass
        return 0

    def inventory(self):
        if not self.folder or self.folder.is_symlink() or not self.folder.is_dir():
            return {}
        codes = {code.replace("/", "-"): code for code in self.records}
        found = {}
        for path in self.folder.glob("*.mp3"):
            prefix, _, number = path.stem.rpartition("-")
            code = codes.get(prefix)
            if code and re.fullmatch(r"[0-9]{3}", number):
                n = int(number)
                if n in self.records[code]["numbers"] and self.local(code, n):
                    found.setdefault(code, []).append(n)
        return {code: sorted(nums) for code, nums in found.items()}

    def saved(self, code):
        if not self.folder or not code:
            return []
        return [n for n in range(1, 115) if self.local(code, n)]

    def save(self, code, n, audio):
        dest = self.folder / filename(code, n)
        if dest.is_symlink():
            raise ValueError("Invalid destination")
        if self.local(code, n):
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        if self.folder.is_symlink():
            raise ValueError("Please use a regular Quran folder")
        digest = hashlib.sha256()
        url = audio["url"]
        for _ in range(5):
            res = requests.get(
                safe_url(url), stream=True, allow_redirects=False, timeout=(10, 60)
            )
            if not res.is_redirect:
                break
            with res:
                url = urljoin(url, res.headers["Location"])
        else:
            raise ValueError("Too many audio redirects")
        with res:
            if res.status_code != 200:
                raise ValueError(f"Audio server returned HTTP {res.status_code}")
            size = audio.get("bytes") or int(res.headers.get("content-length", 0))
            if size + RESERVE > shutil.disk_usage(self.folder).free:
                raise ValueError("Insufficient free space")
            with tempfile.NamedTemporaryFile(
                dir=self.folder, suffix=".part", delete=False
            ) as tmp:
                path = Path(tmp.name)
            try:
                with path.open("wb") as f:
                    for chunk in res.iter_content(262144):
                        if not f.tell() and not (
                            chunk.startswith(b"ID3")
                            or (
                                len(chunk) > 1
                                and chunk[0] == 255
                                and chunk[1] & 224 == 224
                            )
                        ):
                            raise ValueError("Unexpected MP3 header")
                        if shutil.disk_usage(path).free < RESERVE + len(chunk):
                            raise ValueError("Insufficient free space")
                        digest.update(chunk)
                        f.write(chunk)
                    if f.tell() < 1024 or (size and size != f.tell()):
                        raise ValueError("Incomplete audio")
                if audio.get("sha256") and digest.hexdigest() != audio["sha256"]:
                    raise ValueError("Checksum mismatch")
                path.chmod(0o644)
                if not dest.exists():
                    os.replace(path, dest)
            finally:
                path.unlink(missing_ok=True)
