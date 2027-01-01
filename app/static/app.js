"use strict";
const $ = (s, el) => (el || document).querySelector(s), $$ = (s, el) => [...(el || document).querySelectorAll(s)];
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
const NAME = { youtube: "YouTube", twitch: "Twitch", kick: "Kick" }, SITES = Object.keys(NAME);
const QUALITY = { "1080p60": "Up to 1080p, 60 fps", "1080p30": "Up to 1080p, 30 fps", "720p60": "Up to 720p, 60 fps", "720p30": "Up to 720p, 30 fps", "480p": "Up to 480p", "360p": "Up to 360p" };
const OFFLINE = { smart: "Automatic: old streams for streamers, videos for YouTubers", auto: "Play their YouTube channel, or old streams if they have none", first: "Play their old streams, or their YouTube channel if they have none", screen: "Show \"Offline\"", streams: "Only play old streams", videos: "Only play YouTube videos" };
const RESUME = { yes: "Newest first, and pick up where I left off", random: "Random, and pick up where I left off", no: "Keep going like real TV, even when I'm not watching" };
const KEEP = { close: "Until I close the browser", day: "1 day", week: "1 week", month: "30 days", always: "Unlimited, until I sign out" };
const dur = s => s >= 3600 ? Math.floor(s / 3600) + " h " + Math.floor(s % 3600 / 60) + " min" : s >= 60 ? Math.floor(s / 60) + " min" : Math.round(s) + " s";
const at = s => (s >= 3600 ? Math.floor(s / 3600) + ":" : "") + String(Math.floor(s / 60) % 60).padStart(s >= 3600 ? 2 : 1, "0") + ":" + String(Math.floor(s) % 60).padStart(2, "0");
const big = n => n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "K" : Number(n).toLocaleString();
const options = (o, now) => Object.keys(o).map(k => '<option value="' + k + '"' + (k === now ? " selected" : "") + ">" + esc(o[k]) + "</option>").join("");
let D = null, timer = 0, drawn = "";

async function api(path, body) {
  let r, j;
  try {
    r = await fetch(path, body === undefined ? { cache: "no-store" } : { method: "POST", headers: { "Content-Type": "application/json", "X-Dash": "1" }, body: JSON.stringify(body) });
    j = await r.json();
  } catch (e) { throw new Error("Can't reach Streamer TV. Is it still running?"); }
  if (r.status === 401 && path !== "/api/login") { D = null; start(); }
  if (!r.ok) throw new Error(j.error || "Something went wrong");
  return j;
}
function toast(text, bad) {
  const t = $("#toast"); t.textContent = text; t.className = bad ? "show bad" : "show";
  clearTimeout(toast.t); toast.t = setTimeout(() => { t.className = ""; }, bad ? 6000 : 3000);
}
// Runs a button's job once, shows it's busy, and says what went wrong next to it
async function busy(btn, words, job) {
  if (btn.disabled) return;
  const old = btn.textContent, err = $(".err", btn.closest("form,.card,.box") || document);
  if (err) err.textContent = "";
  btn.disabled = true; btn.textContent = words;
  try { await job(); } catch (e) { if (err) err.textContent = e.message; else toast(e.message, true); }
  btn.disabled = false; btn.textContent = old;
}
const how = v => v === "random" ? v : v ? "yes" : "no", unhow = v => v === "random" ? v : v === "yes";
const low = t => t[0].toLowerCase() + t.slice(1);
const plain = t => t.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
const pic = (name, url) => '<span class="pic" aria-hidden="true">' + esc((name || "?")[0].toUpperCase()) + (url ? '<img src="' + esc(url) + '" alt="" loading="lazy" referrerpolicy="no-referrer">' : "") + "</span>";
document.addEventListener("error", e => { if (e.target.tagName === "IMG" && e.target.closest(".pic")) e.target.remove(); }, true);

// Sign in

function gate(first) {
  closeBox(); drawn = "";
  let last = "month"; try { last = localStorage.keep || last; } catch (e) { /* private window */ }
  $("#app").innerHTML = '<form class="card gate"><h1>' + (first ? "Welcome! Pick a password" : "Sign in") + "</h1>" + (first ? '<p class="dim" style="margin-top:6px">You\'ll use it to open this page.</p>' : "") +
    '<label>Password<input type="password" name="p" autocomplete="' + (first ? "new-password" : "current-password") + '"' + (first ? ' minlength="8"' : "") + " required></label>" +
    (first ? '<label>Once more<input type="password" name="q" autocomplete="new-password" required></label>' : "") +
    '<label>Remember me on this device<select name="keep">' + options(KEEP, last) + '</select></label><p class="err" role="alert"></p><button class="btn main">' + (first ? "Save" : "Sign in") + "</button></form>";
  const f = $("form"); f.p.focus();
  f.onsubmit = e => { e.preventDefault(); busy($("button", f), "One moment", async () => {
    if (first && f.p.value !== f.q.value) throw new Error("Those two don't match");
    await api(first ? "/api/setup" : "/api/login", { password: f.p.value, keep: f.keep.value });
    try { localStorage.keep = f.keep.value; } catch (x) { /* private window */ }
    await start();
  }); };
}
async function start() {
  clearInterval(timer);
  let s; try { s = await api("/api/state"); } catch (e) { $("#app").innerHTML = '<p class="wait">' + esc(e.message) + "</p>"; setTimeout(start, 5000); return; }
  if (!s.setup) return gate(true);
  if (!s.in) return gate(false);
  await load(); timer = setInterval(load, 10000);
}
async function load() {
  try { D = await api("/api/data"); } catch (e) { if (D && !load.lost) toast(e.message, true); load.lost = true; return; }
  load.lost = false; draw();
}
const page = () => ({ "#settings": "settings", "#plex": "plex" })[location.hash] || "home";

function draw() {
  if (!D) return;
  const p = page();
  if (!$("#main")) {
    $("#app").innerHTML = '<header><div class="brand"><img src="/static/icon.svg" alt=""><h1>Streamer TV</h1></div><nav aria-label="Pages"></nav><button type="button" class="btn quiet out">Sign out</button></header><main id="main"></main><footer></footer>';
    $(".out").onclick = () => leave(false); drawn = "";
  }
  $("nav").innerHTML = [["home", "", "Streamers"], ["settings", "settings", "Settings"], ["plex", "plex", "Add to Plex"]].map(x => '<a href="#' + x[1] + '"' + (x[0] === p ? ' aria-current="page"' : "") + ">" + x[2] + "</a>").join("");
  $("footer").innerHTML = "Version " + esc(D.version) + ' \u00B7 <a href="https://github.com/NerdysMods/streamer-tv/releases" target="_blank" rel="noopener noreferrer">What\'s new</a>';
  if (p === "home") { if (drawn !== "home") { home(); drawn = "home"; } lists(); }
  else if (drawn !== p) { drawn = p; (p === "settings" ? settings : plexPage)($("#main")); }
}
async function leave(all) { try { await api("/api/logout", { all }); } catch (e) { return toast(e.message, true); } D = null; location.hash = ""; start(); }
addEventListener("hashchange", () => { scrollTo(0, 0); draw(); });

