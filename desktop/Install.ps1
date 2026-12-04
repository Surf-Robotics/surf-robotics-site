# Optional per-user installation. Run from the extracted Surf Chat Windows ZIP.
$ErrorActionPreference = 'Stop'
$destination = Join-Path $env:LOCALAPPDATA 'Programs\Surf Chat'
New-Item -ItemType Directory -Path $destination -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Surf Chat.exe') -Destination $destination -Force
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'Surf Chat.lnk'))
$shortcut.TargetPath = Join-Path $destination 'Surf Chat.exe'
$shortcut.WorkingDirectory = $destination
$shortcut.IconLocation = "$($shortcut.TargetPath),0"
$shortcut.Save()
Write-Host 'Installed Surf Chat. Open it from the Windows Start menu.'
