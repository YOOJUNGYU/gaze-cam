"""시선 표시: 흐물거리며 시선을 따라가는 물방울."""
import ctypes
import time
import tkinter as tk
from ctypes import wintypes

import cv2
import numpy as np


def _step(x, lo, hi):
    x = np.clip((x - lo) / (hi - lo), 0, 1)
    return x * x * (3 - 2 * x)


class Blob:
    """흐물거리는 반투명 물방울. 가만히 있으면 일렁이고, 움직이면 꼬리가 늦게 따라와 늘어났다가 다시 뭉친다."""
    N = 88  # 계산하는 격자. 표시 크기로 늘려 쓰므로 화면 배율이 커져도 계산량은 같다

    def __init__(self, size):
        self.size, self.t = size, 0.0
        self.tail = None  # 꼬리 방울의 위치(화면 좌표)
        self.y, self.x = (np.mgrid[:self.N, :self.N] + 0.5) / self.N * 2 - 1

    def step(self, dt, x, y):
        """(x, y)로 옮긴 뒤의 그림. 가운데가 (x, y)이고 미리 곱한 알파의 BGRA(uint8)다."""
        self.t += dt
        t, half, at = self.t, self.size / 2, np.array([x, y], float)
        if self.tail is None:
            self.tail = [at.copy() for _ in range(4)]
        ahead = at
        for i, p in enumerate(self.tail):
            p += (ahead - p) * (1 - np.exp(-dt * (20 - 3 * i)))
            gap = p - at  # 빨리 움직여도 그림 밖으로 나가지 않게 한다
            p[:] = at + gap * min(1, 0.6 * half * (i + 1) / 4 / (np.hypot(*gap) + 1e-6))
            ahead = p
        # 물결: 좌표를 천천히 휘어 가장자리가 고르지 않게 일렁이게 한다
        gx = self.x + 0.05 * np.sin(5.1 * self.y + 2.3 * t) + 0.012 * np.sin(11 * self.y - 3.1 * t)
        gy = self.y + 0.05 * np.sin(4.7 * self.x - 1.9 * t) + 0.012 * np.sin(12 * self.x + 2.7 * t)
        balls = [(0.05 * np.sin(1.7 * t), 0.05 * np.cos(1.3 * t), 0.30)]
        balls += [(*((p - at) / half), 0.25 - 0.035 * i) for i, p in enumerate(self.tail)]
        y0 = balls[0][1]
        near = np.full_like(gx, 9.0)  # 부드럽게 이어 붙인 가장자리까지의 거리. 안쪽이 음수
        for bx, by, r in balls:
            d, k = np.hypot(gx - bx, gy - by) - r, 0.16
            h = np.clip(0.5 + 0.5 * (near - d) / k, 0, 1)
            near = near * (1 - h) + d * h - k * h * (1 - h)
        body = _step(-near, -0.02, 0.03)
        rim = body * np.exp(-(np.maximum(-near, 0) / 0.07) ** 2)
        shine = body * np.exp(-((gx + 0.11) ** 2 + (gy + 0.13) ** 2) / 0.006)
        shade = 0.22 * np.exp(-(np.maximum(near, 0) / 0.07) ** 2) * (1 - body)
        img = np.zeros((self.N, self.N, 4), np.float32)
        for color, a in (((38, 20, 16), shade), ((70, 150, 255), 0.34 * body),
                         ((120, 200, 255), 0.40 * body * _step(self.y - y0, -0.25, 0.45)), ((165, 215, 255), 0.55 * rim),
                         ((245, 252, 255), 0.75 * shine)):  # 아래에서 위로
            a = a[..., None].astype(np.float32)
            img = img * (1 - a) + np.array([*color, 255], np.float32) * a
        return cv2.resize(img, (self.size, self.size), interpolation=cv2.INTER_CUBIC).clip(0, 255).astype(np.uint8)


def paste(img, sprite, x, y):
    """BGR 그림 위에 (x, y)를 중심으로 얹는다."""
    n, h, w = sprite.shape[0], *img.shape[:2]
    x0, y0 = int(round(x - n / 2)), int(round(y - n / 2))
    a, b, c, d = max(x0, 0), max(y0, 0), min(x0 + n, w), min(y0 + n, h)
    if a < c and b < d:
        s = sprite[b - y0:d - y0, a - x0:c - x0]
        img[b:d, a:c] = (img[b:d, a:c] * (1 - s[..., 3:] / 255) + s[..., :3]).clip(0, 255).astype(np.uint8)


class _BLEND(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ubyte) for n in ("op", "flags", "alpha", "format")]


_u, _g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
_P = ctypes.c_void_p
_u.GetParent.argtypes, _u.GetParent.restype = [_P], _P
_u.GetWindowLongW.argtypes = [_P, ctypes.c_int]
_u.SetWindowLongW.argtypes = [_P, ctypes.c_int, ctypes.c_long]
_u.UpdateLayeredWindow.argtypes = [_P, _P, _P, _P, _P, _P, wintypes.DWORD, _P, wintypes.DWORD]
_g.CreateCompatibleDC.argtypes, _g.CreateCompatibleDC.restype = [_P], _P
_g.CreateDIBSection.argtypes, _g.CreateDIBSection.restype = [_P, _P, wintypes.UINT, _P, _P, wintypes.DWORD], _P
_g.SelectObject.argtypes = [_P, _P]


class GazeDot:
    """지금 보는 곳을 화면 위에 물방울로 표시한다. 클릭은 아래 창으로 통과한다."""

    def __init__(self, root, size):
        w = self.w = tk.Toplevel(root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.geometry(f"{size}x{size}")
        w.update_idletasks()
        self.size, self.shown, self.at = size, False, (0.0, 0.0)
        self.hwnd = _u.GetParent(w.winfo_id())
        # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW
        _u.SetWindowLongW(self.hwnd, -20, _u.GetWindowLongW(self.hwnd, -20) | 0x80000 | 0x20 | 0x8000000 | 0x80)
        head = (ctypes.c_uint32 * 10)(40, size, ctypes.c_uint32(-size).value, 1 | (32 << 16))
        bits = self.bits = _P()
        self.dc = _g.CreateCompatibleDC(None)
        _g.SelectObject(self.dc, _g.CreateDIBSection(self.dc, head, 0, ctypes.byref(bits), None, 0))

    def update(self, uv):
        if uv is None:
            if self.shown:
                self.w.withdraw()
                self.shown = False
            return
        k = 0.22 if self.shown else 1.0  # 카메라는 30fps이므로 화면 갱신 사이를 이어 미끄러지게 한다
        self.at = uv = tuple(a + (b - a) * k for a, b in zip(self.at, uv))
        sw, sh = self.w.winfo_screenwidth(), self.w.winfo_screenheight()
        x, y = min(max((uv[0] + 1) / 2 * sw, 0), sw), min(max((1 - uv[1]) / 2 * sh, 0), sh)
        now = time.perf_counter()
        if not self.shown:
            self.blob, self.last = Blob(self.size), now
            self.w.deiconify()
            self.shown = True
        data = self.blob.step(min(now - self.last, 0.1), x, y).tobytes()
        self.last = now
        ctypes.memmove(self.bits, data, len(data))
        pos, size, src = wintypes.POINT(int(x - self.size / 2), int(y - self.size / 2)), wintypes.SIZE(self.size, self.size), wintypes.POINT(0, 0)
        blend = _BLEND(0, 0, 255, 1)
        self.ok = _u.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self.dc,
                                         ctypes.byref(src), 0, ctypes.byref(blend), 2)