// Streamers

function home() {
  $("#main").innerHTML = (D.missing.length ? '<p class="note">Missing: ' + esc(D.missing.join(", ")) + ". Streams won't play until the container is rebuilt.</p>" : "") +
    '<form class="card" id="add"><h2>Add a streamer or YouTuber</h2><p class="dim">Type their name, or paste a link from Twitch, Kick or YouTube.</p><div class="add"><input name="t" placeholder="Name or link" aria-label="Link or name" autocomplete="off" spellcheck="false" required><button class="btn main">Find</button></div><p class="err" role="alert"></p><div class="res"></div></form>' +
    '<section id="tell"></section><section id="now"></section><section id="all"></section>';
  const f = $("#add");
  f.onsubmit = e => { e.preventDefault(); if (f.t.value.trim()) busy($(".add .btn", f), "Looking", async () => found(f, await api("/api/find", { text: f.t.value }))); };
}
const CHECK = '<svg class="ck" viewBox="0 0 24 24" role="img" aria-label="Verified"><title>Verified</title><path d="M12 1l2.6 2.1 3.3-.3 1.1 3.1 2.8 1.8-.8 3.2 1.4 3-2.4 2.3-.2 3.4-3.3.7-1.9 2.8L12 21.9l-3.1 1.2-1.9-2.8-3.3-.7-.2-3.4L1.1 13.9l1.4-3-.8-3.2 2.8-1.8 1.1-3.1 3.3.3z" fill="#3b9cff"/><path d="M7.5 12.2l3 3 6-6.2" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const fans = x => x.fans ? big(x.fans) + (x.site === "youtube" ? " subscribers" : " followers") : "";
function found(f, r) {
  const box = $(".res", f), pick = { ...r.pick }, open = {}; let vids = true;
  const draw = () => {
    const one = SITES.map(s => pick[s] && r.found[s].find(x => x.id === pick[s])).filter(Boolean), main = one.find(x => x.site === r.sure) || [...one].sort((a, b) => b.verified - a.verified || b.fans - a.fans)[0];
    const have = main && D.channels.find(c => one.some(x => c[x.site] === x.id));
    box.innerHTML = SITES.map(s => {
      const l = r.found[s], cut = open[s] ? l : l.filter((x, i) => i < 3 || pick[s] === x.id);
      return "<h3>" + NAME[s] + "</h3>" + (l.length ? '<div class="found">' + cut.map(x => '<button type="button" class="hit" data-s="' + s + '" data-id="' + esc(x.id) + '" aria-pressed="' + (pick[s] === x.id) + '"><i class="dot"></i>' + pic(x.name, x.image) + '<span class="txt"><b>' + esc(x.name) + (x.verified ? CHECK : "") + "</b><small>" + [fans(x), LINK[s]({ [s]: x.id, handle: x.handle })].filter(Boolean).map(esc).join(" \u00B7 ") + (x.live ? ' \u00B7 <span class="now">live now</span>' : "") + "</small></span></button>").join("") + "</div>" +
        (l.length > cut.length ? '<button type="button" class="btn quiet more" data-more="' + s + '">Show ' + (l.length - cut.length) + " more</button>" : "") : '<p class="dim">' + (r.failed.includes(NAME[s]) ? NAME[s] + " didn't answer. Try again in a minute" : "Nobody like that here") + "</p>");
    }).join("") + '<p class="dim" style="margin-top:14px">Pick the right one on each site. They become one channel.' + (have ? " You already have " + esc(have.name) + "." : "") + "</p>" + (pick.youtube ? '<label class="tick"><input type="checkbox" name="vids"' + (vids && one.length === 1 || vids === 2 ? " checked" : "") + "><span>Play their videos when they're not live<small>Good for YouTubers who never stream</small></span></label>" : "") + '<div class="acts"><button type="button" class="btn main put"' + (main ? "" : " disabled") + ">" + (main ? "Add " + esc(main.name) : "Pick someone") + '</button><button type="button" class="btn quiet no">Cancel</button></div>';
    $$("[data-id]", box).forEach(b => { b.onclick = () => { const s = b.dataset.s; if (pick[s] === b.dataset.id) delete pick[s]; else pick[s] = b.dataset.id; draw(); const n = $$("[data-id]", box).find(x => x.dataset.s === s && x.dataset.id === b.dataset.id); if (n) n.focus(); }; });
    $$("[data-more]", box).forEach(b => { b.onclick = () => { open[b.dataset.more] = true; draw(); }; });
    const v = $("[name=vids]", box); if (v) v.onchange = () => { vids = v.checked ? 2 : false; };
    $(".no.btn", box).onclick = () => { box.innerHTML = ""; f.reset(); };
    $(".put", box).onclick = e => busy(e.target, "Adding", async () => {
      const c = { name: main.name, image: main.image || (one.find(x => x.image) || {}).image || "", verified: one.some(x => x.verified) }; if (v && v.checked) c.offline = "videos";
      one.forEach(x => { c[x.site] = x.id; if (x.site === "youtube") c.handle = x.handle || ""; });
      await api("/api/channel", c); box.innerHTML = ""; f.reset(); toast(c.name + " added"); await load(); setTimeout(load, 3000);
    });
  };
  draw();
}
function lists() {
  const w = D.watching.length ? '<div class="head"><h2>Playing now</h2></div><div class="list">' + D.watching.map(x => '<div class="w"><div class="txt"><b>' + esc(x.name) + "</b><small>" + esc(x.playing) + (x.title ? ": " + esc(x.title) : "") + "</small><small>" + [x.size, x.mbps + " Mbps", dur(x.secs), x.chat === null ? "" : "chat held back " + x.chat + " s to match"].filter(Boolean).join(" \u00B7 ") + '</small></div><button type="button" class="btn" data-stop="' + x.id + '">Stop</button></div>').join("") + "</div>" : "";
  if (dragging) return;
  if (moved && (moved.length !== D.channels.length || !D.channels.every(c => moved.includes(c.id)))) moved = null; // someone was added or removed
  const nums = D.channels.map(c => c.num).sort((a, b) => a - b), l = moved ? moved.map((id, i) => ({ ...D.channels.find(c => c.id === id), num: nums[i] })) : [...D.channels].sort((a, b) => a.num - b.num), live = l.filter(c => c.best).length;
  const all = '<div class="head"><h2>Your streamers</h2>' + (l.length ? '<span class="dim">' + (live ? live + " of " + l.length + " live" : "nobody live right now") + (l.length > 1 ? " \u00B7 drag the dots to move someone" : "") + "</span>" : "") + "</div>" + (l.length ? '<div class="list order">' + l.map(c => {
    const v = c.live[c.best], bad = Object.keys(c.problems)[0];
    return '<div class="line" data-row="' + c.id + '">' + (l.length > 1 ? '<button type="button" class="grab" title="Drag to move" aria-label="Move ' + esc(c.name) + '. Drag, or press the up and down arrow keys">' + DOTS + "</button>" : "") + '<button type="button" class="ch' + (v ? " on" : "") + (c.on ? "" : " off") + '" data-ch="' + c.id + '"><span class="no n">' + c.num + "</span>" + pic(c.name, c.image && "/img/" + c.id + ".jpg") + '<span class="txt"><b>' + esc(c.name) + (c.verified ? CHECK : "") + "</b><small>" + esc(!c.on ? "Turned off" : v ? v.title : bad ? NAME[bad] + ": " + c.problems[bad] : !c.checked ? "Checking" : c.now === "Offline" ? "Offline" : c.waits !== null ? (c.waits > 20 ? "Picks up at " + at(c.waits) + " in: " : "Up next: ") + c.now : (c.old ? "Old stream: " : "Playing: ") + c.now) + "</small>" +
      (v && (v.game || v.viewers) ? "<small>" + [v.game, v.viewers ? big(v.viewers) + " watching" : ""].filter(Boolean).map(esc).join(" \u00B7 ") + "</small>" : "") + '</span><span class="st"><span class="tag ' + (v ? 'live">LIVE' : c.on && c.checked && c.now !== "Offline" ? 'vid">' + (c.old ? "RERUN" : "VIDEOS") : 'no">OFF') + '</span><span class="sites">' +
      SITES.filter(s => c[s]).map(s => '<span class="s' + (c.live[s] ? " up" : "") + (s === c.best ? " pick" : "") + '">' + NAME[s] + "</span>").join("") + "</span></span></button></div>";
  }).join("") + "</div>" + (moved ? '<div class="keep"><span>Channels moved</span><button type="button" class="btn main" data-keep="1">Save order</button><button type="button" class="btn" data-keep="">Cancel</button></div>' : "") : '<div class="card empty"><b>Nobody here yet</b>Add the first one above.</div>');
  const tell = D.stale && D.channels.length && (D.seen_plex || D.settings.plex.url) && !(D.settings.plex.set && !(D.pushed && D.pushed.err)) ? '<div class="note tell"><span><b>Plex doesn\'t know about your latest changes yet.</b>' + (D.settings.plex.set ? " " + esc(D.pushed.err) : "") + '</span><button type="button" class="btn main" data-tell>Update Plex</button></div>' : "";
  for (const [id, h] of [["#tell", tell], ["#now", w], ["#all", all]]) { const el = $(id); if (el.dataset.h !== h) { const a = el.contains(document.activeElement) && document.activeElement, at = a && a.dataset.ch, grip = a && a.classList.contains("grab") && a.closest("[data-row]").dataset.row; el.innerHTML = h; el.dataset.h = h; const b = at ? $('[data-ch="' + at + '"]') : grip ? $('[data-row="' + grip + '"] .grab') : null; if (b) b.focus({ preventScroll: true }); if (id === "#all") $$(".grab", el).forEach(grip_); } }
}

