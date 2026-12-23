# Optional per-user installation. Run from the extracted Surf Chat Windows ZIP.
$ErrorActionPreference = 'Stop'
$destination = Join-Path $env:LOCALAPPDATA 'Programs\Surf Chat'
$sourcePath = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
$targetPath = [IO.Path]::GetFullPath($destination).TrimEnd('\')
if ($targetPath.StartsWith($sourcePath + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Extract the ZIP into its own folder before installing Surf Chat.'
}
New-Item -ItemType Directory -Path $destination -Force | Out-Null
if ($sourcePath -ne $targetPath) {
    Get-ChildItem -LiteralPath $PSScriptRoot | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $destination -Recurse -Force
    }
}
$startMenu = [Environment]::GetFolderPath('Programs')
New-Item -ItemType Directory -Path $startMenu -Force | Out-Null
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $startMenu 'Surf Chat.lnk'))
$shortcut.TargetPath = Join-Path $destination 'Surf Chat.exe'
$shortcut.WorkingDirectory = $destination
$shortcut.IconLocation = "$($shortcut.TargetPath),0"
$shortcut.Description = 'Open Surf Robotics team chat'
$shortcut.Save()
$desktop = [Environment]::GetFolderPath('Desktop')
$desktopShortcut = $shell.CreateShortcut((Join-Path $desktop 'Surf Chat.lnk'))
$desktopShortcut.TargetPath = $shortcut.TargetPath
$desktopShortcut.WorkingDirectory = $shortcut.WorkingDirectory
$desktopShortcut.IconLocation = $shortcut.IconLocation
$desktopShortcut.Description = $shortcut.Description
$desktopShortcut.Save()
Write-Host 'Installed Surf Chat. Search for it in Windows Start, or use the desktop shortcut.'
