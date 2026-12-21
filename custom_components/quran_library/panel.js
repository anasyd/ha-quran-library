const norm = s => s.normalize("NFKD").toLowerCase().replace(/[\p{M}\s'’\-_.]/gu,"");
const el = (tag,text,cls) => {
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(cls) node.className=cls;
  return node;
};
class QuranPanel extends HTMLElement {
  constructor(){
    super();
    this.attachShadow({mode:"open"});
    this.shadowRoot.innerHTML=`
    <style>
    :host{display:block;height:100%;overflow:auto;background:var(--primary-background-color,#f5f6f5);color:var(--primary-text-color,#172922);font:15px/1.45 system-ui}
    *{box-sizing:border-box}header{display:flex;align-items:center;gap:14px;padding:10px 16px;background:var(--app-header-background-color,#12594f);color:var(--app-header-text-color,white);font-size:19px}
    main{max-width:1060px;margin:auto;padding:24px 20px 80px}h1{font-size:26px;margin:0 0 5px}h2{font-size:17px;margin:0}small,#count,footer{color:var(--secondary-text-color,#52645d);font-size:13px}
    article{background:var(--card-background-color,white);border:1px solid var(--divider-color,#dde5de);border-radius:16px;padding:20px;margin:16px 0}
    .row,.tools,.fields{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.fields{align-items:end}label{font-size:13px;font-weight:600;flex:1 1 210px;min-width:0}
    input,select,button{font:inherit;color:inherit;border:1px solid var(--divider-color,#cbdad5);background:var(--card-background-color,white);border-radius:10px;padding:10px;min-height:42px}
    input,select{width:100%;margin-top:5px;font-size:16px;font-weight:400}button{cursor:pointer;font-size:14px;font-weight:600}button:disabled{opacity:.55;cursor:default}
    .accent{background:#146759;color:white;border-color:#146759}button:hover{filter:brightness(.92)}#menu{background:none;border:none;color:inherit;font-size:22px;padding:0 8px}
    .grow{flex:1;min-width:120px}.row{padding:14px 0;border-top:1px solid var(--divider-color,#dde5de)}.row:first-child{border:0}
    .num{color:var(--secondary-text-color,#47645b);font-variant-numeric:tabular-nums;font-size:13px}
    .arabic{font:23px/1.6 serif;margin-inline:8px}.tools{margin:14px 0}#msg,#job{overflow-wrap:anywhere}#msg:empty,#job:empty,[hidden]{display:none!important}audio{width:100%;margin-top:10px}a{color:inherit}footer{margin:20px 0}
    @media(max-width:600px){main{padding:14px 10px 70px}article{padding:14px}.row{gap:7px}.row .tools{width:100%;margin:2px 0}.row button{flex:1}.arabic{font-size:21px}h1{font-size:22px}}
    </style>
    <header><button id="menu" aria-label="Toggle sidebar">☰</button>Quran Library</header>
    <main>
    <article>
      <h1>Find a reciter</h1><span id="count">Loading MP3Quran…</span>
      <div class="fields tools"><label>Search reciters<input id="find" type="search" placeholder="Name in English or Arabic" dir="auto"></label>
      <label style="flex-grow:2">Recitation<select id="rec"></select></label></div>
      <label>Play on<select id="out"><option value="">This browser</option></select></label>
      <div id="now" role="status"></div><audio controls hidden></audio>
      <div class="tools"><button id="all" hidden>Save full recitation</button><button id="stop" hidden>Stop after this surah</button><button id="reload" hidden>Retry</button></div>
      <div id="job" role="status"></div><div id="msg" role="alert"></div>
    </article>
    <article><h2 id="who"></h2><div class="tools"><label>Find a surah<input type="search" id="query" placeholder="Name or number" dir="auto"></label></div>
    <div id="rows"></div></article>
    <footer>Recordings from <a href="https://mp3quran.net/" target="_blank" rel="noopener noreferrer">MP3Quran.net</a>. Save stores files on Home Assistant. Playback streams from MP3Quran.</footer>
    </main>`;
    this.$=s=>this.shadowRoot.querySelector(s);
    const $=this.$;
    $("#menu").onclick=()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}));
    $("#find").oninput=()=>this.filter();
    $("#rec").onchange=()=>this.select();
    $("#query").oninput=()=>this.draw();
    $("#reload").onclick=()=>this.start();
    $("#all").onclick=()=>{if(this.rec && confirm("Save all "+this.rec.numbers.length+" available surahs by "+this.rec.name+" to Home Assistant? This can use several GB."))this.save(0)};
    $("#stop").onclick=()=>this.run(async()=>{await this.req("stop");await this.status()});
  }
  set hass(hass){
    this.h=hass;
    const players=Object.values(hass.states).filter(x=>x.entity_id.startsWith("media_player.")&&x.state!=="unavailable"&&(x.attributes.supported_features&512));
    const sig=JSON.stringify(players.map(x=>[x.entity_id,x.attributes.friendly_name]));
    if(sig!==this.sig){
      this.sig=sig;
      const out=this.$("#out"), old=out.value;
      out.replaceChildren(new Option("This browser",""),...players.map(x=>new Option(x.attributes.friendly_name||x.entity_id,x.entity_id)));
      if(players.some(x=>x.entity_id===old))out.value=old;
    }
    if(!this.started)this.start();
  }
  connectedCallback(){if(this.rec)this.run(()=>this.status())}
  disconnectedCallback(){clearTimeout(this.timer);this.$("audio").pause()}
  req(action,code=this.rec?.code,number=0){return this.h.callWS({type:"quran_library/request",action,code:code||"",number})}
  async run(fn){
    this.$("#msg").textContent="";
    try{await fn()}catch(e){this.$("#msg").textContent=e.message||"Request failed";this.$("#reload").hidden=false}
  }
  start(){
    this.started=true;
    this.run(async()=>{
      this.$("#reload").hidden=true;
      this.data=await this.req("catalog");
      this.data.recordings.sort((a,b)=>a.name.localeCompare(b.name));
      this.filter();
    });
  }
  filter(){
    if(!this.data)return;
    const q=norm(this.$("#find").value);
    const recs=this.data.recordings.filter(r=>norm([r.name,r.arabic,r.code,r.reading].join(" ")).includes(q));
    this.$("#count").textContent=new Set(recs.map(r=>r.code.split("/")[0])).size+" reciters · "+recs.length+" recitations";
    this.$("#rec").replaceChildren(...recs.map(r=>new Option([r.name,r.arabic,r.style,r.reading,r.code.split("/")[1]].filter(Boolean).join(" · "),r.code)));
    this.select();
  }
  select(){
    clearTimeout(this.timer);
    this.rec=this.data.recordings.find(r=>r.code===this.$("#rec").value);
    this.saved=[];this.$("#query").value="";
    this.$("#who").textContent=this.rec?this.rec.name+" · "+this.rec.numbers.length+" surahs":"No matching reciters";
    this.$("#all").hidden=!this.rec||!this.data.downloads;
    this.draw();
    if(this.rec)this.timer=setTimeout(()=>this.run(()=>this.status()),250);
  }
  async status(){
    clearTimeout(this.timer);
    const current=this.rec;
    if(!current)return;
    const {saved,job}=await this.req("status");
    if(current!==this.rec||!this.isConnected)return;
    this.saved=saved;
    this.busy=job.active;
    this.$("#job").textContent=job.error||(job.total?[job.code,job.active?"Saving":job.stop?"Stopped":"Saved",job.done+" / "+job.total].join(" · "):"");
    this.$("#stop").hidden=!this.busy;
    this.$("#all").disabled=!!this.busy;
    this.draw();
    if(this.busy)this.timer=setTimeout(()=>this.run(()=>this.status()),2500);
  }
  save(n){this.run(async()=>{await this.req("save",this.rec.code,n);await this.status()})}
  play(s){
    const r=this.rec,out=this.$("#out").value,audio=this.$("audio");
    this.run(async()=>{
      const {url}=await this.req("audio",r.code,s.n);
      audio.pause();audio.hidden=!!out;
      if(out)await this.h.callService("media_player","play_media",{entity_id:out,media_content_id:url,media_content_type:"music"});
      else{audio.src=url;await audio.play()}
      this.$("#now").textContent=r.name+" · "+s.name;
    });
  }
  draw(){
    const rows=this.$("#rows");rows.replaceChildren();
    if(!this.rec)return;
    const q=norm(this.$("#query").value);
    for(const s of this.data.chapters){
      if(!this.rec.numbers.includes(s.n))continue;
      if(q&&!((Number(q)===s.n)||norm(s.name).includes(q)||norm(s.arabic).includes(q)||norm("al "+s.name).includes(q)))continue;
      const row=el("div",null,"row"),tools=el("div",null,"tools"),play=el("button","▶ Play","accent");
      play.onclick=()=>this.play(s);tools.append(play);
      const saved=this.saved.includes(s.n);
      if(this.data.downloads){
        const save=el("button",saved?"✓ Saved":"↓ Save");
        save.disabled=saved||!!this.busy;
        save.onclick=()=>this.save(s.n);
        tools.append(save);
      }
      row.append(el("span",String(s.n).padStart(3,"0"),"num"),el("strong",s.name,"grow"),el("span",s.arabic,"arabic"),tools);
      rows.append(row);
    }
    if(!rows.children.length)rows.textContent="No matching surahs for this recitation.";
  }
}
if(!customElements.get("quran-library-panel"))customElements.define("quran-library-panel",QuranPanel);
