const api = typeof browser !== 'undefined' ? browser : chrome;

const DEFAULTS = {
  enabled: true,
  streamproof: true,
  onlyMyTurn: false,
  elo: 1700,
  depth: 12,
  multipv: 2
};

const els = {
  enabled: document.getElementById('enabled'),
  streamproof: document.getElementById('streamproof'),
  onlyMyTurn: document.getElementById('onlyMyTurn'),
  elo: document.getElementById('elo'),
  eloVal: document.getElementById('eloVal'),
  depth: document.getElementById('depth'),
  depthVal: document.getElementById('depthVal'),
  multipv: document.getElementById('multipv')
};

function load() {
  api.storage.local.get(DEFAULTS, (cfg) => {
    const c = Object.assign({}, DEFAULTS, cfg || {});
    els.enabled.checked = !!c.enabled;
    els.streamproof.checked = !!c.streamproof;
    els.onlyMyTurn.checked = !!c.onlyMyTurn;
    els.elo.value = c.elo;
    els.eloVal.textContent = c.elo >= 3190 ? 'Max' : c.elo;
    els.depth.value = c.depth;
    els.depthVal.textContent = c.depth;
    els.multipv.value = String(c.multipv);
  });
}

function save() {
  const next = {
    enabled: els.enabled.checked,
    streamproof: els.streamproof.checked,
    onlyMyTurn: els.onlyMyTurn.checked,
    elo: parseInt(els.elo.value, 10),
    depth: parseInt(els.depth.value, 10),
    multipv: parseInt(els.multipv.value, 10)
  };
  els.eloVal.textContent = next.elo >= 3190 ? 'Max' : next.elo;
  els.depthVal.textContent = next.depth;
  api.storage.local.set(next);
}

els.enabled.addEventListener('change', save);
els.streamproof.addEventListener('change', save);
els.onlyMyTurn.addEventListener('change', save);
els.elo.addEventListener('input', save);
els.depth.addEventListener('input', save);
els.multipv.addEventListener('change', save);

load();
