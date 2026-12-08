const $ = (id) => document.getElementById(id);
const LABELS = {
  idle: "Not sharing a tab",
  connecting: "Connecting…",
  connected: "Connected",
  no_server: "Server not running (start Claude or Codex)",
  bad_code: "Wrong pairing code",
};

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function refresh() {
  const state = await chrome.runtime.sendMessage({ type: "state" });
  $("status").textContent = state.paired ? (LABELS[state.status] || state.status) : "Not paired yet";
  $("port").value = state.port;
  $("pairing").open = !state.paired || state.status === "bad_code";
  const shared = $("shared");
  shared.textContent = "";
  if (state.selection) {
    const div = document.createElement("div");
    div.className = "tab";
    div.textContent = `Sharing: ${state.selection.title || state.selection.url}`;
    shared.appendChild(div);
  }
  $("use").disabled = !state.paired;
  $("stop").disabled = !state.selection;
}

$("use").onclick = async () => {
  const tab = await activeTab();
  if (!tab || !/^https:\/\//.test(tab.url || "")) {
    $("status").textContent = "This tab can't be shared";
    return;
  }
  await chrome.runtime.sendMessage({ type: "select", tab: { id: tab.id, url: tab.url, title: tab.title } });
  setTimeout(refresh, 400);
};
$("stop").onclick = async () => { await chrome.runtime.sendMessage({ type: "clear" }); refresh(); };
$("save").onclick = async () => {
  const token = $("token").value.trim();
  if (!token) return;
  await chrome.runtime.sendMessage({ type: "pair", token, port: $("port").value });
  $("token").value = "";
  setTimeout(refresh, 600);
};
refresh();
setInterval(refresh, 1500);
