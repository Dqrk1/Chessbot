(() => {
  if (window.__adshieldLoaded) return;
  window.__adshieldLoaded = true;

  const api = typeof browser !== 'undefined' ? browser : chrome;
  const host = window.location.hostname;

  const DEFAULTS = {
    enabled: true,
    streamproof: true,
    onlyMyTurn: false,
    depth: 12,
    multipv: 2,
    elo: 1700
  };

  let config = Object.assign({}, DEFAULTS);
  let lastStateKey = '';
  let lastRectKey = '';
  let lastOverlayPing = 0;
  let lastResult = null;
  let lastBoardInfo = null;
  let inFlight = false;
  let inFlightSince = 0;
  let pendingRecheck = false;
  let serverOnline = null;

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const COLORS = [
    { stroke: 'rgba(34, 197, 94, 0.88)', fill: 'rgba(34, 197, 94, 0.88)', badge: '#22c55e' },
    { stroke: 'rgba(56, 189, 248, 0.72)', fill: 'rgba(56, 189, 248, 0.72)', badge: '#38bdf8' },
    { stroke: 'rgba(245, 158, 11, 0.65)', fill: 'rgba(245, 158, 11, 0.65)', badge: '#f59e0b' }
  ];

  // --- UI Setup ---
  const svgOverlay = document.createElementNS(SVG_NS, 'svg');
  svgOverlay.id = 'adshield-layer-svg';
  svgOverlay.setAttribute('viewBox', '0 0 800 800');
  svgOverlay.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483640;display:none;';
  document.documentElement.appendChild(svgOverlay);

  const hud = document.createElement('div');
  hud.id = 'adshield-panel';
  hud.style.cssText = [
    'position:fixed',
    'top:12px',
    'right:12px',
    'z-index:2147483647',
    'background:rgba(17,24,39,0.92)',
    'color:#f3f4f6',
    'border:1px solid #374151',
    'border-radius:8px',
    'padding:8px 12px',
    'font-family:system-ui,-apple-system,sans-serif',
    'font-size:13px',
    'min-width:190px',
    'box-shadow:0 6px 20px rgba(0,0,0,0.45)',
    'backdrop-filter:blur(6px)'
  ].join(';');
  hud.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:4px;">
      <span style="display:flex;align-items:center;gap:6px;font-weight:700;">
        <span id="cb-dot" style="width:8px;height:8px;border-radius:50%;background:#9ca3af;display:inline-block;"></span>
        AdShield
      </span>
      <button id="cb-toggle" style="background:#374151;color:#fff;border:none;border-radius:4px;padding:2px 8px;font-size:11px;cursor:pointer;font-weight:600;">On</button>
    </div>
    <div id="cb-lines" style="font-size:12px;line-height:1.5;color:#d1d5db;">Waiting for board...</div>
  `;
  document.documentElement.appendChild(hud);

  const dotEl = hud.querySelector('#cb-dot');
  const toggleBtn = hud.querySelector('#cb-toggle');
  const linesEl = hud.querySelector('#cb-lines');

  function updateHudStatus() {
    if (config.streamproof) {
      hud.style.display = 'none';
      svgOverlay.style.display = 'none';
      return;
    }
    hud.style.display = 'block';
    toggleBtn.textContent = config.enabled ? 'On' : 'Off';
    toggleBtn.style.background = config.enabled ? '#16a34a' : '#4b5563';
    if (!config.enabled) {
      dotEl.style.background = '#9ca3af';
      linesEl.textContent = 'Paused (Alt+B)';
      svgOverlay.style.display = 'none';
      return;
    }
    if (serverOnline === false) {
      dotEl.style.background = '#ef4444';
      linesEl.innerHTML = '<span style="color:#fca5a5;">Server offline (port 5679).<br>Start ChessBotPy.bat!</span>';
      return;
    }
    dotEl.style.background = serverOnline === true ? '#22c55e' : '#f59e0b';
  }

  toggleBtn.addEventListener('click', () => {
    config.enabled = !config.enabled;
    api.storage.local.set({ enabled: config.enabled });
    updateHudStatus();
    if (config.enabled) {
      lastStateKey = '';
      tick();
    }
  });

  window.addEventListener('keydown', (e) => {
    if (e.altKey && e.code === 'KeyB') {
      toggleBtn.click();
    }
  });

  api.storage.local.get(DEFAULTS, (cfg) => {
    config = Object.assign({}, DEFAULTS, cfg || {});
    updateHudStatus();
  });

  api.storage.onChanged.addListener((changes) => {
    for (const k of Object.keys(changes)) {
      config[k] = changes[k].newValue;
    }
    lastStateKey = '';
    updateHudStatus();
    tick();
  });

  // --- Board Readers ---
  function gridToFen(grid, turn, boardEl, playingAs) {
    let whiteKings = 0;
    let blackKings = 0;
    const rows = [];
    for (let r = 7; r >= 0; r--) {
      let empty = 0;
      let rowStr = '';
      for (let f = 0; f < 8; f++) {
        const p = grid[r][f];
        if (!p) {
          empty++;
        } else {
          if (p === 'K') whiteKings++;
          if (p === 'k') blackKings++;
          if (empty > 0) {
            rowStr += empty;
            empty = 0;
          }
          rowStr += p;
        }
      }
      if (empty > 0) rowStr += empty;
      rows.push(rowStr);
    }
    if (whiteKings !== 1 || blackKings !== 1) return null;

    let castling = '';
    if (grid[0][4] === 'K') {
      if (grid[0][7] === 'R') castling += 'K';
      if (grid[0][0] === 'R') castling += 'Q';
    }
    if (grid[7][4] === 'k') {
      if (grid[7][7] === 'r') castling += 'k';
      if (grid[7][0] === 'r') castling += 'q';
    }
    if (!castling) castling = '-';

    return {
      fen: `${rows.join('/')} ${turn} ${castling} - 0 1`,
      turn,
      playingAs,
      boardEl
    };
  }

  function readChessComBoard() {
    const candidates = document.querySelectorAll('wc-chess-board, chess-board, .board');
    let boardEl = null;
    let root = null;
    let pieces = [];
    for (const cand of candidates) {
      const r = cand.getBoundingClientRect();
      if (r.width < 120 || r.height < 120) continue;
      const candRoot = cand.shadowRoot || cand;
      const candPieces = candRoot.querySelectorAll('.piece');
      if (candPieces.length > 0) {
        boardEl = cand;
        root = candRoot;
        pieces = candPieces;
        break;
      }
    }
    if (!boardEl || !pieces.length) return null;

    const grid = Array.from({ length: 8 }, () => Array(8).fill(null));
    const pieceMap = {
      wp: 'P', wn: 'N', wb: 'B', wr: 'R', wq: 'Q', wk: 'K',
      bp: 'p', bn: 'n', bb: 'b', br: 'r', bq: 'q', bk: 'k'
    };

    let pieceCount = 0;
    for (const el of pieces) {
      if (el.closest('.promotion-window')) continue;
      let code = null;
      let sq = null;
      for (const cls of el.classList) {
        if (pieceMap[cls]) code = pieceMap[cls];
        else if (/^square-(\d)(\d)$/.test(cls)) sq = cls;
      }
      if (!code || !sq) continue;
      const m = sq.match(/^square-(\d)(\d)$/);
      const file = parseInt(m[1], 10) - 1;
      const rank = parseInt(m[2], 10) - 1;
      if (file >= 0 && file < 8 && rank >= 0 && rank < 8) {
        grid[rank][file] = code;
        pieceCount++;
      }
    }
    if (pieceCount === 0) return null;

    const flipped = boardEl.classList.contains('flipped') || boardEl.hasAttribute('flipped');
    const playingAs = flipped ? 'b' : 'w';

    let turn = null;
    const moveList = document.querySelector('wc-simple-move-list, wc-move-list, .vertical-move-list-component, .move-list');
    if (moveList) {
      const mlRoot = moveList.shadowRoot || moveList;
      const plies = mlRoot.querySelectorAll('[data-ply], .move-text-component, .node');
      if (plies.length > 0) {
        // Count unique plies via data-ply if present
        const plySet = new Set();
        let hasDataPly = false;
        for (const p of plies) {
          const dp = p.getAttribute('data-ply');
          if (dp) {
            hasDataPly = true;
            plySet.add(dp);
          }
        }
        const count = hasDataPly ? plySet.size : plies.length;
        turn = count % 2 === 0 ? 'w' : 'b';
      }
    }

    if (!turn) {
      const highlights = root.querySelectorAll('.highlight');
      for (const hl of highlights) {
        for (const cls of hl.classList) {
          const m = cls.match(/^square-(\d)(\d)$/);
          if (m) {
            const f = parseInt(m[1], 10) - 1;
            const r = parseInt(m[2], 10) - 1;
            const occupant = grid[r] && grid[r][f];
            if (occupant) {
              turn = occupant === occupant.toUpperCase() ? 'b' : 'w';
              break;
            }
          }
        }
        if (turn) break;
      }
    }

    if (!turn) turn = 'w';
    return gridToFen(grid, turn, boardEl, playingAs);
  }

  function readLichessBoard() {
    const boardEl = document.querySelector('cg-board');
    if (!boardEl) return null;
    const rect = boardEl.getBoundingClientRect();
    if (rect.width < 50) return null;

    const wrap = boardEl.closest('.cg-wrap');
    const flipped = wrap && wrap.classList.contains('orientation-black');
    const playingAs = flipped ? 'b' : 'w';

    const sqSize = rect.width / 8;
    const grid = Array.from({ length: 8 }, () => Array(8).fill(null));
    const roleMap = { pawn: 'p', knight: 'n', bishop: 'b', rook: 'r', queen: 'q', king: 'k' };

    const pieces = boardEl.querySelectorAll('piece:not(.ghost)');
    if (!pieces.length) return null;

    for (const p of pieces) {
      const tf = getComputedStyle(p).transform;
      if (!tf || tf === 'none') continue;
      const mat = new DOMMatrix(tf);
      const col = Math.round(mat.m41 / sqSize);
      const row = Math.round(mat.m42 / sqSize);
      const file = flipped ? 7 - col : col;
      const rank = flipped ? row : 7 - row;
      if (file < 0 || file > 7 || rank < 0 || rank > 7) continue;

      let letter = null;
      for (const [role, ch] of Object.entries(roleMap)) {
        if (p.classList.contains(role)) {
          letter = p.classList.contains('white') ? ch.toUpperCase() : ch;
          break;
        }
      }
      if (letter) grid[rank][file] = letter;
    }

    let turn = 'w';
    const lastMoves = boardEl.querySelectorAll('square.last-move');
    for (const sq of lastMoves) {
      const tf = getComputedStyle(sq).transform;
      if (!tf || tf === 'none') continue;
      const mat = new DOMMatrix(tf);
      const col = Math.round(mat.m41 / sqSize);
      const row = Math.round(mat.m42 / sqSize);
      const file = flipped ? 7 - col : col;
      const rank = flipped ? row : 7 - row;
      const occupant = grid[rank] && grid[rank][file];
      if (occupant) {
        turn = occupant === occupant.toUpperCase() ? 'b' : 'w';
        break;
      }
    }

    return gridToFen(grid, turn, boardEl, playingAs);
  }

  function readBoard() {
    if (host.includes('chess.com')) return readChessComBoard();
    if (host.includes('lichess.org')) return readLichessBoard();
    return null;
  }

  // --- SVG Arrow Rendering ---
  function squareCenter(sqName, flipped) {
    const file = sqName.charCodeAt(0) - 97;
    const rank = parseInt(sqName[1], 10) - 1;
    const col = flipped ? 7 - file : file;
    const row = flipped ? rank : 7 - rank;
    return [col * 100 + 50, row * 100 + 50];
  }

  function positionSvg(boardEl) {
    if (!boardEl || !document.contains(boardEl)) {
      svgOverlay.style.display = 'none';
      return false;
    }
    const r = boardEl.getBoundingClientRect();
    if (r.width < 50 || r.height < 50) {
      svgOverlay.style.display = 'none';
      return false;
    }
    svgOverlay.style.left = r.left + 'px';
    svgOverlay.style.top = r.top + 'px';
    svgOverlay.style.width = r.width + 'px';
    svgOverlay.style.height = r.height + 'px';
    return true;
  }

  function getScreenBoardRect(boardEl) {
    if (!boardEl || !document.contains(boardEl)) return null;
    const r = boardEl.getBoundingClientRect();
    if (r.width < 50 || r.height < 50) return null;
    const dpr = window.devicePixelRatio || 1;
    const vx = typeof window.mozInnerScreenX === 'number'
      ? window.mozInnerScreenX
      : window.screenX + (window.outerWidth - window.innerWidth) / 2;
    const vy = typeof window.mozInnerScreenY === 'number'
      ? window.mozInnerScreenY
      : window.screenY + (window.outerHeight - window.innerHeight) - 8;
    return {
      x: (vx + r.left) * dpr,
      y: (vy + r.top) * dpr,
      w: r.width * dpr,
      h: r.height * dpr
    };
  }

  function syncNativeOverlay(visible, boardRect) {
    try {
      api.runtime.sendMessage({
        type: 'OVERLAY',
        visible: !!visible,
        boardRect: boardRect || null
      }, () => { void api.runtime.lastError; });
    } catch (_e) {}
  }

  function renderSuggestions(result, boardInfo) {
    if (config.streamproof) {
      svgOverlay.style.display = 'none';
      hud.style.display = 'none';
      return;
    }
    if (!config.enabled || !boardInfo || !result || !result.lines || !result.lines.length) {
      svgOverlay.style.display = 'none';
      if (config.enabled && result && result.game_over) {
        linesEl.textContent = 'Game over.';
      }
      return;
    }

    if (config.onlyMyTurn && boardInfo.turn !== boardInfo.playingAs) {
      svgOverlay.style.display = 'none';
      linesEl.innerHTML = `<span style="color:#9ca3af;">Opponent's turn...</span>`;
      return;
    }

    if (!positionSvg(boardInfo.boardEl)) return;
    const flipped = boardInfo.playingAs === 'b';

    while (svgOverlay.firstChild) svgOverlay.removeChild(svgOverlay.firstChild);

    const defs = document.createElementNS(SVG_NS, 'defs');
    COLORS.forEach((c, idx) => {
      const marker = document.createElementNS(SVG_NS, 'marker');
      marker.setAttribute('id', `cb-arrow-${idx}`);
      marker.setAttribute('viewBox', '0 0 10 10');
      marker.setAttribute('refX', '6');
      marker.setAttribute('refY', '5');
      marker.setAttribute('markerWidth', '4.2');
      marker.setAttribute('markerHeight', '4.2');
      marker.setAttribute('orient', 'auto-start-reverse');
      const path = document.createElementNS(SVG_NS, 'path');
      path.setAttribute('d', 'M 0 1 L 8 5 L 0 9 z');
      path.setAttribute('fill', c.fill);
      marker.appendChild(path);
      defs.appendChild(marker);
    });
    svgOverlay.appendChild(defs);

    // Draw secondary arrows first so best move is on top
    const lines = result.lines;
    for (let i = lines.length - 1; i >= 0; i--) {
      const line = lines[i];
      const c = COLORS[i] || COLORS[COLORS.length - 1];
      const uci = line.move;
      const [x1, y1] = squareCenter(uci.slice(0, 2), flipped);
      const [tx, ty] = squareCenter(uci.slice(2, 4), flipped);

      const dx = tx - x1;
      const dy = ty - y1;
      const len = Math.hypot(dx, dy) || 1;
      const shorten = 22;
      const x2 = x1 + (dx / len) * Math.max(10, len - shorten);
      const y2 = y1 + (dy / len) * Math.max(10, len - shorten);

      const startCircle = document.createElementNS(SVG_NS, 'circle');
      startCircle.setAttribute('cx', x1);
      startCircle.setAttribute('cy', y1);
      startCircle.setAttribute('r', i === 0 ? '14' : '10');
      startCircle.setAttribute('fill', c.stroke);
      svgOverlay.appendChild(startCircle);

      const arrowLine = document.createElementNS(SVG_NS, 'line');
      arrowLine.setAttribute('x1', x1);
      arrowLine.setAttribute('y1', y1);
      arrowLine.setAttribute('x2', x2);
      arrowLine.setAttribute('y2', y2);
      arrowLine.setAttribute('stroke', c.stroke);
      arrowLine.setAttribute('stroke-width', i === 0 ? '16' : '11');
      arrowLine.setAttribute('stroke-linecap', 'round');
      arrowLine.setAttribute('marker-end', `url(#cb-arrow-${i})`);
      svgOverlay.appendChild(arrowLine);
    }

    svgOverlay.style.display = 'block';

    const turnLabel = boardInfo.turn === 'w' ? 'White' : 'Black';
    const html = lines.map((line, i) => {
      const c = COLORS[i] || COLORS[COLORS.length - 1];
      const fromTo = `${line.move.slice(0, 2)}→${line.move.slice(2, 4)}`;
      return `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
          <span><b style="color:${c.badge};">#${i + 1} ${line.san}</b> <span style="color:#9ca3af;font-size:11px;">(${fromTo})</span></span>
          <span style="font-family:monospace;font-weight:700;">${line.score}</span>
        </div>
      `;
    }).join('');

    linesEl.innerHTML = `<div style="font-size:11px;color:#9ca3af;margin-bottom:2px;">Turn: ${turnLabel} · Elo ${config.elo} · Depth ${config.depth}</div>` + html;
  }

  // --- Analysis Loop ---
  function requestAnalysis(boardInfo) {
    if (inFlight) {
      if (Date.now() - inFlightSince < 3200) {
        pendingRecheck = true;
        return;
      }
      // Watchdog recovery if background message stalled
      inFlight = false;
    }
    inFlight = true;
    inFlightSince = Date.now();
    const screenRect = getScreenBoardRect(boardInfo.boardEl);
    const visible = !document.hidden;

    api.runtime.sendMessage(
      {
        type: 'ANALYZE',
        fen: boardInfo.fen,
        depth: config.depth,
        multipv: config.multipv,
        movetime: 0.45,
        elo: config.elo,
        streamproof: !!config.streamproof,
        visible,
        boardRect: screenRect,
        playingAs: boardInfo.playingAs
      },
      (resp) => {
        inFlight = false;
        if (!resp || !resp.ok || !resp.data) {
          serverOnline = false;
          lastStateKey = '';
          updateHudStatus();
        } else if (!resp.data.ok) {
          // Transient invalid frame or engine restart: retry cleanly on next tick
          lastStateKey = '';
        } else {
          serverOnline = true;
          lastResult = resp.data;
          updateHudStatus();
          renderSuggestions(lastResult, boardInfo);
        }
        if (pendingRecheck) {
          pendingRecheck = false;
          tick();
        }
      }
    );
  }

  function tick() {
    if (inFlight && Date.now() - inFlightSince > 3200) {
      inFlight = false;
      lastStateKey = '';
    }
    const info = readBoard();
    lastBoardInfo = info;

    if (!config.enabled || document.hidden) {
      updateHudStatus();
      if (config.streamproof && lastRectKey !== 'hidden') {
        lastRectKey = 'hidden';
        syncNativeOverlay(false, null);
      }
      return;
    }

    if (!info) {
      svgOverlay.style.display = 'none';
      if (serverOnline !== false && !config.streamproof) {
        linesEl.textContent = 'Waiting for board...';
      }
      if (config.streamproof && lastRectKey !== 'hidden') {
        lastRectKey = 'hidden';
        syncNativeOverlay(false, null);
      }
      return;
    }

    if (config.onlyMyTurn && info.turn !== info.playingAs) {
      svgOverlay.style.display = 'none';
      if (!config.streamproof) {
        linesEl.innerHTML = '<span style="color:#9ca3af;">Opponent\'s turn...</span>';
      }
      if (config.streamproof && lastRectKey !== 'hidden') {
        lastRectKey = 'hidden';
        syncNativeOverlay(false, null);
      }
      return;
    }

    const screenRect = getScreenBoardRect(info.boardEl);
    const rectKey = screenRect
      ? `${Math.round(screenRect.x)},${Math.round(screenRect.y)},${Math.round(screenRect.w)},${Math.round(screenRect.h)}`
      : 'none';

    const stateKey = `${info.fen}|${info.playingAs}|${config.depth}|${config.multipv}|${config.onlyMyTurn}|${config.elo}|${config.streamproof}`;
    if (stateKey !== lastStateKey) {
      lastStateKey = stateKey;
      lastRectKey = rectKey;
      lastOverlayPing = Date.now();
      requestAnalysis(info);
    } else if (config.streamproof) {
      const now = Date.now();
      if (rectKey !== lastRectKey || now - lastOverlayPing > 1800) {
        lastRectKey = rectKey;
        lastOverlayPing = now;
        syncNativeOverlay(!!screenRect, screenRect);
      }
    } else if (lastResult) {
      positionSvg(info.boardEl);
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden && config.streamproof) {
      lastRectKey = 'hidden';
      syncNativeOverlay(false, null);
    } else {
      lastStateKey = '';
      tick();
    }
  });

  window.addEventListener('resize', () => {
    if (!lastBoardInfo || !config.enabled) return;
    if (config.streamproof) {
      const sr = getScreenBoardRect(lastBoardInfo.boardEl);
      syncNativeOverlay(!!sr && !document.hidden, sr);
    } else {
      positionSvg(lastBoardInfo.boardEl);
    }
  });
  window.addEventListener('scroll', () => {
    if (!lastBoardInfo || !config.enabled) return;
    if (config.streamproof) {
      const sr = getScreenBoardRect(lastBoardInfo.boardEl);
      syncNativeOverlay(!!sr && !document.hidden, sr);
    } else {
      positionSvg(lastBoardInfo.boardEl);
    }
  }, true);

  setInterval(tick, 220);
  tick();
})();
