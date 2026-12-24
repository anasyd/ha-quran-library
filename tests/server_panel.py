"""Exercise the real panel and dashboard card against a shared mock playback API."""

from copy import deepcopy
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


PANEL_JS = Path(__file__).resolve().parents[1] / "custom_components/quran_library/panel.js"
state = {
    "revision": 0,
    "status": "idle",
    "items": [],
    "index": 0,
    "outputs": [],
    "position": 0,
    "duration": 0,
    "mode": "continuous",
    "playlists": {},
    "groups": {},
    "error": None,
    "sleep_until": None,
    "repeat_count": 0,
    "stop_after": 0,
}
requests = []


def playback(message):
    action = message["action"]
    if action == "state":
        return deepcopy(state)
    requests.append(message)
    assert message["revision"] == state["revision"]
    if action == "start":
        state.update(
            {key: message[key] for key in ("items", "index", "position", "outputs")}
        )
        state.update(status="playing", duration=120, source=message["source"],
                     source_name=message.get("source_name"))
    elif action == "seek":
        state["position"] = message["position"]
    elif action == "pause":
        state["status"] = "paused"
    elif action == "resume":
        state["status"] = "playing"
    elif action == "stop":
        state["status"] = "stopped"
    elif action == "next":
        state.update(index=state["index"] + 1, position=0)
    elif action == "previous":
        state.update(index=state["index"] - 1, position=0)
    elif action == "transfer":
        state["outputs"] = message["outputs"]
    elif action == "playlist_save":
        state["playlists"][message["name"]] = message["items"]
    elif action == "playlist_rename":
        state["playlists"][message["new_name"]] = state["playlists"].pop(message["name"])
    elif action == "playlist_delete":
        del state["playlists"][message["name"]]
    elif action == "configure":
        state["mode"] = message["mode"]
    else:
        raise AssertionError(action)
    state["revision"] += 1
    return deepcopy(state)


def mount(browser, element):
    page = browser.new_page(viewport={"width": 1000, "height": 750})
    page.set_default_timeout(6000)
    page.expose_function("playback", playback)
    page.add_script_tag(path=str(PANEL_JS))
    page.evaluate(
        """element => {
        window.direct = [];
        const surface = document.createElement(element);
        if (element === "quran-resume-card") surface.setConfig({});
        document.body.append(surface);
        surface.hass = {
          user: {id: "test", is_admin: true},
          states: Object.fromEntries(["hall", "kitchen"].map((room) => {
            const id = "media_player." + room;
            return [id, {entity_id: id, state: "playing", attributes: {
              supported_features: 514, friendly_name: room
            }}];
          })),
          entities: {"media_player.hall": {platform: "music_assistant"}},
          callService: (...args) => direct.push(args),
          callWS: async (message) => {
            if (message.type === "quran_library/player") {
              if (message.action === "start" && window.holdStart)
                await new Promise(resolve => { window.releaseStart = resolve });
              return playback(message);
            }
            if (message.action === "catalog") return {
              downloads: true,
              chapters: [{n: 1, name: "One"}, {n: 2, name: "Two"},
                         {n: 3, name: "Three"}, {n: 67, name: "Mulk"}].map(chapter => ({...chapter, arabic: ""})),
              recordings: [{code: "reader", name: "Reader", numbers: [67, 2, 1, 3]}]
            };
            if (message.action === "inventory") return {reader: [67, 2]};
            if (message.action === "status") return {saved: [67, 2], job: {}};
            return {history: [], favourites: []};
          }
        };
    }""",
        element,
    )
    return page