// Moving channels around. Nothing changes until Save order is pressed
const DOTS = '<svg width="12" height="18" aria-hidden="true">' + [3, 9, 15].map(y => '<circle cx="3" cy="' + y + '" r="1.6"/><circle cx="9" cy="' + y + '" r="1.6"/>').join("") + "</svg>";
let moved = null, dragging = false;
function dropped() {
  const now = $$(".order .line").map(r => r.dataset.row), was = [...D.channels].sort((a, b) => a.num - b.num).map(c => c.id);
  moved = now.join() === was.join() ? null : now; dragging = false; $("#all").dataset.h = ""; lists();
}
function grip_(h) {
  const row = h.closest(".line"), list = row.parentElement;
  h.onpointerdown = e => {
    if (e.button) return; e.preventDefault(); let y = e.clientY, hold = y - row.getBoundingClientRect().top, frame = 0; dragging = true; row.classList.add("moving");
    const step = () => {
      if (!dragging) return;
      const edge = y < 80 ? -14 : y > innerHeight - 90 ? 14 : 0; if (edge) scrollBy(0, edge);
      const next = [...list.children].find(c => { if (c === row) return false; const r = c.getBoundingClientRect(); return y < r.top + r.height / 2; }) || null;
      if (next !== row.nextElementSibling) list.insertBefore(row, next);
      row.style.transform = ""; row.style.transform = "translateY(" + (y - hold - row.getBoundingClientRect().top) + "px)";
      frame = requestAnimationFrame(step);
    };
    const move = m => { if (m.pointerId === e.pointerId) y = m.clientY; }; frame = requestAnimationFrame(step);
    const end = keep => { cancelAnimationFrame(frame); removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", drop); row.classList.remove("moving"); row.style.transform = ""; if (keep) dropped(); else { dragging = false; $("#all").dataset.h = ""; lists(); } };
    const up = () => end(true), drop = () => end(false); // on the window, because the row itself moves around the page
    addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", drop);
  };
  h.onkeydown = e => {
    const up = e.key === "ArrowUp"; if (!up && e.key !== "ArrowDown") return; e.preventDefault();
    const sib = up ? row.previousElementSibling : row.nextElementSibling; if (!sib) return;
    list.insertBefore(row, up ? sib : sib.nextElementSibling); h.focus(); dropped(); const n = $('[data-row="' + row.dataset.row + '"]'); if (n) n.scrollIntoView({ block: "nearest" });
  };
}
// Connect Plex: opens Plex's own page, where you approve it. Then waits until that's done
function connectBox(el, done) {
  const S = D.settings.plex;
  if (S.set) {
    el.innerHTML = '<p><b class="ok">\u2713 Connected.</b> New and moved channels go to Plex by themselves.</p><p class="err" role="alert"></p><div class="acts" style="margin-top:12px"><button type="button" class="btn main up">Update Plex now</button><button type="button" class="btn quiet red cut">Disconnect</button></div>';
    $(".up", el).onclick = e => busy(e.target, "Updating", async () => { await api("/api/plex/reload", {}); await load(); toast("Done. Plex is reading the guide, give it a minute"); if (done) done(); });
    $(".cut", el).onclick = e => busy(e.target, "Disconnecting", async () => { await api("/api/settings", { plex: { forget: true } }); await load(); connectBox(el, done); });
    return;
  }
  el.innerHTML = '<p>Connect once, and Streamer TV switches on new channels and updates the order in Plex by itself.</p><label>Plex address<input name="purl" value="' + esc(S.url) + '" placeholder="http://192.168.1.20:32400" autocomplete="off" spellcheck="false"></label><p class="err" role="alert"></p><div class="acts" style="margin-top:14px"><button type="button" class="btn main go">Connect Plex</button></div><p class="hold" hidden style="margin-top:12px"></p>' +
    '<p class="dim" style="margin-top:12px">Plex\'s own page opens, where you sign in and approve it. That gives Streamer TV a key to your Plex account, so only do this on a Streamer TV you run yourself. The key stays on this machine, and you can take it back any time in Plex under Authorized Devices.</p>';
  const wait = $(".hold", el);
  $(".go", el).onclick = e => {
    const w = window.open("about:blank", "_blank"); // now, because browsers block it once we've waited for an answer
    busy(e.target, "Waiting for you in Plex", async () => {
      let r; try { r = await api("/api/plex/connect", { url: $("[name=purl]", el).value }); } catch (x) { if (w) w.close(); throw x; }
      if (w) { w.opener = null; w.location.href = r.url; }
      wait.innerHTML = 'Approve it on the page that opened, then come back here. <a href="' + esc(r.url) + '" target="_blank" rel="noopener noreferrer">Nothing opened?</a>'; wait.hidden = false;
      try {
        for (let i = 0; ; i++) {
          await new Promise(x => setTimeout(x, 2000)); if (!el.isConnected) return; if (i > 400) throw new Error("That took too long. Press Connect Plex again");
          const c = await api("/api/plex/check", {}); if (c.state !== "done") continue;
          await load(); toast(c.done ? "Connected. Plex is reading your channels, give it a minute" : "Connected. " + (c.err || ""), !c.done); connectBox(el, done); if (done && c.done) done(); return;
        }
      } finally { wait.hidden = true; }
    });
  };
}
const byHand = link => '<ol><li>' + (link ? '<a href="' + esc(link) + '" target="_blank" rel="noopener noreferrer">Open Plex</a>. It goes straight to <b>Live TV &amp; DVR</b>.' : "In Plex, open <b>Settings</b>, then <b>Live TV &amp; DVR</b>.") + '</li><li><b>Added someone new?</b> Under Streamer TV, press the orange <b>enabled</b>. Tick the box at the very top to switch them all on, and press <b>Save</b>.</li><li>On the right, press <b>Refresh Guide</b>. It takes about a minute.</li></ol>';
async function plexBox_(title, err) {
  let link = ""; try { link = (await api("/api/plex/where")).link; } catch (e) { /* the steps work without it */ }
  closeBox(); closeBox.back = null; const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = '<div class="box" role="dialog" aria-modal="true" aria-label="Update Plex"><h2>' + title + '</h2><p class="dim">Your changes are saved. Plex still has to hear about them.</p><p class="err" role="alert">' + esc(err || "") + '</p><div class="cb" style="margin-top:14px"></div>' + (D.settings.plex.set ? "" : "<details><summary>Do it by hand instead</summary>" + byHand(link) + '<div class="acts" style="margin-top:14px"><button type="button" class="btn did">I did it</button></div></details>') + '<div class="acts" style="margin-top:18px"><button type="button" class="btn x">Close</button></div></div>';
  document.body.appendChild(m); document.documentElement.style.overflow = "hidden"; $(".x", m).onclick = closeBox; m.onpointerdown = e => { if (e.target === m) closeBox(); };
  connectBox($(".cb", m), closeBox); const d = $(".did", m); if (d) d.onclick = e => busy(e.target, "OK", async () => { await api("/api/plex/did", {}); closeBox(); await load(); }); $(".cb .btn", m).focus();
}
async function saveOrder(b) {
  await busy(b, "Saving", async () => {
    const r = await api("/api/arrange", { ids: moved }); moved = null; await load();
    if (r.done) toast("Saved. Plex is reading the new order, give it a minute"); else plexBox_("Saved. Now update Plex", r.err);
  });
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-ch],[data-stop],[data-copy],[data-keep],[data-tell]"); if (!b) return;
  if (b.dataset.ch) edit(D.channels.find(c => c.id === b.dataset.ch));
  else if (b.dataset.tell !== undefined) plexBox_("Update Plex");
  else if (b.dataset.keep) saveOrder(b);
  else if (b.dataset.keep === "") { moved = null; lists(); }
  else if (b.dataset.stop) busy(b, "Stopping", async () => { await api("/api/stop", { id: b.dataset.stop }); await new Promise(r => setTimeout(r, 1200)); await load(); });
  else copy(b.dataset.copy);
});
async function copy(t) {
  try { await navigator.clipboard.writeText(t); } catch (e) { const a = document.createElement("textarea"); a.value = t; a.style.cssText = "position:fixed;opacity:0"; document.body.appendChild(a); a.select(); document.execCommand("copy"); a.remove(); }
  toast("Copied");
}

