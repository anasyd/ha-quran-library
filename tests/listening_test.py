import asyncio
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components/quran_library")
)
from listening import Listening, pick


async def check():
    recs = [
        dict(name=n, code=c + "/r1", arabic="", numbers=[36])
        for n, c in (("Abdulbasit Abdulsamad", "abdulbasit"), ("Other", "other"))
    ]
    data = dict(recordings=recs, chapters=[dict(n=36, name="Yasin", arabic="يس")])
    store = AsyncMock()
    lib = Listening(store, None)
    assert pick(data, lib.get("a"), "Yaseen") is None
    p = await lib.update("a", "played", "abdulbasit/r1", 2)
    p["history"][0]["at"] = int(time.time()) - 172800
    lib = Listening(store, store.async_save.call_args.args[0])
    assert pick(data, lib.get("a"), "Yaseen")[0] == recs[0]
    p = await lib.update("a", "favourite", "other/r1")
    for q in ["Ya Seen", "Yasin", "يس", "036", "36"]:
        assert pick(data, p, q)[0] == recs[1]
    assert pick(data, p, "Yaseen", "Abdul Basit")[0] == recs[0]
    assert pick(data, p, "Yasi")[0] == recs[1]
    assert pick(data, p, "Yasi", explicit=False) is None
    assert pick(data, p, "Yas") is None
    assert pick(data, p, "Yasin", explicit=False)[0] == recs[1]
    ambiguous = dict(
        data, chapters=data["chapters"] + [dict(n=37, name="Yasim", arabic="")]
    )
    try:
        pick(ambiguous, p, "Yasi")
    except ValueError as exc:
        assert "Yasim" in str(exc) and "Yasin" in str(exc)
    else:
        raise AssertionError("Ambiguous request auto-played")
    for typo in ("Yasin", "Yasi", "Yasni", "Yassin", "Yasen", "Yasn", "Yaseen"):
        assert pick(data, p, typo)[0] == recs[1]
    assert pick(data, p, "Yesterday") is None
    assert not lib.get("b")["history"]
    p = await lib.update("a", "favourite", "abdulbasit/r1")
    assert pick(data, p, "Yaseen")[0] == recs[0]
    p = await lib.update("a", "clear")
    try:
        pick(data, p, "Yaseen")
    except ValueError as e:
        assert "Which favourite" in str(e)
    else:
        raise AssertionError()
    for n in range(101):
        p = await lib.update("a", "played", "other/r1", n + 1)
    assert len(p["history"]) == 100 and p["history"][0]["n"] == 101
    print("Listening checks passed")


if __name__ == "__main__":
    asyncio.run(check())
