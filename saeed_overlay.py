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


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(c1: str, c2: str, t: float) -> str:
    """رنگ بین دو رنگ (t=0 → c1، t=1 → c2) برای ساخت سایه‌روشن و افکت حجم."""
    t = max(0.0, min(1.0, float(t)))
    r1, g1, b1 = _rgb(c1)
    r2, g2, b2 = _rgb(c2)
    return f"#{int(r1 + (r2 - r1) * t):02x}{int(g1 + (g2 - g1) * t):02x}{int(b1 + (b2 - b1) * t):02x}"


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
        self._level_target = 0.0  # آخرین سطح صدای دریافتی (۰..۱)
        self._level = 0.0  # سطح نرم‌شده برای رسم
        # حالت شیشهٔ مایع (Pillow): پس‌زمینهٔ ضبط‌شده و تصویر
        self._img_item = None
        self._photo = None
        self._yy = None
        self._xx = None
        self._bg = None
        self._bg_pos = None
        self._bg_time = 0.0
        self._pad = 28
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
            prev = self._state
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
                self._level_target = 0.0
            else:
                self._state = state
                self._state_since = now
            if state == RECORDING and prev != RECORDING:
                self._level_target = 0.0
                self._level = 0.0

    def set_level(self, level: float) -> None:
        """سطح صدای لحظه‌ای میکروفن (۰ تا ۱) را از نخ اصلی بده تا آیکون به صدا واکنش نشان دهد."""
        try:
            v = float(level)
        except Exception:
            return
        if v != v:  # NaN
            return
        with self._lock:
            self._level_target = max(0.0, min(1.0, v))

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
        elapsed = now - self._state_since

        # سطح صدا را نرم کنیم: بالا رفتن سریع، پایین آمدن آرام (مثل اکولایزر)
        with self._lock:
            target = self._level_target if state == RECORDING else 0.0
        if target > self._level:
            self._level += (target - self._level) * 0.75
        else:
            self._level += (target - self._level) * 0.28
        level = max(0.0, min(1.0, self._level))

        # مسیر اصلی: شیشهٔ مایع (Liquid Glass) با Pillow
        try:
            import PIL  # noqa: F401
            from PIL import ImageTk  # noqa: F401
            self._draw_pil(state, level, elapsed, now)
            return
        except Exception:
            pass

        # مسیر پشتیبان (اگر Pillow نبود): همان رسم قبلی روی Canvas
        c.delete("all")
        self._img_item = None
        size = self.size
        cx = cy = size / 2.0
        main, light, dark = _COLORS.get(state, _COLORS[RECORDING])
        self._draw_close(c, size)

        if state == RECORDING:
            # هالهٔ بیرونی که با بلندی صدا بزرگ‌تر و روشن‌تر می‌شود
            pulse = (elapsed % 1.4) / 1.4
            halo_r = 31 + level * 4 + pulse * 1.5
            c.create_oval(cx - halo_r, cy - halo_r, cx + halo_r, cy + halo_r,
                          outline=_mix(dark, main, 0.4 + level * 0.5), width=2)
            halo2 = halo_r + 2 + level
            c.create_oval(cx - halo2, cy - halo2, cx + halo2, cy + halo2,
                          outline=_mix(dark, main, 0.2 + level * 0.2), width=1)
            # بدنهٔ دایره با حجم و هایلایت
            self._sphere(c, cx, cy, 29 + level * 2, main, light, dark)
            # اکولایزر شبیه گوگل: ۵ میلهٔ سفید که با صدا بالا و پایین می‌روند
            weights = (0.5, 0.82, 1.0, 0.82, 0.5)
            for i, w in enumerate(weights):
                bx = cx + (i - 2) * 9.0
                wobble = 0.07 * math.sin(elapsed * 12 + i * 1.9)
                half = 2.6 + max(0.0, min(1.0, level + wobble)) * 15.0 * w
                c.create_line(bx, cy - half, bx, cy + half,
                              fill="white", width=5.6, capstyle="round")

        elif state == TRANSCRIBING:
            self._sphere(c, cx, cy, 31, main, light, dark)
            # چرخنده (کمان روشن) + سه نقطهٔ سفید چشمک‌زن
            angle = (elapsed * 300.0) % 360.0
            c.create_oval(cx - 20, cy - 20, cx + 20, cy + 20,
                          outline=_mix(dark, main, 0.45), width=4)
            c.create_arc(cx - 20, cy - 20, cx + 20, cy + 20,
                         start=angle, extent=110, style="arc", outline="white", width=4)
            for i in range(3):
                bx = cx + (i - 1) * 7
                by = cy + 1 + math.sin(elapsed * 6 + i) * 2
                c.create_oval(bx - 2.2, by - 2.2, bx + 2.2, by + 2.2, fill="white", outline="white")

        elif state == DONE:
            self._sphere(c, cx, cy, 31, main, light, dark)
            c.create_line(cx - 13, cy + 1, cx - 4, cy + 10, cx + 14, cy - 10,
                          fill="white", width=5, capstyle="round", joinstyle="round")

        elif state == ERROR:
            self._sphere(c, cx, cy, 31, main, light, dark)
            c.create_line(cx, cy - 14, cx, cy + 3, fill="white", width=5, capstyle="round")
            c.create_oval(cx - 3.2, cy + 7.5, cx + 3.2, cy + 13.9, fill="white", outline="white")

        elif state == PAUSED:
            self._sphere(c, cx, cy, 31, main, light, dark)
            c.create_line(cx - 7.5, cy - 12, cx - 7.5, cy + 12, fill="white", width=8, capstyle="round")
            c.create_line(cx + 7.5, cy - 12, cx + 7.5, cy + 12, fill="white", width=8, capstyle="round")

        elif state == IDLE:
            # آیکون همیشه‌روی‌صفحه: دایرهٔ خاکستری نرم با میکروفن سفید و نفس آرام
            breathe = 0.5 + 0.5 * math.sin(elapsed * 2.0)
            r_glow = 33 + breathe * 1.2
            c.create_oval(cx - r_glow, cy - r_glow, cx + r_glow, cy + r_glow,
                          outline=_mix(main, _CHROMA, 0.45), width=1.5)
            self._sphere(c, cx, cy, 28, main, light, dark)
            self._mic(c, cx, cy, scale=0.92)

    # ------------------------------------------------ شیشهٔ مایع (Liquid Glass)
    def _grab_background(self, now: float) -> None:
        """پس‌زمینهٔ پشت آیکون را از صفحه برمی‌دارد (برای شیشهٔ مات) — آهسته."""
        if self.root is None:
            return
        if self._bg is not None and now - self._bg_time < 0.9:
            return
        self._bg_time = now
        try:
            from PIL import ImageGrab

            x = self.root.winfo_rootx()
            y = self.root.winfo_rooty()
            s = self.size
            pad = self._pad
            self._bg = ImageGrab.grab(bbox=(x, y, x + s, y + s)).convert("RGB")
            self._bg_pos = (x, y)
        except Exception:
            self._bg = None

    def _render_glass(self, state: str, level: float, elapsed: float, main: tuple[int, int, int]) -> "object":
        """ساخت تصویر آیکون شیشهٔ مایع.

        ساختار: سایهٔ نرم بیرون → لایهٔ شیشهٔ نیمه‌شفاف با پس‌زمینهٔ مات‌شده
        → رفلکس/هایلایت شیشه → آیکون سفید → رینگ نورانی رنگی.
        """
        import numpy as np
        from PIL import Image, ImageDraw, ImageFilter

        s = self.size
        W = s  # تصویر دقیقاً به اندازهٔ پنجره است تا هاله در لبه‌ها بریده نشود
        cx = cy = s / 2.0
        R = 26.5  # شعاع شیشه
        A = np.zeros((W, W), dtype=np.float32)  # آلفای نهایی
        out = np.zeros((W, W, 3), dtype=np.float32)

        def put(color, mask):
            """ترکیب رنگ (RGB یا تصویر) روی لایهٔ خروجی با ماسک آلفا."""
            nonlocal A, out
            m = np.clip(mask, 0.0, 1.0).astype(np.float32)
            if isinstance(color, tuple):
                col = np.array(color, dtype=np.float32)[None, None, :]
            else:
                col = color.astype(np.float32)
            na = A + m * (1.0 - A)
            denom = np.maximum(na, 1e-6)
            out = (out * (A * (1.0 - m))[..., None] + col * (m)[..., None]) / denom[..., None]
            A = na

        yy, xx = np.mgrid[0:W, 0:W].astype(np.float32)
        self._yy, self._xx = yy, xx
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        # نرمال‌شده نسبت به مرکز برای جهت نور (بالا-چپ تا پایین-راست)
        nx = (xx - cx) / R
        ny = (yy - cy) / R

        # ۱) سایهٔ نرم بیرون (پایین-راست)
        shadow = np.clip((R + 6 - np.sqrt((xx - cx - 1.5) ** 2 + (yy - cy - 3.0) ** 2)) / 5.0, 0, 1)
        shadow = shadow * shadow * 0.38
        put((0, 0, 0), shadow)

        # ۲) لایهٔ شیشه: پس‌زمینهٔ واقعی (اگر گرفته شد) یا مش رنگی، مات‌شده
        body_mask = np.clip((R - dist) / 1.2 + 0.5, 0, 1)
        if self._bg is not None:
            bg = self._bg.resize((W, W), Image.BICUBIC)
            bg = bg.filter(ImageFilter.GaussianBlur(1.5))
            # پس‌زمینه فقط داخل مستطیل خودش است؛ بیرونش را مش رنگی می‌گیرد
            arr = np.asarray(bg, dtype=np.float32)
            # محو ملایم داخل شیشه
            bg_blur = bg.filter(ImageFilter.GaussianBlur(3.0))
            arr_blur = np.asarray(bg_blur, dtype=np.float32)
            inner = np.asarray(bg.filter(ImageFilter.GaussianBlur(10.0)), dtype=np.float32)
            arr = arr * 0.35 + arr_blur * 0.35 + inner * 0.30
            # ته‌رنگ رنگی وضعیت روی شیشه
            tint = np.array(main, dtype=np.float32)
            glass_rgb = arr * 0.62 + tint[None, None, :] * 0.38
        else:
            # مش رنگی نرم (بدون پس‌زمینه)
            grad = np.clip(0.5 + 0.5 * (-nx * 0.6 - ny * 0.8), 0, 1)
            c1 = np.array([min(255, int(v * 0.75 + 70)) for v in main], dtype=np.float32)
            c2 = np.array([max(0, int(v * 0.45)) for v in main], dtype=np.float32)
            glass_rgb = c1[None, None, :] * (0.35 + 0.65 * grad[..., None]) + c2[None, None, :] * (0.65 * (1 - grad[..., None]))
        put(glass_rgb, body_mask * 0.86)  # نیمه‌شفاف: ته‌رنگ پس‌زمینه از پشت دیده می‌شود

        # ۳) نور داخلی: لبهٔ بالا-چپ روشن، لبهٔ پایین-راست تیره (حجم شیشه)
        rim = np.exp(-((dist - (R - 1.2)) ** 2) / 1.6) * body_mask
        top_light = np.clip(-(nx * 0.55 + ny * 0.85), 0, 1)
        put((255, 255, 255), rim * (0.25 + 0.55 * top_light))
        edge_dark = np.clip((nx * 0.55 + ny * 0.85), 0, 1)
        put(tuple(max(0, int(v * 0.35)) for v in main), rim * edge_dark * 0.55)

        # ۴) رینگ رنگی نورانی دور شیشه (به رنگ وضعیت)
        ring = np.exp(-((dist - R) ** 2) / 1.1) * 0.9
        put(main, ring * 0.9)
        ring_outer = np.exp(-((dist - (R + 1.8)) ** 2) / 2.2) * 0.35
        put(main, ring_outer)

        # ۵) رفلکس براق بالا-چپ (قوس شیشه‌ای)
        # بیضی چرخیده در بالا-چپ
        ang = math.radians(-32)
        rx, ry = R * 0.62, R * 0.26
        ux = (nx * math.cos(ang) + ny * math.sin(ang) - (-0.10)) / (rx / R)
        vy = (-nx * math.sin(ang) + ny * math.cos(ang) - (-0.52)) / (ry / R)
        gloss = np.clip(1.0 - (ux * ux + vy * vy), 0, 1) ** 1.4
        put((255, 255, 255), gloss * body_mask * 0.30)
        # نقطهٔ برق کوچک
        ux2 = (nx - (-0.42)) / 0.11
        vy2 = (ny - (-0.46)) / 0.09
        put((255, 255, 255), np.clip(1.0 - (ux2 * ux2 + vy2 * vy2), 0, 1) ** 1.5 * 0.55 * body_mask)

        # ۶) محتوای سفید روی شیشه
        self._draw_content(state, level, elapsed, W, cx, cy, R, put, np)

        # ۷) ترکیب به RGBA (اندازهٔ نهایی = اندازهٔ پنجره)
        img = Image.fromarray(np.dstack([
            np.clip(out[..., 0], 0, 255).astype(np.uint8),
            np.clip(out[..., 1], 0, 255).astype(np.uint8),
            np.clip(out[..., 2], 0, 255).astype(np.uint8),
            np.clip(A * 255.0, 0, 255).astype(np.uint8),
        ]), "RGBA")
        draw = ImageDraw.Draw(img, "RGBA")

        # دکمهٔ ضربدر (در مختصات پنجره، مستقل از pad)
        self._draw_pil_close(draw, s)

        # هالهٔ بیرونی ضبط: حلقه‌های محو رنگی که با صدا بزرگ‌تر می‌شوند
        if state == RECORDING:
            pulse = (elapsed % 1.5) / 1.5
            halo = Image.new("RGBA", (W, W), (0, 0, 0, 0))
            hd = ImageDraw.Draw(halo)
            r1 = R + 4 + level * 4 + pulse * 1.5
            alpha = int(90 + level * 120)
            hd.ellipse((cx - r1, cy - r1, cx + r1, cy + r1),
                       outline=main + (alpha,), width=3)
            r2 = R + 8 + level * 3 + pulse
            hd.ellipse((cx - r2, cy - r2, cx + r2, cy + r2),
                       outline=main + (int(45 + level * 55),), width=2)
            halo = halo.filter(ImageFilter.GaussianBlur(2.0))
            img = Image.alpha_composite(halo, img)

        return img.resize((s, s), Image.LANCZOS) if W != s else img

    def _draw_content(self, state, level, elapsed, W, cx, cy, R, put, np) -> None:
        """آیکون/نشانهٔ سفید داخل شیشه را روی لایهٔ خروجی می‌گذارد."""
        white = (255, 255, 255)
        grid = (self._yy, self._xx) if self._yy is not None else None
        if state == RECORDING:
            # اکولایزر: ۵ میلهٔ سفید که با صدا کوتاه/بلند می‌شوند
            weights = (0.5, 0.82, 1.0, 0.82, 0.5)
            for i, w in enumerate(weights):
                bx = cx + (i - 2) * 9.0
                wobble = 0.07 * math.sin(elapsed * 12 + i * 1.9)
                half = 2.6 + max(0.0, min(1.0, level + wobble)) * 15.0 * w
                self._put_bar(put, cx, cy, bx, half, 2.8, white, np, grid=grid)
        elif state == TRANSCRIBING:
            # چرخنده: کمان پیوستهٔ سفید + سه نقطه
            for deg in range(0, 110, 2):
                a = math.radians(elapsed * 300.0 + deg)
                px = cx + math.cos(a) * 16.5
                py = cy + math.sin(a) * 16.5
                fade = 0.15 + 0.85 * (deg / 110.0)
                self._put_disc(put, px, py, 2.2, (255, 255, 255, 255 * fade), np, grid=grid)
            for i in range(3):
                bx = cx + (i - 1) * 7
                by = cy + 1 + math.sin(elapsed * 6 + i) * 2
                self._put_disc(put, bx, by, 2.2, (255, 255, 255, 255), np, grid=grid)
        elif state == DONE:
            self._put_line(put, cx - 11, cy + 1, cx - 3, cy + 9, 2.6, white, np, grid=grid)
            self._put_line(put, cx - 3, cy + 9, cx + 12, cy - 9, 2.6, white, np, grid=grid)
        elif state == ERROR:
            self._put_line(put, cx, cy - 12, cx, cy + 2, 2.6, white, np, grid=grid)
            self._put_disc(put, cx, cy + 9.5, 3.2, (255, 255, 255, 255), np, grid=grid)
        elif state == PAUSED:
            self._put_bar(put, cx, cy, cx - 7.5, 11, 3.8, white, np, grid=grid)
            self._put_bar(put, cx, cy, cx + 7.5, 11, 3.8, white, np, grid=grid)
        elif state == IDLE:
            # میکروفن سفید
            self._put_mic(put, cx, cy, 0.86, white, np, grid=grid)

    @staticmethod
    def _put_disc(put, x, y, r, color, np, grid=None):
        yy, xx = grid if grid is not None else np.mgrid[0:184, 0:184].astype(np.float32)
        d = np.sqrt((xx - x) ** 2 + (yy - y) ** 2)
        m = np.clip((r - d) / 1.2 + 0.5, 0, 1)
        put(color[:3], m * (color[3] / 255.0 if len(color) > 3 else 1.0))

    @staticmethod
    def _put_bar(put, cx, cy, bx, half, halfw, color, np, grid=None):
        yy, xx = grid if grid is not None else np.mgrid[0:184, 0:184].astype(np.float32)
        # فاصله تا پاره‌خط عمودی با دو سر گرد
        dy = np.clip(np.abs(yy - cy) - (half - halfw), 0, None)
        dx = np.abs(xx - bx)
        d = np.sqrt(dx * dx + dy * dy)
        m = np.clip((halfw - d) / 1.2 + 0.5, 0, 1)
        put(color[:3], m)

    @staticmethod
    def _put_line(put, x0, y0, x1, y1, halfw, color, np, grid=None):
        yy, xx = grid if grid is not None else np.mgrid[0:184, 0:184].astype(np.float32)
        vx, vy = x1 - x0, y1 - y0
        L2 = vx * vx + vy * vy
        t = np.clip(((xx - x0) * vx + (yy - y0) * vy) / max(L2, 1e-6), 0, 1)
        px = x0 + t * vx
        py = y0 + t * vy
        d = np.sqrt((xx - px) ** 2 + (yy - py) ** 2)
        m = np.clip((halfw - d) / 1.2 + 0.5, 0, 1)
        put(color[:3], m)

    @staticmethod
    def _put_mic(put, cx, cy, s, color, np, grid=None):
        yy, xx = grid if grid is not None else np.mgrid[0:184, 0:184].astype(np.float32)
        # کپسول
        dx = np.clip(np.abs(xx - cx) - 4.8 * s, 0, None)
        dy = np.clip(np.abs(yy - (cy - 7.5 * s)) - 6.6 * s, 0, None)
        d = np.sqrt(dx * dx + dy * dy)
        m = np.clip((2.4 * s - d) / 1.2 + 0.5, 0, 1)

        def union(mask):
            nonlocal m
            m = np.maximum(m, mask)
        # کمان پایین (نیم‌حلقه)
        rx, ry = 9.6 * s, 7.2 * s
        ccy = cy - 1.0 * s
        e = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - ccy) / ry) ** 2)
        ring = np.clip((1.25 - e) / 0.14, 0, 1)
        ring = np.clip((e - 0.70) / 0.12, 0, 1) * ring
        lower = (yy > ccy).astype(np.float32)
        union(ring * lower)
        # پایه
        SaeedOverlay._put_line(put, cx, cy + 6.5 * s, cx, cy + 12.5 * s, 1.3 * s, color, np, grid=(yy, xx))
        SaeedOverlay._put_line(put, cx - 5.5 * s, cy + 12.5 * s, cx + 5.5 * s, cy + 12.5 * s, 1.3 * s, color, np, grid=(yy, xx))
        put(color[:3], m)

    def _draw_pil_close(self, draw, s: int) -> None:
        bx, by, r = s - 15.0, 15.0, 10.0
        self._close_box = (bx, by, r + 3)
        draw.ellipse((bx - r, by - r, bx + r, by + r), fill=(17, 24, 39, 210), outline=(255, 255, 255, 120), width=1)
        d = 3.4
        draw.line((bx - d, by - d, bx + d, by + d), fill=(249, 250, 251, 255), width=2)
        draw.line((bx - d, by + d, bx + d, by - d), fill=(249, 250, 251, 255), width=2)

    def _draw_pil(self, state: str, level: float, elapsed: float, now: float) -> None:
        from PIL import ImageTk

        self._grab_background(now)
        main = tuple(int(_COLORS.get(state, _COLORS[RECORDING])[0][i:i + 2], 16) for i in (1, 3, 5))
        img = self._render_glass(state, level, elapsed, main)
        self._photo = ImageTk.PhotoImage(img)
        if self._img_item is None:
            self.canvas.delete("all")
            self._img_item = self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
        else:
            self.canvas.itemconfig(self._img_item, image=self._photo)

    def _sphere(self, c, cx: float, cy: float, r: float, main: str, light: str, dark: str) -> None:
        """دایرهٔ بدن با ظاهر حجم‌دار: سایهٔ بیرونی، بدنه، هایلایت و حلقهٔ نور. """
        # سایه/حلقهٔ بیرونی
        c.create_oval(cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3,
                      fill=dark, outline=dark)
        # بدنه: روشن‌تر در بالا-چپ، تیره‌تر در پایین-راست
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=main, outline=main)
        inner = r - 2.5
        c.create_oval(cx - inner, cy - inner, cx + inner, cy + inner,
                      fill=_mix(main, light, 0.18), outline=_mix(main, light, 0.18))
        # هایلایت براق بالا-چپ
        c.create_oval(cx - r * 0.62, cy - r * 0.74, cx - r * 0.08, cy - r * 0.34,
                      fill=_mix(main, light, 0.38), outline="")
        # حلقهٔ نورانی دور دایره
        c.create_oval(cx - r + 0.8, cy - r + 0.8, cx + r - 0.8, cy + r - 0.8,
                      outline=_mix(main, light, 0.55), width=1.2)

    def _mic(self, c, cx: float, cy: float, scale: float = 1.0) -> None:
        """آیکون میکروفن سفید ساده در مرکز دایره."""
        s = scale
        # کپسول میکروفن
        c.create_oval(cx - 5.2 * s, cy - 15 * s, cx + 5.2 * s, cy - 1 * s,
                      fill="white", outline="white")
        # کمان نگه‌دارنده
        c.create_arc(cx - 10.5 * s, cy - 9.5 * s, cx + 10.5 * s, cy + 6.5 * s,
                     start=180, extent=180, style="arc", outline="white", width=2.6 * s)
        # پایه
        c.create_line(cx, cy + 6 * s, cx, cy + 12.5 * s, fill="white", width=2.6 * s, capstyle="round")
        c.create_line(cx - 5.5 * s, cy + 12.5 * s, cx + 5.5 * s, cy + 12.5 * s,
                      fill="white", width=2.6 * s, capstyle="round")

    def _draw_close(self, c, size: int) -> None:
        """دکمهٔ کوچک ضربدر در گوشهٔ بالا-راست دایره برای خاموش کردن برنامه."""
        bx, by, r = size - 15.0, 15.0, 10.0
        self._close_box = (bx, by, r + 3)
        c.create_oval(bx - r, by - r, bx + r, by + r, fill="#111827", outline="#6B7280", width=1.2)
        d = 3.4
        c.create_line(bx - d, by - d, bx + d, by + d, fill="#F9FAFB", width=2.0, capstyle="round")
        c.create_line(bx - d, by + d, bx + d, by - d, fill="#F9FAFB", width=2.0, capstyle="round")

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