with sync_playwright() as p:
    browser = p.chromium.launch()
    panel = mount(browser, "quran-library-panel")
    card = mount(browser, "quran-resume-card")

    panel.get_by_role("button", name="Choose speakers").click()
    box = panel.get_by_role("checkbox", name="hall").bounding_box()
    assert 16 <= box["width"] <= 24 and box["height"] == box["width"], box
    panel.get_by_role("checkbox", name="hall").check()
    panel.get_by_role("checkbox", name="kitchen").check()
    panel.get_by_role("button", name="Apply").click()
    panel.locator(".reader").click()
    panel.get_by_role("button", name="Play One · Reader").click()
    expect(card.locator("#now")).to_have_text("One · Reader")
    assert state["outputs"] == ["media_player.hall", "media_player.kitchen"]
    assert state["items"] == [{"code": "reader", "n": n} for n in (1, 2, 3, 67)]

    panel.get_by_role("button", name="Forward 15 seconds").click()
    expect(card.locator("#elapsed")).to_have_text("0:15")
    card.get_by_role("button", name="Pause").click()
    expect(panel.locator("#phase")).to_contain_text("Paused")
    panel.get_by_role("button", name="Next surah").click()
    expect(card.locator("#now")).to_have_text("Two · Reader")

    panel.get_by_role("button", name="Playback settings").click()
    panel.get_by_role("combobox", name="Playback mode").select_option("repeat_all")
    panel.get_by_role("button", name="Save settings").click()
    expect(panel.get_by_role("dialog")).to_have_count(0)
    assert state["mode"] == "repeat_all"
    panel.get_by_role("button", name="Choose speakers").click()
    panel.get_by_role("checkbox", name="kitchen").uncheck()
    panel.get_by_role("button", name="Apply").click()
    expect(card.locator("#phase")).not_to_contain_text("kitchen")
    assert state["outputs"] == ["media_player.hall"]

    panel.get_by_role("button", name="Add to playlist").last.click()
    panel.get_by_placeholder("New playlist").fill("Evening")
    panel.get_by_role("button", name="Create and add").click()
    panel.get_by_role("button", name="Playlists").click()
    expect(panel.locator("summary")).to_have_text("Evening · 1")
    panel.get_by_role("button", name="Rename playlist").click()
    panel.get_by_role("textbox", name="Playlist name").fill("Evening recitations")
    panel.get_by_role("button", name="Rename", exact=True).click()
    expect(panel.locator("summary")).to_have_text("Evening recitations · 1")

    second_panel = mount(browser, "quran-library-panel")
    second_panel.get_by_role("button", name="Playlists").click()
    expect(second_panel.locator("summary")).to_have_text("Evening recitations · 1")
    panel.once("dialog", lambda dialog: dialog.accept())
    panel.get_by_role("button", name="Delete playlist").click()
    expect(second_panel.locator("summary")).to_have_count(0)

    panel.locator("#home").click()
    panel.locator(".reader").click()
    panel.evaluate("window.holdStart = true")
    panel.locator('[data-track="reader:1"]').click()
    expect(panel.locator("#now")).to_have_text("One · Reader")
    expect(panel.locator(".row.current")).to_contain_text("One")
    busy = panel.locator('[data-track][aria-busy="true"]')
    expect(busy).to_have_attribute("data-track", "reader:1")
    assert busy.evaluate("b => getComputedStyle(b, '::after').animationName") == "spin"
    assert state["items"][state["index"]]["n"] == 2
    panel.evaluate("window.holdStart = false; window.releaseStart()")
    expect(busy).to_have_count(0)
    panel.locator('[data-track="reader:2"]').click()
    expect(panel.locator("#phase")).to_contain_text("Playing")
    panel.get_by_role("button", name="Playback settings").click()
    panel.get_by_role("combobox", name="Playback mode").select_option("continuous")
    panel.get_by_role("button", name="Save settings").click()
    expect(panel.get_by_role("dialog")).to_have_count(0)

    # Playing the same audio from a different list must replace the queue.
    # Downloads deliberately skip chapter three, even though the reciter offers it.
    panel.locator("#downloads").click()
    panel.locator('[data-track="reader:2"]').click()
    expect(panel.locator("#prev")).to_be_disabled()
    expect(panel.locator(".row.current")).to_contain_text("Two")
    assert state["source"] == "downloads" and "source_name" not in requests[-1]
    assert [x["n"] for x in state["items"]] == [2, 67]
    panel.locator("#next").click()
    expect(panel.locator("#now")).to_contain_text("Mulk")
    panel.locator("#prev").click()
    expect(panel.locator("#now")).to_contain_text("Two")

    panel.locator("#home").click()
    panel.locator(".reader").click()
    panel.locator("#query").fill("2")
    expect(panel.locator("[data-track]")).to_have_count(1)
    panel.locator('[data-track="reader:2"]').click()
    expect(panel.locator(".row.current")).to_contain_text("Two")
    assert state["source"] == "reciter" and "source_name" not in requests[-1]
    assert state["index"] == 1 and [x["n"] for x in state["items"]] == [1, 2, 3, 67]
    expect(card.locator("#now")).to_have_text("Two · Reader")
    card.wait_for_function("window.__quran030.server.revision === " + str(state["revision"]))
    card.locator("#prev").click()
    expect(panel.locator("#now")).to_contain_text("One")
    panel.locator("#next").click()
    expect(panel.locator("#now")).to_contain_text("Two")
    panel.locator("#next").click()
    expect(panel.locator("#now")).to_contain_text("Three")

    # Duplicate occurrences must keep their own index and playlist order.
    state["playlists"]["Custom"] = [{"code": "reader", "n": n} for n in (3, 1, 3, 2)]
    state["revision"] += 1
    panel.locator("#lists").click()
    expect(panel.locator("summary")).to_have_text("Custom · 4")
    panel.locator('[data-track="reader:3"]').last.click()
    expect(panel.locator(".row.current")).to_have_count(1)
    assert state["source"] == "playlist" and state["source_name"] == "Custom"
    assert state["index"] == 2 and state["items"] == state["playlists"]["Custom"]
    panel.locator("#prev").click()
    expect(panel.locator("#now")).to_contain_text("One")
    panel.locator("#next").click()
    expect(panel.locator("#now")).to_contain_text("Three")
    panel.locator("#next").click()
    expect(panel.locator("#now")).to_contain_text("Two")

    state.update(status="interrupted", revision=state["revision"]+1)
    expect(panel.locator("#phase")).to_contain_text("Playing outside Quran Library")
    expect(panel.locator("#timeline")).to_be_hidden()
    expect(panel.locator("#transport")).to_be_hidden()
    expect(panel.locator(".row.current")).to_have_count(0)
    assert panel.evaluate("direct") == card.evaluate("direct") == []
    assert {message["action"] for message in requests} >= {
        "start", "seek", "pause", "next", "transfer", "configure",
        "playlist_save", "playlist_rename", "playlist_delete",
    }
    print("Server playback, cross-client card, multi-output and playlists passed")
    browser.close()
