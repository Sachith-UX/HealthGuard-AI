"use strict";
const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
const main = $("#main"), dialog = $("#dialog"), tip = $("#tip");
const TOKEN = $("meta[name=hg-token]").content;
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const hm = min => min >= 60 ? `${Math.floor(min / 60)} h ${Math.round(min % 60)} min` : `${Math.round(min)} min`;
const clock = ts => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
let timers = [], page = "", toastTimer;

async function api(path, body, method) {
  const r = await fetch("/api/" + path, {
    method: method || (body ? "POST" : "GET"),
    headers: { "X-HealthGuard": TOKEN, ...(body && { "Content-Type": "application/json" }) },
    body: body && JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (r.status === 403) throw new Error("This page is out of date. Reload it.");
  if (!r.ok) throw new Error(data.error || "That did not work. Try again.");
  return data;
}
function toast(text) {
  const t = $("#toast"); t.textContent = text; t.classList.add("show");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), 4500);
}
const attempt = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message === "Failed to fetch" ? "HealthGuard is not running. Start it again." : e.message); } };
const every = (ms, fn) => timers.push(setInterval(fn, ms));

// Tooltips for any element with data-tip, by mouse or keyboard
document.addEventListener("pointermove", e => {
  const el = e.target.closest?.("[data-tip]");
  tip.hidden = !el;
  if (el) { tip.textContent = el.dataset.tip; tip.style.left = Math.min(e.clientX + 12, innerWidth - 270) + "px"; tip.style.top = Math.max(4, e.clientY - 42) + "px"; }
});
document.addEventListener("focusin", e => {
  const el = e.target.closest?.("svg [data-tip]"); tip.hidden = !el;
  if (el) { const b = el.getBoundingClientRect(); tip.textContent = el.dataset.tip; tip.style.left = Math.min(b.left, innerWidth - 270) + "px"; tip.style.top = Math.max(4, b.top - 36) + "px"; }
});

// Status in the side bar -----------------------------------------------------
function showStatus(s) {
  $("#status").textContent = s.demo ? "Demo with invented data. The camera is off." :
    s.paused ? `Paused until ${clock(s.paused_until)}` : s.text[0].toUpperCase() + s.text.slice(1);
  const b = $("#pause");
  b.textContent = s.paused ? "Resume" : "Pause 30 min";
  b.onclick = attempt(async () => showStatus(await api("pause", { minutes: s.paused ? 0 : 30 })));
}

