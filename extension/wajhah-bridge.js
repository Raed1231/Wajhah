// Runs only on the Wajhah site. Lets the page hand the complaint to the extension with one click.
// It forwards nothing except a validated "handoff" request, and answers only the page itself.
(() => {
  const PAGE = 'wajhah-page';
  const EXTENSION = 'wajhah-extension';
  const say = (data) => window.postMessage({ source: EXTENSION, ...data }, window.location.origin);

  async function announce() {
    try {
      const config = await chrome.runtime.sendMessage({ type: 'wajhah:config' });
      if (config && config.ok) say({ type: 'ready', hosts: config.hosts });
    } catch { /* extension was reloaded: stay silent so the page keeps the normal link */ }
  }

  window.addEventListener('message', async (event) => {
    if (event.source !== window || event.origin !== window.location.origin) return;
    const data = event.data;
    if (!data || typeof data !== 'object' || data.source !== PAGE) return;
    if (data.type === 'ping') { announce(); return; }
    if (data.type !== 'handoff' || typeof data.id !== 'string' || data.id.length > 64) return;
    let reply;
    try {
      reply = await chrome.runtime.sendMessage({ type: 'wajhah:handoff', payload: data.payload });
    } catch { reply = { ok: false }; }
    say({ type: 'handoff-ack', id: data.id, ok: Boolean(reply && reply.ok), panel: Boolean(reply && reply.panel) });
  });

  announce();
})();
