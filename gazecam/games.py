"""실행 중인 게임 찾기."""
import ctypes
import os
from ctypes import wintypes

# 실행 파일 이름(소문자) -> 화면에 보일 이름. 사용자가 바꾼 연동 방식은 게임별로 기억한다.
KNOWN = {
    "ac2-win64-shipping.exe": "아세토 코르사 컴페티치오네",
    "assettocorsaevo.exe": "아세토 코르사 에보",
    "acs.exe": "아세토 코르사",
    "eurotrucks2.exe": "유로트럭 2",
    "amtrucks.exe": "아메리칸 트럭",
    "iracingsim64dx11.exe": "iRacing",
    "rrre64.exe": "RaceRoom",
    "beamng.drive.x64.exe": "BeamNG.drive",
    "rfactor2.exe": "rFactor 2",
    "ams2avx.exe": "Automobilista 2",
    "pcars2avx.exe": "Project CARS 2",
}
# 처음 쓰는 방식. 없으면 '자동(TrackIR)'. 에보는 0.9.1에 TrackIR이 들어갔지만 공개된 게임 키가 없어 마우스로 돌린다.
FIRST = {"assettocorsaevo.exe": "mouse"}
# 게임으로 추가할 수 없는 Windows 자체 프로그램
SYSTEM = {"explorer.exe", "applicationframehost.exe", "systemsettings.exe", "textinputhost.exe", "shellexperiencehost.exe",
          "searchhost.exe", "startmenuexperiencehost.exe", "lockapp.exe", "taskmgr.exe", "gazecam.exe"}

_u, _k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
_P = ctypes.c_void_p


class _ENTRY(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD),
                ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("exe", wintypes.WCHAR * 260)]


_k.CreateToolhelp32Snapshot.restype = _u.GetForegroundWindow.restype = _P
_k.Process32FirstW.argtypes = _k.Process32NextW.argtypes = [_P, ctypes.POINTER(_ENTRY)]
_k.CloseHandle.argtypes = [_P]
_u.GetWindowThreadProcessId.argtypes = [_P, ctypes.POINTER(wintypes.DWORD)]
_u.GetClassNameW.argtypes = [_P, wintypes.LPWSTR, ctypes.c_int]
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, _P, wintypes.LPARAM)
_u.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]
_u.IsWindowVisible.argtypes = _u.GetWindowTextLengthW.argtypes = [_P]


def processes():
    """{프로세스 번호: 실행 파일 이름(소문자)}"""
    snap, e, found = _k.CreateToolhelp32Snapshot(2, 0), _ENTRY(), {}
    if snap in (None, _P(-1).value):
        return found
    e.size = ctypes.sizeof(e)
    more = _k.Process32FirstW(snap, ctypes.byref(e))
    while more:
        found[e.pid] = e.exe.lower()
        more = _k.Process32NextW(snap, ctypes.byref(e))
    _k.CloseHandle(snap)
    return found


def find(running, names):
    """실행 중인 첫 게임의 (번호, 이름) 또는 None."""
    return next(((pid, exe) for pid, exe in running.items() if exe in names), None)


def _pid(hwnd):
    pid = wintypes.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def windowed():
    """창이 있는 프로그램의 실행 파일 이름. '게임 추가' 목록에 쓴다."""
    pids = set()

    @_ENUM
    def each(hwnd, _):
        if _u.IsWindowVisible(hwnd) and _u.GetWindowTextLengthW(hwnd):
            pids.add(_pid(hwnd))
        return True
    _u.EnumWindows(each, 0)
    running = processes()
    return sorted({running[p] for p in pids if p in running and p != os.getpid()} - SYSTEM)


def foreground_pid():
    return _pid(_u.GetForegroundWindow())


def focused(game_pid=None):
    """마우스와 키를 보내도 되는 때인지. 게임을 알면 그 창이 앞에 있을 때만, 모르면 바탕화면과 GazeCam이 아닐 때."""
    hwnd = _u.GetForegroundWindow()
    if not hwnd:
        return False
    pid = _pid(hwnd)
    if game_pid:
        return pid == game_pid
    name = ctypes.create_unicode_buffer(64)
    _u.GetClassNameW(hwnd, name, 64)
    return pid != os.getpid() and name.value not in ("Progman", "WorkerW", "Shell_TrayWnd", "XamlExplorerHostIslandWindow",
                                                     "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow", "#32768")
