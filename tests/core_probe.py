"""Integration boundary checks in a disposable, isolated Home Assistant process."""

import asyncio
import tempfile
from homeassistant.core import HomeAssistant, Context, callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.components.media_player import MediaPlayerEntityFeature as F


async def probe():
    with tempfile.TemporaryDirectory() as tmp:
        hass = HomeAssistant(tmp)
        entity = "media_player.fixture"
        events = []
        calls = []

        @callback
        def changed(event):
            events.append(event.data["new_state"].state)

        cancel = async_track_state_change_event(hass, [entity], changed)

        async def record(call):
            calls.append((call.service, call.data["entity_id"], call.context.id))
            hass.states.async_set(
                entity, "playing", {"media_duration": 45, "media_position": 0}
            )

        hass.services.async_register("media_player", "play_media", record)
        ctx = Context()
        await hass.services.async_call(
            "media_player",
            "play_media",
            {
                "entity_id": entity,
                "media_content_id": "media-source://media_source/local/Quran/mock.mp3",
                "media_content_type": "music",
            },
            blocking=True,
            context=ctx,
        )
        hass.states.async_set(entity, "idle")
        await hass.async_block_till_done()
        assert events == ["playing", "idle"], events
        assert calls == [("play_media", entity, ctx.id)]
        cancel()
        state = {
            "revision": 1,
            "items": [{"code": "test/r1", "n": 1}],
            "index": 0,
            "position": 3,
            "outputs": [entity],
        }
        await Store(hass, 1, "quran_library.probe").async_save(state)
        assert await Store(hass, 1, "quran_library.probe").async_load() == state
        assert int(F.SEEK) == 2 and int(F.PLAY_MEDIA) == 512
        print(
            "HA Core service context, events, feature flags and Store round trip passed"
        )
        await hass.async_stop(force=True)


asyncio.run(probe())
