# AdShield Blocker (Streamproof Chess Advisor)

Local Stockfish-powered move advisor for **Chess.com** and **Lichess.org** — consisting of a Firefox WebExtension (`ChessBotExt/`, displayed as **AdShield Blocker**) and a local Python/Stockfish backend (`ChessBotPy/`) with a native Windows streamproof overlay.

> Built on top of [AkumaNZ/ChessBotPy](https://github.com/AkumaNZ/ChessBotPy) (see `ChessBotPy/LICENSE`), extended with a standalone WebExtension, a local HTTP analysis bridge (`127.0.0.1:5679`), humanized Elo move sampling, and a Windows capture-excluded overlay.

## Features

- **Firefox WebExtension (`AdShield Blocker`)**:
  - Reads board state directly from the DOM (`wc-chess-board` / `chess-board` on Chess.com, `cg-board` on Lichess) and validates both kings before sending analysis requests.
  - Works without Tampermonkey/Violentmonkey and bypasses page CSP via background `fetch` (`127.0.0.1:5679`) with timeout and watchdog recovery.
  - Board arrow colors: **Green** = `#1` suggestion, **Blue** = `#2` alternative, **Orange** = `#3` alternative.
  - Page hotkey: `Alt + B` (On/Off).
- **Streamproof Windows Overlay (`streamproof_overlay.py`)**:
  - Click-through transparent Tkinter overlay + compact HUD using `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` (`0x11`) and Per-Monitor DPI awareness (`SetProcessDpiAwareness(2)`).
  - When Streamproof mode is enabled, zero visual elements are rendered inside the browser DOM — keeping arrows and the HUD invisible to OBS (Display & Window Capture), Discord screen share, and Windows screenshots.
- **Humanized Elo Sampling (`800–3190`)**:
  - Between `800` and `3189` Elo, the backend evaluates up to 6 candidate moves (MultiPV) and samples with an Elo-scaled softmax temperature instead of always playing full-strength top engine moves.
  - At `Max` (`3190`), standard full-strength Stockfish MultiPV analysis is used.

## Requirements

- Windows 10 (build 2004+) or Windows 11
- Python 3.8 (with Tkinter)
- Mozilla Firefox

## Setup & Usage

1. **Run installer:**
   Double-click `install.bat` — creates `ChessBotPy\venv`, installs `python-chess==0.29.0`, `pyttsx3==2.71`, `websockets==8.1`, and downloads the latest official Windows x86-64 Stockfish binary to `ChessBotPy\engine\stockfish.exe`.
2. **Start backend:**
   Double-click `ChessBotPy.bat` (starts WebSocket `:5678` and HTTP bridge `:5679`).
3. **Load extension in Firefox:**
   - Open `about:debugging#/runtime/this-firefox`
   - Click **Load Temporary Add-on...** and select `ChessBotExt\manifest.json`
4. **Play:**
   Open a game on `chess.com` or `lichess.org` and configure Elo, Depth (`6–20`), Arrows (`1–3`), `My turn only`, and `Streamproof` from the **AdShield Blocker** toolbar popup.

## Project Structure

- `ChessBotExt/` — Firefox WebExtension (`manifest.json`, `background.js`, `content.js`, `popup.html`, `popup.js`)
- `ChessBotPy/python/main.py` — WebSocket server (`:5678`), HTTP bridge (`:5679`), `/analyze` & `/overlay` endpoints, humanized Elo sampling
- `ChessBotPy/python/streamproof_overlay.py` — Native click-through overlay with `WDA_EXCLUDEFROMCAPTURE`
- `install.bat` — One-click installer for Python venv & Stockfish
- `ChessBotPy.bat` — Quick-start launcher for the backend server
