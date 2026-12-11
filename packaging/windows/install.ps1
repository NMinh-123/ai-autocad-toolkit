# Cài AI AutoCAD cho người dùng hiện tại (không cần quyền admin).
# Chạy trong thư mục giải nén:  powershell -ExecutionPolicy Bypass -File install.ps1 [-Desktop]
# Cài vào %LOCALAPPDATA%\Programs\AI-AutoCAD, tạo lối tắt Start Menu, đăng ký gỡ cài đặt trong Settings > Apps.
param([switch]$Desktop)
$ErrorActionPreference = "Stop"
$src = Join-Path $PSScriptRoot "AI-AutoCAD"
if (-not (Test-Path "$src\AI-AutoCAD.exe")) { throw "Không thấy AI-AutoCAD\AI-AutoCAD.exe cạnh install.ps1" }
$dest = Join-Path $env:LOCALAPPDATA "Programs\AI-AutoCAD"
Get-Process AI-AutoCAD -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dest*" } | Stop-Process -Force
if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
New-Item -ItemType Directory -Force $dest | Out-Null
Copy-Item "$src\*" $dest -Recurse -Force
Copy-Item (Join-Path $PSScriptRoot "uninstall.ps1") $dest -Force
$exe = Join-Path $dest "AI-AutoCAD.exe"
$ver = (Get-Content (Join-Path $PSScriptRoot "VERSION") -ErrorAction SilentlyContinue | Select-Object -First 1)
if (-not $ver) { $ver = (Get-Item $exe).VersionInfo.ProductVersion }

$sh = New-Object -ComObject WScript.Shell
$lnkDirs = @([Environment]::GetFolderPath("Programs"))
if ($Desktop) { $lnkDirs += [Environment]::GetFolderPath("Desktop") }
foreach ($d in $lnkDirs) {
    $l = $sh.CreateShortcut((Join-Path $d "AI AutoCAD.lnk"))
    $l.TargetPath = $exe; $l.WorkingDirectory = $dest; $l.IconLocation = "$exe,0"
    $l.Description = "Chat AI dieu khien AutoCAD"   # WScript.Shell ghi mô tả theo ANSI: tránh dấu
    $l.Save()
}

$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AI-AutoCAD"
New-Item -Path $key -Force | Out-Null
$size = [int]((Get-ChildItem $dest -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
$vals = @{
    DisplayName = "AI AutoCAD"; DisplayVersion = "$ver"; Publisher = "ai-autocad-toolkit (NMinh-123)"
    InstallLocation = $dest; DisplayIcon = "$exe,0"; EstimatedSize = $size; NoModify = 1; NoRepair = 1
    UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$dest\uninstall.ps1`""
    URLInfoAbout = "https://github.com/NMinh-123/ai-autocad-toolkit"
}
foreach ($k in $vals.Keys) {
    $type = if ($vals[$k] -is [int]) { "DWord" } else { "String" }
    New-ItemProperty -Path $key -Name $k -Value $vals[$k] -PropertyType $type -Force | Out-Null
}
Write-Host "Đã cài AI AutoCAD $ver vào $dest"
Write-Host "Mở từ Start Menu: AI AutoCAD. Gỡ: Settings > Apps > AI AutoCAD."
