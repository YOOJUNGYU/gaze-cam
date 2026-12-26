"""작업 표시줄의 숨겨진 아이콘. 창을 닫아도 앱은 여기에 남고, 우클릭 메뉴에서 끝낸다."""
import ctypes
import threading
from ctypes import wintypes

_u, _s, _k = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("kernel32")
_P = ctypes.c_void_p
_PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, _P, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
CLASS = "GazeCamTray"
CLICK, SHOW, QUIT = 0x8001, 0x8002, 0x8003  # WM_APP 뒤의 자체 메시지


class _CLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("proc", _PROC), ("a", ctypes.c_int), ("b", ctypes.c_int), ("inst", _P),
                ("icon", _P), ("cursor", _P), ("brush", _P), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


class _ICON(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("hwnd", _P), ("id", wintypes.UINT), ("flags", wintypes.UINT),
                ("message", wintypes.UINT), ("icon", _P), ("tip", wintypes.WCHAR * 128), ("state", wintypes.DWORD),
                ("mask", wintypes.DWORD), ("info", wintypes.WCHAR * 256), ("version", wintypes.UINT),
                ("title", wintypes.WCHAR * 64), ("info_flags", wintypes.DWORD), ("guid", ctypes.c_ubyte * 16),
                ("balloon", _P)]


_k.GetModuleHandleW.argtypes, _k.GetModuleHandleW.restype = [wintypes.LPCWSTR], _P
_u.RegisterClassW.argtypes = [ctypes.POINTER(_CLASS)]
_u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
                               _P, _P, _P, _P]
_u.CreateWindowExW.restype = _u.LoadImageW.restype = _u.CreatePopupMenu.restype = _u.FindWindowW.restype = _P
_u.LoadImageW.argtypes = [_P, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
_u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_u.DefWindowProcW.argtypes, _u.DefWindowProcW.restype = [_P, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t], ctypes.c_ssize_t
_u.PostMessageW.argtypes = [_P, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
_u.AppendMenuW.argtypes = [_P, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
_u.SetMenuDefaultItem.argtypes = [_P, wintypes.UINT, wintypes.UINT]
_u.TrackPopupMenu.argtypes = [_P, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, _P, _P]
_u.SetForegroundWindow.argtypes = _u.DestroyMenu.argtypes = _u.DestroyWindow.argtypes = [_P]
_s.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_ICON)]


def show_running():
    """이미 켜져 있는 GazeCam의 창을 연다."""
    hwnd = _u.FindWindowW(CLASS, None)
    if hwnd:
        _u.AllowSetForegroundWindow(-1)
        _u.PostMessageW(hwnd, SHOW, 0, 0)
    return bool(hwnd)


class Tray(threading.Thread):
    """callback(이름)은 이 스레드에서 불린다. menu()는 [(이름, 글자)] 목록이고 첫 항목이 왼쪽 클릭의 동작이다."""

    def __init__(self, icon, menu, callback):
        super().__init__(daemon=True)
        self.path, self.menu, self.callback = str(icon), menu, callback
        self.ok, self.ready = False, threading.Event()
        self.start()
        self.ready.wait(2)

    def run(self):
        inst = _k.GetModuleHandleW(None)
        self._proc = _PROC(self._message)  # 참조를 잃으면 Windows가 사라진 함수를 부른다
        _u.RegisterClassW(ctypes.byref(_CLASS(proc=self._proc, inst=inst, name=CLASS)))
        self._restarted = _u.RegisterWindowMessageW("TaskbarCreated")
        self.hwnd = _u.CreateWindowExW(0, CLASS, "GazeCam", 0, 0, 0, 0, 0, None, None, inst, None)
        icon = _u.LoadImageW(None, self.path, 1, _u.GetSystemMetrics(49), _u.GetSystemMetrics(50), 0x10)
        self._icon = _ICON(size=ctypes.sizeof(_ICON), hwnd=self.hwnd, id=1, flags=7, message=CLICK, icon=icon, tip="GazeCam")
        self.ok = bool(_s.Shell_NotifyIconW(0, ctypes.byref(self._icon)))
        self.ready.set()
        msg = wintypes.MSG()
        while _u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _u.DispatchMessageW(ctypes.byref(msg))

    def _message(self, hwnd, msg, w, l):
        if msg == CLICK and l == 0x0202:
            self.callback(self.menu()[0][0])
        elif msg == CLICK and l == 0x0205:
            self._popup()
        elif msg == SHOW:
            self.callback("open")
        elif msg == 0x0016 and w:  # 업데이트 설치나 Windows 종료
            self.callback("quit")
        elif msg == self._restarted:  # 탐색기가 다시 켜지면 아이콘도 다시 넣는다
            self.ok = bool(_s.Shell_NotifyIconW(0, ctypes.byref(self._icon)))
        elif msg == QUIT:
            _s.Shell_NotifyIconW(2, ctypes.byref(self._icon))
            _u.DestroyWindow(hwnd)
            _u.PostQuitMessage(0)
        else:
            return _u.DefWindowProcW(hwnd, msg, w, l)
        return 0

    def _popup(self):
        items, m, at = self.menu(), _u.CreatePopupMenu(), wintypes.POINT()
        for i, (_, text) in enumerate(items, 1):
            _u.AppendMenuW(m, 0, i, text)
        _u.SetMenuDefaultItem(m, 1, 0)
        _u.GetCursorPos(ctypes.byref(at))
        _u.SetForegroundWindow(self.hwnd)  # 없으면 바깥을 눌러도 메뉴가 닫히지 않는다
        n = _u.TrackPopupMenu(m, 0x0100 | 0x0002, at.x, at.y, 0, self.hwnd, None)
        _u.DestroyMenu(m)
        if n:
            self.callback(items[n - 1][0])

    def _modify(self, **kw):
        n = _ICON.from_buffer_copy(self._icon)
        for k, v in kw.items():
            setattr(n, k, v)
        _s.Shell_NotifyIconW(1, ctypes.byref(n))

    def tip(self, text):
        if text != self._icon.tip:
            self._icon.tip = text
            self._modify()

    def notify(self, title, text):
        self._modify(flags=7 | 0x10, title=title, info=text, info_flags=1)

    def close(self):
        _u.PostMessageW(self.hwnd, QUIT, 0, 0)
        self.join(2)
