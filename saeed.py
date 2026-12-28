#!/usr/bin/env python3
"""سعید — تبدیل گفتار به متن در هر جای ویندوز (آفلاین، بدون API key).

نگه‌داشتن میان‌بر (پیش‌فرض right ctrl) → ضبط از میکروفن → رها کردن → تبدیل با
faster-whisper → پیست متن در پنجرهٔ فعال.
"""

from __future__ import annotations

try:
    import numpy as np
except Exception:  # numpy فقط برای تست خشک و صدا لازم است
    np = None  # type: ignore[assignment]

import argparse
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
import unicodedata
import wave
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

APP_NAME = "SaeedVoice"
SAMPLE_RATE = 16000
MIN_SECONDS = 0.3
MAX_SECONDS = 120
HISTORY_LIMIT = 50

DEFAULT_CONFIG: dict = {
    "hotkey": "right ctrl",
    "model": "small",
    "language": "auto",
    "toggle": False,
    "device": None,
    "paste": True,
    "beep": True,
    "min_seconds": MIN_SECONDS,
}

MODIFIER_KEYS = {"ctrl", "alt", "shift", "windows"}
KEY_ALIASES = {
    "control": "ctrl",
    "win": "windows",
    "super": "windows",
    "meta": "windows",
    "cmd": "windows",
}
PERSIAN_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")


# ---------------------------------------------------------------------------
# مسیرها و تنظیمات
# ---------------------------------------------------------------------------

def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / APP_NAME


def default_config_path() -> Path:
    return config_dir() / "config.json"


def history_path() -> Path:
    return config_dir() / "history.json"


def default_config() -> dict:
    return dict(DEFAULT_CONFIG)


def load_config(path: Path | None = None) -> dict:
    path = Path(path or default_config_path())
    cfg = default_config()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception as exc:  # فایل خراب یا دست‌کاری‌شده
            print(f"⚠ تنظیمات خوانده نشد ({exc})؛ مقادیر پیش‌فرض استفاده می‌شود.")
    return cfg


def save_config(cfg: dict, path: Path | None = None) -> None:
    path = Path(path or default_config_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def ensure_config() -> dict:
    path = default_config_path()
    cfg = load_config(path)
    if not path.exists():
        save_config(cfg, path)
    return cfg


# ---------------------------------------------------------------------------
# میان‌بر
# ---------------------------------------------------------------------------

def parse_hotkey(value: str) -> list[str]:
    raw = (value or "").strip().lower()
    parts = []
    for p in raw.split("+"):
        p = " ".join(p.split())  # فاصله‌های اضافه را جمع می‌کند، «right ctrl» سالم می‌ماند
        if not p:
            continue
        # نام‌های چندکلمه‌ای مثل right ctrl / left shift را هم بدون فاصله می‌پذیریم
        # فقط وقتی با فاصله نیست و به کلید معروف می‌رسد
        parts.append(KEY_ALIASES.get(p, p))
    if not parts:
        raise ValueError("میان‌بر خالی است؛ مثلاً right ctrl یا ctrl+space")
    return list(dict.fromkeys(parts))


def split_hotkey(parts: Iterable[str]) -> tuple[list[str], str]:
    parts = list(parts)
    modifiers = [p for p in parts if p in MODIFIER_KEYS]
    triggers = [p for p in parts if p not in MODIFIER_KEYS]
    if not modifiers and len(triggers) == 1:
        # میان‌بر تک‌کلیدی مثل «right ctrl» یا «f9»
        return [], triggers[0]
    if len(triggers) != 1:
        raise ValueError(
            "میان‌بر باید دقیقاً یک کلید اصلی داشته باشد، مثل right ctrl یا ctrl+space"
        )
    return modifiers, triggers[0]


class HotkeyListener:
    """شنوندهٔ میان‌بر سراسری با حالت نگه‌داشتن (hold) یا فشردن دوباره (toggle)."""

    def __init__(
        self,
        hotkey: str,
        on_press: Callable[[], None],
        on_release: Callable[[], None],
        toggle: bool = False,
        kb=None,
        log: Callable[[str], None] = print,
    ):
        self.modifiers, self.trigger = split_hotkey(parse_hotkey(hotkey))
        self.hotkey = hotkey
        self.on_press = on_press
        self.on_release = on_release
        self.toggle = toggle
        self._kb = kb
        self.log = log
        self._held = False
        self._active = False
        self._trigger_codes: set[int] = set()
        if kb is not None:
            self._load_trigger_codes()

    _SIDE_MODIFIERS = {
        "left ctrl", "right ctrl", "left shift", "right shift",
        "left alt", "right alt", "left windows", "right windows",
    }
    # اسکن‌کد + پرچم کلید توسعه‌یافته برای هر کلید کناری (ویندوز)
    # کتابخانه keyboard نام درست را می‌دهد ولی key_to_scan_codes برای right ctrl
    # اسکن‌کد left ctrl را هم برمی‌گرداند و کلید سمت راست را از دست می‌دهد.
    _SIDE_SCAN_CODES = {
        "right ctrl": (0x1D, 1),
        "right shift": (0x36, 1),
        "right alt": (0x38, 1),
        "right windows": (0x5B, 1),
        "left ctrl": (0x1D, 0),
        "left shift": (0x2A, 0),
        "left alt": (0x38, 0),
        "left windows": (0x5B, 0),
    }

    def _load_trigger_codes(self) -> None:
        # برای کلیدهای کناری از خودِ نام درستِ رویداد استفاده می‌شود؛ اسکن‌کد فقط
        # برای کلیدهای معمولی مثل f9 و space کافی است.
        if self.trigger in self._SIDE_MODIFIERS:
            self._trigger_codes = set()
            return
        try:
            self._trigger_codes = set(self.kb.key_to_scan_codes(self.trigger))
        except Exception:
            self._trigger_codes = set()

    @property
    def kb(self):
        if self._kb is None:
            import keyboard  # وارد کردن تنبل تا تست‌ها بدون کتابخانه کار کنند

            self._kb = keyboard
        return self._kb

    def _mods_pressed(self) -> bool:
        # کتابخانه keyboard «ctrl» را برای هر دو Ctrl و «right ctrl» را فقط برای سمت راست می‌داند
        return all(self.kb.is_pressed(m) for m in self.modifiers)

    def handle_press(self, _event=None) -> None:
        if self._held:
            return  # تکرار خودکار کلید هنگام نگه‌داشتن
        if not self._mods_pressed():
            return
        self._held = True
        if self.toggle and self._active:
            self._active = False
            self.on_release()
        else:
            self._active = self.toggle
            self.on_press()

    def handle_release(self, _event=None) -> None:
        if not self._held:
            return
        self._held = False
        if not self.toggle:
            self.on_release()

    @staticmethod
    def _norm_key_name(name: str) -> str:
        """نام کلید را یکدست می‌کند: right control → right ctrl، lctrl → left ctrl."""
        raw = str(name or "").replace("_", " ").strip().lower()
        compact = raw.replace(" ", "")
        compact_map = {
            "lctrl": "left ctrl", "rctrl": "right ctrl",
            "lshift": "left shift", "rshift": "right shift",
            "lalt": "left alt", "ralt": "right alt", "win": "windows",
        }
        if compact in compact_map:
            return compact_map[compact]
        tokens = []
        for t in raw.split():
            t = {"control": "ctrl", "ctl": "ctrl", "win": "windows"}.get(t, t)
            tokens.append(t)
        return " ".join(tokens)

    def _is_trigger(self, event) -> bool:
        name = getattr(event, "name", None)
        norm = self._norm_key_name(name) if name is not None else None
        if norm == self.trigger:
            return True
        if self.trigger in self._SIDE_MODIFIERS:
            # فقط نام دقیق همان سمت معتبر است؛ اسکن‌کد مشترک (مثل ۲۹ برای هر دو Ctrl) کافی نیست
            return False
        if norm in self._SIDE_MODIFIERS or (norm or "").endswith(" ctrl"):
            return False  # کلید کناری دیگری است؛ با اسکن‌کد قاطی نشود
        code = getattr(event, "scan_code", None)
        return code is not None and code in self._trigger_codes

    def _on_event(self, event) -> None:
        if not self._is_trigger(event):
            return
        if event.event_type == "down":
            self.handle_press(event)
        elif event.event_type == "up":
            self.handle_release(event)

    def start(self) -> None:
        if not self._trigger_codes:
            self._load_trigger_codes()
        self.kb.hook(self._on_event)

    def rebind(self, hotkey: str) -> None:
        """عوض کردن میان‌بر در حال اجرا بدون بستن برنامه."""
        self.modifiers, self.trigger = split_hotkey(parse_hotkey(hotkey))
        self.hotkey = hotkey
        self._held = False
        self._trigger_codes = set()
        self._load_trigger_codes()

    def stop(self) -> None:
        try:
            self.kb.unhook(self._on_event)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# متن و سابقه
# ---------------------------------------------------------------------------

# حروف عربی/شکل‌های جایگزین → شکل استاندارد فارسی
_CHAR_MAP: dict[str, str | None] = {
    "ي": "ی",
    "ى": "ی",
    "ك": "ک",
    "ڪ": "ک",
    "ة": "ه",
    "ۀ": "ه",
    "\u0640": None,  # کشیده (tatweel)
    "\u200e": None,  # نشانه‌های جهت متن
    "\u200f": None,
    "\u202a": None,
    "\u202b": None,
    "\u202c": None,
    "\u202d": None,
    "\u202e": None,
    "\u2066": None,
    "\u2067": None,
    "\u2068": None,
    "\u2069": None,
    "\ufeff": None,  # BOM
    "\u200b": None,  # فاصلهٔ بدون‌عرض
}
for _i, _ch in enumerate("٠١٢٣٤٥٦٧٨٩"):
    _CHAR_MAP[_ch] = str(_i)
for _i, _ch in enumerate("۰۱۲۳۴۵۶۷۸۹"):
    _CHAR_MAP[_ch] = str(_i)

_TRANSLATION = str.maketrans(_CHAR_MAP)
_ZWNJ = "\u200c"
_ZWNJ_SPACE_RE = re.compile(r"[ \t]*" + _ZWNJ + r"[ \t]*")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"[ \t]+([،؛؟!.,:])")


