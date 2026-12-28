"""게임으로 내보내는 방식들. 공통: send(yaw, pitch, side), close(). 각도는 오른쪽과 위가 양수."""
import ctypes
import csv
import ipaddress
import json
import math
import mmap
import os
import socket
import struct
import subprocess
import time
import winreg
from ctypes import wintypes
from pathlib import Path

from .settings import DATA

# ---------- TrackIR / FreeTrack ----------

REG_KEYS = (r"Software\NaturalPoint\NATURALPOINT\NPClient Location", r"Software\Freetrack\FreeTrackClient")


class _Shared(ctypes.Structure):
    # opentrack freetrackclient/fttypes.h 의 FTHeap
    _fields_ = [
        ("DataID", ctypes.c_uint32), ("CamWidth", ctypes.c_int32), ("CamHeight", ctypes.c_int32),
        ("Yaw", ctypes.c_float), ("Pitch", ctypes.c_float), ("Roll", ctypes.c_float),
        ("X", ctypes.c_float), ("Y", ctypes.c_float), ("Z", ctypes.c_float),
        ("Raw", ctypes.c_float * 6), ("Points", ctypes.c_float * 8),
        ("GameID", ctypes.c_int32), ("Table", ctypes.c_ubyte * 8), ("GameID2", ctypes.c_int32),
    ]


def load_games(path):
    """{게임 ID: (이름, 8바이트 키)}"""
    games = {}
    with open(path, encoding="latin-1", newline="") as f:
        for row in csv.reader(f, delimiter=";"):
            if len(row) == 8 and row[6].strip().isdigit() and len(row[7].strip()) == 22:
                # opentrack csv.cpp와 같게 한다. V160 게임(유로트럭 2, 컴페티치오네 등)은 암호를 쓰지 않아 키가 0이고,
                # 나머지는 4바이트씩 뒤집는다. 틀리면 게임이 연결만 되고 각도를 읽지 못한다
                key = bytes(8) if row[3] == "V160" else bytes.fromhex(row[7].strip()[4:20])
                games[int(row[6])] = (row[1], key[3::-1] + key[:3:-1])
    return games


def _reg_get(key):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, "Path")[0]
    except OSError:
        return None


def register(dll_dir, saved=None):
    """게임이 DLL을 찾는 위치를 우리 폴더로 바꾼다. 이전 값은 파일에 남겨 비정상 종료 뒤에도 되돌린다."""
    saved = Path(saved or DATA / "registry_before.json")
    ours = str(dll_dir).replace("\\", "/").rstrip("/") + "/"
    if not saved.exists():
        before = {k: _reg_get(k) for k in REG_KEYS}
        before = {k: None if v == ours else v for k, v in before.items()}
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps({"ours": ours, "before": before}), "utf-8")
    for k in REG_KEYS:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, k) as h:
            winreg.SetValueEx(h, "Path", 0, winreg.REG_SZ, ours)


def unregister(saved=None):
    saved = Path(saved or DATA / "registry_before.json")
    try:
        data = json.loads(saved.read_text("utf-8"))
        ours, before = data["ours"], data["before"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    for k in REG_KEYS:
        if _reg_get(k) != ours:  # 그사이 다른 프로그램이 바꿨으면 건드리지 않는다
            continue
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, k) as h:
            if before.get(k) is None:
                winreg.DeleteValue(h, "Path")
            else:
                winreg.SetValueEx(h, "Path", 0, winreg.REG_SZ, before[k])
    saved.unlink(missing_ok=True)


class TrackIR:
    def __init__(self, asset_dir):
        missing = [n for n in ("NPClient.dll", "NPClient64.dll", "freetrackclient.dll", "freetrackclient64.dll")
                   if not (Path(asset_dir) / n).exists()]
        if missing:
            raise OSError(f"{', '.join(missing)} 파일이 없습니다. 백신이 지웠는지 확인하고 다시 설치하세요.")
        self._games = load_games(Path(asset_dir) / "games.csv")
        self._map = mmap.mmap(-1, ctypes.sizeof(_Shared), tagname="FT_SharedMem")
        self._m = _Shared.from_buffer(self._map)
        self._m.DataID, self._m.CamWidth, self._m.CamHeight = 1, 100, 250
        self._m.GameID2 = 0
        self._m.Table[:] = bytes(8)
        self._id = 0
        self.status, self._since = "게임 연결 대기 중", time.monotonic()
        dummy = Path(asset_dir) / "TrackIR.exe"
        self._dummy = subprocess.Popen([str(dummy), str(os.getpid())]) if dummy.exists() else None

    def send(self, yaw, pitch, side=0):
        m = self._m
        # 규약은 왼쪽이 양수. 모두 0이면 게임이 "꺼짐"으로 보므로 아주 작은 값을 남긴다.
        m.Yaw, m.Pitch, m.Roll = -math.radians(yaw), -math.radians(pitch), 1e-5
        m.Raw[0], m.Raw[1] = m.Yaw, m.Pitch
        gid = m.GameID
        if gid != self._id:
            name, key = self._games.get(gid, (f"목록에 없는 게임 (ID {gid})", bytes(8)))
            self._since = time.monotonic()
            m.Table[:] = key
            m.GameID2 = gid
            m.DataID = 0
            self._id = gid
            self.status = f"연결됨: {name}" if gid else "게임 연결 대기 중"
        else:
            if not gid and time.monotonic() - self._since > 40:
                self.status = "게임이 연결하지 않았습니다. 게임을 다시 켜도 같으면 '게임 연동' 탭에서 다른 방식을 고르세요."
            m.DataID = (m.DataID + 1) & 0x1FFFFFFF

    def forget(self):
        """게임이 꺼졌다. 게임은 번호를 지우지 않고 끝나므로 그대로 두면 계속 연결된 것처럼 보인다."""
        self._m.GameID = 0

    @property
    def ids(self):
        return self._m.GameID, self._m.GameID2

    def close(self):
        if self._dummy:
            self._dummy.kill()  # 끝나기를 기다리지 않는다. 화면이 함께 멈출 수 있다
        self._m.Yaw = self._m.Pitch = self._m.Roll = 0.0
        self._m = None
        try:
            self._map.close()
        except BufferError:
            pass


