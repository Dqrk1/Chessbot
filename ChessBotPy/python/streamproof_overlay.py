# Python 3.8, Windows native streamproof overlay via Tkinter + SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)
import ctypes
import math
import threading
import time
import tkinter as tk

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

TRANSPARENT_KEY = "#010203"
COLORS = ["#22c55e", "#38bdf8", "#f59e0b"]


def _make_streamproof_clickthrough(win):
    user32 = ctypes.windll.user32
    win.update_idletasks()
    hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    new_style = ex_style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
    ok = user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
    return hwnd, bool(ok)


class StreamproofOverlay:
    def __init__(self):
        self._lock = threading.Lock()
        self._state = {
            "visible": False,
            "board": None,
            "playing_as": "w",
            "turn": "w",
            "elo": 1700,
            "depth": 12,
            "lines": [],
            "updated_at": 0.0,
        }
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run_tk, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def update_state(self, visible, board_rect=None, playing_as="w", turn="w", elo=1700, depth=12, lines=None):
        with self._lock:
            self._state["visible"] = bool(visible)
            if board_rect is not None:
                self._state["board"] = board_rect
            self._state["playing_as"] = playing_as
            self._state["turn"] = turn
            self._state["elo"] = elo
            self._state["depth"] = depth
            if lines is not None:
                self._state["lines"] = lines
            self._state["updated_at"] = time.monotonic()

    def update_rect_only(self, visible, board_rect):
        with self._lock:
            self._state["visible"] = bool(visible)
            self._state["board"] = board_rect
            self._state["updated_at"] = time.monotonic()

    def hide(self):
        with self._lock:
            self._state["visible"] = False
            self._state["updated_at"] = time.monotonic()

    def _run_tk(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=TRANSPARENT_KEY)
        root.attributes("-transparentcolor", TRANSPARENT_KEY)
        root.geometry("100x100+0+0")
        canvas = tk.Canvas(root, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        canvas.pack(fill="both", expand=True)
        _, ok1 = _make_streamproof_clickthrough(root)
        root.withdraw()

        hud = tk.Toplevel(root)
        hud.overrideredirect(True)
        hud.attributes("-topmost", True)
        hud.configure(bg="#111827")
        hud.attributes("-alpha", 0.90)
        hud_label = tk.Label(
            hud,
            text="AdShield Active",
            bg="#111827",
            fg="#f3f4f6",
            font=("Segoe UI", 10, "bold"),
            justify="left",
            padx=10,
            pady=6,
        )
        hud_label.pack()
        _, ok2 = _make_streamproof_clickthrough(hud)
        hud.withdraw()
        print(f"[Overlay] Streamproof ready (WDA_EXCLUDEFROMCAPTURE: board={ok1}, hud={ok2})")

        last_rendered = None
        self._ready.set()

        def square_center(sq_name, size, flipped):
            file_idx = ord(sq_name[0]) - 97
            rank_idx = int(sq_name[1]) - 1
            col = 7 - file_idx if flipped else file_idx
            row = rank_idx if flipped else 7 - rank_idx
            sq = size / 8.0
            return col * sq + sq * 0.5, row * sq + sq * 0.5

        def poll():
            nonlocal last_rendered
            with self._lock:
                st = dict(self._state)
                st["lines"] = list(self._state["lines"])

            stale = (time.monotonic() - st["updated_at"]) > 6.0
            if not st["visible"] or stale or not st["board"]:
                if last_rendered is not None:
                    root.withdraw()
                    hud.withdraw()
                    last_rendered = None
                root.after(60, poll)
                return

            b = st["board"]
            bx, by, bw, bh = int(round(b["x"])), int(round(b["y"])), int(round(b["w"])), int(round(b["h"]))
            if bw < 50 or bh < 50:
                root.withdraw()
                hud.withdraw()
                last_rendered = None
                root.after(60, poll)
                return

            sig = (bx, by, bw, bh, st["playing_as"], st["turn"], st["elo"], st["depth"], str(st["lines"]))
            if sig != last_rendered:
                last_rendered = sig
                root.geometry(f"{bw}x{bh}+{bx}+{by}")
                root.deiconify()
                root.lift()

                canvas.delete("all")
                flipped = st["playing_as"] == "b"
                lines = st["lines"]
                sq_px = bw / 8.0

                for i in range(len(lines) - 1, -1, -1):
                    line = lines[i]
                    uci = line.get("move", "")
                    if len(uci) < 4:
                        continue
                    color = COLORS[i] if i < len(COLORS) else COLORS[-1]
                    x1, y1 = square_center(uci[:2], bw, flipped)
                    tx, ty = square_center(uci[2:4], bw, flipped)

                    dx, dy = tx - x1, ty - y1
                    dist = math.hypot(dx, dy) or 1.0
                    shorten = sq_px * 0.22
                    x2 = x1 + (dx / dist) * max(8.0, dist - shorten)
                    y2 = y1 + (dy / dist) * max(8.0, dist - shorten)

                    r = sq_px * (0.13 if i == 0 else 0.09)
                    canvas.create_oval(x1 - r, y1 - r, x1 + r, y1 + r, fill=color, outline="")
                    width = max(3, int(round(sq_px * (0.14 if i == 0 else 0.09))))
                    arrow_len = max(8, int(round(sq_px * 0.24)))
                    arrow_w = max(6, int(round(sq_px * 0.17)))
                    canvas.create_line(
                        x1, y1, x2, y2,
                        fill=color,
                        width=width,
                        capstyle=tk.ROUND,
                        arrow=tk.LAST,
                        arrowshape=(arrow_len, arrow_len + 2, arrow_w),
                    )

                turn_txt = "White" if st["turn"] == "w" else "Black"
                if lines:
                    rows = [f"AdShield · Elo {st['elo']} · {turn_txt}"]
                    for idx, ln in enumerate(lines):
                        mv = ln.get("san", ln.get("move", ""))
                        sc = ln.get("score", "")
                        rows.append(f"#{idx + 1} {mv}  ({sc})")
                    hud_label.config(text="\n".join(rows), fg="#4ade80" if st["turn"] == st["playing_as"] else "#e5e7eb")
                else:
                    hud_label.config(text=f"AdShield · Elo {st['elo']} · Ready", fg="#9ca3af")

                hud.update_idletasks()
                sw = root.winfo_screenwidth()
                hw = hud.winfo_reqwidth()
                hx = max(8, min(sw - hw - 12, bx + bw + 12 if bx + bw + hw + 20 < sw else sw - hw - 16))
                hy = max(12, by)
                hud.geometry(f"+{hx}+{hy}")
                hud.deiconify()
                hud.lift()

            root.after(60, poll)

        root.after(60, poll)
        root.mainloop()