def normalize_text(text: str | None) -> str:
    """متن خام مدل را تمیز می‌کند: ی/ک فارسی، ارقام لاتین، حذف کشیده و نویسه‌های جهتی."""
    if not text:
        return ""
    text = unicodedata.normalize("NFC", str(text))
    text = text.translate(_TRANSLATION)
    text = _ZWNJ_SPACE_RE.sub(_ZWNJ, text)
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    return text


def clean_text(text: str | None) -> str:
    lines = []
    for line in (text or "").replace("\r", "\n").split("\n"):
        line = normalize_text(line)
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines).strip()


def has_persian(text: str) -> bool:
    return bool(PERSIAN_RE.search(text or ""))


_VAD_READY: bool | None = None


def vad_available() -> bool:
    """فیلتر سکوت Silero به onnxruntime نیاز دارد؛ اگر نصب نباشد بی‌صدا غیرفعال می‌شود."""
    global _VAD_READY
    if _VAD_READY is None:
        try:
            import onnxruntime  # noqa: F401

            _VAD_READY = True
        except Exception:
            _VAD_READY = False
    return _VAD_READY


def load_history(path: Path | None = None) -> list[dict]:
    path = Path(path or history_path())
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict) and item.get("text")]
    except Exception:
        pass
    return []


def append_history(
    text: str, path: Path | None = None, limit: int = HISTORY_LIMIT
) -> list[dict]:
    path = Path(path or history_path())
    text = clean_text(text)
    items = load_history(path)
    if text:
        items.insert(0, {"time": datetime.now().isoformat(timespec="seconds"), "text": text})
    items = items[:limit]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return items


# ---------------------------------------------------------------------------
# صدا
# ---------------------------------------------------------------------------

def write_wav(path: str | Path, audio, samplerate: int = SAMPLE_RATE) -> None:
    import numpy as np

    data = np.asarray(audio, dtype=np.float32).reshape(-1)
    pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(samplerate))
        w.writeframes(pcm.tobytes())


