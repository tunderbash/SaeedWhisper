# Saeed 🎙

A simple **speech-to-text** tool for Windows: wherever you type (OpenCode, browser, CRM, Word, Telegram, …), hold a hotkey, speak, release — and the text is pasted right there.

**Persian is the primary language** (forced Persian prompt for maximum accuracy), with **English as the second language** handled automatically: when the speech isn't Persian it falls back to automatic language detection so English sentences come out clean.

- **Offline, no API key** — powered by [faster-whisper](https://github.com/SYSTRAN/faster-whisper) on Windows CPU
- **Persian-first, English second** — Persian is tried first with a Persian prompt/hotwords; non-Persian speech is re-transcribed with auto language detection
- **Global** — works in any window and any app
- **Lightweight & self-contained** — a single Python script plus a floating Liquid Glass orb
- No TTS; just your voice → text

## Requirements

- Windows 10/11
- Python 3.10 or newer (tested on 3.15)

## Install

Open a terminal in the project folder and run:

```powershell
python -m pip install -r requirements.txt
```

On first run the `small` model (~480 MB) is downloaded to `%USERPROFILE%\.cache\huggingface`; after that it works fully offline. For a faster start use `--model tiny` or `--model base` (less accurate, lighter). Install `Pillow` (included in requirements) for the Liquid Glass icon; without it the orb falls back to plain tkinter shapes.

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
- **No black/cmd window opens** — only a small **glass orb** appears and stays on screen.
- The **✕** button at the orb's top-right corner **fully quits the app** (no dialog, no confirmation).
- Right-clicking the orb also shows a menu with “Pause / Resume” and “Exit Saeed”.
- To auto-start with Windows, put a shortcut to `Saeed.exe` in `shell:startup`.
- To build it yourself: `python build_exe.py` (requires PyInstaller).

### Floating Liquid Glass orb 🔴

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
- **Click the orb = start/stop recording:** one click starts listening (red orb), click again to stop and transcribe; when paused (blue ⏸), a click resumes. Right-click the orb → menu with “Start / Stop”, “Pause / Resume”, “Exit Saeed”. You can also set a pause hotkey with `--pause-hotkey "f10"`.
- **Drag the orb = move it:** grab it with the mouse and drop it anywhere; the position is saved to `%APPDATA%\SaeedVoice\overlay_pos.json` and restored next time. (A short click and a drag are told apart.)
- **At idle the gray mic orb stays visible** (never hidden), adds nothing to the taskbar, and has no console window.
- `--no-overlay` disables the orb.
- The Liquid Glass look (blurred real desktop behind the orb, rim light, gloss, state-colored glow) is rendered with Pillow; without Pillow the orb falls back to simple tkinter shapes.
- It adapts itself to non-100% Windows DPI scaling.
- In the exe build, the app log is written to `%APPDATA%\SaeedVoice\saeed.log` (for troubleshooting).

> If the target window runs as Administrator, run `saeed.py` (or `Saeed.exe`) as Administrator too, so the hotkey and paste work.

## Options

| Option | Purpose |
|---|---|
| `--hotkey "ctrl+space"` or `--hotkey "f9"` | Change the hotkey (default `right ctrl`) |
| `--toggle` | Press once to start and again to stop, instead of hold-to-talk |
| `--model tiny` / `base` / `small` / `medium` | Pick the model (default `small`) |
| `--language auto` | Default `auto`: Persian first, English as second language (`fa` = Persian only, `en` = English only) |
| `--device 1` | Select a microphone by index |
| `--list-devices` | List available microphones |
| `--history 10` | Show the last 10 transcriptions |
| `--no-paste` | Only print the text, don't paste |
| `--no-beep` | Turn off beeps |
| `--no-overlay` | Turn off the floating orb |
| `--pause-hotkey "f10"` | Pause/resume hotkey (default: click the orb) |

Settings are stored in `%APPDATA%\SaeedVoice\config.json` and the last 50 transcriptions in `%APPDATA%\SaeedVoice\history.json`.

## OpenCode Desktop plugin (Skydive-style voice) 🧩

`plugin/saeed-voice/` is an OpenCode V2 desktop plugin that turns Saeed into a talk-to-your-assistant orb inside the app:

- **Hold `right ctrl`** (or click the floating orb) → speak → release: the transcript goes into the message composer.
- **Voice conversation** (`mod+shift+space`, or `/saeed-talk` with a question typed in the composer): the plugin asks your active assistant session, reads the reply aloud in Persian/English, and listens again for the next turn.
- **`/saeed`** / `mod+shift+v` toggles a quick recording; **`mod+shift+alt+v`** asks the text already typed in the composer and reads the answer.
- A floating Liquid Glass orb in the bottom-right corner shows idle / recording (voice-reactive bars) / transcribing / thinking / speaking / done / error; the titlebar pill and composer pill show the same state.
- A **سعید** side panel holds quick settings (talk vs. conversation mode, spoken replies, whisper model) and the last heard text/reply.

It runs a warm Python worker (`plugin/saeed-voice/worker.py`, offline `faster-whisper` with silence gating and repeat-hallucination cleanup) and speaks with `edge-tts` (Persian Dilara / English Aria) through the host's `Audio` service, so replies are natural instead of the robotic OS voices. The voice session inherits the model currently picked in the composer.

Try it without installing:

```powershell
& "$env:LOCALAPPDATA\Programs\ai.opencode.desktop\opencode-desktop.exe" --plugin-dir "C:\Users\tunderbash\Desktop\SaeedVoice\plugin\saeed-voice"
```

Install: copy the `plugin/saeed-voice` folder to `~/.config/opencode/plugins/saeed-voice` (or add `{ "package": "C:\\Users\\tunderbash\\Desktop\\SaeedVoice\\plugin\\saeed-voice" }` under `"plugins"` in `opencode.json`) and approve it in Settings › Extensions › Plugins. Python 3 with `faster-whisper`, `numpy`, `edge_tts` and `keyboard` is required.

## Tests

```powershell
python saeed.py --self-test
python tests\test_saeed.py
python tests\test_overlay.py
```

All three run without a microphone and without downloading a model.

## Troubleshooting

- **Hotkey doesn't work:** run the terminal as Administrator; or another app (Windows language layer / keyboard software) may have grabbed the key → try `--hotkey "ctrl+alt+space"`.
- **App printed "goodbye" immediately:** that message only appears on `Ctrl+C` or when the console window closes. If the OpenCode terminal hides the window in the background, the app exits; run it in a standalone **cmd** window: `py saeed.py`. Keep the cmd window open while testing.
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
