"""python tests/test_all.py — Windows에서 실행. 프레임워크 없음."""
import ctypes
import io
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
os.environ["GAZECAM_DATA"] = str(TMP)
sys.path.insert(0, str(ROOT))

import cv2
import numpy as np

from gazecam import control, gaze, outputs, settings, updater
from gazecam.control import Controller, Latch, Sample
from gazecam.settings import Settings
from gazecam.tracker import Face, Tracker, measure

S = Settings


def raises(kind, fn, *a):
    try:
        fn(*a)
    except kind:
        return True
    raise AssertionError(f"{kind.__name__} 이 나야 한다")


def test_tracker():
    img = cv2.imdecode(np.fromfile(ROOT / "tests/face.png", np.uint8), 1)
    run = lambda im: [t.process(im) for t in [Tracker(ROOT / "assets/models")] for _ in range(4)][-1]
    f, g = run(img), run(img[:, ::-1].copy())
    assert abs(f.cx + g.cx) < 0.01 and abs(f.yaw + g.yaw) < 3
    assert run(np.zeros((480, 640, 3), np.uint8)) is None
    c = f.points.mean(0)

    def turned(yaw=0, pitch=0):
        # 사용자가 자기 오른쪽(영상 왼쪽)/위로 고개를 돌린 것과 같은 회전
        a, b = math.radians(yaw), math.radians(pitch)
        ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
        rx = np.array([[1, 0, 0], [0, math.cos(b), math.sin(b)], [0, -math.sin(b), math.cos(b)]])
        p = (f.points - c) @ (ry @ rx).T + c
        return p, measure(p, 512, 512)
    p, r = turned(yaw=20)
    assert p[1, 0] < f.points[1, 0], "코가 영상 왼쪽으로 가야 한다"
    assert abs(r.yaw - f.yaw - 20) < 3 and abs(r.gx - f.gx) < 0.02
    p, r = turned(pitch=15)
    assert p[1, 1] < f.points[1, 1], "코가 위로 가야 한다"
    assert abs(r.pitch - f.pitch - 15) < 3
    look = f.points.copy()
    look[468:478, 0] -= 3  # 눈동자만 영상 왼쪽 = 사용자의 오른쪽
    assert measure(look, 512, 512).gx > f.gx + 0.03


def fake_face(u, v, yaw=0.0, rng=None):
    """화면 (u, v)를 보는 사람: 시선 각도 = 머리 + 눈."""
    n = rng.normal(0, 1, 6) if rng else np.zeros(6)
    return Face((u * 20 - yaw) * 0.006 + n[0] * 0.003, v * 12 * 0.004 + n[1] * 0.003,
                yaw + n[2] * 0.3, n[3] * 0.3, yaw * 0.002 + n[4] * 0.001, n[5] * 0.001, 0.3, None)


def calibration(rng):
    faces, targets = [], []
    for v in (-0.9, 0, 0.9):
        for u in (-0.9, 0, 0.9):
            for _ in range(20):
                faces.append(fake_face(u, v, rng.normal(0, 0.5), rng)); targets.append((u, v))
    for i in range(120):
        faces.append(fake_face(0, 0, 15 * math.sin(i / 15), rng)); targets.append((0, 0))
    return faces, targets


