; GazeCam 설치 파일 (Inno Setup 6). build.ps1 이 부른다.
[Setup]
AppId={{B6A0E5C2-3F57-4B0B-9B64-7D1C2E9A4F10}
AppName=GazeCam
AppVersion={#AppVersion}
AppPublisher=YOOJUNGYU
DefaultDirName={localappdata}\Programs\GazeCam
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=release
OutputBaseFilename=GazeCam-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\GazeCam.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[InstallDelete]
; 이전 버전의 라이브러리가 섞이지 않게 한다. 설정은 %APPDATA%\GazeCam 에 있어 그대로 남는다.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\GazeCam\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\GazeCam"; Filename: "{app}\GazeCam.exe"
Name: "{autodesktop}\GazeCam"; Filename: "{app}\GazeCam.exe"

[Run]
Filename: "{app}\GazeCam.exe"; Description: "GazeCam 실행"; Flags: postinstall nowait skipifsilent
; 자동 업데이트(조용한 설치) 뒤에는 앱을 다시 켠다
Filename: "{app}\GazeCam.exe"; Check: WizardSilent; Flags: nowait

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im GazeCam.exe"; Flags: runhidden; RunOnceId: "Stop"
Filename: "{app}\GazeCam.exe"; Parameters: "--cleanup"; RunOnceId: "Registry"

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\GazeCam\updates"
Type: filesandordirs; Name: "{app}"
