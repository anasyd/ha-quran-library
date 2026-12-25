"""Authenticated Home Assistant panel for MP3Quran."""

import logging
from datetime import timedelta
from urllib.parse import quote
from homeassistant.components.http.auth import async_sign_path
from pathlib import Path
import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .engine import Engine
from .voice import register as register_voice
from .player import Speakers, player_command, profile as player_profile
from .catalog import Library, filename
from .listening import Listening, ReciterRequired, ReciterPrompt, pick
from homeassistant.helpers.storage import Store

DOMAIN = "quran_library"
PATH = "quran-library"
JS = "/quran-library-assets/panel.js"
_LOGGER = logging.getLogger(__name__)


async def async_setup(hass, config):
    await hass.http.async_register_static_paths(
        [StaticPathConfig(JS, str(Path(__file__).with_name("panel.js")), False)]
    )
    websocket_api.async_register_command(hass, command)
    websocket_api.async_register_command(hass, player_command)
    return True


async def async_setup_entry(hass, entry):
    key = entry.data.get("directory")
    root = hass.config.media_dirs.get(key) if key else None
    lib = Library(async_get_clientsession(hass), Path(root) / "Quran" if root else None)
    await lib.restore(Store(hass, 1, DOMAIN + ".catalog"))
    store = Store(hass, 1, DOMAIN + ".listening")
    lib.listening = Listening(store, await store.async_load())

    async def playback(code, number, browser=False, *, local_only=False):
        await lib.catalog()
        if number not in lib.records.get(code, {}).get("numbers", []):
            raise ValueError("Unknown recording")
        if await hass.async_add_executor_job(lib.local, code, number):
            path = f"{quote(key, safe='')}/Quran/{filename(code, number)}"
            result = {"media_id": "media-source://media_source/" + path, "local": True}
            if not browser:
                result["duration"] = await hass.async_add_executor_job(
                    lib.duration, code, number
                )
            if browser:
                result["url"] = async_sign_path(
                    hass, "/media/" + path, timedelta(hours=6)
                )
            return result
        if local_only:
            raise ValueError("Download missing")
        audio = await lib.audio(code, number)
        return {
            "url": audio["url"],
            "duration": (audio.get("duration_ms") or 0) / 1000,
            "local": False,
        }

    lib.playback = playback
    lib.engine = Engine(lib, Speakers(hass), Store(hass, 1, DOMAIN + ".sessions"))
    await lib.engine.restore()

    async def voice(title, artist, player, context, *, explicit=True):
        user = (
            await hass.auth.async_get_user(context.user_id) if context.user_id else None
        )
        if not user:
            return "A signed-in user is required."
        owner = player_profile(user)
        profile = lib.listening.get(owner)
        if not artist and not (profile["favourites"] or profile["history"]):
            return None
        try:
            chosen = pick(
                await lib.catalog(), profile, title, artist, explicit=explicit
            )
        except ReciterRequired as exc:
            return ReciterPrompt(str(exc))
        except ValueError as exc:
            return str(exc)
        if not chosen:
            return None
        r, chapter = chosen
        state = await lib.engine.request(owner, context, {"action": "state"})
        items = [{"code": r["code"], "n": n} for n in sorted(r["numbers"])]
        await lib.engine.request(
            owner,
            context,
            {
                "action": "start",
                "source": "reciter",
                "revision": state["revision"],
                "items": items,
                "index": sorted(r["numbers"]).index(chapter["n"]),
                "outputs": [player],
            },
        )
        return f"Playing Surah {chapter['name']} by {r['name']}."

    lib.voice = voice
    await panel_custom.async_register_panel(
        hass,
        PATH,
        "quran-library-panel",
        sidebar_title="Quran Library",
        sidebar_icon="mdi:book-open-page-variant",
        module_url=JS + "?v=0.4.0b2-reconnect1",
    )
    lib.remove_voice = await register_voice(hass, lib)
    hass.data[DOMAIN] = lib
    return True