// Today -----------------------------------------------------------------------
const LEVEL_WORD = { act: "Needs attention", watch: "Keep an eye on it", good: "Good", unknown: "No data yet" };
const RANK_OF = { act: 0, watch: 1, unknown: 2, good: 3 };
const EVENT = { water: e => `${e.note && !/^(Seen by|$)/.test(e.note) ? e.note : "Drink"}, ${e.value} ml`, veg: e => plural(e.value, "portion") + " of fruit or veg", meal: e => e.note ? `Meal: ${e.note}` : "Meal", sweet: e => e.note ? `Sweet: ${e.note}` : "Sweet food or drink", exercise: e => `${e.value} min of exercise`, sleep: e => `${e.value} hours of sleep`, food_seen: e => `Food in view: ${e.note}`, cough: () => "Cough", sneeze: () => "Sneeze" };
const ICON = {
  water: '<path d="M12 3c4 5 6 8 6 11a6 6 0 0 1-12 0c0-3 2-6 6-11z"/>', meal: '<path d="M7 3v7a2 2 0 0 0 4 0V3M9 12v9M17 3c-2 1-3 4-3 7h3zm0 7v11"/>', veg: '<path d="M12 8c-5-3-8 1-7 6s4 8 7 6c3 2 6-1 7-6s-2-9-7-6zM12 8c0-3 1-4 3-5"/>',
  move: '<circle cx="14" cy="4.5" r="1.8"/><path d="M6 11l5-3 3 2 1 3 3 1M11 8l-1 6 4 3v4M10 14l-1 3-4 3"/>', sleep: '<path d="M20 14A8 8 0 1 1 10 4a6.5 6.5 0 0 0 10 10z"/>', eye: '<path d="M2 12s4-6 10-6 10 6 10 6-4 6-10 6S2 12 2 12z"/><circle cx="12" cy="12" r="2.6"/>', mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>', send: '<path d="M4 12l16-8-6 16-3-7z"/>' };
const icon = k => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${ICON[k]}</svg>`;
let bodyView = null, talkId = 0, eventsKey = "", lastDay = null, feed = null, picked = null;

function dayStrip(d) {
  const W = Math.max(300, main.clientWidth - 170), H = 78, first = d.strip[0]?.[0] ?? d.now;
  const from = Math.floor((first - d.day_start) / 3600) * 3600 + d.day_start;
  const to = Math.max(from + 9 * 3600, Math.ceil((d.now - d.day_start) / 3600) * 3600 + d.day_start);
  const x = ts => (ts - from) / (to - from) * W;
  const merge = test => d.strip.reduce((out, m) => {
    if (!test(m)) return out;
    const last = out[out.length - 1];
    if (last && m[0] - last[1] <= 60) last[1] = m[0]; else out.push([m[0], m[0]]);
    return out;
  }, []);
  const bar = (list, y, h, color, word) => list.map(([a, b]) => `<rect x="${x(a)}" y="${y}" width="${Math.max(1.5, x(b + 60) - x(a))}" height="${h}" fill="var(--${color})" data-tip="${word}: ${clock(a)} to ${clock(b + 60)}, ${hm((b - a) / 60 + 1)}"/>`).join("");
  let hours = "";
  const step = [1, 2, 3, 4, 6, 12].find(n => W / ((to - from) / 3600 / n) > 90) || 12;
  for (let t = from; t <= to; t += step * 3600) if (t === from || t === to || W - x(t) > 45) hours += `<text x="${x(t)}" y="${H - 2}" text-anchor="${t === from ? "start" : t === to ? "end" : "middle"}">${clock(t)}</text>`;
  const dot = { water: "drink", meal: "meal", cough: "bad-ink", sneeze: "bad-ink" };
  const dots = d.events.filter(e => dot[e.kind] && e.ts >= from).map(e => `<circle cx="${x(e.ts)}" cy="8" r="6" fill="var(--${dot[e.kind]})" stroke="var(--sheet)" stroke-width="2" data-tip="${clock(e.ts)}: ${esc(EVENT[e.kind](e))}"/>`).join("");
  return `<svg class="strip" viewBox="0 0 ${W} ${H}" role="img" aria-label="Timeline of today: ${hm(d.summary.screen_min)} at the screen, about ${hm(d.summary.phone_min)} with your phone in view."><rect x="0" y="20" width="${W}" height="36" fill="var(--track)"/>${bar(merge(m => m[1]), 20, 36, "screen", "At the screen")}${bar(merge(m => m[2] >= .5), 44, 12, "phone", "Phone in view")}${dots}${hours}</svg>`;
}

function shell() {
  main.classList.add("wide");
  main.innerHTML = `<h1 class="sr">Today</h1><div id="setup" class="row"></div>
  <div class="stage">
    <section class="panel eye" aria-label="Live camera"><div class="camera live" id="live"><p id="live-text">Opening the camera.</p></div><div id="now" class="now"></div><p class="soft small">This picture stays on your computer.</p><h2>Next up</h2><ul id="next" class="next"></ul></section>
    <section class="figure" aria-label="Your body today"><div id="body3d"><svg id="lines" aria-hidden="true"></svg><div id="pins"></div></div><div id="part" role="status"></div></section>
    <section class="panel guardian" aria-label="Guardian, your assistant"><div class="orb-row"><button id="orb" aria-label="Talk to Guardian"><span></span>${icon("mic")}</button><div><h2>Guardian</h2><p class="soft small" id="mic-text"></p></div></div>
      <div id="talk" role="log" aria-live="polite" tabindex="0" aria-label="Conversation"></div>
      <form id="ask"><input name="q" maxlength="400" autocomplete="off" placeholder="I had rice for lunch" aria-label="Message to Guardian"><button class="main" aria-label="Send">${icon("send")}</button></form></section>
  </div>
  <section id="goals" class="goals" aria-label="Today's goals"></section>
  <section class="stack" aria-label="Your day"><div id="strip"></div><div id="strip-key" class="key"></div></section>
  <details id="log"><summary></summary><div class="row" style="margin:14px 0"><span class="soft">Missed something?</span><button data-log="water" data-value="250">Water</button><button data-log="veg">Fruit or veg</button><button data-log="meal">Meal</button><button data-log="sweet">Sweet</button><button data-log="exercise">Exercise</button><button data-log="sleep">Sleep</button></div><ul class="lines"></ul></details>`;
  talkId = 0; eventsKey = ""; picked = null;
  $$("[data-log]").forEach(b => b.onclick = () => logItem(b.dataset.log, b.dataset.value));
  $("#ask").onsubmit = attempt(async e => { e.preventDefault(); const f = e.target.q, q = f.value.trim(); if (!q) return; f.value = ""; bubble({ who: "you", text: q, pending: true }); try { await api("ask", { text: q }); } finally { $$(".pending").forEach(x => x.remove()); await pulse(); } });
  $("#orb").onclick = attempt(async () => { if (!lastDay.settings.mic_enabled) return micDialog(); await api("listen", {}); await pulse(); });
  start3d(); every(1000, () => { if (!document.hidden) pulse().catch(() => {}); }); watchFeed();
}
async function start3d() {
  const box = $("#body3d");
  try {
    const { createBody } = await import("/web/body3d.js");
    const view = await createBody(box, { onPick: p => showPart(p), still: matchMedia("(prefers-reduced-motion:reduce)").matches });
    if (!box.isConnected) return view.destroy();
    bodyView = view; view.onFrame(placePins);
    view.face((await api("avatar")).avatar); if (lastDay) feedBody(lastDay);
  } catch (e) { console.error(e); box.classList.add("flat"); }                    // no 3D graphics: the pins become a plain list
}
function feedBody(d) {
  bodyView?.update({ parts: d.body, water: d.goal_ml ? d.summary.water_ml / d.goal_ml : 0, profile: d.profile });
  const issues = d.body.filter(p => RANK_OF[p.level] < 2).sort((a, b) => RANK_OF[a.level] - RANK_OF[b.level]).slice(0, 5).map(p => p.part);
  const key = JSON.stringify(d.body) + picked; if ($("#pins").dataset.key === key) return; $("#pins").dataset.key = key;
  const focus = document.activeElement?.dataset?.part;
  $("#pins").innerHTML = d.body.map(p => `<button class="pin ${p.level} ${issues.includes(p.part) ? "open" : ""}" data-part="${p.part}" aria-pressed="${picked === p.part}" aria-label="${p.name}: ${LEVEL_WORD[p.level]}, ${esc(p.value)}" ${issues.includes(p.part) ? "" : `data-tip="${p.name}: ${esc(p.value)}"`}><i></i><span><b>${p.name}</b>${esc(p.value)}</span></button>`).join("");
  $("#lines").innerHTML = issues.map(p => `<line data-line="${p}"/>`).join("");
  $$(".pin").forEach(b => b.onclick = () => showPart(picked === b.dataset.part ? null : b.dataset.part));
  if (focus) $(`.pin[data-part=${focus}]`)?.focus();
}
function placePins(where) {
  const box = $("#body3d"); if (!box) return;
  const W = box.clientWidth, H = box.clientHeight, sides = [[], []];
  $$(".pin", box).forEach(b => { const [x, y] = where(b.dataset.part);
    if (b.classList.contains("open") && !picked) sides[{ throat: 0, eyes: 1, nose: 0, head: 1, neck: 1, heart: 1, stomach: 0, back: 0, hands: 1 }[b.dataset.part]].push([b, x, y]);
    else { b.classList.add("dot"); const [mx, my] = picked ? [0, 0] : { eyes: [9, -7], nose: [-9, 9] }[b.dataset.part] || [0, 0]; b.style.transform = `translate(${x + mx}px,${y + my}px)`; b.hidden = !!picked && b.dataset.part !== picked; } });
  sides.forEach((list, right) => { list.sort((a, b) => a[2] - b[2]); let floor = 8;
    list.forEach(([b, x, y]) => { b.classList.remove("dot"); b.hidden = false; const w = b.offsetWidth, h = b.offsetHeight, top = Math.max(floor, Math.min(H - h - 8, y - h / 2)); floor = top + h + 10;
      const left = right ? W - w - 6 : 6; b.style.transform = `translate(${left}px,${top}px)`;
      const l = $(`[data-line=${b.dataset.part}]`, box); if (l) { l.setAttribute("x1", right ? left : left + w); l.setAttribute("y1", top + h / 2); l.setAttribute("x2", x); l.setAttribute("y2", y); l.setAttribute("class", b.classList.contains("act") ? "act" : "watch"); } }); });
  $("#lines").style.opacity = picked ? 0 : 1;
}
function showPart(p) {
  picked = p; bodyView?.pick(p); const d = lastDay?.body.find(x => x.part === p);
  $("#part").innerHTML = d ? `<div class="part-card"><h3>${d.name}</h3><strong>${esc(d.value)}</strong><p>${esc(d.tip)}</p><div class="row">${p === "eyes" || p === "head" ? `<a class="button" href="#check">Check now</a>` : ""}<button id="whole">Show whole body</button></div></div>` : "";
  const w = $("#whole"); if (w) w.onclick = () => showPart(null); if (lastDay) feedBody(lastDay);
}
function goals(d) {
  const s = d.summary, now = new Date(), mins = now.getHours() * 60 + now.getMinutes(), at = t => { const [h, m] = t.split(":"); return h * 60 + +m; };
  const eaten = d.events.filter(e => e.kind === "meal").map(e => { const t = new Date(e.ts * 1000); return t.getHours() * 60 + t.getMinutes(); });
  const meals = ["breakfast", "lunch", "dinner"].map(m => { const t = at(d.settings[m + "_time"]), ok = eaten.some(x => x >= t - 90 && x <= t + 150); return [m, ok ? "done" : d.overdue_meal === m ? "due" : mins > t + 150 ? "missed" : "next", d.settings[m + "_time"]]; });
  const ring = (part, name) => `<svg class="ring" viewBox="0 0 44 44" aria-hidden="true"><circle cx="22" cy="22" r="18"/><circle cx="22" cy="22" r="18" pathLength="100" stroke-dasharray="${Math.min(100, part * 100)} 100" class="on ${name}"/></svg>`;
  const lastDrink = d.events.find(e => e.kind === "water"), left = d.settings.move_break_min - d.streak;
  const tile = (k, part, big, small) => `<div class="goal"><div class="ringed">${ring(part, k)}${icon(k)}</div><div><strong class="num">${big}</strong><p class="soft small">${small}</p></div></div>`;
  return tile("water", d.goal_ml ? s.water_ml / d.goal_ml : 0, `${s.water_ml}${d.goal_ml ? ` / ${d.goal_ml}` : ""} ml`, lastDrink ? `Last drink ${clock(lastDrink.ts)}` : "No drink yet") +
    `<div class="goal"><div class="meals">${meals.map(([m, st, t]) => `<span class="meal ${st}" data-tip="${m[0].toUpperCase() + m.slice(1)}, ${t}: ${{ done: "eaten", due: "due now", missed: "not seen", next: "coming up" }[st]}">${m[0].toUpperCase()}</span>`).join("")}</div><div><strong>${meals.filter(m => m[1] === "done").length} of 3 meals</strong><p class="soft small">${d.overdue_meal ? `${d.overdue_meal[0].toUpperCase() + d.overdue_meal.slice(1)} is due` : (n => n ? `${n[0][0].toUpperCase() + n[0].slice(1)} at ${n[2]}` : "Done for today")(meals.find(m => m[1] === "next"))}</p></div></div>` +
    tile("veg", s.veg / 5, `${s.veg} / 5`, "Fruit and veg") + tile("move", d.streak / d.settings.move_break_min, d.streak ? `${d.streak} min` : "On a break", !d.streak ? "Good for you" : left > 0 ? `Stretch in ${left} min` : "Time to stand up") +
    tile("sleep", (s.sleep_h || d.night_h || 0) / 8, s.sleep_h ? `${s.sleep_h} h` : d.night_h ? `up to ${d.night_h} h` : "No data", s.sleep_h ? "Sleep" : "Sleep, from time away");
}
function nextUp(d) {
  const s = d.settings, list = [], lastDrink = d.events.find(e => e.kind === "water")?.ts || d.strip.find(m => m[1])?.[0] || d.now, inMin = ts => Math.round((ts - d.now) / 60);
  const say = m => m <= 0 ? "Now" : hm(m);
  if (d.streak) list.push(["move", "Stand up", s.move_break_min - d.streak], ["sleep", "Rest your eyes", s.eye_break_min - d.streak % s.eye_break_min]);
  if (d.goal_ml) list.push(["water", "Drink something", inMin(lastDrink + s.water_gap_min * 60)]);
  const meal = d.overdue_meal ? [d.overdue_meal, 0] : ["breakfast", "lunch", "dinner"].map(m => { const [h, n] = s[m + "_time"].split(":"); return [m, inMin(d.day_start + h * 3600 + n * 60)]; }).find(m => m[1] > 0);
  if (meal) list.push(["meal", meal[0][0].toUpperCase() + meal[0].slice(1), meal[1]]);
  return list.sort((a, b) => a[2] - b[2]).map(([k, t, m]) => `<li class="${m <= 0 ? "due" : ""}">${icon(k === "sleep" ? "eye" : k)}<span>${t}</span><strong class="num">${say(m)}</strong></li>`).join("");
}
async function today() {
  const d = await api("today");
  if (!d.settings.consent) return welcome();
  if (page !== "today") return;
  if (!d.body) {                                  // the program was updated but the old one still runs
    main.innerHTML = `<header class="lead"><h1>Restart HealthGuard to finish the update</h1><p>An older version is still running in the background. Your data is safe.</p></header><ol><li>Right-click the HealthGuard icon near the clock. It may be behind the small arrow.</li><li>Choose <strong>Quit</strong>.</li><li>Double-click <strong>start.bat</strong>, or run <strong>./start.sh</strong>.</li></ol>`;
    return showStatus(d.status);
  }
  lastDay = d; showStatus(d.status);
  if (!$("#body3d")) shell();
  feedBody(d);
  const g = goals(d); if ($("#goals").dataset.html !== g) { $("#goals").innerHTML = g; $("#goals").dataset.html = g; }
  $("#next").innerHTML = nextUp(d);
  $("#strip").innerHTML = dayStrip(d);
  $("#strip-key").innerHTML = `<span><i style="background:var(--screen)"></i>Screen ${hm(d.summary.screen_min)}</span><span><i style="background:var(--phone)"></i>Phone ${hm(d.summary.phone_min)}</span><span><i class="dot" style="background:var(--drink)"></i>Drink</span><span><i class="dot" style="background:var(--meal)"></i>Meal</span><span><i class="dot" style="background:var(--bad-ink)"></i>Cough or sneeze</span>`;
  $("#log summary").textContent = `Tracked today: ${plural(d.events.length, "entry").replace("entrys", "entries")}`;
  $("#log ul").innerHTML = d.events.map(e => `<li class="row between"><span>${clock(e.ts)}&ensp;${esc(EVENT[e.kind]?.(e) ?? e.kind)} <span class="soft">${{ camera: "camera", microphone: "microphone", voice: "Guardian" }[e.source] || "you"}</span></span><button class="link" data-remove="${e.id}" aria-label="Remove ${esc(EVENT[e.kind]?.(e))}">Remove</button></li>`).join("") || `<li class="soft">Nothing yet.</li>`;
  $$("[data-remove]").forEach(b => b.onclick = attempt(async () => { await api("event/" + b.dataset.remove, null, "DELETE"); await today(); }));
}

// Live: camera, microphone and conversation, every second
function bubble(m) {
  const box = $("#talk"); if (!box) return; const low = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  box.insertAdjacentHTML("beforeend", `<p class="say-${m.who} ${m.kind || ""} ${m.pending ? "pending" : ""}">${esc(m.text)}${m.ts ? `<time>${clock(m.ts)}</time>` : ""}</p>`);
  if (low || m.pending) box.scrollTop = box.scrollHeight;
}
async function pulse() {
  const d = await api("live?after=" + talkId); if (page !== "today" || !$("#talk")) return;
  showStatus(d.status);
  for (const m of d.talk) if (m.id > talkId) { talkId = m.id; bubble(m); }
  const s = lastDay?.settings || {}, n = d.now, orb = $("#orb");
  orb.style.setProperty("--level", d.mic.level); orb.className = d.mic.listening ? "listening" : d.mic.state === "listening" ? "ready" : "";
  $("#mic-text").textContent = d.status.demo ? "Demo: type to try it." : !s.mic_enabled ? "Microphone is off" : d.mic.listening ? "Listening. Speak now." : d.mic.state === "listening" ? d.mic.speech ? "Say \u201cHey Guardian\u201d" : "Counting coughs and sneezes" : d.mic.state === "unavailable" ? "No microphone found" : "Microphone paused";
  const chips = !n.distance_cm && !n.face ? [["Away from the desk", ""]] : [[n.distance_cm ? n.distance_cm + " cm away" : "Measuring", n.distance_cm < s.min_distance_cm ? "warn" : "good"], ...(n.posture_bad == null ? [] : [[n.posture_bad ? "Slouching" : "Sitting well", n.posture_bad ? "warn" : "good"]]), [plural(n.blinks, "blink"), ""], ...(n.phone ? [["Phone", "warn"]] : []), ...(n.drinking ? [["Drinking", "good"]] : []), ...(n.eating ? [["Eating", "good"]] : [])];
  $("#now").innerHTML = $("#live img") && Object.keys(n).length ? chips.map(([t, c]) => `<span class="tag ${c}">${t}</span>`).join("") : "";
  if (!$("#live img")) $("#live-text").textContent = d.status.demo ? "The camera is off in the demo." : d.status.paused ? "Paused. The camera is off." : !d.status.camera_enabled ? "The camera is off in Settings." : d.camera === "unavailable" ? "The camera could not be opened. Close other apps that use it." : /call/.test(d.status.text) ? "You are on a call, so the camera is off." : "Opening the camera.";
  bodyView?.slouch(n.posture_bad === true);
  setup(d);
  if (d.events !== eventsKey) { const first = !eventsKey; eventsKey = d.events; if (!first) await today(); }
}
async function watchFeed() {
  const mine = feed = {}; let url, misses = 0;
  while (feed === mine && page === "today" && $("#live")) {
    if (document.hidden) { await new Promise(f => setTimeout(f, 700)); continue; }
    try {
      const r = await fetch("/api/camera/preview", { headers: { "X-HealthGuard": TOKEN } }), box = $("#live"); if (!box) break;
      if (r.status === 200) { misses = 0; const next = URL.createObjectURL(await r.blob()); let img = $("img", box); if (!img) { img = document.createElement("img"); img.alt = "Live camera view with the points being tracked"; box.append(img); } img.src = next; if (url) URL.revokeObjectURL(url); url = next; }
      else if (++misses > 12) $("img", box)?.remove();
    } catch { $("#live img")?.remove(); }
    await new Promise(f => setTimeout(f, $("#live img") ? 120 : 600));
  }
  if (url) URL.revokeObjectURL(url);
}

// Set-up steps, each shown until it is done or hidden
let hasFace = null;
const hiddenSteps = () => { try { return JSON.parse(localStorage.hgHidden || "[]"); } catch { return []; } };
async function setup(d) {
  const box = $("#setup"), s = lastDay?.settings; if (!box || !s || d.status.demo) return;
  if (hasFace === null) { hasFace = false; hasFace = !!(await api("avatar")).avatar; }
  const steps = [["mic", "Turn on the microphone", s.mic_enabled, micDialog], ["always", "Watch all the time", s.camera_mode === "continuous", alwaysDialog], ["face", "Put my face on the body", hasFace, faceDialog], ["gemini", "Name my food with Gemini", d.gemini.on, geminiDialog]].filter(x => !x[2] && !hiddenSteps().includes(x[0]));
  const problem = d.gemini.problem, key = steps.map(x => x[0]).join() + problem; if (box.dataset.key === key) return; box.dataset.key = key;
  box.innerHTML = (steps.length ? `<span class="soft">Finish setting up</span>${steps.map(x => `<span class="step"><button data-step="${x[0]}">${x[1]}</button><button class="hide" data-hide="${x[0]}" aria-label="Hide: ${x[1]}">&times;</button></span>`).join("")}` : "") + (problem ? `<span class="tag warn">${esc(problem)}</span>` : "");
  steps.forEach(x => $(`[data-step=${x[0]}]`, box).onclick = x[3]);
  $$("[data-hide]", box).forEach(b => b.onclick = () => { try { localStorage.hgHidden = JSON.stringify([...hiddenSteps(), b.dataset.hide]); } catch { /* private window */ } b.parentElement.remove(); });
}
function askTo(title, points, button, act, extra = "") {
  dialog.innerHTML = `<form class="stack"><h2>${title}</h2><ul>${points.map(p => `<li>${p}</li>`).join("")}</ul>${extra}<p class="note warn" id="dialog-problem" hidden></p><div class="row"><button class="main">${button}</button><button type="button" data-close>Not now</button></div></form>`;
  $("[data-close]", dialog).onclick = () => dialog.close();
  $("form", dialog).onsubmit = async e => { e.preventDefault(); const b = $("button.main", dialog); b.disabled = true;
    try { await act(e.target); dialog.close(); if (page === "today") { await today(); await pulse(); } else await PAGES[page](); } catch (x) { const p = $("#dialog-problem"); p.hidden = false; p.textContent = x.message; } finally { b.disabled = false; } };
  dialog.showModal();
}
const micDialog = () => askTo("Turn on the microphone?", ["Counts coughs and sneezes, and listens for \u201cHey Guardian\u201d.", "Sound is checked on this computer and dropped at once. It is never recorded or sent.", "It may count people near you, a video, or a loud laugh.", "It turns off when you pause, and on calls it can detect."], "Turn on", async () => { await api("settings", { mic_enabled: true }); toast("Microphone on. Say \u201cHey Guardian\u201d."); });
const alwaysDialog = () => askTo("Watch all the time?", ["Drinks and meals are only noticed while the camera is on. Now it looks for 30 seconds of each minute.", "The camera light stays on, and it uses more battery.", "The camera still closes when you pause or are on a call."], "Watch all the time", () => api("settings", { camera_mode: "continuous" }));
const faceDialog = () => askTo("Put your face on the 3D body?", ["Takes one picture. Face the camera, in even light.", "It is the only picture HealthGuard keeps. It stays in the database on this computer.", "You can remove it in Settings."], "Take the picture", async () => {
  await api("camera/avatar", {}); let r; const b = $("button.main", dialog); b.textContent = "Look at the camera";
  do { await new Promise(f => setTimeout(f, 500)); r = await api("camera/result"); } while (r.running);
  b.textContent = "Take the picture"; if (!r.result?.ok) throw new Error(r.result?.message || "That did not work. Try again.");
  hasFace = true; bodyView?.face((await api("avatar")).avatar); toast(r.result.message); });
const geminiDialog = () => askTo("Name food and chat with Gemini?", [`Get a free key at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a> and paste it here.`, "When you seem to eat or drink, one picture goes to Google, at most once a minute. The upper half of each face it finds is covered, but the room is visible.", "What you ask Guardian also goes to Google, unless it is an everyday command. Your readings and sound never do.", "On the free plan Google may use this to improve its products, and people may review it. Do not share anything private.", "You must be 18 or older. In the EU, UK and Switzerland, Google asks for a paid plan."], "Save key",
  async f => { await api("settings", { gemini_key: f.key.value.trim() }); try { await api("gemini-test", {}); } catch (e) { await api("settings", { gemini_key: "" }); throw e; } toast("Gemini is ready"); }, `<label>Gemini key<input name="key" type="password" autocomplete="off" required></label>`);

const ASK = { meal: ["Add meal", "What did you eat?", "text", "Rice, lentils and greens"], exercise: ["Add exercise", "How many minutes?", "number", "20"], sleep: ["Add sleep", "How many hours did you sleep?", "number", "7.5"] };
const logItem = attempt(async (kind, value) => {
  if (!ASK[kind]) { await api("event", { kind, value: +(value || 1) }); toast("Added"); return today(); }
  const [title, question, type, sample] = ASK[kind];
  dialog.innerHTML = `<form class="stack"><h2>${title}</h2><label>${question}<input name="v" type="${type}" step="any" placeholder="${sample}" maxlength="120" required autofocus></label><div class="row"><button class="main">${title}</button><button type="button" data-close>Cancel</button></div></form>`;
  $("[data-close]", dialog).onclick = () => dialog.close();
  $("form", dialog).onsubmit = attempt(async e => { e.preventDefault(); const v = e.target.v.value;
    await api("event", kind === "meal" ? { kind, note: v } : { kind, value: +v }); dialog.close(); toast("Added"); await today(); });
  dialog.showModal();
});

// Welcome --------------------------------------------------------------------
function welcome() {
  clearPage(); $("#status").textContent = "Not started"; $("#pause").hidden = true;
  main.innerHTML = `<header class="lead"><h1>A quiet health companion for people who work at a screen</h1><p>HealthGuard uses your camera to notice habits and visible signs that may be worth a check-up. Here is exactly what that means.</p></header>
  <div class="cols"><section class="stack"><h2>What it does</h2><ul><li>Uses the camera for 30 seconds of each minute, and all the time while the dashboard is open.</li><li>Uses trained AI models to look for signs on your eyes and face skin, such as a red eye or a swollen lid.</li><li>Checks when the keyboard or mouse was last used, never what you typed.</li><li>Keeps numbers on this computer only. No photo, video or sound is saved or sent, unless you turn on an extra that says so.</li><li>Always shows an icon in your tray, where you can pause or quit.</li></ul></section>
  <section class="stack"><h2>What it cannot do</h2><ul><li>It is an experiment, not a medical device. It can miss a real problem and it can raise a false alarm.</li><li>A quiet dashboard does not mean you are healthy. If you feel unwell, see a doctor.</li><li>It misses things, such as a drink outside the camera's view.</li></ul></section></div>
  <form class="sheet stack"><label class="check"><input type="checkbox" name="agree" required><span>I am 18 or older, this is my own computer or account, and I agree to the camera being used as described.</span></label>
  <label class="check"><input type="checkbox" name="screen" checked><span>Also look for eye and skin signs quietly during the day, and tell me only if one shows up on more than one day.</span></label>
  <label class="check"><input type="checkbox" name="auto" checked><span>Start HealthGuard each time I sign in, so it keeps working in the background.</span></label><div><button class="main">Start HealthGuard</button></div></form>`;
  $("form", main).onsubmit = attempt(async e => { e.preventDefault(); const f = e.target;
    await api("settings", { consent: true, auto_screen: f.screen.checked });
    $("#pause").hidden = false;
    location.hash = "settings"; toast("Started. Add your details to personalise your plan.");
    if (f.auto.checked) await api("settings", { autostart: true });
  });
}

// Trends -----------------------------------------------------------------------
const nice = m => { const p = 10 ** Math.floor(Math.log10(m || 1)); return [1, 2, 2.5, 5, 10].map(k => k * p).find(v => v >= m) || 10 * p; };
function chart(days, title, get, unit, kind, ref) {
  const W = 480, H = 210, L = 40, B = 26, T = 12, vals = days.map(get), top = nice(Math.max(1, ref?.value || 0, ...vals.map(v => v ?? 0)));
  const y = v => T + (H - B - T) * (1 - v / top), slot = (W - L) / days.length, cx = i => L + slot * (i + .5);
  const date = d => new Date(d.date + "T12:00").toLocaleDateString([], { day: "numeric", month: "short" });
  const label = (d, v) => `${date(d)}: ${v == null ? "no data" : Math.round(v * 10) / 10 + " " + unit}`;
  let g = [0, top / 2, top].map(v => `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join("");
  const step = days.length > 14 ? 7 : 3;
  days.forEach((d, i) => { if ((days.length - 1 - i) % step === 0) g += `<text x="${cx(i)}" y="${H - 5}" text-anchor="${i === days.length - 1 ? "end" : "middle"}" ${i === days.length - 1 ? `dx="${slot / 2}"` : ""}>${date(d)}</text>`; });
  if (ref?.value) g += `<line x1="${L}" x2="${W}" y1="${y(ref.value)}" y2="${y(ref.value)}" stroke="var(--soft)" stroke-width="1.5" stroke-dasharray="5 4"/>`;
  if (kind === "bar") { const w = Math.min(24, slot - 3);
    g += vals.map((v, i) => v ? `<path d="M${cx(i) - w / 2} ${y(0)}V${Math.min(y(0), y(v) + 4)}q0-4 4-4h${w - 8}q4 0 4 4V${y(0)}z" fill="var(--screen)"/>` : "").join("");
  } else { let open = false;
    g += `<path fill="none" stroke="var(--screen)" stroke-width="2" stroke-linejoin="round" d="${vals.map((v, i) => { if (v == null) return ""; const c = open ? "L" : "M"; open = true; return `${c}${cx(i)} ${y(v)}`; }).join("")}"/>` +
      vals.map((v, i) => v == null ? "" : `<circle cx="${cx(i)}" cy="${y(v)}" r="4" fill="var(--screen)" stroke="var(--ground)" stroke-width="2"/>`).join(""); }
  g += days.map((d, i) => `<rect x="${L + slot * i}" y="${T}" width="${slot}" height="${H - B - T}" fill="transparent" tabindex="0" data-tip="${label(d, vals[i])}" aria-label="${label(d, vals[i])}" role="img"/>`).join("");
  return `<figure class="stack" style="margin:0;gap:8px"><figcaption><h3>${title}</h3><p class="soft" style="font-size:.95rem">${unit}${ref?.value ? `. Dashed line: ${ref.label}, ${Math.round(ref.value * 10) / 10}` : ""}</p></figcaption><svg viewBox="0 0 ${W} ${H}">${g}</svg></figure>`;
}
async function trends(n = 14) {
  const d = await api("history?days=" + n); if (page !== "trends") return;
  const b = k => ({ value: d.baseline[k]?.usual, label: "your usual" });
  const D = d.days, any = D.some(x => x.tracked);
  main.innerHTML = `<header class="lead"><h1>Your habits over time</h1><p class="soft">${Object.keys(d.baseline).length ? "HealthGuard has learned your usual range from the last 4 weeks." : "After 7 tracked days, HealthGuard learns your usual range and points out days that stand out."}</p></header>
  <div class="row"><button data-n="14" ${n === 14 ? 'class="main"' : ""} aria-pressed="${n === 14}">2 weeks</button><button data-n="30" ${n === 30 ? 'class="main"' : ""} aria-pressed="${n === 30}">30 days</button></div>
  ${d.unusual.length ? `<section class="note warn stack"><h2>Yesterday stood out</h2>${d.unusual.map(u => `<p>${u.label} was ${u.direction} than usual: ${u.value}, compared with ${u.usual}.</p>`).join("")}</section>` : ""}
  ${any ? `<div class="charts">${chart(D, "Screen time", x => x.screen_min / 60, "hours", "bar", { value: d.baseline.screen_min?.usual / 60, label: "your usual" })}
  ${chart(D, "Phone in view", x => x.phone_min, "minutes, estimated", "bar", b("phone_min"))}
  ${chart(D, "Blink rate", x => x.blink_rate, "blinks per minute", "line", b("blink_rate"))}
  ${chart(D, "Distance from the screen", x => x.distance_cm, "cm", "line", b("distance_cm"))}
  ${chart(D, "Water", x => x.water_ml / 1000, "litres", "bar", { value: d.goal_ml / 1000, label: "your goal" })}
  ${chart(D, "Fruit and vegetables", x => x.veg, "portions", "bar", { value: 5, label: "WHO goal" })}</div>
  <details><summary>Show the numbers as a table</summary><div class="scroll"><table><thead><tr><th>Date<th>Screen<th>Phone<th>Blinks/min<th>Distance<th>Slouching<th>Water<th>Fruit, veg<th>Exercise<th>Sleep</tr></thead><tbody>${D.slice().reverse().map(x => `<tr><td>${x.date}<td>${hm(x.screen_min)}<td>${hm(x.phone_min)}<td>${x.blink_rate ?? "-"}<td>${x.distance_cm ? x.distance_cm + " cm" : "-"}<td>${x.posture_bad_pct == null ? "-" : x.posture_bad_pct + "%"}<td>${x.water_ml} ml<td>${x.veg}<td>${x.exercise_min} min<td>${x.sleep_h ? x.sleep_h + " h" : "-"}</tr>`).join("")}</tbody></table></div></details>` : `<p>No days recorded yet. Leave HealthGuard running and come back tomorrow.</p>`}`;
  $$("[data-n]").forEach(x => x.onclick = attempt(() => trends(+x.dataset.n)));
}

