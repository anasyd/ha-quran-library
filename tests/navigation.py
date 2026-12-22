from pathlib import Path
from playwright.sync_api import sync_playwright

js = Path(__file__).resolve().parents[1] / "custom_components/quran_library/panel.js"
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 360, "height": 680})
    page.set_default_timeout(3000)
    page.add_script_tag(path=str(js))
    page.evaluate("""()=>{
 window.errors=[];window.played=0;window.pauses=0
 HTMLMediaElement.prototype.play=async function(){played++;this.dispatchEvent(new Event('playing'))}
 HTMLMediaElement.prototype.pause=function(){pauses++}
 window.h={states:{},callWS:async({action})=>{
 if(action==='catalog')return {chapters:[{n:1,name:'Fatiha',arabic:'a'}],recordings:[{code:'test/r1',name:'Test',arabic:'a',reading:'Hafs',numbers:[1]}]}
 if(action==='audio')return new Promise(r=>window.ready=r)
 if(action==='status')return {job:{},saved:[]}
 return {favourites:[],history:[]}}}
 window.mount=()=>{let q=document.createElement('quran-library-panel');document.body.append(q);q.hass=h;window.q=q}
 mount()
 }""")
    page.locator(".reader").click()
    page.locator(".row .accent").click()
    assert "Loading" in page.locator("#phase").inner_text()
    page.evaluate("ready({url:'data:audio/wav;base64,UklGRg=='})")
    assert page.evaluate("played===1")
    page.evaluate("window.old=pauses;q.remove();mount()")
    assert page.evaluate("old===pauses")
    assert "Fatiha" in page.locator("#now").inner_text()
    assert page.locator("#menu").count() == 0
    assert page.locator("footer").bounding_box()["y"] < 640
    print("navigation, loading, output bar and single menu passed")
    b.close()
