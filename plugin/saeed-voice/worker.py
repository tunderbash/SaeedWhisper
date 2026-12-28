#!/usr/bin/env python3
"""Saeed Voice worker: persistent offline transcriber + TTS + optional global hotkey.

Line-based JSON protocol on stdin/stdout, started by the OpenCode plugin (init.js):

    {"id":1,"cmd":"ping"}                       -> {"id":1,"ok":true,"pong":true}
    {"id":2,"cmd":"transcribe","path":"a.wav"}  -> {"id":2,"ok":true,"text":"...", "lang":"fa"}
    {"id":3,"cmd":"speak","text":"..."}         -> {"id":3,"ok":true,"path":"...mp3","mime":"audio/mpeg"}
    {"id":4,"cmd":"quit"}

Events (no id): {"event":"ready","secs":..}, {"event":"hotkey","action":"down"|"up"},
{"event":"error","msg":".."}, {"event":"log","msg":".."}.

Run from source:   python -u worker.py --model small --hotkey "right ctrl"
Frozen (dist):     SaeedWorker.exe --model small --hotkey "right ctrl"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import threading
import time
import wave

_emit_lock = threading.Lock()
_stop = threading.Event()


def emit(obj: dict) -> None:
    line = json.dumps(obj, ensure_ascii=False)
    with _emit_lock:
        try:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
        except Exception:
            pass


def _temp_dir() -> str:
    d = os.path.join(tempfile.gettempdir(), "saeed-voice")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


# ---------------------------------------------------------------------------
# Windows runtime DLL workaround (ctranslate2 + old MSVCP140 on Windows)
# ---------------------------------------------------------------------------
_DLL_DIRS_KEPT: list = []


def _preload_newer_msvc_runtime() -> None:
    if os.name != "nt":
        return
    try:
        import importlib.util

        spec = importlib.util.find_spec("PySide6")
        if not spec or not spec.submodule_search_locations:
            return
        pyside_dir = str(list(spec.submodule_search_locations)[0])
        if not os.path.exists(os.path.join(pyside_dir, "msvcp140.dll")):
            return
        _DLL_DIRS_KEPT.append(os.add_dll_directory(pyside_dir))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Text cleanup
# ---------------------------------------------------------------------------
_FA_MAP = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ڪ": "ک", "ة": "ه", "ۀ": "ه", "\u0640": None})
_PERSIAN_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def clean_text(text: str | None) -> str:
    text = (text or "").translate(_FA_MAP)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def persian_ratio(text: str) -> float:
    fa = len(_PERSIAN_RE.findall(text or ""))
    en = len(_LATIN_RE.findall(text or ""))
    total = fa + en
    return (fa / total) if total else 0.0


FA_PROMPT = (
    "سلام، این یک متن فارسی است. لطفاً جمله‌ها را با علائم نگارشی درست بنویس. "
    "اسم ابزار «سعید» است."
)
FA_HOTWORDS = (
    "سعید، ابزار، تست، لطفاً، فارسی، بنویس، امروز، اوپن‌کد، پلاگین، پروژه، کد، "
    "ایجنت، ترمینال، فایل، خطا، درست کن، ادامه بده"
)
EN_PROMPT = "Transcribe the English speech with correct punctuation. The assistant is named Saeed."


# ---------------------------------------------------------------------------
# Audio helpers
# ---------------------------------------------------------------------------
SAMPLE_RATE = 16000


def read_wav(path: str):
    import numpy as np

    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        width = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width == 2:
        audio = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0
    elif width == 4:
        audio = np.frombuffer(raw, dtype="<i4").astype("float32") / 2147483648.0
    else:
        audio = (np.frombuffer(raw, dtype=np.uint8).astype("float32") - 128.0) / 128.0
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1).astype("float32")
    if sr != SAMPLE_RATE and len(audio) > 1:
        n_out = max(1, int(round(len(audio) * SAMPLE_RATE / float(sr))))
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False, dtype="float64")
        x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False, dtype="float64")
        audio = np.interp(x_new, x_old, audio).astype("float32")
    return np.ascontiguousarray(audio)


def has_speech(audio) -> bool:
    """True when the clip carries actual speech-like energy, not room silence."""
    import numpy as np

    if len(audio) < 1600:  # < 0.1 s
        return False
    hop = 320
    n = len(audio) // hop
    frames = audio[: n * hop].reshape(n, hop).astype("float64")
    rms = np.sqrt((frames * frames).mean(axis=1))
    peak = float(rms.max())
    if peak < 0.012:
        return False
    loud = float((rms > max(0.008, peak * 0.12)).sum()) / max(1, n)
    return loud >= 0.04


def trim_silence(audio, threshold: float = 0.006, margin: float = 0.15):
    """Drop leading/trailing silence so utterances transcribe faster and cleaner."""
    import numpy as np

    if len(audio) < 1600:
        return audio
    hop = 320  # 20 ms at 16 kHz
    n = len(audio) // hop
    if n < 2:
        return audio
    frames = audio[: n * hop].reshape(n, hop).astype("float64")
    rms = np.sqrt((frames * frames).mean(axis=1))
    peak = float(rms.max())
    if peak <= 1e-4:
        return audio[:0]
    th = max(threshold, peak * 0.08)
    active = np.nonzero(rms > th)[0]
    if len(active) == 0:
        return audio[:0]
    pad = max(1, int(margin / 0.02))
    start = max(0, int(active[0]) - pad) * hop
    end = min(len(audio), (int(active[-1]) + pad + 1) * hop)
    return np.ascontiguousarray(audio[start:end])


def collapse_repeats(text: str) -> str:
    """Whisper loops on near-silence ('word word word ...'); collapse or drop them."""
    tokens = (text or "").split()
    if len(tokens) < 6:
        return text
    out: list[str] = []
    i = 0
    while i < len(tokens):
        matched = False
        for n in (1, 2, 3, 4):
            if i + 2 * n <= len(tokens):
                unit = tokens[i : i + n]
                k = 1
                while i + (k + 1) * n <= len(tokens) and tokens[i + k * n : i + (k + 1) * n] == unit:
                    k += 1
                if k >= 3:
                    out.extend(unit)
                    i += k * n
                    matched = True
                    break
        if not matched:
            out.append(tokens[i])
            i += 1
    result = " ".join(out)
    # A loop that swallowed most of the transcript is a hallucination, not speech.
    if len(out) <= max(4, len(tokens) * 0.25):
        return ""
    return result


# ---------------------------------------------------------------------------
# Whisper (resident model, fast greedy-first decoding, Persian-first)
# ---------------------------------------------------------------------------
class Transcriber:
    def __init__(self, model_name: str):
        if os.name == "nt":
            _preload_newer_msvc_runtime()
        from faster_whisper import WhisperModel

        threads = min(8, os.cpu_count() or 4)
        self.model = WhisperModel(
            model_name, device="cpu", compute_type="int8", cpu_threads=threads
        )
        self.use_vad = False
        try:
            import onnxruntime  # noqa: F401

            self.use_vad = True
        except Exception:
            self.use_vad = False
        self._lock = threading.Lock()

    def _run(self, audio, lang: str, beam_size: int = 1):
        kwargs = dict(
            language=lang,
            vad_filter=self.use_vad,
            beam_size=beam_size,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            without_timestamps=True,
            no_speech_threshold=0.6,
        )
        if lang == "fa":
            kwargs["initial_prompt"] = FA_PROMPT
            kwargs["hotwords"] = FA_HOTWORDS
        elif lang == "en":
            kwargs["initial_prompt"] = EN_PROMPT
        segments, _info = self.model.transcribe(audio, **kwargs)
        return clean_text(" ".join(segment.text for segment in segments))

    def _run_safe(self, audio, lang: str) -> str:
        try:
            return self._run(audio, lang)
        except Exception:
            try:
                return self._run(audio, lang, beam_size=3)
            except Exception as exc:
                emit({"event": "log", "msg": f"transcribe failed ({lang}): {exc}"})
                return ""

    def transcribe(self, path: str, language: str = "auto") -> tuple[str, str]:
        raw = read_wav(path)
        if not has_speech(raw):
            return "", "fa"
        audio = trim_silence(raw)
        if len(audio) < 1600:
            return "", "fa"
        lang = (language or "auto").strip().lower()
        with self._lock:
            if lang in ("", "auto"):
                # Persian first: force fa with the Persian prompt; if the result is
                # mostly Latin, retry once with English so English speech stays English.
                text = collapse_repeats(self._run_safe(audio, "fa"))
                if text and persian_ratio(text) >= 0.35:
                    return text, "fa"
                if text and not _LATIN_RE.search(text):
                    return text, "fa"
                en = collapse_repeats(self._run_safe(audio, "en"))
                if en and persian_ratio(en) < persian_ratio(text):
                    return en, "en"
                return text, "fa"
            text = collapse_repeats(self._run_safe(audio, lang))
            return text, lang


# ---------------------------------------------------------------------------
# TTS: edge-tts (natural Persian, online) with a tiny local cache
# ---------------------------------------------------------------------------
DEFAULT_VOICE = "fa-IR-DilaraNeural"
EN_VOICE = "en-US-AriaNeural"


def _voice_for(text: str, voice: str = "") -> str:
    if voice:
        return voice
    return EN_VOICE if persian_ratio(text) < 0.35 else DEFAULT_VOICE


def _cache_key(text: str, voice: str) -> str:
    import hashlib

    return hashlib.sha1((voice + "|" + text).encode("utf-8")).hexdigest()[:20]


def synth_speech(text: str, out_path: str, voice: str, rate: str = "+10%") -> None:
    import asyncio

    import edge_tts

    async def _go():
        kwargs = {"voice": voice, "rate": rate}
        comm = edge_tts.Communicate(text, **kwargs)
        await comm.save(out_path)

    asyncio.run(_go())


def speak(text: str, voice: str = "") -> dict:
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty text"}
    v = _voice_for(text, voice)
    out_path = os.path.join(_temp_dir(), f"tts_{_cache_key(text, v)}.mp3")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 500:
        return {"ok": True, "path": out_path, "mime": "audio/mpeg", "voice": v, "cached": True}
    tmp = out_path + ".part"
    synth_speech(text, tmp, v)
    if not os.path.exists(tmp) or os.path.getsize(tmp) < 200:
        raise RuntimeError("empty tts output")
    os.replace(tmp, out_path)
    # keep the cache small
    try:
        files = sorted(
            (os.path.join(_temp_dir(), f) for f in os.listdir(_temp_dir()) if f.startswith("tts_")),
            key=os.path.getmtime,
            reverse=True,
        )
        for old in files[60:]:
            os.remove(old)
    except Exception:
        pass
    return {"ok": True, "path": out_path, "mime": "audio/mpeg", "voice": v}


# ---------------------------------------------------------------------------
# Global hotkey (hold right ctrl to talk, like the desktop app)
# ---------------------------------------------------------------------------
def start_hotkey(combo: str) -> None:
    try:
        import keyboard as kb
    except Exception as exc:
        emit({"event": "log", "msg": f"keyboard module unavailable: {exc}"})
        return
    state = {"down": False, "at": 0.0}

    def on_down(_evt=None):
        now = time.time()
        if state["down"] or now - state["at"] < 0.25:
            return
        state["down"] = True
        state["at"] = now
        emit({"event": "hotkey", "action": "down"})

    def on_up(_evt=None):
        if not state["down"]:
            return
        state["down"] = False
        emit({"event": "hotkey", "action": "up"})

    try:
        if combo.strip().lower() in ("right ctrl", "rightctrl", "rctrl"):
            kb.on_press_key("right ctrl", on_down, suppress=False)
            kb.on_release_key("right ctrl", on_up, suppress=False)
        else:
            kb.add_hotkey(combo, on_down, suppress=False, trigger_on_release=False)
            kb.on_release_key(combo.split("+")[-1].strip(), on_up, suppress=False)
        emit({"event": "log", "msg": f"hotkey hooked: {combo}"})
    except Exception as exc:
        emit({"event": "log", "msg": f"hotkey hook failed: {exc}"})


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="small")
    ap.add_argument("--hotkey", default="")
    ap.add_argument("--voice", default="")
    ap.add_argument("--parent-pid", type=int, default=0)
    args, _unknown = ap.parse_known_args()

    if args.parent_pid:
        def _watch_parent():
            while not _stop.is_set():
                time.sleep(3.0)
                if os.name == "nt":
                    try:
                        import ctypes

                        SYNCHRONIZE = 0x00100000
                        h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, args.parent_pid)
                        if not h:
                            _stop.set()
                            os._exit(0)
                        ctypes.windll.kernel32.CloseHandle(h)
                    except Exception:
                        pass

        threading.Thread(target=_watch_parent, daemon=True).start()

    started = time.time()
    try:
        transcriber = Transcriber(args.model)
    except Exception as exc:
        emit({"event": "error", "msg": f"model load failed: {exc}"})
        return
    emit({"event": "ready", "model": args.model, "secs": round(time.time() - started, 2)})
    if args.hotkey:
        threading.Thread(target=start_hotkey, args=(args.hotkey,), daemon=True).start()

    def do_speak(req_id, text, voice):
        try:
            res = speak(text, voice or args.voice)
            emit({"id": req_id, **res})
        except Exception as exc:
            emit({"id": req_id, "ok": False, "error": str(exc)})

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except Exception:
            continue
        req_id = req.get("id")
        cmd = req.get("cmd")
        if cmd == "ping":
            emit({"id": req_id, "ok": True, "pong": True})
        elif cmd == "transcribe":
            t0 = time.time()
            try:
                text, lang = transcriber.transcribe(req.get("path") or "", req.get("language") or "auto")
                emit({"id": req_id, "ok": True, "text": text, "lang": lang, "secs": round(time.time() - t0, 2)})
            except Exception as exc:
                emit({"id": req_id, "ok": False, "error": str(exc)})
        elif cmd == "speak":
            threading.Thread(
                target=do_speak,
                args=(req_id, req.get("text") or "", req.get("voice") or ""),
                daemon=True,
            ).start()
        elif cmd == "quit":
            break
    _stop.set()
    emit({"event": "bye"})


if __name__ == "__main__":
    main()
