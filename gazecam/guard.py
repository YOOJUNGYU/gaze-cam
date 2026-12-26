"""지킴이. 앱을 자식 프로세스로 켜고, 멈추거나 비정상 종료하면 다시 켠다.

앱은 화면 갱신이 HANG초 동안 없으면 hang.log에 멈춘 위치를 남기고 스스로 끝난다(App.refresh의 faulthandler).
작업 관리자나 설치 프로그램이 끝낸 경우(종료 코드 1, hang.log 없음)는 다시 켜지 않는다.
"""
import ctypes
import subprocess
import sys
import time

from .settings import DATA

HANG = 15
CRASH = 3  # 처리하지 못한 오류로 끝날 때의 종료 코드
HANG_LOG = DATA / "hang.log"


def failed(code):
    try:
        hung = HANG_LOG.stat().st_size > 0
    except OSError:
        hung = False
    return hung or code not in (0, 1)


def supervise(command, extra=(), limit=3, window=300, pause=1.0):
    """끝난 까닭이 정상이면 True. window초 안에 limit번 실패하면 포기하고 False."""
    crashes = []
    while True:
        HANG_LOG.unlink(missing_ok=True)
        code = subprocess.Popen([*command, *extra]).wait()
        if not failed(code):
            return True
        now = time.monotonic()
        crashes = [t for t in crashes if now - t < window] + [now]
        with open(DATA / "error.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + f" 비정상 종료 {code & 0xFFFFFFFF:#x}\n")
            if HANG_LOG.exists():
                f.write(HANG_LOG.read_text("utf-8", "replace") + "\n")
        if len(crashes) >= limit:
            return False
        time.sleep(pause)
        extra = ["--recovered"]  # 이때는 업데이트도 설치하지 않는다


def main():
    args = sys.argv[1:]
    if args not in ([], ["--hidden"]):
        from . import app
        return app.main()
    DATA.mkdir(parents=True, exist_ok=True)
    command = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, sys.argv[0]]
    if not supervise([*command, "--app"], args):
        ctypes.windll.user32.MessageBoxW(None, "GazeCam이 계속 멈춰서 다시 켜지 않았습니다.\n"
                                         f"오류 기록: {DATA / 'error.log'}", "GazeCam", 0x30)
