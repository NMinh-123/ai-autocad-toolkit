; Trình cài đặt Inno Setup (tuỳ chọn). build.ps1 tự biên dịch nếu máy có Inno Setup 6 (ISCC.exe).
; Cài theo người dùng, không cần admin; gỡ qua Settings > Apps.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
[Setup]
AppId={{7C1E9B52-4E0B-4B5C-9C38-0A1AC0CAD020}
AppName=AI AutoCAD
AppVersion={#AppVersion}
AppPublisher=ai-autocad-toolkit (NMinh-123)
AppPublisherURL=https://github.com/NMinh-123/ai-autocad-toolkit
DefaultDirName={localappdata}\Programs\AI-AutoCAD
DefaultGroupName=AI AutoCAD
PrivilegesRequired=lowest
OutputBaseFilename=AI-AutoCAD-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\..\build\pyi\app.ico
UninstallDisplayIcon={app}\AI-AutoCAD.exe
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Tạo lối tắt trên Desktop"; Flags: unchecked

[Files]
Source: "..\..\dist\AI-AutoCAD\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\AI AutoCAD"; Filename: "{app}\AI-AutoCAD.exe"
Name: "{autodesktop}\AI AutoCAD"; Filename: "{app}\AI-AutoCAD.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AI-AutoCAD.exe"; Description: "Mở AI AutoCAD"; Flags: nowait postinstall skipifsilent
