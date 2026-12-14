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
        el("div", { class: "row" },
          el("button", { class: "primary", title: "One run: the matches go one after another", onclick: finalizeAll(false) }, inReview > 1 ? `Finalize all ${inReview}` : "Finalize"),
          el("button", { title: "Finalize, then upload each horizontal match video to YouTube as a private video", onclick: finalizeAll(true) }, "Finalize and post to YouTube")),
        ytLine());
    } else kids.push(el("b", {}, "Nothing to do"), line("Plug in the camera, or press Add folder.", "meta"));
  }
  b.className = cls;
  b.append(...kids);
}

// YouTube: the post buttons need a connection. This line shows the state and the Connect button.
const finalizeAll = (post) => async () => {
  try { await api("/api/finalize_all", post ? { post: true } : {}); } catch (e) { alert(e.message); }
  refresh();
};
function ytLine() {
  const y = STATE.youtube || {};
  if (y.connected) return el("div", { class: "meta" }, "YouTube is connected. Videos go up as " + y.privacy + ".");
  if (!y.client_file) return el("div", { class: "warn" }, "YouTube: the client file is missing. See the README, section YouTube.");
  return el("div", { class: "row" }, el("span", { class: "warn" }, "YouTube is not connected."),
    el("button", { class: "small", onclick: async () => { try { await api("/api/youtube/connect", {}); alert("Sign in with the Google window that opened. Then come back here."); } catch (e) { alert(e.message); } refresh(); } }, "Connect YouTube"));
}

// ---------------------------------------------------------------- review editor
const REVIEW = { open: false, match: "", data: null, proposal: {}, busy: false, lastState: "", openOther: {} };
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

const mmss = (n) => (n === null || n === undefined) ? "?" : `${Math.floor(n / 60)}:${String(Math.round(n % 60)).padStart(2, "0")}`;
const camTime = (rec) => { const m = /(\d{2})(\d{2})(\d{2})$/.exec(rec || ""); if (!m) return ""; const h = +m[1]; return `${((h + 11) % 12) + 1}:${m[2]} ${h < 12 ? "AM" : "PM"}`; };