// A site order with up and down buttons. get() gives the list back
function orderBox(el, list) {
  const show = at => {
    el.innerHTML = list.map((s, i) => '<div class="or"><span class="dim">' + (i + 1) + "</span><b>" + NAME[s] + '</b><button type="button" class="btn" data-m="' + i + ',-1" aria-label="Move ' + NAME[s] + ' up"' + (i ? "" : " disabled") + '>\u2191</button><button type="button" class="btn" data-m="' + i + ',1" aria-label="Move ' + NAME[s] + ' down"' + (i < list.length - 1 ? "" : " disabled") + ">\u2193</button></div>").join("");
    $$("[data-m]", el).forEach(b => { b.onclick = () => { const [i, d] = b.dataset.m.split(",").map(Number); list.splice(i + d, 0, list.splice(i, 1)[0]); show([i + d, d]); }; });
    if (at) { const b = $('[data-m="' + at[0] + "," + at[1] + '"]', el); (b.disabled ? $('[data-m="' + at[0] + "," + -at[1] + '"]', el) : b).focus(); }
  };
  show(); return () => list.slice();
}

// Where chat and the site's name sit on the picture. Returns get(), which gives the layout back, and show(chat, mark)
const TALK = [["Mika", "#ff9bd2", "no way that just worked"], ["old_dave", "#7fb8ff", "I've been here since the 12 viewer days"], ["Ren", "#7fe08a", "LETS GOOO"], ["sofa_king", "#ffc04d", "what's the next stop?"], ["Jules", "#d59bff", "hi from Texas"], ["bean", "#5fd9d9", "clip that"], ["Tomas", "#ff7f7f", "the timing on that was perfect, do it again"], ["Kit", "#c8d64b", "gg"]];
const SPOTS = { "Top left": [1, 4], "Top right": [99, 4], "Bottom left": [1, 96], "Bottom right": [99, 96] };
function chatBox(el, look, back) {
  const l = { ...look }, slide = (n, label, min, max, unit) => "<label>" + label + ' <span class="dim" data-v="' + n + '"></span><input type="range" name="' + n + '" min="' + min + '" max="' + max + '" value="' + l[n] + '" data-u="' + unit + '"></label>';
  el.innerHTML = '<div class="stage"><div class="talk" tabindex="0" role="group" aria-label="Chat. Drag to move it, or use the arrow keys. Hold Shift with an arrow key to change its size"><div class="say">' +
    TALK.map(t => '<p><b style="color:' + t[1] + '">' + t[0] + ":</b> " + esc(t[2]) + "</p>").join("") + '</div><i class="corner" title="Drag to change the size"></i></div><div class="wm" tabindex="0" role="group" aria-label="The site\'s name. Drag to move it, or use the arrow keys. Hold Shift with an arrow key to change its size"><span class="pill"><i></i>YouTube</span><i class="corner" title="Drag to change the size"></i></div></div><p class="dim" style="margin-top:8px">Drag things where you want them. Pull a corner to change the size.</p><div class="ifmark">' + slide("mo", "How solid the site\'s name is", 10, 100, "%") + '</div><div class="ifchat"><div class="acts spots">' +
    Object.keys(SPOTS).map(k => '<button type="button" class="btn" data-spot="' + k + '">' + k + "</button>").join("") + '</div><div class="pair">' + slide("size", "Chat text size", 50, 250, "%") + slide("solid", "How solid the text is", 10, 100, "%") + slide("back", "Chat background", 0, 100, "%") + "</div>" +
    '<div class="pair"><label>Show chat from<select name="from">' + options({ same: "The site you're watching", all: "Every site they're live on" }, l.from) + '</select></label><label>Messages stay<select name="stay">' + options({ 0: "Until there's no room", 15: "15 seconds", 30: "30 seconds", 60: "1 minute" }, String(l.stay)) + "</select></label></div>" +
    '<label>Chat timing <span class="dim" data-v="nudge"></span><input type="range" name="nudge" min="-20" max="30" value="' + l.nudge + '" data-u=""><small>Chat matches the video by itself. Slide right if chat still reacts too early, left if it\'s late</small></label>' +
    '<label class="tick"><input type="checkbox" name="clean"' + (l.clean ? " checked" : "") + "><span>Hide bots and !commands</span></label></div>";
  const st = $(".stage", el), t = $(".talk", el), wm = $(".wm", el), clamp = (v, a, b) => Math.max(a, Math.min(b, v)), r1 = v => Math.round(v * 10) / 10;
  const show = () => {
    l.w = r1(clamp(l.w, 10, 100)); l.h = r1(clamp(l.h, 10, 100)); l.x = r1(clamp(l.x, 0, Math.min(90, 100 - l.w))); l.y = r1(clamp(l.y, 0, Math.min(90, 100 - l.h)));
    t.style.cssText = "left:" + l.x + "%;top:" + l.y + "%;width:" + l.w + "%;height:" + l.h + "%;font-size:" + Math.max(4, st.clientHeight * .024 * l.size / 100) + "px;--b:" + l.back / 100 + ";--t:" + l.solid / 100;
    l.ms = r1(clamp(l.ms, 2, 20)); wm.style.cssText = "font-size:" + st.clientHeight * l.ms / 100 * .62 + "px;height:" + l.ms + "%"; $(".pill", wm).style.opacity = l.mo / 100;
    l.mx = r1(clamp(l.mx, 0, Math.min(98, 100 - wm.offsetWidth / (st.clientWidth || 1) * 100))); l.my = r1(clamp(l.my, 0, Math.min(98, 100 - l.ms))); wm.style.left = l.mx + "%"; wm.style.top = l.my + "%";
    $$("[data-v]", el).forEach(s => { const i = $('[name="' + s.dataset.v + '"]', el); s.textContent = i.name === "nudge" ? (+i.value ? Math.abs(i.value) + " seconds " + (i.value > 0 ? "later" : "earlier") : "automatic") : i.value + i.dataset.u; });
  };
  const grab = box => { box.onpointerdown = e => {
    if (e.button) return; e.preventDefault(); box.focus({ preventScroll: true });
    const grow = e.target.classList.contains("corner"), b = st.getBoundingClientRect(), o = { ...l }, x = e.clientX, y = e.clientY, w0 = wm.offsetWidth;
    const move = m => { if (m.pointerId !== e.pointerId) return; const dx = (m.clientX - x) / b.width * 100, dy = (m.clientY - y) / b.height * 100; if (box === wm) { if (grow) l.ms = o.ms * Math.max(.2, 1 + (m.clientX - x) / w0); else { l.mx = o.mx + dx; l.my = o.my + dy; } } else if (grow) { l.w = Math.min(o.w + dx, 100 - l.x); l.h = Math.min(o.h + dy, 100 - l.y); } else { l.x = o.x + dx; l.y = o.y + dy; } show(); };
    const up = m => { if (m.pointerId !== e.pointerId) return; removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up); };
    addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
  }; };
  grab(t); grab(wm);
  wm.onkeydown = e => { const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]; if (!d) return; e.preventDefault(); if (e.shiftKey) l.ms += (d[0] || -d[1]) / 2; else { l.mx += d[0]; l.my += d[1]; } show(); };
  t.onkeydown = e => { const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]; if (!d) return; e.preventDefault(); if (e.shiftKey) { l.w += d[0]; l.h += d[1]; } else { l.x += d[0]; l.y += d[1]; } show(); };
  $$("[data-spot]", el).forEach(b => { b.onclick = () => { const [x, y] = SPOTS[b.dataset.spot]; l.x = x > 50 ? x - l.w : x; l.y = y > 50 ? y - l.h : y; show(); }; });
  $$("[name]", el).forEach(i => { i.oninput = () => { l[i.name] = i.type === "checkbox" ? i.checked : i.name === "from" ? i.value : +i.value; show(); }; });
  show(); new ResizeObserver(show).observe(st); backdrop(st, back);
  const get = () => ({ ...l });
  get.show = (chat, mark) => { t.hidden = !chat; wm.hidden = !mark; $(".ifchat", el).hidden = !chat; $(".ifmark", el).hidden = !mark; show(); };
  return get;
}
// Pictures for behind the chat box, straight from the sites: this streamer's, then whoever is live, then someone's latest video
const shots = first => [first, ...D.channels.filter(c => c.best), ...D.channels.filter(c => !c.best)].flatMap(c => c ? c.shots : []).slice(0, 12);
function backdrop(st, urls) {
  const next = () => {
    const u = urls.shift(); if (!u) return; const i = new Image();
    i.alt = ""; i.referrerPolicy = "no-referrer"; i.onerror = next; i.onload = () => { if (i.naturalWidth > 120) st.prepend(i); else next(); };  // YouTube sends a tiny gray one when it doesn't have it
    i.src = u;
  };
  next();
}

