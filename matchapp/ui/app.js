"use strict";
const EXT_ORIGIN = document.querySelector('meta[name="matchapp-ext"]').content;
const TOKEN = document.querySelector('meta[name="matchapp-token"]').content;
let STATE = null;

async function api(path, body) {
  const opt = { headers: { "X-Token": TOKEN } };
  if (body !== undefined) { opt.method = "POST"; opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === "class" ? e.className = v : k.startsWith("on") ? e.addEventListener(k.slice(2), v) : e.setAttribute(k, v);
  for (const c of kids.flat()) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
};
const LABEL = { needs_data: "Needs match data", ready: "Ready", review: "Ready to review", skipped: "Skipped", done: "Done", processing: "Processing", error: "Error" };

// Ask the extension to work. It reads PractiScore in the browser tab.
// In the side panel the parent page passes the message on. In a normal tab, a content script of the extension listens on this page.
const send = (msg) => { if (window.parent !== window) window.parent.postMessage(msg, EXT_ORIGIN); else window.postMessage(msg, location.origin); };
const capture = (id, fromTab = false) => async () => {
  try { await api("/api/active", { match: id }); } catch (e) { alert(e.message); return; }
  send({ type: "matchapp-capture", matchId: id, fromTab });
  refresh();
};

const forget = (id) => async () => {
  if (!confirm("Remove the captured PractiScore data for this match? Your clips and finished videos stay.")) return;
  try { await api(`/api/match/${id}/forget`, {}); } catch (e) { alert(e.message); }
  refresh();
};

// 1,2,3,5 -> "1-3, 5"
const ranges = (nums) => { const out = []; for (let i = 0; i < nums.length; i++) { let j = i; while (j + 1 < nums.length && nums[j + 1] === nums[j] + 1) j++; out.push(j > i ? `${nums[i]}-${nums[j]}` : `${nums[i]}`); i = j; } return out.join(", "); };

const shortName = (n) => n.replace(/\s+Presented by.*$/i, "").replace(/\s*\|.*$/, "");
const prettyDate = (iso) => { const d = new Date(iso + "T12:00:00"); return isNaN(d) ? iso : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }); };
const ordinal = (n) => { const v = n % 100, s = ["th", "st", "nd", "rd"]; return n + (s[(v - 20) % 10] || s[v] || s[0]); };

