"""실행 중인 게임 찾기."""
import ctypes
import os
import re
import winreg
from ctypes import wintypes
from pathlib import Path

# 실행 파일 이름(소문자) -> 화면에 보일 이름.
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
    "wrc10.exe": "WRC 10",
}
_NONE = "게임 안에서 바꿀 설정은 없습니다."
_KEYS = "GazeCam의 '왼쪽 보기 키', '오른쪽 보기 키'와 똑같이 맞춥니다(처음 값은 숫자패드 4와 6). 왼쪽과 오른쪽 모두 지정합니다."
# 실행 파일 이름 -> (권하는 연동 방식, 게임 안에서 할 일, 알아 둘 점). 화면의 '게임별 안내'에 나온다.
GUIDE = {
    "eurotrucks2.exe": ("trackir", ["게임 설정의 'Eye Tracking HW'는 끕니다. '감지된 하드웨어 없음'은 다른 장비용 문구라 그대로 두면 됩니다.",
                                    "안 움직이면 게임을 끄고 문서\\Euro Truck Simulator 2\\config.cfg에서 g_trackir를 \"1\"로 바꿉니다.",
                                    "그래도 안 움직이면 게임의 키 설정에서 헤드 트래킹 켜기/끄기에 키를 지정하고, 운전석에서 한 번 누릅니다."],
                        "운전석 시점에서 씁니다. GazeCam이 연결되면 '추적 중' 아래에 Euro Truck Simulator가 나옵니다."),
    "amtrucks.exe": ("trackir", ["게임 설정의 'Eye Tracking HW'는 끕니다. '감지된 하드웨어 없음'은 다른 장비용 문구라 그대로 두면 됩니다.",
                                 "안 움직이면 게임을 끄고 문서\\American Truck Simulator\\config.cfg에서 g_trackir를 \"1\"로 바꿉니다.",
                                 "그래도 안 움직이면 게임의 키 설정에서 헤드 트래킹 켜기/끄기에 키를 지정하고, 운전석에서 한 번 누릅니다."],
                     "운전석 시점에서 씁니다."),
    "wrc10.exe": ("keys", ["게임의 조작 설정에서 Key bindings 탭을 열고, 지금 쓰는 프리셋(휠, 패드, 키보드)을 고릅니다.",
                           "View 묶음의 Look left와 Look right에 키를 지정합니다. " + _KEYS],
                  "WRC 10은 TrackIR을 지원하는 게임 목록에 없습니다. 화면 끝을 볼 때 정해진 각도로 돌고, 부드럽게 따라 돌지는 않습니다."),
    "assettocorsaevo.exe": ("keys", ["게임의 조작 설정에서 왼쪽 보기와 오른쪽 보기 키를 찾습니다.", _KEYS],
                            "아직 되는 방식을 확인하지 못했습니다. 설정의 TrackIR 탭은 실제로 동작하지 않는다는 보고가 있습니다."),
    "ac2-win64-shipping.exe": ("trackir", [_NONE, "조종석 시점(시점 바꾸기 F1)으로 둡니다. 다른 시점에서는 움직이지 않습니다."], ""),
    "acs.exe": ("trackir", [_NONE, "조종석 시점(시점 바꾸기 F1)으로 둡니다. 다른 시점에서는 움직이지 않습니다."],
                "카메라를 바꾸는 모드나 앱이 켜져 있으면 막힐 수 있습니다."),
    "iracingsim64dx11.exe": ("trackir", ["Options의 Graphics에서 Enable TrackIR을 켭니다.", "안 움직이면 iRacing을 다시 켭니다."],
                             "조종석과 추격 시점에서만 움직입니다."),
    "rrre64.exe": ("trackir", [_NONE], ""),
    "beamng.drive.x64.exe": ("trackir", [_NONE], ""),
    "rfactor2.exe": ("trackir", [_NONE], ""),
    "ams2avx.exe": ("trackir", ["Steam에서 실행할 때 'Steam VR 모드로 실행'을 고릅니다.", "시점을 헬멧 카메라로 바꿉니다."],
                    "VR 기기가 없어도 이 모드로 켜야 한다고 알려져 있습니다."),
    "pcars2avx.exe": ("trackir", [_NONE + " 안 움직이면 'Steam VR 모드로 실행'해 봅니다."], "안내 자료를 찾지 못해 확인되지 않았습니다."),
}
# config.cfg에 TrackIR 스위치가 있는 게임 -> 내 문서 안의 폴더
SCS = {"eurotrucks2.exe": "Euro Truck Simulator 2", "amtrucks.exe": "American Truck Simulator"}
# 게임으로 추가할 수 없는 Windows 자체 프로그램
SYSTEM = {"explorer.exe", "applicationframehost.exe", "systemsettings.exe", "textinputhost.exe", "shellexperiencehost.exe",
          "searchhost.exe", "startmenuexperiencehost.exe", "lockapp.exe", "taskmgr.exe", "gazecam.exe"}