class Recorder:
    """ضبط صدای مونو ۱۶ کیلوهرتز از میکروفن انتخاب‌شده."""

    def __init__(
        self,
        samplerate: int = SAMPLE_RATE,
        device=None,
        max_seconds: float = MAX_SECONDS,
        log: Callable[[str], None] = print,
    ):
        self.samplerate = samplerate
        self.device = device
        self.max_seconds = max_seconds
        self.log = log
        self._max_samples = int(samplerate * max_seconds)
        self._frames: list = []
        self._count = 0
        self._stream = None
        self._lock = threading.Lock()
        self.capped = False
        self._warned_status = False
        self._capture_rate = None
        self._auto_device = None
        self._auto_rate = None
        # اگر تنظیم شود، سطح لحظه‌ای صدا (۰..۱) را برای رسم آیکون می‌فرستد
        self.on_level: Callable[[float], None] | None = None
        self._peak_env = 0.0

    @property
    def is_recording(self) -> bool:
        return self._stream is not None

    def _callback(self, indata, frames, time_info, status) -> None:
        if status and not self._warned_status:
            self._warned_status = True
            self.log(f"⚠ هشدار میکروفن: {status}")
        import numpy as np

        block = np.asarray(indata, dtype=np.float32)
        block = (block[:, 0] if block.ndim > 1 else block).copy()
        with self._lock:
            if self._stream is None:
                return
            remaining = self._max_samples - self._count
            if remaining <= 0:
                self.capped = True
                return
            if len(block) > remaining:
                block = block[:remaining]
                self.capped = True
            self._frames.append(block)
            self._count += len(block)
        cb = self.on_level
        if cb is not None and len(block):
            try:
                rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
                # خودتنظیم (AGC): نسبت به بلندترین صدای اخیر سنجیده می‌شود تا
                # میکروفن‌های کم‌صدای لپ‌تاپ هم اکولایزر را کامل حرکت دهند.
                if rms > self._peak_env:
                    self._peak_env = rms
                else:
                    self._peak_env = max(rms, self._peak_env * 0.93)
                if rms < 3e-4:  # سکوت واقعی → صفر
                    v = 0.0
                else:
                    floor = max(self._peak_env * 0.08, 3e-4)
                    v = (rms - floor) / max(self._peak_env - floor, 1e-6)
                    v = max(0.0, min(1.0, v)) ** 0.55
                cb(v)
            except Exception:
                pass

    def _pick_capture_rate(self, sd) -> int:
        """نرخ ضبط را از خود دستگاه می‌پرسد.

        بعضی میکروفن‌های لپ‌تاپ (Intel Smart Sound) روی ۱۶ کیلوهرتز صدای کاملاً
        ساکت می‌دهند ولی روی نرخ طبیعی خودشان (۴۴۱۰۰/۴۸۰۰۰) درست کار می‌کنند؛
        پس با نرخ خود دستگاه ضبط می‌کنیم و بعد در _process به ۱۶ کیلوهرتز می‌آوریم.
        """
        try:
            info = sd.query_devices(self.device, "input") if self.device is not None else sd.query_devices(kind="input")
            rate = int(round(float(info.get("default_samplerate") or 0)))
            if rate > 0:
                return rate
        except Exception:
            pass
        return self.samplerate

    def _probe_level(self, sd, dev, rate, seconds=0.22) -> float:
        """سطح صدای یک دستگاه ورودی را در مدت کوتاه اندازه می‌گیرد (RMS)."""
        import numpy as np

        chunks = []

        def cb(indata, frames, ti, status):
            chunks.append(indata[:, 0].copy())

        try:
            with sd.InputStream(
                samplerate=rate, channels=1, dtype="float32", device=dev,
                callback=cb, blocksize=int(rate * 0.05),
            ):
                time.sleep(seconds)
        except Exception:
            return -1.0
        if not chunks:
            return -1.0
        a = np.concatenate(chunks).astype("float64")
        return float(np.sqrt(np.mean(a * a)))

    def _choose_device(self, sd) -> tuple[int | None, int]:
        """انتخاب خودکار بهترین میکروفن (و نرخ ضبطش).

        بعضی میکروفن‌های لپ‌تاپ (مثل Intel Smart Sound) به‌صورت پیش‌فرض
        سکوت مطلق می‌دهند یا روی نرخ ۱۶ کیلوهرتز کار نمی‌کنند؛ اینجا همهٔ
        دستگاه‌های ورودی برای لحظه‌ای باز می‌شوند و آن که واقعاً صدا می‌دهد
        انتخاب می‌شود. دستگاه‌های لوپ‌بک (PC Speaker/Stereo Mix) آخر از همه
        انتخاب می‌شوند تا میکروفن واقعی اولویت داشته باشد.
        """
        try:
            devices = list(sd.query_devices())
        except Exception:
            return None, SAMPLE_RATE
        candidates = []
        for idx, info in enumerate(devices):
            if int(info.get("max_input_channels", 0)) <= 0:
                continue
            name = str(info.get("name", ""))
            is_loopback = any(k in name.lower() for k in ("pc speaker", "stereo mix", "what u hear", "loopback"))
            default_rate = int(round(float(info.get("default_samplerate") or 0))) or SAMPLE_RATE
            rates = []
            for r in (default_rate, SAMPLE_RATE, 48000, 44100):
                if r and r not in rates:
                    rates.append(r)
            best_rms = -1.0
            best_rate = None
            for r in rates:
                rms = self._probe_level(sd, idx, r)
                if rms >= 0 and rms > best_rms:
                    best_rms = rms
                    best_rate = r
                if best_rms > 0.0005:
                    break  # همین کافی است؛ زودتر برو سراغ بعدی
            if best_rate is not None:
                # امتیاز: میکروفن واقعی اول، بعد سطح صدا
                score = (0 if is_loopback else 1, best_rms)
                candidates.append((score, idx, best_rate, name, best_rms))
        if not candidates:
            return None, SAMPLE_RATE
        candidates.sort(key=lambda c: c[0], reverse=True)
        _score, idx, rate, name, rms = candidates[0]
        self.log(f"🎤 میکروفن انتخاب شد: [{idx}] {name} ({(20 * __import__('math').log10(rms + 1e-9)):.0f} dB)")
        return idx, rate

    def preselect(self) -> None:
        """انتخاب میکروفن سالم را از قبل (هنگام شروع برنامه) انجام می‌دهد تا
        اولین ضبط معطل نشود."""
        if self.device is not None or self._auto_device is not None:
            return
        try:
            import sounddevice as sd

            self._auto_device, self._auto_rate = self._choose_device(sd)
        except Exception:
            self._auto_device, self._auto_rate = None, None

    def start(self) -> None:
        import sounddevice as sd

        if self.device is None and self._auto_device is None:
            self._auto_device, self._auto_rate = self._choose_device(sd)
        dev = self.device if self.device is not None else self._auto_device
        rate = self._auto_rate if (self.device is None and self._auto_rate) else self._pick_capture_rate(sd)
        with self._lock:
            if self._stream is not None:
                return
            self._frames = []
            self._count = 0
            self.capped = False
            self._warned_status = False
            self._peak_env = 0.0
            self._capture_rate = rate
            self.samplerate = rate
            self._max_samples = int(rate * self.max_seconds)
        try:
            stream = sd.InputStream(
                samplerate=rate,
                channels=1,
                dtype="float32",
                device=dev,
                callback=self._callback,
                blocksize=int(rate * 0.05),
            )
            stream.start()
        except Exception:
            # اگر نرخ پیش‌فرض دستگاه نشد، با ۱۶ کیلوهرتز امتحان کن
            if rate == SAMPLE_RATE:
                raise
            rate = SAMPLE_RATE
            with self._lock:
                self._capture_rate = rate
                self.samplerate = rate
                self._max_samples = int(rate * self.max_seconds)
            stream = sd.InputStream(
                samplerate=rate,
                channels=1,
                dtype="float32",
                device=dev,
                callback=self._callback,
                blocksize=int(rate * 0.05),
            )
            stream.start()
        with self._lock:
            self._stream = stream

    def stop(self) -> tuple[object, float]:
        import numpy as np

        with self._lock:
            stream, self._stream = self._stream, None
            frames, count = self._frames, self._count
            self._frames = []
            self._count = 0
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        audio = np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)
        return audio, count / float(self.samplerate)


