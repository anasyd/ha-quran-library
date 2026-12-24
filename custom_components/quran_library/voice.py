"""Native Home Assistant Assist intents for Quran Library."""

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.const import (
    ATTR_SUPPORTED_FEATURES,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry,
    device_registry,
    entity_registry,
    intent,
)
from homeassistant.core import callback

from .listening import ReciterPrompt

PLAY = "QuranLibraryPlay"
TRANSPORT = "QuranLibraryTransport"
DATA_HANDLERS = "quran_library.assist_handlers"
TRANSPORT_SPEECH = {
    "pause": "Quran playback paused.",
    "resume": "Quran playback resumed.",
    "stop": "Quran playback stopped.",
    "next": "Moved to the next surah.",
    "previous": "Moved to the previous surah.",
}


def _name(value):
    return " ".join(value.casefold().split()).removeprefix("the ")


class QuranIntent(intent.IntentHandler):
    """Validate the Assist caller and dispatch to the library."""

    def __init__(self, intent_type):
        self.intent_type = intent_type
        self.lib = None
        slot_schema = {vol.Optional("target"): str}
        if intent_type == PLAY:
            slot_schema.update(
                {vol.Required("chapter"): str, vol.Optional("reciter"): str}
            )
        else:
            slot_schema[vol.Required("quran_action")] = vol.In(TRANSPORT_SPEECH)

        self.validate_slots = vol.Schema(slot_schema, extra=vol.ALLOW_EXTRA)

    async def async_handle(self, request):
        response = request.create_response()
        try:
            speech = await self._dispatch(request)
        except vol.Invalid:
            speech = "Please repeat the Quran playback request."
        except (ValueError, HomeAssistantError) as exc:
            speech = str(exc)
        response.async_set_speech(speech)
        return response

    async def _dispatch(self, request):
        lib = self.lib
        if lib is None:
            return "Quran Library is unavailable."
        slots = self.validate_slots(
            {name: slot.get("value") for name, slot in request.slots.items()}
        )
        target = slots.get("target")
        user_id = request.context.user_id
        user = await request.hass.auth.async_get_user(user_id) if user_id else None
        if not user or not user.is_active:
            return "Use an authenticated Assist session to control Quran playback."
        if self.lib is not lib:
            return "Quran Library is unavailable."
        profile = "household" if user.is_admin else user.id

        if self.intent_type == PLAY:
            player = _resolve_player(request, lib, user, target)
            title = slots["chapter"]
            artist = slots.get("reciter")
            result = await lib.voice(title, artist, player, request.context)
            if isinstance(result, ReciterPrompt):
                return f"{result} Repeat the request with the surah and reciter."
            if result is None:
                return "Please give the surah name or number and the reciter."
            return result

        session = await lib.engine.request(
            profile, request.context, {"action": "state"}
        )
        outputs = session["outputs"]
        if not outputs or not all(
            user.permissions.check_entity(output, POLICY_CONTROL) for output in outputs
        ):
            return "There is no Quran playback you can control."
        if target or request.device_id:
            player = _resolve_player(request, lib, user, target)
            if player not in outputs:
                return "Quran playback is on a different speaker."
        action = slots["quran_action"]
        result = await lib.engine.request(
            profile,
            request.context,
            {"action": action, "revision": session["revision"]},
        )
        return result.get("error") or TRANSPORT_SPEECH[action]


def _resolve_player(request, lib, user, target):
    hass = request.hass
    areas = area_registry.async_get(hass)
    devices = device_registry.async_get(hass)
    entities = entity_registry.async_get(hass)
    defaults = getattr(lib, "voice_targets", {})
    configured = set(defaults.values())
    default = getattr(lib, "voice_default", None)
    if default:
        configured.add(default)

    candidates = {}
    for state in hass.states.async_all("media_player"):
        player = state.entity_id
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            continue
        features = state.attributes.get(ATTR_SUPPORTED_FEATURES, 0)
        if not features & MediaPlayerEntityFeature.PLAY_MEDIA:
            continue
        if not user.permissions.check_entity(player, POLICY_CONTROL):
            continue
        if player not in configured and not async_should_expose(
            hass, "conversation", player
        ):
            continue
        entity = entities.async_get(player)
        device = (
            devices.async_get(entity.device_id) if entity and entity.device_id else None
        )
        area_id = (entity.area_id if entity else None) or (
            device.area_id if device else None
        )
        names = {player, state.name}
        if entity:
            names.update(entity.aliases)
        candidates[player] = (area_id, {_name(name) for name in names})

    if target:
        query = _name(target)
        matching_areas = [
            area.id
            for area in areas.async_list_areas()
            if query in {_name(name) for name in (area.name, *area.aliases)}
        ]
        matching_players = {
            player for player, (_, names) in candidates.items() if query in names
        }
        if len(matching_areas) > 1:
            raise ValueError("Please give a unique room or speaker name.")
        if matching_areas:
            matching_players.update(
                _area_players(candidates, defaults, matching_areas[0])
            )
        return _one_player(matching_players)

    device = devices.async_get(request.device_id) if request.device_id else None
    if device and device.area_id:
        return _one_player(_area_players(candidates, defaults, device.area_id))
    return _one_player({default} if default in candidates else set())


def _area_players(candidates, defaults, area_id):
    players = {player for player, (area, _) in candidates.items() if area == area_id}
    if area_id in defaults:
        preferred = defaults[area_id]
        players.intersection_update({preferred})
    return players


def _one_player(players):
    if len(players) == 1:
        return next(iter(players))
    if players:
        raise ValueError(
            "Several speakers match. Repeat the request with a speaker name."
        )
    raise ValueError(
        "Which speaker should I use? Repeat the request with an available speaker name."
    )


async def register(hass, lib):
    """Attach one loaded library to HA's persistent intent handlers."""
    handlers = hass.data.get(DATA_HANDLERS)
    if handlers is None:
        handlers = [QuranIntent(PLAY), QuranIntent(TRANSPORT)]
        for handler in handlers:
            intent.async_register(hass, handler)
        hass.data[DATA_HANDLERS] = handlers
    for handler in handlers:
        handler.lib = lib

    @callback
    def cleanup():
        for handler in handlers:
            if handler.lib is lib:
                handler.lib = None

    return cleanup
