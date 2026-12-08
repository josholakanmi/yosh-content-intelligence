// Keeps one WebSocket to the local bridge while a tab is shared, and reads that tab
// (and only that tab) when the bridge asks. Nothing is sent anywhere else.
const VERSION = chrome.runtime.getManifest().version;
const KEEPALIVE_MS = 20000;

let ws = null;
let keepalive = null;
let status = "idle"; // idle | connecting | connected | bad_code | no_server

async function getState() {
  const { token = "", port = 8766, selection = null } =
    await chrome.storage.local.get(["token", "port", "selection"]);
  return { token, port, selection };
}

function send(msg) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
}

function disconnect() {
  clearInterval(keepalive);
  keepalive = null;
  if (ws) {
    ws.onclose = null;
    ws.close();
  }
  ws = null;
  status = "idle";
}

async function connect() {
  const { token, port, selection } = await getState();
  if (!token || !selection) {
    disconnect();
    return;
  }
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  status = "connecting";
  const sock = new WebSocket(`ws://127.0.0.1:${port}/ws`);
  ws = sock;
  sock.onopen = () => {
    sock.send(JSON.stringify({ type: "hello", token, version: VERSION, selection }));
    keepalive = setInterval(() => send({ type: "ping" }), KEEPALIVE_MS);
  };
  sock.onmessage = (event) => {
    let msg;
    try { msg = JSON.parse(event.data); } catch (e) { return; }
    if (msg.type === "welcome") status = "connected";
    else if (msg.type === "error" && msg.code === "bad_pairing_code") status = "bad_code";
    else if (msg.type === "inspect") inspect(msg.id);
  };
  sock.onclose = () => {
    clearInterval(keepalive);
    keepalive = null;
    if (ws === sock) ws = null;
    if (status !== "bad_code") status = "no_server";
  };
}

async function inspect(id) {
  const { selection } = await getState();
  const fail = (code, message) => send({ type: "result", id, ok: false, code, message });
  if (!selection) return fail("no_tab_selected", "No tab is selected.");
  let tab;
  try {
    tab = await chrome.tabs.get(selection.tabId);
  } catch (e) {
    await clearSelection();
    return fail("tab_closed", "The selected tab was closed. Select a tab again.");
  }
  try {
    const [res] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["extract.js"],
    });
    if (!res || !res.result) return fail("tab_not_readable", "The tab returned no data.");
    send({ type: "result", id, ok: true, capture: res.result });
  } catch (e) {
    fail("tab_not_readable",
         "Chrome did not allow reading this tab. Only YouTube, Instagram, TikTok and " +
         "Facebook pages can be read, and not Chrome's own pages.");
  }
}

async function selectTab(tab) {
  const selection = { tabId: tab.id, url: tab.url || "", title: tab.title || "",
                      selected_at: new Date().toISOString() };
  await chrome.storage.local.set({ selection });
  if (ws && ws.readyState === WebSocket.OPEN) send({ type: "selection", tab: selection });
  else await connect();
  return selection;
}

async function clearSelection() {
  await chrome.storage.local.remove("selection");
  send({ type: "selection", tab: null });
  disconnect();
}

// Keep the shared tab's address current when the user navigates inside it.
chrome.tabs.onUpdated.addListener(async (tabId, change, tab) => {
  const { selection } = await getState();
  if (!selection || selection.tabId !== tabId || !(change.url || change.title)) return;
  const updated = { ...selection, url: tab.url || selection.url, title: tab.title || selection.title };
  await chrome.storage.local.set({ selection: updated });
  send({ type: "selection", tab: updated });
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  const { selection } = await getState();
  if (selection && selection.tabId === tabId) await clearSelection();
});

// Reconnect after the browser restarts or the server comes back.
chrome.alarms.create("reconnect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "reconnect") connect(); });
chrome.runtime.onStartup.addListener(connect);

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    if (msg.type === "state") {
      const { token, port, selection } = await getState();
      reply({ paired: !!token, port, selection, status });
    } else if (msg.type === "select") {
      reply({ selection: await selectTab(msg.tab) });
    } else if (msg.type === "clear") {
      await clearSelection();
      reply({});
    } else if (msg.type === "pair") {
      await chrome.storage.local.set({ token: msg.token.trim(), port: Number(msg.port) || 8766 });
      disconnect();
      await connect();
      reply({});
    }
  })();
  return true;
});

connect();
