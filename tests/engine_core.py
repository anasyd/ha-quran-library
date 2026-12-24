"""HA integration, with simulated outputs and no network access."""

import asyncio
import tempfile
from homeassistant.components import websocket_api
from custom_components.quran_library.player import player_command
from unittest.mock import Mock
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from homeassistant.core import HomeAssistant, Context
from homeassistant.helpers.storage import Store
from custom_components.quran_library.engine import Engine, EngineError
from custom_components.quran_library.player import Speakers
from custom_components.quran_library.listening import Listening


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        h = HomeAssistant(tmp)
        ctx = Context(user_id="owner")
        a, b = "media_player.hall", "media_player.kitchen"
        user = SimpleNamespace(
            is_admin=False,
            is_active=True,
            id="owner",
            permissions=SimpleNamespace(check_entity=lambda eid, _: eid in (a, b)),
        )
        h.auth = SimpleNamespace(async_get_user=AsyncMock(return_value=user))

        def state(e, status, **data):
            h.states.async_set(
                e, status, dict(supported_features=65535, media_duration=45, **data)
            )

        state(a, "idle")
        state(b, "idle")
        calls = []

        async def record(call):
            assert call.context.user_id == "owner"
            e = call.data["entity_id"]
            calls.append((e, call.service, call.data.get("media_content_id")))
            if call.service == "play_media":
                state(
                    e,
                    "playing",
                    media_position=0,
                    media_content_id=call.data["media_content_id"],
                )
            elif call.service == "media_stop":
                state(e, "idle")
            elif call.service == "media_pause":
                state(e, "paused")
            elif call.service == "media_play":
                state(e, "playing")

        for action in (
            "play_media",
            "media_play",
            "media_pause",
            "media_stop",
            "media_seek",
            "volume_set",
        ):
            h.services.async_register("media_player", action, record)
        lib = SimpleNamespace(
            records={"demo/r1": {"numbers": [1, 2, 3]}},
            catalog=AsyncMock(),
            playback=AsyncMock(
                side_effect=lambda c, n: dict(
                    media_id=f"media-source://media_source/local/Quran/sample-{n}.mp3"
                )
            ),
            listening=Listening(Store(h, 1, "history"), {}),
        )

        def create():
            return Engine(lib, Speakers(h), Store(h, 1, "sessions"))

        engine = create()
        await engine.restore()

        lib.engine = engine
        h.data["quran_library"] = lib
        websocket_api.async_register_command(h, player_command)
        connection = SimpleNamespace(
            user=user, context=lambda msg: ctx, send_result=Mock(), send_error=Mock()
        )
        msg = {"type": "quran_library/player", "id": 1, "action": "state"}
        handler, schema = h.data["websocket_api"][msg["type"]]
        handler(h, connection, schema(msg))
        await h.async_block_till_done()
        assert connection.send_result.call_args.args[1]["revision"] == 0

        async def req(action="state", **kw):
            snapshot = await engine.request("owner", ctx, dict(action="state"))
            out = await engine.request(
                "owner", ctx, dict(action=action, revision=snapshot["revision"], **kw)
            )
            await h.async_block_till_done()
            return out

        async def rejected(action, **kw):
            try:
                await req(action, **kw)
            except EngineError:
                return
            raise AssertionError("unexpected success " + action)

        items = [dict(code="demo/r1", n=i) for i in (1, 2, 3)]
        await rejected("start", items=items, outputs=[a, "media_player.denied"])
        assert not calls
        await req("playlist_save", name="Daily", items=items)
        await req("playlist_rename", name="Daily", new_name="Morning")
        await req("group_save", name="Home", outputs=[a, b])
        switch = "switch.test_autoplay"
        h.states.async_set(switch, "on")
        engine.adapter.autoplay_switch = lambda target: switch if target == a else None
        user.permissions.check_entity = lambda entity, _: entity in (a, b, switch)

        async def change(call):
            assert (
                call.context.user_id == ctx.user_id and call.data["entity_id"] == switch
            )
            h.states.async_set(switch, call.service.removeprefix("turn_"))

        for action in ("turn_off", "turn_on"):
            h.services.async_register("switch", action, change)
        await req("start", items=items, outputs=[a, b])
        assert h.states.is_state(switch, "off")
        assert len(calls) == 2
        # The MA queue can emit playing -> idle -> playing on startup.
        with patch.object(engine.adapter, "is_ma", return_value=True):
            state(a, "idle")
            await h.async_block_till_done()
            assert (await req())["status"] == "playing"
            pending = engine.sessions["owner"].idle_check
            assert pending and h.states.is_state(switch, "off")
            state(a, "playing", media_position=0)
            await h.async_block_till_done()
            assert pending.cancelled() and not (await req())["detached"]
        handler(
            h, connection, schema({**msg, "id": 2, "action": "stop", "revision": 0})
        )
        await h.async_block_till_done()
        assert connection.send_error.call_args.args[1] == "playback_error"
        try:
            await engine.request(
                "another",
                ctx,
                dict(action="start", revision=0, outputs=[a], items=items),
            )
        except EngineError as err:
            assert "Another session" in str(err)
        else:
            raise AssertionError("Stole another session")
        await req("pause")
        await req("resume")
        await req("seek", position=44)
        state(a, "idle")
        await h.async_block_till_done()
        assert (await req())["index"] == 1, calls
        assert h.states.is_state(switch, "off")
        assert len([c for c in calls if c[2] and "sample-2" in c[2]]) == 2
        state(a, "idle")
        await h.async_block_till_done()
        assert (await req())["status"] == "interrupted"
        assert h.states.is_state(switch, "on")
        await req("start", items=items, outputs=[a], mode="once")
        state(a, "playing", media_position=44)
        state(a, "idle")
        await h.async_block_till_done()
        assert (await req())["status"] == "finished"
        await req("start", items=items, outputs=[a])
        state(a, "playing", media_content_id="other.mp3")
        await h.async_block_till_done()
        assert (await req())["status"] == "interrupted"
        await req("start", items=items, outputs=[b])
        await req("seek", position=12)
        await req("pause")
        await engine.close()
        before = len(calls)
        engine = create()
        await engine.restore()
        snap = await req()
        assert (
            snap["status"] == "paused"
            and 12 <= snap["position"] < 13
            and len(calls) == before
        ), snap
        assert snap["playlists"]["Morning"] == items and snap["groups"]["Home"] == [
            a,
            b,
        ]
        await req("resume")
        await req("stop")
        assert (await req())["status"] == "stopped"
        await req("start", items=items, outputs=[a], stop_after=2, repeat_count=1)
        for expected in ["playing", "finished"]:
            state(a, "playing", media_position=44)
            state(a, "idle")
            await h.async_block_till_done()
            snap = await req()
            assert snap["index"] == 0 and snap["status"] == expected, snap
        await req("start", items=items, outputs=[a])
        h.states.async_set(b, "idle", {"supported_features": 512})
        await req("seek", position=8)
        await rejected("transfer", outputs=[b])
        assert (await req())["outputs"] == [a]
        await req("configure", sleep_minutes=1)
        session = engine.sessions["owner"]
        session.data["sleep_until"] = 1
        await engine.expire(session, session.generation)
        assert (await req())["status"] == "stopped" and session.checkpoint is None
        state(b, "idle")
        schema(
            {
                **msg,
                "action": "start",
                "source": "reciter",
                "items": [items[1]],
                "outputs": [a],
            }
        )
        snap = await req("start", source="reciter", items=[items[1]], outputs=[a])
        assert snap["items"] == items and snap["index"] == 1
        assert "changed" in await engine.transport_for_output(a, "seek", ctx, offset=10)
        assert 10 <= (await req())["position"] < 12
        await engine.transport_for_output(a, "seek", ctx, offset=-20)
        assert (await req())["position"] < 1
        assert "Invalid" in await engine.transport_for_output(
            a, "seek", ctx, position=200
        )
        assert await engine.transport_for_output(b, "next", ctx) is None
        assert "Library" in await engine.transport_for_output(a, "next", Context())
        assert "previous" in await engine.transport_for_output(a, "previous", ctx)
        assert calls[-1][2].endswith("sample-1.mp3")
        await rejected("previous")
        await req("next")
        await req("next")
        assert calls[-1][2].endswith("sample-3.mp3")
        await rejected("next")
        sequence = [items[2], items[0], items[2]]
        await req(
            "start",
            source="playlist",
            source_name="Custom",
            items=sequence,
            outputs=[a],
        )
        snap = await req("next")
        assert (
            snap["source_name"] == "Custom"
            and snap["index"] == 1
            and snap["items"] == sequence
        )
        orig = lib.playback
        lib.playback = AsyncMock(return_value={"media_id": "sample-1.mp3"})
        await req("start", source="downloads", items=items[::2], outputs=[a])
        lib.playback.side_effect = ValueError("file gone")
        await rejected("next")
        lib.playback.assert_awaited_with("demo/r1", 3, local_only=True)
        assert (await req())["index"] == 0
        lib.playback = orig
        await req("stop")
        original = engine.adapter.call

        async def failed(ctx, entity, service, **fields):
            if entity == b and service == "play_media":
                raise RuntimeError("offline")
            await original(ctx, entity, service, **fields)

        engine.adapter.call = failed
        await rejected("start", items=items, outputs=[a, b])
        assert calls[-1][:2] == (a, "media_stop")
        assert (await req())["status"] == "error"
        await engine.close()
        await h.async_stop(force=True)
        print(
            "HA Core permissions, sessions, group, queue, early stop, takeover, resume and persistence passed"
        )


with patch(
    "custom_components.quran_library.player.er.async_get",
    return_value=SimpleNamespace(async_get=lambda e: None),
):
    asyncio.run(main())
