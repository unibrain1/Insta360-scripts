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

// Select the match, then ask the extension to read the PractiScore tab.
const capture = (id) => async () => {
  try { await api("/api/active", { match: id }); } catch (e) { alert(e.message); return; }
  const msg = { type: "matchapp-capture" };
  if (window.parent !== window) window.parent.postMessage(msg, EXT_ORIGIN);
  refresh();
};

const forget = (id) => async () => {
  if (!confirm("Remove the captured PractiScore data for this match? Your clips and finished videos stay.")) return;
  try { await api(`/api/match/${id}/forget`, {}); } catch (e) { alert(e.message); }
  refresh();
};

function banner() {
  const ms = STATE.matches, needs = ms.filter(m => m.state === "needs_data").length, ready = ms.filter(m => m.state === "ready").length;
  const c = STATE.capture, fresh = c.text && (Date.now() / 1000 - c.at) < 600;
  const b = document.getElementById("banner");
  b.replaceChildren();
  let title, text, cls = "";
  if (STATE.progress.running) { title = "Processing"; text = "Cutting and rendering videos. Watch the log at the bottom. A notification shows when each match is done."; }
  else if (fresh && c.kind === "error") { title = "Capture failed"; text = c.text; cls = "error"; }
  else if (c.pending) {
    title = "Check this match before it is saved"; text = c.text; cls = "error";
    b.className = cls;
    b.append(el("b", {}, title), el("div", {}, text), el("div", { class: "row" },
      el("button", { class: "primary", onclick: async () => { try { await api(`/api/match/${c.pending}/confirm`, {}); } catch (e) { alert(e.message); } refresh(); } }, "Save anyway"),
      el("button", { onclick: async () => { try { await api(`/api/match/${c.pending}/cancel`, {}); } catch (e) { alert(e.message); } refresh(); } }, "Cancel")));
    return;
  }
  else if (fresh && c.kind === "info") { title = "Capturing…"; text = c.text; cls = "busy"; }
  else if (needs) { title = `Step 1: get the match data (${needs} left)`; text = (fresh && c.kind === "ok" ? c.text + " " : "") + "In the PractiScore tab, open the match page for one match below. Then press Capture on that match. Or press Skip if it was not a match." + (ready ? ` You can press Process now. It handles the ${ready} ready match(es) and leaves the others.` : ""); }
  else if (ready) { title = "Step 2: process"; text = (fresh && c.kind === "ok" ? c.text + " " : "") + "Every match has data or is skipped. Press Process at the bottom."; cls = "ok"; }
  else { title = "Nothing to do"; text = "Plug in the camera, or press Add folder."; }
  b.className = cls;
  b.append(el("b", {}, title), el("div", {}, text));
}

function card(m) {
  const act = [];
  const post = (p, b) => async () => { try { await api(p, b || {}); } catch (e) { alert(e.message); } refresh(); };
  if (m.state === "needs_data") {
    act.push(el("button", { class: "primary", onclick: capture(m.id) }, "Capture from PractiScore"));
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