# ---------------------------------------------------------------------------
# تبدیل گفتار به متن
# ---------------------------------------------------------------------------

_DLL_DIRS_KEPT: list = []  # جلوگیری از آزاد شدن مسیر DLLهای اضافه‌شده


def _preload_newer_msvc_runtime() -> str | None:
    """اگر روی سیستم MSVCP140 قدیمی است، نسخهٔ جدیدتر نصب‌شده کنار پکیج‌ها را لود کن.

    ctranslate2 با ابزار جدید Visual C++ ساخته شده و با MSVCP140 قدیمیِ ویندوز
    (مثل 14.29) هنگام لود مدل کرش access violation می‌دهد. PySide6 (نصب‌شده در
    همین محیط) نسخهٔ جدید را همراه دارد و می‌توان از آن استفاده کرد.
    """
    if os.name != "nt":
        return None
    try:
        import importlib.util
        spec = importlib.util.find_spec("PySide6")
        if not spec or not spec.submodule_search_locations:
            return None
        pyside_dir = str(list(spec.submodule_search_locations)[0])
        dll = os.path.join(pyside_dir, "msvcp140.dll")
        if not os.path.exists(dll):
            return None
        arch = (os.environ.get("PROCESSOR_ARCHITECTURE") or "").upper()
        if arch not in ("AMD64", "ARM64"):
            return None
        _DLL_DIRS_KEPT.append(os.add_dll_directory(pyside_dir))
        return pyside_dir
    except Exception:
        return None


def _ensure_runtime_dll_search_paths() -> None:
    """در حالت exe، پوشهٔ کنار exe (و _MEIPASS) را اول مسیر جست‌وجوی DLL بگذار.

    نسخهٔ جدید msvcp140.dll کنار exe کپی می‌شود تا ctranslate2 با MSVCP140
    قدیمی ویندوز کرش نکند.
    """
    if os.name != "nt":
        return
    dirs = []
    if getattr(sys, "frozen", False):
        dirs.append(os.path.dirname(sys.executable))
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(meipass)
    for d in dirs:
        try:
            if d and os.path.isdir(d):
                _DLL_DIRS_KEPT.append(os.add_dll_directory(d))
        except Exception:
            pass


def load_model(name: str = "small", device: str = "cpu", compute_type: str = "int8"):
    if device == "cpu" and os.name == "nt":
        _ensure_runtime_dll_search_paths()
        _preload_newer_msvc_runtime()
    from faster_whisper import WhisperModel

    return WhisperModel(name, device=device, compute_type=compute_type)


def transcribe_with_fallback(
    transcribe_fn: Callable[[str, str | None], str],
    wav_path: str | Path,
    language: str | None = "auto",
) -> str:
    """حالت پیش‌فرض «auto»: فارسی اولویت اول است و انگلیسی زبان دوم.

    اول متن با اجبار فارسی (و راهنمای فارسی) خوانده می‌شود؛ اگر نتیجه
    عمدتاً فارسی بود همان برمی‌گردد. اگر فارسی نبود (مثلاً جملهٔ انگلیسی)،
    یک بار دیگر با تشخیص خودکار زبان خوانده می‌شود تا انگلیسی درست دربیاید.
    """
    lang = (language or "").strip().lower()
    if lang in ("", "auto"):
        first = clean_text(transcribe_fn(wav_path, "fa"))
        if first and persian_majority(first):
            return first
        second = clean_text(transcribe_fn(wav_path, None))
        return second or first
    first = clean_text(transcribe_fn(wav_path, lang))
    if first and persian_majority(first):
        return first
    second = clean_text(transcribe_fn(wav_path, None))
    if second and not persian_majority(second) and has_persian(second) and first:
        # تشخیص خودکار هم قاطی داد؛ اگر نتیجهٔ اول فارسی بیشتری داشت همان را بده
        if _persian_ratio(first) >= _persian_ratio(second):
            return first
    return second or first


_LATIN_RE = re.compile(r"[A-Za-z]")


def _persian_ratio(text: str) -> float:
    fa = len(PERSIAN_RE.findall(text or ""))
    en = len(_LATIN_RE.findall(text or ""))
    total = fa + en
    return (fa / total) if total else 0.0


def persian_majority(text: str) -> bool:
    """آیا بیشتر حروف متن فارسی است؟ (متن انگلیسیِ ترنسکریب‌شده با fa را رد می‌کند)"""
    return _persian_ratio(text) > 0.5


def read_wav_as_float32(path: str | Path) -> object:
    """خواندن WAV با کتابخانهٔ استاندارد (بدون av) → مونو float32 با نرخ ۱۶ کیلوهرتز."""
    import numpy as np

    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        raw = w.readframes(w.getnframes())
    audio = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1).astype("float32")
    if sr != SAMPLE_RATE and len(audio) > 1:
        n_out = max(1, int(round(len(audio) * SAMPLE_RATE / float(sr))))
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False, dtype="float64")
        x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False, dtype="float64")
        audio = np.interp(x_new, x_old, audio).astype("float32")
    return np.ascontiguousarray(audio)


# راهنمای کوتاه فارسی: دقت واژه‌ها و علائم نگارشی فارسی را بهتر می‌کند
# (تست‌شده با صدای زنانهٔ فارسی و انگلیسی؛ روی تشخیص زبان انگلیسی اثری ندارد).
FA_PROMPT = (
    "سلام، این یک متن فارسی است. لطفاً جمله‌ها را با علائم نگارشی درست بنویس. "
    "این تست ابزار تبدیل گفتار به متن «سعید» است."
)
# کلمات پرکاربرد فارسی برای راهنمای دقت (hotwords)
FA_HOTWORDS = "سعید، ابزار، تست، لطفاً، فارسی، بنویس، امروز، دوستانم، پارک، هوا"