// Check-up -----------------------------------------------------------------------
const LEVEL = { emergency: ["Get help now", "bad"], urgent: ["See someone today", "bad"], soon: ["See someone soon", "warn"], routine: ["Worth a routine check", "good"] };
const pct = v => v == null ? null : `${Math.round(v * 100)} of 100`;
async function check() {
  const d = await api("questions"); if (page !== "check") return;
  const signs = d.models.flatMap(m => m.signs);
  main.innerHTML = `<header class="lead"><h1>Live health screening</h1><p class="soft">An AI agent looks at your eyes and skin through the camera, tells you how to sit, and asks questions about anything it sees.</p></header>
  <div class="screener"><div class="camera" id="cam"><p>Face a window or lamp and take off your glasses. You will see yourself here.</p></div>
  <section class="stack" id="agent"><h2>Ready when you are</h2><p>It takes about a minute. Hold steady, with your face filling about half the picture.</p>
  <div class="row"><button class="main" data-cam="scan">Start screening</button></div>
  <p class="soft">It looks for: ${signs.map(esc).join(", ").toLowerCase()}, and uneven sides of the face.</p></section></div>
  <div id="cam-result" class="stack" tabindex="-1"></div>
  <p class="note warn">Experimental. It makes mistakes in both directions, and it is not a diagnosis. If something worries you, see a doctor whatever it says.</p>
  <form class="sheet stack" style="gap:26px"><div><h2>What the camera cannot see</h2><p class="soft">Tongue, hair, nails and how you feel matter too. Tick anything that is true for you now.</p></div>
  ${d.groups.map(g => `<fieldset><legend>${g.area}</legend>${g.items.map(i => `<label class="check"><input type="checkbox" value="${i.key}"><span>${esc(i.text)}</span></label>`).join("")}</fieldset>`).join("")}
  <div class="row"><button class="main">See what to do</button>${d.last ? `<span class="soft">Last done ${new Date(d.last.ts * 1000).toLocaleDateString()}</span>` : ""}</div><div id="answers" class="stack" tabindex="-1" role="status"></div></form>
  <section class="stack"><h2>Good posture</h2><p>Sit the way you would like to sit all day, then save it. Slouching and distance are measured against this.</p><div><button data-cam="calibrate">Save my good posture</button></div><div id="posture-result" role="status"></div></section>
  <details><summary>How accurate is it?</summary><p style="margin:12px 0">Measured on photos the AI had never seen, made to look like webcam pictures. Most were close-ups, so real use will be less accurate than this.${d.models.filter(m => m.faces).map(m => ` On ${m.faces} ${m.task === "skin" ? "older, wrinkled" : "ordinary"} faces, the ${m.task} model raised a false alarm on ${m.false_alarm_any} of 100.`).join("")}</p><div class="scroll"><table><thead><tr><th>Sign<th>Noticed, of 100<th>Named correctly, of 100<th>False alarms, of 100 healthy<th>Test photos</tr></thead><tbody>${d.models.flatMap(m => m.accuracy).map(x => `<tr><td>${esc(x.name)}<td>${x.flagged}<td>${x.named}<td>${x.false_alarms ?? "-"}<td>${x.photos}</tr>`).join("")}</tbody></table></div></details>`;
  $$("[data-cam]").forEach(b => b.onclick = attempt(() => useCamera(b.dataset.cam)));
  const form = $("form", main);
  // Emergency signs get an answer as soon as they are ticked
  $("fieldset", form).onchange = () => { if ($$("fieldset:first-of-type input:checked", form).length) urgentHelp(); };
  form.onsubmit = attempt(async e => { e.preventDefault(); const r = await api("self-check", { selected: $$("input:checked", form).map(i => i.value) });
    $("#answers").innerHTML = r.results.length ? r.results.map(x => `<div class="note ${LEVEL[x.level][1]}"><h3>${LEVEL[x.level][0]}</h3><p><strong>${esc(x.sign)}</strong></p><p>${esc(x.advice)}</p></div>`).join("") + `<p class="soft">This is general guidance, not a diagnosis.</p>` : `<p class="note good">Nothing ticked. If something worries you anyway, it is always fine to ask a doctor.</p>`;
    $("#answers").focus(); });
}
function urgentHelp(text = "Call your local emergency number or go to the nearest emergency department. Do not drive yourself, and do not wait for this app.") {
  dialog.innerHTML = `<div class="stack"><h2>Get medical help now</h2><p>${esc(text)}</p><div><button class="danger">Close</button></div></div>`;
  $("button", dialog).onclick = () => dialog.close(); dialog.showModal();
}
async function useCamera(what) {
  const scan = what === "scan", cam = $("#cam"), panel = $("#agent"), ready = panel.innerHTML;
  await api("camera/" + what, {});
  $$("[data-cam]").forEach(b => b.disabled = true);
  if (scan) { $("#cam-result").innerHTML = ""; panel.innerHTML = `<p class="say" role="status">Starting the camera.</p><div class="meter" role="progressbar" aria-label="Screening progress"><div style="width:0"></div></div><p class="soft">Blue boxes are being checked. An orange box means the AI sees something in that frame. One frame proves nothing, so it keeps looking.</p>`; }
  else { $("#posture-result").innerHTML = `<p>Hold your good posture.</p>`; cam.scrollIntoView({ block: "center" }); }
  let url, result;
  try {
    while (page === "check") {
      const s = await api("camera/result");
      if (!s.running) { result = s.result || { ok: false, message: "The check ended early. Try again." }; break; }
      if (scan && s.message) { const say = $(".say", panel); if (say.textContent !== s.message) say.textContent = s.message; $(".meter > div", panel).style.width = s.progress * 100 + "%"; }
      const r = await fetch("/api/camera/preview", { headers: { "X-HealthGuard": TOKEN } });
      if (r.status === 200) { const next = URL.createObjectURL(await r.blob()); let img = $("img", cam); if (!img) { cam.innerHTML = `<img alt="Live camera view">`; img = $("img", cam); } img.src = next; if (url) URL.revokeObjectURL(url); url = next; }
      await new Promise(f => setTimeout(f, 180));
    }
  } finally {
    if (url) URL.revokeObjectURL(url);
    if (page === "check") {
      cam.innerHTML = `<p>The camera is closed. No picture was saved.</p>`;
      if (scan) { panel.innerHTML = ready.replace("Ready when you are", "Screening finished").replace("Start screening", "Screen again"); }
      $$("[data-cam]").forEach(b => { b.disabled = false; b.onclick = attempt(() => useCamera(b.dataset.cam)); });
    }
  }
  if (!result || page !== "check") return;
  if (!scan || !result.ok) { (scan ? $("#cam-result") : $("#posture-result")).innerHTML = `<p class="note ${result.ok ? "good" : "warn"}">${esc(result.message)}</p>`; return; }
  showScreening(result);
}
function showScreening(r) {
  const box = $("#cam-result"), part = { eye: "eyes", skin: "face skin", tongue: "tongue" };
  const colour = r.colour ? `<p class="soft">${esc(r.colour)}</p>` : "";
  if (!r.findings.length) { box.innerHTML = `<div class="note good stack"><h2>Nothing passed the alarm level</h2><p>Checked: ${r.checked.map(c => part[c] || c).join(" and ")}, over ${r.good_frames} clear frames. The AI misses real problems, so this does not mean you are healthy.</p></div>${colour}`; box.focus(); return; }
  box.innerHTML = `<h2>${r.findings.length === 1 ? "One possible sign" : r.findings.length + " possible signs"}</h2><p>Answer the questions so the advice fits you.</p>
  <form class="stack">${r.findings.map(f => `<article class="finding sheet">${f.picture ? `<figure><img src="${f.picture}" alt="Close-up of the area that was checked" width="180" height="180"><figcaption class="soft">${f.key.startsWith("unsure") ? "The area that was checked" : "Outlined: what counted most for the AI"}</figcaption></figure>` : ""}<div class="stack"><h3>${esc(f.name)}</h3><p>It resembles ${esc(f.like)}. <span class="soft">Seen on: ${f.where.map(esc).join(", ")}.</span></p>
    ${f.tested ? `<p class="soft">In testing it noticed ${pct(f.tested.found)} real cases${f.tested.false_alarm == null ? "" : `, and wrongly flagged about ${Math.round(f.tested.false_alarm * 1000) / 10} of 100 healthy faces`}.</p>` : ""}
    ${f.questions.map((q, i) => `<label class="check"><input type="checkbox" data-sign="${f.key}" value="${i}"><span>${esc(q)}</span></label>`).join("")}</div></article>`).join("")}
  <div class="row"><button class="main">See what to do</button><span class="soft">Tick every question where the answer is yes.</span></div></form><div id="outcomes" class="stack" tabindex="-1" role="status"></div>${colour}`;
  $("form", box).onsubmit = attempt(async e => { e.preventDefault(); const answers = {};
    r.findings.forEach(f => answers[f.key] = $$(`[data-sign=${f.key}]:checked`, box).map(i => +i.value));
    const o = await api("screen/answers", { id: r.id, answers });
    $("#outcomes").innerHTML = o.outcomes.map(x => `<div class="note ${LEVEL[x.level][1]}"><h3>${LEVEL[x.level][0]}: ${esc(x.name || "")}</h3>${x.advice.map(t => `<p>${esc(t)}</p>`).join("")}<p><strong>Ask for:</strong> ${esc(x.test)}</p></div>`).join("") + `<p>These check-ups are now in <a href="#plan">your plan</a>.</p>`;
    $("#outcomes").focus();
    const em = o.outcomes.find(x => x.level === "emergency"); if (em) urgentHelp(em.advice[0]); });
  box.focus();
}

