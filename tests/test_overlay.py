# -*- coding: utf-8 -*-
"""تست آیکون دایره‌ای شناور — بدون نمایشگر هم بی‌صدا رد می‌شود."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import saeed_overlay as so  # noqa: E402


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.ov = so.SaeedOverlay()
        if not self.ov.enabled:
            self.skipTest("نمایشگر در دسترس نیست")

    def tearDown(self):
        try:
            self.ov.close()
        except Exception:
            pass

    def _pump(self, seconds: float):
        end = time.time() + seconds
        while time.time() < end:
            self.ov.tick()
            time.sleep(0.02)

    def test_idle_is_shown_as_static_icon(self):
        # آیکون همیشه روی صفحه است؛ در حالت عادی دایرهٔ خاکستری با میکروفن
        self.ov.tick()
        self.assertTrue(self.ov._shown)
        self.assertGreater(len(self.ov.canvas.find_all()), 0)

    def test_recording_shows_and_draws(self):
        self.ov.set_state(so.RECORDING)
        self._pump(0.25)
        self.assertTrue(self.ov._shown)
        self.assertGreater(len(self.ov.canvas.find_all()), 0)

    def test_transcribing_shows_spinner(self):
        self.ov.set_state(so.TRANSCRIBING)
        self._pump(0.2)
        self.assertTrue(self.ov._shown)
        self.assertGreater(len(self.ov.canvas.find_all()), 0)

    def test_done_shows_then_returns_to_idle_icon(self):
        self.ov.set_state(so.DONE, hold=0.15)
        self._pump(0.08)
        self.assertTrue(self.ov._shown)
        self._pump(0.3)
        # بعد از تیک سبز، آیکون به حالت عادی برمی‌گردد و مخفی نمی‌شود
        self.assertTrue(self.ov._shown)
        self.assertEqual(self.ov._current_state(time.monotonic()), so.IDLE)

    def test_error_shows_then_returns_to_idle_icon(self):
        self.ov.set_state(so.ERROR, hold=0.15)
        self._pump(0.08)
        self.assertTrue(self.ov._shown)
        self._pump(0.3)
        self.assertTrue(self.ov._shown)
        self.assertEqual(self.ov._current_state(time.monotonic()), so.IDLE)

    def test_idle_after_recording_keeps_icon(self):
        self.ov.set_state(so.RECORDING)
        self._pump(0.15)
        self.assertTrue(self.ov._shown)
        self.ov.set_state(so.IDLE)
        self.ov.tick()
        self.assertTrue(self.ov._shown)
        self.assertEqual(self.ov._current_state(time.monotonic()), so.IDLE)

    def test_window_is_topmost_borderless_and_round(self):
        self.ov.set_state(so.RECORDING)
        self._pump(0.2)
        self.assertTrue(bool(self.ov.root.overrideredirect()))
        self.assertTrue(bool(self.ov.root.attributes("-topmost")))
        x, y, w, h = (self.ov.root.winfo_rootx(), self.ov.root.winfo_rooty(),
                      self.ov.root.winfo_width(), self.ov.root.winfo_height())
        self.assertEqual((w, h), (self.ov.size, self.ov.size))
        self.assertGreater(x, 0)
        sw = self.ov.root.winfo_screenwidth()
        sh = self.ov.root.winfo_screenheight()
        self.assertLessEqual(x + w, sw)
        self.assertLessEqual(y + h, sh)

    def test_paused_shows_and_stays(self):
        self.ov.set_state(so.PAUSED)
        self._pump(0.25)
        self.assertTrue(self.ov._shown)
        self.assertGreater(len(self.ov.canvas.find_all()), 0)
        # بعد از چند ثانیه هم نباید خودش مخفی شود
        self._pump(0.3)
        self.assertTrue(self.ov._shown)

    def test_click_calls_toggle_callback(self):
        calls = []
        self.ov.on_toggle = lambda: calls.append(1)
        self.ov.set_state(so.PAUSED)
        self._pump(0.15)
        x, y = self.ov.root.winfo_rootx() + 40, self.ov.root.winfo_rooty() + 40
        ev = type("E", (), {"x_root": x, "y_root": y})()
        self.ov._on_press(ev)
        self.ov._on_release(ev)
        self.assertEqual(calls, [1])

    def test_drag_moves_window_and_saves_position(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pos = Path(tmp) / "pos.json"
            self.ov.close()
            self.ov = so.SaeedOverlay(pos_file=pos)
            self.ov.set_state(so.PAUSED)
            self._pump(0.15)
            x0, y0 = self.ov.root.winfo_rootx(), self.ov.root.winfo_rooty()
            ev0 = type("E", (), {"x_root": x0 + 40, "y_root": y0 + 40})()
            self.ov._on_press(ev0)
            ev1 = type("E", (), {"x_root": x0 + 40 + 60, "y_root": y0 + 40 - 80})()
            self.ov._on_motion(ev1)
            self.ov._on_release(ev1)
            x1, y1 = self.ov.root.winfo_rootx(), self.ov.root.winfo_rooty()
            self.assertEqual((x1 - x0, y1 - y0), (60, -80))
            saved = json.loads(pos.read_text(encoding="utf-8"))
            self.assertEqual((saved["x"], saved["y"]), (x1, y1))

            # دفعهٔ بعد از همان محل باز می‌شود (قبل از نمایش، geometry جای درست را دارد)
            x_before = x1
            self.ov.close()
            self.ov = so.SaeedOverlay(pos_file=pos)
            geo = self.ov.root.geometry()  # مثل "92x92+974+..."
            gx = int(geo.split("+")[1])
            self.assertEqual(gx, x_before)

    def test_drag_does_not_trigger_toggle(self):
        calls = []
        self.ov.on_toggle = lambda: calls.append(1)
        self.ov.set_state(so.PAUSED)
        self._pump(0.15)
        x0, y0 = self.ov.root.winfo_rootx(), self.ov.root.winfo_rooty()
        ev0 = type("E", (), {"x_root": x0 + 40, "y_root": y0 + 40})()
        self.ov._on_press(ev0)
        ev1 = type("E", (), {"x_root": x0 + 80, "y_root": y0 + 40})()
        self.ov._on_motion(ev1)
        self.ov._on_release(ev1)
        self.assertEqual(calls, [])

    def test_close_is_safe(self):
        self.ov.close()
        self.ov.close()  # دوباره هم خطا ندهد
        self.assertFalse(self.ov.enabled)


if __name__ == "__main__":
    unittest.main(verbosity=2)
