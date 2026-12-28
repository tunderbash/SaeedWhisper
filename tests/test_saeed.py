"""تست‌های منطقی سعید — بدون نیاز به میکروفن، کلیدبورد واقعی یا مدل واقعی.

اجرا: python tests/test_saeed.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import saeed  # noqa: E402


class FakeKeyboard:
    def __init__(self):
        self.pressed: set[str] = set()
        self.events = []
        self.hooks = []

    def is_pressed(self, name):
        return name in self.pressed

    def hook(self, fn):
        self.hooks.append(fn)

    def unhook(self, fn):
        if fn in self.hooks:
            self.hooks.remove(fn)

    def send(self, combo):
        self.events.append(("send", combo))

    def emit(self, name, event_type):
        ev = types.SimpleNamespace(name=name, event_type=event_type)
        for fn in list(self.hooks):
            fn(ev)


class FakeRecorder:
    samplerate = saeed.SAMPLE_RATE

    def __init__(self, duration=1.0, fail_start=False):
        self.duration = duration
        self.fail_start = fail_start
        self.started = 0
        self.stopped = 0
        self.capped = False
        self._recording = False

    @property
    def is_recording(self):
        return self._recording

    def start(self):
        if self.fail_start:
            raise RuntimeError("no mic")
        self.started += 1
        self._recording = True

    def stop(self):
        self.stopped += 1
        self._recording = False
        n = int(self.samplerate * self.duration)
        t = np.arange(n, dtype=np.float32) / self.samplerate
        return 0.1 * np.sin(2 * np.pi * 220 * t), self.duration


class HotkeyListenerTests(unittest.TestCase):
    def make(self, hotkey="ctrl+space", toggle=False):
        kb = FakeKeyboard()
        log = []
        press, release = [], []
        listener = saeed.HotkeyListener(
            hotkey,
            on_press=lambda: press.append(1),
            on_release=lambda: release.append(1),
            toggle=toggle,
            kb=kb,
            log=log.append,
        )
        return kb, listener, press, release

    def test_single_key_hotkey(self):
        kb, listener, press, release = self.make("right ctrl")
        self.assertEqual((listener.modifiers, listener.trigger), ([], "right ctrl"))
        listener.start()
        kb.emit("right ctrl", "down")
        self.assertEqual(press, [1])
        kb.emit("right ctrl", "up")
        self.assertEqual(release, [1])

    def test_normalize_text(self):
        self.assertEqual(saeed.clean_text("علي  كتاب ي ۱۲۳"), "علی کتاب ی 123")
        self.assertEqual(saeed.clean_text("سلام\u200c  دنیا"), "سلام\u200cدنیا")
        self.assertEqual(saeed.clean_text("خوبي !"), "خوبی!")

    def test_parse_hotkey(self):
        self.assertEqual(saeed.parse_hotkey("Ctrl + Space"), ["ctrl", "space"])
        self.assertEqual(saeed.parse_hotkey("WIN+F9"), ["windows", "f9"])
        self.assertEqual(saeed.split_hotkey(["ctrl", "alt", "space"]), (["ctrl", "alt"], "space"))
        with self.assertRaises(ValueError):
            saeed.split_hotkey(["ctrl", "alt"])
        with self.assertRaises(ValueError):
            saeed.parse_hotkey("")

    def test_hold_mode_without_modifier_does_nothing(self):
        kb, listener, press, release = self.make()
        listener.start()
        kb.emit("f9", "down")
        self.assertEqual((press, release), ([], []))

    def test_hold_mode_press_release(self):
        kb, listener, press, release = self.make("ctrl+space")
        listener.start()
        kb.pressed = {"ctrl"}
        kb.emit("space", "down")
        self.assertEqual(press, [1])
        kb.emit("space", "down")  # تکرار خودکار کیبورد
        self.assertEqual(press, [1])
        kb.emit("space", "up")
        self.assertEqual(release, [1])
        kb.emit("space", "up")  # رها شدن تکراری
        self.assertEqual(release, [1])

    def test_hold_mode_requires_all_modifiers(self):
        kb, listener, press, release = self.make("ctrl+alt+space")
        listener.start()
        kb.pressed = {"ctrl"}
        kb.emit("space", "down")
        kb.emit("space", "up")
        self.assertEqual((press, release), ([], []))
        kb.pressed = {"ctrl", "alt"}
        kb.emit("space", "down")
        kb.emit("space", "up")
        self.assertEqual((press, release), ([1], [1]))

    def test_toggle_mode(self):
        kb, listener, press, release = self.make("f9", toggle=True)
        listener.start()
        kb.pressed = set()
        kb.emit("f9", "down")
        kb.emit("f9", "up")
        self.assertEqual((press, release), ([1], []))
        kb.emit("f9", "down")
        kb.emit("f9", "up")
        self.assertEqual((press, release), ([1], [1]))

    def test_stop_unhooks(self):
        kb, listener, press, release = self.make()
        listener.start()
        listener.stop()
        kb.pressed = {"ctrl"}
        kb.emit("space", "down")
        self.assertEqual(press, [])


class TextAndHistoryTests(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(saeed.clean_text("  سلام   دنیا \n\n خوبی؟ \r\n"), "سلام دنیا\nخوبی؟")
        self.assertEqual(saeed.clean_text(None), "")
        self.assertEqual(saeed.clean_text("   "), "")

    def test_has_persian(self):
        self.assertTrue(saeed.has_persian("سلام CRM"))
        self.assertFalse(saeed.has_persian("hello world"))
        self.assertFalse(saeed.has_persian(""))

    def test_transcribe_fallback_persian_keeps_first(self):
        calls = []

        def fake(wav, lang):
            calls.append(lang)
            return "سلام دنیا"

        self.assertEqual(saeed.transcribe_with_fallback(fake, "x.wav", "fa"), "سلام دنیا")
        self.assertEqual(calls, ["fa"])

    def test_transcribe_fallback_non_persian_retries_auto(self):
        calls = []

        def fake(wav, lang):
            calls.append(lang)
            return "hello world" if lang == "fa" else "Hello, world! سلام"

        self.assertEqual(saeed.transcribe_with_fallback(fake, "x.wav", "fa"), "Hello, world! سلام")
        self.assertEqual(calls, ["fa", None])

    def test_transcribe_fallback_auto_persian_first(self):
        calls = []

        def fake(wav, lang):
            calls.append(lang)
            return "سلام دنیا" if lang == "fa" else "hello"

        # در حالت auto اول فارسی امتحان می‌شود و اگر فارسی بود همان کافی است
        self.assertEqual(saeed.transcribe_with_fallback(fake, "x.wav", "auto"), "سلام دنیا")
        self.assertEqual(calls, ["fa"])

    def test_transcribe_fallback_auto_falls_back_to_english(self):
        calls = []

        def fake(wav, lang):
            calls.append(lang)
            return "hello" if lang is None else "Hello, world!"

        self.assertEqual(saeed.transcribe_with_fallback(fake, "x.wav", "auto"), "hello")
        self.assertEqual(calls, ["fa", None])

    def test_make_transcriber_uses_vad_only_when_available(self):
        seen = {}

        class FakeModel:
            def transcribe(self, path, **kwargs):
                seen.update(kwargs)
                seg = types.SimpleNamespace(text=" سلام ")
                return [seg], None

        with mock.patch.object(saeed, "vad_available", return_value=False):
            text = saeed.make_transcriber(FakeModel(), "fa")("a.wav")
        self.assertEqual(text, "سلام")
        self.assertIs(seen["vad_filter"], False)
        self.assertEqual(seen["language"], "fa")

        with mock.patch.object(saeed, "vad_available", return_value=True):
            saeed.make_transcriber(FakeModel(), "fa")("a.wav")
        self.assertIs(seen["vad_filter"], True)

    def test_vad_available_false_on_python_315_without_onnxruntime(self):
        import importlib.util

        expected = importlib.util.find_spec("onnxruntime") is not None
        self.assertEqual(saeed.vad_available(), expected)

    def test_history_roundtrip_and_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "history.json"
            self.assertEqual(saeed.load_history(path), [])
            for i in range(5):
                items = saeed.append_history(f"متن {i}", path, limit=3)
            self.assertEqual([x["text"] for x in items], ["متن 4", "متن 3", "متن 2"])
            self.assertEqual(len(saeed.load_history(path)), 3)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("time", data[0])
            saeed.append_history("   ", path)
            self.assertEqual(len(saeed.load_history(path)), 3)
            path.write_text("{bad json", encoding="utf-8")
            self.assertEqual(saeed.load_history(path), [])

    def test_config_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = saeed.load_config(path)
            self.assertEqual(cfg["hotkey"], "right ctrl")
            self.assertEqual(cfg["language"], "auto")
            cfg["hotkey"] = "f9"
            saeed.save_config(cfg, path)
            self.assertEqual(saeed.load_config(path)["hotkey"], "f9")
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(saeed.load_config(path)["hotkey"], "right ctrl")

    def test_write_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.wav"
            audio = np.array([-1.0, 0.0, 1.0], dtype=np.float32)
            saeed.write_wav(path, audio, 16000)
            with wave.open(str(path), "rb") as w:
                self.assertEqual(w.getnchannels(), 1)
                self.assertEqual(w.getsampwidth(), 2)
                self.assertEqual(w.getframerate(), 16000)
                self.assertEqual(w.getnframes(), 3)


class RecorderTests(unittest.TestCase):
    def test_callback_accumulates_and_caps(self):
        rec = saeed.Recorder(samplerate=100, max_seconds=0.05, log=lambda m: None)
        rec._stream = object()  # شبیه‌سازی شروع ضبط
        status = types.SimpleNamespace()
        rec._callback(np.ones((3, 1), dtype=np.float32), 3, None, status)
        rec._callback(np.ones((3, 1), dtype=np.float32), 3, None, status)
        self.assertEqual(rec._count, 5)
        self.assertTrue(rec.capped)
        self.assertFalse(saeed.Recorder(samplerate=100, max_seconds=1, log=lambda m: None).capped)

    def test_callback_ignores_when_not_recording(self):
        rec = saeed.Recorder(samplerate=100, log=lambda m: None)
        rec._callback(np.ones((3, 1), dtype=np.float32), 3, None, types.SimpleNamespace())
        self.assertEqual(rec._count, 0)
        self.assertEqual(rec._frames, [])


class SaeedFlowTests(unittest.TestCase):
    def make_app(self, rec=None, transcribe=None, paste=None):
        log = []
        app = saeed.Saeed(
            recorder=rec or FakeRecorder(),
            transcribe=transcribe or (lambda p: "سلام دنیا"),
            paste=paste,
            history_file=self.tmp / "history.json",
            use_beep=False,
            log=log.append,
        )
        return app, log

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_full_flow_pastes_and_saves_history(self):
        rec = FakeRecorder()
        pasted = []
        app, log = self.make_app(rec=rec, paste=lambda t: pasted.append(t) or True)
        app.start_recording()
        self.assertTrue(app.is_recording)
        app.stop_recording()
        app.wait(5)
        self.assertFalse(app.is_recording)
        self.assertEqual(pasted, ["سلام دنیا"])
        self.assertEqual(rec.started, 1)
        self.assertEqual(rec.stopped, 1)
        history = saeed.load_history(self.tmp / "history.json")
        self.assertEqual(history[0]["text"], "سلام دنیا")

    def test_short_recording_is_ignored(self):
        rec = FakeRecorder(duration=0.1)
        transcribe = mock.Mock(return_value="x")
        app, log = self.make_app(rec=rec, transcribe=transcribe)
        app.start_recording()
        app.stop_recording()
        app.wait(5)
        transcribe.assert_not_called()
        self.assertTrue(any("کوتاه" in m for m in log))

    def test_empty_transcript_does_not_paste(self):
        pasted = []
        app, log = self.make_app(transcribe=lambda p: "   ", paste=lambda t: pasted.append(t))
        app.start_recording()
        app.stop_recording()
        app.wait(5)
        self.assertEqual(pasted, [])
        self.assertFalse((self.tmp / "history.json").exists())

    def test_start_error_is_reported_and_releases_state(self):
        rec = FakeRecorder(fail_start=True)
        app, log = self.make_app(rec=rec)
        app.start_recording()
        self.assertFalse(app.is_recording)
        self.assertTrue(any("خطا" in m for m in log))

    def test_transcribe_error_is_caught(self):
        def boom(path):
            raise RuntimeError("model broke")

        app, log = self.make_app(transcribe=boom)
        app.start_recording()
        app.stop_recording()
        app.wait(5)
        self.assertTrue(any("model broke" in m for m in log))

    def test_no_paste_mode_still_saves_history(self):
        pasted = []
        app, log = self.make_app(paste=lambda t: pasted.append(t))
        app.use_paste = False
        app.start_recording()
        app.stop_recording()
        app.wait(5)
        self.assertEqual(pasted, [])
        self.assertEqual(saeed.load_history(self.tmp / "history.json")[0]["text"], "سلام دنیا")

    def test_double_start_ignored(self):
        rec = FakeRecorder()
        app, log = self.make_app(rec=rec)
        app.start_recording()
        app.start_recording()
        self.assertEqual(rec.started, 1)
        app.stop_recording()
        app.wait(5)

    def test_pause_blocks_recording_and_resume_restores(self):
        rec = FakeRecorder()
        app, log = self.make_app(rec=rec)
        app.toggle_pause()
        self.assertTrue(app.is_paused)
        app.start_recording()
        self.assertFalse(app.is_recording)
        self.assertEqual(rec.started, 0)
        app.toggle_pause()
        self.assertFalse(app.is_paused)
        app.start_recording()
        self.assertTrue(app.is_recording)
        app.stop_recording()
        app.wait(5)

    def test_pause_while_recording_stops_it_first(self):
        rec = FakeRecorder()
        app, log = self.make_app(rec=rec)
        app.start_recording()
        app.toggle_pause()
        self.assertTrue(app.is_paused)
        self.assertFalse(app.is_recording)
        self.assertEqual(rec.stopped, 1)
        app.wait(5)
        # بعد از مکث هم نمی‌شود ضبط جدید شروع کرد
        app.start_recording()
        self.assertEqual(rec.started, 1)

    def test_pause_keeps_overlay_on_paused_state(self):
        class FakeOverlay:
            def __init__(self):
                self.states = []

            def set_state(self, state, hold=0.0):
                self.states.append(state)

        ov = FakeOverlay()
        app = saeed.Saeed(recorder=FakeRecorder(), transcribe=lambda p: "x", paste=None,
                          history_file=self.tmp / "h.json", use_beep=False, log=lambda m: None,
                          overlay=ov)
        app.start_recording()
        app.toggle_pause()
        app.wait(5)
        app.start_recording()  # در مکث نباید وضعیت آیکون عوض شود
        self.assertEqual(ov.states[-1], "paused")
        app.toggle_pause()
        self.assertEqual(ov.states[-1], "idle")

    def test_right_ctrl_uses_exact_side_name_not_left_scan_code(self):
        kb = FakeKeyboard()
        log = []
        listener = saeed.HotkeyListener("right ctrl", on_press=lambda: log.append("p"),
                                        on_release=lambda: log.append("r"), kb=kb, log=print)
        listener.start()
        # Left Ctrl نباید میان‌بر را فعال کند (اسکن‌کد مشترک ۲۹)
        kb.emit("left ctrl", "down")
        self.assertEqual(log, [])
        kb.emit("right ctrl", "down")
        self.assertEqual(log, ["p"])
        kb.emit("left ctrl", "up")
        self.assertEqual(log, ["p"])  # رها شدن Left Ctrl نباید ضبط را تمام کند
        kb.emit("right ctrl", "up")
        self.assertEqual(log, ["p", "r"])

    def test_right_ctrl_alt_name_variants(self):
        listener = saeed.HotkeyListener("right ctrl", on_press=lambda: None, on_release=lambda: None,
                                        kb=FakeKeyboard(), log=print)
        ev = types.SimpleNamespace(name="right control", event_type="down", scan_code=29)
        self.assertTrue(listener._is_trigger(ev))
        ev_left = types.SimpleNamespace(name="ctrl", event_type="down", scan_code=29)
        self.assertFalse(listener._is_trigger(ev_left))

    def test_hotkey_rebind_changes_trigger(self):
        kb = FakeKeyboard()
        app, _ = self.make_app()
        listener = saeed.HotkeyListener("right ctrl", on_press=app.start_recording,
                                        on_release=app.stop_recording, kb=kb, log=lambda m: None)
        listener.start()
        listener.rebind("f9")
        self.assertEqual(listener.trigger, "f9")
        kb.emit("right ctrl", "down")
        self.assertFalse(app.is_recording)
        kb.emit("f9", "down")
        self.assertTrue(app.is_recording)
        kb.emit("f9", "up")
        app.wait(5)

    def test_pause_toggle_binds_overlay_callback(self):
        calls = []

        class FakeOverlay:
            on_toggle = None

            def set_state(self, state, hold=0.0):
                calls.append(state)

        ov = FakeOverlay()
        app = saeed.Saeed(recorder=FakeRecorder(), transcribe=lambda p: "x", paste=None,
                          history_file=self.tmp / "h.json", use_beep=False, log=lambda m: None,
                          overlay=ov)
        ov.on_toggle = app.toggle_pause
        ov.on_toggle()
        self.assertTrue(app.is_paused)
        self.assertEqual(calls[-1], "paused")
        ov.on_toggle()
        self.assertFalse(app.is_paused)
        self.assertEqual(calls[-1], "idle")

    def test_paste_text_uses_clipboard_and_restores(self):
        kb = FakeKeyboard()
        clipboard = {"v": "قبلی"}

        class FakePyperclip:
            @staticmethod
            def paste():
                return clipboard["v"]

            @staticmethod
            def copy(value):
                if value == "متن تازه":
                    kb.events.append(("copy", value))
                clipboard["v"] = value

        fake_mod = types.SimpleNamespace(paste=FakePyperclip.paste, copy=FakePyperclip.copy)
        with mock.patch.dict(sys.modules, {"pyperclip": fake_mod}):
            ok = saeed.paste_text("متن تازه", kb=kb, restore_delay=0, log=lambda m: None)
        self.assertTrue(ok)
        self.assertIn(("copy", "متن تازه"), kb.events)
        self.assertIn(("send", "ctrl+v"), kb.events)
        self.assertEqual(clipboard["v"], "قبلی")
        self.assertLess(kb.events.index(("copy", "متن تازه")), kb.events.index(("send", "ctrl+v")))


class CliTests(unittest.TestCase):
    def test_parser_defaults(self):
        args = saeed.build_parser().parse_args([])
        self.assertIsNone(args.hotkey)
        self.assertFalse(args.toggle)
        self.assertFalse(args.list_devices)

    def test_parser_options(self):
        args = saeed.build_parser().parse_args(
            ["--hotkey", "f9", "--model", "base", "--toggle", "--language", "auto", "--history", "5"]
        )
        self.assertEqual((args.hotkey, args.model, args.toggle, args.language, args.history),
                         ("f9", "base", True, "auto", 5))

    def test_pause_hotkey_option_is_parsed(self):
        args = saeed.build_parser().parse_args(["--pause-hotkey", "f10"])
        self.assertEqual(args.pause_hotkey, "f10")

    def test_run_rejects_bad_hotkey_before_loading_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(saeed, "ensure_config", return_value=saeed.default_config()):
                with mock.patch.object(saeed, "load_model", side_effect=AssertionError("should not load")):
                    code = saeed.run(saeed.build_parser().parse_args(["--hotkey", "ctrl+alt"]))
        self.assertEqual(code, 2)

    def test_history_command_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(saeed, "load_history", return_value=[]):
                self.assertEqual(saeed.cmd_history(5), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
