const api = typeof browser !== 'undefined' ? browser : chrome;

function fetchWithTimeout(url, options, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(url, Object.assign({}, options, { signal: controller.signal }))
    .finally(() => clearTimeout(timer));
}

api.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return false;

  if (msg.type === 'OVERLAY') {
    fetchWithTimeout('http://127.0.0.1:5679/overlay', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        visible: !!msg.visible,
        boardRect: msg.boardRect || null
      })
    }, 1200)
      .then((res) => res.json())
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (msg.type !== 'ANALYZE') return false;

  fetchWithTimeout('http://127.0.0.1:5679/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      fen: msg.fen,
      depth: msg.depth || 12,
      multipv: msg.multipv || 2,
      movetime: msg.movetime || 0.45,
      elo: msg.elo != null ? msg.elo : 1700,
      streamproof: !!msg.streamproof,
      visible: msg.visible !== false,
      boardRect: msg.boardRect || null,
      playingAs: msg.playingAs || 'w'
    })
  }, 2600)
    .then((res) => {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.json();
    })
    .then((data) => sendResponse({ ok: true, data }))
    .catch((err) => sendResponse({ ok: false, error: String(err) }));

  return true;
});
