@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"

rem انتخاب پایتون: اول py -3، بعد python
set "PY=python"
where py >nul 2>nul && set "PY=py -3"

rem نصب خودکار کتابخانه‌ها در اولین اجرا (اگر faster-whisper نصب نباشد)
%PY% -c "import faster_whisper" >nul 2>nul
if errorlevel 1 (
  echo در حال نصب پیش‌نیازها...
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo نصب پیش‌نیازها نشد. اینترنت را بررسی کن.
    pause
    exit /b 1
  )
)

%PY% saeed.py %*
if errorlevel 1 pause