function banner() {
  const ms = STATE.matches, needs = ms.filter(m => m.state === "needs_data").length, ready = ms.filter(m => m.state === "ready").length;
  const inReview = ms.filter(m => m.state === "review").length;
  const c = STATE.capture, fresh = c.at && (Date.now() / 1000 - c.at) < 600, d = c.detail;
  const b = document.getElementById("banner");
  b.replaceChildren();
  const line = (t, cls = "") => el("div", { class: "line " + cls }, t);
  const facts = () => d ? [line("• " + prettyDate(d.date) + " · " + d.stages + " stages", "meta"),
    line("• " + d.division + " · " + ordinal(d.place) + " of " + d.total + " overall", "meta")] : [];
  const btn = (label, path, cls = "") => el("button", { class: cls, onclick: async () => { try { await api(path, {}); } catch (e) { alert(e.message); } refresh(); } }, label);
  let cls = "", kids = [];
  if (STATE.progress.running) {
    kids = [el("b", {}, "Processing"), line("Watch the log at the bottom.", "meta"), line("A notification shows when each match is done.", "meta")];
  } else if (c.pending && d) {
    cls = "error";
    kids = [el("b", {}, "Check this match before it is saved"), line(shortName(d.name)), ...facts(), ...c.problems.map(p => line("⚠ " + p)),
      el("div", { class: "row" }, btn("Save anyway", `/api/match/${c.pending}/confirm`, "primary"), btn("Cancel", `/api/match/${c.pending}/cancel`))];
  } else if (fresh && c.kind === "error") {
    cls = "error"; kids = [el("b", {}, "Capture failed"), line(c.text)];
  } else if (fresh && c.kind === "info") {
    cls = "busy"; kids = [el("b", {}, "Working…"), line(c.text)];
  } else {
    if (fresh && c.kind === "ok" && d) kids.push(line("✓ Saved: " + shortName(d.name), "ok"), ...facts(), el("div", { class: "gap" }));
    if (needs) {
      const matchedN = ms.filter(m => m.state === "needs_data" && m.suggest).length;
      kids.push(el("b", {}, `Next: ${needs} match${needs > 1 ? "es" : ""} need data`));
      if (matchedN) kids.push(line(`${matchedN} matched to PractiScore. Press Capture all, or Capture on one.`));
      if (matchedN < needs) kids.push(line(`${needs - matchedN} not matched: open the match in the PractiScore tab, then press Capture.`, "meta"), line("Or press Skip if it was not a match.", "meta"));
      const matched = ms.filter(m => m.state === "needs_data" && m.suggest).length;
      if (matched) kids.push(el("div", { class: "row" }, el("button", { class: "primary", onclick: () => send({ type: "matchapp-capture", all: true }) }, `Capture all ${matched} matched`)));
      if (ready) kids.push(line(`${ready} ready. You can press Process now.`, "ok"));
    } else if (ready) {
      cls = "ok";
      kids.push(el("b", {}, "Ready to process"), line("Process makes the horizontal videos first. You then review them."), line("Press Process at the bottom.", "meta"));
    } else if (inReview) {
      cls = "ok";
      kids.push(el("b", {}, `Next: review ${inReview} match${inReview > 1 ? "es" : ""}`), line("1. Press Review clips on a match. Fix what you find."),
        line("2. Press Finalize. It makes the vertical videos and the match videos."),
        el("div", { class: "row" }, el("button", { class: "primary", onclick: async () => { for (const m of ms.filter(x => x.state === "review")) { try { await api(`/api/match/${m.id}/finalize`, {}); } catch (e) { alert(e.message); break; } } refresh(); } }, inReview > 1 ? `Finalize all ${inReview}` : "Finalize")));
    } else kids.push(el("b", {}, "Nothing to do"), line("Plug in the camera, or press Add folder.", "meta"));
  }
  b.className = cls;
  b.append(...kids);
}

// ---------------------------------------------------------------- review editor
const REVIEW = { open: false, match: "", data: null, proposal: {}, busy: false, lastState: "" };
const mediaUrl = (kind, folder, file, v = 0) => `/${kind}?folder=${encodeURIComponent(folder)}&file=${encodeURIComponent(file)}&v=${v}&t=${TOKEN}`;

async function openReview(id) {
  REVIEW.open = true; REVIEW.match = id; REVIEW.proposal = {};
  await loadReview();
  document.querySelectorAll(".listing, #banner, #scan, #addFolder").forEach(n => n.hidden = true);
  document.getElementById("review").hidden = false;
}
function closeReview() {
  REVIEW.open = false;
  document.querySelectorAll(".listing, #banner, #scan, #addFolder").forEach(n => n.hidden = false);
  document.getElementById("review").hidden = true;
  refresh();
}
async function loadReview() {
  try { REVIEW.data = await api(`/api/review?match=${REVIEW.match}`); REVIEW.lastState = REVIEW.data.state; } catch (e) { alert(e.message); }
  renderReview();
}
async function change(folder, clip, changes) {
  try { await api("/api/review/override", { folder, clip, changes }); } catch (e) { alert(e.message); }
  delete REVIEW.proposal[clip];
  await loadReview();
}
async function suggest(folder, clip, text) {
  if (!text.trim()) return;
  REVIEW.proposal[clip] = { busy: true }; renderReview();
  try { const r = await api("/api/review/suggest", { folder, clip, text }); REVIEW.proposal[clip] = { ...r, text }; }
  catch (e) { REVIEW.proposal[clip] = { error: e.message }; }
  renderReview();
}
const secs = (n) => (n === null || n === undefined) ? "?" : `${(+n).toFixed(1)} s`;
const changeText = (c) => {
  const parts = [];
  if (c.skip !== undefined) parts.push(c.skip ? "remove the clip" : "keep the clip");
  if (c.stage !== undefined) parts.push(`stage ${c.stage}`);
  if (c.beep !== undefined) parts.push(`beep at ${c.beep} s`);
  if (c.start !== undefined) parts.push(`start at ${c.start} s`);
  if (c.end !== undefined) parts.push(`end at ${c.end} s`);
  if (c.start_pad !== undefined) parts.push(`start ${Math.abs(c.start_pad)} s ${c.start_pad > 0 ? "later" : "earlier"}`);
  if (c.end_pad !== undefined) parts.push(`end ${Math.abs(c.end_pad)} s ${c.end_pad > 0 ? "later" : "earlier"}`);
  if (c.look_down !== undefined) parts.push(`look down ${c.look_down} degrees`);
  return parts.join(", ") || "no change";
};

