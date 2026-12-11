# Đóng gói ứng dụng chat AI AutoCAD thành thư mục chạy được (PyInstaller onedir) và file zip portable.
# Chạy trên Windows, tại gốc repo:   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Kết quả: dist\AI-AutoCAD\AI-AutoCAD.exe và dist\AI-AutoCAD-<phiên bản>-win64.zip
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

# matplotlib chỉ dùng cho ảnh chụp của backend giả lập; bản Windows luôn dùng COM, nên loại để gói nhẹ hơn
& $Python -m PyInstaller --noconfirm --clean --windowed --onedir --name AI-AutoCAD `
    --icon "$work\app.ico" --distpath "$root\dist" --workpath $work --specpath $work `
    --collect-data ai_autocad `
    --hidden-import ai_autocad.bridge.com_backend --hidden-import ai_autocad.bridge.fake_backend `
    --hidden-import keyring.backends.Windows `
    --exclude-module tkinter --exclude-module mcp --exclude-module matplotlib `
    "$here\app_entry.py"
if ($LASTEXITCODE) { throw "PyInstaller lỗi" }

$zip = Join-Path $root "dist\AI-AutoCAD-$ver-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path "$root\dist\AI-AutoCAD" -DestinationPath $zip
$size = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host "Xong: dist\AI-AutoCAD\AI-AutoCAD.exe ; $zip ($size MB)"