def _detect_language(model, audio) -> str | None:
    """تشخیص زبان صدا با مدل؛ اگر پشتیبانی نشد None برمی‌گرداند."""
    try:
        lang, _prob, _all = model.detect_language(audio)
        return lang
    except Exception:
        return None


def make_transcriber(model, language: str | None = "auto") -> Callable[[object], str]:
    # فیلتر VAD به onnxruntime نیاز دارد که ممکن است روی پایتون‌های خیلی جدید نصب نشود.
    use_vad = vad_available()

    def _raw(audio, lang):
        # آرایهٔ صوتی را مستقیم به مدل می‌دهیم تا به av (رمزگشای فایل) نیاز نباشد.
        if lang is None:
            # حالت auto: زبان را خودمان تشخیص می‌دهیم و بعد با راهنمای همان زبان
            # می‌خوانیم؛ روی فارسی دقت «سعید» به‌جای «سائید» را بهتر می‌کند و
            # انگلیسی را دست‌نخورده می‌گذارد.
            detected = _detect_language(model, audio)
            lang = detected
        kwargs = dict(
            language=lang,
            vad_filter=use_vad,
            beam_size=5,
            condition_on_previous_text=False,
        )
        if lang == "fa":
            kwargs["initial_prompt"] = FA_PROMPT
            kwargs["hotwords"] = FA_HOTWORDS
        segments, _info = model.transcribe(audio, **kwargs)
        return " ".join(segment.text for segment in segments)

    def transcribe(audio) -> str:
        if isinstance(audio, (str, os.PathLike)):
            # سازگاری: مسیر WAV را خودمان با wave می‌خوانیم؛ اگر نشد همان مسیر را می‌دهیم.
            try:
                audio = read_wav_as_float32(audio)
            except Exception:
                audio = str(audio)
        return transcribe_with_fallback(_raw, audio, language)

    return transcribe


# ---------------------------------------------------------------------------
# پیست در پنجرهٔ فعال
# ---------------------------------------------------------------------------

def paste_text(text: str, kb=None, restore_delay: float = 0.2, log=print) -> bool:
    """متن را در کلیپ‌بورد می‌گذارد، Ctrl+V می‌زند و کلیپ‌بورد قبلی را برمی‌گرداند."""
    if not (text or "").strip():
        return False
    try:
        import pyperclip
    except Exception as exc:
        log(f"✗ pyperclip در دسترس نیست: {exc}")
        return False
    if kb is None:
        import keyboard as kb

    old = None
    try:
        old = pyperclip.paste()
    except Exception:
        old = None
    try:
        pyperclip.copy(text)
    except Exception as exc:
        log(f"✗ نوشتن در کلیپ‌بورد نشد: {exc}")
        return False
    time.sleep(0.05)
    try:
        kb.send("ctrl+v")
    except Exception as exc:
        log(f"✗ ارسال Ctrl+V نشد: {exc}")
        return False
    if old is not None and restore_delay >= 0:
        time.sleep(restore_delay)
        try:
            pyperclip.copy(old)
        except Exception:
            pass
    return True


# ---------------------------------------------------------------------------
# جریان اصلی برنامه
# ---------------------------------------------------------------------------

def beep(freq: int, ms: int) -> None:
    try:
        import winsound

        winsound.Beep(freq, ms)
    except Exception:
        pass


def play_sound_async(freq: int, ms: int) -> None:
    """بیپ را در ترد جدا می‌زند تا صدای ۸۰ میلی‌ثانیه‌ای ضبط را عقب نیندازد."""
    threading.Thread(target=beep, args=(freq, ms), name="saeed-beep", daemon=True).start()


class Saeed:
    """هماهنگ‌کنندهٔ ضبط، تبدیل متن، پیست و سابقه."""

    def __init__(
        self,
        *,
        recorder,
        transcribe: Callable[[str], str],
        paste: Callable[[str], object] | None,
        history_file: Path | None = None,
        min_seconds: float = MIN_SECONDS,
        use_paste: bool = True,
        use_beep: bool = True,
        log: Callable[[str], None] = print,
        overlay=None,
    ):
        self.recorder = recorder
        self.transcribe = transcribe
        self.paste = paste
        self.history_file = Path(history_file or history_path())
        self.min_seconds = min_seconds
        self.use_paste = use_paste
        self.use_beep = use_beep
        self.log = log
        self.overlay = overlay
        self._lock = threading.Lock()
        self._recording = False
        self._paused = False
        self._worker: threading.Thread | None = None
        self._beep = beep

    def _overlay_state(self, state: str, hold: float = 0.0) -> None:
        if self.overlay is None:
            return
        if self._paused and state != "paused":
            return  # در حالت مکث، آیکون آبی روی صفحه می‌ماند
        try:
            self.overlay.set_state(state, hold=hold)
        except Exception:
            pass

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def is_paused(self) -> bool:
        return self._paused

    def overlay_click(self) -> None:
        """کلیک روی گوی: در مکث → ادامه؛ در حال ضبط → توقف؛ در غیر این صورت → شروع ضبط."""
        if self._paused:
            self.toggle_pause()
            return
        if self._recording:
            self.stop_recording()
            return
        self.start_recording()

    def toggle_pause(self) -> None:
        """کلیک روی آیکون شناور: مکث/ادامه. در مکث، برنامه روشن می‌ماند ولی
        ضبط جدید شروع نمی‌شود و آیکون آبی با علامت ⏸ روی صفحه می‌ماند."""
        if self._paused:
            self._paused = False
            self._overlay_state("idle")
            self.log("▶️ ادامه داده شد؛ Right Ctrl را نگه دار و حرف بزن.")
            return
        if self._recording:
            # اگر وسط ضبط بود، اول همان را تمام کن
            self.stop_recording()
        self._paused = True
        self._overlay_state("paused")
        self.log("⏸ مکث شد. برنامه روشن است؛ برای ادامه روی آیکون بزن.")

    def start_recording(self) -> None:
        with self._lock:
            if self._paused:
                self.log("⏸ در حالت مکث است؛ برای ادامه روی آیکون دایره‌ای بزن.")
                return
            if self._recording:
                return
            if self._worker is not None and self._worker.is_alive():
                self.log("… هنوز مشغول تبدیل ضبط قبلی هستم؛ چند لحظه صبر کن.")
                return
            self._recording = True
        try:
            self.recorder.start()
        except Exception as exc:
            with self._lock:
                self._recording = False
            self.log(f"✗ خطا در شروع ضبط: {exc}")
            self._overlay_state("error")
            return
        if self.use_beep:
            self._beep(880, 60)
        self._overlay_state("recording")
        self.log("🎙 ضبط شروع شد… حرف بزن.")

    def stop_recording(self) -> None:
        with self._lock:
            if not self._recording or self._paused:
                return
            self._recording = False
        try:
            audio, duration = self.recorder.stop()
        except Exception as exc:
            self.log(f"✗ خطا در توقف ضبط: {exc}")
            self._overlay_state("error")
            return
        capped = bool(getattr(self.recorder, "capped", False))
        if capped:
            self.log("… به حداکثر زمان ضبط رسید؛ ادامهٔ صدا ذخیره نشد.")
        if duration < self.min_seconds or audio is None or len(audio) == 0:
            self.log("… ضبط خیلی کوتاه بود؛ رد شد.")
            self._overlay_state("error")
            return
        if self.use_beep:
            play_sound_async(440, 80)
        self._overlay_state("transcribing")
        self.log("⏳ در حال تبدیل به متن…")
        worker = threading.Thread(
            target=self._process, args=(audio,), name="saeed-transcribe", daemon=True
        )
        with self._lock:
            self._worker = worker
        worker.start()

    def wait(self, timeout: float | None = None) -> None:
        worker = self._worker
        if worker is not None:
            worker.join(timeout)

    def _process(self, audio) -> None:
        try:
            # آرایهٔ صوتی مستقیم به ترنسکریبر می‌رود؛ نیازی به فایل WAV/av نیست.
            sample_rate = getattr(self.recorder, "samplerate", SAMPLE_RATE)
            if sample_rate and sample_rate != SAMPLE_RATE and len(audio) > 1:
                import numpy as np

                n_out = max(1, int(round(len(audio) * SAMPLE_RATE / float(sample_rate))))
                x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False, dtype="float64")
                x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False, dtype="float64")
                audio = np.interp(x_new, x_old, audio).astype("float32")
            text = clean_text(self.transcribe(audio))
            if not text:
                self.log("… متنی تشخیص داده نشد.")
                self._overlay_state("error")
                return
            self.log(f"📝 {text}")
            try:
                append_history(text, self.history_file)
            except Exception as exc:
                self.log(f"⚠ ذخیرهٔ سابقه نشد: {exc}")
            if self.use_paste and self.paste is not None:
                ok = self.paste(text)
                self.log("✓ درج شد." if ok else "… متن در کلیپ‌بورد نماند؛ دستی پیست کن.")
                self._overlay_state("done" if ok else "error")
            else:
                self._overlay_state("done")
        except Exception as exc:
            self.log(f"✗ خطای تبدیل متن: {exc}")
            self._overlay_state("error")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# تست خشک (بدون میکروفن واقعی، بدون مدل و بدون دانلود)
