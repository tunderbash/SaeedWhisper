# -*- coding: utf-8 -*-
"""آیکون شناور دایره‌ای «سعید» روی دسکتاپ (شبیه اسکای‌دایو).

- در حالت عادی مخفی است.
- هنگام ضبط: دایرهٔ قرمز با موج‌های تپنده + آیکون میکروفن.
- هنگام تبدیل: دایرهٔ نارنجی با چرخنده.
- بعد از پیست: دایرهٔ سبز با تیک (کوتاه) و بعد مخفی می‌شود.
- خطا: دایرهٔ قرمز با علامت تعجب (کوتاه).
- مکث (pause): دایرهٔ آبی با علامت ⏸ که روی صفحه می‌ماند؛ با کلیک دوباره
  روی آیکون، برنامه از مکث درمی‌آید.
- با نگه‌داشتن و کشیدن آیکون (drag) می‌شود جایش را روی دسکتاپ عوض کرد؛
  محل جدید ذخیره می‌شود و دفعهٔ بعد همان‌جاست.

فقط با کتابخانهٔ استاندارد tkinter کار می‌کند و نخ اصلی برنامه باید
`tick()` را مرتب صدا بزند (برای همین در حلقهٔ اصلی `saeed.py` صدا زده می‌شود).
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import threading
import time
import tkinter as tk
from pathlib import Path

# رنگ پس‌زمینهٔ جادویی که شفاف می‌شود
_CHROMA = "#010203"

RECORDING = "recording"
TRANSCRIBING = "transcribing"
DONE = "done"
ERROR = "error"
PAUSED = "paused"
IDLE = "idle"

_COLORS = {
    RECORDING: ("#E5484D", "#FF8A8F", "#7A1F24"),
    TRANSCRIBING: ("#F5A524", "#FFD08A", "#7A4E05"),
    DONE: ("#30A46C", "#8CE3B8", "#145235"),
    ERROR: ("#D93A3A", "#FF9B9B", "#6E1717"),
    PAUSED: ("#3E63DD", "#9FB4FF", "#1E3478"),
    IDLE: ("#4B5563", "#8B95A5", "#28303B"),
}


class SaeedOverlay:
    def __init__(
        self,
        size: int = 92,
        margin_bottom: int = 96,
        enabled: bool = True,
        on_toggle=None,
        on_quit=None,
        pos_file: str | os.PathLike | None = None,
    ):
        self.size = size
        self.margin_bottom = margin_bottom
        self.enabled = enabled
        self.on_toggle = on_toggle
        self.on_quit = on_quit
        self.pos_file = Path(pos_file) if pos_file else None
        self.root = None
        self.canvas = None
        self._lock = threading.Lock()
        self._state = IDLE
        self._state_since = 0.0
        self._shown = False
        self._done_until = 0.0
        self._error_until = 0.0
        self._phase = 0.0
        self._last_tick = 0.0
        self._items: list[int] = []
        self._drag: dict | None = None
        self._pos: tuple[int, int] | None = None
        self._close_box: tuple[float, float, float] | None = None
        if self.enabled:
            self._build()

    # ------------------------------------------------------------------ ساخت
    @staticmethod
    def _enable_dpi_awareness() -> None:
        """قبل از ساخت پنجره، DPI را آگاه کن تا مختصات/اندازه روی نمایشگرهای مقیاس‌دار درست باشد."""
        if not hasattr(ctypes, "windll"):
            return
        try:
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                pass

    def _load_pos(self) -> tuple[int, int] | None:
        """خواندن محل ذخیره‌شدهٔ آیکون (اگر قبلاً جابه‌جا شده باشد)."""
        if not self.pos_file:
            return None
        try:
            data = json.loads(Path(self.pos_file).read_text(encoding="utf-8"))
            x, y = int(data["x"]), int(data["y"])
            return x, y
        except Exception:
            return None

    def _save_pos(self, x: int, y: int) -> None:
        self._pos = (int(x), int(y))
        if not self.pos_file:
            return
        try:
            path = Path(self.pos_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"x": int(x), "y": int(y)}), encoding="utf-8")
        except Exception:
            pass

    def _clamp(self, x: int, y: int) -> tuple[int, int]:
        sw = self.root.winfo_screenwidth() if self.root is not None else 1920
        sh = self.root.winfo_screenheight() if self.root is not None else 1080
        size = self.size
        x = max(0, min(int(x), max(0, sw - size)))
        y = max(0, min(int(y), max(0, sh - size)))
        return x, y

    def _build(self) -> None:
        self._enable_dpi_awareness()
        try:
            root = tk.Tk()
        except Exception:
            # محیط بدون نمایشگر (سرویس/تست) → بی‌صدا غیرفعال
            self.enabled = False
            return
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-transparentcolor", _CHROMA)
        except Exception:
            pass
        try:
            root.wm_attributes("-toolwindow", True)
        except Exception:
            pass
        root.configure(bg=_CHROMA)

        size = self.size
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        pos = self._load_pos()
        if pos is not None:
            x, y = self._clamp(*pos)
        else:
            x = max(0, (sw - size) // 2)
            y = max(0, sh - size - self.margin_bottom)
        root.geometry(f"{size}x{size}+{x}+{y}")

        canvas = tk.Canvas(
            root, width=size, height=size, bg=_CHROMA,
            highlightthickness=0, bd=0, relief="flat",
        )
        canvas.pack()
        canvas.bind("<ButtonPress-1>", self._on_press)
        canvas.bind("<B1-Motion>", self._on_motion)
        canvas.bind("<ButtonRelease-1>", self._on_release)
        root.bind("<ButtonPress-1>", self._on_press)
        root.bind("<B1-Motion>", self._on_motion)
        root.bind("<ButtonRelease-1>", self._on_release)
        # کلیک راست: منوی کوچک برای خروج (وقتی پنجرهٔ کنسول نیست)
        canvas.bind("<ButtonPress-3>", self._show_menu)
        root.bind("<ButtonPress-3>", self._show_menu)
        self._menu = None
        self.root = root
        self.canvas = canvas
        self._state = IDLE

    def _in_close(self, event) -> bool:
        """آیا کلیک روی دکمهٔ ضربدر (گوشهٔ بالا-راست آیکون) بود؟"""
        r = self._close_box
        if r is None or self.root is None:
            return False
        x = getattr(event, "x", None)
        y = getattr(event, "y", None)
        if x is None or y is None:
            x = getattr(event, "x_root", 0) - self.root.winfo_rootx()
            y = getattr(event, "y_root", 0) - self.root.winfo_rooty()
        cx, cy, rad = r
        return (x - cx) ** 2 + (y - cy) ** 2 <= rad * rad

    # --------------------------------------------------- کلیک و جابه‌جایی (drag)
    def _on_press(self, event) -> None:
        if self.root is None:
            return
        if self._in_close(event):
            self._drag = {"close": True}
            return
        self._drag = {
            "sx": event.x_root,
            "sy": event.y_root,
            "wx": self.root.winfo_x(),
            "wy": self.root.winfo_y(),
            "moved": False,
        }

    def _on_motion(self, event) -> None:
        d = self._drag
        if d is None or self.root is None or d.get("close"):
            return
        dx = event.x_root - d["sx"]
        dy = event.y_root - d["sy"]
        if abs(dx) > 4 or abs(dy) > 4:
            d["moved"] = True
        if d["moved"]:
            x, y = self._clamp(d["wx"] + dx, d["wy"] + dy)
            self.root.geometry(f"+{x}+{y}")
            try:
                self.root.update_idletasks()
            except Exception:
                pass

    def _on_release(self, event) -> None:
        d = self._drag
        self._drag = None
        if d is None or self.root is None:
            return
        if d.get("close"):
            # ضربدر: خروج از برنامه
            if self._in_close(event):
                self._menu_quit()
            return
        if d["moved"]:
            # فقط جابه‌جا شد؛ کلیک محسوب نمی‌شود
            try:
                self.root.update_idletasks()
            except Exception:
                pass
            self._save_pos(self.root.winfo_x(), self.root.winfo_y())
            return
        # کلیک کوتاه: مکث / ادامه
        if self.on_toggle is not None:
            try:
                self.on_toggle()
            except Exception:
                pass

    def _show_menu(self, event=None) -> None:
        """منوی کلیک راست روی آیکون: مکث/ادامه و خروج از برنامه."""
        if self.root is None:
            return
        try:
            if self._menu is not None:
                self._menu.destroy()
            menu = tk.Menu(self.root, tearoff=0)
            menu.add_command(label="مکث / ادامه", command=self._menu_toggle)
            menu.add_separator()
            menu.add_command(label="خروج از سعید", command=self._menu_quit)
            self._menu = menu
            menu.tk_popup(event.x_root if event is not None else self.root.winfo_x() + self.size,
                          event.y_root if event is not None else self.root.winfo_y() + self.size)
        except Exception:
            pass

    def _menu_toggle(self) -> None:
        if self.on_toggle is not None:
            try:
                self.on_toggle()
            except Exception:
                pass

    def _menu_quit(self) -> None:
        if self.on_quit is not None:
            try:
                self.on_quit()
            except Exception:
                pass

    def move_to(self, x: int, y: int, save: bool = True) -> None:
        """جابه‌جایی برنامه‌ای آیکون (مثلاً برای تست یا میان‌بر)."""
        if self.root is None:
            return
        x, y = self._clamp(x, y)
        self.root.geometry(f"+{x}+{y}")
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        if save:
            self._save_pos(x, y)

    # ------------------------------------------------------- API نخ‌امن
    def set_state(self, state: str, hold: float = 0.0) -> None:
        """از هر نخی صدا زده می‌شود؛ رسم در tick() روی نخ اصلی انجام می‌شود."""
        if not self.enabled:
            return
        now = time.monotonic()
        with self._lock:
            if state == DONE:
                self._done_until = now + (hold or 0.9)
                self._state = DONE
                self._state_since = now
            elif state == ERROR:
                self._error_until = now + (hold or 1.2)
                self._state = ERROR
                self._state_since = now
            elif state == IDLE:
                self._state = IDLE
            else:
                self._state = state
                self._state_since = now

    def _current_state(self, now: float) -> str:
        with self._lock:
            st = self._state
        if st == DONE and now >= self._done_until:
            with self._lock:
                if self._state == DONE and now >= self._done_until:
                    self._state = IDLE
            return IDLE
        if st == ERROR and now >= self._error_until:
            with self._lock:
                if self._state == ERROR and now >= self._error_until:
                    self._state = IDLE
            return IDLE
        return st

    # ------------------------------------------------------------ رسم
    def tick(self) -> None:
        if not self.enabled or self.root is None:
            return
        now = time.monotonic()
        state = self._current_state(now)
        try:
            if not self._shown:
                self.root.deiconify()
                self.root.attributes("-topmost", True)
                self._shown = True
            # ~۳۰ فریم بر ثانیه کافی است
            if now - self._last_tick < 0.03:
                return
            self._last_tick = now
            self._draw(state, now)
            self.root.update_idletasks()
            self.root.update()
        except Exception:
            # پنجره بسته شده یا مشکل گرافیکی → بی‌صدا خاموش
            self.enabled = False

    def _draw(self, state: str, now: float) -> None:
        c = self.canvas
        if c is None:
            return
        c.delete("all")
        size = self.size
        cx = cy = size / 2.0
        main, light, dark = _COLORS.get(state, _COLORS[RECORDING])
        elapsed = now - self._state_since
        # دکمهٔ ضربدر (خروج) در گوشهٔ بالا-راست آیکون
        self._draw_close(c, size)

        if state == RECORDING:
            # موج‌های تپندهٔ بیرونی
            pulse = (elapsed % 1.3) / 1.3
            r_wave = 30 + pulse * 15
            c.create_oval(
                cx - r_wave, cy - r_wave, cx + r_wave, cy + r_wave,
                outline=light, width=2,
            )
            # بدنهٔ دایره
            self._circle(c, cx, cy, 31, main, dark)
            # آیکون میکروفن سفید
            c.create_oval(cx - 5, cy - 15, cx + 5, cy - 1, fill="white", outline="white")
            c.create_arc(
                cx - 10, cy - 9, cx + 10, cy + 6, start=180, extent=180,
                style="arc", outline="white", width=2.5,
            )
            c.create_line(cx, cy + 6, cx, cy + 13, fill="white", width=2.5)
            c.create_line(cx - 6, cy + 13, cx + 6, cy + 13, fill="white", width=2.5)

        elif state == TRANSCRIBING:
            self._circle(c, cx, cy, 31, main, dark)
            # چرخنده (کمان روشن)
            angle = (elapsed * 360.0) % 360.0
            c.create_oval(
                cx - 22, cy - 22, cx + 22, cy + 22,
                outline=dark, width=4,
            )
            c.create_arc(
                cx - 22, cy - 22, cx + 22, cy + 22,
                start=angle, extent=110, style="arc", outline="white", width=4,
            )
            # سه نقطهٔ سفید
            for i in range(3):
                bx = cx + (i - 1) * 7
                by = cy + 2 + math.sin(elapsed * 6 + i) * 2
                c.create_oval(bx - 2, by - 2, bx + 2, by + 2, fill="white", outline="white")

        elif state == DONE:
            self._circle(c, cx, cy, 31, main, dark)
            # تیک سفید
            c.create_line(cx - 13, cy + 1, cx - 4, cy + 10, cx + 14, cy - 10,
                          fill="white", width=5, capstyle="round", joinstyle="round")

        elif state == ERROR:
            self._circle(c, cx, cy, 31, main, dark)
            c.create_line(cx, cy - 14, cx, cy + 3, fill="white", width=5, capstyle="round")
            c.create_oval(cx - 3, cy + 8, cx + 3, cy + 14, fill="white", outline="white")

        elif state == PAUSED:
            # حلقهٔ کم‌رنگ + دو میلهٔ «توقف» سفید
            self._circle(c, cx, cy, 31, main, dark)
            c.create_rectangle(cx - 11, cy - 13, cx - 4, cy + 13, fill="white", outline="white")
            c.create_rectangle(cx + 4, cy - 13, cx + 11, cy + 13, fill="white", outline="white")

        elif state == IDLE:
            # آیکون همیشه‌روی‌صفحه: دایرهٔ خاکستری آرام با میکروفن سفید
            self._circle(c, cx, cy, 28, main, dark)
            c.create_oval(cx - 5, cy - 14, cx + 5, cy - 1, fill="white", outline="white")
            c.create_arc(
                cx - 10, cy - 8, cx + 10, cy + 6, start=180, extent=180,
                style="arc", outline="white", width=2.5,
            )
            c.create_line(cx, cy + 6, cx, cy + 12, fill="white", width=2.5)
            c.create_line(cx - 5, cy + 12, cx + 5, cy + 12, fill="white", width=2.5)

    def _draw_close(self, c, size: int) -> None:
        """دکمهٔ کوچک ضربدر در گوشهٔ بالا-راست دایره برای خاموش کردن برنامه."""
        bx, by, r = size - 15.0, 15.0, 10.5
        self._close_box = (bx, by, r + 2)
        c.create_oval(bx - r, by - r, bx + r, by + r, fill="#1F2937", outline="white", width=1.5)
        d = 3.6
        c.create_line(bx - d, by - d, bx + d, by + d, fill="white", width=2.2, capstyle="round")
        c.create_line(bx - d, by + d, bx + d, by - d, fill="white", width=2.2, capstyle="round")

    @staticmethod
    def _circle(c, cx: float, cy: float, r: float, fill: str, outline: str) -> None:
        # سایه/حلقهٔ بیرونی
        c.create_oval(cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3,
                      fill=outline, outline=outline)
        c.create_oval(cx - r, cy - r, cx + r, cy + r,
                      fill=fill, outline=fill)

    # ------------------------------------------------------------ بستن
    def close(self) -> None:
        if not self.enabled or self.root is None:
            return
        try:
            if self._menu is not None:
                self._menu.destroy()
                self._menu = None
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        self.root = None
        self.canvas = None
        self.enabled = False
