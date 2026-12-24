"""Authenticated HA speaker adapter and panel API."""

import asyncio
import math
from datetime import datetime, timezone
import logging
import voluptuous as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components import websocket_api
from homeassistant.components.media_player import MediaPlayerEntityFeature as Feature
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from .engine import MODES, EngineError

_LOGGER = logging.getLogger(__name__)
FLAGS = {
    "media_seek": Feature.SEEK,
    "play_media": Feature.PLAY_MEDIA,
    "media_pause": Feature.PAUSE,
    "media_play": Feature.PLAY,
    "volume_set": Feature.VOLUME_SET,
}


class Speakers:
    def __init__(self, hass):
        self.hass = hass

    async def check(self, context, targets, action):
        if context.user_id is None:
            raise EngineError("Sign in to control speakers.")
        user = await self.hass.auth.async_get_user(context.user_id)
        if not user or not user.is_active:
            raise EngineError("Inactive account.")
        for entity in targets:
            if not entity.startswith(
                "media_player."
            ) or not user.permissions.check_entity(entity, POLICY_CONTROL):
                raise EngineError("You cannot control that speaker.")
            state = self.hass.states.get(entity)
            if not state or state.state in ("unknown", "unavailable"):
                if action == "media_stop":
                    continue
                raise EngineError("Speaker unavailable.")
            if (
                action in FLAGS
                and not state.attributes.get("supported_features", 0) & FLAGS[action]
            ):
                raise EngineError(f"{entity} does not support {action}.")

    def is_ma(self, entity):
        entry = er.async_get(self.hass).async_get(entity)
        return bool(entry and entry.platform == "music_assistant")

    async def owner(self, context):
        if context.user_id:
            user = await self.hass.auth.async_get_user(context.user_id)
            if user and user.is_active:
                return profile(user)
        return None

    def autoplay_switch(self, player):
        registry = er.async_get(self.hass)
        entry = registry.async_get(player)
        if not entry or entry.platform != "music_assistant" or not entry.device_id:
            return None
        return next(
            (
                e.entity_id
                for e in er.async_entries_for_device(registry, entry.device_id)
                if e.platform == "music_assistant"
                and e.domain == "switch"
                and e.unique_id.endswith("_queue_autoplay")
            ),
            None,
        )

    async def set_autoplay(self, ctx, entity, enabled):
        if ctx.user_id is None:
            raise EngineError("Sign in to adjust Autoplay.")
        user = await self.hass.auth.async_get_user(ctx.user_id)
        if (
            not user
            or not user.is_active
            or not user.permissions.check_entity(entity, POLICY_CONTROL)
        ):
            raise EngineError(
                "Turn off Music Assistant Autoplay for this speaker first."
            )
        async with asyncio.timeout(6):
            await self.hass.services.async_call(
                "switch",
                "turn_on" if enabled else "turn_off",
                {"entity_id": entity},
                context=ctx,
                blocking=True,
            )
            while not self.hass.states.is_state(entity, "on" if enabled else "off"):
                await asyncio.sleep(0.1)

    async def prepare(self, s, outputs):
        for player in outputs:
            switch = self.autoplay_switch(player)
            if switch and self.hass.states.is_state(switch, "on"):
                await self.set_autoplay(s.context, switch, False)
                s.autoplay[player] = (switch, s.context)

    async def release(self, s, keep=()):
        for player in list(s.autoplay):
            if player in keep:
                continue
            switch, ctx = s.autoplay.pop(player)
            if self.hass.states.is_state(switch, "off"):
                try:
                    await self.set_autoplay(ctx, switch, True)
                except Exception:
                    _LOGGER.warning("Could not restore %s after playback", switch)

    async def call(self, ctx, entity, service, **fields):
        if service == "play_media":
            entry = er.async_get(self.hass).async_get(entity)
            if entry and entry.platform == "music_assistant":
                fields["enqueue"] = "replace"
        async with asyncio.timeout(15):
            await self.hass.services.async_call(
                "media_player",
                service,
                {"entity_id": entity, **fields},
                context=ctx,
                blocking=True,
            )

    async def ready(self, outputs):
        async with asyncio.timeout(8):
            while not all(self.hass.states.is_state(x, "playing") for x in outputs):
                await asyncio.sleep(0.15)

    def watch(self, outputs, receive):
        @callback
        def changed(event):
            state = event.data["new_state"]
            attributes = state.attributes if state else {}
            updated = attributes.get("media_position_updated_at")
            position = attributes.get("media_position")
            if (
                state
                and state.state == "playing"
                and isinstance(updated, datetime)
                and updated.tzinfo
                and isinstance(position, (float, int))
            ):
                elapsed = max(0, (datetime.now(timezone.utc) - updated).total_seconds())
                attributes = {**attributes, "media_position": position + elapsed}
            receive(
                (
                    event.data["entity_id"],
                    state.state if state else "unavailable",
                    attributes,
                )
            )

        return async_track_state_change_event(self.hass, outputs, changed)

    def spawn(self, coro):
        self.hass.async_create_task(coro)


def profile(user):
    return "household" if user.is_admin else user.id


def bounded(limit):
    return vol.All(int, vol.Range(min=0, max=limit))


def seconds(value):
    if (
        type(value) not in (float, int)
        or not math.isfinite(value)
        or not 0 <= value <= 86400
    ):
        raise vol.Invalid("Invalid time")
    return value


@websocket_api.websocket_command(
    {
        vol.Required("type"): "quran_library/player",
        vol.Required("action"): vol.In(
            "state start pause resume stop previous next seek configure transfer volume playlist_save playlist_delete playlist_rename group_save group_delete group_rename".split()
        ),
        vol.Optional("items"): vol.All(
            [
                {
                    vol.Required("code"): vol.All(str, vol.Length(max=150)),
                    vol.Required("n"): vol.All(int, vol.Range(min=1, max=114)),
                }
            ],
            vol.Length(max=500),
        ),
        vol.Optional("outputs"): vol.All([cv.entity_id], vol.Length(max=12)),
        vol.Optional("revision"): vol.All(int, vol.Range(min=0)),
        vol.Optional("position"): seconds,
        vol.Optional("source"): vol.In(["reciter", "downloads", "playlist"]),
        vol.Optional("source_name"): vol.All(str, vol.Length(max=80)),
        vol.Optional("index"): bounded(499),
        vol.Optional("mode"): vol.In(sorted(MODES)),
        vol.Optional("sleep_minutes"): bounded(1440),
        vol.Optional("repeat_count"): bounded(500),
        vol.Optional("stop_after"): bounded(500),
        vol.Optional("volume"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1)),
        vol.Optional("name"): vol.All(str, vol.Length(max=80)),
        vol.Optional("new_name"): vol.All(str, vol.Length(max=80)),
    }
)
@websocket_api.async_response
async def player_command(hass, connection, msg):
    try:
        lib = hass.data.get("quran_library")
        if not lib:
            raise EngineError("Library unavailable.")
        result = await lib.engine.request(
            profile(connection.user), connection.context(msg), msg
        )
    except EngineError as exc:
        connection.send_error(msg["id"], "playback_error", str(exc))
    except Exception:
        _LOGGER.exception("Speaker command failed")
        connection.send_error(
            msg["id"], "playback_failed", "Playback failed. Check the output."
        )
    else:
        connection.send_result(msg["id"], result)
