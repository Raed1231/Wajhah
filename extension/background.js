// Open the side panel when the toolbar icon is clicked.
chrome.runtime.onInstalled.addListener(() => {
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  reattach();
});

// After an install, update or reload, the scripts in tabs already open are cut off from the extension: the Wajhah site
// got no answer and hid «افتح مع مساعد الإضافة» (30 Nov), and a portal tab could not be read until refreshed. Put the
// manifest's own scripts back into those tabs (only its listed hosts; nothing else).
async function reattach() {
  for (const entry of chrome.runtime.getManifest().content_scripts || []) {
    let tabs = [];
    try { tabs = await chrome.tabs.query({ url: entry.matches }); } catch { continue; }
    for (const tab of tabs) {
      if (!tab.id || tab.discarded) continue;
      chrome.scripting.executeScript({ target: { tabId: tab.id }, files: entry.js }).catch(() => {});
    }
  }
}
self.reattach = reattach; // for the end-to-end test
chrome.runtime.onStartup.addListener(() => {
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
});

// --- Hand-off from the Wajhah site -----------------------------------------------------------
// The manifest is the single source of truth: Wajhah origins are where wajhah-bridge.js runs,
// portal origins are where content.js runs. Nothing else is accepted.
function originsOf(script) {
  const entry = (chrome.runtime.getManifest().content_scripts || []).find((item) => item.js.includes(script));
  return new Set(((entry && entry.matches) || []).map((pattern) => pattern.replace(/\/\*$/, '')));
}

function fromWajhah(sender) {
  try {
    return sender.id === chrome.runtime.id && sender.frameId === 0 && Boolean(sender.tab)
      && originsOf('wajhah-bridge.js').has(new URL(sender.url).origin);
  } catch { return false; }
}

function cleanText(value, max) {
  return typeof value === 'string' ? value.slice(0, max) : '';
}

async function handoff(message, sender) {
  const payload = message.payload || {};
  let target;
  try { target = new URL(payload.officialUrl); } catch { return { ok: false, reason: 'bad_url' }; }
  if (target.username || target.password || !originsOf('content.js').has(target.origin)) return { ok: false, reason: 'host_not_supported' };

  // sidePanel.open must run while the click that started this is still "recent", so it goes first.
  const opened = chrome.sidePanel.open({ windowId: sender.tab.windowId }).then(() => true, () => false);

  await chrome.storage.session.set({
    handoff: {
      complaint: cleanText(payload.complaint, 6000),
      serviceName: cleanText(payload.serviceName, 200),
      serviceId: /^[A-Za-z0-9_.-]{1,100}$/.test(payload.serviceId || '') ? payload.serviceId : '',
      formType: payload.formType && typeof payload.formType === 'object' && cleanText(payload.formType.group, 200) && cleanText(payload.formType.name, 300)
        ? { group: cleanText(payload.formType.group, 200), name: cleanText(payload.formType.name, 300) } : null,
      authority: cleanText(payload.authority, 200),
      host: target.hostname,
      url: target.href,
      at: Date.now(),
    },
  });
  await chrome.tabs.create({ url: target.href, active: true, windowId: sender.tab.windowId });
  return { ok: true, panel: await opened };
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (!message || typeof message.type !== 'string') return false;
  if (message.type === 'wajhah:config') {
    if (!fromWajhah(sender)) return false;
    respond({ ok: true, hosts: [...originsOf('content.js')].map((origin) => new URL(origin).hostname) });
    return false;
  }
  if (message.type === 'wajhah:handoff') {
    if (!fromWajhah(sender)) { respond({ ok: false, reason: 'untrusted_sender' }); return false; }
    handoff(message, sender).then(respond, () => respond({ ok: false, reason: 'error' }));
    return true;
  }
  return false;
});
