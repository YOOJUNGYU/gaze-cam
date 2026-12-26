#!/bin/bash
# 시험 → 빌드 → 태그 → GitHub 릴리스. WSL에서 실행한다.
set -euo pipefail
cd "$(dirname "$0")"
[ -z "$(git status --porcelain)" ] || { echo "커밋하지 않은 변경이 있습니다"; exit 1; }
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' gazecam/__init__.py)
rm -f release/GazeCam-Setup.exe
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w build.ps1)"
"$(wslpath "$(powershell.exe -NoProfile -Command '$env:LOCALAPPDATA' | tr -d '\r')")/gazecam-build/venv/Scripts/python.exe" "$(wslpath -w tests/test_all.py)"
[ -f release/GazeCam-Setup.exe ]
git tag "v$version"
git push origin main "v$version"
gh release create "v$version" release/GazeCam-Setup.exe --title "GazeCam $version" --notes "${1:-GazeCam $version}"
