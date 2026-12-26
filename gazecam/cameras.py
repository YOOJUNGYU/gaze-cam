"""연결된 웹캠(내장·USB 공통)의 이름과 열기. Windows Media Foundation을 쓴다."""
import ctypes
import os
from ctypes import POINTER, byref, c_uint32, c_void_p, wintypes

# USB 웹캠이 수십 초 걸려 열리는 문제를 막는다. cv2를 불러오기 전에 정해야 한다.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
import cv2


class _GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), byref(self))


_SOURCE_TYPE = _GUID("{C60AC5FE-252A-478F-A0EF-BC8FA5F7CAD3}")
_VIDEO = _GUID("{8AC3587A-4AE7-42D8-99E0-0A6013EEF90F}")
_NAME = _GUID("{60D0E559-52F8-4FA2-BBCE-ACDB34A8EC01}")


def _call(obj, slot, *args):
    """COM 객체의 slot번째 함수를 부른다."""
    table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *[c_void_p] * len(args))(table[slot])(obj, *args)


def names():
    """이름 목록. 순서는 OpenCV의 CAP_MSMF 번호와 같다."""
    ole, mf, plat = ctypes.windll.ole32, ctypes.windll.mf, ctypes.windll.mfplat
    started = ole.CoInitializeEx(None, 0) >= 0
    found, attrs, items, count = [], c_void_p(), POINTER(c_void_p)(), c_uint32()
    try:
        if plat.MFStartup(0x20070, 1) < 0:
            return found
        try:
            if plat.MFCreateAttributes(byref(attrs), 1) < 0:
                return found
            _call(attrs, 24, byref(_SOURCE_TYPE), byref(_VIDEO))  # SetGUID
            if mf.MFEnumDeviceSources(attrs, byref(items), byref(count)) < 0:
                return found
            for i in range(count.value):
                item, text, n = c_void_p(items[i]), c_void_p(), c_uint32()
                name = f"웹캠 {i + 1}"
                if _call(item, 13, byref(_NAME), byref(text), byref(n)) >= 0:  # GetAllocatedString
                    name = ctypes.wstring_at(text.value) or name
                    ole.CoTaskMemFree(text)
                _call(item, 2)  # Release
                same = sum(f == name or f.startswith(name + " #") for f in found)
                found.append(f"{name} #{same + 1}" if same else name)  # 같은 모델 두 대 구분
            ole.CoTaskMemFree(items)
        finally:
            if attrs:
                _call(attrs, 2)
            plat.MFShutdown()
        return found
    finally:
        if started:
            ole.CoUninitialize()


def open_camera(index):
    cap = cv2.VideoCapture(index, cv2.CAP_MSMF)
    if not cap.isOpened() and index == 0:
        # ponytail: 번호 순서가 다를 수 있어 첫 웹캠만 DirectShow로 다시 시도한다
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    for w, h in ((1280, 720), (640, 480)):  # 눈이 크게 찍힐수록 정확하다. 720p가 느린 웹캠은 480p로 쓴다
        for prop, value in ((cv2.CAP_PROP_FRAME_WIDTH, w), (cv2.CAP_PROP_FRAME_HEIGHT, h), (cv2.CAP_PROP_FPS, 30)):
            cap.set(prop, value)
        if not 0 < cap.get(cv2.CAP_PROP_FPS) < 20:
            break
    return cap