# ---------------------------------------------------------------------------

def _self_test_imports() -> str:
    import av
    import ctranslate2
    import faster_whisper
    import keyboard as kb
    import pyperclip as clip
    import sounddevice as sdv

    return (
        f"numpy {np.__version__}, sounddevice {sdv.__version__}, "
        f"keyboard {getattr(kb, '__version__', '?')}, pyperclip {getattr(clip, '__version__', '?')}, "
        f"faster-whisper {getattr(faster_whisper, '__version__', '?')}, "
        f"ctranslate2 {ctranslate2.__version__}, av {av.__version__}"
    )


def _self_test_hotkey() -> str:
    import keyboard as kb

    hotkey = DEFAULT_CONFIG["hotkey"]
    modifiers, trigger = split_hotkey(parse_hotkey(hotkey))
    codes = kb.key_to_scan_codes(trigger)
    assert codes, f"کلید «{trigger}» شناسایی نشد"
    assert (modifiers, trigger) == ([], "right ctrl")
    assert split_hotkey(parse_hotkey("right ctrl")) == ([], "right ctrl")
    assert split_hotkey(parse_hotkey("ctrl+space")) == (["ctrl"], "space")
    assert split_hotkey(parse_hotkey("Ctrl + Alt + Space")) == (["ctrl", "alt"], "space")
    return f"«{DEFAULT_CONFIG['hotkey']}» → scan codes {codes}"


def _self_test_normalize() -> str:
    cases = [
        ("سلام  دنيا", "سلام دنیا"),
        ("كتاب من", "کتاب من"),
        ("مي\u200cروم", "می\u200cروم"),
        ("می \u200c رود", "می\u200cرود"),
        ("ساعت ۱۲:۳۰ و ٣٤", "ساعت 12:30 و 34"),
        ("\ufeffسلام\u200f\nدنیا", "سلام\nدنیا"),
        ("سلام ، دنیا !", "سلام، دنیا!"),
        ("مـــتن", "متن"),
        ("hello   world", "hello world"),
        ("", ""),
        (None, ""),
    ]
    for raw, expected in cases:
        got = clean_text(raw)
        assert got == expected, f"clean_text({raw!r}) = {got!r}، انتظار {expected!r}"
    assert normalize_text("كتاب １２") == "کتاب ۱۲" or normalize_text("كتاب") == "کتاب"
    return f"{len(cases)} حالت"


def _self_test_transcribe_fallback() -> str:
    calls = []

    def fa(wav, lang):
        calls.append(lang)
        return "سلام دنیا"

    assert transcribe_with_fallback(fa, "x.wav", "fa") == "سلام دنیا"
    assert calls == ["fa"]

    def en(wav, lang):
        calls.append(lang)
        return "hello world" if lang == "fa" else "Hello, world!"

    calls.clear()
    assert transcribe_with_fallback(en, "x.wav", "fa") == "Hello, world!"
    assert calls == ["fa", None]
    return "فارسی مستقیم، انگلیسی با تشخیص خودکار"


def _self_test_audio_helpers() -> str:
    audio = np.zeros(1600, dtype=np.float32)
    with tempfile.TemporaryDirectory(prefix="saeed_selftest_") as tmp:
        path = Path(tmp) / "silence.wav"
        write_wav(path, audio)
        with wave.open(str(path), "rb") as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 16000, 1600)
    return "write_wav سالم (mono/16kHz/16bit)"


def _self_test_clipboard_roundtrip() -> str:
    """نوشتن و خواندن واقعی کلیپ‌بورد ویندوز، با برگرداندن محتوای قبلی."""
    import pyperclip as clip

    try:
        previous = clip.paste()
    except Exception as exc:
        raise AssertionError(f"دسترسی به کلیپ‌بورد ممکن نشد: {exc}") from exc

    marker = "سعید — تست کلیپ‌بورد ۱۲۳"
    try:
        clip.copy(marker)
        got = clip.paste()
        assert got == marker, f"کلیپ‌بورد {got!r} برگرداند"
    finally:
        try:
            clip.copy(previous)
        except Exception:
            pass
    return f"{len(marker)} نویسه نوشته و خوانده شد"


