const norm = (s) =>
  s
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[\p{M}\s'’\-_.]/gu, "")
    .replace(/^ya+see+n$/, "yasin");
const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
const button = (label, fn, cls, icon) => {
  const b = el("button", icon ? null : label, cls);
  b.onclick = fn;
  b.title = label;
  b.setAttribute("aria-label", label);
  if (icon) {
    const i = el("ha-icon");
    i.setAttribute("icon", "mdi:" + icon);
    b.append(i);
  }
  return b;
};
// Keep a detached audio element alive during same-document HA navigation.
const player = (window.__quran030 ??= {
  audio: new Audio(),
  seq: 0,
  savedAt: 0,
  phase: "",
  title: "",
  out: "",
  queue: [],
  index: 0,
  pos: 0,
  len: 0,
});
const trackRefs = (items) => items.map(({ code, n }) => ({ code, n }));
// The chosen list owns navigation, even when its audio also exists locally.
const queueOrigin = ({ source, source_name }) => source === "playlist"
  ? { source, source_name }
  : ["reciter", "downloads"].includes(source) ? { source } : {};
const playbackPhases = {
  playing: "Playing", paused: "Paused", stopped: "Resume",
  finished: "Finished", interrupted: "Interrupted", error: "Playback failed",
};
const notify = () => window.dispatchEvent(new Event("quran-player-change"));
const label = (h, x) => {
  const platform = h.entities?.[x.entity_id]?.platform;
  const via = { music_assistant: "Music Assistant", esphome: "ESPHome" }[
    platform
  ];
  return (x.attributes.friendly_name || x.entity_id) + (via ? " · " + via : "");
};
const clock = (n) =>
  [Math.floor(n / 3600) || null, Math.floor(n / 60) % 60, Math.floor(n % 60)]
    .filter((x) => x !== null)
    .map((x, i) => (i ? String(x).padStart(2, "0") : x))
    .join(":");
const store = (name, val) => {
  try {
    localStorage.setItem(player.user + name, JSON.stringify(val));
  } catch {}
};
const read = (name, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(player.user + name)) ?? fallback;
  } catch {
    return fallback;
  }
};
function bindUser(h) {
  const key = "quran.v3." + h.user?.id + ".";
  if (player.user === key) return;
  player.seq++;
  player.title = "";
  player.audio.pause();
  player.audio.removeAttribute("src");
  player.user = key;
  const saved = read("resume", {});
  Object.assign(player, {
    phase: saved.track ? "Resume" : "",
    title: saved.track?.title || "",
    out: saved.out || "",
    track: saved.track,
    queue: saved.queue || [],
    source: saved.source || "queue",
    source_name: saved.source_name,
    index: saved.index || 0,
    pos: saved.pos || 0,
    len: saved.len || 0,
    lists: read("lists", []),
    server: null,
    serverProbe: null,
    serverUnavailable: false,
    serverBusy: false,
    requestedQueue: null,
    importingLists: false,
    serverError: "",
    serverSeen: 0,
    browserSelected: false,
    preferredOutputs: null,
    preference: read("output", null),
    upcoming: saved.upcoming,
    sourceId: identity(saved.sourceId),
    expected: identity(saved.expected),
    session: saved.session,
    pending: null,
    stamp: 0,
    provisional: 0,
    inventory: read("inventory", null),
    inventoryTask: null,
    inventoryTime: 0,
    local: saved.local,
  });
}
function persist() {
  const { out, track, queue, index, pos, len, sourceId } = player;
  if (track)
    store("resume", {
      ...queueOrigin(player),
      out,
      track,
      queue,
      index,
      pos,
      len,
      upcoming: player.upcoming,
      local: player.local,
      expected: player.expected,
      session: player.session,
      sourceId: typeof sourceId === "string" ? sourceId.split("?")[0] : null,
    });
}
// Compare the original track even when MA wraps it in a builtin URI.
// Drop expiring query parameters before storing anything.
function identity(raw) {
  if (typeof raw !== "string") return "";
  const id = raw.split(/[?#]/)[0].replace(/^builtin:\/\/track\//, "");
  const local = id.match(/\/Quran\/[^/]+\.mp3$/i);
  return local?.[0] || id;
}
function markSeek(pos) {
  player.pending = { pos, time: Date.now() };
  player.pos = pos;
  persist();
  notify();
}
function progress() {
  const p = player;
  if (p.out) {
    if (p.server) return;
    const x = p.owner?.h?.states[p.out],
      a = x?.attributes;
    if (!a) return;
    const now = Date.now(),
      id = identity(a.media_content_id),
      active = ["playing", "paused", "buffering"].includes(x.state);
    if (
      active &&
      id &&
      id === p.upcoming?.id &&
      p.queue[p.index + 1] &&
      ["Resume", "Sent to speaker"].includes(p.phase)
    ) {
      const t = p.queue[++p.index];
      Object.assign(p, {
        track: t,
        title: t.title,
        pos: 0,
        len: 0,
        sourceId: id,
        expected: id,
        local: p.upcoming.local,
        upcoming: null,
        phase: "Sent to speaker",
        pending: null,
        stamp: 0,
      });
      persist();
      p.owner.req("played", t.code, t.n).catch(() => {});
      queueMicrotask(() => {
        notify();
        p.owner.queueNext();
      });
    }
    const same = id && (id === p.sourceId || id === p.expected);
    const continuous = !id && p.session && x.last_changed === p.session;
    if (p.phase === "Resume" && active && (same || continuous))
      p.phase = "Sent to speaker";
    if (p.phase !== "Sent to speaker") return;
    if (!active) {
      const ended =
        x.state === "idle" &&
        p.wasPlaying &&
        p.len > 0 &&
        p.pos >= p.len - Math.min(3, p.len * 0.12);
      p.wasPlaying = false;
      if (ended && !p.upcoming && p.queue[p.index + 1]) {
        const seq = p.seq;
        queueMicrotask(() => {
          if (p.seq === seq && p.phase === "Sent to speaker") p.owner.move(1);
        });
      }
      p.stamp = 0;
      return;
    }
    if (id && !same) {
      if (now < p.provisional && id === p.previousId) return;
      if (p.sourceId || now > p.provisional) {
        p.phase = "Resume";
        p.pending = null;
        p.session = null;
        return;
      }
    }
    p.wasPlaying = x.state === "playing";
    if (id) p.sourceId = id;
    p.session = x.last_changed;
    if (a.media_duration) p.len = a.media_duration;
    const elapsed =
      x.state === "playing"
        ? Math.max(0, now - Date.parse(a.media_position_updated_at)) / 1000 || 0
        : 0;
    const reported = Number.isFinite(a.media_position)
      ? a.media_position + elapsed
      : null;
    if (p.pending) {
      const age = (now - p.pending.time) / 1000;
      if (
        age < 12 &&
        (reported === null || Math.abs(reported - p.pending.pos) > age + 2)
      ) {
        p.pos = p.pending.pos;
        p.stamp = now;
        return;
      }
      p.pending = null;
    }
    if (reported !== null) p.pos = reported;
    else if (p.stamp && x.state === "playing") p.pos += (now - p.stamp) / 1000;
    p.stamp = x.state === "playing" ? now : 0;
    if (p.len) p.pos = Math.min(p.pos, p.len);
  } else if (["Playing", "Paused", "Buffering"].includes(p.phase)) {
    if (Number.isFinite(p.audio.duration)) p.len = p.audio.duration;
    p.pos = p.audio.currentTime || 0;
  }
}
if (!player.bound) {
  player.bound = true;
  window.addEventListener("pagehide", () => {
    progress();
    persist();
  });
  for (const [event, phase] of Object.entries({
    playing: "Playing",
    pause: "Paused",
    waiting: "Buffering",
    ended: "Finished",
    error: "Playback failed",
    timeupdate: "",
    loadedmetadata: "",
  })) {
    player.audio.addEventListener(event, () => {
      if (player.out || !player.title || !player.audio.getAttribute("src"))
        return;
      if (
        event === "pause" &&
        (!player.audio.paused || player.phase === "Loading…")
      )
        return;
      if (phase) player.phase = phase;
      progress();
      if (event === "ended") {
        player.pos = 0;
        if (player.queue[player.index + 1]) player.owner.move(1);
      }
      if (event !== "timeupdate" || Date.now() - player.savedAt > 2000) {
        persist();
        player.savedAt = Date.now();
      }
      notify();
    });
  }
}
class QuranPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
 <style>
 :host{--paper:var(--card-background-color,#fff);--ink:var(--primary-text-color,#1d2d39);--sub:var(--secondary-text-color,#566675);--wash:color-mix(in srgb,var(--ink) 5%,var(--paper));--line:color-mix(in srgb,var(--ink) 12%,var(--paper));--blue:#087da9;display:flex;flex-direction:column;height:100%;min-height:0;background:var(--primary-background-color,#f7f8fa);color:var(--ink);font:15px/1.45 system-ui,sans-serif}
 *{box-sizing:border-box}button,input,select{font:inherit;color:inherit;background:none;border:none;min-width:0}button,select{cursor:pointer}button{display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:40px;padding:0 12px;border-radius:8px;font-size:14px;font-weight:550}
 button:hover{background:var(--wash)}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #0aa6de;outline-offset:1px}button:disabled{opacity:.55;cursor:default}
 ha-icon{--mdc-icon-size:20px;flex:none}
 @keyframes spin{to{transform:rotate(1turn)}}
 button[aria-busy=true] ha-icon{display:none}
 button[aria-busy=true]::after{content:"";width:16px;height:16px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:spin .8s linear infinite}
 @media(prefers-reduced-motion:reduce){button[aria-busy=true]::after{animation:none}}
 header,footer,.bar,nav,.row,.item,.section,.search{display:flex;align-items:center;gap:10px}
 header,footer{background:var(--paper);padding:10px 3%;border-bottom:1px solid var(--line);flex-wrap:wrap}
 .brand{font-size:19px;font-weight:720;letter-spacing:-.6px;display:flex;align-items:center;gap:8px}.brand ha-icon{color:#10a6da;--mdc-icon-size:29px}
 nav{margin-left:auto;gap:3px}nav button{color:var(--sub)}nav [aria-pressed=true],.active{background:color-mix(in srgb,#14abe4 14%,var(--paper));color:color-mix(in srgb,#0a9dd3 68%,var(--ink))}
 main{overflow:auto;flex:1;min-height:0}section{max-width:1240px;margin:0 auto;padding:24px 3% 50px}
 h1{margin:0;font-size:25px;letter-spacing:-.7px;line-height:1.25}small,#count,.num,a,.empty{color:var(--sub);font-size:13px}
 .section{margin:0 0 18px;flex-wrap:wrap}.grow,.search{flex:1;min-width:0}
 input,select,.search{background:var(--wash);border-radius:8px;height:42px;font-size:15px;padding:0 12px}input{width:100%;background:none;padding:0}.search{min-width:160px;color:var(--sub)}input{color:var(--ink)}
 .bar,article{background:var(--paper);border-radius:13px;border:1px solid var(--line)}.bar{padding:10px;margin:0 0 14px;flex-wrap:wrap}select{max-width:100%}#style{background:#ffbe55;color:#36240c;max-width:220px}#rec{flex:1;min-width:200px}
 article{padding:18px 22px}.directory{display:flex;gap:16px;align-items:start}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,248px),1fr));gap:11px;align-content:start}
 .item{background:var(--wash);border-radius:8px;gap:0;position:relative}.item:before{content:"";width:4px;height:27px;background:#8bdcf8;border-radius:0 5px 5px 0}.item:hover{background:color-mix(in srgb,#19aee7 10%,var(--paper))}
 .reader{flex:1;display:block;text-align:left;min-height:67px;overflow-wrap:anywhere;padding:10px 8px 10px 13px}.reader:hover{background:none}.reader small{display:block;font:17px/1.45 serif;margin-top:3px}
 .heart{color:var(--sub);padding:9px}.liked{color:#df4963}.letter{grid-column:1/-1;width:32px;padding:4px;background:#71a83d;color:white;text-align:center;font-weight:650;border-radius:8px;scroll-margin-top:10px;margin-top:9px}
 aside{position:sticky;top:8px;display:flex;flex-direction:column;gap:3px;max-height:60vh;overflow:auto}aside button{min-height:29px;width:32px;color:color-mix(in srgb,#7eb442 70%,var(--ink));background:var(--wash)}
 .row{padding:10px 0;border-bottom:1px solid var(--line)}.row:last-child{border:0}.row strong{font-weight:600}.row small{display:block}.arabic{font:22px/1.6 serif}.num{font-variant-numeric:tabular-nums}.accent,.accent:hover{background:var(--blue);color:white}.accent{width:40px;flex:none;border-radius:50%}.empty{padding:28px 0;text-align:center;grid-column:1/-1}
 footer{border-top:1px solid var(--line);border-bottom:0;padding-block:12px}#now{font-weight:600;flex:1;min-width:140px;font-size:14px}audio{height:40px;max-width:100%}#out{max-width:240px}#msg,#job{padding:10px 3%;background:var(--paper);overflow-wrap:anywhere}#msg{color:var(--error-color,#c00)}
 [hidden],:is(#msg,#job):empty{display:none!important}
 @media(max-width:690px){header,footer{gap:5px;padding:7px 10px}nav{width:100%;justify-content:space-around}nav button{padding:0 6px;font-size:13px}.brand{font-size:18px}section{padding:15px 10px 28px}article{padding:9px 12px}.directory{gap:7px}.grid{gap:7px}.bar>*{width:100%;max-width:100%!important}.section{gap:5px;margin-bottom:12px}h1{font-size:21px}audio{order:4;width:100%}#out{max-width:46%}.row{gap:6px}.row button{padding:5px}.arabic{font-size:19px}.num{font-size:11px}.row strong{font-size:14px}input,select{font-size:16px}}
 :host{height:100dvh;max-height:100%;position:relative;--mint:light-dark(#116950,#91e3c8);--blue:light-dark(#116950,#23765f)}
 main{padding-bottom:calc(114px + env(safe-area-inset-bottom));scroll-padding-bottom:130px}
 footer{position:fixed;z-index:3;bottom:calc(12px + env(safe-area-inset-bottom));padding:10px 14px;border:1px solid color-mix(in srgb,var(--mint) 22%,var(--paper));background:color-mix(in srgb,var(--mint) 10%,var(--paper));box-shadow:0 8px 28px #0003;border-radius:22px;display:flex;gap:8px}
 #now{min-width:62px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#phase{color:var(--mint);display:block;overflow-wrap:anywhere}
 #out{max-width:min(33%,230px);border-radius:14px;background:var(--paper);font-size:14px}
 #toggle,#halt{width:40px;border-radius:50%;color:var(--mint);padding:0}#toggle{background:var(--mint);color:var(--paper)}
 #seek{height:14px;padding:0;accent-color:var(--mint);cursor:pointer}
 #style{background:var(--wash);color:var(--ink)}.brand ha-icon{color:var(--mint)}
 #job:not(:empty),#msg:not(:empty){padding:10px 14px}
 @media(max-width:550px){footer{gap:4px;padding:8px}footer>ha-icon{display:none}#out{max-width:33%;padding:4px;font-size:12px}#toggle,#halt{width:34px}}

 nav{flex-wrap:wrap}
 aside{height:min(52dvh,440px);gap:0;overflow:hidden;touch-action:none;user-select:none;-webkit-user-select:none}
 aside button,aside button:hover{background:transparent;min-height:0;padding:0;flex:1;font-size:clamp(9px,1.6dvh,12px);line-height:1}
 aside button.mark{color:var(--mint);transform:scale(1.25)}
 .row.current{background:color-mix(in srgb,var(--mint) 13%,transparent);border-radius:10px;padding-inline:8px;margin-inline:-8px}.row.current strong{color:var(--mint)}
 .row .plus{padding:0 4px;color:var(--sub)}
 #transport{display:flex;align-items:center;gap:2px}
 #transport button{padding:0;width:36px;color:var(--mint)}
 #transport #toggle{color:var(--paper)}
 #timeline{width:100%;display:flex;align-items:center;gap:10px;font-variant-numeric:tabular-nums}
 #seek{min-width:0;flex:1}
 #job,#msg,#reload{position:relative;z-index:5;background:var(--paper);order:-1}
 dialog{border:1px solid var(--line);background:var(--paper);color:var(--ink);border-radius:18px;width:min(390px,92%);padding:20px}
 dialog::backdrop{background:#0009;backdrop-filter:blur(4px)}
 dialog h3{margin:0 0 16px;font-size:19px}
 dialog .speaker-choice{display:flex;align-items:center;gap:14px;padding:14px;border-radius:12px;margin:6px 0;cursor:pointer;background:var(--wash)}
 dialog .speaker-choice:has(:checked){background:color-mix(in srgb,var(--mint) 14%,transparent)}
 dialog .speaker-choice input[type=checkbox]{width:19px;height:19px;margin:0;padding:0;flex:none;accent-color:var(--mint);cursor:pointer}
 .speaker-choice strong,.speaker-choice small{display:block;line-height:1.55}
 dialog .actions{display:flex;gap:8px;justify-content:flex-end;margin-top:16px}
 dialog .actions button:last-child{background:var(--mint);color:var(--paper);padding:0 22px}
 #phase{display:block;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
 dialog input{background:var(--wash);padding:0 12px;margin:12px 0}
 summary{cursor:pointer;padding:14px 8px;font-weight:600;border-bottom:1px solid var(--line)}
 #job{font-variant-numeric:tabular-nums}
 #job{color:var(--mint)}
 #tools{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
 #tools:empty{display:none}
 @media(max-width:720px){#transport{width:100%;order:3;justify-content:space-evenly}#timeline{order:4}#out{max-width:43%}nav button{font-size:12px;padding:0 5px}nav ha-icon{--mdc-icon-size:17px} nav button{flex-direction:column;gap:2px;padding:0 2px;font-size:11px}.row .arabic{font-size:17px}.row strong{overflow-wrap:anywhere}}
 :host(.compact){height:auto;background:transparent}
 .compact-only{display:none}
 :host(.compact) :is(header,main,#job,#out,#outputs,#settings,footer>ha-icon){display:none}
 :host(.compact) footer{position:static;width:100%;padding:14px;box-shadow:none;gap:6px}
 :host(.compact) .compact-only{display:flex;color:var(--mint)}
 :host(.compact) #transport{width:auto;order:0}
 :host(.compact) #transport :is(#rew,#fwd,#halt){display:none}
 :host(.compact) #timeline{order:4}
 </style>
 <header><div class="brand"><ha-icon icon="mdi:book-open-page-variant"></ha-icon>Quran Library</div>
 <nav><button id="home"><ha-icon icon="mdi:account-voice"></ha-icon>Reciters</button><button id="favs"><ha-icon icon="mdi:heart-outline"></ha-icon>Favourites</button><button id="history"><ha-icon icon="mdi:history"></ha-icon>History</button><button id="downloads"><ha-icon icon="mdi:download-circle-outline"></ha-icon>Downloads</button><button id="lists"><ha-icon icon="mdi:playlist-music"></ha-icon>Playlists</button></nav></header>
 <main><section>
 <div class="section"><button id="back" aria-label="Back"><ha-icon icon="mdi:arrow-left"></ha-icon></button><div class="grow"><h1 id="who">Reciters</h1><span id="count">Loading MP3Quran…</span></div><div id="like"></div>
 <button id="clear">Clear history</button><button id="all" hidden>Download all surahs</button><button id="stop" hidden>Stop after this surah</button></div>
 <div class="bar" id="browse"><label class="search"><ha-icon icon="mdi:magnify"></ha-icon><input id="find" type="search" aria-label="Search reciters" placeholder="Search reciters in English or Arabic" dir="auto"></label><select id="style" aria-label="Filter narration"></select></div>
 <div class="bar" id="detail" hidden><select id="rec" aria-label="Recording"></select><label class="search"><ha-icon icon="mdi:magnify"></ha-icon><input type="search" id="query" placeholder="Surah name or number" aria-label="Find a surah" dir="auto"></label></div>
 <div id="tools"></div><article class="directory"><div id="rows" class="grow"></div><aside aria-label="Jump to letter"></aside></article>
 <p><small>Audio from <a href="https://mp3quran.net/" target="_blank" rel="noopener noreferrer">MP3Quran.net</a> · <span id="scope"></span></small></p></section></main>
 <div id="job" role="status"></div><div id="msg" role="alert"></div><button id="reload" hidden>Retry</button>
 <footer><ha-icon icon="mdi:book-music-outline"></ha-icon><div class="grow" role="status"><div id="now">Choose a surah</div><small id="phase"></small></div>
 <button class="compact-only" id="library" aria-label="Open Quran Library"><ha-icon icon="mdi:book-open-page-variant"></ha-icon></button><div id="transport" hidden><button id="prev" aria-label="Previous surah"><ha-icon icon="mdi:skip-previous"></ha-icon></button><button id="rew" aria-label="Back 15 seconds"><ha-icon icon="mdi:rewind-15"></ha-icon></button><button id="toggle" hidden><ha-icon></ha-icon></button><button id="fwd" aria-label="Forward 15 seconds"><ha-icon icon="mdi:fast-forward-15"></ha-icon></button><button id="next" aria-label="Next surah"><ha-icon icon="mdi:skip-next"></ha-icon></button><button id="halt" hidden aria-label="Stop playback"><ha-icon icon="mdi:stop"></ha-icon></button>
 </div><select id="out" aria-label="Play on"><option value="">This browser</option></select>
 <button id="outputs" hidden aria-label="Choose speakers">Speakers</button><button id="settings" hidden aria-label="Playback settings"><ha-icon icon="mdi:cog-outline"></ha-icon></button>
 <div id="timeline" hidden><small id="elapsed"></small><input id="seek" aria-label="Playback position" type="range" min="0"><small id="length"></small></div></footer>`;
    this.$ = (s) => this.shadowRoot.querySelector(s);
    const $ = this.$;
    this.tab = "home";
    this.profile = { favourites: [], history: [] };
    for (const t of ["home", "favs", "history", "downloads", "lists"])
      $("#" + t).onclick = () => {
        this.tab = t;
        this.selected = null;
        $("#find").value = "";
        $("#style").value = "";
        this.list();
        if (["downloads", "lists"].includes(t)) return;
        this.run(async () => {
          this.profile = await this.req("profile");
          if (!this.rec && this.tab === t) this.filter();
        });
      };
    $("#library").onclick = () => {
      const t = this.serverTrack() || player.track;
      history.pushState(
        null,
        "",
        "/quran-library" +
          (t ? "?" + new URLSearchParams({ reciter: t.code, surah: t.n }) : ""),
      );
      window.dispatchEvent(new Event("location-changed"));
    };
    $("#out").onchange = () => this.transfer($("#out").value);
    $("#outputs").onclick = () => this.chooseOutputs();
    $("#settings").onclick = () => this.playbackSettings();
    const rail = $("aside");
    const scrub = (e) => {
      const letters = Array.from(rail.children);
      if (!letters.length) return;
      const rect = rail.getBoundingClientRect();
      const i = Math.max(
        0,
        Math.min(
          letters.length - 1,
          Math.floor(((e.clientY - rect.top) * letters.length) / rect.height),
        ),
      );
      letters.forEach((b, j) => b.classList.toggle("mark", i === j));
      letters[i].click();
    };
    rail.onpointerdown = (e) => {
      e.preventDefault();
      rail.setPointerCapture(e.pointerId);
      scrub(e);
    };
    rail.onpointermove = (e) => {
      if (rail.hasPointerCapture(e.pointerId)) scrub(e);
    };
    rail.onlostpointercapture = () =>
      rail.querySelector(".mark")?.classList.remove("mark");
    $("#back").onclick = () => this.list();
    $("#clear").onclick = () => {
      if (
        confirm("Clear listening history? This also resets the last reciter.")
      )
        this.change("clear");
    };
    $("#style").onchange = () => this.filter();
    $("#back").hidden = $("#clear").hidden = true;
    $("#find").oninput = () => this.filter();
    $("#rec").onchange = () => this.select();
    $("#query").oninput = () => this.draw();
    $("#reload").onclick = () => this.start();
    $("#all").onclick = () => {
      if (
        this.rec &&
        confirm(
          "Save all " +
            this.rec.numbers.length +
            " available surahs by " +
            this.rec.name +
            " to Home Assistant? This can use several GB.",
        )
      )
        this.save(0);
    };
    $("#stop").onclick = () =>
      this.run(async () => {
        await this.req("stop");
        await this.status();
      });
  }
  set hass(hass) {
    const reconnect = this.h && this.h.connection !== hass.connection;
    this.h = hass;
    if (reconnect && !this.data && !this.loading) this.started = false;
    bindUser(hass);
    player.owner = this;
    progress();
    if (this.isConnected && !player.server) this.pollPlayback();
    if (!player.title || player.phase === "Resume") {
      player.out = this.route(
        player.preference ?? (player.title ? player.out || null : null),
      );
    }
    if (this.compact) {
      this.feedback();
      if (!this.started && (!player.title || player.server)) this.start();
      return;
    }
    this.feedback();
    const players = Object.values(hass.states).filter(
      (x) =>
        x.entity_id.startsWith("media_player.") &&
        !["unavailable", "unknown"].includes(x.state) &&
        x.attributes.supported_features & 512,
    );
    players.sort(
      (a, b) =>
        Number(!!this.isMA(b.entity_id)) - Number(!!this.isMA(a.entity_id)),
    );
    const sig = JSON.stringify(
      players.map((x) => [x.entity_id, label(hass, x)]),
    );
    if (sig !== this.sig) {
      this.sig = sig;
      const out = this.$("#out"),
        old = player.out;
      this.sigInitialized = true;
      out.replaceChildren(
        new Option("This browser", ""),
        ...players.map((x) => new Option(label(hass, x), x.entity_id)),
      );
      if (players.some((x) => x.entity_id === old)) out.value = old;
      this.feedback();
    }
    if (!this.started) this.start();
  }
  openCurrent() {
    if (
      this.compact ||
      !this.data ||
      !location.pathname.startsWith("/quran-library")
    )
      return;
    const query = new URLSearchParams(location.search);
    const r = this.data.recordings.find((x) => x.code === query.get("reciter"));
    if (!r) return;
    this.open(r);
    requestAnimationFrame(() => {
      const n =
        player.track?.code === r.code
          ? player.track.n
          : Number(query.get("surah"));
      Array.from(this.shadowRoot.querySelectorAll("[data-track]"))
        .find((b) => b.dataset.track === r.code + ":" + n)
        ?.scrollIntoView({ block: "center" });
    });
  }
  connectedCallback() {
    this.onLocation = () => this.openCurrent();
    window.addEventListener("location-changed", this.onLocation);
    this.openCurrent();
    this.onPlayer = () => {
      this.feedback();
      if (this.compact && player.server && !this.started) this.start();
      const playlists = player.server?.playlists;
      const signature = playlists && JSON.stringify(playlists);
      if (signature !== this.playlistSignature && this.tab === "lists" && this.data) {
        this.playlistSignature = signature;
        this.collection();
      }
    };
    window.addEventListener("quran-player-change", this.onPlayer);
    this.measure = () => {
      if (this.compact) return;
      const rect = this.getBoundingClientRect(),
        w = Math.min(880, rect.width - 24);
      if (w <= 0) return;
      const f = this.$("footer");
      f.style.width = w + "px";
      f.style.left = rect.left + (rect.width - w) / 2 + "px";
      this.$("main").style.paddingBottom = f.offsetHeight + 34 + "px";
    };
    this.tick = setInterval(() => {
      if (player.out && player.title) this.feedback();
      this.pollPlayback();
    }, 1000);
    this.observer = new ResizeObserver(this.measure);
    this.observer.observe(this);
    this.observer.observe(this.$("footer"));
    this.feedback();
    if (this.h) this.pollPlayback();
    if (this.h && !this.data && !this.loading) this.start();
    if (this.rec) this.run(() => this.status());
  }
  disconnectedCallback() {
    window.removeEventListener("location-changed", this.onLocation);
    clearTimeout(this.timer);
    clearInterval(this.tick);
    this.observer?.disconnect();
    window.removeEventListener("quran-player-change", this.onPlayer);
  }
  pollPlayback() {
    const p = player;
    if (!this.h?.callWS || p.serverUnavailable) return;
    if (p.serverProbe) return p.serverProbe;
    if (p.serverBusy || Date.now() - (p.serverSeen || 0) < 850) return;
    p.serverSeen = Date.now();
    const user = p.user;
    const task = this.h.callWS({ type: "quran_library/player", action: "state" })
      .then((state) => {
        if (p.user !== user || p.serverBusy) return;
        if (!Number.isInteger(state?.revision) || !Array.isArray(state?.items)) {
          if (!p.server) p.serverUnavailable = true;
          return;
        }
        this.applyPlayback(state, false);
        this.importPlaylists();
      })
      .catch((error) => {
        if (p.user !== user) return;
        if (!p.server && error?.code === "unknown_command") {
          p.serverUnavailable = true;
        } else {
          p.serverError = error?.message || "Could not read playback state";
          notify();
        }
      })
      .finally(() => {
        if (p.serverProbe === task) p.serverProbe = null;
      });
    p.serverProbe = task;
    return task;
  }
  applyPlayback(state, clearError = true) {
    const p = player;
    if (state.revision < (p.server?.revision ?? -1)) return;
    p.server = state;
    if (clearError) p.serverError = "";
    if (state.outputs.length && ["playing", "paused"].includes(state.status)) {
      if (!p.out && p.audio.getAttribute("src")) {
        p.audio.removeAttribute("src");
        p.audio.pause();
        p.audio.load();
        ++p.seq;
      }
      p.browserSelected = false;
      p.preferredOutputs = null;
    }
    notify();
  }
  serverActive() {
    return !player.browserSelected && !!player.server?.items.length;
  }
  serverTrack() {
    if (!this.serverActive()) return null;
    const item = player.server.items[player.server.index];
    if (!item) return null;
    return (this.data && this.track(item.code, item.n)) || { ...item, title: "Surah " + item.n };
  }
  async importPlaylists() {
    const p = player;
    if (p.importingLists || p.serverBusy || read("serverListsImported", false)) return;
    const legacy = read("lists", []);
    if (!Array.isArray(legacy) || !legacy.length) return;
    const user = p.user;
    p.importingLists = true;
    try {
      for (const list of legacy) {
        if (p.user !== user) return;
        const name = list.name?.trim().slice(0, 70);
        if (!name || !Array.isArray(list.items) || !list.items.length || list.items.length > 500) continue;
        const items = trackRefs(list.items);
        const names = p.server.playlists;
        let target = name;
        for (let i = 1; Object.hasOwn(names, target) && JSON.stringify(names[target]) !== JSON.stringify(items); i++) {
          const suffix = i === 1 ? " (imported)" : " (imported " + i + ")";
          target = name.slice(0, 70 - suffix.length) + suffix;
        }
        if (!Object.hasOwn(names, target) && !await this.playback("playlist_save", { name: target, items })) return;
      }
      store("serverListsImported", true);
    } finally {
      if (p.user === user) p.importingLists = false;
    }
  }
  async playback(action, fields = {}) {
    const p = player;
    if (!p.server || p.serverBusy) return null;
    const user = p.user;
    // Keep the confirmed session intact until the server accepts the request.
    // Highlight the destination during the wait, including duplicate playlist rows.
    if (action === "start") p.requestedQueue = fields;
    if (action === "next" || action === "previous") {
      const { items, outputs, source, source_name, mode } = p.server;
      let index = p.server.index + (action === "next" ? 1 : -1);
      if (mode === "repeat_all") index = (index + items.length) % items.length;
      if (items[index]) p.requestedQueue = { items, index, outputs, source, source_name };
    }
    p.serverBusy = true;
    p.serverError = "";
    notify();
    try {
      const result = await this.h.callWS({
        type: "quran_library/player", action, revision: p.server.revision, ...fields,
      });
      if (p.user !== user) return null;
      this.applyPlayback(result);
      return result;
    } catch (error) {
      if (p.user !== user) return null;
      p.serverError = error?.message || "Could not update playback";
      p.serverSeen = 0;
      return null;
    } finally {
      if (p.user === user) {
        p.requestedQueue = null;
        p.serverBusy = false;
        notify();
        if (p.serverError) this.pollPlayback();
      }
    }
  }
  outputDialog(title) {
    const dialog = el("dialog");
    dialog.append(el("h3", title));
    dialog.onclose = () => dialog.remove();
    this.shadowRoot.append(dialog);
    return dialog;
  }
  chooseOutputs() {
    const dialog = this.outputDialog("Play on speakers");
    const active = player.preferredOutputs || (this.serverActive() ? player.server.outputs : [this.$("#out").value]);
    const choices = Array.from(this.$("#out").options).filter((option) => option.value);
    for (const id of active.filter((id) => id && !choices.some((option) => option.value === id))) {
      choices.push(new Option(id + " (unavailable)", id));
    }
    const inputs = choices.map((option) => {
      const checkbox = el("input");
      checkbox.type = "checkbox";
      checkbox.value = option.value;
      checkbox.checked = active.includes(option.value);
      const line = el("label", null, "speaker-choice");
      const features = this.h.states[option.value]?.attributes.supported_features;
      const seek = features != null && !(features & 2) ? " · Seek unavailable" : "";
      const text = el("span");
      const [name, ...details] = option.text.split(" · ");
      text.append(el("strong", name), el("small", details.join(" · ") + seek));
      line.append(checkbox, text);
      dialog.append(line);
      return checkbox;
    });
    if (!inputs.length) dialog.append(el("p", "No speakers available."));
    const error = el("p");
    error.setAttribute("role", "status");
    const actions = el("div", null, "actions");
    dialog.append(error, actions);
    actions.append(button("Cancel", () => dialog.close()), button("Apply", async () => {
      const outputs = inputs.filter((input) => input.checked).map((input) => input.value);
      if (!outputs.length || outputs.length > 12 ||
        outputs.some((id, i) => outputs.slice(i + 1).some((other) => this.paired(id, other)))) {
        error.textContent = "Select 1 to 12 speakers, using one endpoint per speaker.";
        return;
      }
      await this.selectOutputs(outputs);
      if (player.serverError) { error.textContent = player.serverError; return; }
      dialog.close();
    }));
    dialog.showModal();
  }
  playbackSettings() {
    const dialog = this.outputDialog("Playback settings");
    const mode = el("select");
    mode.setAttribute("aria-label", "Playback mode");
    mode.append(...Object.entries({
      continuous: "Continuous", once: "One surah", repeat_one: "Repeat surah",
      repeat_all: "Repeat queue", shuffle: "Shuffle",
    }).map(([id, name]) => new Option(name, id)));
    const state = player.server;
    mode.value = state.mode;
    dialog.append(mode);
    const number = (name, value, max) => {
      const input = el("input");
      input.type = "number";
      input.min = 0;
      input.max = max;
      input.value = value;
      const line = el("label", null, "row");
      line.append(el("span", name), input);
      dialog.append(line);
      return input;
    };
    const repeats = number("Additional repeats (0 clears)", state.repeat_count || 0, 500);
    const after = number("Stop after surahs (0 to clear)", state.stop_after || 0, 500);
    const sleep = number("Sleep timer in minutes (0 to clear)", "", 1440);
    if (state.sleep_until > Date.now() / 1000) {
      dialog.append(el("p", "Sleep timer ends at " + new Date(state.sleep_until * 1000).toLocaleTimeString()));
    }
    dialog.append(button("Save settings", async () => {
      if (![repeats, after, sleep].every((input) => input.checkValidity())) return;
      if (await this.playback("configure", {
        mode: mode.value, repeat_count: Number(repeats.value), stop_after: Number(after.value),
        ...(sleep.value === "" ? {} : { sleep_minutes: Number(sleep.value) }),
      })) dialog.close();
    }), button("Cancel", () => dialog.close()));
    dialog.showModal();
  }
  startSpeakers(queue, index, position, outputs, origin = player) {
    const { mode, repeat_count, stop_after } = player.server;
    return this.playback("start", {
      items: trackRefs(queue), index, position, outputs, mode, ...queueOrigin(origin),
      repeat_count: repeat_count || 0, stop_after: stop_after || 0,
    });
  }
  async selectOutputs(outputs) {
    const p = player;
    if (this.serverActive()) {
      const state = p.server;
      if (JSON.stringify(outputs) === JSON.stringify(state.outputs)) return;
      if (!outputs.length) {
        const track = this.serverTrack();
        const queue = state.items.map((item) => this.track(item.code, item.n));
        const paused = state.status !== "playing";
        if (!track || !await this.playback("stop")) return;
        p.browserSelected = true;
        p.preferredOutputs = [];
        return this.begin(track, queue, state.index, "", state.position, paused, false, state);
      }
      if (!await this.playback("transfer", { outputs })) return;
    } else if (outputs.length && p.track && ["Playing", "Buffering", "Paused"].includes(p.phase)) {
      const paused = p.phase === "Paused";
      const result = await this.startSpeakers(p.queue, p.index, p.pos, outputs);
      if (!result || result.status === "error") return;
      if (paused) await this.playback("pause");
      p.browserSelected = false;
    } else {
      p.browserSelected = !outputs.length;
    }
    p.preferredOutputs = outputs;
    notify();
  }
  async req(action, code = this.rec?.code, number = 0) {
    const request = {
      type: "quran_library/request",
      ...(action === "audio" && player.source === "downloads" ? { local_only: true } : {}),
      action,
      code: code || "",
      number,
    };
    // HA may accept a socket before this integration registers its commands.
    // Retry startup reads only. Never repeat playback or library changes.
    const read = action === "catalog" || action === "profile";
    const connection = this.h.connection;
    const user = this.h.user?.id;
    for (let attempt = 0; ; attempt++) {
      try {
        return await this.h.callWS(request);
      } catch (error) {
        if (error?.code !== "unknown_command" || !read) throw error;
        if (attempt >= 4 || !this.isConnected)
          throw new Error("Quran Library is unavailable. Retry when Home Assistant is ready.");
        await new Promise(resolve => setTimeout(resolve, 500 * 2 ** attempt));
        if (!this.isConnected || this.h.user?.id !== user || this.h.connection !== connection)
          throw new Error("Connection changed. Retry to reload Quran Library.");
      }
    }
  }
  async run(fn) {
    this.$("#msg").textContent = "";
    try {
      await fn();
    } catch (e) {
      const missing = !this.data;
      if (missing) this.$("#count").textContent = "Catalogue unavailable";
      this.$("#msg").textContent =
        e?.message ||
        e?.code ||
        (missing
          ? "Home Assistant did not return the catalogue. Check the connection and retry."
          : "Could not complete this action. Please retry.");
      this.$("#reload").hidden = false;
    }
  }
  start(refresh = false) {
    if (this.loading) return;
    this.started = this.loading = true;
    this.$("#count").textContent = "Loading reciters…";
    this.run(async () => {
      this.$("#reload").hidden = true;
      [this.data, this.profile] = await Promise.all([
        this.req(refresh ? "refresh" : "catalog"),
        this.req("profile"),
      ]);
      this.data.recordings.sort((a, b) => a.name.localeCompare(b.name));
      this.$("#scope").textContent = this.h.user?.is_admin
        ? "Admins share favourites and history with the voice assistant."
        : "Your favourites and history are private to this profile.";
      this.$("#style").replaceChildren(
        new Option("All narrations", ""),
        ...[
          ...new Set(
            this.data.recordings.map((r) => r.reading).filter(Boolean),
          ),
        ]
          .sort()
          .map((x) => new Option(x, x)),
      );
      if (!player.title && this.profile.history?.length) {
        const last = this.profile.history[0],
          track = this.track(last.code, last.n);
        if (track && !player.title) {
          const queue = this.reciterQueue(track.code);
          Object.assign(player, {
            track, title: track.title, phase: "Resume", source: "reciter",
            queue, index: queue.findIndex((item) => item.n === track.n),
          });
          notify();
        }
      }
      this.feedback();
      if (this.compact) return;
      this.list();
      this.openCurrent();
      this.inventory().catch(() => {});
      if (this.data.downloads) this.run(() => this.status());
      if (this.data.stale)
        this.$("#msg").textContent =
          "Showing saved reciters while MP3Quran is unavailable.";
    }).finally(() => {
      this.loading = false;
    });
  }
  change(action, code = "", n = 0) {
    return this.run(async () => {
      this.profile = await this.req(action, code, n);
      if (this.rec) this.like();
      else this.filter();
    });
  }
  list() {
    if (!this.data) return;
    this.rec = null;
    for (const t of ["home", "favs", "history", "downloads", "lists"])
      this.$("#" + t).setAttribute("aria-pressed", this.tab === t);
    this.$("#who").textContent = {
      home: "All reciters",
      favs: "Favourites",
      history: "Listening history",
      downloads: "Downloads",
      lists: "Playlists",
    }[this.tab];
    this.$("#back").hidden =
      this.$("#detail").hidden =
      this.$("#all").hidden =
        true;
    this.$("#like").replaceChildren();
    this.$("#browse").hidden = !["home", "favs"].includes(this.tab);
    this.$("main").scrollTop = 0;
    this.filter();
  }
  favourite(r) {
    return this.profile.favourites.find(
      (c) => c.split("/")[0] === r.code.split("/")[0],
    );
  }
  heart(r) {
    const on = this.favourite(r);
    const b = button(
      (on ? "Remove favourite " : "Favourite ") + r.name,
      () => this.change(on ? "unfavourite" : "favourite", r.code),
      on ? "heart liked" : "heart",
      on ? "heart" : "heart-outline",
    );
    b.setAttribute("aria-pressed", !!on);
    return b;
  }
  like() {
    this.$("#like").replaceChildren(this.heart(this.rec));
  }
  filter() {
    if (!this.data) return;
    const $ = this.$,
      rows = $("#rows"),
      rail = $("aside");
    rows.replaceChildren();
    rail.replaceChildren();
    $("#tools").replaceChildren();
    if (this.tab === "home" && this.h.user?.is_admin)
      $("#tools").append(
        button("Refresh catalogue", () => this.start(true), "", "refresh"),
      );
    if (["downloads", "lists"].includes(this.tab)) {
      rail.hidden = $("#clear").hidden = true;
      rows.className = "grow";
      this.collection();
      return;
    }
    const hist = this.tab === "history";
    rows.className = hist ? "grow" : "grow grid";
    rail.hidden = hist;
    $("#clear").hidden = !hist || !this.profile.history.length;
    if (hist) {
      $("#count").textContent = "Last 100 plays";
      for (const h of this.profile.history) {
        const r = this.data.recordings.find((r) => r.code === h.code),
          s = this.data.chapters.find((s) => s.n === h.n);
        if (!r || !s) continue;
        const row = el("div", null, "row"),
          info = el("div", null, "grow");
        info.append(
          el("strong", s.name),
          el("small", r.name + " · " + new Date(h.at * 1000).toLocaleString()),
        );
        row.append(
          this.playButton(this.track(r.code, s.n)),
          info,
          button("Open " + r.name, () => this.open(r), "", "chevron-right"),
        );
        rows.append(row);
      }
      if (!rows.childElementCount)
        rows.append(el("div", "Play a surah to see it here.", "empty"));
      return;
    }
    const q = norm($("#find").value),
      style = $("#style").value,
      seen = new Set();
    let letter = "";
    for (const r of this.data.recordings) {
      const id = r.code.split("/")[0];
      if (
        seen.has(id) ||
        (style && r.reading !== style) ||
        (this.tab === "favs" && !this.favourite(r)) ||
        !norm([r.name, r.arabic, r.code, r.reading].join(" ")).includes(q)
      )
        continue;
      seen.add(id);
      const l = r.name[0].toUpperCase();
      if (letter !== l) {
        letter = l;
        const heading = el("div", l, "letter");
        rows.append(heading);
        rail.append(
          button(l, () => heading.scrollIntoView({ block: "start" })),
        );
      }
      const item = el("div", null, "item"),
        reader = button(
          r.name,
          () =>
            this.open(
              (!style &&
                this.data.recordings.find(
                  (x) => x.code === this.favourite(r),
                )) ||
                r,
            ),
          "reader",
        );
      const arabic = el("small", r.arabic);
      arabic.lang = "ar";
      reader.append(arabic);
      item.append(reader, this.heart(r));
      rows.append(item);
    }
    $("#count").textContent =
      seen.size + " reciter" + (seen.size === 1 ? "" : "s");
    if (!seen.size)
      rows.append(
        el(
          "div",
          this.tab === "favs" && !this.profile.favourites.length
            ? "Tap the heart beside a reciter to save them here."
            : "No reciters match these filters.",
          "empty",
        ),
      );
  }
  open(r) {
    const $ = this.$;
    $("#tools").replaceChildren();
    $("#browse").hidden = $("aside").hidden = $("#clear").hidden = true;
    $("#detail").hidden = $("#back").hidden = false;
    $("#rows").className = "grow";
    $("#rec").replaceChildren(
      ...this.data.recordings
        .filter((x) => x.code.split("/")[0] === r.code.split("/")[0])
        .map(
          (x) =>
            new Option(
              [x.reading, x.style, x.code.split("/")[1]]
                .filter(Boolean)
                .join(" · "),
              x.code,
            ),
        ),
    );
    $("#rec").value = r.code;
    $("main").scrollTop = 0;
    this.select();
  }
  select() {
    clearTimeout(this.timer);
    this.rec = this.data.recordings.find(
      (r) => r.code === this.$("#rec").value,
    );
    this.saved = [];
    this.$("#query").value = "";
    this.$("#who").textContent = this.rec.name;
    this.$("#count").textContent =
      this.rec.arabic + " · " + this.rec.numbers.length + " surahs";
    this.$("#all").hidden = !this.data.downloads;
    this.like();
    this.draw();
    this.timer = setTimeout(() => this.run(() => this.status()), 250);
  }
  async status() {
    clearTimeout(this.timer);
    const current = this.rec;
    if (!this.data) return;
    const { saved, job } = await this.req(
      "status",
      current?.code || this.data.recordings[0]?.code,
    );
    if (current !== this.rec || !this.isConnected) return;
    this.saved = saved;
    const changed = this.busy;
    this.busy = job.active;
    this.job = job;
    if (changed || job.active) {
      player.inventoryTime = 0;
      await this.inventory(true);
      if (this.tab === "downloads" && !this.rec) this.collection(true);
    }
    this.$("#job").textContent =
      job.error ||
      (job.total
        ? [
            this.data.recordings.find((x) => x.code === job.code)?.name ||
              job.code,
            job.active
              ? "Downloading surah " + (job.current || "…")
              : job.stop
                ? "Stopped"
                : "Saved",
            job.done + " / " + job.total,
          ].join(" · ")
        : "");
    this.$("#stop").hidden = !this.busy;
    this.$("#all").disabled = !!this.busy;
    if (current) this.draw();
    if (this.busy)
      this.timer = setTimeout(() => this.run(() => this.status()), 900);
  }
  save(n) {
    this.run(async () => {
      if (this.busy) return;
      this.busy = true;
      this.$("#job").textContent = "Starting download…";
      this.$("#all").disabled = true;
      this.draw();
      try {
        this.job = await this.req("save", this.rec.code, n);
      } catch (e) {
        this.busy = false;
        this.$("#job").textContent = "";
        this.$("#all").disabled = false;
        this.draw();
        throw e;
      }
      await this.status();
    });
  }
  track(code, n) {
    const r = this.data.recordings.find((x) => x.code === code),
      s = this.data.chapters.find((x) => x.n === n);
    if (r && s) return { code, n, title: s.name + " · " + r.name };
  }
  reciterQueue(code) {
    const r = this.data.recordings.find((x) => x.code === code);
    return [...r.numbers].sort((a, b) => a - b).map((n) => this.track(code, n)).filter(Boolean);
  }
  playButton(t, queue, index, origin = { source: "reciter" }) {
    // A track can appear in multiple lists and multiple times in one playlist.
    const matchesQueue = () => {
      if (!queue) {
        queue = this.reciterQueue(t.code);
        index = queue.findIndex((x) => x.n === t.n);
      }
      const state = player.requestedQueue || (this.serverActive() ? player.server : player);
      const items = state.items || state.queue;
      return (state.source || "reciter") === origin.source &&
        (origin.source !== "playlist" || state.source_name === origin.source_name) &&
        index === state.index && items.length === queue.length &&
        items.every(({ code, n }, i) => code === queue[i].code && n === queue[i].n);
    };
    const b = button(
      "Play " + t.title,
      () => {
        if (matchesQueue() && (!this.serverActive() || ["playing", "paused", "stopped"].includes(player.server.status))) {
          return this.toggle();
        }
        this.begin(t, queue, index, this.$("#out").value, 0, false, false, origin);
      },
      "accent",
      "play",
    );
    b.dataset.track = t.code + ":" + t.n;
    b.matchesQueue = matchesQueue;
    return b;
  }
  plus(t) {
    return button(
      "Add to playlist",
      () => {
        const d = el("dialog");
        d.append(el("h3", "Add to playlist"), el("p", t.title));
        const add = async (list) => {
          const items = list.items.some((i) => i.code === t.code && i.n === t.n)
            ? list.items : [...list.items, t];
          if (player.server) {
            if (!await this.playback("playlist_save", { name: list.name, items: trackRefs(items) })) return;
          } else {
            list.items = items;
            if (!player.lists.includes(list)) player.lists.push(list);
            store("lists", player.lists);
          }
          d.close();
          this.$("#job").textContent = "Saved to " + list.name;
        };
        for (const list of this.playlists())
          d.append(button(list.name, () => add(list)));
        const name = el("input");
        name.placeholder = "New playlist";
        name.maxLength = 70;
        d.append(
          name,
          button(
            "Create and add",
            () => {
              if (!name.value.trim()) return;
              const title = name.value.trim();
              add(this.playlists().find((list) => list.name === title) || { name: title, items: [] });
            },
            "active",
          ),
          button("Cancel", () => d.close()),
        );
        d.onclose = () => d.remove();
        this.shadowRoot.append(d);
        d.showModal();
      },
      "plus",
      "playlist-plus",
    );
  }
  inventory(force = false) {
    const p = player,
      key = p.user;
    if (p.inventoryTask) return p.inventoryTask;
    if (!force && p.inventory && Date.now() - p.inventoryTime < 30000)
      return Promise.resolve(p.inventory);
    const task = this.req("inventory")
      .then((value) => {
        if (p.user === key) {
          p.inventory = value;
          p.inventoryTime = Date.now();
          store("inventory", value);
        }
        return value;
      })
      .finally(() => {
        if (p.inventoryTask === task) p.inventoryTask = null;
      });
    p.inventoryTask = task;
    return task;
  }
  playlists() {
    if (!player.server) return player.lists;
    return Object.entries(player.server.playlists).map(([name, items]) => ({
      name,
      items: items.map(({ code, n }) => this.track(code, n) || { code, n, title: "Surah " + n }),
    }));
  }
  playlistControls(list) {
    const row = el("div", null, "row");
    row.append(button("Rename playlist", () => {
      const dialog = this.outputDialog("Rename playlist");
      const name = el("input");
      name.value = list.name;
      name.maxLength = 70;
      name.setAttribute("aria-label", "Playlist name");
      dialog.append(name, button("Rename", async () => {
        const newName = name.value.trim();
        if (!newName || newName === list.name) return;
        if (await this.playback("playlist_rename", { name: list.name, new_name: newName })) {
          this.selected = newName;
          dialog.close();
          this.collection();
        }
      }), button("Cancel", () => dialog.close()));
      dialog.showModal();
    }), button("Delete playlist", () => {
      if (confirm("Delete " + list.name + "?"))
        this.playback("playlist_delete", { name: list.name });
    }));
    return row;
  }
  editPlaylist(list, index, offset = 0) {
    const items = [...list.items];
    const [item] = items.splice(index, 1);
    if (offset) items.splice(index + offset, 0, item);
    this.selected = list.name;
    return items.length
      ? this.playback("playlist_save", { name: list.name, items: trackRefs(items) })
      : this.playback("playlist_delete", { name: list.name });
  }
  async collection(cachedOnly = false) {
    const $ = this.$,
      rows = $("#rows"),
      tools = $("#tools");
    const downloads = this.tab === "downloads";
    let lists = this.playlists();
    if (downloads) {
      if (!player.inventory)
        $("#count").textContent = "Checking Home Assistant…";
      try {
        const cached = player.inventory;
        const saved = cached || (await this.inventory());
        if (cached && !cachedOnly)
          this.inventory()
            .then((fresh) => {
              if (
                this.tab === "downloads" &&
                !this.rec &&
                JSON.stringify(fresh) !== JSON.stringify(saved)
              )
                this.collection(true);
            })
            .catch(() => {
              if (this.tab === "downloads")
                $("#count").textContent = "Showing last saved download list";
            });
        if (this.tab !== "downloads" || this.rec) return;
        lists = this.data.recordings
          .filter((r) => saved[r.code]?.length)
          .map((r) => ({
            name: r.name + " · " + (r.reading || r.code),
            items: [...saved[r.code]].sort((a, b) => a - b)
              .map((n) => this.track(r.code, n))
              .filter(Boolean),
          }));
      } catch (e) {
        $("#count").textContent = e.message || "Could not read downloads";
        return;
      }
    }
    rows.replaceChildren();
    tools.replaceChildren();
    $("#count").textContent = downloads
      ? "Stored on Home Assistant"
      : player.server ? "Saved on Home Assistant" : "Saved in this browser";
    if (!lists.length)
      rows.append(
        el(
          "p",
          downloads
            ? "Open a reciter to download individual surahs or a full recitation."
            : "Use the + icon beside any surah to create a playlist.",
          "empty",
        ),
      );
    for (const list of lists) {
      const group = el("details");
      group.open = lists.length === 1 || this.selected === list || this.selected === list.name;
      group.append(el("summary", list.name + " · " + list.items.length));
      if (!downloads && player.server) group.append(this.playlistControls(list));
      list.items.forEach((t, i) => {
        const row = el("div", null, "row");
        row.append(
          this.playButton(t, list.items, i, downloads
            ? { source: "downloads" }
            : { source: "playlist", source_name: list.name }),
          el("strong", t.title, "grow"),
          this.plus(t),
        );
        if (!downloads)
          row.append(
            button(
              "Remove from playlist",
              () => {
                if (player.server) return this.editPlaylist(list, i);
                list.items.splice(i, 1);
                this.selected = list;
                if (!list.items.length) lists.splice(lists.indexOf(list), 1);
                store("lists", lists);
                this.collection();
              },
              "",
              "close",
            ),
          );
        if (!downloads && player.server) {
          const up = button("Move up", () => this.editPlaylist(list, i, -1), "", "chevron-up");
          const down = button("Move down", () => this.editPlaylist(list, i, 1), "", "chevron-down");
          up.disabled = i === 0;
          down.disabled = i === list.items.length - 1;
          row.append(up, down);
        }
        group.append(row);
      });
      rows.append(group);
    }
    this.feedback();
  }
  service(out, service, extra = {}) {
    return this.h.callService("media_player", service, {
      entity_id: out,
      ...extra,
    });
  }
  paired(a, b) {
    if (!a || !b || a === b) return false;
    const x = this.h.states[a]?.attributes,
      y = this.h.states[b]?.attributes;
    if (
      x?.source_entity_id === b ||
      y?.source_entity_id === a ||
      x?.mass_player_id === b ||
      y?.mass_player_id === a
    )
      return true;
    const ma = this.isMA(a) ? a : this.isMA(b) ? b : null;
    const direct = ma === a ? b : a;
    return (
      !!ma &&
      this.h.entities?.[direct]?.platform === "esphome" &&
      direct === ma + "_speaker"
    );
  }
  route(wanted) {
    if (wanted === "") return "";
    const ids = Object.keys(this.h.states).filter(
      (id) =>
        id.startsWith("media_player.") &&
        !["unavailable", "unknown"].includes(this.h.states[id].state) &&
        this.h.states[id].attributes.supported_features & 512,
    );
    if (wanted !== null) {
      if (ids.includes(wanted)) return wanted;
      const paired = ids.filter((id) => this.paired(id, wanted));
      return paired.length === 1 ? paired[0] : "";
    }
    const ma = ids.filter((id) => this.isMA(id));
    if (ma.length === 1) return ma[0];
    if (!ma.length) {
      const direct = ids.filter(
        (id) => this.h.entities?.[id]?.platform === "esphome",
      );
      if (direct.length === 1) return direct[0];
    }
    return "";
  }
  transfer(out) {
    if (player.server) return this.selectOutputs(out ? [out] : []);
    progress();
    if (player.out === out) return;
    if (
      !player.title ||
      ["Resume", "Finished", "Playback failed"].includes(player.phase)
    ) {
      store("output", out);
      player.preference = out;
      Object.assign(player, {
        out,
        sourceId: null,
        session: null,
        expected: null,
        upcoming: null,
      });
      persist();
      notify();
      return;
    }
    if (player.phase === "Loading…") {
      this.$("#out").value = player.out;
      return;
    }
    const paused =
      player.phase === "Paused" ||
      this.h.states[player.out]?.state === "paused";
    this.begin(
      player.track,
      player.queue,
      player.index,
      out,
      player.pos,
      paused,
      true,
    );
  }
  begin(track, queue, index, out, pos = 0, paused = false, manual = false, origin = player) {
    const p = player;
    if (out && !p.server && !p.serverUnavailable && this.h.callWS) {
      return Promise.resolve(this.pollPlayback()).then(() => {
        if (p.server || p.serverUnavailable) return this.begin(track, queue, index, out, pos, paused, manual, origin);
      });
    }
    if (p.server && out) {
      const outputs = p.preferredOutputs?.length ? p.preferredOutputs : [out];
      return this.startSpeakers(queue, index, pos, outputs, origin);
    }
    if (p.server) p.browserSelected = true;
    if (
      out &&
      pos > 0 &&
      !(this.h.states[out]?.attributes.supported_features & 2)
    ) {
      if (
        !confirm(
          label(
            this.h,
            this.h.states[out] || { attributes: {}, entity_id: out },
          ) +
            " cannot seek to " +
            clock(pos) +
            ". Start from the beginning instead?",
        )
      ) {
        this.$("#out").value = player.out;
        return;
      }
      pos = 0;
    }
    const seq = ++p.seq,
      old = {
        out: p.out,
        phase: p.phase,
        title: p.title,
        track: p.track,
        pos: p.pos,
        len: p.len,
        queue: p.queue,
        source: p.source,
        source_name: p.source_name,
        index: p.index,
        upcoming: p.upcoming,
        sourceId: p.sourceId,
        expected: p.expected,
        session: p.session,
        local: p.local,
        pending: p.pending,
      };
    p.owner = this;
    Object.assign(p, {
      title: track.title,
      track,
      out,
      queue: [...queue],
      source: origin.source || "queue",
      source_name: origin.source_name,
      index,
      pos,
      len: pos ? p.len : 0,
      phase: "Loading…",
      sourceId: null,
      pending: null,
      stamp: 0,
      session: null,
      expected: null,
      upcoming: null,
      wasPlaying: false,
    });
    notify();
    return this.run(async () => {
      let started = false;
      try {
        const file = await this.req("audio", track.code, track.n);
        if (seq !== p.seq) return;
        p.local = file.local;
        if (out) {
          p.previousId = identity(
            this.h.states[out]?.attributes.media_content_id,
          );
          p.expected = identity(file.media_id || file.url);
          await this.service(out, "play_media", {
            ...(this.isMA(out) ? { enqueue: "replace" } : {}),
            media_content_id: file.media_id || file.url,
            media_content_type: "music",
          });
          if (seq !== p.seq) return;
          started = true;
          p.audio.pause();
          p.audio.removeAttribute("src");
          p.audio.load();
          p.phase = "Sent to speaker";
          p.provisional = Date.now() + 10000;
          p.savedAt = 0;
        } else {
          p.audio.src = file.url;
          if (pos) p.audio.currentTime = pos;
          if (!paused) await p.audio.play();
          if (seq !== p.seq) return;
          started = true;
          p.phase = paused ? "Paused" : "Playing";
        }
        notify();
        if (manual) {
          store("output", out);
          p.preference = out;
        }
        if (old.out && old.out !== out && old.phase === "Sent to speaker") {
          const same = this.paired(old.out, out);
          if (!same) await this.service(old.out, "media_stop");
        }
        if (seq !== p.seq) return;
        if (out && pos) {
          if (this.h.states[out]?.attributes.supported_features & 2) {
            for (
              let i = 0;
              i < 30 && this.h.states[out]?.state !== "playing";
              i++
            )
              await new Promise((r) => setTimeout(r, 150));
            if (seq !== p.seq) return;
            await this.sendSeek(pos);
          } else {
            p.pos = 0;
            this.$("#msg").textContent =
              "This output cannot seek. Started from the beginning.";
          }
        }
        if (out && paused) await this.service(out, "media_pause");
        if (seq !== p.seq) return;
        persist();
        notify();
        if (out && this.isMA(out)) this.queueNext();
        if (out && !this.isMA(out) && !p.len) {
          const probe = new Audio();
          probe.preload = "metadata";
          probe.onloadedmetadata = () => {
            if (p.seq === seq && Number.isFinite(probe.duration)) {
              p.len = probe.duration;
              notify();
            }
            probe.removeAttribute("src");
            probe.load();
          };
          probe.src = file.url;
        }
        this.profile = await this.req("played", track.code, track.n);
      } catch (e) {
        if (seq !== p.seq) return;
        if (!started) {
          if (old.title) Object.assign(p, old);
          else p.phase = "Playback failed";
        }
        notify();
        throw e;
      }
    });
  }
  isMA(out) {
    const a = this.h.states[out]?.attributes;
    return (
      this.h.entities?.[out]?.platform === "music_assistant" ||
      a?.mass_player_type ||
      a?.mass_player_id
    );
  }
  async queueNext() {
    const p = player,
      { seq, out, index } = p,
      t = p.queue[index + 1];
    if (
      !out ||
      !this.isMA(out) ||
      !t ||
      p.upcoming ||
      p.phase !== "Sent to speaker"
    )
      return;
    try {
      const file = await this.req("audio", t.code, t.n);
      if (seq !== p.seq || index !== p.index || p.phase !== "Sent to speaker")
        return;
      const uri = file.media_id || file.url;
      await this.service(out, "play_media", {
        media_content_id: uri,
        media_content_type: "music",
        enqueue: "add",
      });
      if (seq === p.seq && index === p.index) {
        p.upcoming = { id: identity(uri), local: file.local };
        persist();
      }
    } catch (e) {
      if (seq === p.seq)
        this.$("#msg").textContent =
          "Could not queue the next surah. " + (e.message || "");
    }
  }
  move(delta) {
    if (this.serverActive()) return this.playback(delta < 0 ? "previous" : "next");
    const i = player.index + delta,
      t = player.queue[i];
    if (t) this.begin(t, player.queue, i, player.out);
  }
  toggle() {
    if (this.serverActive()) return this.playback(player.server.status === "playing" ? "pause" : "resume");
    const p = player;
    if (!p.track || p.phase === "Loading…") return;
    if (
      p.out &&
      p.phase === "Sent to speaker" &&
      ["playing", "paused", "buffering"].includes(this.h.states[p.out]?.state)
    ) {
      return this.run(() =>
        this.service(
          p.out,
          this.h.states[p.out].state === "paused"
            ? "media_play"
            : "media_pause",
        ),
      );
    }
    if (!p.out && ["Playing", "Buffering", "Paused"].includes(p.phase))
      return this.run(() =>
        p.phase === "Paused" ? p.audio.play() : p.audio.pause(),
      );
    this.begin(p.track, p.queue, p.index, p.server ? this.$("#out").value : p.out, p.pos);
  }
  async sendSeek(pos) {
    const p = player,
      old = p.pos;
    markSeek(pos);
    const request = p.pending;
    try {
      await this.service(p.out, "media_seek", { seek_position: pos });
    } catch (e) {
      if (request && p.pending === request) {
        p.pending = null;
        p.pos = old;
        notify();
      }
      throw e;
    }
  }
  seek(seconds) {
    const pos = Math.max(0, Math.min(player.len || Infinity, seconds));
    if (this.serverActive()) return this.playback("seek", { position: Math.max(0, Math.min(player.server.duration || Infinity, seconds)) });
    this.run(async () => {
      if (player.phase === "Resume" || player.phase === "Finished")
        player.phase = "Resume";
      else if (player.out) return this.sendSeek(pos);
      else player.audio.currentTime = pos;
      player.pos = pos;
      persist();
      notify();
    });
  }
  feedback() {
    if (!this.h) return;
    progress();
    const p = player,
      $ = this.$,
      request = p.requestedQueue,
      server = request || (this.serverActive() ? p.server : null),
      item = request?.items[request.index],
      track = item ? (this.data && this.track(item.code, item.n)) || item
        : server ? this.serverTrack() : p.track,
      title = item ? track.title || "Surah " + item.n : server ? track?.title : p.title,
      phase = request ? "Loading…" : server ? playbackPhases[server.status] : p.phase,
      pos = server ? server.position || 0 : p.pos,
      len = server ? server.duration || 0 : p.len,
      out = (p.preferredOutputs || server?.outputs || [p.out])[0] || "",
      x = this.h.states[out];
    $("#outputs").hidden = $("#settings").hidden = !p.server;
    const outputCount = (p.preferredOutputs || server?.outputs)?.length || 0;
    $("#outputs").textContent = outputCount > 1 ? "Speakers (" + outputCount + ")" : "Speakers";
    $("#out").disabled = $("#outputs").disabled = $("#settings").disabled = p.serverBusy;
    if (!server && out && phase === "Sent to speaker" && Date.now() - p.savedAt > 3000) {
      persist();
      p.savedAt = Date.now();
    }
    if ($("#out").value !== out && (!out || x)) $("#out").value = out;
    const state =
      phase === "Sent to speaker"
        ? {
            playing: "Playing",
            buffering: "Buffering",
            paused: "Paused",
            idle: "Resume",
            unavailable: "Unavailable",
          }[x?.state] || phase
        : phase;
    const playing = ["Playing", "Buffering"].includes(state),
      spinning = phase === "Loading…" || state === "Buffering",
      loading = phase === "Loading…" || p.serverBusy;
    const external = server?.status === "interrupted" && x?.state === "playing";
    $("#now").textContent =
      external ? (x.attributes.media_title || "Other audio") : title || (this.compact ? "Quran Library" : "Choose a surah");
    $("#phase").textContent = [
      external ? "Playing outside Quran Library" : state,
      !server && p.pending ? "Seeking…" : "",
      !server && !spinning && p.local && title ? "Downloaded" : "",
      ...(server ? server.outputs.map((id) => this.h.states[id] ? label(this.h, this.h.states[id]) : id) : [x?.attributes.friendly_name]),
      p.serverError || server?.error,
    ]
      .filter(Boolean)
      .join(" · ");
    $("#phase").title = $("#phase").textContent;
    $("#transport").hidden = !title || external;
    const items = server ? server.items : p.queue;
    const index = server ? server.index : p.index;
    const wraps = server?.mode === "repeat_all" && items.length > 1;
    $("#prev").disabled = (!wraps && !items[index - 1]) || loading;
    $("#next").disabled = (!wraps && !items[index + 1]) || loading;
    $("#prev").onclick = () => this.move(-1);
    $("#next").onclick = () => this.move(1);
    const icon = playing ? "pause" : "play";
    $("#toggle").hidden = !title;
    $("#toggle").disabled = loading;
    $("#toggle").setAttribute("aria-busy", String(spinning));
    $("#toggle").setAttribute("aria-label", spinning ? state : playing ? "Pause" : "Resume");
    $("#toggle ha-icon").setAttribute("icon", "mdi:" + icon);
    $("#toggle").onclick = () => this.toggle();
    $("#halt").hidden = !title;
    $("#halt").disabled = loading;
    $("#halt").onclick = () =>
      server ? this.playback("stop") : this.run(async () => {
        ++p.seq;
        p.wasPlaying = false;
        p.upcoming = null;
        if (
          out &&
          phase === "Sent to speaker" &&
          ["Playing", "Paused", "Buffering"].includes(state)
        )
          await this.service(out, "media_stop");
        p.audio.pause();
        p.audio.removeAttribute("src");
        p.audio.load();
        Object.assign(p, {
          phase: "Resume",
          pos: 0,
          sourceId: null,
          session: null,
          expected: null,
          pending: null,
        });
        persist();
        notify();
      });
    const seek = $("#seek"),
      enabled = server
        ? server.outputs.length && server.outputs.every((id) => this.h.states[id]?.attributes.supported_features & 2)
        : !p.out || !!(x?.attributes.supported_features & 2);
    $("#timeline").hidden = !title || !len || external;
    if (!this.drag) $("#elapsed").textContent = clock(pos);
    $("#length").textContent = clock(len);
    if (!this.drag) {
      seek.max = len;
      seek.value = pos;
    }
    $("#rew").disabled =
      $("#fwd").disabled =
      seek.disabled =
        !enabled || loading;
    $("#rew").onclick = () => this.seek(pos - 15);
    $("#fwd").onclick = () => this.seek(pos + 15);
    seek.onpointerdown = () => (this.drag = true);
    seek.oninput = () => {
      this.drag = true;
      $("#elapsed").textContent = clock(+seek.value);
    };
    seek.onpointercancel = seek.onblur = () => (this.drag = false);
    seek.onchange = () => {
      this.drag = false;
      this.seek(+seek.value);
    };
    const id = external || (!request && server && !["playing","paused"].includes(server.status)) ? "" : track?.code + ":" + track?.n;
    const rowId = JSON.stringify([id, icon, index, server?.revision, p.seq, spinning, loading]);
    if (this.rowId !== rowId || this.lastRow !== $("#rows").firstChild) {
      this.rowId = rowId;
      this.lastRow = $("#rows").firstChild;
      for (const b of this.shadowRoot.querySelectorAll("[data-track]")) {
        const active = b.dataset.track === id && b.matchesQueue();
        b.closest(".row")?.classList.toggle("current", active);
        if (active) b.setAttribute("aria-current", "true");
        else b.removeAttribute("aria-current");
        b.disabled = p.serverBusy || (active && loading);
        b.setAttribute("aria-busy", String(active && spinning));
        b.querySelector("ha-icon").setAttribute(
          "icon",
          "mdi:" + (active ? icon : "play"),
        );
        b.setAttribute(
          "aria-label",
          active && spinning ? state + " " + title : active && playing ? "Pause " + title : b.title,
        );
      }
    }
  }
  draw() {
    const rows = this.$("#rows");
    rows.replaceChildren();
    const q = norm(this.$("#query").value);
    for (const s of this.data.chapters) {
      if (
        !this.rec.numbers.includes(s.n) ||
        (q &&
          Number(q) !== s.n &&
          !norm(s.name).includes(q) &&
          !norm(s.arabic).includes(q) &&
          !norm("al " + s.name).includes(q))
      )
        continue;
      const row = el("div", null, "row");
      row.append(
        el("span", String(s.n).padStart(3, "0"), "num"),
        this.playButton(this.track(this.rec.code, s.n)),
        el("strong", s.name, "grow"),
        el("span", s.arabic, "arabic"),
      );
      row.append(this.plus(this.track(this.rec.code, s.n)));
      if (this.data.downloads) {
        const saved = this.saved.includes(s.n);
        const save = button(
          (saved ? "Saved " : "Save ") + s.name,
          () => this.save(s.n),
          "",
          saved
            ? "check"
            : this.busy &&
                this.job?.code === this.rec.code &&
                this.job.current === s.n
              ? "progress-download"
              : "download-outline",
        );
        save.disabled = saved || !!this.busy;
        row.append(save);
      }
      rows.append(row);
    }
    if (!rows.children.length)
      rows.textContent = "No matching surahs for this recitation.";
    this.feedback();
  }
}
if (!customElements.get("quran-library-panel"))
  customElements.define("quran-library-panel", QuranPanel);

if (!customElements.get("quran-resume-card"))
  customElements.define(
    "quran-resume-card",
    class extends QuranPanel {
      setConfig() {
        this.compact = true;
        this.classList.add("compact");
      }
      getCardSize() {
        return 2;
      }
    },
  );
