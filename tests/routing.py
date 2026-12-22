"""Check automatic output selection without playing media."""

from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page()
    page.add_script_tag(
        path=str(
            Path(__file__).resolve().parents[1]
            / "custom_components/quran_library/panel.js"
        )
    )
    page.evaluate("""()=>{
    const q=window.q=document.createElement('quran-library-panel');
    q.started=true;
    const h=window.h={states:{},entities:{}};
    window.add=(id,platform,state='idle')=>{
      const entity_id='media_player.'+id;
      h.entities[entity_id]={platform};
      h.states[entity_id]={entity_id,state,attributes:{friendly_name:id,supported_features:512}};
      q.hass=h
    };
    add('hall_speaker','esphome');
    }""")
    assert page.evaluate("player.out") == "media_player.hall_speaker"
    page.evaluate("add('hall','music_assistant')")
    assert page.evaluate("player.out") == "media_player.hall"
    page.evaluate("add('office','music_assistant')")
    assert page.evaluate("player.out") == ""
    page.evaluate(
        "q.transfer('media_player.hall');add('hall','music_assistant','unavailable')"
    )
    assert page.evaluate("player.out") == "media_player.hall_speaker"
    page.evaluate("add('hall','music_assistant')")
    assert page.evaluate("player.out") == "media_player.hall"
    page.evaluate("q.transfer('');q.hass=h")
    assert page.evaluate("player.out") == ""
    print("Single, multiple, fallback and browser routing passed")
    b.close()
