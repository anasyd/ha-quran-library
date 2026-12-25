"""Simulate delayed HA command registration and permanent failures."""
from pathlib import Path
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_page()
    p.add_script_tag(path=str(Path(__file__).resolve().parents[1]/"custom_components/quran_library/panel.js"))
    p.evaluate("""()=>{
      window.counts={};window.fail=false;
      window.card=document.createElement('quran-resume-card');
      document.body.append(card);
      card.hass={states:{},connection:{},callWS:async ({action})=>{
        counts[action]=(counts[action]||0)+1;
        if(fail||counts[action]===1) throw {code:'unknown_command',message:'Unknown command.'};
        if(action==='catalog')return {recordings:[],chapters:[]};
        return {history:[],favourites:[]}
      }}
    }""")
    p.wait_for_function("card.data && !card.loading",timeout=4000)
    assert p.evaluate("counts.catalog===2 && counts.profile===2")
    assert p.locator("#msg").inner_text()==""
    p.evaluate("()=>{fail=true;card.start()}")
    p.locator("#reload").wait_for(state="visible",timeout=12000)
    assert p.evaluate("counts.catalog===7")
    p.evaluate("()=>card.req('save').catch(()=>{})")
    assert p.evaluate("counts.save===1")
    p.evaluate("()=>{fail=false}")
    p.locator("#reload").click()
    p.wait_for_function("!card.loading")
    assert p.locator("#msg").inner_text()==""
    print("Reconnect checks passed")
