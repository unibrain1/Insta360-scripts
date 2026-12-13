"use strict";
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

const DEFAULT_ORIGIN = "http://127.0.0.1:8765";
chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });

// Read the app address and token from the app page. No manual pairing.
async function pair() {
  const { app } = await chrome.storage.local.get("app");
  const origin = (app && app.origin) || DEFAULT_ORIGIN;
  let html;
  try { html = await (await fetch(origin + "/")).text(); } catch (e) { throw new Error("The app is not running. Run scripts/launch.sh."); }
  const m = html.match(/name="matchapp-token" content="([^"]+)"/);
  if (!m) throw new Error("The app page has no token.");
  const fresh = { origin, token: m[1] };
  await chrome.storage.local.set({ app: fresh });
  return fresh;
}
async function appApi(path, body, retry = true) {
  const { app } = await chrome.storage.local.get("app");
  const a = app || await pair();
  const opt = { headers: { "X-Token": a.token } };
  if (body !== undefined) { opt.method = "POST"; opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  let r;
  try { r = await fetch(a.origin + path, opt); } catch (e) { throw new Error("The app is not running. Run scripts/launch.sh."); }
  if (r.status === 403 && retry) { await pair(); return appApi(path, body, false); }   // the app restarted: new token
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
async function setStatus(text, kind = "info") {
  try { await appApi("/api/status", { text, kind }); } catch (e) { /* the app shows nothing if it is down */ }
}

// ------------------------------------------------------------ capture
// Runs inside the PractiScore page. Must not use outside variables.
async function pageFetchData(id) {
  const tok = document.querySelector('meta[name="csrf-token"]');
  const r = await fetch("/results/report_data/" + id, { method: "POST", headers: { "X-CSRF-TOKEN": tok ? tok.content : "" } });
  if (!r.ok) return { error: "PractiScore answered " + r.status + ". Open the match results page and sign in first." };
  const j = await r.json();
  return { match_def: j.matchDefinition, match_scores: j.matchScores };
}

// Runs in the page (MAIN world). The results page has already worked out every ranking in the
// global arrays "results" and "levels", so no drop-down cycling is needed.
async function pageReadResults(shooterUuid) {
  for (let i = 0; i < 40 && !(window.results && window.levels && window.matchDef); i++) await new Promise(r => setTimeout(r, 500));
  if (!(window.results && window.levels)) return { error: "no_data" };
  const out = { stages: {} };
  for (const [idx, lvl] of Object.entries(window.levels)) {
    const arr = window.results[idx];
    if (!arr) continue;
    const mine = arr.find(e => e.shooterId === shooterUuid);
    if (!mine) continue;
    const nDiv = arr.filter(e => e.division === mine.division).length;
    const entry = {
      overall: [Number(mine.rankCombined), Number(mine.percentCombined), arr.length],
      division: [Number(mine.rank), Number(mine.percent), nDiv],
    };
    const m = /^Stage\s+(\d+)/i.exec((lvl.name || "").trim());
    if (/^Match/i.test(lvl.name || "")) out.match = entry; else if (m) out.stages[String(+m[1])] = entry;
  }
  return out;
}

async function pageScrape(shooterName, divisionName) {
  const pick = n => document.querySelector('select[name="' + n + '"]') || document.getElementById(n);
  const stageSel = pick("resultLevel"), divSel = pick("divisionLevel");
  if (!stageSel || !divSel) return { error: "no_selects" };
  const setSel = (sel, val) => { sel.value = val; sel.dispatchEvent(new Event("change", { bubbles: true })); if (window.jQuery) window.jQuery(sel).trigger("change"); };
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const mine = new RegExp("^(\\d+)-" + esc(shooterName) + "\\s*(?:\\d+\\s)?([\\d.]+)%");
  const snap = () => {
    for (const t of document.querySelectorAll("table")) {
      const rows = [...t.querySelectorAll("tr")].map(r => r.innerText.replace(/\s+/g, " ").trim()).filter(x => /^\d+-\S/.test(x));
      if (rows.length) {
        const me = rows.map(x => x.match(mine)).find(Boolean);
        if (!me) return null;
        return [+me[1], +me[2], rows.length];
      }
    }
    return null;
  };
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const norm = s => s.replace(/[^a-z0-9]/gi, "").toLowerCase();
  const divOpt = [...divSel.options].find(o => norm(o.text) === norm(divisionName));
  const allOpt = [...divSel.options].find(o => /^combined$/i.test(o.text.trim())) || [...divSel.options].find(o => /overall|all/i.test(o.text));
  if (!divOpt || !allOpt) return { error: "Division '" + divisionName + "' is not in the results drop-down: " + [...divSel.options].map(o => o.text.trim()).join(", ") };
  const levels = [...stageSel.options].filter(o => /^(Match|Stage\s+\d+)/i.test(o.text.trim()));
  const out = { stages: {} };
  for (const o of levels) {
    const t = o.text.trim();
    const key = /^Match/i.test(t) ? "match" : String(+t.match(/Stage\s+(\d+)/i)[1]);
    const entry = {};
    for (const [k, opt] of [["overall", allOpt], ["division", divOpt]]) {
      setSel(stageSel, o.value); setSel(divSel, opt.value);
      await wait(2200);
      entry[k] = snap();
    }
    if (key === "match") out.match = entry; else out.stages[key] = entry;
  }
  return out;
}

async function capture() {
  const cfg = await appApi("/api/config");
  const st = await appApi("/api/state");
  if (!st.active) throw new Error("In the app, press 'Select for capture' on a match first.");
  const match = st.matches.find(m => m.id === st.active);
  if (!match) throw new Error("The selected match is gone. Select it again.");

  const tabs = await chrome.tabs.query({});
  const ps = tabs.filter(t => t.url && /^https:\/\/([^/]*\.)?practiscore\.com\//.test(t.url));
  const tab = ps.find(t => t.active) || ps[0];
  if (!tab) throw new Error("No PractiScore tab is open. Open practiscore.com in a tab, and go to the match.");
  const idMatch = tab.url.match(UUID);
  if (!idMatch) throw new Error("The PractiScore tab is not on a match page. Browse to the match first.");
  const id = idMatch[0];
  const here = (u) => new URL(u).pathname;

  await setStatus(`Step 1 of 2: reading the match data for "${match.title}"…`);
  const [{ result: data }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: pageFetchData, args: [id] });
  if (data.error) throw new Error(data.error);

  const sh = (data.match_def.match_shooters || []).find(s =>
    (cfg.shooter.member_number && s.sh_id === cfg.shooter.member_number) ||
    (`${s.sh_fn} ${s.sh_ln}`.trim().toLowerCase() === (cfg.shooter.name || "").toLowerCase()));
  if (!sh) throw new Error("You are not in this match (member " + cfg.shooter.member_number + ").");
  const shooterName = `${sh.sh_fn} ${sh.sh_ln}`.trim();
  const division = sh.sh_dvp;

  // The results drop-downs live on /results/all/<id>. Go there if the tab is on another page.
  if (!/^\/results\/(all|new)\//.test(here(tab.url))) {
    await setStatus("Opening the results page…");
    await chrome.tabs.update(tab.id, { url: "https://practiscore.com/results/all/" + id });
    await new Promise(res => {
      const fn = (tid, info) => { if (tid === tab.id && info.status === "complete") { chrome.tabs.onUpdated.removeListener(fn); res(); } };
      chrome.tabs.onUpdated.addListener(fn);
      setTimeout(res, 20000);
    });
    await new Promise(r => setTimeout(r, 1500));
  }
  await setStatus(`Step 2 of 2: reading your placements (${shooterName}, ${division})…`);
  let [{ result: res }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: "MAIN", func: pageReadResults, args: [sh.sh_uuid] });
  if (res.error === "no_data" || !res.match) {
    // Fallback: read the drop-downs one by one (slow).
    await setStatus("Reading your placements from the drop-downs. This takes about a minute. Do not leave this tab.");
    [{ result: res }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: pageScrape, args: [shooterName, division] });
  }
  if (res.error === "no_selects") throw new Error("The results page has no stage drop-down. Open 'Results' for the match and try again. If a bot check shows, finish it first.");
  if (res.error) throw new Error(res.error);

  const results = {
    shooter: shooterName, division_name: division,
    source: "https://practiscore.com/results/all/" + id,
    note: "Each entry is [place, percent, number of shooters]. Read from the PractiScore results page.",
    match: res.match || {}, stages: res.stages,
  };
  const title = (tab.title || "").replace(/\s*\|\s*PractiScore.*$/i, "").trim() || data.match_def.match_name;
  await appApi("/api/match/data", {
    match: match.id, match_id: id, url: "https://practiscore.com/results/all/" + id, title: data.match_def.match_name || title,
    match_def: data.match_def, match_scores: data.match_scores, results,
  });
  await setStatus(`Saved: ${data.match_def.match_name}. ${Object.keys(res.stages).length} stages read.`, "ok");
}

let busy = false;
async function guarded(fn) {
  if (busy) return { ok: false, error: "Already working." };
  busy = true;
  try { await fn(); return { ok: true }; }
  catch (e) { await setStatus(e.message, "error"); return { ok: false, error: e.message }; }
  finally { busy = false; }
}

chrome.runtime.onMessage.addListener((msg, sender, send) => {
  if (msg.type === "capture") {
    guarded(capture).then(send);
  } else return false;
  return true;
});
