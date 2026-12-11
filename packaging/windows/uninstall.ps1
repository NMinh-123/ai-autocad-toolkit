# Gỡ AI AutoCAD (bản cài bằng install.ps1). Giữ lại dữ liệu người dùng trong %LOCALAPPDATA%\ai-autocad
# (lịch sử, cài đặt) trừ khi có -Purge. Khoá API trong Credential Manager bị xoá cùng.
param([switch]$Purge)
$ErrorActionPreference = "Continue"
$dest = Join-Path $env:LOCALAPPDATA "Programs\AI-AutoCAD"
Get-Process AI-AutoCAD -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dest*" } | Stop-Process -Force
foreach ($d in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))) {
    Remove-Item (Join-Path $d "AI AutoCAD.lnk") -ErrorAction SilentlyContinue
}
Remove-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AI-AutoCAD" -Recurse -ErrorAction SilentlyContinue
foreach ($t in @("ai-autocad-toolkit", "anthropic_api_key@ai-autocad-toolkit")) { cmdkey /delete:$t 2>$null | Out-Null }
if ($Purge) { Remove-Item (Join-Path $env:LOCALAPPDATA "ai-autocad") -Recurse -Force -ErrorAction SilentlyContinue }
# Xoá thư mục cài sau khi script này thoát (script nằm trong chính thư mục đó)
Start-Process -WindowStyle Hidden cmd.exe -ArgumentList "/c timeout /t 2 >nul & rmdir /s /q `"$dest`""
Write-Host "Đã gỡ AI AutoCAD."