def test_gaze():
    rng = np.random.default_rng(1)
    faces, targets = calibration(rng)
    m = gaze.fit(faces, targets)
    m = gaze.GazeMap(**json.loads(json.dumps(m.to_dict())))
    for u, v in ((0.5, 0.5), (-0.8, 0), (0, 0)):
        got = m.apply(fake_face(u, v))
        assert abs(got[0] - u) < 0.1 and abs(got[1] - v) < 0.15, (u, v, got)
    assert abs(m.apply(fake_face(0, 0, yaw=12))[0]) < 0.1, "고개만 돌리면 시선은 그대로"
    closed = fake_face(0, 0); closed.openness = 0.05
    assert m.apply(closed) is None
    m.recenter(*m.apply(fake_face(0.3, 0.1, 5)), 5, 0)
    assert abs(m.apply(fake_face(0.3, 0.1, 5))[0]) < 1e-6 and abs(m.yaw0 - 5) < 1e-6
    raises(ValueError, gaze.fit, [fake_face(0, 0, 0, rng) for _ in targets], targets)
    raises(ValueError, gaze.fit, faces[:10], targets[:10])
    # 눈동자가 화면 끝에서 덜 움직이는 사람, 늦게 따라온 순간이 섞인 보정
    bent = lambda u, v, r=None: fake_face(math.sin(1.1 * u) / math.sin(1.1), math.sin(1.1 * v) / math.sin(1.1), rng=r)
    grid = [(u, v) for u in (-.9, 0, .9) for v in (-.9, 0, .9)] + [(u, v) for u in (-.45, .45) for v in (-.45, .45)]
    faces = [bent(*(p if i > 2 else q), rng) for q, p in zip([(0, 0), *grid], grid) for i in range(24)]
    m = gaze.fit(faces, [p for p in grid for _ in range(24)])
    off = [np.abs(np.subtract(m.apply(bent(u, v)), (u, v))) for u in (-.7, -.2, .3, .8) for v in (-.6, .1, .7)]
    assert np.mean(off, 0)[0] < 0.04 and np.mean(off, 0)[1] < 0.06, np.mean(off, 0)
    raises(ValueError, lambda: gaze.GazeMap([1], [1], [1], [1], 0, 0, 0))


def settle(s, m, t=5.0, c=None):
    c = c or Controller()
    for _ in range(int(t * 120)):
        out = c.step(1 / 120, m, s)
    return out


def test_modes():
    at = lambda u, yaw=0.0, v=0.0, pitch=0.0: Sample(u, v, yaw, pitch)
    assert settle(S(), at(0.1))[0] == 0
    assert abs(settle(S(), at(1.0))[0] - 90) < 0.5 and abs(settle(S(), at(-1.0))[0] + 90) < 0.5
    assert 0 < settle(S(), at(0.4))[0] < settle(S(), at(0.7))[0] / 2
    assert settle(S(gaze_gain=2), at(0.4))[0] > 1.9 * settle(S(), at(0.4))[0]
    assert settle(S(), at(0, yaw=20))[0] == 0, "머리 추적 끔"
    assert abs(settle(S(head_on=True, head_gain=2), at(0, yaw=11.5))[0] - 20) < 0.5
    assert settle(S(), at(0, v=1))[1] == 0 and settle(S(lock_vertical=False), at(0, v=1))[1] > 40
    assert settle(S(invert=True), at(1))[0] < -89
    assert abs(settle(S(mode="B"), at(0.9))[0] - 45) < 0.5 and settle(S(mode="B"), at(0.7))[0] == 0
    assert abs(settle(S(mode="C"), at(1, yaw=11.5))[0] - 47) < 0.5


def test_lost():
    c, s = Controller(), S()
    settle(s, Sample(1, 0, 0, 0), c=c)
    assert settle(s, None, 0.4, c)[0] > 85, "잠깐 놓치면 유지"
    assert abs(settle(s, None, 2, c)[0]) < 5, "오래 놓치면 정면"
    c, s = Controller(), S(mode="B")
    settle(s, Sample(1, 0, 0, 0), c=c)
    settle(s, None, 1, c)
    assert c.side == 0


def follow(s, world, fov=90, delay=0.1, seconds=8, keys=False):
    """눈이 게임 속 고정된 대상을 계속 따라가는 되먹임. 카메라 각도 기록을 돌려준다."""
    dt, c, cam = 1 / 120, Controller(), [0.0] * int(delay * 120)
    for _ in range(int(seconds / dt)):
        u = max(-1.3, min(1.3, (world - cam[-int(delay * 120)]) / (fov / 2)))
        yaw, _p = c.step(dt, Sample(u, 0, 0, 0), s)
        cam.append(c.side * 60 if keys else yaw)
    return cam


