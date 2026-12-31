"""설정 저장. %APPDATA%\\GazeCam\\settings.json"""
import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

DATA = Path(os.environ.get("GAZECAM_DATA") or Path(os.environ.get("APPDATA", Path.home())) / "GazeCam")

MODES = {"A": "비례 (기본)", "B": "각도 전환", "C": "머리 위주"}
OUTPUTS = {
    "trackir": "TrackIR/FreeTrack",
    "mouse": "마우스 시점",
    "keys": "좌우 보기 키",
    "udp": "OpenTrack UDP",
}
BUTTONS = {"": "누르지 않음", "right": "오른쪽 단추", "middle": "가운데 단추"}
RANGES = {
    "gaze_gain": (0.2, 5), "head_gain": (0.2, 5), "smooth": (0, 1), "max_speed": (30, 360),
    "deadzone": (0, 0.6), "max_angle": (10, 180), "curve": (0.5, 4), "step_angle": (10, 120),
    "mouse_ratio": (0.5, 60), "udp_port": (1, 65535),
}
# 추천 설정: 이름 -> 한 번에 맞추는 값
PRESETS = {name: dict(zip(("smooth", "max_speed", "gaze_gain", "deadzone", "max_angle", "curve"), values)) for name, values in {
    "가장 부드럽게": (0.8, 60.0, 1.0, 0.25, 70.0, 1.5),
    "부드럽게": (0.72, 75.0, 1.0, 0.2, 80.0, 1.5),
    "추천": (0.65, 90.0, 1.0, 0.2, 90.0, 1.5),
    "조금 빠르게": (0.55, 120.0, 1.0, 0.2, 90.0, 1.5),
    "빠르게": (0.45, 150.0, 1.0, 0.15, 90.0, 1.8),
}.items()}
_OLD = {"smooth": 0.4, "deadzone": 0.15, "curve": 1.8}  # 0.5 이하의 처음 값


@dataclass
class Settings:
    camera: str = ""  # 장치 이름. 비어 있으면 첫 번째 웹캠
    output: str = "trackir"
    mode: str = "A"
    gaze_gain: float = 1.0
    head_on: bool = False
    head_gain: float = 2.0
    lock_vertical: bool = True
    smooth: float = 0.65
    max_speed: float = 90.0  # 카메라가 도는 속도의 한계(초당 도)
    show_gaze: bool = False
    deadzone: float = 0.2
    max_angle: float = 90.0
    curve: float = 1.5
    step_angle: float = 45.0
    invert: bool = False
    mouse_ratio: float = 10.0
    mouse_button: str = ""  # 시점을 돌리는 동안 누르고 있을 단추
    key_left: str = "Num4"
    key_right: str = "Num6"
    udp_host: str = "127.0.0.1"
    udp_port: int = 4242
    hotkey_toggle: str = "Ctrl+F9"  # Ctrl 없는 F9, F10은 게임이 쓴다(유로트럭 2의 F10은 스크린샷)
    hotkey_center: str = "Ctrl+F10"
    auto_update: bool = True
    tray_told: bool = False  # 숨겨진 아이콘 안내를 한 번 보여 줬는지
    auto_game: bool = True  # 게임을 켜면 추적을 시작하고, 끄면 멈춘다
    games: list = field(default_factory=list)  # 사용자가 추가한 게임의 실행 파일 이름
    calibration: dict | None = None

    def save(self, path=None):
        path = Path(path or DATA / "settings.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(asdict(self), ensure_ascii=False, indent=1))
            f.flush()
            os.fsync(f.fileno())  # PC가 갑자기 꺼져도 보정 값이 빈 파일이 되지 않게 한다
        os.replace(tmp, path)


def assign(s, name, v):
    """파일에서 읽은 값을 검사해서 넣는다. 잘못된 값은 버린다."""
    default = getattr(Settings(), name)
    if name in RANGES:
        lo, hi = RANGES[name]
        if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi:
            setattr(s, name, type(default)(v))
    elif type(v) is type(default) and v in {"mode": MODES, "output": OUTPUTS, "mouse_button": BUTTONS}.get(name, (v,)):
        setattr(s, name, v)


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
        v = raw[f.name]
        if f.name == "calibration":
            s.calibration = v if isinstance(v, dict) else None
        elif f.name == "games":
            s.games = [g for g in v if isinstance(g, str)] if isinstance(v, (list, dict)) else []
        else:
            assign(s, f.name, v)
    if "max_speed" not in raw:  # 0.5 이하의 파일. 처음 값 그대로면 새 추천값으로, 직접 맞춘 값이면 움직임을 예전에 가깝게 둔다
        if all(raw.get(k, v) == v for k, v in _OLD.items()):
            for k in _OLD:
                setattr(s, k, getattr(Settings(), k))
        else:
            for k, v in _OLD.items():
                if k not in raw:
                    setattr(s, k, v)
            s.max_speed = 360.0
    if not isinstance(raw.get("games"), list):  # 0.4 이하의 파일. 게임 키와 겹치던 옛 기본 단축키만 바꾼다
        for name, old in (("hotkey_toggle", "F9"), ("hotkey_center", "F10")):
            if getattr(s, name) == old:
                setattr(s, name, "Ctrl+" + old)
    return s
