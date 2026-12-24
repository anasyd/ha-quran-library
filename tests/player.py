from pathlib import Path
from playwright.sync_api import sync_playwright

js = Path(__file__).resolve().parents[1] / "custom_components/quran_library/panel.js"
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 375, "height": 720})
    page.set_default_timeout(3500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(
        "http://fixture.test/**",
        lambda route: route.fulfill(
            body="<body style='margin:0'></body>", content_type="text/html"
        ),
    )
    page.goto("http://fixture.test/")

    def mount():
        page.add_script_tag(path=str(js))
        page.evaluate("""()=>{
  const a=window.__quran030.audio; Object.defineProperty(a,"src",{set(v){this.dataset.url=v}}); a.getAttribute=(key)=>key==="src"?a.dataset.url:null;a.removeAttribute=()=>delete a.dataset.url;a.load=()=>{};
  HTMLMediaElement.prototype.play=async function(){this.dispatchEvent(new Event('playing'))}
  HTMLMediaElement.prototype.pause=function(){this.dispatchEvent(new Event('pause'))}
  Object.defineProperty(HTMLMediaElement.prototype,'duration',{get(){return 340}})
  Object.defineProperty(HTMLMediaElement.prototype,'currentTime',{get(){return this.pos||0},set(t){this.pos=t}})
  window.calls=[];window.scans=0;
  window.h={user:{id:'test',is_admin:true},states:{'media_player.test':{entity_id:'media_player.test',state:'playing',attributes:{supported_features:514,friendly_name:'Test',media_content_id:'builtin://track/http://ha/media/local/Quran/A-r1-001.mp3?authSig=notstored',media_position:55,media_duration:340}}},callService:async(...args)=>calls.push(args),callWS:async({action})=>{
   if(action==='catalog')return {downloads:true,chapters:[{n:1,name:'One',arabic:'a'},{n:2,name:'Two',arabic:'b'}],recordings:Array.from('ABCDEFGHIJKLMNOPQRSTUVWXYZ').map(c=>({code:c+'/r1',name:c,arabic:'x',numbers:[1,2]}))}
   if(action==='inventory'){scans++;return {'A/r1':[1]}}
   if(action==='audio' && window.holdAudio)await new Promise(resolve=>{window.releaseAudio=resolve});
   if(action==='audio')return {url:'/media/local/Quran/A-r1-001.mp3?authSig=TEST',local:true,media_id:'media-source://media_source/local/Quran/A-r1-001.mp3'}
   if(action==='status')return {saved:[1],job:{}}
   return {history:[],favourites:[]}
  }};
  window.q=document.createElement('quran-library-panel');document.body.append(q);q.hass=h;
  }""")

    mount()
    loc = page.locator
    assert loc("aside").evaluate("e=>e.scrollHeight<=e.clientHeight+1")
    loc("#downloads").click()
    assert "One" in loc("#rows").inner_text()
    loc("#lists").click()
    loc("#downloads").click()
    assert (
        page.evaluate("scans===1")
        and loc("#downloads ha-icon, #lists ha-icon").count() == 2
    )
    loc("#home").click()
    loc(".reader").first.click()
    loc(".row .plus").first.click()
    loc("dialog input").fill("Daily")
    loc("dialog .active").click()
    loc(".row .accent").first.click()
    assert loc(".current .accent ha-icon").get_attribute("icon") == "mdi:pause"
    # Same surah, distinct queue ownership. The single-item downloads and
    # playlist must not silently toggle the reciter or each other.
    for tab, source in [("#downloads", "downloads"), ("#lists", "playlist")]:
        loc(tab).click()
        loc(".row .accent").first.click()
        assert page.evaluate("player.source") == source
        assert page.evaluate("player.phase") == "Playing"
        assert loc("#next").is_disabled()
    assert page.evaluate("player.source_name") == "Daily"
    loc("#home").click()
    loc(".reader").first.click()
    loc(".row .accent").first.click()
    assert page.evaluate("player.source") == "reciter"
    loc("#next").click()
    assert "Two" in loc("#now").inner_text()
    page.evaluate("window.holdAudio = true")
    loc(".row .accent").first.click()
    assert loc(".current .accent").get_attribute("data-track") == "A/r1:1"
    busy = loc('[data-track][aria-busy="true"]')
    assert busy.count() == 1
    assert busy.evaluate("b => getComputedStyle(b, '::after').animationName") == "spin"
    page.evaluate("window.holdAudio=false; window.releaseAudio()")
    assert busy.count() == 0
    loc("#next").click()
    loc("#prev").click()
    loc("#fwd").click()
    assert page.evaluate("player.pos") == 15
    loc("#out").select_option("media_player.test")
    assert page.evaluate(
        "calls[0][2].media_content_id.startsWith('media-source://')&&calls[1][2].seek_position===15"
    )
    page.evaluate("q.hass=h")
    assert loc("#seek").input_value() == "15"
    page.evaluate("h.states['media_player.test'].attributes.media_position=15;q.hass=h")
    assert page.evaluate("!player.pending")
    page.evaluate("q.seek(55);q.hass=h")
    assert loc("#seek").input_value() == "55"
    page.evaluate("h.states['media_player.test'].attributes.media_position=55;q.hass=h")
    page.reload()
    mount()
    assert "Playing" in loc("#phase").inner_text()
    assert page.evaluate(
        "!calls.length && !JSON.stringify(localStorage).includes('authSig')"
    )
    page.evaluate(
        "h.states['media_player.direct']={entity_id:'media_player.direct',state:'idle',attributes:{friendly_name:'Direct',supported_features:512}};q.hass=h"
    )
    page.once("dialog", lambda d: d.dismiss())
    loc("#out").select_option("media_player.direct")
    assert page.evaluate("!calls.length && player.out==='media_player.test'")
    loc("#out").select_option("")
    assert page.evaluate("calls[0][1]==='media_stop'")
    page.reload()
    mount()
    assert "One" in loc("#now").inner_text()
    assert page.evaluate(
        "player.pos===55 && !JSON.stringify(localStorage).includes('authSig')"
    )
    loc("#lists").click()
    assert "Daily" in loc("#rows").inner_text()
    page.evaluate(
        """()=>{q.remove();const c=document.createElement('quran-resume-card');c.setConfig({});document.body.append(c);c.hass=h}"""
    )
    loc("#toggle").click()
    assert "Playing" in loc("#phase").inner_text()
    loc("#library").click()
    assert "reciter=A%2Fr1" in page.url
    page.evaluate(
        """()=>{document.querySelector('quran-resume-card').remove();document.body.append(q);q.hass=h}"""
    )
    assert loc(".current .accent").get_attribute("aria-current") == "true"
    assert page.evaluate("q.rec.code==='A/r1'")
    page.evaluate("""async()=>{
 h.entities={'media_player.test':{platform:'music_assistant'}};
 const old=h.callWS;h.callWS=async m=>m.action==='audio'&&m.number===2?{url:'https://server/002.mp3'}:old(m);
 calls.length=0;await q.begin(player.queue[0],player.queue,0,'media_player.test')
 }""")
    page.wait_for_function("calls.length===2")
    assert page.evaluate("calls.map(c=>c[2].enqueue)") == ["replace", "add"]
    page.evaluate(
        """()=>{h.states['media_player.test'].attributes.media_content_id='builtin://track/https://server/002.mp3';q.hass=h}"""
    )
    assert "Two" in loc("#now").inner_text() and "Two" in loc(".current").inner_text()
    page.evaluate("""async()=>{
 h.entities={};h.states['media_player.test'].attributes.media_content_id=null;
 calls.length=0;await q.begin(player.queue[0],player.queue,0,'media_player.test');
 h.states['media_player.test'].state='idle';q.hass=h
 }""")
    assert page.evaluate("calls.length===1")
    page.evaluate("""()=>{
 const x=h.states['media_player.test'];x.state='playing';x.attributes.media_position=339;q.hass=h;
 x.state='idle';q.hass=h
 }""")
    page.wait_for_function("calls.length===2")
    assert page.evaluate("calls[1][2].media_content_id==='https://server/002.mp3'")
    assert not errors, errors
    print("offline inventory, row, queue, transfer, resume, playlist, card passed")
    b.close()