def test_feedback():
    for world in (15, 30, 45, 60, 80, 120):
        tail = follow(S(), world)[-240:]
        assert max(tail) - min(tail) < 1, f"A가 {world}도에서 출렁임 {min(tail):.0f}~{max(tail):.0f}"
        assert abs(world - tail[-1]) < 45, f"{world}도 대상이 화면에 들어와야 한다"
    for world in (36, 40, 45, 60, 80):
        for keys in (False, True):
            cam = follow(S(mode="B"), world, keys=keys)
            assert cam[-1] > 40 and min(cam[-600:]) > 40, f"B가 {world}도에서 되돌아감"
    l = Latch()
    run = lambda u, t: [l.step(1 / 120, u) for _ in range(int(t * 120))][-1]
    assert run(0.9, 0.1) == 0 and run(0.9, 0.2) == 1 and run(-0.5, 1) == 1
    assert run(-0.9, 0.3) == 0 and run(-0.9, 1) == 0, "복귀 뒤 반대쪽으로 넘어가지 않음"
    assert run(0, 0.1) == 0 and run(-0.9, 0.3) == -1


def test_turn():
    """시선이 화면 끝으로 뛰어도 천천히 출발하고, 속도 한계를 지키고, 지나치지 않고 멈춘다."""
    for name, p in settings.PRESETS.items():
        for dt in (1 / 120, 1 / 30):
            c, s, yaw = Controller(), S(**p), [0.0]
            for _ in range(int(6 / dt)):
                yaw.append(c.step(dt, Sample(1, 0, 0, 0), s)[0])
            v = np.diff(yaw) / dt
            assert v.max() <= s.max_speed + 1e-6 and np.abs(np.diff(v, prepend=0)).max() <= s.max_speed / 0.1 * dt, name
            assert s.max_angle - 0.5 < yaw[-1] and max(yaw) <= s.max_angle + 0.01, name
        for world in (15, 36, 45, 60, 80, 120):
            tail = follow(S(**p), world)[-240:]
            assert max(tail) - min(tail) < 1, f"{name}: {world}도에서 출렁임"
    c, s = Controller(), S(smooth=0)
    for dt in (0, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1):
        assert abs(c.step(dt, Sample(1, 0, 0, 0), s)[0]) < 100, "느린 PC에서도 튀지 않는다"


def test_trackir_key():
    """게임이 하듯 새 DLL로 각도를 읽는다. V160 게임은 그대로, 나머지는 opentrack csv.cpp 순서의 키로 풀어야 읽힌다."""
    with open(ROOT / "assets/trackir/games.csv", encoding="latin-1") as f:
        rows = [r.rstrip("\n").split(";") for r in f]
    other = next(r for r in rows if len(r) == 8 and r[3] == "V170" and len(r[7]) == 22 and r[7][4:20] != "0" * 16)
    h = [other[7][i:i + 2] for i in range(0, 22, 2)]
    key = bytes.fromhex("".join((h[5], h[4], h[3], h[2], h[9], h[8], h[7], h[6])))
    for n, (gid, key) in enumerate(((13602, None), (8140, None), (int(other[6]), key))):
        out = outputs.TrackIR(ROOT / "assets/trackir")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:  # DLL은 키를 한 번만 읽으므로 새 사본을 쓴다
            dll = ctypes.WinDLL(shutil.copy(ROOT / "assets/trackir/NPClient64.dll", Path(d) / f"np_key{n}.dll"))
            dll.NP_RegisterProgramProfileID(ctypes.c_ushort(gid))
            out.send(45, 0)
            out.send(45, 0)
            buf = (ctypes.c_ubyte * 68)()
            assert dll.NP_GetData(buf) == 0
            var = 0x88
            for i, at in enumerate(range(67, -1, -1) if key else ()):
                buf[at] ^= key[i % 8] ^ var
                var = (var + at + buf[at]) & 0xFF
            yaw = np.frombuffer(buf, np.float32)[4]
            out.forget()  # 다음 시험에 남지 않게 한다
            out.close()
            assert abs(yaw + 16383 / 4) < 2, f"게임 {gid}이 각도를 읽지 못함: {yaw}"


