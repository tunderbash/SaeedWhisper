# -*- coding: utf-8 -*-
"""کنترل مدیای در حال پخش (مکث هنگام ضبط، ادامه بعد از پایان).

از Windows Core Audio (pycaw) استفاده می‌کند:
- هر Session صوتی که در حال پخش فعال است و صدا دارد (Peak > 0) مکث می‌شود.
- بعد از پایان ضبط/تبدیل، همان‌ها ادامه داده می‌شوند.
اگر pycaw نصب نباشد یا خطا بدهد، بی‌صدا هیچ کاری نمی‌کند و برنامهٔ اصلی کار می‌کند.
"""

from __future__ import annotations

import threading

# برنامه‌هایی که صدایشان «مدیا» حساب می‌شود
_MEDIA_HINTS = (
    "spotify", "telegram", "chrome", "msedge", "firefox", "brave", "opera",
    "vlc", "wmplayer", "music", "video", "foobar", "aimp", "potplayer",
    "mpv", "kodi", "youtube", "soundcloud", "itunes", "applemusic",
    "audacity", "obs", "zoom", "whatsapp", "telegramweb", "discord",
)


class MediaPauser:
    """مدیای در حال پخش را مکث می‌کند و بعد از پایان کار ادامه می‌دهد."""

    def __init__(self, log=print):
        self.log = log
        self._lock = threading.Lock()
        self._paused: list = []  # [(identifier, SimpleAudioVolume)]
        self._monitor_stop = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._monitor_ident = None
        self._pre_paused = None  # پخش‌کننده‌ای که خودمان قبلش مکث بودیم

    @staticmethod
    def _sessions():
        from pycaw.pycaw import AudioUtilities

        return AudioUtilities.GetAllSessions()

    @staticmethod
    def _name(session) -> str:
        try:
            return session.Process.name().lower() if session.Process else "system"
        except Exception:
            return "?"

    @staticmethod
    def _peak(session) -> float:
        try:
            from pycaw.pycaw import IAudioMeterInformation

            return float(session._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue())
        except Exception:
            return 0.0

    def _playing_audible(self):
        """[(session, name)] برای نشست‌هایی که در حال پخش‌اند و صدا دارند."""
        out = []
        for s in self._sessions():
            try:
                if s.State != 1:  # AudioSessionState.Active
                    continue
                # فقط برنامه‌های مدیا/مرورگر/پیام‌رسان؛ نه صدای سیستم/خودمان
                name = self._name(s)
                if not any(h in name for h in _MEDIA_HINTS):
                    continue
                if self._peak(s) < 0.0005:
                    continue
                out.append((s, name))
            except Exception:
                continue
        return out

    @staticmethod
    def _is_paused(session) -> bool:
        try:
            return bool(session.SimpleAudioVolume.GetMute())  # جایگزین نیست
        except Exception:
            return False

    # ----------------------------------------------------------- API
    def pause(self) -> None:
        """پخش فعال را مکث می‌کند (قبل از شروع ضبط)."""
        try:
            with self._lock:
                self._paused = []
                for s, name in self._playing_audible():
                    try:
                        vol = s.SimpleAudioVolume
                        if vol is None:
                            continue
                        vol.SetMasterVolume(0.0)  # سکوت موقت
                        self._paused.append((vol, name))
                    except Exception:
                        continue
                if self._paused:
                    names = ", ".join(sorted({n for _, n in self._paused}))
                    self.log(f"⏸ مدیا مکث شد: {names}")
        except Exception:
            # pycaw نبود / خطا → بی‌صدا رد شو
            pass

    def resume(self) -> None:
        """مدیایی که خودمان مکث کردیم را برمی‌گرداند."""
        try:
            with self._lock:
                items, self._paused = self._paused, []
            for vol, name in items:
                try:
                    vol.SetMasterVolume(1.0)
                except Exception:
                    continue
            if items:
                names = ", ".join(sorted({n for _, n in items}))
                self.log(f"▶️ مدیا ادامه یافت: {names}")
        except Exception:
            pass

    def close(self) -> None:
        self.resume()
