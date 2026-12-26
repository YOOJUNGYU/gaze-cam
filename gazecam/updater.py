"""자동 업데이트. 앱에서 외부로 연결하는 유일한 곳이며 GitHub 외의 주소는 막는다."""
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from .settings import DATA

REPO = "YOOJUNGYU/gaze-cam"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD = f"/{REPO}/releases/download/"
ASSET = "GazeCam-Setup.exe"
MAX_BYTES = 500 * 1024 * 1024


def host_allowed(host):
    host = (host.decode() if isinstance(host, bytes) else str(host or "")).lower().rstrip(".")
    if host in ("", "none", "localhost", "127.0.0.1", "api.github.com", "github.com"):
        return True
    if host.endswith(".githubusercontent.com"):
        return True
    # 회사망처럼 Windows에 프록시가 설정된 PC
    return any(host == (urllib.parse.urlsplit(p if "//" in p else "//" + p).hostname or "")
               for p in urllib.request.getproxies().values())


def block_network():
    """허용하지 않은 주소는 이름 조회 단계에서 막는다. 되돌릴 수 없다."""
    def hook(event, args):
        if event == "socket.getaddrinfo" and not host_allowed(args[0]):
            raise PermissionError(f"외부 연결을 막았습니다: {args[0]}")
    sys.addaudithook(hook)


@dataclass
class Update:
    version: str
    url: str
    size: int
    sha256: str


def _ver(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(map(int, m.groups())) if m else None


def parse(release, current):
    """새 버전이고 검증할 수 있는 설치 파일이 있을 때만 Update."""
    ver = _ver(release.get("tag_name"))
    if not ver or ver <= _ver(current):
        return None
    for a in release.get("assets") or []:
        u = urllib.parse.urlsplit(a.get("browser_download_url", ""))
        sha = re.fullmatch(r"sha256:([0-9a-f]{64})", a.get("digest") or "")
        if (a.get("name") == ASSET and u.scheme == "https" and u.netloc == "github.com"
                and u.path.startswith(DOWNLOAD) and ".." not in u.path and "%" not in u.path
                and sha and 0 < a.get("size", 0) <= MAX_BYTES):
            return Update(".".join(map(str, ver)), u.geturl(), a["size"], sha[1])
    return None


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "GazeCam"}), timeout=20)


def check(current):
    with _open(API) as r:
        return parse(json.loads(r.read(4 * 1024 * 1024)), current)


def verified(path, up):
    try:
        with open(path, "rb") as f:
            return os.path.getsize(path) == up.size and hashlib.file_digest(f, "sha256").hexdigest() == up.sha256
    except OSError:
        return False


def download(up, folder=None, opener=_open):
    folder = Path(folder or DATA / "updates")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"install-{up.version}.exe"
    if not verified(path, up):
        part = path.with_suffix(".part")
        try:
            with opener(up.url) as r, open(part, "wb") as f:
                left = up.size + 1
                while left > 0 and (chunk := r.read(min(1 << 20, left))):
                    f.write(chunk)
                    left -= len(chunk)
            if not verified(part, up):
                raise ValueError("받은 파일이 원본과 달라 지웠습니다")
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
    (folder / "ready.json").write_text(json.dumps(asdict(up) | {"tried": False}), "utf-8")
    return path


def ready(current, folder=None, auto=False):
    """받아 둔 새 버전. auto=True면 한 번 시도한 버전은 건너뛴다(설치 실패 반복 방지)."""
    folder = Path(folder or DATA / "updates")
    try:
        d = json.loads((folder / "ready.json").read_text("utf-8"))
        tried = d.pop("tried")
        up = Update(**d)
        if not _ver(up.version) or _ver(up.version) <= _ver(current):
            for f in folder.glob("install-*.exe"):
                f.unlink()
            (folder / "ready.json").unlink()
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None if auto and tried else up


def install(up, folder=None):
    """다시 검증한 뒤 조용히 설치한다. 설치가 끝나면 설치 프로그램이 앱을 다시 켠다."""
    folder = Path(folder or DATA / "updates")
    path = folder / f"install-{up.version}.exe"
    (folder / "ready.json").write_text(json.dumps(asdict(up) | {"tried": True}), "utf-8")
    if not verified(path, up):
        path.unlink(missing_ok=True)
        return False
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], close_fds=True)
    return True