def test_trackir():
    assert ctypes.sizeof(outputs._Shared) == 108 and outputs._Shared.GameID.offset == 92
    out = outputs.TrackIR(ROOT / "assets/trackir")
    assert len(out._games) > 500 and out._games[8140][1] == bytes(8)
    dll = ctypes.WinDLL(str(ROOT / "assets/trackir/NPClient64.dll"))

    class Data(ctypes.Structure):
        _fields_ = [("status", ctypes.c_short), ("frame", ctypes.c_short), ("cksum", ctypes.c_uint),
                    ("roll", ctypes.c_float), ("pitch", ctypes.c_float), ("yaw", ctypes.c_float),
                    ("rest", ctypes.c_float * 12)]
    d = Data()
    out.send(45, 0)
    assert dll.NP_GetData(ctypes.byref(d)) == 0
    assert abs(d.yaw + 16383 / 4) < 2, d.yaw
    out.send(0, 0)
    assert dll.NP_GetData(ctypes.byref(d)) == 0, "정면이어도 켜짐 상태"
    ft = ctypes.WinDLL(str(ROOT / "assets/trackir/freetrackclient64.dll"))
    out.send(-30, 0)
    buf = (ctypes.c_ubyte * 92)()
    assert ft.FTGetData(buf) and abs(np.frombuffer(buf, np.float32)[3] - math.radians(30)) < 1e-4
    out._m.GameID = 8140
    out.send(1, 0)
    assert "Competizione" in out.status and bytes(out._m.Table) == bytes(8) and out._m.GameID2 == 8140
    out.forget()
    out.send(1, 0)
    assert out.status == "게임 연결 대기 중" and out.ids == (0, 0), "게임이 꺼지면 연결 표시도 사라진다"
    out._m.GameID = 999999
    out.send(1, 0)
    assert "999999" in out.status and not any(out._m.Table)
    out._m.GameID = 0
    out.close()


def test_registry():
    import winreg
    real = outputs.REG_KEYS
    outputs.REG_KEYS = (r"Software\GazeCamTest\A", r"Software\GazeCamTest\B")
    saved = TMP / "reg.json"
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, outputs.REG_KEYS[0]) as k:
            winreg.SetValueEx(k, "Path", 0, winreg.REG_SZ, "C:/OpenTrack/")
        outputs.register("C:\\G", saved)
        outputs.register("C:\\G", saved)  # 비정상 종료 뒤 다시 실행
        assert outputs._reg_get(outputs.REG_KEYS[1]) == "C:/G/"
        outputs.unregister(saved)
        assert outputs._reg_get(outputs.REG_KEYS[0]) == "C:/OpenTrack/" and outputs._reg_get(outputs.REG_KEYS[1]) is None
        assert not saved.exists()
    finally:
        for k in (*outputs.REG_KEYS, r"Software\GazeCamTest"):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
        outputs.REG_KEYS = real


def test_other_outputs():
    log = []
    m = outputs.Mouse(10, lambda x, y: log.append((x, y)))
    for a in (1, 2.5, 2.5, -4):
        m.send(a, 0)
    m.close()
    assert sum(x for x, _ in log) == 0 and len(log) == 4
    log.clear()
    k = outputs.Keys("Q", "→", lambda n, d: log.append((n, d)))
    for side in (0, 1, 1, -1):
        k.send(0, 0, side)
    k.close(); k.close()
    assert log == [("→", True), ("→", False), ("Q", True), ("Q", False)]
    for bad in ("8.8.8.8", "example.com", "0.0.0.0", ""):
        raises(ValueError, outputs.Udp, bad, 4242)
    import socket, struct
    r = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); r.bind(("127.0.0.1", 0)); r.settimeout(2)
    u = outputs.Udp("127.0.0.1", r.getsockname()[1]); u.send(12, 3)
    assert struct.unpack("<6d", r.recv(99))[3:5] == (12, 3)
    u.close(); r.close()


