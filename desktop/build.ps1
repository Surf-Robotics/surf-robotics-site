param([string]$Python = (Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'))
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & $Python -c "from PIL import Image; Image.open('../surf_chat/static/brand/surf-logo.png').save('surf-chat.ico', sizes=[(16,16),(32,32),(48,48),(256,256)])"
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the application icon.' }
    & $Python -m PyInstaller --noconfirm --onefile --windowed --name 'Surf Chat' --icon surf-chat.ico --distpath dist --workpath build surf_chat.py
    if ($LASTEXITCODE -ne 0) { throw 'Surf Chat packaging failed.' }
    Copy-Item -LiteralPath README.md,Install.ps1 -Destination dist
    Compress-Archive -LiteralPath 'dist\Surf Chat.exe','dist\README.md','dist\Install.ps1' -DestinationPath 'dist\Surf Chat Windows.zip' -Force
} finally {
    Pop-Location
}
