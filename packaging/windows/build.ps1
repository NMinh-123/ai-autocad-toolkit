# Đóng gói ứng dụng chat AI AutoCAD thành thư mục chạy được (PyInstaller onedir) và file zip portable.
# Chạy trên Windows, tại gốc repo:   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Kết quả: dist\AI-AutoCAD\AI-AutoCAD.exe, dist\AI-AutoCAD-<phiên bản>-win64.zip (kèm install.ps1),
# và dist\AI-AutoCAD-<phiên bản>-setup.exe nếu máy có Inno Setup 6.
param([string]$Python = "python")
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$root = (Resolve-Path "$here\..\..").Path
Set-Location $root

& $Python -m pip install --disable-pip-version-check -q -e ".[app]" pyinstaller pillow
if ($LASTEXITCODE) { throw "pip install lỗi" }
$ver = (& $Python -c "import ai_autocad; print(ai_autocad.__version__)").Trim()

$work = Join-Path $root "build\pyi"
New-Item -ItemType Directory -Force $work | Out-Null
& $Python "$here\make_icon.py" "$work\app.ico"

# matplotlib chỉ dùng cho ảnh chụp của backend giả lập; bản Windows luôn dùng COM, nên loại để gói nhẹ hơn.
# Giữ mcp: AI-AutoCAD.exe --mcp là MCP server cho Claude Desktop/Code.
& $Python -m PyInstaller --noconfirm --clean --windowed --onedir --name AI-AutoCAD `
    --icon "$work\app.ico" --distpath "$root\dist" --workpath $work --specpath $work `
    --collect-data ai_autocad `
    --hidden-import ai_autocad.bridge.com_backend --hidden-import ai_autocad.bridge.fake_backend `
    --hidden-import keyring.backends.Windows `
    --exclude-module tkinter --exclude-module matplotlib `
    "$here\app_entry.py"
if ($LASTEXITCODE) { throw "PyInstaller lỗi" }

# zip portable: AI-AutoCAD\ + install.ps1 + uninstall.ps1 + VERSION
$stage = Join-Path $work "zip\AI-AutoCAD-$ver"
if (Test-Path (Join-Path $work "zip")) { Remove-Item (Join-Path $work "zip") -Recurse -Force }
New-Item -ItemType Directory -Force $stage | Out-Null
Copy-Item "$root\dist\AI-AutoCAD" $stage -Recurse
Copy-Item "$here\install.ps1", "$here\uninstall.ps1" $stage
Set-Content -Path "$stage\VERSION" -Value $ver -Encoding ascii
$zip = Join-Path $root "dist\AI-AutoCAD-$ver-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $stage -DestinationPath $zip
$size = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host "Xong: dist\AI-AutoCAD\AI-AutoCAD.exe ; $zip ($size MB)"

# Trình cài đặt Inno Setup (nếu có)
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
    & $iscc "/DAppVersion=$ver" "/O$root\dist" "$here\AI-AutoCAD.iss"
    if ($LASTEXITCODE) { throw "Inno Setup lỗi" }
    Write-Host "Trình cài đặt: dist\AI-AutoCAD-$ver-setup.exe"
} else {
    Write-Host "Không có Inno Setup 6: bỏ qua setup.exe (zip đã có install.ps1)."
}