_u, _k, _a = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32", use_last_error=True)
_P = ctypes.c_void_p


class _ENTRY(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD),
                ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("exe", wintypes.WCHAR * 260)]


class _MODULE(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("id", wintypes.DWORD), ("pid", wintypes.DWORD), ("g", wintypes.DWORD),
                ("p", wintypes.DWORD), ("base", _P), ("length", wintypes.DWORD), ("handle", _P),
                ("name", wintypes.WCHAR * 256), ("path", wintypes.WCHAR * 260)]


_k.Module32FirstW.argtypes = _k.Module32NextW.argtypes = [_P, ctypes.POINTER(_MODULE)]
_k.CreateToolhelp32Snapshot.restype = _u.GetForegroundWindow.restype = _P
_k.Process32FirstW.argtypes = _k.Process32NextW.argtypes = [_P, ctypes.POINTER(_ENTRY)]
_k.CloseHandle.argtypes = [_P]
_k.OpenProcess.restype = _P
_a.OpenProcessToken.argtypes = [_P, wintypes.DWORD, ctypes.POINTER(_P)]
_a.GetTokenInformation.argtypes = [_P, ctypes.c_int, _P, wintypes.DWORD, _P]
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


def scs_folder(exe, docs=None):
    if docs is None:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            docs = os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0])  # OneDrive로 옮긴 문서 폴더도 따른다
    return Path(docs) / SCS[exe]


def trackir_off(exe, docs=None):
    """유로트럭·아메리칸 트럭의 설정 파일에서 TrackIR이 꺼져 있는지."""
    if exe not in SCS:
        return False
    try:
        text = (scs_folder(exe, docs) / "config.cfg").read_text("utf-8", "replace")
    except OSError:
        return False
    return re.search(r'^\s*uset\s+g_trackir\s+"0"', text, re.M) is not None


def scs_mixes(exe, docs=None):
    """가장 최근에 쓴 프로필의 controls.sii에서 TrackIR 줄만 {이름: 식}으로. 못 찾으면 빈 dict."""
    if exe not in SCS:
        return {}
    try:
        folder = scs_folder(exe, docs)
        files = [f for d in ("profiles", "steam_profiles") for f in (folder / d).glob("*/controls.sii")]
        text = max(files, key=lambda f: f.stat().st_mtime).read_text("utf-8", "replace")
    except (OSError, ValueError):
        return {}
    return dict(re.findall(r'"mix (trackir\w+) `([^`]*)`"', text))


def modules(pid):
    """그 프로그램이 불러온 DLL 경로들. 읽을 수 없으면 None."""
    snap, m, found = _k.CreateToolhelp32Snapshot(0x18, pid), _MODULE(), []
    if snap in (None, _P(-1).value):
        return None
    m.size = ctypes.sizeof(m)
    more = _k.Module32FirstW(snap, ctypes.byref(m))
    while more:
        found.append(m.path)
        more = _k.Module32NextW(snap, ctypes.byref(m))
    _k.CloseHandle(snap)
    return found