async def async_unload_entry(hass, entry):
    lib = hass.data.pop(DOMAIN)
    lib.progress["stop"] = True
    lib.remove_voice()
    await lib.engine.close()
    frontend.async_remove_panel(hass, PATH)
    return True


async def download(hass, lib, code, numbers):
    job = lib.progress
    try:
        saved = await hass.async_add_executor_job(lib.saved, code)
        for n in numbers:
            if job.get("stop"):
                break
            job["current"] = n
            if n not in saved:
                audio = await lib.audio(code, n)
                await hass.async_add_executor_job(lib.save, code, n, audio)
            job["done"] += 1
    except Exception as exc:
        _LOGGER.exception("Download failed for %s chapter %s", code, job.get("current"))
        job["error"] = (
            str(exc)
            if isinstance(exc, ValueError)
            else "Download failed. Check the Home Assistant log."
        )
    finally:
        job["active"] = False


@websocket_api.websocket_command(
    {
        vol.Required("type"): "quran_library/request",
        vol.Required("action"): vol.In(
            [
                "catalog",
                "refresh",
                "inventory",
                "audio",
                "status",
                "save",
                "stop",
                "favourite",
                "unfavourite",
                "played",
                "clear",
                "profile",
            ]
        ),
        vol.Optional("local_only"): bool,
        vol.Optional("code", default=""): str,
        vol.Optional("number", default=0): vol.All(int, vol.Range(min=0, max=114)),
    }
)
@websocket_api.async_response
async def command(hass, connection, msg):
    lib = hass.data.get(DOMAIN)
    if lib is None:
        connection.send_error(
            msg["id"], "not_loaded", "Quran Library is not configured."
        )
        return
    action = msg["action"]
    code = msg["code"]
    n = msg["number"]
    admin = connection.user.is_admin
    try:
        user = "household" if admin else connection.user.id
        if action == "profile":
            result = lib.listening.get(user)
        elif action in ("favourite", "unfavourite", "clear", "played"):
            if action != "clear":
                await lib.catalog()
                if code not in lib.records or (
                    action == "played" and n not in lib.records[code]["numbers"]
                ):
                    raise ValueError("Unknown recording")
            result = await lib.listening.update(user, action, code, n)
        elif action == "inventory":
            await lib.catalog()
            result = await hass.async_add_executor_job(lib.inventory)
        elif action in ("catalog", "refresh"):
            result = {
                **await lib.catalog(refresh=action == "refresh" and admin),
                "downloads": bool(admin and lib.folder),
                "stale": lib.stale,
            }
        elif action == "audio":
            result = await lib.playback(
                code, n, browser=True, local_only=msg.get("local_only", False)
            )
        elif action == "status":
            result = {
                "job": dict(lib.progress) if admin else {},
                "saved": await hass.async_add_executor_job(lib.saved, code),
            }
        elif not admin or not lib.folder:
            connection.send_error(
                msg["id"],
                "unauthorized",
                "Server downloads require admin access and a media folder.",
            )
            return
        elif action == "stop":
            lib.progress["stop"] = True
            result = {}
        else:
            await lib.catalog()
            numbers = lib.records.get(code, {}).get("numbers", [])
            if not numbers or (n and n not in numbers):
                raise ValueError("Recording unavailable")
            if lib.progress.get("active"):
                raise ValueError("Another download is running.")
            numbers = [n] if n else numbers
            lib.progress = {
                "active": True,
                "code": code,
                "total": len(numbers),
                "done": 0,
            }
            lib.task = hass.async_create_background_task(
                download(hass, lib, code, numbers), "Quran Library download"
            )
            result = dict(lib.progress)
    except Exception as exc:
        _LOGGER.exception("MP3Quran request failed")
        connection.send_error(
            msg["id"],
            "request_failed",
            str(exc)
            if isinstance(exc, ValueError)
            else "Could not reach MP3Quran. Please try again.",
        )
        return
    connection.send_result(msg["id"], result)