// A stepper for a time shift of the cut: - value +. The step is 0.25 s. The value is the shift from the automatic cut.
const STEP = 0.25, SHIFT_LIMIT = 30;
const timers = {};
function stepper(folder, c, field, label) {
  const ov = c.overrides || {};
  let value = +(ov[field] || 0);
  const num = el("button", { class: "stepval", title: "Click to set back to 0" }, "");
  const show = () => { num.textContent = value === 0 ? "0" : (value > 0 ? "+" : "−") + Math.abs(value).toFixed(2).replace(/0$/, ""); num.classList.toggle("on", value !== 0); };
  const send = () => {
    clearTimeout(timers[c.clip + field]);
    timers[c.clip + field] = setTimeout(async () => {
      try {
        const r = await api("/api/review/override", { folder, clip: c.clip, changes: { [field]: value === 0 ? null : value } });
        REVIEW.data.pending = Array.from({ length: r.pending }, (_, i) => i);
        renderReviewBar();
      } catch (e) { alert(e.message); }
    }, 400);
  };
  const move = (d) => () => { value = Math.max(-SHIFT_LIMIT, Math.min(SHIFT_LIMIT, Math.round((value + d) * 100) / 100)); show(); send(); };
  num.onclick = () => { value = 0; show(); send(); };
  show();
  return el("div", { class: "stepper" }, el("span", { class: "meta" }, label),
    el("button", { class: "small", title: `${label} ${STEP} s earlier`, onclick: move(-STEP) }, "−"), num,
    el("button", { class: "small", title: `${label} ${STEP} s later`, onclick: move(STEP) }, "+"), el("span", { class: "meta" }, "s"));
}

