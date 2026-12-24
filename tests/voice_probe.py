"""Check HA intent context and speech without a configured HA instance.

Run with the Home Assistant container's Python, piping this file to stdin.
"""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent

INTENT = "QuranLibraryProbe"


class QuranProbe(intent.IntentHandler):
    """Capture the input passed through Home Assistant's intent dispatcher."""

    intent_type = INTENT

    async def async_handle(self, request):
        assert request.context.user_id == "probe-user"
        assert request.device_id == "probe-satellite"
        assert request.language == "en"
        assert request.slots["chapter"]["value"] == "Yasin"
        response = request.create_response()
        response.async_set_speech("Quran intent reached.")
        return response


async def check():
    with TemporaryDirectory() as directory:
        hass = HomeAssistant(str(Path(directory)))
        intent.async_register(hass, QuranProbe())
        response = await intent.async_handle(
            hass,
            platform="conversation",
            intent_type=INTENT,
            slots={"chapter": {"value": "Yasin"}},
            text_input="Play surah Yasin",
            context=Context(user_id="probe-user"),
            language="en",
            device_id="probe-satellite",
        )
        assert (
            response.as_dict()["speech"]["plain"]["speech"] == "Quran intent reached."
        )
        print("Native HA intent context, slots, and speech passed")


if __name__ == "__main__":
    asyncio.run(check())
