# Windows에서 설치 파일을 만든다: release\GazeCam-Setup.exe
# 준비물: Python 3.14, Inno Setup 6. 느린 네트워크 경로(WSL)를 피하려고 로컬에 복사해서 빌드한다.
$ErrorActionPreference = 'Stop'
$base = "$env:LOCALAPPDATA\gazecam-build"
$work = "$base\src"
$py = "$base\venv\Scripts\python.exe"
if (-not (Test-Path $py)) { py -m venv "$base\venv" }
& $py -m pip install -q --disable-pip-version-check -r "$PSScriptRoot\requirements.txt"
if (Test-Path $work) { Remove-Item -Recurse -Force $work }
New-Item -ItemType Directory $work | Out-Null
foreach ($n in 'gazecam', 'assets', 'licenses', 'native', 'main.py', 'installer.iss') { Copy-Item -Recurse "$PSScriptRoot\$n" $work }
Set-Location $work
$version = & $py -c "import gazecam; print(gazecam.__version__)"

& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize+ /out:assets\trackir\TrackIR.exe native\TrackIR.cs
if ($LASTEXITCODE) { throw 'csc 실패' }
$site = "$base\venv\Lib\site-packages"
foreach ($p in 'opencv', 'numpy') {
    New-Item -ItemType Directory "licenses\$p" | Out-Null
    Get-ChildItem "$site\$p*.dist-info" -Recurse -File -Include 'LICENSE*' | ForEach-Object { Copy-Item $_ "licenses\$p\$($_.Name)" -Force }
}
New-Item -ItemType Directory licenses\python | Out-Null
Copy-Item (Join-Path (& $py -c "import sys; print(sys.base_prefix)") 'LICENSE.txt') licenses\python

# PyInstaller는 진행 상황을 stderr로 내보낸다
$ErrorActionPreference = 'Continue'
& $py -m PyInstaller --noconfirm --log-level ERROR --windowed --name GazeCam --icon assets\icon.ico `
    --add-data 'assets;assets' --add-data 'licenses;licenses' main.py
if ($LASTEXITCODE) { throw 'PyInstaller 실패' }
$ErrorActionPreference = 'Stop'
# 동영상 파일·주소용 부품. 웹캠에는 쓰지 않는다
Get-ChildItem dist -Recurse -Filter 'opencv_videoio_ffmpeg*' | Remove-Item

$t = Start-Process dist\GazeCam\GazeCam.exe --selftest -Wait -PassThru
if ($t.ExitCode) { throw "자체 점검 실패. $env:APPDATA\GazeCam\error.log 를 보세요" }

$iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" | Where-Object { Test-Path $_ } | Select-Object -First 1
& $iscc /Q "/DAppVersion=$version" installer.iss
if ($LASTEXITCODE) { throw 'Inno Setup 실패' }
New-Item -ItemType Directory -Force "$PSScriptRoot\release" | Out-Null
Copy-Item release\GazeCam-Setup.exe "$PSScriptRoot\release\GazeCam-Setup.exe" -Force
"{0} {1:N1}MB (설치 후 {2:N0}MB)" -f $version, ((Get-Item release\GazeCam-Setup.exe).Length / 1MB), ((Get-ChildItem dist -Recurse | Measure-Object Length -Sum).Sum / 1MB)
