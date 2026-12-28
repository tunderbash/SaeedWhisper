# -*- coding: utf-8 -*-
"""ساخت فایل اجرایی سعید (Saeed.exe) با PyInstaller — بدون پنجرهٔ کنسول."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"

# DLLهای جدید Visual C++ از PySide6 (کنار exe کپی می‌شوند تا ctranslate2 کرش نکند)
PYSIDE = Path(sys.prefix) / "Lib" / "site-packages" / "PySide6"
DLLS = ["msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
        "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll"]
dll_args = []
for d in DLLS:
    p = PYSIDE / d
    if p.exists():
        dll_args += ["--add-binary", f"{p};."]

# دارایی‌های faster_whisper (فایل‌های مدل/توکنایزر)
import faster_whisper
fw_assets = Path(faster_whisper.__file__).parent / "assets"
data_args = ["--add-data", f"{fw_assets};faster_whisper/assets"]

hidden = [
    "faster_whisper", "ctranslate2", "tokenizers", "huggingface_hub",
    "av", "sounddevice", "keyboard", "pyperclip", "numpy", "tkinter",
    "saeed_overlay", "onnxruntime", "cffi", "_cffi_backend",
]
excludes = ["PySide6", "PyQt5", "PyQt6", "matplotlib", "scipy", "pytest",
            "torch", "transformers", "IPython", "pandas"]

cmd = [
    sys.executable, "-m", "PyInstaller",
    "--noconfirm", "--clean", "--onefile", "--noconsole",
    "--name", "Saeed",
    "--icon", str(ROOT / "assets" / "saeed.ico"),
    *dll_args, *data_args,
    "--collect-all", "ctranslate2",
    "--collect-all", "faster_whisper",
    "--collect-all", "tokenizers",
    "--collect-all", "av",
    "--collect-all", "sounddevice",
    "--collect-all", "huggingface_hub",
    *[a for h in hidden for a in ("--hidden-import", h)],
    *[a for e in excludes for a in ("--exclude-module", e)],
    str(ROOT / "saeed.py"),
]
print("RUN:", " ".join(cmd))
r = subprocess.run(cmd, cwd=str(ROOT))
sys.exit(r.returncode)