function clipRow(folder, c) {
  const ov = c.overrides || {}, removed = !!ov.skip;
  const prop = REVIEW.proposal[c.clip];
  const thumb = c.busy
    ? el("div", { class: "thumb empty" }, "Rendering… the video will show here when the match is done")
    : c.video && !removed
    ? el("img", { class: "thumb", src: mediaUrl("thumb", folder, c.video, c.version), title: "Play", onclick: (ev) => {
        const v = el("video", { class: "thumb", src: mediaUrl("media", folder, c.video, c.version), controls: "", autoplay: "" });
        ev.target.replaceWith(v);
      } })
    : el("div", { class: "thumb empty" }, removed ? "Removed" : "No video yet");
  const quick = (label, changes) => el("button", { class: "small", onclick: () => change(folder, c.clip, changes) }, label);
  const input = el("input", { type: "text", class: "fix", placeholder: "Describe a fix, for example: the end is cut off early" });
  const send = () => suggest(folder, c.clip, input.value);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
  const lines = [
    el("div", {}, el("b", {}, c.label || "Clip"), " ", el("span", { class: "meta" }, c.clip.replace(/^PRO_VID_/, "").replace(/\.mp4$/, "")),
      c.overrides_text ? el("span", { class: "chip ready" }, "changed: " + c.overrides_text) : ""),
    el("div", { class: "meta" }, `Cut ${secs(c.start)} to ${secs(c.end)} of ${secs(c.clip_length)}. Your last shot: ${secs(c.last_shot)}.`),
    c.end_reason ? el("div", { class: "meta" }, "End: " + c.end_reason) : "",
    c.warning ? el("div", { class: "warn" }, "⚠ " + c.warning + ". The camera stopped early. A fix cannot add footage.") : "",
  ];
  const controls = removed
    ? [quick("Restore this clip", { skip: null })]
    : [stepper(folder, c, "start_pad", "Start"), stepper(folder, c, "end_pad", "End"),
       Object.keys(ov).length ? quick("Undo my changes", { skip: null, stage: null, beep: null, start: null, end: null, start_pad: null, end_pad: null, look_down: null }) : "",
       el("button", { class: "small danger", title: "Remove this clip from the match video", onclick: () => { if (confirm("Remove this clip from the match video?")) change(folder, c.clip, { skip: true }); } }, "🗑 Remove")];
  const proposal = !prop ? "" : prop.busy ? el("div", { class: "meta" }, "Asking Claude…")
    : prop.error ? el("div", { class: "warn" }, prop.error)
    : el("div", { class: "proposal" }, el("div", {}, "Proposed: ", el("b", {}, changeText(prop.changes)), el("div", { class: "meta" }, prop.explanation)),
        Object.keys(prop.changes).length ? el("button", { class: "primary small", onclick: () => change(folder, c.clip, prop.changes) }, "Use this") : "",
        el("button", { class: "small", onclick: () => { delete REVIEW.proposal[c.clip]; renderReview(); } }, "Dismiss"));
  return el("div", { class: "card clip" + (removed ? " removed" : "") }, thumb,
    el("div", { class: "main" }, ...lines, el("div", { class: "controls" }, ...controls),
      el("div", { class: "fixrow" }, input, el("button", { class: "small", onclick: send }, "Suggest")), proposal));
}

function otherRow(folder, c) {
  const st = el("input", { type: "number", min: 1, max: 99, class: "num", placeholder: "Stage" });
  const bp = el("input", { type: "number", min: 0, step: 0.1, class: "num", placeholder: "Beep (s)" });
  return el("div", { class: "card clip other" },
    el("div", { class: "main" }, el("div", {}, el("b", {}, c.clip.replace(/^PRO_VID_/, "").replace(/\.mp4$/, "")), " ", el("span", { class: "meta" }, secs(c.clip_length))),
      el("div", { class: "meta" }, c.status || "not analyzed"),
      el("div", { class: "fixrow" }, "Use it as a stage:", st, bp,
        el("button", { class: "small", onclick: () => {
          if (!st.value || !bp.value) { alert("Give the stage number and the time of the beep."); return; }
          change(folder, c.clip, { stage: +st.value, beep: +bp.value });
        } }, "Use"))));
}

function renderReviewBar() {
  const btn = document.querySelector("#review .reviewbar .primary");
  if (!btn || !STATE || !REVIEW.data) return;
  const n = REVIEW.data.pending.length;
  btn.textContent = n ? `Apply ${n} change${n > 1 ? "s" : ""}` : "No changes yet";
  btn.disabled = STATE.progress.running || !n;
}