def test_settings():
    p = TMP / "s.json"
    S(gaze_gain=3, mode="B").save(p)
    assert settings.load(p).gaze_gain == 3 and settings.load(p).mode == "B"
    p.write_text('{"gaze_gain": 999, "mode": "Z", "head_on": "yes", "smooth": 1, "camera": 3}')
    s = settings.load(p)
    assert (s.gaze_gain, s.mode, s.head_on, s.smooth, s.camera) == (1.0, "A", False, 1.0, "")
    p.write_text('{"smooth": 0.4, "deadzone": 0.15, "curve": 1.8, "gaze_gain": 2}')
    assert settings.load(p) == S(gaze_gain=2), "0.5의 처음 값은 새 추천값으로"
    p.write_text('{"smooth": 0.3, "curve": 1.8}')
    assert settings.load(p) == S(smooth=0.3, deadzone=0.15, curve=1.8, max_speed=360), "직접 맞춘 값은 그대로"
    S(smooth=0.4, deadzone=0.15, curve=1.8).save(p)
    assert settings.load(p).smooth == 0.4, "새 파일에서 고른 값은 바꾸지 않는다"
    assert all(getattr(S(), k) == v for k, v in settings.PRESETS["추천"].items())
    for name, preset in settings.PRESETS.items():
        s = S()
        for k, v in preset.items():
            setattr(s, k, None)
            settings.assign(s, k, v)
        assert all(getattr(s, k) == v for k, v in preset.items()), name
    p.write_text("{broken")
    assert settings.load(p) == S() and p.with_suffix(".bak").exists()


def test_updater():
    import hashlib
    body = b"installer" * 1000
    sha = hashlib.sha256(body).hexdigest()
    base = f"https://github.com/{updater.REPO}/releases/download/v0.2.0/GazeCam-Setup.exe"
    rel = lambda **k: {"tag_name": k.pop("tag", "v0.2.0"), "assets": [
        {"name": "GazeCam-Setup.exe", "browser_download_url": base, "size": len(body), "digest": "sha256:" + sha} | k]}
    up = updater.parse(rel(), "0.1.0")
    assert up.version == "0.2.0"
    assert updater.parse(rel(tag="v0.10.0"), "0.9.0") and not updater.parse(rel(), "0.2.0")
    for bad in (dict(digest=None), dict(size=0), dict(tag="latest"),
                dict(browser_download_url=base.replace("github.com", "github.com.evil.io")),
                dict(browser_download_url="https://github.com/evil/x/releases/download/v1/GazeCam-Setup.exe")):
        assert updater.parse(rel(**bad), "0.1.0") is None, bad
    d = TMP / "up"
    raises(ValueError, updater.download, up, d, lambda _: io.BytesIO(b"x" * len(body)))
    raises(ValueError, updater.download, up, d, lambda _: io.BytesIO(body * 2))
    assert not list(d.iterdir()) and updater.ready("0.1.0", d) is None
    path = updater.download(up, d, lambda _: io.BytesIO(body))
    assert path.read_bytes() == body and updater.ready("0.1.0", d, auto=True) == up
    path.write_bytes(b"tampered")
    assert updater.install(up, d) is False and not path.exists()
    assert updater.ready("0.1.0", d, auto=True) is None and updater.ready("0.2.0", d) is None
    assert updater.host_allowed("release-assets.githubusercontent.com")
    for h in ("google.com", "play.googleapis.com", "evilgithub.com", "github.com.evil.io"):
        assert not updater.host_allowed(h), h
    net = [f.name for f in (ROOT / "gazecam").glob("*.py")
           if any(w in f.read_text("utf-8") for w in ("urllib", "http.client", "requests"))]
    assert net == ["updater.py"], net
    updater.block_network()
    import socket
    raises(PermissionError, socket.getaddrinfo, "play.googleapis.com", 443)


def test_blob():
    """물방울이 스스로 일렁이고, 움직이면 뒤로 늘어나되 그림 밖으로 잘리지 않는다."""
    from gazecam.marker import Blob
    b = Blob(120)
    still = [b.step(1 / 60, 0, 0)[..., 3].astype(int) for _ in range(40)]
    assert np.abs(still[-1] - still[0]).max() > 20 and 40 < still[-1][60, 60] < 200, "일렁이고 반투명"
    width = lambda a: np.ptp(np.nonzero((a > 60).any(0))[0])
    for i in range(30):
        fast = b.step(1 / 60, i * 40.0, 0)[..., 3].astype(int)
        assert max(fast[0].max(), fast[-1].max(), fast[:, 0].max(), fast[:, -1].max()) < 12
    assert width(fast) > width(still[-1]) + 10 and fast[:, :60].sum() > fast[:, 60:].sum(), "꼬리는 뒤쪽"