function otherRow(folder, c) {
  const confirmed = c.not_stage;
  const beepIn = el("input", { type: "number", min: 0, step: 0.05, class: "num", placeholder: "Beep (s)" });
  const result = el("div", { class: "suggestions" });
  const playBox = el("div", { class: "playbox" });
  const url = (kind) => `/proxy?folder=${encodeURIComponent(folder)}&file=${encodeURIComponent(c.clip)}&kind=${kind}&t=${TOKEN}`;
  let player = null, prepared = false;
  // The small video preview is made only when you ask for it (about 10 s for each minute of the clip).
  const prepare = async () => {
    if (prepared || confirmed) return; prepared = true;
    playBox.replaceChildren(el("div", { class: "meta" }, `Preparing the video preview… (about ${Math.max(10, Math.round((c.raw_length || 60) / 6))} s)`));
    try { await api("/api/review/proxy", { folder, clip: c.clip, kind: "video" }); }
    catch (e) { prepared = false; playBox.replaceChildren(el("div", { class: "warn" }, e.message), el("button", { class: "small", onclick: () => prepare() }, "Try again")); return; }
    player = el("video", { controls: "", preload: "metadata", class: "rawvideo", src: url("video") });
    const now = el("span", { class: "meta" }, "at 0.00 s");
    player.addEventListener("timeupdate", () => { now.textContent = `at ${player.currentTime.toFixed(2)} s`; });
    const mark = el("button", { class: "small", title: "Use this time as the beep time", onclick: () => { beepIn.value = player.currentTime.toFixed(2); } }, "Mark beep here");
    playBox.replaceChildren(player, el("div", { class: "fixrow" }, now, mark));
  };
  const find = async (btn) => {
    if (!beepIn.value) { alert("Play the clip and press 'Mark beep here', or type the approximate beep time."); return; }
    btn.disabled = true; result.replaceChildren(el("div", { class: "meta" }, "Listening to the clip…"));
    try {
      const r = await api("/api/review/stage", { folder, clip: c.clip, beep: +beepIn.value });
      result.replaceChildren();
      if (!r.candidates.length) { result.append(el("div", { class: "warn" }, "No stage with shot times to compare. Type the stage and the beep.")); }
      else if (!r.fits_any) {
        result.append(el("div", { class: "warn" }, `None of your stages fits in this clip. The clip is ${mmss(r.clip_length)} long, and your runs take ${r.run_range[0]} to ${r.run_range[1]} s. It is probably not a stage run.`));
        return;
      }
      if (r.ordered) result.append(el("div", { class: "meta" }, `Your clips before and after this one are ${r.between[0] ? "Stage " + r.between[0] : "none"} and ${r.between[1] ? "Stage " + r.between[1] : "none"}. Clips are shot in the order the scores are saved, so stages in that order come first.`));
      r.candidates.forEach((s, i) => {
        const strength = s.audio >= 6 ? "strong" : s.audio >= 4 ? "fair" : "weak";
        result.append(el("div", { class: "proposal" },
          el("div", {}, el("b", {}, `${i === 0 ? "Best: " : ""}Stage ${s.stage}`), ` · sound fit ${s.audio} (${strength}) · beep ${s.beep} s · your run ends at ${s.ends} s`,
            el("div", { class: "meta" }, `${r.ordered ? (s.in_sequence ? "Fits the order of your clips. " : "Does not fit the order of your clips. ") : ""}${r.tone ? "A beep tone was found near your time. " : "No beep tone near your time: the beep time is from the sound fit. "}Score saved ${Math.abs(s.gap_min)} min ${s.gap_min < 0 ? "before" : "after"} the clip run${s.has_video ? ". This stage already has a video." : "."}${s.fits ? "" : " The run would end after the clip ends."}`)),
          el("button", { class: (i === 0 ? "primary " : "") + "small", onclick: () => change(folder, c.clip, { stage: s.stage, beep: s.beep }) }, "Use")));
      });
    } catch (e) { result.replaceChildren(el("div", { class: "warn" }, e.message)); }
    btn.disabled = false;
  };
  const stageIn = el("input", { type: "number", min: 1, max: 99, class: "num", placeholder: "Stage" });
  const noteIn = el("input", { type: "text", class: "fix", placeholder: "Note, for example: camera left on, not a run", value: c.note || "" });
  const day = (/^(\d{4}-\d{2}-\d{2})/.exec(folder) || [])[1];
  const dayText = day ? new Date(day + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) + ", " : "";
  const head = el("div", {}, el("b", {}, dayText + (camTime(c.recorded) || c.clip)), " ", el("span", { class: "meta" }, `${mmss(c.raw_length)} long · ${c.clip.replace(/^PRO_VID_/, "").replace(/\.mp4$/, "")}`),
    confirmed ? el("span", { class: "chip ready" }, "confirmed: not a stage run") : "");
  const body = confirmed
    ? [el("div", { class: "meta" }, c.note ? `Your note: ${c.note}` : "No note."),
       el("div", { class: "fixrow" }, el("button", { class: "small", onclick: () => change(folder, c.clip, { not_stage: null, note: null }) }, "Clear this"))]
    : [el("div", { class: "meta" }, c.status || "not analyzed"),
       el("div", { class: "fixrow" },
         el("button", { class: "primary small", title: "Plays the raw clip in the Mac player. It starts at once.", onclick: async (ev) => {
           try { await api("/api/review/open", { folder, clip: c.clip }); } catch (e) { alert(e.message); } } }, "▶ Open in QuickTime"),
         el("button", { class: "small", title: "Makes a small copy that plays in this page", onclick: (ev) => { ev.target.remove(); prepare(); } }, `Preview in this page (about ${Math.max(10, Math.round((c.raw_length || 60) / 6))} s)`),
         el("span", { class: "meta" }, "Play it, then type the time of the beep below.")),
       playBox,
       el("div", { class: "fixrow" }, "The beep is at about", beepIn, "s", el("button", { class: "small", onclick: (ev) => find(ev.target) }, "Find the stage")),
       result,
       el("div", { class: "fixrow" }, noteIn, el("button", { class: "small", title: "The tool remembers this and does not look at the clip again", onclick: () => change(folder, c.clip, { not_stage: true, note: noteIn.value || null }) }, "Not a stage run")),
       el("details", {}, el("summary", {}, "Or type the stage by hand"),
         el("div", { class: "fixrow" }, stageIn, el("button", { class: "small", onclick: () => {
           if (!stageIn.value || !beepIn.value) { alert("Give the stage number and the beep time."); return; }
           change(folder, c.clip, { stage: +stageIn.value, beep: +beepIn.value });
         } }, "Use")))];
  const row = el("div", { class: "card clip other" }, el("div", { class: "main" }, head, ...body));
  row.prepare = prepare;
  return row;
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
  const apply = el("button", { class: "primary", onclick: async () => {
    try { await api("/api/review/apply", { match: d.match }); } catch (e) { alert(e.message); return; }
    closeReview();
  } }, n ? `Apply ${n} change${n > 1 ? "s" : ""}` : "No changes yet");
  apply.disabled = !n || running;
  const fin = el("button", { title: "Make the vertical videos and the match videos", onclick: async () => {
    if (n && !confirm("You have changes that are not applied. Finalize now anyway? Press Apply first to include them.")) return;
    try { await api(`/api/match/${d.match}/finalize`, {}); } catch (e) { alert(e.message); return; }
    closeReview();
  } }, "Finalize");
  const finYt = el("button", { title: "Finalize, then upload the horizontal match video to YouTube as a private video", onclick: async () => {
    if (n && !confirm("You have changes that are not applied. Finalize now anyway? Press Apply first to include them.")) return;
    try { await api(`/api/match/${d.match}/finalize`, { post: true }); } catch (e) { alert(e.message); return; }
    closeReview();
  } }, "Finalize and post to YouTube");
  if (running || d.state === "done") { fin.disabled = true; finYt.disabled = true; }
  box.append(el("div", { class: "reviewbar" }, el("button", { onclick: closeReview }, "← Back"), el("b", {}, "Review: " + d.title), el("div", { class: "spacer" }), apply, fin, finYt));
  box.append(el("p", { class: "hint" }, "Play a clip, then fix it. Changes wait until you press Apply. Apply renders only the clips that changed. When the clips look right, press Finalize: it makes the vertical videos and the match videos."));
  // All clips that are not used, from every day, in one collapsed section at the top.
  const unused = d.folders.flatMap(f => f.other.map(c => ({ folder: f.name, c })));
  if (unused.length) {
    const rows = unused.map(u => otherRow(u.folder, u.c));
    const confirmedN = unused.filter(u => u.c.not_stage).length;
    const det = el("details", { class: "unused" }, el("summary", {}, `Not used (${unused.length}): no beep, or no matching stage${confirmedN ? ` · ${confirmedN} confirmed not a stage run` : ""}`));
    rows.forEach(r => det.append(r));
    if (REVIEW.openOther._all) det.open = true;
    det.addEventListener("toggle", () => { REVIEW.openOther._all = det.open; });
    box.append(det);
  }
  for (const f of d.folders) {
    if (d.folders.length > 1) box.append(el("h2", {}, f.name));
    f.used.forEach(c => box.append(clipRow(f.name, c)));
    if (!f.used.length) box.append(el("p", { class: "hint" }, "No stage videos in this folder."));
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
    act.push(el("button", { title: "Finalize, then upload the horizontal match video to YouTube as a private video", onclick: post(`/api/match/${m.id}/finalize`, { post: true }) }, "Finalize and post to YouTube"));
    act.push(el("button", { class: "small", title: "Check the clips again and render only what changed", onclick: post(`/api/match/${m.id}/reprocess`) }, "Process again"));
    act.push(el("button", { class: "small", title: "Remove the captured PractiScore data and start this match again", onclick: forget(m.id) }, "Start over"));
  } else if (m.state === "done" || m.state === "error") {
    act.push(el("button", { class: "primary", onclick: () => openReview(m.id) }, "Review clips"));
    if (m.state === "done") act.push(el("button", { class: "small", title: m.youtube ? "Upload the match video again as a new private video" : "Upload the horizontal match video to YouTube as a private video",
      onclick: post(`/api/match/${m.id}/youtube`, m.youtube ? { again: true } : {}) }, m.youtube ? "Post to YouTube again" : "Post to YouTube"));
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
      m.stages && m.stages.unused ? el("div", { class: m.stages.unused_reviewed === m.stages.unused ? "ok" : "warn" },
        m.stages.unused_reviewed === m.stages.unused ? `✓ All ${m.stages.unused} unused clip${m.stages.unused > 1 ? "s" : ""} reviewed`
          : `Unused clips: ${m.stages.unused_reviewed} of ${m.stages.unused} reviewed`) : "",
      m.stages ? el("div", { class: m.stages.found < m.stages.total ? "warn" : "ok" },
        `Stage videos: ${m.stages.found} of ${m.stages.total} stages`, m.stages.missing.length ? ` · none for ${ranges(m.stages.missing)}` : "", m.stages.chrono && m.stages.chrono.length ? ` · chrono ${ranges(m.stages.chrono)} needs no video` : "") : "",
      m.suggest ? el("div", { class: "meta" }, "PractiScore: " + shortName(m.suggest.name) + " · " + prettyDate(m.suggest.date)) : "",
      m.message ? el("div", { class: "meta" }, m.message) : "",
      m.youtube ? el("div", { class: m.youtube.warning ? "warn" : "ok" }, `On YouTube (${m.youtube.privacy}): `, el("a", { href: m.youtube.studio, target: "_blank" }, "open in Studio"), ` · ${m.youtube.title}`, m.youtube.warning ? ` · ${m.youtube.warning}` : "") : "",
      m.youtube && m.place && !m.youtube.place_done ? el("div", { class: "warn" }, "Set the place in Studio: ", el("b", {}, m.place), " ",
        el("a", { href: m.youtube.studio, target: "_blank" }, "open the video"), " (Advanced settings, Video location). ",
        el("button", { class: "small", title: "Hide this reminder", onclick: post(`/api/match/${m.id}/placedone`) }, "Place is set")) : "",
      m.youtube_error ? el("div", { class: "warn" }, "YouTube failed: " + m.youtube_error) : "",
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
  document.getElementById("stop").hidden = !p.running;
  document.getElementById("progressTitle").textContent = p.running
    ? `Processing match ${p.match_no} of ${p.matches_total}: ${p.current || "starting"}`
    : "Idle";
  const phases = {
    check: `Step 1 of ${p.steps}: checking clips for a start beep. ${p.step_done} of ${p.step_total} checked.`,
    render: `Step 2 of ${p.steps}: making ${p.mode === "first" ? "the horizontal" : "the vertical"} stage videos. ${p.step_done} of ${p.step_total} finished.`,
    build: "Step 3 of " + p.steps + ": building the match videos (horizontal and vertical).",
    upload: `Step ${p.steps} of ${p.steps}: uploading to YouTube (private). ${p.step_done} of ${p.step_total} MB.`,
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

document.getElementById("stop").onclick = async () => {
  if (!confirm("Stop the run? The videos that are being rendered are lost. The finished ones stay.")) return;
  try { await api("/api/stop", {}); } catch (e) { alert(e.message); }
  refresh();
};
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
