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
const LABEL = { needs_data: "Needs match data", ready: "Ready", skipped: "Skipped", done: "Done", processing: "Processing", error: "Error" };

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

const shortName = (n) => n.replace(/\s+Presented by.*$/i, "").replace(/\s*\|.*$/, "");
const prettyDate = (iso) => { const d = new Date(iso + "T12:00:00"); return isNaN(d) ? iso : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }); };
const ordinal = (n) => { const v = n % 100, s = ["th", "st", "nd", "rd"]; return n + (s[(v - 20) % 10] || s[v] || s[0]); };

function banner() {
  const ms = STATE.matches, needs = ms.filter(m => m.state === "needs_data").length, ready = ms.filter(m => m.state === "ready").length;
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
    cls = "busy"; kids = [el("b", {}, "Capturing…"), line(c.text)];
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
    } else if (ready) { cls = "ok"; kids.push(el("b", {}, "Ready to process"), line("Press Process at the bottom.")); }
    else kids.push(el("b", {}, "Nothing to do"), line("Plug in the camera, or press Add folder.", "meta"));
  }
  b.className = cls;
  b.append(...kids);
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
  } else if (m.state === "done" || m.state === "error") {
    act.push(el("button", { class: "small", onclick: post(`/api/match/${m.id}/reprocess`) }, "Process again"));
    act.push(el("button", { class: "small", title: "Remove the captured PractiScore data and start this match again", onclick: forget(m.id) }, "Start over"));
  }
  const folders = el("ul", { class: "folders" }, m.folders.map(f => el("li", {},
    f.name, el("span", { class: "meta" }, `${f.clips} clips${f.has_data ? " · data saved" : ""}${f.adhoc ? " · added by hand" : ""}`),
    (m.folders.length > 1 && m.state !== "processing") ? el("button", { class: "small", onclick: post(`/api/match/${m.id}/split`, { folder: f.name }) }, "Split off") : "")));
  return el("div", { class: "card" + (STATE.active === m.id && m.state === "needs_data" ? " active" : "") },
    el("div", { class: "main" },
      el("div", {}, el("span", { class: "title" }, m.title), " ", el("span", { class: `chip ${m.state}` }, LABEL[m.state] || m.state)),
      m.url ? el("div", { class: "meta" }, m.url) : "",
      m.suggest ? el("div", { class: "meta" }, "PractiScore: " + shortName(m.suggest.name) + " · " + prettyDate(m.suggest.date)) : "",
      m.message ? el("div", { class: "meta" }, m.message) : "",
      folders),
    el("div", { class: "actions" }, act));
}

function render() {
  const todo = document.getElementById("todo"), handled = document.getElementById("handled");
  todo.replaceChildren(); handled.replaceChildren();
  const ms = STATE.matches;
  const open = ms.filter(m => ["needs_data", "ready", "skipped", "processing"].includes(m.state));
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
    check: `Step 1 of 3: checking clips for a start beep. ${p.step_done} of ${p.step_total} checked.`,
    render: `Step 2 of 3: making stage videos. ${p.step_done} of ${p.step_total} finished.`,
    build: "Step 3 of 3: building the match video.",
  };
  document.getElementById("progressStep").textContent = p.running ? (phases[p.phase] || "Starting…") : "";
  const log = document.getElementById("log"), atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 8;
  log.textContent = p.lines.slice(-60).join("\n");
  if (atEnd) log.scrollTop = log.scrollHeight;
}

async function refresh() {
  try { STATE = await api("/api/state"); render(); } catch (e) { document.getElementById("progressTitle").textContent = "Cannot reach the app: " + e.message; }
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