function renderReview() {
  const box = document.getElementById("review"), d = REVIEW.data;
  box.replaceChildren();
  if (!d) return;
  const n = d.pending.length, running = STATE && STATE.progress.running;
  const apply = el("button", { class: "primary", disabled: (!n || running) ? "" : null, onclick: async () => {
    try { await api("/api/review/apply", { match: d.match }); } catch (e) { alert(e.message); return; }
    closeReview();
  } }, n ? `Apply ${n} change${n > 1 ? "s" : ""}` : "No changes yet");
  if (!n || running) apply.disabled = true; else apply.removeAttribute("disabled");
  const fin = el("button", { title: "Make the vertical videos and the match videos", onclick: async () => {
    if (n && !confirm("You have changes that are not applied. Finalize now anyway? Press Apply first to include them.")) return;
    try { await api(`/api/match/${d.match}/finalize`, {}); } catch (e) { alert(e.message); return; }
    closeReview();
  } }, "Finalize");
  if (running || d.state === "done") fin.disabled = true;
  box.append(el("div", { class: "reviewbar" }, el("button", { onclick: closeReview }, "← Back"), el("b", {}, "Review: " + d.title), el("div", { class: "spacer" }), apply, fin));
  box.append(el("p", { class: "hint" }, "Play a clip, then fix it. Changes wait until you press Apply. Apply renders only the clips that changed. When the clips look right, press Finalize: it makes the vertical videos and the match videos."));
  for (const f of d.folders) {
    if (d.folders.length > 1) box.append(el("h2", {}, f.name));
    f.used.forEach(c => box.append(clipRow(f.name, c)));
    if (!f.used.length) box.append(el("p", { class: "hint" }, "No stage videos in this folder."));
    if (f.other.length) {
      const det = el("details", {}, el("summary", {}, `Not used (${f.other.length}): no beep, or no matching stage`));
      f.other.forEach(c => det.append(otherRow(f.name, c)));
      box.append(det);
    }
  }
}

function card(m) {
  const act = [];
  const post = (p, b) => async () => { try { await api(p, b || {}); } catch (e) { alert(e.message); } refresh(); };
  if (m.state === "needs_data") {
    act.push(el("button", { class: "primary", onclick: capture(m.id) }, m.suggest ? "Capture" : "Capture from open tab"));
    if (m.suggest) act.push(el("button", { class: "small", title: "Use the match that is open in the PractiScore tab", onclick: capture(m.id, true) }, "Use open tab"));
    act.push(el("button", { class: "small", onclick: post(`/api/match/${m.id}/skip`) }, "Skip"));
  } else if (m.state === "ready") {
    act.push(el("button", { class: "small", onclick: post(`/api/match/${m.id}/skip`) }, "Skip"));
    act.push(el("button", { class: "small", onclick: capture(m.id) }, "Capture again"));
    act.push(el("button", { class: "small", title: "Remove the captured PractiScore data and start this match again", onclick: forget(m.id) }, "Start over"));
  } else if (m.state === "skipped") {
    act.push(el("button", { class: "small", onclick: post(`/api/match/${m.id}/unskip`) }, "Undo skip"));
  } else if (m.state === "review") {
    act.push(el("button", { class: "primary", onclick: () => openReview(m.id) }, "Review clips"));
    act.push(el("button", { title: "Make the vertical videos and the match videos", onclick: post(`/api/match/${m.id}/finalize`) }, "Finalize"));
    act.push(el("button", { class: "small", title: "Check the clips again and render only what changed", onclick: post(`/api/match/${m.id}/reprocess`) }, "Process again"));
    act.push(el("button", { class: "small", title: "Remove the captured PractiScore data and start this match again", onclick: forget(m.id) }, "Start over"));
  } else if (m.state === "done" || m.state === "error") {
    act.push(el("button", { class: "primary", onclick: () => openReview(m.id) }, "Review clips"));
    act.push(el("button", { class: "small", onclick: post(`/api/match/${m.id}/reprocess`) }, "Process again"));
    act.push(el("button", { class: "small", title: "Remove the captured PractiScore data and start this match again", onclick: forget(m.id) }, "Start over"));
  }
  const folders = el("ul", { class: "folders" }, m.folders.map(f => el("li", {},
    f.name, el("span", { class: "meta" }, `${f.clips} clips${f.stage_videos !== undefined ? ` · ${f.stage_videos} stage video${f.stage_videos === 1 ? "" : "s"}` : ""}${f.has_data ? " · data saved" : ""}${f.adhoc ? " · added by hand" : ""}`),
    (m.folders.length > 1 && m.state !== "processing") ? el("button", { class: "small", onclick: post(`/api/match/${m.id}/split`, { folder: f.name }) }, "Split off") : "")));
  return el("div", { class: "card" + (STATE.active === m.id && m.state === "needs_data" ? " active" : "") },
    el("div", { class: "main" },
      el("div", {}, el("span", { class: "title" }, m.title), " ", el("span", { class: `chip ${m.state}` }, LABEL[m.state] || m.state)),
      m.url ? el("div", { class: "meta" }, m.url) : "",
      m.stages ? el("div", { class: m.stages.found < m.stages.total ? "warn" : "ok" },
        `Stage videos: ${m.stages.found} of ${m.stages.total} stages`, m.stages.missing.length ? ` · none for ${ranges(m.stages.missing)}` : "") : "",
      m.suggest ? el("div", { class: "meta" }, "PractiScore: " + shortName(m.suggest.name) + " · " + prettyDate(m.suggest.date)) : "",
      m.message ? el("div", { class: "meta" }, m.message) : "",
      folders),
    el("div", { class: "actions" }, act));
}