// One streamer's settings

function closeBox() { const m = $(".modal"); if (m) { m.remove(); document.documentElement.style.overflow = ""; if (closeBox.back && closeBox.back.isConnected) closeBox.back.focus(); } }
addEventListener("keydown", e => { if (e.key === "Escape") closeBox(); });
const LINK = { youtube: c => c.youtube ? "youtube.com/" + (c.handle || "channel/" + c.youtube) : "", twitch: c => c.twitch ? "twitch.tv/" + c.twitch : "", kick: c => c.kick ? "kick.com/" + c.kick : "" };
// Search box for the other channel that plays while a streamer is offline. Writes the choice into `to`
function pickSecond(el, to) {
  const draw = (l, note) => {
    el.innerHTML = (to.extra ? '<p class="has">Plays <b>' + esc(to.extra_name || "the channel you picked") + "</b></p>" : "") + '<label>' + (to.extra ? "Pick a different one" : "Which channel? A highlights or second channel, for example") + '<span class="add"><input placeholder="Name or YouTube link" autocomplete="off" spellcheck="false"><button type="button" class="btn">Find</button></span></label><p class="dim">' + esc(note || "") + '</p><div class="found">' +
      (l || []).map((x, i) => '<button type="button" class="hit" data-i="' + i + '">' + pic(x.name, x.image) + '<span class="txt"><b>' + esc(x.name) + (x.verified ? CHECK : "") + "</b><small>" + [fans(x), LINK.youtube({ youtube: x.id, handle: x.handle })].filter(Boolean).map(esc).join(" \u00B7 ") + "</small></span></button>").join("") + "</div>";
    const i = $("input", el), b = $(".add .btn", el), go = () => { const t = i.value.trim(); if (t) busy(b, "Looking", async () => { let r; try { r = await api("/api/find", { text: t }); } catch (e) { return draw([], e.message); } const y = r.found.youtube; draw(y, y.length ? "" : "No YouTube channel like that"); $("input", el).value = t; }); };
    b.onclick = go; i.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go(); } };
    $$("[data-i]", el).forEach(h => { h.onclick = () => { const x = l[+h.dataset.i]; to.extra = x.id; to.extra_name = x.name; to.extra_handle = x.handle || ""; draw(); }; });
  };
  draw();
}
const onoff = (usual, now) => options({ "": "Usual (" + (usual ? "on" : "off") + ")", on: "On", off: "Off" }, now === null ? "" : now ? "on" : "off");
function edit(c) {
  closeBox(); closeBox.back = document.activeElement;
  const S = D.settings, m = document.createElement("div"), usual = c.order || S.order, sites = { youtube: c.youtube, handle: c.handle, twitch: c.twitch, kick: c.kick };
  m.className = "modal"; m.innerHTML = '<form class="box" role="dialog" aria-label="' + esc(c.name) + '"><div class="top' + (c.best ? " on" : "") + '">' + pic(c.name, c.image && "/img/" + c.id + ".jpg") + "<div><h2>" + esc(c.name) + '</h2><small>Channel ' + c.num + '</small></div><button type="button" class="btn quiet x" aria-label="Close">Close</button></div>' +
    '<div class="two"><label>Name<input name="name" maxlength="60" value="' + esc(c.name) + '" required></label><label>Channel<input name="num" type="number" min="1" max="9999" value="' + c.num + '" required></label></div>' +
    SITES.map(s => "<label>" + NAME[s] + '<input name="' + s + '" value="' + esc(LINK[s](c)) + '" placeholder="Not used" autocomplete="off" spellcheck="false"></label>').join("") +
    '<label>Picture quality<select name="quality">' + options({ "": "Usual (" + low(QUALITY[S.quality]) + ")", ...QUALITY }, c.quality || "") + "</select></label>" +
    '<label>When they\'re offline<select name="offline">' + options({ "": "Usual (" + low(OFFLINE[S.offline]) + ")", ...OFFLINE, extra: "Play another YouTube channel" }, c.offline || "") + '</select><small class="need" hidden>This needs their YouTube channel above.</small><small class="why" hidden></small></label><div class="second" hidden></div><label class="res1" hidden>Order<select name="resume">' + options({ "": "Usual (" + low(RESUME[how(S.resume)]) + ")", ...RESUME }, c.resume === null ? "" : how(c.resume)) + '</select></label><label class="res1" hidden>Play Part 1, 2, 3 in order<select name="parts">' + onoff(S.parts, c.parts) + "</select><small>For episodes split over several videos. Off means newest first, even if that's the last part</small></label>" +
    '<fieldset><legend>Which site to use when they\'re live on more than one</legend><label class="tick"><input type="checkbox" name="same"' + (c.order ? "" : " checked") + '><span>Usual order (' + S.order.map(s => NAME[s]).join(", ") + ')</span></label><div class="ord"' + (c.order ? "" : " hidden") + "></div></fieldset>" +
    '<div class="pair"><label>Chat over the stream<select name="chat">' + onoff(S.chat, c.chat) + '</select></label><label>Show which site it\'s from<select name="mark">' + onoff(S.mark, c.mark) + '</select></label></div>' +
    '<label class="tick ownt"><input type="checkbox" name="own"' + (c.look ? " checked" : "") + '><span>Different spot and size for this streamer</span></label><div class="own" hidden></div>' +
    '<label class="tick"><input type="checkbox" name="notify"' + (c.notify ? " checked" : "") + "><span>Send a phone alert when they go live" + (S.ntfy.on ? "" : "<small>Alerts are off right now. Turn them on in Settings</small>") + "</span></label>" +
    '<label class="tick"><input type="checkbox" name="on"' + (c.on ? " checked" : "") + '><span>Show this channel in Plex</span></label><p class="err" role="alert"></p><div class="acts"><button class="btn main">Save</button><button type="button" class="btn quiet x">Cancel</button><button type="button" class="btn quiet red last">Remove</button></div></form>';
  document.body.appendChild(m); document.documentElement.style.overflow = "hidden";
  const f = $("form", m), get = orderBox($(".ord", m), usual.concat(SITES.filter(s => !usual.includes(s)))), second = { extra: c.extra, extra_name: c.extra_name, extra_handle: c.extra_handle };
  const hrs = h => h >= 1 ? Math.round(h) + (Math.round(h) === 1 ? " hour" : " hours") : h ? "under an hour" : "nothing", why = !c.picked ? "It looks at whether they streamed or uploaded more in the last month." :
    "Right now that's their " + (c.picked.what === "videos" ? "YouTube videos" : "old streams from " + NAME[c.picked.what]) + ". In the last month they streamed " + hrs(c.picked.streamed) + " and uploaded " + hrs(c.picked.uploaded) + ".";
  const need = () => { $(".why", f).textContent = why; $(".why", f).hidden = (f.offline.value || S.offline) !== "smart"; $(".need", f).hidden = (f.offline.value || S.offline) !== "videos" || !!f.youtube.value.trim(); $$(".res1", f).forEach(x => { x.hidden = (f.offline.value || S.offline) === "screen"; }); const o = $(".second", f); o.hidden = f.offline.value !== "extra"; if (!o.hidden && !o.innerHTML) pickSecond(o, second); };
  let look = null; const three = v => v === "" ? null : v === "on", own = () => {
    const o = $(".own", f), talk = three(f.chat.value) ?? S.chat, mark = three(f.mark.value) ?? S.mark; $(".ownt", f).hidden = !talk && !mark; o.hidden = !f.own.checked || !talk && !mark;
    if (!o.hidden && !look) look = chatBox(o, c.look || S.look, shots(c)); if (look) look.show(talk, mark);
  }; f.chat.onchange = f.mark.onchange = f.own.onchange = own; own();
  f.same.onchange = () => { $(".ord", f).hidden = f.same.checked; }; f.offline.onchange = f.youtube.oninput = need; need();
  $$(".x", m).forEach(b => { b.onclick = closeBox; }); m.onpointerdown = e => { if (e.target === m) closeBox(); };
  $(".x", f).focus();
  $(".last", f).onclick = e => { const b = e.target; if (b.dataset.sure) busy(b, "Removing", async () => { await api("/api/remove", { id: c.id }); closeBox(); toast(c.name + " removed"); await load(); }); else { b.dataset.sure = 1; b.textContent = "Really remove?"; } };
  f.onsubmit = e => { e.preventDefault(); busy($(".btn.main", f), "Saving", async () => {
    for (const s of SITES) {
      const v = f[s].value.trim(); if (v === LINK[s](c)) continue;
      if (!v) { sites[s] = ""; if (s === "youtube") sites.handle = ""; continue; }
      const full = /[/.]/.test(v) ? v : { youtube: "youtube.com/@", twitch: "twitch.tv/", kick: "kick.com/" }[s] + v.replace(/^@/, "");
      const r = await api("/api/find", { text: full }), hit = r.sure === s && r.found[s][0];
      if (r.sure !== s || !hit) throw new Error("That " + NAME[s] + " link is for another site"); sites[s] = hit.id; if (s === "youtube") sites.handle = hit.handle || ""; if (!c.image) c.image = hit.image || "";
    }
    await api("/api/channel", { id: c.id, name: f.name.value, num: +f.num.value, image: c.image, ...sites, quality: f.quality.value || null, offline: f.offline.value || null, ...second, resume: f.resume.value === "" ? null : unhow(f.resume.value), parts: three(f.parts.value), chat: three(f.chat.value), mark: three(f.mark.value), look: f.own.checked ? look ? look() : c.look : null, order: f.same.checked ? null : get(), notify: f.notify.checked, on: f.on.checked });
    closeBox(); toast("Saved"); await load();
  }); };
}

