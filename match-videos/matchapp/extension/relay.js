// Runs when the app is open in a normal tab (not in the side panel). Passes the page's button clicks to the extension.
window.addEventListener("message", (ev) => {
  if (ev.source !== window || !ev.data) return;
  if (ev.data.type === "matchapp-capture") chrome.runtime.sendMessage({ type: "capture", all: !!ev.data.all, matchId: ev.data.matchId, fromTab: !!ev.data.fromTab });
  if (ev.data.type === "matchapp-scan") chrome.runtime.sendMessage({ type: "scan" });
});