function render() {
  const todo = document.getElementById("todo"), handled = document.getElementById("handled");
  todo.replaceChildren(); handled.replaceChildren();
  const ms = STATE.matches;
  const open = ms.filter(m => ["needs_data", "ready", "review", "skipped", "processing"].includes(m.state));
  const done = ms.filter(m => ["done", "error"].includes(m.state));
  open.forEach(m => todo.append(card(m)));
  done.forEach(m => handled.append(card(m)));
  if (!open.length) todo.append(el("p", { class: "hint" }, "Nothing to do. Add a folder, or plug in the camera."));
  const needs = ms.filter(m => m.state === "needs_data").length, ready = ms.filter(m => m.state === "ready").length;
  document.getElementById("todoHint").textContent = needs
    ? "" : "";
  banner();
  const p = STATE.progress;
  document.getElementById("process").disabled = p.running || ready === 0;
  document.getElementById("progressTitle").textContent = p.running
    ? `Processing match ${p.match_no} of ${p.matches_total}: ${p.current || "starting"}`
    : "Idle";
  const phases = {
    check: `Step 1 of ${p.steps}: checking clips for a start beep. ${p.step_done} of ${p.step_total} checked.`,
    render: `Step 2 of ${p.steps}: making ${p.mode === "first" ? "the horizontal" : "the vertical"} stage videos. ${p.step_done} of ${p.step_total} finished.`,
    build: "Step 3 of 3: building the match videos (horizontal and vertical).",
  };
  document.getElementById("progressStep").textContent = p.running ? (phases[p.phase] || "Starting…") : "";
  const log = document.getElementById("log"), atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 8;
  log.textContent = p.lines.slice(-60).join("\n");
  if (atEnd) log.scrollTop = log.scrollHeight;
}

async function refresh() {
  try {
    STATE = await api("/api/state"); render();
    if (REVIEW.open) {
      const m = STATE.matches.find(x => x.id === REVIEW.match);
      if (m && m.state !== REVIEW.lastState) await loadReview(); else renderReviewBar();
    }
  } catch (e) { document.getElementById("progressTitle").textContent = "Cannot reach the app: " + e.message; }
}

document.getElementById("scan").onclick = () => send({ type: "matchapp-scan" });
document.getElementById("addFolder").onclick = async () => {
  try { const r = await api("/api/folder/add", { pick: true }); if (r.message) console.log(r.message); } catch (e) { alert(e.message); }
  refresh();
};
document.getElementById("process").onclick = async () => {
  try { await api("/api/process", { force: document.getElementById("force").checked }); } catch (e) { alert(e.message); }
  refresh();
};
refresh();
setInterval(refresh, 2000);