// Plan -----------------------------------------------------------------------------
const BAND = { below: "below the healthy range", healthy: "in the healthy range", above: "above the healthy range", high: "well above the healthy range" };
async function plan() {
  const d = await api("plan"); if (page !== "plan") return; const b = d.body;
  main.innerHTML = `<header class="lead"><h1>Your plan</h1><p class="soft">Built from your details, your self-check and recent habits. Your doctor's advice comes first.</p></header>
  ${d.has_profile ? "" : `<div class="note warn row between"><p>Add your age, height and weight to get check-up suggestions that fit you.</p><a class="button" href="#settings">Add details</a></div>`}
  <section class="stack"><h2>Check-ups to ask about</h2>${b.bmi ? `<p>Your BMI is ${b.bmi}, ${BAND[b.band]}. ${b.waist_ratio ? `Your waist is ${b.waist_ratio} of your height${b.waist_band === "healthy" ? ", which is healthy" : ", and under 0.5 is the healthy range"}.` : ""}</p>` : ""}
  <ul class="lines sheet">${d.checkups.map(c => `<li><strong>${esc(c.test)}</strong><span>${esc(c.why)}</span><span class="soft" style="font-size:.93rem">${c.url ? `<a href="${esc(c.url)}" target="_blank" rel="noreferrer">${esc(c.source)}</a>` : esc(c.source)}</span></li>`).join("")}</ul></section>
  <div class="cols"><section class="stack"><h2>Food ideas for today</h2><ul class="lines">${d.menu.map(m => `<li><strong>${m.meal}</strong><span>${esc(m.food)}</span></li>`).join("")}</ul><p class="soft">Swap anything you are allergic to or do not eat.</p><ul>${d.tips.map(t => `<li>${esc(t)}</li>`).join("")}</ul></section>
  <section class="stack"><h2>Desk movements</h2><p>${d.exercise_week} of the 150 minutes a week that WHO advises. Muscle strengthening twice a week helps too.</p><div><button class="main" id="routine">Start a short routine</button></div>
  <ul class="lines">${d.moves.map(m => `<li><strong>${m.name}, ${m.seconds} seconds</strong><span>${m.how}</span></li>`).join("")}</ul><p class="soft">Stop if anything hurts or you feel dizzy or short of breath.</p></section></div>
  <details><summary>Where the guidance comes from</summary><ul>${d.sources.map(s => `<li><a href="${esc(s.url)}" target="_blank" rel="noreferrer">${esc(s.name)}</a></li>`).join("")}</ul></details>`;
  $("#routine").onclick = () => routine(d.moves.slice(0, 5));
}
function routine(moves) {
  let i = 0, left = moves[0].seconds, timer, paused = false;
  const total = moves.reduce((n, m) => n + m.seconds, 0);
  const draw = () => { const m = moves[i]; dialog.innerHTML = `<div class="stack"><p class="soft">Movement ${i + 1} of ${moves.length}</p><h2>${m.name}</h2><p>${m.how}</p><p class="count num" aria-hidden="true">${left}</p><div class="row"><button class="main" data-a="pause">${paused ? "Continue" : "Pause"}</button><button data-a="skip">Skip</button><button data-a="stop">Stop</button></div></div>`;
    $$("[data-a]", dialog).forEach(b => b.onclick = () => ({ pause: () => { paused = !paused; draw(); }, skip: next, stop: () => dialog.close() })[b.dataset.a]()); };
  const next = () => { if (++i >= moves.length) { clearInterval(timer); dialog.innerHTML = `<div class="stack"><h2>Routine finished</h2><p>That was about ${Math.round(total / 60)} minutes. Log a walk or sport on the Today page to count it towards your week.</p><div><button class="main">Close</button></div></div>`; $("button", dialog).onclick = () => dialog.close(); return; } left = moves[i].seconds; draw(); };
  timer = setInterval(() => { if (paused) return; if (--left <= 0) next(); else $(".count", dialog).textContent = left; }, 1000);
  dialog.addEventListener("close", () => clearInterval(timer), { once: true });
  draw(); dialog.showModal();
}

