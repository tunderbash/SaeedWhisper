# Saeed 🎙

**English** | [فارسی](#فارسی)

A simple **speech-to-text** tool for Windows: wherever you type (OpenCode, browser, CRM, Word, Telegram, …), hold a hotkey, speak, release — and the Persian/English text is pasted right there.

- **Offline, no API key** — powered by [faster-whisper](https://github.com/SYSTRAN/faster-whisper) on Windows CPU
- **Persian first, English alongside** — language is detected automatically; Persian gets a Persian prompt for accuracy and English sentences come out clean too
- **Global** — works in any window and any app
- **Lightweight & self-contained** — a single Python script (plus a floating glass icon)
- No TTS; just your voice → text

## Requirements

- Windows 10/11
- Python 3.10 or newer (tested on 3.15)

## Install

Open a terminal in the project folder and run:

```powershell
python -m pip install -r requirements.txt
```

On first run the `small` model (~480 MB) is downloaded to `%USERPROFILE%\.cache\huggingface`; after that it works fully offline. For a faster start use `--model tiny` or `--model base` (less accurate, lighter). Install `Pillow` (included in requirements) for the Liquid Glass icon; without it the icon falls back to a plain tkinter look.

## Run

```powershell
python saeed.py
```

or simply double-click `run.bat`.

1. Hold **Right Ctrl** and speak.
2. Release; a few seconds later the text is pasted into the focused field.
3. Quit: `Ctrl+C` in that window.

### Run without a console (Saeed.exe) ⚡

A ready-made Windows build that needs neither Python nor a cmd window:

- Grab **`Saeed.exe`** from the `dist` folder (or the GitHub Releases page) and double-click it anywhere.
- **No black/cmd window opens** — only a small **glass circular icon** appears and stays on screen.
- The **✕** button at the icon's top-right corner **fully quits the app** (no dialog, no confirmation).
- Right-clicking the icon also shows a menu with “Pause / Resume” and “Exit Saeed”.
- To auto-start with Windows, put a shortcut to `Saeed.exe` in `shell:startup`.
- To build it yourself: `python build_exe.py` (requires PyInstaller).

### Floating Liquid Glass icon 🔴

A **floating glass orb on the desktop** (always on top of all windows) is always visible and shows the current state:

| State | Orb color | Indicator |
|---|---|---|
| Idle / ready | gray glass | white microphone |
| Recording | pulsing red glass | 5 white bars that rise/fall with your voice level (Google-style equalizer) + a halo that grows with sound |
| Transcribing | orange glass | spinner + three dots |
| Pasted | green glass | white check mark (brief, then back to idle) |
| Error / silence | red glass | exclamation mark (brief, then back to idle) |
| Paused | blue glass | ⏸ pause bars |

- **✕ on the orb = quit the app completely.**
- **Click the orb = pause/resume:** one click pauses (the **blue** ⏸ orb stays on screen); the app stays running but won't start new recordings. Click again to resume. You can also set a pause hotkey with `--pause-hotkey "f10"`.
- **Drag the orb = move it:** grab it with the mouse and drop it anywhere; the position is saved to `%APPDATA%\SaeedVoice\overlay_pos.json` and restored next time. (A short click and a drag are told apart.)
- **At idle the gray mic orb stays visible** (never hidden), adds nothing to the taskbar, and has no console window.
- `--no-overlay` disables the orb.
- The Liquid Glass look (blurred real desktop behind the orb, rim light, gloss, state-colored glow) is rendered with Pillow; without Pillow the icon falls back to simple tkinter shapes.
- It adapts itself to non-100% Windows DPI scaling.
- In the exe build, the app log is written to `%APPDATA%\SaeedVoice\saeed.log` (for troubleshooting).

> If the target window runs as Administrator, run `saeed.py` (or `Saeed.exe`) as Administrator too, so the hotkey and paste work.

## Options

| Option | Purpose |
|---|---|
| `--hotkey "ctrl+space"` or `--hotkey "f9"` | Change the hotkey (default `right ctrl`) |
| `--toggle` | Press once to start and again to stop, instead of hold-to-talk |
| `--model tiny` / `base` / `small` / `medium` | Pick the model (default `small`) |
| `--language auto` | Automatic language detection — default `auto`: Persian and English together (Persian preferred; `fa` = Persian only, `en` = English only) |
| `--device 1` | Select a microphone by index |
| `--list-devices` | List available microphones |
| `--history 10` | Show the last 10 transcriptions |
| `--no-paste` | Only print the text, don't paste |
| `--no-beep` | Turn off beeps |
| `--no-overlay` | Turn off the floating orb |
| `--pause-hotkey "f10"` | Pause/resume hotkey (default: click the orb) |

Settings are stored in `%APPDATA%\SaeedVoice\config.json` and the last 50 transcriptions in `%APPDATA%\SaeedVoice\history.json`.

## Tests

```powershell
python saeed.py --self-test
python tests\test_saeed.py
python tests\test_overlay.py
```

All three run without a microphone and without downloading a model.

## Troubleshooting

- **Hotkey doesn't work:** run the terminal as Administrator; or another app (Windows language layer / keyboard software) may have grabbed the key → try `--hotkey "ctrl+alt+space"`.
- **Why did the app say “خداحافظ!” (goodbye) immediately?** That message only appears on `Ctrl+C` or when the console window closes. If the OpenCode terminal hides the window in the background, the app exits; run it in a standalone **cmd** window: `py saeed.py`. Keep the cmd window open while testing.
- **Right Ctrl and Left Ctrl get mixed up?** Saeed only listens to the right-hand key (the shared scan code 29 isn't enough for both); Left Ctrl does nothing.
- **Persian letters show as question marks in cmd:** run `chcp 65001` in that cmd or use `run.bat` (it sets UTF-8). Output in files/other windows is fine.
- **Microphone not found / silence:** the app auto-selects a working input device at startup (some laptop Intel Smart Sound mics deliver silence at 16 kHz / default rate). You can still list devices with `python saeed.py --list-devices` and force one with `--device <index>`.
- **Model won't download:** check internet/sanctions; you can download the model manually from HuggingFace (or `hf-mirror.com`) and pass a local folder with `--model "C:\path\to\faster-whisper-small"`.
- **Wrong text:** `--model medium` is more accurate but slower and heavier (~1.5 GB).
- **Install fails on very new Python (e.g. 3.15):** the `av` package may lack a prebuilt wheel and fail to build from source. Fix: use Python 3.12/3.13, or install prebuilt packages separately: `pip install sounddevice keyboard pyperclip numpy av ctranslate2 tokenizers huggingface_hub` then `pip install faster-whisper --no-deps`. `onnxruntime` (only for VAD) has no 3.15 wheel; the app works without it.
- **Crash loading the model on Windows (access violation in MSVCP140.dll):** the system Visual C++ Runtime is older than the one ctranslate2 was built with. Saeed loads a newer one from next to PySide6 if installed; otherwise install the latest “Microsoft Visual C++ Redistributable (x64)” from Microsoft.
- **`open() got an unexpected keyword argument 'metadata_errors'`:** `av` 19 is incompatible with faster-whisper 1.2; Saeed no longer uses `av` for transcription (recorded audio goes straight to the model), so you shouldn't see this. If you do, an older Saeed build is running.
- **Orb doesn't appear:** if `tkinter` is missing from the Python install, the orb silently disables itself and the main app still works. `--no-overlay` turns it off too. If it hides behind a window, that window must not be “Always on top”.

## License

MIT — see [LICENSE](LICENSE).

---

## فارسی

**English** | [فارسی](#فارسی)

ابزار سادهٔ **تبدیل گفتار به متن** برای ویندوز: هر جا که تایپ می‌کنی (OpenCode، مرورگر، CRM، ورد، تلگرام و…) یک کلید میان‌بر را نگه می‌داری، حرف می‌زنی، رها می‌کنی؛ متن فارسی/انگلیسی همان‌جا پیست می‌شود.

- **آفلاین و بدون API key** — با [faster-whisper](https://github.com/SYSTRAN/faster-whisper) روی CPU ویندوز
- **فارسی اول، انگلیسی کنارش** — زبان خودکار تشخیص داده می‌شود؛ فارسی با راهنمای فارسی دقیق‌تر می‌شود و جملهٔ انگلیسی هم بدون مشکل نوشته می‌شود
- **سراسری** — در هر پنجره و برنامه‌ای کار می‌کند
- **سبک و مستقل** — یک اسکریپت پایتون (به‌همراه آیکون شیشه‌ای شناور)
- بدون TTS؛ فقط حرف زدن تو → متن

### پیش‌نیازها

- ویندوز ۱۰/۱۱
- Python 3.10 یا بالاتر (روی 3.15 تست شده)

### نصب

در پوشهٔ پروژه یک ترمینال باز کن و بزن:

```powershell
python -m pip install -r requirements.txt
```

بار اول اجرا، مدل `small` (حدود ۴۸۰ مگابایت) دانلود و در `%USERPROFILE%\.cache\huggingface` ذخیره می‌شود؛ بعد از آن کاملاً آفلاین کار می‌کند. برای شروع سریع‌تر می‌توانی از `--model tiny` یا `--model base` استفاده کنی (کم‌دقت‌تر، سبک‌تر). برای ظاهر شیشهٔ مایع، `Pillow` را نصب کن (در requirements هست)؛ بدون آن آیکون به شکل سادهٔ tkinter برمی‌گردد.

### اجرا

```powershell
python saeed.py
```

یا فقط روی `run.bat` دوبار کلیک کن.

1. کلید میان‌بر **Right Ctrl** را نگه دار و صحبت کن.
2. رها کن؛ چند ثانیه بعد متن در کادر فعال پیست می‌شود.
3. خروج: `Ctrl+C` در همان پنجره.

#### دانلود و اجرای بدون کنسول (Saeed.exe) ⚡

نسخهٔ آمادهٔ ویندوز بدون نیاز به پایتون یا پنجرهٔ cmd:

- فایل **`Saeed.exe`** را از پوشهٔ `dist` (یا از صفحهٔ Releases در گیت‌هاب) بردار و هر جا خواستی دوبار کلیک کن.
- پنجرهٔ مشکی/cmd **باز نمی‌شود**؛ فقط یک **آیکون دایره‌ای شیشه‌ای کوچک** روی صفحه می‌آید و همیشه همان‌جا می‌ماند.
- دکمهٔ **✕** گوشهٔ بالا-راست آیکون = **خاموش کردن کامل برنامه** (بدون هیچ پنجره یا تأییدی).
- کلیک راست روی آیکون هم منوی «مکث / ادامه» و «خروج از سعید» را نشان می‌دهد.
- برای اجرای خودکار در استارتاپ ویندوز، میان‌بر `Saeed.exe` را در `shell:startup` بگذار.
- اگر خواستی خودت از سورس بسازی: `python build_exe.py` (PyInstaller لازم است).

#### آیکون دایره‌ای شیشهٔ مایع (Liquid Glass) 🔴

یک **گوی شیشه‌ای شناور روی دسکتاپ** (همیشه روی همهٔ پنجره‌ها) همیشه روی صفحه است و وضعیت را نشان می‌دهد:

| وضعیت | رنگ گوی | نشانه |
|---|---|---|
| عادی/آماده (وقتی کاری نمی‌کنی) | شیشهٔ خاکستری | میکروفن سفید |
| در حال ضبط | شیشهٔ قرمز تپنده | ۵ میلهٔ سفید که با بلندی صدای تو بالا/پایین می‌رود (مثل اکولایزر گوگل) + هاله‌ای که با صدا بزرگ‌تر می‌شود |
| در حال تبدیل به متن | شیشهٔ نارنجی | چرخنده + سه نقطه |
| متن پیست شد | شیشهٔ سبز | تیک سفید (کوتاه، بعد به حالت عادی برمی‌گردد) |
| خطا / سکوت | شیشهٔ قرمز | علامت تعجب (کوتاه، بعد به حالت عادی برمی‌گردد) |
| مکث (pause) | شیشهٔ آبی | دو میلهٔ ⏸ |

- **دکمهٔ ✕ گوشهٔ آیکون = خروج کامل از برنامه.**
- **کلیک روی آیکون = مکث/ادامه:** با یک کلیک، برنامه در حالت مکث می‌رود (گوی **آبی** با علامت ⏸)؛ برنامه روشن می‌ماند ولی ضبط جدید شروع نمی‌شود. کلیک دوباره = ادامه. با `--pause-hotkey "f10"` هم می‌توانی میان‌بر مکث تعیین کنی.
- **کشیدن آیکون = جابه‌جایی:** آیکون را با ماوس بگیر و هر جای صفحه ببر؛ محل جدید در `%APPDATA%\SaeedVoice\overlay_pos.json` ذخیره می‌شود و دفعهٔ بعد همان‌جاست. (کلیک کوتاه و کشیدن با هم قاطی نمی‌شوند.)
- **در حالت عادی گوی خاکستری با میکروفن روی صفحه است** (نه مخفی)، ولی در نوار وظیفه چیزی اضافه نمی‌کند و پنجرهٔ کنسول هم ندارد.
- با `--no-overlay` می‌توانی آیکون را خاموش کنی.
- ظاهر Liquid Glass (پس‌زمینهٔ مات‌شدهٔ واقعی پشت گوی، نور لبه، رفلکس براق و هالهٔ رنگی وضعیت) با Pillow ساخته می‌شود؛ بدون Pillow آیکون به شکل سادهٔ tkinter برمی‌گردد.
- اگر ویندوز با DPI غیر ۱۰۰٪ باشد، خودش را با مقیاس تنظیم می‌کند.
- در نسخهٔ exe، لاگ برنامه در `%APPDATA%\SaeedVoice\saeed.log` نوشته می‌شود (برای عیب‌یابی).

> اگر پنجرهٔ مقصد با دسترسی Administrator باز است، `saeed.py` (یا `Saeed.exe`) را هم Administrator اجرا کن تا میان‌بر و پیست کار کند.

### گزینه‌ها

| گزینه | کاربرد |
|---|---|
| `--hotkey "ctrl+space"` یا `--hotkey "f9"` | عوض کردن میان‌بر (پیش‌فرض `right ctrl`) |
| `--toggle` | به‌جای نگه‌داشتن، یک بار بزن برای شروع و بار بعد برای توقف |
| `--model tiny` / `base` / `small` / `medium` | انتخاب مدل (پیش‌فرض `small`) |
| `--language auto` | تشخیص خودکار زبان — پیش‌فرض `auto`: فارسی و انگلیسی کنار هم (فارسی اولویت دارد؛ `fa` = فقط فارسی، `en` = فقط انگلیسی) |
| `--device 1` | انتخاب میکروفن با شماره |
| `--list-devices` | دیدن فهرست میکروفن‌ها |
| `--history 10` | دیدن ۱۰ متن آخر |
| `--no-paste` | فقط نمایش متن، بدون پیست |
| `--no-beep` | خاموش کردن صدای بیپ |
| `--no-overlay` | خاموش کردن آیکون دایره‌ای شناور روی دسکتاپ |
| `--pause-hotkey "f10"` | میان‌بر مکث/ادامه (پیش‌فرض: کلیک روی آیکون دایره‌ای) |

تنظیمات ثابت در `%APPDATA%\SaeedVoice\config.json` و سابقهٔ ۵۰ متن آخر در `%APPDATA%\SaeedVoice\history.json` ذخیره می‌شود.

### تست

```powershell
python saeed.py --self-test
python tests\test_saeed.py
python tests\test_overlay.py
```

هر سه بدون میکروفن و بدون دانلود مدل کار می‌کنند.

### رفع اشکال

- **میان‌بر کار نمی‌کند:** ترمینال را Administrator اجرا کن؛ یا برنامهٔ دیگری مثل لایهٔ زبان ویندوز/نرم‌افزار کیبورد کلید را گرفته باشد → `--hotkey "ctrl+alt+space"` را امتحان کن.
- **چرا برنامه فوراً «خداحافظ!» گفت؟** پیام «خداحافظ!» فقط با `Ctrl+C` یا بستن پنجرهٔ کنسول می‌آید. اگر ترمینال OpenCode پنجره را در پس‌زمینه بکشد، برنامه بسته می‌شود؛ برنامه را در یک پنجرهٔ **cmd** مستقل اجرا کن: `py saeed.py`. برای تست، پنجرهٔ cmd را باز نگه دار.
- **Right Ctrl یا Left Ctrl قاطی می‌شوند؟** سعید فقط کلید سمت راست را می‌شناسد (اسکن‌کد مشترک ۲۹ برای هر دو Ctrl کافی نیست)؛ Left Ctrl هیچ کاری نمی‌کند.
- **در کنسول cmd حروف فارسی علامت سؤال دیده می‌شود:** `chcp 65001` را در همان cmd بزن یا از `run.bat` استفاده کن (خودش UTF-8 را تنظیم می‌کند). خروجی داخل فایل/پنجرهٔ دیگر درست است.
- **میکروفن پیدا نمی‌شود / سکوت است:** برنامه موقع شروع خودش دستگاه ورودی سالم را پیدا و انتخاب می‌کند (بعضی میکروفن‌های Intel Smart Sound در ۱۶ کیلوهرتز/نرخ پیش‌فرض ساکت‌اند). با `python saeed.py --list-devices` فهرست را ببین و با `--device <شماره>` دستگاه را دستی بده.
- **مدل دانلود نمی‌شود:** اینترنت/تحریم را بررسی کن؛ می‌توانی مدل را از HuggingFace (یا `hf-mirror.com`) دستی بگیر و پوشهٔ محلی را با `--model "C:\path\to\faster-whisper-small"` بدهی.
- **متن اشتباه می‌آید:** `--model medium` دقیق‌تر است ولی کندتر و سنگین‌تر (~۱.۵ گیگ).
- **نصب روی Python خیلی جدید گیر می‌کند (مثل 3.15):** بستهٔ `av` ممکن است چرخ آماده نداشته باشد و از سورس ساخته شود که شکست می‌خورد. راه‌حل: یا از Python 3.12/3.13 استفاده کن، یا بسته‌های آماده را جدا نصب کن: `pip install sounddevice keyboard pyperclip numpy av ctranslate2 tokenizers huggingface_hub` و بعد `pip install faster-whisper --no-deps`. بستهٔ `onnxruntime` (فقط برای فیلتر VAD) روی 3.15 نیست؛ برنامه خودش بدون آن کار می‌کند.
- **کرش هنگام لود مدل روی ویندوز (access violation در MSVCP140.dll):** یعنی نسخهٔ Visual C++ Runtime سیستم از نسخه‌ای که ctranslate2 با آن ساخته شده قدیمی‌تر است. سعید خودش نسخهٔ جدیدتر را از کنار PySide6 (اگر نصب باشد) لود می‌کند؛ اگر PySide6 نداری، «Microsoft Visual C++ Redistributable (x64)» جدید را از سایت مایکروسافت نصب کن.
- **پیام `open() got an unexpected keyword argument 'metadata_errors'`:** نسخهٔ `av` 19 با faster-whisper 1.2 ناسازگار است؛ سعید دیگر برای ترنسکریب از `av` استفاده نمی‌کند (صدای ضبط‌شده مستقیم به مدل می‌رود)، پس این خطا نباید ببینی. اگر دیدی یعنی نسخهٔ قدیمی‌تری از سعید اجرا شده.
- **آیکون دایره‌ای ظاهر نمی‌شود:** اگر `tkinter` در نصب پایتون نیست، آیکون خودش بی‌صدا خاموش می‌شود و برنامه اصلی کار می‌کند. با `--no-overlay` هم خاموش می‌شود. اگر پشت پنجره‌ای پنهان شد، آن پنجره نباید حالت «همیشه رو» (Always on top) داشته باشد.

### مجوز

MIT — فایل [LICENSE](LICENSE) را ببین.