def report(game, engine, dll_dir, docs=None):
    """연결이 어디서 끊기는지 가리는 정보. 사용자 이름이 든 경로는 넣지 않는다."""
    out = engine.output
    lines = [f"연동 방식: {engine.s.output}, 추적: {'켬' if out else '끔'}, 지금 각도: {engine.angle:+.0f}도",
             f"머리 추적: {'켬' if engine.s.head_on else '끔'}, 방식 {engine.s.mode}"]
    if hasattr(out, "ids"):
        lines.append("게임 번호 {}, 답한 번호 {}".format(*out.ids))
    if not game:
        return "\n".join(lines + ["게임: 찾지 못함"])
    pid, exe = game
    lines.append(f"게임: {exe}")
    dlls = modules(pid)
    if dlls is None:
        lines.append("DLL: 읽을 수 없음(게임이 관리자 권한일 수 있음)")
    else:
        ours = os.path.normcase(os.path.abspath(dll_dir))
        hit = [Path(d).name + (" (GazeCam)" if os.path.normcase(os.path.dirname(os.path.abspath(d))) == ours else " (다른 프로그램)")
               for d in dlls if re.search(r"npclient|freetrack|tobii|trackir", Path(d).name, re.I)]
        lines.append("DLL: " + (", ".join(hit) or "추적용 DLL을 불러오지 않음"))
    if exe in SCS:
        lines.append(f"g_trackir: {'0' if trackir_off(exe, docs) else '0이 아님'}")
        lines += [f"{k}: {v}" for k, v in scs_mixes(exe, docs).items()] or ["controls.sii에서 TrackIR 줄을 찾지 못함"]
    return "\n".join(lines)


def elevated(pid):
    """관리자 권한으로 켠 프로그램인지. Windows는 일반 권한 앱이 그런 창에 보내는 마우스와 키를 조용히 버린다."""
    proc = _k.OpenProcess(0x1000, False, pid)
    if not proc:
        return False
    token, value, size = _P(), wintypes.DWORD(), wintypes.DWORD()
    try:
        if not _a.OpenProcessToken(proc, 8, ctypes.byref(token)):
            return ctypes.get_last_error() == 5
        ok = _a.GetTokenInformation(token, 20, ctypes.byref(value), 4, ctypes.byref(size))
        _k.CloseHandle(token)
        return bool(ok and value.value)
    finally:
        _k.CloseHandle(proc)


def problem(exe, pid, output):
    """이 연동 방식이 듣지 않을 까닭을 알면 그 안내, 모르면 빈 글."""
    if output == "trackir" and trackir_off(exe):
        return f'게임의 TrackIR이 꺼져 있습니다. 게임을 끄고 문서\\{SCS[exe]}\\config.cfg의 g_trackir를 "1"로 바꾸세요.'
    mixes = scs_mixes(exe) if output == "trackir" else {}
    for name, need in (("trackiron", "trackir.device.active"), ("trackiryaw", "trackir.device.position.yaw")):
        if name in mixes and need not in mixes[name] and mixes[name].strip() != "1":
            return (f"게임 프로필이 TrackIR을 쓰지 않게 바뀌어 있습니다({name}). 게임을 끄고 문서\\{SCS[exe]} 안의 profiles 또는 "
                    f"steam_profiles에서 쓰는 프로필의 controls.sii를 복사해 둔 뒤, {name} 줄의 ` ` 안을 {need}?0 으로 바꾸세요.")
    if output in ("mouse", "keys") and elevated(pid) and not elevated(os.getpid()):
        return "게임이 관리자 권한이라 Windows가 마우스와 키를 막습니다. 게임을 일반 권한으로 켜세요."
    return ""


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