// Settings

function settings(el) {
  const s = D.settings;
  el.innerHTML = '<form class="card" id="usual"><h2>Usual settings</h2><p class="dim">Every streamer uses these unless you change it for them.</p><fieldset><legend>Which site to use when they\'re live on more than one</legend><div class="ord"></div></fieldset>' +
    '<label>Picture quality<select name="quality">' + options(QUALITY, s.quality) + '</select><small>If a stream doesn\'t have it, the next one down is used</small></label><label>When they\'re offline<select name="offline">' + options(OFFLINE, s.offline) + '</select><small>Automatic looks at what each of them did more of in the last month, and checks again every day</small></label><label>Order for old streams and videos<select name="resume">' + options(RESUME, how(s.resume)) + "</select><small>Newest first puts new uploads next. Random doesn't repeat one until you've seen them all</small></label>" +
    '<label class="tick"><input type="checkbox" name="parts"' + (s.parts ? " checked" : "") + '><span>Play Part 1, 2, 3 in order<small>For episodes split over several videos. You can change it for a single streamer</small></span></label>' +
    '<label class="tick"><input type="checkbox" name="sponsors"' + (s.sponsors ? " checked" : "") + '><span>Skip sponsor parts in YouTube videos<small>Uses SponsorBlock, where viewers mark them. Not for live streams</small></span></label>' +
    '<label class="tick"><input type="checkbox" name="posters"' + (s.posters ? " checked" : "") + '><span>Show whole thumbnails in Plex<small>Plex cuts off the sides of wide pictures. wsrv.nl, a free picture site, fits them into a poster. It only sees which thumbnails are loaded</small></span></label>' +
    '<label>Streams at once<input name="max" type="number" min="1" max="20" value="' + s.max + '" style="max-width:110px" required><small>Nothing runs unless someone is watching. A recording in Plex counts too. ' + (s.plex.set ? "Plex hears about a change within a minute" : "Plex only hears about a change if you connect it below") + '</small></label><p class="err" role="alert"></p><button class="btn main">Save</button></form>' +
    '<form class="card" id="chat"><h2>On the picture</h2><p class="dim">The server has to redraw the whole video for these, so they use more CPU while someone is watching.</p><label class="tick"><input type="checkbox" name="chat"' + (s.chat ? " checked" : "") + '><span>Chat<small>Live streams, and old ones when the site saved their chat</small></span></label><label class="tick"><input type="checkbox" name="mark"' + (s.mark ? " checked" : "") + '><span>Which site it\'s from, like "YouTube"</span></label><p class="dim" style="margin-top:10px">You can change both for a single streamer.</p><div class="where"></div><p class="err" role="alert"></p><button class="btn main">Save</button><small style="display:block;margin-top:8px">If you\'re watching, it changes within a few seconds</small></form>' +
    '<form class="card" id="ntfy"><h2>Phone alerts</h2><p class="dim">Get a message through ntfy when someone goes live. You can turn it off for single streamers.</p><label class="tick"><input type="checkbox" name="on"' + (s.ntfy.on ? " checked" : "") + '><span>Tell me when a streamer goes live</span></label><label>ntfy address<input name="url" value="' + esc(s.ntfy.url) + '" placeholder="https://ntfy.sh/my-streamers" autocomplete="off" spellcheck="false"><small>The server and the topic you follow in the ntfy app</small></label>' +
    '<label>Access token<input name="token" type="password" autocomplete="off" placeholder="' + (s.ntfy.set ? "Saved. Leave empty to keep it" : "Only if your ntfy needs one") + '"></label><p class="err" role="alert"></p><div class="acts"><button class="btn main">Save</button><button type="button" class="btn test">Send a test</button></div></form>' +
    '<section class="card" id="plex"><h2>Plex</h2><div class="cb"></div>' + (s.plex.set ? "" : '<details><summary>Use a token instead</summary><form><label>Plex token<input name="token" type="password" autocomplete="off" required><small>It\'s a key to your Plex server, so treat it like a password. It stays on this machine</small></label><p class="dim" style="margin-top:10px">To find it, open any movie in Plex in your browser. Press the three dots, then <b>Get Info</b>, then <b>View XML</b>. In the address of the page that opens, copy what comes after <b>X-Plex-Token=</b></p><p class="err" role="alert"></p><div class="acts"><button class="btn">Save</button></div></form></details>') + "</section>" +
    '<form class="card" id="pw"><h2>Password</h2><label>Current password<input type="password" name="old" autocomplete="current-password" required></label><label>New password<input type="password" name="fresh" minlength="8" autocomplete="new-password" required></label><p class="err" role="alert"></p><div class="acts"><button class="btn">Change password</button><button type="button" class="btn all">Sign out everywhere</button></div></form>';
  const save = async part => { await api("/api/settings", part); toast("Saved"); await load(); }, on = (id, words, job) => { const f = $(id, el); f.onsubmit = e => { e.preventDefault(); busy($(id === "#pw" ? ".btn" : ".btn.main", f), words, () => job(f)); }; return f; };
  const u = on("#usual", "Saving", f => save({ order: get(), quality: f.quality.value, offline: f.offline.value, resume: unhow(f.resume.value), sponsors: f.sponsors.checked, parts: f.parts.checked, posters: f.posters.checked, max: +f.max.value })), get = orderBox($(".ord", u), s.order.slice());
  on("#chat", "Saving", f => save({ chat: f.chat.checked, mark: f.mark.checked, look: place() })); const place = chatBox($(".where", el), s.look, shots()), cf = $("#chat", el), both = () => { $(".where", cf).hidden = !cf.chat.checked && !cf.mark.checked; place.show(cf.chat.checked, cf.mark.checked); };
  cf.chat.onchange = cf.mark.onchange = both; both();
  const ntfyPart = f => ({ ntfy: { on: f.on.checked, url: f.url.value, token: f.token.value } });
  const n = on("#ntfy", "Saving", async f => { if (f.on.checked && !f.url.value.trim()) throw new Error("Type your ntfy address first"); await save(ntfyPart(f)); f.token.value = ""; });
  $(".test", n).onclick = e => busy(e.target, "Sending", async () => { await api("/api/settings", ntfyPart(n)); await api("/api/ntfy/test", {}); toast("Sent. Check your phone"); });
  const again = () => { if (page() === "settings") settings(el); }; connectBox($("#plex .cb", el), again); const tf = $("#plex form", el);
  if (tf) tf.onsubmit = e => { e.preventDefault(); busy($(".btn", tf), "Checking", async () => { await api("/api/settings", { plex: { url: $("[name=purl]", el).value, token: tf.token.value } }); await api("/api/plex/reload", {}); await load(); toast("Connected"); again(); }); };
  const w = on("#pw", "Changing", async f => { await api("/api/password", { old: f.old.value, password: f.fresh.value }); f.reset(); toast("Password changed. Other browsers were signed out"); });
  $(".all", w).onclick = () => leave(true);
}