// Settings -------------------------------------------------------------------------
async function settings() {
  const { settings: s, alert_names, demo } = await api("settings"); if (page !== "settings") return; const p = s.profile;
  const num = (k, label, v, hint = "", group = "") => `<label>${label}<input type="number" step="any" data-${group || "set"}="${k}" value="${v ?? ""}">${hint && `<span class="soft">${hint}</span>`}</label>`;
  const tick = (k, label, v, group = "set") => `<label class="check"><input type="checkbox" data-${group}="${k}" ${v ? "checked" : ""}><span>${label}</span></label>`;
  const pick = (k, label, v, opts, group = "set", hint = "") => `<label>${label}<select data-${group}="${k}">${opts.map(([a, t]) => `<option value="${a}" ${a === v ? "selected" : ""}>${t}</option>`).join("")}</select>${hint && `<span class="soft">${hint}</span>`}</label>`;
  main.innerHTML = `<header class="lead"><h1>Settings</h1><p class="soft">Everything here stays on this computer, except what the Gemini section describes.</p></header>
  <form class="stack" style="gap:36px">
  <section class="sheet stack"><h2>About you</h2><div class="form">
   <label>Name<input data-prof="name" maxlength="40" value="${esc(p.name)}"></label>${num("age", "Age", p.age, "", "prof")}
   ${pick("sex", "Sex", p.sex, [["", "Prefer not to say"], ["female", "Female"], ["male", "Male"]], "prof", "Used for the water goal")}
   ${num("height_cm", "Height in cm", p.height_cm, "", "prof")}${num("weight_kg", "Weight in kg", p.weight_kg, "", "prof")}${num("waist_cm", "Waist in cm", p.waist_cm, "Halfway between your lowest rib and hip bone", "prof")}
   ${pick("diet", "Food choice", p.diet, [["any", "Everything"], ["vegetarian", "Vegetarian"], ["vegan", "Vegan"]], "prof")}</div>
   <div>${tick("asian_cutoffs", "My family background is Asian, Middle Eastern, Black African or African-Caribbean. This uses the lower BMI ranges that NICE advises.", p.asian_cutoffs, "prof")}${tick("family_diabetes", "A parent, brother or sister has diabetes", p.family_diabetes, "prof")}${tick("diabetes", "I have diabetes", p.diabetes, "prof")}${tick("high_bp", "I have high blood pressure", p.high_bp, "prof")}${tick("smoker", "I smoke or chew tobacco", p.smoker, "prof")}${tick("pregnant", "I am pregnant", p.pregnant, "prof")}${tick("fluid_limit", "My doctor limits how much I drink. This turns off water reminders.", p.fluid_limit, "prof")}</div></section>
  <section class="stack"><h2>Camera and tracking</h2><div>${tick("camera_enabled", "Use the camera. When off, only screen time is tracked.", s.camera_enabled)}${tick("auto_screen", "Look for eye and skin signs quietly during the day. Sit within about 70 cm for this to work.", s.auto_screen)}${tick("mic_enabled", "Use the microphone for coughs, sneezes and \u201cHey Guardian\u201d. Sound never leaves this computer.", s.mic_enabled)}${tick("autostart", "Start when I sign in to this computer", s.autostart)}</div>
   <div class="form">${pick("camera_mode", "How often to look", s.camera_mode, [["balanced", "30 seconds each minute"], ["continuous", "Almost all the time"]], "set", "More looking catches more drinks but uses more battery")}${num("camera_index", "Camera number", s.camera_index, "0 is the built-in camera")}${num("sitting_distance_cm", "Your eyes to the camera, in cm", s.sitting_distance_cm, "Measure once, then save your posture on the Check-up page")}${num("ml_per_drink_seen", "Millilitres per drink seen", s.ml_per_drink_seen, "A camera cannot measure the amount, so this is a guess")}</div></section>
  <section class="stack"><h2>Gemini</h2><p>${s.gemini_on ? "On. It names what you eat and drink, and answers questions. One picture is sent when you seem to eat or drink, with the upper half of each face it finds covered. On the free plan Google may review what is sent." : "Off. Nothing is sent to Google."}</p><div class="row"><button type="button" id="gemini">${s.gemini_on ? "Change key" : "Add a free key"}</button>${s.gemini_on ? `<button type="button" id="gemini-off">Turn off and remove key</button>` : ""}</div>
   ${s.gemini_on ? `<div class="form"><label>Model<input data-set="gemini_model" value="${esc(s.gemini_model)}"></label>${num("gemini_daily_limit", "Most requests a day", s.gemini_daily_limit, "The free limit differs per model. Google AI Studio shows yours")}</div>` : ""}</section>
  <section class="stack"><h2>3D body</h2><p>Its shape follows your height, weight and sex above. Your face is added only if you take a picture for it.</p><div class="row"><button type="button" id="face-new">Take a face picture</button><button type="button" id="face-off">Remove my face picture</button></div></section>
  <section class="stack"><h2>Reminders</h2><div class="form">${num("eye_break_min", "Rest eyes after, minutes", s.eye_break_min)}${num("move_break_min", "Stand up after, minutes", s.move_break_min)}${num("water_gap_min", "Drink reminder after, minutes", s.water_gap_min)}${num("screen_limit_h", "Daily screen limit, hours", s.screen_limit_h)}${num("alert_gap_min", "Least time between reminders, minutes", s.alert_gap_min)}${num("water_goal_ml", "Water goal in ml", s.water_goal_ml, "Leave blank to use the standard amount for you")}
   ${["breakfast", "lunch", "dinner"].map(m => `<label>Usual ${m}<input type="time" data-set="${m}_time" value="${s[m + "_time"]}"></label>`).join("")}
   <label>Quiet from<input type="time" data-set="quiet_start" value="${s.quiet_start}"></label><label>Quiet until<input type="time" data-set="quiet_end" value="${s.quiet_end}"></label></div>
   <fieldset><legend>Remind me about</legend><div class="form" style="gap:0 18px">${Object.entries(alert_names).map(([k, n]) => `<label class="check"><input type="checkbox" data-alert="${k}" ${s.disabled_alerts.includes(k) ? "" : "checked"}><span>${n}</span></label>`).join("")}</div></fieldset></section>
  <section class="stack"><h2>Voice</h2>${tick("voice_enabled", "Speak the more important reminders. The voice is silent in quiet hours and on calls it can detect.", s.voice_enabled)}<div class="form"><label>Volume<input type="range" min="0" max="100" data-set="voice_volume" value="${s.voice_volume}"></label>${num("voice_gap_min", "Speak at most every, minutes", s.voice_gap_min)}</div><div><button type="button" id="voice">Save and play sample</button></div></section>
  <div><button class="main">Save settings</button></div></form>
  <section class="stack"><h2>Your data</h2><p>Readings are deleted after ${s.retention_days} days. Export them to keep a copy or show a doctor.</p><div class="row"><button id="export">Export my data</button><button class="danger" id="wipe">Delete all my data</button></div></section>`;
  const save = async () => { const out = { profile: {}, disabled_alerts: $$("[data-alert]:not(:checked)").map(i => i.dataset.alert) };
    const read = i => i.type === "checkbox" ? i.checked : i.type === "number" ? (i.value === "" ? null : +i.value) : i.type === "range" ? +i.value : i.value;
    $$("[data-set]").forEach(i => out[i.dataset.set] = read(i)); $$("[data-prof]").forEach(i => out.profile[i.dataset.prof] = read(i));
    if (out.autostart === s.autostart) delete out.autostart;
    await api("settings", out); s.autostart = out.autostart ?? s.autostart; };
  $("form", main).onsubmit = attempt(async e => { e.preventDefault(); await save(); toast("Settings saved"); });
  $("#gemini").onclick = geminiDialog; $("#face-new").onclick = faceDialog;
  if ($("#gemini-off")) $("#gemini-off").onclick = attempt(async () => { await api("settings", { gemini_key: "" }); toast("Gemini is off and the key is removed"); await settings(); });
  $("#face-off").onclick = attempt(async () => { await api("avatar", null, "DELETE"); toast("Face picture removed"); });
  $("#voice").onclick = attempt(async () => { await save(); await api("test-voice", {}); });
  $("#export").onclick = attempt(async () => { const r = await fetch("/api/export", { headers: { "X-HealthGuard": TOKEN } }); const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = "healthguard-export.json"; a.click(); toast("Exported"); });
  $("#wipe").onclick = () => { dialog.innerHTML = `<form class="stack"><h2>Delete all your data?</h2><p>This removes every reading, log and setting from this computer and stops tracking. It cannot be undone.</p><label>Type DELETE to confirm<input name="c" autocomplete="off" autofocus></label><div class="row"><button class="danger">Delete all my data</button><button type="button" data-close>Cancel</button></div></form>`;
    $("[data-close]", dialog).onclick = () => dialog.close();
    $("form", dialog).onsubmit = attempt(async e => { e.preventDefault(); await api("delete-all", { confirm: e.target.c.value }); dialog.close(); toast("Deleted"); location.hash = "today"; }); dialog.showModal(); };
}

// Routing ----------------------------------------------------------------------------
const PAGES = { today, trends, check, plan, settings };
function clearPage() { timers.forEach(clearInterval); timers = []; tip.hidden = true; feed = null; bodyView?.destroy(); bodyView = null; hasFace = null; main.classList.remove("wide"); }
const go = attempt(async () => {
  clearPage();
  page = PAGES[location.hash.slice(1)] ? location.hash.slice(1) : "today";
  $$("nav a").forEach(a => a.hash === "#" + page ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  const t = await api("today");
  if (!t.settings.consent) return welcome();
  $("#pause").hidden = false; showStatus(t.status);
  await PAGES[page](); main.focus({ preventScroll: true }); scrollTo(0, 0);
  every(20000, attempt(async () => { if (document.hidden || dialog.open) return; if (page === "today") await today(); else showStatus((await api("today")).status); }));
});
addEventListener("hashchange", go); go();
