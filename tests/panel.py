"""Run with Playwright Chromium. Browser UI fixture with no hardware actions."""

from pathlib import Path
from playwright.sync_api import sync_playwright

js = Path(__file__).resolve().parents[1] / "custom_components/quran_library/panel.js"
with sync_playwright() as p:
    browser = p.chromium.launch()
    for width in [390, 1200]:
        page = browser.new_page(viewport={"width": width, "height": 820})
        page.add_script_tag(path=str(js))
        page.evaluate("""()=>{
          const panel = document.createElement('quran-library-panel');
          document.body.style.margin='0';
          document.body.appendChild(panel);
          window.calls=[]; const profile={favourites:[],history:[]};
          panel.hass={states:{'media_player.test':{entity_id:'media_player.test',attributes:{supported_features:512,friendly_name:'Living room'}}},
            callService:(...a)=>calls.push(a),callWS:async ({type,action,code,number})=>{
            if(type==='quran_library/player')throw {code:'unknown_command'};
            if(action==='profile')return profile;
            if(action==='favourite'){profile.favourites.push(code);return profile}
            if(action==='played'){profile.history.push({code,n:number,at:100});return profile}
            if(action==='clear'){profile.history=[];return profile}
            if(action==='catalog')return {downloads:true,recordings:[{code:'sample/r1',name:'Example Reader',arabic:'قارئ',reading:'Hafs',numbers:[1,2]},{code:'other/r1',name:'Other',arabic:'آخر',numbers:[1]}],chapters:[{n:1,name:'Fatihah',arabic:'الفاتحة'},{n:2,name:'Baqarah',arabic:'البقرة'}]};
            if(action==='audio')return {url:'https://cdn.mp3quran.net/sample.mp3'};
            if(action==='inventory')return {};
            if(action==='status')return {job:{},saved:[]};
            calls.push([action,code,number]);
          }};
        }""")
        page.locator("#find").fill("قارئ")
        page.locator(".heart").click()
        page.locator("#favs").click()
        assert page.locator(".reader").count() == 1
        page.locator(".reader").click()
        page.locator("#query").fill("Baqarah")
        assert page.locator(".row").count() == 1
        page.locator("#out").select_option("media_player.test")
        page.locator(".row .accent").click()
        page.locator(".row button").last.click()
        assert page.evaluate("calls[0][1]") == "play_media"
        assert page.evaluate("calls[1]") == ["save", "sample/r1", 2]
        assert page.locator("quran-library-panel").evaluate(
            "e=>e.scrollWidth<=e.clientWidth"
        )
        page.locator("#history").click()
        assert "Baqarah" in page.locator("#rows").inner_text()
        page.once("dialog", lambda d: d.accept())
        page.locator("#clear").click()
        assert page.locator(".row").count() == 0
        page.locator("#home").click()
        page.locator("#find").fill("Other")
        assert page.locator(".reader").count() == 1
        page.locator(".reader").click()
        assert page.locator(".row").count() == 1
        print(width, "passed")
    browser.close()