# ---------- 마우스 / 키보드 ----------

class _MOUSE(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _KEY(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", _MOUSE), ("ki", _KEY)]
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send(inp):
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def send_mouse(dx, dy):
    _send(_INPUT(0, _INPUT._U(mi=_MOUSE(dx, dy, 0, 0x0001, 0, 0))))


def send_button(name, down):
    flag = {"right": 0x0008, "middle": 0x0020}[name]
    _send(_INPUT(0, _INPUT._U(mi=_MOUSE(0, 0, 0, flag if down else flag * 2, 0, 0))))


# 이름 -> (스캔 코드, 확장 키). 레이싱 게임은 스캔 코드로 키를 읽는다.
KEYS = {f"Num{n}": (c, False) for n, c in zip("7894561230", (71, 72, 73, 75, 76, 77, 79, 80, 81, 82))}
KEYS |= {c: (i, False) for row, start in (("1234567890", 2), ("QWERTYUIOP", 16), ("ASDFGHJKL", 30), ("ZXCVBNM", 44))
         for i, c in enumerate(row, start)}
KEYS |= {"←": (75, True), "→": (77, True), "↑": (72, True), "↓": (80, True)}


def send_key(name, down):
    scan, ext = KEYS[name]
    _send(_INPUT(1, _INPUT._U(ki=_KEY(0, scan, 0x0008 | (ext and 0x0001) | (0 if down else 0x0002), 0, 0))))


class Mouse:
    status = "마우스로 보내는 중"

    def __init__(self, ratio, move=send_mouse, button="", press=send_button, focused=lambda: True):
        self.ratio, self._move, self.button, self._press, self._focused = ratio, move, button, press, focused
        self._x = self._y = 0
        self._down = False

    def _hold(self, down):
        if self.button and down != self._down:
            self._press(self.button, down)
            self._down = down

    def send(self, yaw, pitch, side=0):
        if not self._focused():  # 게임 밖에서는 마우스를 건드리지 않는다
            self.status = "게임 창을 기다리는 중"
            return self._hold(False)
        self.status = "마우스로 보내는 중"
        x, y = round(yaw * self.ratio), round(-pitch * self.ratio)
        if (x, y) != (self._x, self._y):
            self._hold(True)
            self._move(x - self._x, y - self._y)
            self._x, self._y = x, y
        if x == y == 0:
            self._hold(False)

    def close(self):
        self.send(0, 0)
        self._hold(False)


class Keys:
    status = "보기 키로 보내는 중"

    def __init__(self, left, right, press=send_key, focused=lambda: True):
        self._focused = focused
        self._names = {-1: left if left in KEYS else "Num4", 1: right if right in KEYS else "Num6"}
        self._press, self._side = press, 0

    def send(self, yaw, pitch, side=0):
        if not self._focused():
            side = 0
        if side == self._side:
            return
        if self._side:
            self._press(self._names[self._side], False)
        if side:
            self._press(self._names[side], True)
        self._side = side

    def close(self):
        self.send(0, 0, 0)


# ---------- UDP ----------

class Udp:
    def __init__(self, host, port):
        try:
            ip = ipaddress.ip_address("127.0.0.1" if host == "localhost" else host)
        except ValueError:
            raise ValueError("UDP 주소는 숫자 IP로 적어 주세요.") from None
        if ip.version != 4 or not ip.is_private or ip.is_unspecified:
            raise ValueError("UDP는 이 PC나 같은 공유기 안의 주소로만 보낼 수 있습니다.")
        self._to = (str(ip), port)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setblocking(False)
        self.status = f"{ip}:{port} 로 보내는 중"

    def send(self, yaw, pitch, side=0):
        try:
            self._sock.sendto(struct.pack("<6d", 0, 0, 0, yaw, pitch, 0), self._to)
        except OSError:
            pass

    def close(self):
        self.send(0, 0)
        self._sock.close()


def create(s, asset_dir, focused=lambda: True):
    if s.output == "mouse":
        return Mouse(s.mouse_ratio, button=s.mouse_button, focused=focused)
    if s.output == "keys":
        return Keys(s.key_left, s.key_right, focused=focused)
    if s.output == "udp":
        return Udp(s.udp_host, s.udp_port)
    return TrackIR(asset_dir)
