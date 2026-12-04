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
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'Surf Chat.lnk'))
$shortcut.TargetPath = Join-Path $destination 'Surf Chat.exe'
$shortcut.WorkingDirectory = $destination
$shortcut.IconLocation = "$($shortcut.TargetPath),0"
$shortcut.Save()
Write-Host 'Installed Surf Chat. Open it from the Windows Start menu.'