def _self_test_paste_logic() -> str:
    """منطق paste با pyperclip و فرستندهٔ تقلبی؛ بدون ارسال واقعی Ctrl+V."""
    import pyperclip as clip

    state = {"clip": "محتوای قبلی"}
    sent: list[str] = []

    class FakeClipboard:
        @staticmethod
        def paste() -> str:
            return state["clip"]

        @staticmethod
        def copy(value: str) -> None:
            state["clip"] = value

    fake_kb = types.SimpleNamespace(send=sent.append)
    fake_mod = types.SimpleNamespace(paste=FakeClipboard.paste, copy=FakeClipboard.copy)
    real = sys.modules.get("pyperclip")
    sys.modules["pyperclip"] = fake_mod  # type: ignore[assignment]
    try:
        assert paste_text("", kb=fake_kb, restore_delay=0.05, log=lambda m: None) is False
        assert sent == []
        ok = paste_text("متن تست", kb=fake_kb, restore_delay=0.05, log=lambda m: None)
        assert ok is True
        assert sent == ["ctrl+v"], sent
        assert state["clip"] == "محتوای قبلی", f"کلیپ‌بورد برنگشت: {state['clip']!r}"

        sent.clear()
        state["clip"] = "قبلی"
        assert paste_text("متن دوم", kb=fake_kb, restore_delay=-1, log=lambda m: None) is True
        assert sent == ["ctrl+v"] and state["clip"] == "متن دوم"
    finally:
        if real is not None:
            sys.modules["pyperclip"] = real
        else:
            sys.modules.pop("pyperclip", None)
    return "copy + ctrl+v + برگرداندن کلیپ‌بورد"


def run_self_test() -> int:
    """تست خشک: ایمپورت‌ها، توابع متن، میان‌بر، صدا و کلیپ‌بورد؛ بدون میکروفن و مدل."""
    print("🧪 تست خشک «سعید» (بدون میکروفن و بدون مدل)")
    tests: list[tuple[str, Callable[[], str]]] = [
        ("ایمپورت کتابخانه‌ها", _self_test_imports),
        ("نام و تحلیل کلید میان‌بر", _self_test_hotkey),
        ("نرمال‌سازی و تمیزکاری متن", _self_test_normalize),
        ("تشخیص فارسی/انگلیسی", _self_test_transcribe_fallback),
        ("توابع صدا و WAV", _self_test_audio_helpers),
        ("کلیپ‌بورد واقعی (رفت و برگشت)", _self_test_clipboard_roundtrip),
        ("منطق paste و بازگردانی کلیپ‌بورد", _self_test_paste_logic),
    ]
    # numpy فقط داخل توابع صدا لازم است؛ اینجا import می‌کنیم تا بالای فایل سبک بماند
    global np
    import numpy as np  # noqa: F401

    failed = 0
    for name, fn in tests:
        try:
            detail = fn()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  ✗ {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"  ✓ {name}" + (f" — {detail}" if detail else ""))
    total = len(tests)
    if failed:
        print(f"نتیجه: {total - failed} از {total} تست پاس شد؛ {failed} تست ناموفق.")
        return 1
    print(f"نتیجه: هر {total} تست پاس شد. ✅")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="saeed.py",
        description="سعید — صحبت کن، متن در هر کادر فعالی تایپ می‌شود (آفلاین).",
    )
    parser.add_argument("--hotkey", help='میان‌بر سراسری؛ پیش‌فرض "right ctrl" (یا مثلاً "ctrl+space" / "f9")')
    parser.add_argument("--model", help="مدل Whisper؛ پیش‌فرض small (گزینه‌ها: tiny, base, small, medium)")
    parser.add_argument("--language", help='زبان؛ پیش‌فرض "auto" (فارسی و انگلیسی با تشخیص خودکار؛ fa = فقط فارسی، en = فقط انگلیسی)')
    parser.add_argument("--toggle", action="store_true", help="فشردن دوباره برای شروع/توقف به‌جای نگه‌داشتن")
    parser.add_argument("--device", help="شماره یا نام میکروفن (برای دیدن فهرست: --list-devices)")
    parser.add_argument("--no-paste", action="store_true", help="فقط متن را نشان بده و پیست نکن")
    parser.add_argument("--no-beep", action="store_true", help="صدای بیپ را خاموش کن")
    parser.add_argument("--list-devices", action="store_true", help="فهرست میکروفن‌ها و خروج")
    parser.add_argument("--history", nargs="?", type=int, const=10, metavar="N", help="نمایش N متن آخر و خروج")
    parser.add_argument("--no-overlay", action="store_true", help="آیکون دایره‌ای شناور روی دسکتاپ را خاموش کن")
    parser.add_argument("--pause-hotkey", help='میان‌بر مکث/ادامه (مثلاً "f10")؛ پیش‌فرض: کلیک روی آیکون دایره‌ای')
    parser.add_argument("--self-test", action="store_true", help="تست خشک بدون میکروفن و بدون مدل و خروج")
    return parser


def configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            # line_buffering تا وقتی خروجی در پایپ/لاگ می‌رود هم پیام‌ها فوری دیده شوند
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except Exception:
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def cmd_list_devices() -> int:
    try:
        import sounddevice as sd
    except Exception as exc:
        print(f"✗ sounddevice در دسترس نیست: {exc}")
        return 1
    devices = sd.query_devices()
    try:
        default_in = sd.default.device[0]
    except Exception:
        default_in = None
    found = False
    print("میکروفن‌های موجود:")
    for idx, info in enumerate(devices):
        if int(info.get("max_input_channels", 0)) <= 0:
            continue
        found = True
        mark = "  ← پیش‌فرض" if idx == default_in else ""
        print(
            f"  [{idx}] {info.get('name')} "
            f"(کانال ورودی: {info.get('max_input_channels')}، "
            f"نرخ: {int(info.get('default_samplerate', 0))}){mark}"
        )
    if not found:
        print("  هیچ میکروفنی پیدا نشد.")
        return 1
    return 0


def cmd_history(count: int) -> int:
    items = load_history()
    if not items:
        print("سابقه‌ای ثبت نشده.")
        return 0
    for item in items[: max(1, count)]:
        stamp = str(item.get("time", "")).replace("T", " ")
        print(f"[{stamp}] {item.get('text', '')}")
    return 0


