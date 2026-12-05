@echo off
setlocal
cd /d "%~dp0ChessBotPy"

echo [1/3] Creating Python 3.8 virtual environment...
py -3.8 -m venv venv
if errorlevel 1 (
    echo Python 3.8 not found via 'py -3.8', falling back to 'python'...
    python -m venv venv
)

echo [2/3] Installing Python dependencies...
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install python-chess==0.29.0 pyttsx3==2.71 websockets==8.1

echo [3/3] Downloading latest official Stockfish (Windows x86-64)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/official-stockfish/Stockfish/releases/latest';" ^
  "$asset = $rel.assets | Where-Object { $_.name -like '*windows*x86-64*' } | Select-Object -First 1;" ^
  "$zip = Join-Path $env:TEMP $asset.name;" ^
  "Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip;" ^
  "$ext = Join-Path $env:TEMP 'sf_extract';" ^
  "if (Test-Path $ext) { Remove-Item $ext -Recurse -Force };" ^
  "Expand-Archive -Path $zip -DestinationPath $ext -Force;" ^
  "$exe = Get-ChildItem -Path $ext -Recurse -Filter '*.exe' | Select-Object -First 1;" ^
  "New-Item -ItemType Directory -Force -Path 'engine' | Out-Null;" ^
  "Copy-Item -Path $exe.FullName -Destination 'engine\stockfish.exe' -Force;" ^
  "Remove-Item $zip -Force; Remove-Item $ext -Recurse -Force;"

echo Done. Start the server via ChessBotPy.bat
pause
