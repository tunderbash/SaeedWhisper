# -*- coding: utf-8 -*-
"""آیکون شناور شیشه‌ای «سعید» روی دسکتاپ.

- همیشه روی صفحه است (حالت عادی: گوی شیشه‌ای با میکروفن).
- هنگام ضبط: گوی قرمز با ۵ میلهٔ سفید که با بلندی صدای کاربر بالا/پایین می‌رود.
- هنگام تبدیل: گوی نارنجی با چرخنده.
- بعد از پیست: تیک سبز (کوتاه) و برگشت به حالت عادی.
- خطا: علامت تعجب (کوتاه).
- مکث: گوی آبی با ⏸ که می‌ماند.
- کلیک روی گوی = شروع/توقف ضبط (یا ادامه از مکث)؛ کلیک راست = منو؛
  دکمهٔ ✕ گوشه = خروج؛ کشیدن = جابه‌جایی (محل ذخیره می‌شود).

رسم با Pillow (اگر نصب باشد) به شکل Liquid Glass؛ در غیر این صورت
با tkinter Canvas رسم ساده انجام می‌شود. نخ اصلی باید مرتب `tick()` بزند.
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

_CHROMA = "#010203"

RECORDING = "recording"
TRANSCRIBING = "transcribing"
DONE = "done"
ERROR = "error"
PAUSED = "paused"
IDLE = "idle"

# (main, light, dark)
_COLORS = {
    RECORDING: ("#EA4335", "#FF9A8B", "#8E1B12"),
    TRANSCRIBING: ("#F29900", "#FFD58A", "#8A5200"),
    DONE: ("#1E9E5A", "#9BE8BE", "#0E5530"),
    ERROR: ("#D93025", "#FF9B93", "#7A1610"),
    PAUSED: ("#3B6FE0", "#A8C2FF", "#1B3A85"),
    IDLE: ("#5B6577", "#A9B4C8", "#2B3240"),
}


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(c1: str, c2: str, t: float) -> str:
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
        self._last_tick = 0.0
        self._drag: dict | None = None
        self._pos: tuple[int, int] | None = None
        self._close_box: tuple[float, float, float] | None = None
        self._menu = None
        self._level_target = 0.0
        self._level = 0.0
        self._bars = [0.0] * 5
        self._col = [float(v) for v in _rgb(_COLORS[IDLE][0])]  # رنگ نرم‌شده بین حالت‌ها
        self._img_item = None
        self._photo = None
        self._bg = None
        self._bg_time = 0.0
        if self.enabled:
            self._build()

    # ------------------------------------------------------------------ ساخت
    @staticmethod
    def _enable_dpi_awareness() -> None:
        if not hasattr(ctypes, "windll"):
            return
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                pass

    def _load_pos(self):
        if not self.pos_file:
            return None
        try:
            data = json.loads(Path(self.pos_file).read_text(encoding="utf-8"))
            return int(data["x"]), int(data["y"])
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

        canvas = tk.Canvas(root, width=size, height=size, bg=_CHROMA,
                           highlightthickness=0, bd=0, relief="flat")
        canvas.pack()
        for w in (canvas, root):
            w.bind("<ButtonPress-1>", self._on_press)
            w.bind("<B1-Motion>", self._on_motion)
            w.bind("<ButtonRelease-1>", self._on_release)
            w.bind("<ButtonPress-3>", self._show_menu)
        self._menu = None
        self.root = root
        self.canvas = canvas
        self._state = IDLE

    def _in_close(self, event) -> bool:
        r = self._close_box
        if r is None or self.root is None:
            return False
        x = getattr(event, "x", None)
        y = getattr(event, "y", None)
        if x is None:
            x = getattr(event, "x_root", 0) - self.root.winfo_rootx()
            y = getattr(event, "y_root", 0) - self.root.winfo_rooty()
        cx, cy, rad = r
        return (x - cx) ** 2 + (y - cy) ** 2 <= rad * rad

    # --------------------------------------------------- کلیک و کشیدن
    def _on_press(self, event) -> None:
        if self.root is None:
            return
        if self._in_close(event):
            self._drag = {"close": True}
            return
        self._drag = {
            "sx": event.x_root, "sy": event.y_root,
            "wx": self.root.winfo_x(), "wy": self.root.winfo_y(),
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
            if self._in_close(event):
                self._menu_quit()
            return
        if d["moved"]:
            try:
                self.root.update_idletasks()
            except Exception:
                pass
            self._save_pos(self.root.winfo_x(), self.root.winfo_y())
            return
        # کلیک کوتاه روی گوی
        if self.on_toggle is not None:
            try:
                self.on_toggle()
            except Exception:
                pass

    def _show_menu(self, event=None) -> None:
        if self.root is None:
            return
        try:
            if self._menu is not None:
                self._menu.destroy()
            menu = tk.Menu(self.root, tearoff=0)
            menu.add_command(label="شروع / توقف ضبط", command=self._menu_toggle)
            menu.add_command(label="مکث / ادامه", command=self._menu_pause)
            menu.add_separator()
            menu.add_command(label="خروج از سعید", command=self._menu_quit)
            self._menu = menu
            menu.tk_popup(
                event.x_root if event is not None else self.root.winfo_x() + self.size,
                event.y_root if event is not None else self.root.winfo_y() + self.size,
            )
        except Exception:
            pass

    def _menu_toggle(self) -> None:
        if self.on_toggle is not None:
            try:
                self.on_toggle()
            except Exception:
                pass

    def _menu_pause(self) -> None:
        cb = getattr(self, "on_pause", None) or self.on_toggle
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def _menu_quit(self) -> None:
        if self.on_quit is not None:
            try:
                self.on_quit()
            except Exception:
                pass

    def move_to(self, x: int, y: int, save: bool = True) -> None:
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
        try:
            v = float(level)
        except Exception:
            return
        if v != v:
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

    # ------------------------------------------------------------ حلقهٔ رسم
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
            # ~۳۳ فریم بر ثانیه
            if now - self._last_tick < 0.03:
                return
            self._last_tick = now
            self._draw(state, now)
            self.root.update_idletasks()
            self.root.update()
        except Exception:
            self.enabled = False

    def _draw(self, state: str, now: float) -> None:
        c = self.canvas
        if c is None:
            return
        elapsed = now - self._state_since
        with self._lock:
            target = self._level_target if state == RECORDING else 0.0
        # بالا رفتن سریع، پایین آمدن نرم
        k = 0.55 if target > self._level else 0.22
        self._level += (target - self._level) * k
        level = max(0.0, min(1.0, self._level))

        # میله‌های اکولایزر: هر کدام با وزن و نرمی خودش
        weights = (0.55, 0.82, 1.0, 0.82, 0.55)
        for i, w in enumerate(weights):
            osc = 0.10 * math.sin(elapsed * 9.0 + i * 1.3) if state == RECORDING else 0.0
            bt = max(0.0, min(1.0, level * w + osc * (0.3 + 0.7 * level) * w)) if state == RECORDING else 0.0
            kk = 0.65 if bt > self._bars[i] else 0.25
            self._bars[i] += (bt - self._bars[i]) * kk

        # رنگ نرم بین حالت‌ها
        tgt = _rgb(_COLORS.get(state, _COLORS[RECORDING])[0])
        for i in range(3):
            self._col[i] += (tgt[i] - self._col[i]) * 0.25
        main = tuple(int(round(min(255, max(0, v)))) for v in self._col)

        try:
            import PIL  # noqa: F401
            from PIL import ImageTk  # noqa: F401
            self._draw_pil(state, level, elapsed, now, main)
            return
        except Exception:
            pass

        # پشتیبان: رسم سادهٔ tkinter
        c.delete("all")
        self._img_item = None
        self._draw_canvas(state, level, elapsed, now)
        self._draw_close(c, self.size)

    # ------------------------------------------------ شیشهٔ مایع (Pillow)
    def _grab_background(self, now: float) -> None:
        if self.root is None:
            return
        if self._bg is not None and now - self._bg_time < 1.0:
            return
        self._bg_time = now
        try:
            from PIL import ImageGrab
            x = self.root.winfo_rootx()
            y = self.root.winfo_rooty()
            s = self.size
            self._bg = ImageGrab.grab(bbox=(x, y, x + s, y + s)).convert("RGB")
        except Exception:
            self._bg = None

    def _render_glass(self, state: str, level: float, elapsed: float, main: tuple[int, int, int]):
        import numpy as np
        from PIL import Image, ImageDraw, ImageFilter

        s = self.size
        ss = 2
        W = s * ss
        cx = cy = W / 2.0
        R = 29.0 * ss  # شعاع گوی
        cxp, cyp = s / 2.0, s / 2.0
        Rp = R / ss

        # شبکهٔ مختصات (یک بار ساخته و کش می‌شود)
        grid = getattr(self, "_grid", None)
        if grid is None or grid[0].shape[0] != W:
            yy, xx = np.mgrid[0:W, 0:W].astype(np.float32)
            grid = (yy, xx)
            self._grid = grid
        yy, xx = grid
        nx = (xx - cx) / R
        ny = (yy - cy) / R
        rr = np.sqrt(nx * nx + ny * ny)

        light = tuple(min(255, int(c + (255 - c) * 0.70)) for c in main)
        dark = tuple(int(c * 0.62) for c in main)
        mcol = np.array(main, dtype=np.float32)
        lcol = np.array(light, dtype=np.float32)
        dcol = np.array(dark, dtype=np.float32)

        # ---------- لایه‌ها روی RGBA (بدون سایهٔ مشکی: شفافیت رنگی پنجره اجازه نمی‌دهد) ----------
        out = Image.new("RGBA", (W, W), (0, 0, 0, 0))

        # ۲) هالهٔ رنگی دور گوی (با صدا بزرگ‌تر و پررنگ‌تر)
        if state == RECORDING:
            glow_a = 70 + level * 130
            glow_pad = (2.0 + level * 5.0) * ss
        elif state == IDLE:
            breathe = 0.5 + 0.5 * math.sin(elapsed * 1.8)
            glow_a = 28 + 16 * breathe
            glow_pad = (1.5 + 1.5 * breathe) * ss
        else:
            glow_a = 70
            glow_pad = 3.0 * ss
        gl = Image.new("L", (W, W), 0)
        ImageDraw.Draw(gl).ellipse(
            (cx - R - glow_pad, cy - R - glow_pad, cx + R + glow_pad, cy + R + glow_pad),
            fill=int(min(255, glow_a)))
        gl = gl.filter(ImageFilter.GaussianBlur(2.6 * ss))
        # هالهٔ رنگی نیمه‌شفاف (روی شفافیت رنگی پنجره، رنگ‌های نزدیک به هم محو می‌شوند)
        glow = Image.new("RGBA", (W, W), light + (0,))
        glow.putalpha(gl)
        out = Image.alpha_composite(out, glow)

        # ۳) بدنهٔ گوی: گرادیان حجم‌دار با لبهٔ نرم
        # جهت نور از بالا-چپ
        lit = 0.5 - 0.5 * (nx * 0.55 + ny * 0.75)  # 1 در بالا-چپ، 0 در پایین-راست
        lit = np.clip(lit, 0.0, 1.0) ** 1.1
        rgb = dcol[None, None, :] * (1 - lit[..., None]) + mcol[None, None, :] * lit[..., None]
        # سایهٔ داخلی ملایم نزدیک لبهٔ پایین-راست
        edge = np.clip((rr - 0.78) / 0.22, 0, 1) * np.clip(0.5 + 0.5 * (nx * 0.45 + ny * 0.75), 0, 1)
        rgb = rgb * (1 - 0.22 * edge[..., None])
        # رینگ نور داخلی در بالا-چپ
        rim = np.exp(-((rr - 0.93) ** 2) / 0.0018) * np.clip(0.55 - 0.5 * (nx * 0.5 + ny * 0.8), 0, 1)
        rgb = rgb + lcol[None, None, :] * rim[..., None] * 0.55
        # هایلایت براق نرم بالا-چپ
        ux = (nx + 0.34) / 0.46
        vy = (ny + 0.50) / 0.26
        gloss = np.clip(1.0 - (ux * ux + vy * vy), 0, 1) ** 1.8
        rgb = rgb + lcol[None, None, :] * gloss[..., None] * 0.5
        # نقطهٔ برق کوچک
        sx = (nx + 0.50) / 0.10
        sy = (ny + 0.56) / 0.07
        spark = np.clip(1.0 - (sx * sx + sy * sy), 0, 1) ** 1.5
        rgb = rgb + 255.0 * spark[..., None] * 0.55

        alpha = np.clip((1.0 - rr) / 0.035, 0.0, 1.0)
        # نگه‌داشتن لبهٔ صاف: aa
        rgba = np.dstack([
            np.clip(rgb[..., 0], 0, 255), np.clip(rgb[..., 1], 0, 255),
            np.clip(rgb[..., 2], 0, 255), alpha * 255.0,
        ]).astype(np.uint8)
        orb = Image.fromarray(rgba, "RGBA")
        out = Image.alpha_composite(out, orb)

        # ۴) بازتاب شیشه‌ای: تصویر مات‌شدهٔ پس‌زمینه فقط داخل نیمهٔ بالایی گوی
        if self._bg is not None and state in (IDLE, RECORDING, TRANSCRIBING, PAUSED):
            try:
                Wp = W
                bg = self._bg.resize((Wp, Wp), Image.BICUBIC).filter(ImageFilter.GaussianBlur(2.0 * ss))
                arr = np.asarray(bg, dtype=np.float32)
                m = np.clip((0.93 - rr) / 0.05, 0, 1) * np.clip((-ny + 0.15) / 0.45, 0, 1)  # نیمهٔ بالا
                m = m * 0.22
                glass = np.dstack([
                    np.clip(arr[..., 0], 0, 255), np.clip(arr[..., 1], 0, 255),
                    np.clip(arr[..., 2], 0, 255), np.clip(m * 255.0, 0, 255),
                ]).astype(np.uint8)
                out = Image.alpha_composite(out, Image.fromarray(glass, "RGBA"))
            except Exception:
                pass

        # ۵) آیکون‌ها با تصویر بزرگ‌تر (ss) و سپس کوچک‌سازی → لبه‌های نرم
        draw = ImageDraw.Draw(out, "RGBA")
        white = (255, 255, 255, 255)
        soft = (255, 255, 255, 150)

        if state == RECORDING:
            # ۵ میلهٔ گرد مثل اکولایزر گوگل
            bw = 2.6 * ss
            gap = 8.6 * ss
            for i, b in enumerate(self._bars):
                bx = cx + (i - 2) * gap
                half = (2.4 + b * 16.0) * ss
                draw.rounded_rectangle((bx - bw, cy - half, bx + bw, cy + half),
                                       radius=bw, fill=white)
        elif state == TRANSCRIBING:
            # کمان چرخان نرم + سه نقطه
            rad = 15.5 * ss
            start = (elapsed * 300.0) % 360.0
            # کمان با سگمنت‌های گرد (fade تدریجی)
            for d in range(0, 120, 3):
                a = math.radians(start + d)
                px = cx + math.cos(a) * rad
                py = cy + math.sin(a) * rad
                al = int(60 + 195 * (d / 120.0))
                r = (1.9 + 0.7 * (d / 120.0)) * ss * 0.85
                draw.ellipse((px - r, py - r, px + r, py + r), fill=(255, 255, 255, al))
            for i in range(3):
                bx = cx + (i - 1) * 7.0 * ss
                by = cy + (0.5 + math.sin(elapsed * 5.0 + i * 1.1) * 1.4) * ss
                br = 2.1 * ss
                draw.ellipse((bx - br, by - br, bx + br, by + br), fill=white)
        elif state == DONE:
            # تیک سفید نرم
            pts = [(cx - 12 * ss, cy + 1 * ss), (cx - 4 * ss, cy + 9 * ss), (cx + 12 * ss, cy - 9 * ss)]
            draw.line(pts, fill=white, width=int(4.6 * ss), joint="curve")
            for p in pts:
                r = 2.6 * ss
                draw.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=white)
        elif state == ERROR:
            draw.rounded_rectangle((cx - 2.4 * ss, cy - 13 * ss, cx + 2.4 * ss, cy + 2 * ss),
                                   radius=2.4 * ss, fill=white)
            r = 3.1 * ss
            draw.ellipse((cx - r, cy + 6.2 * ss, cx + r, cy + 12.4 * ss), fill=white)
        elif state == PAUSED:
            for sx in (-6.6, 6.6):
                draw.rounded_rectangle((cx + sx * ss - 3.4 * ss, cy - 12 * ss,
                                        cx + sx * ss + 3.4 * ss, cy + 12 * ss),
                                       radius=3.4 * ss, fill=white)
        elif state == IDLE:
            # میکروفن سفید نرم
            sc = ss
            # کپسول
            draw.rounded_rectangle((cx - 4.6 * sc, cy - 14.5 * sc, cx + 4.6 * sc, cy - 0.5 * sc),
                                   radius=4.6 * sc, fill=white)
            # کمان نگه‌دارنده
            draw.arc((cx - 9.6 * sc, cy - 9.0 * sc, cx + 9.6 * sc, cy + 6.0 * sc),
                     start=0, end=180, fill=white, width=int(2.3 * sc))
            draw.rounded_rectangle((cx - 1.15 * sc, cy + 5.0 * sc, cx + 1.15 * sc, cy + 11.5 * sc),
                                   radius=1.1 * sc, fill=white)
            draw.rounded_rectangle((cx - 5.6 * sc, cy + 10.6 * sc, cx + 5.6 * sc, cy + 13.0 * sc),
                                   radius=1.2 * sc, fill=white)

        # ۶) دکمهٔ ✕ (گوشهٔ بالا-راست، در مختصات اندازهٔ نهایی)
        bx, by, br = (s - 15.0) * ss, 15.0 * ss, 9.6 * ss
        self._close_box = (s - 15.0, 15.0, 12.0)
        draw.ellipse((bx - br, by - br, bx + br, by + br), fill=(28, 32, 42, 200),
                     outline=(255, 255, 255, 110), width=max(1, int(1.0 * ss)))
        dd = 3.3 * ss
        draw.line((bx - dd, by - dd, bx + dd, by + dd), fill=(255, 255, 255, 240), width=int(1.9 * ss))
        draw.line((bx - dd, by + dd, bx + dd, by - dd), fill=(255, 255, 255, 240), width=int(1.9 * ss))

        return out.resize((s, s), Image.LANCZOS)

    def _draw_pil(self, state: str, level: float, elapsed: float, now: float, main) -> None:
        from PIL import ImageTk

        self._grab_background(now)
        img = self._render_glass(state, level, elapsed, main)
        self._photo = ImageTk.PhotoImage(img)
        if self._img_item is None:
            self.canvas.delete("all")
            self._img_item = self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
        else:
            self.canvas.itemconfig(self._img_item, image=self._photo)

    # -------------------------------------------------- پشتیبان: رسم tkinter
    def _draw_canvas(self, state: str, level: float, elapsed: float, now: float) -> None:
        c = self.canvas
        size = self.size
        cx = cy = size / 2.0
        main, light, dark = _COLORS.get(state, _COLORS[RECORDING])
        R = 27.0
        c.create_oval(cx - R - 2, cy - R - 2, cx + R + 2, cy + R + 2, fill=dark, outline=dark)
        c.create_oval(cx - R, cy - R, cx + R, cy + R, fill=main, outline=main)
        c.create_oval(cx - R + 3, cy - R + 3, cx + R - 3, cy + R - 3,
                      fill=_mix(main, light, 0.18), outline="")
        c.create_oval(cx - R * 0.6, cy - R * 0.75, cx - R * 0.05, cy - R * 0.32,
                      fill=_mix(main, light, 0.38), outline="")
        if state == RECORDING:
            for i, b in enumerate(self._bars):
                bx = cx + (i - 2) * 8.6
                half = 2.4 + b * 16.0
                c.create_line(bx, cy - half, bx, cy + half, fill="white", width=5.2, capstyle="round")
        elif state == TRANSCRIBING:
            a = (elapsed * 300.0) % 360.0
            c.create_oval(cx - 15, cy - 15, cx + 15, cy + 15, outline=_mix(dark, main, 0.4), width=3)
            c.create_arc(cx - 15, cy - 15, cx + 15, cy + 15, start=a, extent=110,
                         style="arc", outline="white", width=3)
        elif state == DONE:
            c.create_line(cx - 11, cy + 1, cx - 3, cy + 9, cx + 12, cy - 9,
                          fill="white", width=4.6, capstyle="round", joinstyle="round")
        elif state == ERROR:
            c.create_line(cx, cy - 12, cx, cy + 2, fill="white", width=4.6, capstyle="round")
            c.create_oval(cx - 3, cy + 6, cx + 3, cy + 12, fill="white", outline="white")
        elif state == PAUSED:
            for sx in (-6.6, 6.6):
                c.create_line(cx + sx, cy - 11, cx + sx, cy + 11, fill="white", width=6.8, capstyle="round")
        else:
            c.create_oval(cx - 4.4, cy - 14, cx + 4.4, cy - 1, fill="white", outline="white")
            c.create_arc(cx - 9.2, cy - 9, cx + 9.2, cy + 6, start=180, extent=180,
                         style="arc", outline="white", width=2.3)
            c.create_line(cx, cy + 6, cx, cy + 11, fill="white", width=2.3)
            c.create_line(cx - 5, cy + 11, cx + 5, cy + 11, fill="white", width=2.3)

    def _draw_close(self, c, size: int) -> None:
        bx, by, r = size - 15.0, 15.0, 9.6
        self._close_box = (bx, by, 12.0)
        c.create_oval(bx - r, by - r, bx + r, by + r, fill="#1C202A", outline="#9AA4B2", width=1)
        d = 3.3
        c.create_line(bx - d, by - d, bx + d, by + d, fill="white", width=1.9, capstyle="round")
        c.create_line(bx - d, by + d, bx + d, by - d, fill="white", width=1.9, capstyle="round")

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