function plexPage(el) {
  const code = t => '<div class="code"><span>' + esc(t) + '</span><button type="button" class="btn" data-copy="' + esc(t) + '">Copy</button></div>', http = "http://" + location.host;
  el.innerHTML = '<div class="card"><h2>Add it to Plex</h2><p class="dim">You do this once. It needs Plex Pass.</p><ol>' +
    "<li>In Plex, open <b>Settings</b>, then <b>Live TV &amp; DVR</b>, and press <b>Set Up Plex Tuner</b>. If you already have a tuner there, add another one.</li>" +
    "<li>If Streamer TV isn't in the list, press <b>Don't see your HDHomeRun device?</b>, paste this and press <b>Connect</b>:" + code(location.host) + "</li>" +
    "<li>Leave the postal code empty. Press <b>Have an XMLTV guide on your server?</b> and paste this:" + code(http + "/guide.xml") + "</li><li>Check that each channel is matched to its own name, then continue.</li></ol></div>" +
    '<div class="card"><h2>Keep Plex up to date</h2><p class="dim">Do this after the steps above. Plex only shows new channels once they\'re switched on there.</p><div class="cb" style="margin-top:12px"></div><details class="hand"><summary>Do it by hand instead</summary><div></div></details></div>' +
    '<p class="dim" style="margin-top:14px">' + (D.seen_plex ? "Something last read the channel list " + dur(Math.max(1, D.now - D.seen_plex)) + " ago." : "Plex hasn't looked at Streamer TV since it last started.") + "</p>";
  connectBox($(".cb", el)); const hand = $(".hand div", el); hand.innerHTML = byHand(""); api("/api/plex/where").then(r => { hand.innerHTML = byHand(r.link); }).catch(() => {});
}
start();
