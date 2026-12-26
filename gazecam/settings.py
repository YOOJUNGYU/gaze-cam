"""설정 저장. %APPDATA%\\GazeCam\\settings.json"""
import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

DATA = Path(os.environ.get("GAZECAM_DATA") or Path(os.environ.get("APPDATA", Path.home())) / "GazeCam")

MODES = {"A": "비례 (기본)", "B": "각도 전환", "C": "머리 위주"}
OUTPUTS = {
    "trackir": "자동 (TrackIR/FreeTrack)",
    "mouse": "마우스 시점",
    "keys": "좌우 보기 키",
    "udp": "OpenTrack UDP",
}
RANGES = {
    "gaze_gain": (0.2, 5), "head_gain": (0.2, 5), "smooth": (0, 1),
    "deadzone": (0, 0.6), "max_angle": (10, 180), "curve": (0.5, 4), "step_angle": (10, 120),
    "mouse_ratio": (0.5, 60), "udp_port": (1, 65535),
}


@dataclass
class Settings:
    camera: str = ""  # 장치 이름. 비어 있으면 첫 번째 웹캠
    output: str = "trackir"
    mode: str = "A"
    gaze_gain: float = 1.0
    head_on: bool = False
    head_gain: float = 2.0
    lock_vertical: bool = True
    smooth: float = 0.4
    show_gaze: bool = False
    deadzone: float = 0.15
    max_angle: float = 90.0
    curve: float = 1.8
    step_angle: float = 45.0
    invert: bool = False
    mouse_ratio: float = 10.0
    key_left: str = "Num4"
    key_right: str = "Num6"
    udp_host: str = "127.0.0.1"
    udp_port: int = 4242
    hotkey_toggle: str = "F9"
    hotkey_center: str = "F10"
    auto_update: bool = True
    tray_told: bool = False  # 숨겨진 아이콘 안내를 한 번 보여 줬는지
    calibration: dict | None = None

    def save(self, path=None):
        path = Path(path or DATA / "settings.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, path)


def load(path=None):
    path = Path(path or DATA / "settings.json")
    s = Settings()
    if not path.exists():
        return s
    try:
        raw = json.loads(path.read_text("utf-8"))
        if not isinstance(raw, dict):
            raise ValueError
    except (ValueError, OSError):
        try:
            os.replace(path, path.with_suffix(".bak"))
        except OSError:
            pass
        return s
    for f in fields(Settings):
        if f.name not in raw:
            continue
        v, default = raw[f.name], getattr(s, f.name)
        if f.name == "calibration":
            s.calibration = v if isinstance(v, dict) else None
        elif f.name in RANGES:
            lo, hi = RANGES[f.name]
            if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi:
                setattr(s, f.name, type(default)(v))
        elif type(v) is type(default):
            setattr(s, f.name, v)
    if s.mode not in MODES:
        s.mode = "A"
    if s.output not in OUTPUTS:
        s.output = "trackir"
    return s
