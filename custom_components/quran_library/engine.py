"""Server-owned speaker sessions. Never serialize media URLs or HA contexts."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
import math
import random
import time
from urllib.parse import urlsplit

ACTIVE = {"paused", "playing"}
MODES = {"continuous", "once", "repeat_one", "repeat_all", "shuffle"}


class EngineError(ValueError):
    """An actionable message that is safe to return to the caller."""


def empty():
    return dict(
        revision=0,
        status="idle",
        items=[],
        source="queue",
        source_name="",
        index=0,
        outputs=[],
        position=0.0,
        duration=0.0,
        mode="continuous",
        playlists={},
        error="",
        sleep_until=None,
        repeat_count=0,
        stop_after=0,
        groups={},
    )


def identity(value):
    if not value or not isinstance(value, str):
        return ""
    value = value.removeprefix("builtin://track/")
    path = urlsplit(value).path
    if "/Quran/" in path:
        return "/Quran/" + path.rsplit("/Quran/", 1)[1]
    return value.split("?")[0].split("#")[0]


@dataclass
class Session:
    data: dict = field(default_factory=empty)
    context: object = None
    stamp: float = 0
    generation: int = 0
    seen: bool = False
    expected: str = ""
    cancel: object = None
    alarm: object = None
    grace: float = 0
    detached: bool = True
    checkpoint: object = None
    idle_check: object = None
    settling_until: float = 0
    prior: dict = field(default_factory=dict)
    autoplay: dict = field(default_factory=dict)

    def position(self):
        pos = self.data["position"]
        if self.stamp and self.data["status"] == "playing":
            pos += max(0, time.monotonic() - self.stamp)
        return min(pos, self.data["duration"]) if self.data["duration"] else pos

    def snapshot(self):
        return {**deepcopy(self.data), "position": round(self.position(), 2)}

    def freeze(self):
        self.data["position"] = self.position()
        self.stamp = 0

    def cancel_idle(self):
        if self.idle_check:
            self.idle_check.cancel()
            self.idle_check = None

    def disconnect(self):
        self.cancel_idle()
        self.freeze()
        self.generation += 1
        self.detached = True
        self.seen = False
        if self.checkpoint:
            self.checkpoint.cancel()
            self.checkpoint = None
        if self.cancel:
            self.cancel()
        if self.alarm:
            self.alarm.cancel()
        self.cancel = self.alarm = None


class Engine:
    def __init__(self, lib, adapter, store):
        self.lib, self.adapter, self.store = lib, adapter, store
        self.sessions = {}
        self.lock = asyncio.Lock()
        self.closed = False

    async def restore(self):
        for key, data in (await self.store.async_load() or {}).items():
            d = {**empty(), **data, "sleep_until": None}
            if d["status"] in ACTIVE:
                d["status"] = "paused"
            self.sessions[key] = Session(d)

    def dump(self):
        return {
            key: s.snapshot() for key, s in self.sessions.items() if s.data["revision"]
        }

    def changed(self, s):
        s.data["revision"] += 1
        self.store.async_delay_save(self.dump, 1)

    async def close(self):
        async with self.lock:
            self.closed = True
            for s in self.sessions.values():
                s.disconnect()
                await self.adapter.release(s)
            await self.store.async_save(self.dump())

    async def tracks(self, items):
        if not items or len(items) > 500:
            raise EngineError("Select between 1 and 500 surahs.")
        await self.lib.catalog()
        result = []
        for t in items:
            code, n = t["code"], t["n"]
            if n not in self.lib.records.get(code, {}).get("numbers", []):
                raise EngineError("This recording is unavailable.")
            result.append({"code": code, "n": n})
        return result

    async def targets(self, s, ctx, outputs, feature="play_media"):
        if not outputs or len(outputs) > 12 or len(set(outputs)) != len(outputs):
            raise EngineError("Select 1 to 12 distinct speakers.")
        for other in self.sessions.values():
            if (
                other is not s
                and not other.detached
                and set(other.data["outputs"]).intersection(outputs)
            ):
                raise EngineError("Another session is using this speaker.")
        await self.adapter.check(ctx, outputs, feature)

    async def send(self, s, service, outputs=None, **fields):
        outputs = s.data["outputs"] if outputs is None else outputs
        if not outputs:
            return
        await self.targets(s, s.context, outputs, service)
        results = await asyncio.gather(
            *(self.adapter.call(s.context, x, service, **fields) for x in outputs),
            return_exceptions=True,
        )
        failed = [
            x for x, res in zip(outputs, results) if isinstance(res, BaseException)
        ]
        if failed:
            if service == "play_media":
                await asyncio.gather(
                    *(
                        self.adapter.call(s.context, x, "media_stop")
                        for x in outputs
                        if x not in failed
                    ),
                    return_exceptions=True,
                )
            raise EngineError("Speaker command failed on " + ", ".join(failed))

    def checkpoint(self, s):
        if self.closed or s.detached:
            return
        if s.data["status"] == "playing":
            self.store.async_delay_save(self.dump, 1)
        s.checkpoint = asyncio.get_running_loop().call_later(60, self.checkpoint, s)

    def arm(self, s):
        if s.alarm:
            s.alarm.cancel()
        if s.data["sleep_until"] and not s.detached:
            gen = s.generation
            s.alarm = asyncio.get_running_loop().call_later(
                max(0, s.data["sleep_until"] - time.time()),
                lambda: self.adapter.spawn(self.expire(s, gen)),
            )

    async def expire(self, s, gen):
        async with self.lock:
            if (
                self.closed
                or gen != s.generation
                or not s.data["sleep_until"]
                or s.data["sleep_until"] > time.time() + 0.1
            ):
                return
            try:
                await self.stop(s)
            except Exception:
                await self.adapter.release(s)
                self.fail(s, "Could not stop the speaker at sleep time.")
            self.changed(s)

    def fail(self, s, message):
        s.disconnect()
        s.data.update(status="error", error=message, sleep_until=None)

    async def stop(self, s, status="stopped"):
        if not s.detached:
            await self.send(s, "media_stop")
        s.disconnect()
        await self.adapter.release(s)
        s.data.update(status=status, position=0.0, sleep_until=None, error="")

    async def play(
        self, s, ctx, items, index, outputs, position=0, paused=False, *, origin=None
    ):
        if not 0 <= index < len(items):
            raise EngineError("Choose a valid surah.")
        await self.targets(s, ctx, outputs)
        if position:
            await self.targets(s, ctx, outputs, "media_seek")
        if paused:
            await self.targets(s, ctx, outputs, "media_pause")
        t = items[index]
        source, name = origin or (s.data["source"], s.data["source_name"])
        try:
            kwargs = {"local_only": True} if source == "downloads" else {}
            audio = await self.lib.playback(t["code"], t["n"], **kwargs)
        except Exception as exc:
            raise EngineError(
                "Recording unavailable. Check downloads or connectivity."
            ) from exc
        uri = audio.get("media_id") or audio["url"]
        duration = audio.get("duration") or 0
        if duration and position >= duration:
            raise EngineError("Position exceeds track length.")
        removed = (
            [x for x in s.data["outputs"] if x not in outputs] if not s.detached else []
        )
        if removed:
            await self.adapter.check(ctx, removed, "media_stop")
            await self.send(s, "media_stop", removed)
        s.disconnect()
        s.context = ctx
        s.prior = {}
        for entity in outputs:
            state = self.adapter.hass.states.get(entity)
            if state and self.adapter.is_ma(entity):
                s.prior[entity] = identity(state.attributes.get("media_content_id"))
        s.expected = identity(uri)
        s.detached = False
        s.data.update(
            source=source,
            source_name=name,
            items=items,
            index=index,
            outputs=outputs,
            position=position,
            duration=duration,
            status="paused" if paused else "playing",
            error="",
        )
        gen = s.generation
        started = False
        try:
            await self.adapter.release(s, outputs)
            await self.adapter.prepare(s, outputs)
            s.settling_until = time.monotonic() + 8
            s.cancel = self.adapter.watch(
                outputs, lambda event: self.adapter.spawn(self.observe(s, gen, event))
            )
            await self.send(
                s, "play_media", media_content_id=uri, media_content_type="music"
            )
            started = True
            if position:
                await self.adapter.ready(outputs)
                await self.send(s, "media_seek", seek_position=position)
                s.grace = time.monotonic() + 10
            else:
                s.grace = 0
            if paused:
                await self.send(s, "media_pause")
        except Exception:
            await self.adapter.release(s)
            if started:
                try:
                    await self.send(s, "media_stop")
                except Exception:
                    self.fail(s, "Check the speakers. Playback may still be active.")
                    self.changed(s)
                    raise
            self.fail(s, "Could not start the selected speakers.")
            self.changed(s)
            raise
        self.arm(s)
        self.checkpoint(s)
        try:
            await self.lib.listening.update(
                "household" if ctx.user_id is None else self.key(s),
                "played",
                t["code"],
                t["n"],
            )
        except Exception:
            s.data["error"] = "Could not save listening history."

    def key(self, s):
        return next(k for k, v in self.sessions.items() if v is s)

    async def observe(self, s, gen, event, *, pending=None):
        async with self.lock:
            if self.closed or gen != s.generation or s.detached:
                return
            entity, state, a = event
            d = s.data
            primary = d["outputs"][0] == entity
            actual = identity(a.get("media_content_id"))
            if pending is not None and s.idle_check is not pending:
                return
            if primary:
                s.cancel_idle()
            # MA can report the outgoing track while replacing its queue.
            if entity in s.prior and state in ACTIVE:
                if time.monotonic() < s.settling_until and (
                    (actual and actual != s.expected and actual == s.prior[entity])
                    or (state == "paused" and d["status"] == "playing")
                ):
                    return
                s.prior.pop(entity, None)
            if state in {"unavailable", "unknown"} or (
                state == "playing" and actual and actual != s.expected
            ):
                s.disconnect()
                await self.adapter.release(s)
                d.update(
                    status="interrupted",
                    error="Output unavailable or another track took over.",
                    sleep_until=None,
                )
                self.changed(s)
                return
            if not primary:
                return
            if state in ACTIVE:
                before = d["status"]
                now = time.monotonic()
                s.freeze()
                s.seen = True
                d["status"] = state
                if state == "playing":
                    s.stamp = now
                if a.get("media_duration"):
                    d["duration"] = a["media_duration"]
                pos = a.get("media_position")
                if isinstance(pos, (float, int)) and (
                    now > s.grace or abs(pos - d["position"]) < 2
                ):
                    d["position"] = max(0, pos)
                if state != before:
                    self.changed(s)
                return
            if not s.seen or state not in {"idle", "off", "standby"}:
                return
            remaining = d["duration"] - s.position()
            natural = (
                state == "idle"
                and d["status"] == "playing"
                and d["duration"] > 0
                and remaining <= min(2, d["duration"] * 0.08)
            )
            # A queue replacement briefly plays, goes idle, then plays again.
            # Keep ownership until idle persists. A newer event invalidates this check.
            if (
                state == "idle"
                and not natural
                and pending is None
                and self.adapter.is_ma(entity)
            ):
                delay = 4 if time.monotonic() < s.settling_until else 1
                handle = asyncio.get_running_loop().call_later(
                    delay,
                    lambda: self.adapter.spawn(
                        self.observe(s, gen, event, pending=handle)
                    ),
                )
                s.idle_check = handle
                return
            s.disconnect()
            if not natural:
                await self.adapter.release(s)
                d.update(
                    status="interrupted",
                    error="Playback ended before a confirmed finish.",
                    sleep_until=None,
                )
            else:
                try:
                    await self.advance(s)
                except Exception:
                    await self.adapter.release(s)
                    self.fail(s, "Could not start the next surah.")
            self.changed(s)

    async def advance(self, s):
        d = s.data
        i = d["index"]
        if d["stop_after"]:
            d["stop_after"] -= 1
            if not d["stop_after"]:
                return await self.stop(s, "finished")
        if d["repeat_count"]:
            d["repeat_count"] -= 1
        elif d["mode"] == "once":
            return await self.stop(s, "finished")
        elif d["mode"] != "repeat_one":
            i += 1
            if i == len(d["items"]):
                if d["mode"] != "repeat_all":
                    return await self.stop(s, "finished")
                i = 0
        await self.play(s, s.context, d["items"], i, d["outputs"])

    async def transport_for_output(
        self,
        entity_id,
        action,
        context,
        *,
        satellite_id=None,
        position=None,
        offset=None,
    ):
        replies = {
            "seek": "Playback position changed.",
            "next": "Playing the next surah.",
            "previous": "Playing the previous surah.",
            "pause": "Paused.",
            "resume": "Resumed.",
            "stop": "Stopped.",
        }
        for key, session in self.sessions.items():
            data = session.data
            if (
                session.detached
                or data["status"] not in ACTIVE
                or entity_id not in data["outputs"]
            ):
                continue
            revision = data["revision"]
            if action not in replies or await self.adapter.owner(context) != key:
                return "Use the Quran Library player to control this session."
            try:
                msg = {"action": action, "revision": revision}
                if action == "seek":
                    if (position is None) == (offset is None):
                        return "Specify a playback position or a time to skip."
                    msg["position"] = (
                        position
                        if offset is None
                        else max(0, session.position() + offset)
                    )
                await self.request(key, context, msg)
            except EngineError as exc:
                return str(exc)
            return replies[action]
        return None

    async def request(self, user, context, msg):
        async with self.lock:
            if self.closed:
                raise EngineError("Playback is unloading.")
            s = self.sessions.setdefault(user, Session())
            d = s.data
            action = msg["action"]
            if action == "state":
                return dict(s.snapshot(), detached=s.detached)
            if msg.get("revision") != d["revision"]:
                raise EngineError("Playback changed. Refresh and try again.")
            if action.startswith("playlist_") or action.startswith("group_"):
                name = msg.get("name", "").strip()
                if not name or len(name) > 80:
                    raise EngineError("Enter a name.")
                group = action.startswith("group_")
                lists = d["groups" if group else "playlists"]
                if action.endswith("_save"):
                    if len(lists) >= 100 and name not in lists:
                        raise EngineError("Collection limit reached.")
                    if group:
                        outputs = msg.get("outputs", [])
                        await self.targets(s, context, outputs)
                        lists[name] = outputs
                    else:
                        lists[name] = await self.tracks(msg.get("items"))
                elif name not in lists:
                    raise EngineError("Name not found.")
                elif action.endswith("_delete"):
                    del lists[name]
                else:
                    new = msg.get("new_name", "").strip()
                    if not new or new in lists:
                        raise EngineError("Choose an unused name.")
                    lists[new] = lists.pop(name)
            elif action == "start":
                items = await self.tracks(msg.get("items"))
                i = msg.get("index", 0)
                source = msg.get("source", "queue")
                name = msg.get("source_name", "") if source == "playlist" else ""
                if source == "reciter" and 0 <= i < len(items):
                    current = items[i]
                    code = current["code"]
                    numbers = sorted(set(self.lib.records[code]["numbers"]))
                    items = [{"code": code, "n": n} for n in numbers]
                    i = numbers.index(current["n"])
                mode = msg.get("mode", "continuous")
                if mode == "shuffle" and 0 <= i < len(items):
                    first = items.pop(i)
                    random.shuffle(items)
                    items.insert(0, first)
                    i = 0
                await self.play(
                    s,
                    context,
                    items,
                    i,
                    msg.get("outputs", []),
                    msg.get("position", 0),
                    origin=(source, name),
                )
                d.update(
                    mode=mode,
                    stop_after=msg.get("stop_after", 0),
                    repeat_count=msg.get("repeat_count", 0),
                )
            elif action == "configure":
                for key in ("mode", "stop_after", "repeat_count"):
                    if key in msg:
                        d[key] = msg[key]
                if "sleep_minutes" in msg:
                    d["sleep_until"] = (
                        time.time() + 60 * msg["sleep_minutes"]
                        if msg["sleep_minutes"]
                        else None
                    )
                    self.arm(s)
            else:
                if not d["items"]:
                    raise EngineError("Select a surah first.")
                s.context = context
                if action == "stop":
                    await self.stop(s)
                elif action == "resume" and s.detached:
                    await self.play(
                        s,
                        context,
                        d["items"],
                        d["index"],
                        d["outputs"],
                        0
                        if d["duration"] and d["position"] >= d["duration"] - 0.25
                        else d["position"],
                    )
                elif action in ("next", "previous"):
                    index = d["index"] + (1 if action == "next" else -1)
                    if d["mode"] == "repeat_all":
                        index %= len(d["items"])
                    elif not 0 <= index < len(d["items"]):
                        raise EngineError(
                            "Already at the first surah."
                            if index < 0
                            else "Already at the last surah."
                        )
                    await self.play(
                        s,
                        context,
                        d["items"],
                        index,
                        d["outputs"],
                    )
                elif action == "transfer":
                    await self.play(
                        s,
                        context,
                        d["items"],
                        d["index"],
                        msg.get("outputs", []),
                        s.position(),
                        d["status"] == "paused",
                    )
                elif s.detached:
                    raise EngineError("Resume playback first.")
                elif action == "seek":
                    pos = msg.get("position", -1)
                    if (
                        not math.isfinite(pos)
                        or pos < 0
                        or (d["duration"] and pos >= d["duration"])
                    ):
                        raise EngineError("Invalid seek position.")
                    await self.send(s, "media_seek", seek_position=pos)
                    d["position"] = pos
                    s.grace = time.monotonic() + 10
                    s.stamp = time.monotonic() if d["status"] == "playing" else 0
                elif action == "pause":
                    await self.send(s, "media_pause")
                    s.freeze()
                    d["status"] = "paused"
                elif action == "resume":
                    await self.send(s, "media_play")
                    s.stamp = time.monotonic()
                    d["status"] = "playing"
                elif action == "volume":
                    if "volume" not in msg or not 0 <= msg["volume"] <= 1:
                        raise EngineError("Select a valid volume.")
                    await self.send(s, "volume_set", volume_level=msg["volume"])
                else:
                    raise EngineError("Unknown playback action.")
            self.changed(s)
            return dict(s.snapshot(), detached=s.detached)