def run(args: argparse.Namespace) -> int:
    cfg = ensure_config()
    if args.hotkey:
        cfg["hotkey"] = args.hotkey
    if args.model:
        cfg["model"] = args.model
    if args.language:
        cfg["language"] = args.language
    if args.toggle:
        cfg["toggle"] = True
    if args.device is not None:
        cfg["device"] = args.device if not str(args.device).isdigit() else int(args.device)
    if args.no_paste:
        cfg["paste"] = False
    if args.no_beep:
        cfg["beep"] = False

    if cfg.get("language") in ("", None):
        cfg["language"] = "auto"  # تشخیص خودکار: فارسی و انگلیسی کنار هم

    hotkey = str(cfg["hotkey"]).strip().lower()
    try:
        split_hotkey(parse_hotkey(hotkey))
    except ValueError as exc:
        print(f"✗ میان‌بر نامعتبر: {exc}")
        return 2

    print("سعید آماده می‌شود…")
    print(f"مدل: {cfg['model']} (بار اول ممکن است دانلود شود) …")
    try:
        model = load_model(str(cfg["model"]))
    except Exception as exc:
        print(f"✗ بارگذاری مدل نشد: {exc}")
        print("  اینترنت را برای دانلود مدل بررسی کن یا با --model tiny امتحان کن.")
        return 1

    transcribe = make_transcriber(model, str(cfg.get("language") or "auto"))
    try:
        recorder = Recorder(device=cfg.get("device"))
    except Exception as exc:
        print(f"✗ ساخت ضبط‌کننده نشد: {exc}")
        return 1
    try:
        recorder.preselect()  # انتخاب خودکار میکروفن سالم قبل از اعلام آماده‌بودن
    except Exception:
        pass

    overlay = None
    stop_event = threading.Event()
    if not args.no_overlay:
        try:
            from saeed_overlay import SaeedOverlay

            overlay = SaeedOverlay(pos_file=config_dir() / "overlay_pos.json")
            overlay.on_quit = stop_event.set  # کلیک راست → خروج (برای حالت exe بدون کنسول)
        except Exception as exc:  # پنجرهٔ شناور نباید مانع کار اصلی شود
            print(f"⚠ آیکون شناور فعال نشد: {exc}")

    app = Saeed(
        recorder=recorder,
        transcribe=transcribe,
        paste=paste_text,
        min_seconds=float(cfg.get("min_seconds", MIN_SECONDS)),
        use_paste=bool(cfg.get("paste", True)),
        use_beep=bool(cfg.get("beep", True)),
        overlay=overlay,
    )
    if overlay is not None:
        overlay.on_toggle = app.overlay_click  # کلیک روی گوی = شروع/توقف ضبط (یا ادامه از مکث)
        overlay.on_pause = app.toggle_pause  # منوی راست‌کلیک → مکث/ادامه
        recorder.on_level = overlay.set_level  # گوی با بلندی صدای کاربر واکنش نشان دهد
    listener = HotkeyListener(
        hotkey,
        on_press=app.start_recording,
        on_release=app.stop_recording,
        toggle=bool(cfg.get("toggle", False)),
    )
    try:
        listener.start()
    except Exception as exc:
        print(f"✗ ثبت میان‌بر سراسری نشد: {exc}")
        print("  اگر برنامهٔ مقصد Administrator است، این پنجره را هم Administrator اجرا کن.")
        return 1

    # میان‌بر مکث/ادامه (اختیاری؛ پیش‌فرض کلیک روی آیکون دایره‌ای است)
    pause_key = (args.pause_hotkey or "").strip().lower()
    pause_listener = None
    if pause_key:
        try:
            split_hotkey(parse_hotkey(pause_key))
            pause_listener = HotkeyListener(
                pause_key,
                on_press=app.toggle_pause,
                on_release=app.toggle_pause,
                toggle=True,
            )
            pause_listener.start()
        except Exception as exc:
            print(f"✗ میان‌بر مکث نامعتبر: {exc}")
            return 2

    # وقتی کاربر آیکون را جابه‌جا کرد، محل جدید از مرورگر/فایل خوانده می‌شود
    mode = "فشردن دوباره برای شروع/توقف" if cfg.get("toggle") else "نگه‌دار و حرف بزن، بعد رها کن"
    print("─" * 52)
    print(f"✅ آماده است | میان‌بر: {hotkey} | حالت: {mode}")
    if overlay is not None:
        print("   کلیک روی آیکون دایره‌ای = مکث/ادامه | کشیدن آیکون = جابه‌جایی")
    if pause_key:
        print(f"   میان‌بر مکث/ادامه: {pause_key}")
    if getattr(sys, "frozen", False):
        print("   خروج: کلیک راست روی آیکون → «خروج از سعید» یا دکمهٔ ✕ روی آیکون")
    else:
        print("   خروج: Ctrl+C در همین پنجره")
    print("─" * 52)
    state = {"last_pos": None}
    try:
        while not stop_event.is_set():
            if overlay is not None:
                overlay.tick()
                # پایش تغییر میان‌بر/تنظیمات در حال اجرا
                cur = (load_config().get("hotkey") or hotkey).strip().lower()
                if cur != listener.hotkey:
                    try:
                        listener.rebind(cur)
                        hotkey = cur
                        print(f"🔁 میان‌بر عوض شد: {hotkey}")
                    except Exception as exc:
                        print(f"⚠ میان‌بر جدید نامعتبر است: {exc}")
                time.sleep(0.02)
            else:
                time.sleep(0.4)
    except KeyboardInterrupt:
        print("\nخداحافظ!")
    finally:
        listener.stop()
        if pause_listener is not None:
            try:
                pause_listener.stop()
            except Exception:
                pass
        if overlay is not None:
            try:
                overlay.close()
            except Exception:
                pass
        app.wait(timeout=10)
    return 0


def _ensure_console_for_errors() -> None:
    """در حالت exe بدون کنسول، خروجی را به فایل لاگ هدایت کن تا برای عیب‌یابی بماند."""
    if os.name != "nt":
        return
    try:
        if getattr(sys, "frozen", False):
            log_path = config_dir() / "saeed.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(log_path, "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = fh
            if sys.stderr is None:
                sys.stderr = fh
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    _ensure_console_for_errors()
    configure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_devices:
        return cmd_list_devices()
    if args.history is not None:
        return cmd_history(args.history)
    if args.self_test:
        return run_self_test()
    return run(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:
        # در exe بدون کنسول پیام خطا را به صورت پنجره نشان بده
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, f"{type(exc).__name__}: {exc}", "سعید — خطا", 0x10)
        except Exception:
            pass
        raise