def test_focus():
    """마우스와 키는 게임 창이 앞에 있을 때만 보내고, 벗어나면 누르던 것을 뗀다."""
    log, on = [], [True]
    m = outputs.Mouse(1, lambda x, y: log.append((x, y)), "right", lambda n, d: log.append(d), lambda: on[0])
    m.send(5, 0)
    on[0] = False
    m.send(50, 0); m.close()
    assert log == [True, (5, 0), False], log
    log.clear(); on[0] = True
    k = outputs.Keys("Q", "E", lambda n, d: log.append((n, d)), lambda: on[0])
    k.send(0, 0, 1); on[0] = False; k.send(0, 0, 1)
    assert log == [("E", True), ("E", False)]


def test_games():
    from gazecam import games
    run = games.processes()
    assert run[os.getpid()].startswith("python") and games.find(run, {"없는게임.exe"}) is None
    assert games.find({7: "ac2-win64-shipping.exe"}, games.KNOWN) == (7, "ac2-win64-shipping.exe")
    assert games.GUIDE.keys() == games.KNOWN.keys() and all(g[0] in settings.OUTPUTS for g in games.GUIDE.values())
    p = TMP / "g.json"
    s = S(games=["x.exe"], hotkey_center="F10"); s.save(p)
    assert settings.load(p) == s
    p.write_text('{"games": {"x.exe": {"output": "mouse"}}, "mouse_button": "left", "hotkey_toggle": "F9", "hotkey_center": "F7"}')
    assert settings.load(p) == S(games=["x.exe"], hotkey_center="F7"), "0.4 파일"
    cfg = TMP / "Euro Truck Simulator 2/config.cfg"; cfg.parent.mkdir()
    for v in "01":
        cfg.write_text(f'uset g_fps "0"\nuset g_trackir "{v}"\n')
        assert games.trackir_off("eurotrucks2.exe", TMP) == (v == "0")
    assert not games.trackir_off("acs.exe", TMP) and not games.trackir_off("amtrucks.exe", TMP)
    con = TMP / "Euro Truck Simulator 2/steam_profiles/41/controls.sii"; con.parent.mkdir(parents=True)
    con.write_text('config_lines[1]: "mix trackiron `trackir.device.active?0`"\n config_lines[2]: "mix trackiryaw `-joy2.rx`"\n')
    mix = games.scs_mixes("eurotrucks2.exe", TMP)
    assert mix == {"trackiron": "trackir.device.active?0", "trackiryaw": "-joy2.rx"} and games.scs_mixes("acs.exe", TMP) == {}
    real, games.scs_folder = games.scs_folder, lambda exe, docs=None: TMP / games.SCS[exe]
    try:
        cfg.write_text('uset g_trackir "1"')
        assert "trackiryaw" in games.problem("eurotrucks2.exe", 1, "trackir") and not games.problem("eurotrucks2.exe", 1, "mouse")
        con.write_text('"mix trackiron `1`" "mix trackiryaw `trackir.device.position.yaw?0`"')
        assert games.problem("eurotrucks2.exe", 1, "trackir") == ""
    finally:
        games.scs_folder = real
    assert any(d.lower().endswith("npclient64.dll") for d in games.modules(os.getpid())), "test_trackir가 불러온 DLL"
    fake = type("E", (), dict(output=None, angle=3.0, s=S()))
    text = games.report((os.getpid(), "eurotrucks2.exe"), fake, ROOT / "assets/trackir", TMP)
    assert "NPClient64.dll (GazeCam)" in text and "trackiryaw: trackir.device" in text, text
    assert games.elevated(os.getpid()) == bool(ctypes.windll.shell32.IsUserAnAdmin())
    settings.assign(s, "output", "없음"); settings.assign(s, "mouse_ratio", 1e9)
    assert (s.output, s.mouse_ratio) == ("trackir", 10.0)


