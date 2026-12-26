"""시선 표시: 고리 없이 부드럽게 번지는 빛."""
import ctypes
import tkinter as tk
from ctypes import wintypes

import numpy as np


def orb(size, strength=1.0):
    """미리 곱한 알파의 BGRA 그림. 밝은 배경에서도 보이도록 바깥에 옅은 그늘을 둔다."""
    y, x = np.mgrid[:size, :size] - (size - 1) / 2
    r = np.hypot(x, y) / (size / 2)
    fade = np.clip((1 - r) / 0.15, 0, 1)
    shade = 0.30 * np.exp(-((r - 0.42) / 0.26) ** 2) * fade
    glow = 0.80 * np.exp(-(r / 0.36) ** 2) * fade
    core = np.clip((0.17 - r) / 0.045, 0, 1)
    img = np.zeros((size, size, 4))
    for color, a in (((38, 20, 16), shade), ((92, 160, 255), glow), ((236, 248, 255), core)):  # 아래에서 위로
        a = (a * strength)[..., None]
        img = img * (1 - a) + np.array([*color, 255.0]) * a
    return img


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
    """지금 보는 곳을 화면 위에 빛으로 표시한다. 클릭은 아래 창으로 통과한다."""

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
        bits = _P()
        self.dc = _g.CreateCompatibleDC(None)
        _g.SelectObject(self.dc, _g.CreateDIBSection(self.dc, head, 0, ctypes.byref(bits), None, 0))
        data = orb(size).clip(0, 255).astype(np.uint8).tobytes()
        ctypes.memmove(bits, data, len(data))

    def update(self, uv):
        if uv is None:
            if self.shown:
                self.w.withdraw()
                self.shown = False
            return
        k = 0.22 if self.shown else 1.0  # 카메라는 30fps이므로 화면 갱신 사이를 이어 미끄러지게 한다
        self.at = uv = tuple(a + (b - a) * k for a, b in zip(self.at, uv))
        sw, sh = self.w.winfo_screenwidth(), self.w.winfo_screenheight()
        x = min(max((uv[0] + 1) / 2 * sw, 0), sw) - self.size / 2
        y = min(max((1 - uv[1]) / 2 * sh, 0), sh) - self.size / 2
        if not self.shown:
            self.w.deiconify()
            self.shown = True
        pos, size, src = wintypes.POINT(int(x), int(y)), wintypes.SIZE(self.size, self.size), wintypes.POINT(0, 0)
        blend = _BLEND(0, 0, 255, 1)
        self.ok = _u.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self.dc,
                                         ctypes.byref(src), 0, ctypes.byref(blend), 2)
