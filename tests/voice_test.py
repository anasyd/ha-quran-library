"""Exercise the production Assist handlers with HA's intent dispatcher."""

import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

if sys.argv[1:] == ["--bundle"]:
    base = Path(__file__).resolve().parents[1] / "custom_components/quran_library"
    sources = {name: (base / name).read_text() for name in ("voice.py", "listening.py")}
    sentences = base.parents[1] / "custom_sentences/en/quran_library.yaml"
    print("import sys, tempfile, runpy")
    print("from pathlib import Path")
    print("with tempfile.TemporaryDirectory() as directory:")
    print("    root = Path(directory)")
    print("    pkg = root / 'quran_voice_probe'")
    print("    pkg.mkdir()")
    print("    (pkg / '__init__.py').touch()")
    for name, source in sources.items():
        print(f"    (pkg / {name!r}).write_text({source!r})")
    print(f"    (root / 'test.py').write_text({Path(__file__).read_text()!r})")
    print(f"    (root / 'sentences.yaml').write_text({sentences.read_text()!r})")
    print("    sys.path.insert(0, str(root))")
    print("    runpy.run_path(str(root / 'test.py'), run_name='__main__')")
    sys.exit(0)

from homeassistant.auth.permissions.const import POLICY_CONTROL  # noqa: E402
from homeassistant.components.media_player import MediaPlayerEntityFeature  # noqa: E402
from homeassistant.core import Context, HomeAssistant  # noqa: E402
from homeassistant.helpers import intent  # noqa: E402
from hassil import Intents, recognize  # noqa: E402
import yaml  # noqa: E402

from quran_voice_probe.voice import PLAY, TRANSPORT, register  # noqa: E402


async def check():
    with TemporaryDirectory() as directory:
        hass = HomeAssistant(str(Path(directory)))
        hass.data["device_registry"] = SimpleNamespace(async_get=lambda _: None)
        hass.data["entity_registry"] = SimpleNamespace(
            async_get=lambda _: SimpleNamespace(
                area_id="kitchen", device_id=None, aliases=()
            )
        )
        hass.data["area_registry"] = SimpleNamespace(
            async_list_areas=lambda: [
                SimpleNamespace(id="kitchen", name="Kitchen", aliases=())
            ]
        )
        user = SimpleNamespace(
            id="user",
            is_active=True,
            is_admin=False,
            permissions=SimpleNamespace(
                check_entity=lambda entity, policy: (
                    entity == "media_player.kitchen" and policy == POLICY_CONTROL
                )
            ),
        )
        hass.auth = SimpleNamespace(async_get_user=AsyncMock(return_value=user))
        hass.states.async_set(
            "media_player.kitchen",
            "idle",
            {"supported_features": MediaPlayerEntityFeature.PLAY_MEDIA},
        )
        lib = SimpleNamespace(
            voice_default="media_player.kitchen",
            voice=AsyncMock(return_value="Playing Surah Yasin."),
            engine=SimpleNamespace(
                request=AsyncMock(
                    side_effect=[
                        {"outputs": ["media_player.kitchen"], "revision": 1},
                        {"error": None},
                    ]
                )
            ),
        )
        cleanup = await register(hass, lib)
        context = Context(user_id="user")

        async def say(kind, caller, **slots):
            result = await intent.async_handle(
                hass,
                platform="conversation",
                intent_type=kind,
                slots={name: {"value": value} for name, value in slots.items()},
                context=caller,
                language="en",
            )
            return result.as_dict()["speech"]["plain"]["speech"]

        assert await say(PLAY, context, chapter="Yasin") == "Playing Surah Yasin."
        lib.voice.assert_awaited_once_with(
            "Yasin", None, "media_player.kitchen", context
        )
        assert (
            await say(TRANSPORT, context, quran_action="next")
            == "Moved to the next surah."
        )
        lib.engine.request.assert_awaited_with(
            "user", context, {"action": "next", "revision": 1}
        )
        assert "authenticated" in await say(PLAY, Context(), chapter="Yasin")
        assert "Which speaker" in await say(
            PLAY, context, chapter="Yasin", target="garage"
        )
        assert (
            await say(
                PLAY, context, chapter="Yasin", reciter="Mishary", target="the kitchen"
            )
            == "Playing Surah Yasin."
        )
        lib.voice.assert_awaited_with(
            "Yasin", "Mishary", "media_player.kitchen", context
        )
        cleanup()
        assert "unavailable" in await say(PLAY, context, chapter="Yasin")
        print("Quran native intent dispatch, speaker validation and unload passed")


if __name__ == "__main__":
    sentences = Intents.from_dict(
        yaml.safe_load(Path(__file__).with_name("sentences.yaml").read_text())
    )
    example = recognize("play surah Yasin by Mishary in the kitchen", sentences)
    assert example.intent.name == PLAY
    assert {key: entity.value.strip() for key, entity in example.entities.items()} == {
        "chapter": "Yasin",
        "reciter": "Mishary",
        "target": "the kitchen",
    }
    assert recognize("pause Quran playback", sentences).intent.name == TRANSPORT
    assert recognize("play music", sentences) is None
    asyncio.run(check())