def test_recenter():
    """눈을 깜박이거나 튄 한 장이 정면을 망치지 않는다."""
    from collections import deque
    from gazecam.engine import Engine
    e = Engine.__new__(Engine)
    e.s, e.map = S(), gaze.fit(*calibration(np.random.default_rng(1)))
    before = e.map.to_dict()
    e.recent = deque([(0.2, 0.1, 4, 1)] * 4)
    e.recenter()
    assert e.map.to_dict() == before and e.s.calibration is None, "눈이 안 잡히면 그대로 둔다"
    e.recent = deque([(0.2, 0.1, 4, 1)] * 12 + [(1.5, -1.5, 40, 30)] * 3)
    e.recenter()
    assert np.allclose(np.subtract(before["bias"], e.map.bias), (0.2, 0.1)) and (e.map.yaw0, e.map.pitch0) == (4, 1)


def test_blink():
    """눈을 감은 동안과 막 뜬 순간에 튄 값은 시선에 넣지 않고, 그 뒤에는 다시 따라간다."""
    import threading, time
    from collections import deque
    from gazecam.engine import Engine
    e, seen = Engine.__new__(Engine), []
    e.s, e.map, e._stop, e.paused = S(), gaze.fit(*calibration(np.random.default_rng(1))), threading.Event(), False
    e.collect = e.collect_target = e.uv = None
    e.recent = deque(maxlen=15)
    shut = fake_face(0, 0); shut.openness = 0.05
    faces = [fake_face(0, 0)] * 5 + [shut] * 2 + [fake_face(0.9, 0)] * 2 + [fake_face(-0.8, 0)] * 12

    def process(_):
        seen.append(e.uv)
        time.sleep(0.03)
        if len(seen) == len(faces):
            e._stop.set()
        return faces[len(seen) - 1]
    cap = type("Cap", (), {"read": lambda _: (True, np.zeros((4, 4, 3), np.uint8))})()
    e._read(cap, "", type("T", (), {"process": staticmethod(process)}))
    assert max(abs(u[0]) for u in seen[1:9]) < 0.1 and max(u[0] for u in seen[1:]) < 0.1, seen
    assert e.uv[0] < -0.6


def test_keep():
    """추적 스레드는 오류가 나도 다시 돈다."""
    import threading
    from gazecam.engine import Engine
    e, runs, logged = Engine.__new__(Engine), [], []
    e._stop, e.log = threading.Event(), lambda *a: logged.append(a[0])
    e._stop.wait = lambda t: None

    def loop():
        runs.append(1)
        if len(runs) == 3:
            e._stop.set()
        else:
            raise RuntimeError
    e._keep(loop)
    assert len(runs) == 3 and logged == [RuntimeError] * 2


def test_guard():
    from gazecam import guard
    log = TMP / "runs.txt"

    def run(body):
        log.write_text("")
        code = f"import sys,os,faulthandler,time; open({str(log)!r},'a').write('x' + ' '.join(sys.argv[1:]))\n" + body
        return guard.supervise([sys.executable, "-c", code], pause=0), log.read_text().count("x")
    assert run("sys.exit(0)") == (True, 1)
    assert run("os._exit(1)") == (True, 1), "작업 관리자로 끝낸 앱은 다시 켜지 않는다"
    assert run("os._exit(0 if '--recovered' in sys.argv else 3)") == (True, 2)
    assert run("os._exit(3)") == (False, 3)
    hang = f"f=open({str(guard.HANG_LOG)!r},'w')\nif '--recovered' in sys.argv: os._exit(0)\n" \
           "faulthandler.dump_traceback_later(.3, exit=True, file=f); time.sleep(20)"
    assert run(hang) == (True, 2) and "Timeout" in (TMP / "error.log").read_text("utf-8")


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and name.count("_") <= 2:
            try:
                fn(); print("통과", name)
            except Exception as e:
                failed += 1
                import traceback; traceback.print_exc(); print("실패", name, e)
    sys.exit(failed)
