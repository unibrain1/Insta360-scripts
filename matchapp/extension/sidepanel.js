const ORIGIN = "http://127.0.0.1:8765";
const frame = document.getElementById("app"), msg = document.getElementById("msg");
async function load() {
  try { await fetch(ORIGIN + "/"); } catch (e) { msg.hidden = false; frame.hidden = true; setTimeout(load, 2000); return; }
  msg.hidden = true; frame.hidden = false;
  if (!frame.src) frame.src = ORIGIN + "/";
}
load();
// The app page asks for a capture. Pass it to the background script.
window.addEventListener("message", (ev) => {
  if (ev.origin !== ORIGIN || !ev.data) return;
  if (ev.data.type === "matchapp-capture") chrome.runtime.sendMessage({ type: "capture" });
});
