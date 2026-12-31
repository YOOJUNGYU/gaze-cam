"""GazeCam 창, 보정 화면, 시선 점, 단축키."""
import ctypes
import faulthandler
import json
import os
import sys
import threading
import time
import tkinter as tk
import traceback
import winreg
from ctypes import wintypes
from pathlib import Path
from tkinter import messagebox, ttk

import cv2
import numpy as np

from . import __version__, cameras, games, gaze, guard, outputs, settings, updater, widgets as ui
from .engine import Engine
from .marker import GazeDot
from .tray import Tray, show_running
from .widgets import (AMBER, DEEP, EDGE, HOVER, INK, LIT, ON_SIGN, PANEL, PAPER, RAISED, RED, SIGN, SOFT, Button, Check, Presets,
                      Slider, font, plate, px)

ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "assets"
STATE = settings.DATA / "state.json"  # 다시 켜졌을 때 이어 갈 상태
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
user32 = ctypes.windll.user32


class Hotkeys(threading.Thread):
    """게임 중에도 듣는 전역 단축키. F1~F12와 Ctrl+F1~F12."""

    def __init__(self, names, callback):
        super().__init__(daemon=True)
        self.names, self.callback, self.failed, self._id = names, callback, [], None
        self.ready = threading.Event()
        self.start()
        self.ready.wait(2)

    def run(self):
        self._id = ctypes.windll.kernel32.GetCurrentThreadId()
        for i, name in enumerate(self.names):
            if not user32.RegisterHotKey(None, i + 1, 0x4000 | 2 * name.startswith("Ctrl+"), 0x6F + int(name.split("F")[1])):
                self.failed.append(name)
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:
                self.callback(msg.wParam - 1)
        for i in range(len(self.names)):
            user32.UnregisterHotKey(None, i + 1)

    def close(self):
        user32.PostThreadMessageW(self._id, 0x0012, 0, 0)
        self.join(2)


class Calibration:
    """점 13개를 따라 본 뒤 가운데 점을 보며 고개를 돌린다."""
    POINTS = [(0, 0), (-0.9, 0), (0.9, 0), (0, 0.9), (0, -0.9), (-0.9, 0.9), (0.9, 0.9), (0.9, -0.9), (-0.9, -0.9),
              (-0.45, 0.45), (0.45, 0.45), (0.45, -0.45), (-0.45, -0.45)]
    SETTLE, HOLD, HEAD = 0.8, 0.8, 8.0

    def __init__(self, app):
        self.app, self.e = app, app.engine
        self.e.stop()
        w = self.w = tk.Toplevel(app.root, bg=DEEP, cursor="none")
        w.attributes("-fullscreen", True, "-topmost", True)
        self.c = tk.Canvas(w, bg=DEEP, highlightthickness=0)
        self.c.pack(fill="both", expand=True)
        w.bind("<Escape>", lambda _: self.finish(None))
        w.bind("<space>", lambda _: self.begin())
        w.protocol("WM_DELETE_WINDOW", lambda: self.finish(None))
        w.focus_force()
        self.step, self.started, self.data, self.done = -1, 0.0, [], False
        w.update()
        self.sw, self.sh = w.winfo_width(), w.winfo_height()
        self.text("평소 게임할 때처럼 앉아 주세요.\n\n점이 나타나면 고개는 두고 눈으로만 따라가세요. 약 30초 걸립니다.\n\n"
                  "스페이스 키: 시작      Esc: 취소", self.sh / 2)

    def text(self, s, y):
        self.c.create_text(self.sw / 2, y, text=s, fill=INK, font=font(26), justify="center")

    def begin(self):
        if self.step == -1:
            self.e.collect = self.data
            self.next()

    def next(self):
        self.step += 1
        self.started = time.perf_counter()
        self.e.collect_target = None
        self.tick()

    def tick(self):
        if self.done:
            return
        t = time.perf_counter() - self.started
        head = self.step == len(self.POINTS)
        if self.step > len(self.POINTS):
            return self.solve()
        u, v = (0, 0) if head else self.POINTS[self.step]
        length = self.HEAD if head else self.HOLD
        if t >= self.SETTLE:
            self.e.collect_target = (u, v)
        if t >= self.SETTLE + length:
            return self.next()
        self.c.delete("all")
        x, y = (u + 1) / 2 * self.sw, (1 - v) / 2 * self.sh
        r = 10 + 24 * max(0, 1 - t / self.SETTLE)
        self.c.create_oval(x - r, y - r, x + r, y + r, outline=INK, width=3)
        self.c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=INK, outline="")
        if head:
            self.text("가운데 점을 계속 보면서\n고개를 왼쪽, 오른쪽, 위, 아래로 천천히 돌려 주세요.", self.sh * 0.3)
        if self.e.face is None:
            self.text("얼굴이 보이지 않습니다", self.sh * 0.7)
        self.w.after(15, self.tick)

    def solve(self):
        try:
            self.finish(gaze.fit([f for f, _ in self.data], [t for _, t in self.data]))
        except ValueError as e:
            self.finish(None, str(e))

    def finish(self, result, error=""):
        if self.done:
            return
        self.done = True
        self.e.collect = self.e.collect_target = None
        self.w.destroy()
        self.app.calibrated(result, error)


W, H, COL = 1060, 788, 464  # 창 크기, 설정 한 줄의 너비
# 설정 설명: 이름 -> (제목, 설명)
INFO = {
    "smooth": ("부드러움", "높이면 떨림이 줄고 천천히 돕니다."),
    "max_speed": ("최대 회전 속도", "1초에 도는 각도. 휙휙 돌면 낮추세요."),
    "gaze_gain": ("시선 민감도", "높이면 눈을 조금만 돌려도 많이 돕니다."),
    "deadzone": ("중앙 무반응 구간", "정면을 볼 때 떨리면 넓히세요."),
    "max_angle": ("최대 각도", "미러가 안 보이면 높이세요."),
    "curve": ("가장자리 가속", "높이면 화면 끝에서만 많이 돕니다."),
    "step_angle": ("각도 전환의 각도", "'각도 전환' 방식에서만 씁니다."),
    "head_on": ("머리 움직임도 추적", "고개를 돌린 만큼 카메라가 더 돕니다."),
    "head_gain": ("머리 민감도", "2배면 고개 10도에 약 20도 돕니다."),
    "lock_vertical": ("세로 고정", "위아래를 봐도 좌우로만 움직입니다."),
    "invert": ("좌우 반전", "카메라가 반대로 돌 때만 켜세요."),
    "show_gaze": ("보는 곳을 화면에 표시", "시선이 잘 맞는지 확인할 때 켜세요."),
    "auto_update": ("자동 업데이트", "끄면 인터넷에 연결하지 않습니다."),
    "mouse_ratio": ("마우스 이동량", "카메라가 덜 돌면 높이세요."),
}
MODE_HELP = {"A": "보는 만큼 돕니다. 대부분 이것이 맞습니다.", "B": "화면 끝을 보면 정해진 각도로 돕니다.",
             "C": "고개로 돌리고 시선은 조금만 더합니다."}
PRESET_HELP = {
    "가장 부드럽게": "멀미가 나거나 편하게 달릴 때 고르세요.",
    "부드럽게": "트럭처럼 느긋하게 운전할 때 고르세요.",
    "추천": "대부분의 게임에 알맞습니다.",
    "조금 빠르게": "코너가 잦은 레이싱에 고르세요.",
    "빠르게": "반응이 먼저일 때 고르세요. 덜 부드럽습니다.",
}
OUTPUT_HELP = {
    "trackir": "헤드 트래킹(TrackIR)을 지원하는 게임에 씁니다. 유로트럭 2, 아세토 코르사 컴페티치오네 등입니다.\n"
               "GazeCam을 켠 뒤 게임을 켜고, 게임 설정에 TrackIR 항목이 있으면 켭니다. 컴페티치오네는 1번 조종석 시점에서만 됩니다.\n"
               "연결되면 위의 '추적 중' 아래에 게임 이름이나 번호가 나옵니다.",
    "mouse": "헤드 트래킹은 없지만 마우스로 둘러볼 수 있는 게임에 씁니다. 가운데가 조금씩 어긋날 수 있으니 TrackIR이 되는 게임에는 쓰지 마세요.\n게임 창이 앞에 있을 때만 마우스를 움직입니다. "
             "게임에서 단추를 누른 채 둘러본다면 '함께 누를 단추'를 고르세요.",
    "keys": "'왼쪽 보기', '오른쪽 보기' 키만 있는 게임에 씁니다. 화면 끝을 보면 키를 누르고, 반대쪽 끝을 보면 뗍니다.\n"
            "아래 키를 게임의 키 설정과 똑같이 맞추세요.",
    "udp": "OpenTrack 신호를 받는 게임 모드에 씁니다. GazeCam이 직접 보내므로 OpenTrack 프로그램은 필요 없습니다.\n"
           "주소와 포트를 받는 쪽과 똑같이 맞추세요. 같은 PC라면 127.0.0.1과 4242 그대로 두면 됩니다.",
}
PROBLEM = "이 연동 방식은 지금 게임에 듣지 않습니다. [안내 열기]를 누르면 까닭과 해결 방법이 나옵니다."
OUTPUT_SHORT = {"trackir": "TrackIR을 지원하는 게임에 씁니다.", "mouse": "마우스로 둘러보는 게임에 씁니다.",
                "keys": "보기 키만 있는 게임에 씁니다.", "udp": "OpenTrack 신호를 받는 모드에 씁니다."}


class App:
    def __init__(self, hidden=False, recovered=False):
        self.s = settings.load()
        root = self.root = tk.Tk()
        state = read_state() if recovered else {}
        if hidden or state.get("hidden"):
            root.withdraw()
        root.title("GazeCam")
        root.resizable(False, False)
        root.configure(bg=PAPER)
        root.iconbitmap(default=str(ASSETS / "icon.ico"))
        # 화면 배율을 따르되 작은 화면에서는 창이 잘리지 않게 줄인다
        ui.scale = min(root.winfo_fpixels("1i") / 96, (root.winfo_screenheight() - 90) / H,
                       (root.winfo_screenwidth() - 20) / W)
        self.style()
        self.events, self._save_job = [], None
        self.update_info, self.update_text = None, ""
        self.calibrating, self.hotkeys = False, None
        outputs.register(ASSETS / "trackir")
        self.engine = Engine(self.s, ASSETS, log_error)
        self.guide = None  # 안내 창에서 고른 게임
        self.guide_win = self.cam_win = None
        self.problem = ""  # 지금 게임에 이 연동 방식이 듣지 않는 까닭
        self.game, self.saved = None, None  # 실행 중인 게임 (번호, 실행 파일 이름)
        self.dot = GazeDot(root, px(150))
        self.build()
        self.bind_hotkeys()
        self.tray = Tray(ASSETS / "icon.ico", self.tray_menu, self.events.append)
        self.actions = {0: self.toggle, 1: self.recenter, "toggle": self.toggle, "open": self.open_window, "quit": self.quit}
        self.closed = False
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.report_callback_exception = lambda *a: log_error(*a)
        if not self.tray.ok:
            root.deiconify()
        settings.DATA.mkdir(parents=True, exist_ok=True)
        self.hang_log = open(guard.HANG_LOG, "w", encoding="utf-8")
        if recovered:
            if self.s.output == "keys":  # 멈추기 전에 누르고 있던 키를 뗀다
                for k in (self.s.key_left, self.s.key_right):
                    if k in outputs.KEYS:
                        outputs.send_key(k, False)
            elif self.s.output == "mouse" and self.s.mouse_button:
                outputs.send_button(self.s.mouse_button, False)
            if state.get("tracking"):
                self.engine.start()
            self.tray.notify("GazeCam을 다시 켰습니다", "프로그램이 멈춰서 하던 상태로 되돌렸습니다.")
        threading.Thread(target=self.update_loop, daemon=True).start()
        if self.s.calibration is None and not recovered and root.state() != "withdrawn":
            root.after(600, self.first_run)
        self.refresh()

    def style(self):
        st = ttk.Style()
        st.theme_use("clam")
        for w in ("TCombobox", "TEntry"):
            st.configure(w, foreground=INK, fieldbackground=RAISED, background=RAISED, bordercolor=EDGE, lightcolor=RAISED,
                         darkcolor=RAISED, arrowcolor=INK, arrowsize=px(12), padding=px(3), insertcolor=INK,
                         selectbackground=RAISED, selectforeground=INK)
            st.map(w, bordercolor=[("focus", LIT)], fieldbackground=[("readonly", RAISED)], background=[("active", HOVER)],
                   foreground=[("readonly", INK)])
        for opt, value in (("font", font(13)), ("background", RAISED), ("foreground", INK),
                           ("selectBackground", SIGN), ("selectForeground", ON_SIGN)):
            self.root.option_add(f"*TCombobox*Listbox.{opt}", value)
        self.dark(self.root)

    def dark(self, win):
        """제목 표시줄도 어둡게."""
        win.update_idletasks()
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(user32.GetParent(win.winfo_id()), 20, ctypes.byref(on), 4)

    # ---- 화면 ----
    def build(self):
        self.root.geometry(f"{px(W)}x{px(H)}")
        self.main = tk.Frame(self.root, bg=PAPER)
        self.main.place(x=px(24), y=px(20), width=px(W - 48), height=px(H - 36))
        self.build_top()
        tk.Label(self.main, text="추천 설정", font=font(14, True), bg=PAPER, fg=INK, bd=0, padx=0).place(x=0, y=px(98))
        self.presets = Presets(self.main, list(settings.PRESETS), self.pick_preset, lambda n: self.tell(n, PRESET_HELP[n]), px(W - 48))
        self.presets.place(x=0, y=px(122))
        self.panel_img = plate(px(500), px(496), px(6), PANEL, PAPER)
        for x in (0, W - 48 - 500):
            tk.Label(self.main, image=self.panel_img, bd=0).place(x=px(x), y=px(188))
        self.left, self.right = (tk.Frame(self.main, bg=PANEL) for _ in range(2))
        self.left.place(x=px(18), y=px(192), width=px(COL), height=px(484))
        self.right.place(x=px(W - 48 - 500 + 18), y=px(192), width=px(COL), height=px(484))
        self.help = tk.Label(self.main, text="항목에 마우스를 올리면 여기에 설명이 나옵니다.", font=font(13), bg=PAPER, fg=INK, anchor="w", bd=0, padx=0)
        self.help.place(x=0, y=px(690), width=px(W - 48), height=px(26))
        self.build_left()
        self.build_right()
        self.build_foot()
        self.mark_preset()

    def build_top(self):
        """고속도로 표지판. 바탕색이 지금 상태를 알린다."""
        c = self.sign = tk.Canvas(self.main, width=px(W - 48), height=px(84), bg=PAPER, highlightthickness=0)
        c.place(x=0, y=0)
        self.sign_img, self.sign_color = c.create_image(0, 0, anchor="nw"), ""
        self.state = c.create_text(px(24), px(26), anchor="w", font=font(21, True), fill=ON_SIGN)
        self.detail = c.create_text(px(24), px(40), anchor="nw", font=font(12), fill=ON_SIGN, width=px(420))
        self.cam_btn = Button(c, "웹캠 미리보기", self.toggle_preview, w=112, h=40, look="sign")
        self.fit_btn = Button(c, "시선 보정", self.calibrate, w=86, h=40, look="sign")
        self.center_btn = Button(c, "", self.recenter, w=154, h=40, look="sign")
        self.toggle_btn = Button(c, "추적 시작", self.toggle, w=160, h=40, look="lit", size=14)
        x = W - 48 - 22
        for b, w in ((self.toggle_btn, 160), (self.center_btn, 154), (self.fit_btn, 86), (self.cam_btn, 112)):
            b.place(x=px(x), y=px(42), anchor="e")
            x -= w + 6
        self.paint_sign(SIGN)

    def paint_sign(self, color):
        if color != self.sign_color:
            self.sign_color = color
            self.sign_photo = plate(px(W - 48), px(84), px(12), color, PAPER, ON_SIGN)
            self.sign.itemconfig(self.sign_img, image=self.sign_photo)
            for b in (self.cam_btn, self.fit_btn, self.center_btn, self.toggle_btn):
                b.config(bg=color)
                b.draw()

    def build_left(self):
        """카메라 움직임. 추천 설정을 누르면 다시 그린다."""
        self.begin(self.left)
        self.heading("카메라")
        self.field("움직이는 방식", MODE_HELP[self.s.mode], lambda p: self.combo(p, "mode", settings.MODES, after=self.build_left))
        self.row("smooth", "{:.0%}")
        self.row("max_speed", "{:.0f}도")
        self.row("gaze_gain", "{:.1f}배")
        self.row("deadzone", "{:.0%}")
        self.row("max_angle", "{:.0f}도")
        self.row("curve", "{:.1f}")
        self.row("step_angle", "{:.0f}도")
        self.row("lock_vertical")
        self.row("invert")
        self.heading("머리")
        self.row("head_on")
        self.row("head_gain", "{:.1f}배")

    def build_right(self):
        """게임 연동과 프로그램. 연동 방식을 바꾸면 그 방식에 필요한 줄만 나온다."""
        def auto(p):
            f = tk.Frame(p, bg=PANEL)
            Check(f, self.s.auto_game, lambda v: self.change("auto_game", v)).pack(side="left")
            Button(f, "게임 추가", self.add_game, w=84, h=28, size=12).pack(side="left", padx=px(14))
            return f
        self.begin(self.right)
        self.heading("게임")
        out = self.s.output
        self.field("연동 방식", OUTPUT_SHORT[out], lambda p: self.combo(p, "output", settings.OUTPUTS, after=self.build_right))
        keys = {k: k for k in outputs.KEYS}
        if out == "trackir":
            self.field("연결 진단", "운전석에서 누르면 상태가 복사됩니다.", lambda p: Button(p, "진단 복사", self.copy_report, w=84, h=28, size=12))
        elif out == "mouse":
            self.field("함께 누를 단추", "시점이 돌아가 있는 동안 누릅니다.", lambda p: self.combo(p, "mouse_button", settings.BUTTONS))
            self.row("mouse_ratio", "{:.1f}")
        elif out == "keys":
            self.field("왼쪽 보기 키", "게임의 키와 똑같이 맞추세요.", lambda p: self.combo(p, "key_left", keys))
            self.field("오른쪽 보기 키", "게임의 키와 똑같이 맞추세요.", lambda p: self.combo(p, "key_right", keys))
        elif out == "udp":
            self.field("주소", "받는 PC의 IP. 같은 공유기 안만 됩니다.", lambda p: self.entry(p, "udp_host", str))
            self.field("포트", "받는 프로그램과 같은 숫자를 쓰세요.", lambda p: self.entry(p, "udp_port", int))
        self.field("게임별 안내", "게임마다 권하는 방식과 할 일입니다.", lambda p: Button(p, "안내 열기", self.open_guide, w=84, h=28, size=12))
        self.field("게임을 켜면 자동 시작", "목록에 없는 게임은 켜 두고 추가하세요.", auto)
        self.heading("웹캠")
        self.row("show_gaze")
        self.field("쓸 웹캠", "내장과 USB를 모두 쓸 수 있습니다.", self.camera_combo)
        fkeys = {k: k for k in [f"Ctrl+F{i}" for i in range(1, 13)] + [f"F{i}" for i in range(1, 13)]}
        self.heading("프로그램")
        self.field("추적 켜기/끄기 단축키", "게임이 쓰는 키와 겹치지 않게 고르세요.", lambda p: self.combo(p, "hotkey_toggle", fkeys))
        self.field("정면 맞추기 단축키", "치우치면 정면을 보며 누르세요.", lambda p: self.combo(p, "hotkey_center", fkeys))
        self.field("Windows와 함께 시작", "숨겨진 아이콘으로 조용히 켜집니다.", lambda p: Check(p, autostart(), autostart))
        self.row("auto_update")

    def build_foot(self):
        f = tk.Frame(self.main, bg=PAPER)
        f.place(x=0, y=px(720), width=px(W - 48), height=px(32))
        self.foot = tk.Label(f, bg=PAPER, fg=SOFT, font=font(12), bd=0, padx=0)
        self.foot.pack(side="left")
        self.foot.button = None
        for text, w, command in (("처음 설정으로", 106, self.reset), ("라이선스", 76, lambda: os.startfile(ASSETS.parent / "licenses")),
                                 ("GitHub 다운로드", 124, lambda: os.startfile(f"https://github.com/{updater.REPO}/releases/latest"))):
            Button(f, text, command, w=w, h=30, size=12).pack(side="right", padx=(px(6), 0))

    def mark_preset(self):
        self.presets.mark(next((n for n, p in settings.PRESETS.items() if all(getattr(self.s, k) == v for k, v in p.items())), None))

    def pick_preset(self, name):
        for k, v in settings.PRESETS[name].items():
            self.change(k, v)
        self.build_left()

    def popup(self, title, w, h, closed):
        win = tk.Toplevel(self.root, bg=PAPER)
        win.withdraw()
        win.title(title)
        win.resizable(False, False)
        win.transient(self.root)
        win.geometry(f"{px(w)}x{px(h)}+{self.root.winfo_rootx() + px((W - w) // 2)}+{self.root.winfo_rooty() + px(60)}")
        win.protocol("WM_DELETE_WINDOW", closed)
        win.bind("<Escape>", lambda _: closed())
        self.dark(win)
        win.deiconify()
        return win

    def open_guide(self):
        """게임마다 권하는 연동 방식과 게임 안에서 할 일. 방식은 단추를 눌러야만 바뀐다."""
        if not self.guide_win:
            self.guide_win = self.popup("게임별 안내", 720, 480, self.close_guide)
            self.guide_win.focus_force()
        exe = self.guide = self.guide or (self.game[1] if self.game and self.game[1] in games.GUIDE else next(iter(games.GUIDE)))
        out, steps, tip = games.GUIDE[exe]
        names = [games.KNOWN[g] for g in games.GUIDE]

        def pick(p):
            cb = ttk.Combobox(p, values=names, state="readonly", width=30, font=font(13))
            cb.set(games.KNOWN[exe])

            def picked(_):
                self.guide = list(games.GUIDE)[cb.current()]
                self.root.after_idle(lambda: self.guide_win and self.open_guide())
            cb.bind("<<ComboboxSelected>>", picked)
            cb.bind("<MouseWheel>", lambda _: "break")
            return cb

        def use(p):
            if self.s.output == out:
                return tk.Label(p, text="지금 쓰는 방식입니다", font=font(13, True), bg=PAPER, fg=LIT, bd=0, padx=0)
            return Button(p, "이 방식 쓰기", lambda: (self.change("output", out), self.build_right(), self.open_guide()), w=110, h=30,
                          look="main", size=12)
        self.begin(self.guide_win, width=720, pad=20)
        self.field("게임", "할 게임을 고르면 설정 방법이 나옵니다.", pick)
        self.field(f"연동 방식: {settings.OUTPUTS[out]}", "단추를 누르기 전에는 바뀌지 않습니다.", use)
        lines = ["GazeCam을 켜 둔 채 게임을 실행합니다.", *steps, f"운전 중 정면을 보며 {self.s.hotkey_center}을 눌러 가운데를 맞춥니다."]
        self.note("\n".join(f"{i}. {x}" for i, x in enumerate(lines, 1)) + (f"\n\n{tip}" if tip else ""), 210)
        self.note(self.problem or OUTPUT_HELP[out], 120)

    def close_guide(self):
        self.guide_win.destroy()
        self.guide_win = None

    def toggle_preview(self):
        if self.cam_win:
            self.cam_win.destroy()
            self.cam_win = None
        else:
            self.cam_win = self.popup("웹캠 미리보기", 640, 360, self.toggle_preview)
            self.preview = tk.Label(self.cam_win, bg=DEEP, fg=INK, font=font(14), compound="center", wraplength=px(560))
            self.preview.place(x=0, y=0, width=px(640), height=px(360))
        self.cam_btn.set("미리보기 닫기" if self.cam_win else "웹캠 미리보기")

    # ---- 화면 부품 ----
    def begin(self, body, width=COL, pad=0):
        """이 칸을 비우고 위에서부터 다시 채운다."""
        for w in body.winfo_children():
            w.destroy()
        self.body, self.x, self.y, self.inner = body, px(pad), px(pad), px(width - 2 * pad)

    def heading(self, text):
        self.y += px(10)
        name = tk.Label(self.body, text=text, font=font(14, True), bg=self.body["bg"], fg=INK, bd=0, padx=0)
        name.place(x=self.x, y=self.y)
        left = self.x + name.winfo_reqwidth() + px(12)
        tk.Frame(self.body, bg=EDGE).place(x=left, y=self.y + px(10), width=self.inner - left, height=1)
        self.y += px(27)

    def tell(self, title, text):
        self.help.config(text=f"{title}: {text}")

    def field(self, title, text, make):
        """왼쪽에 이름, 오른쪽에 조절 부품. 설명은 가리킨 항목의 것만 아래 도움말 줄에 보인다."""
        bg = self.body["bg"]
        f = tk.Frame(self.body, bg=bg)
        f.place(x=self.x, y=self.y, width=self.inner, height=px(33))
        self.y += px(33)
        name = tk.Label(f, text=title, font=font(13), bg=bg, fg=INK, bd=0, padx=0)
        name.place(x=0, y=px(16), anchor="w")
        w = make(f)
        w.place(x=px(186), y=px(16), anchor="w")
        if isinstance(w, Check):
            name.bind("<Button-1>", lambda _: w.flip())
        f.bind("<Enter>", lambda _: self.tell(title, text))
        for c in (w, *w.winfo_children()):
            c.bind("<FocusIn>", lambda _: self.tell(title, text), add="+")

    def row(self, name, fmt=""):
        cur, put = getattr(self.s, name), lambda v: self.change(name, v)
        if not fmt:
            self.field(*INFO[name], lambda p: Check(p, cur, put))
        else:
            default = getattr(settings.Settings(), name)
            self.field(*INFO[name], lambda p: Slider(p, cur, *settings.RANGES[name], default, fmt, put, w=COL - 186))

    def note(self, text, h):
        f = tk.Frame(self.body, bg=PANEL)
        f.place(x=self.x, y=self.y + px(8), width=self.inner, height=px(h))
        tk.Label(f, text=text, font=font(13), bg=PANEL, fg=INK, justify="left", wraplength=self.inner - px(32)).place(
            x=px(14), y=px(12), anchor="nw")
        self.y += px(h + 8)

    def combo(self, parent, name, options, after=None):
        names, values = list(options.values()), list(options)
        cb = ttk.Combobox(parent, values=names, state="readonly", width=30, font=font(13))
        cur = getattr(self.s, name)
        cb.current(values.index(cur) if cur in values else 0)

        def picked(_):
            self.change(name, values[cb.current()])
            cb.selection_clear()
            if after:
                self.root.after_idle(after)
        cb.bind("<<ComboboxSelected>>", picked)
        cb.bind("<MouseWheel>", lambda _: "break")
        return cb

    def camera_combo(self, parent):
        """목록은 펼칠 때마다 새로 읽어, 방금 꽂은 USB 웹캠도 나온다."""
        first = "자동 (첫 번째 웹캠)"
        cb = ttk.Combobox(parent, state="readonly", width=30, font=font(13),
                          postcommand=lambda: cb.config(values=[first, *cameras.names()]))
        cb.set(self.s.camera or first)
        cb.bind("<<ComboboxSelected>>", lambda _: (self.change("camera", "" if cb.current() == 0 else cb.get()),
                                                   cb.selection_clear()))
        cb.bind("<MouseWheel>", lambda _: "break")
        return cb

    def entry(self, parent, name, kind):
        e = ttk.Entry(parent, width=32, font=font(13))
        e.insert(0, getattr(self.s, name))

        def commit(_):
            try:
                v = kind(e.get().strip())
                lo, hi = settings.RANGES.get(name, (v, v))
                if not lo <= v <= hi:
                    raise ValueError
            except ValueError:
                e.delete(0, "end")
                e.insert(0, getattr(self.s, name))
                return
            if v != getattr(self.s, name):
                self.change(name, v)
        e.bind("<FocusOut>", commit)
        e.bind("<Return>", commit)
        return e

    # ---- 동작 ----
    def change(self, name, value):
        setattr(self.s, name, value)
        self.mark_preset()
        if name in ("output", "mouse_ratio", "mouse_button", "key_left", "key_right", "udp_host", "udp_port"):
            self.check_game()
            if self.engine.tracking:
                self.engine.start()
        if name.startswith("hotkey"):
            self.bind_hotkeys()
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(500, self.save)

    def save(self):
        self._save_job = None
        try:
            self.s.save()
        except OSError as e:
            self.engine.output_error = f"설정을 저장하지 못했습니다: {e}"

    def reset(self):
        if messagebox.askyesno("GazeCam", "보정과 웹캠, 추가한 게임을 뺀 모든 설정을 처음 값으로 되돌릴까요?"):
            fresh = settings.Settings(calibration=self.s.calibration, camera=self.s.camera, games=self.s.games, tray_told=True)
            self.engine.stop()
            for k, v in vars(fresh).items():
                setattr(self.s, k, v)
            self.save()
            self.main.destroy()
            self.build()
            self.bind_hotkeys()

    def bind_hotkeys(self):
        if self.hotkeys:
            self.hotkeys.close()
        self.hotkeys = Hotkeys((self.s.hotkey_toggle, self.s.hotkey_center), self.events.append)
        if self.hotkeys.failed:
            self.engine.output_error = f"단축키 {', '.join(self.hotkeys.failed)} 를 다른 프로그램이 쓰고 있습니다. 아래에서 바꿔 주세요."
        self.center_btn.set(f"정면 맞추기 {self.s.hotkey_center}")

    def toggle(self):
        if self.calibrating:
            return
        self.engine.stop() if self.engine.tracking else self.engine.start()

    # ---- 게임 자동 시작 ----
    def game_name(self):
        return games.KNOWN.get(self.game[1], self.game[1])

    def advice(self):
        now, best = self.s.output, games.GUIDE.get(self.game[1], (self.s.output,))[0]
        return self.problem or f"추적을 시작했습니다. 연동 방식: {settings.OUTPUTS[now]}" + (
            f"\n이 게임에는 '{settings.OUTPUTS[best]}'을 권합니다. [게임별 안내]를 보세요." if best != now else "")

    def copy_report(self):
        text = f"GazeCam {__version__}\n" + games.report(self.game, self.engine, ASSETS / "trackir")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        messagebox.showinfo("GazeCam 진단 (복사됨)", text)

    def check_game(self):
        self.problem = games.problem(self.game[1], self.game[0], self.s.output) if self.game else ""

    def add_game(self):
        menu = tk.Menu(self.root, tearoff=0, font=font(13))
        for exe in games.windowed():
            menu.add_command(label=exe, command=lambda e=exe: (self.s.games.append(e), self.save(), self.watch_game()))
        if menu.index("end") is None:
            menu.add_command(label="창이 열린 프로그램이 없습니다", state="disabled")
        menu.tk_popup(*self.root.winfo_pointerxy())

    def watch_game(self):
        running = games.processes()
        if not running:  # 목록을 못 읽은 것이지 게임이 꺼진 것이 아니다
            return
        if self.game:
            if running.get(self.game[0]) == self.game[1]:
                return
            self.game = self.engine.game_pid = None
            self.check_game()
            self.engine.game_closed()
            if self.s.auto_game:
                self.engine.stop()
        else:
            self.game = games.find(running, games.KNOWN.keys() | set(self.s.games))
            if not self.game:
                return
            self.engine.game_pid = self.game[0]
            self.check_game()
            if self.s.auto_game and not self.engine.tracking and not self.calibrating:
                self.engine.start()
                ok = self.engine.tracking
                self.tray.notify(f"{self.game_name()} 감지", self.advice() if ok
                                 else self.engine.output_error)

    def recenter(self):
        self.engine.recenter()
        self.save()

    def first_run(self):
        if messagebox.askokcancel("GazeCam", "처음 한 번, 눈의 움직임을 맞추는 시선 보정이 필요합니다.\n지금 할까요? (약 30초)"):
            self.calibrate()

    def calibrate(self):
        if self.calibrating:
            return
        if self.engine.face is None:
            messagebox.showwarning("GazeCam", self.engine.error or "얼굴이 보이지 않습니다.")
            return
        self.calibrating = True
        Calibration(self)

    def calibrated(self, result, error):
        self.calibrating = False
        if result:
            self.engine.map = result
            self.engine.output_error = ""
            self.s.calibration = result.to_dict()
            self.save()
            messagebox.showinfo("GazeCam", f"보정을 마쳤습니다. 예상 오차는 화면 폭의 약 {max(result.error * 50, 1):.0f}%입니다.\n" +
                                ("오차가 큽니다. 얼굴 앞쪽을 밝게 하고 다시 보정하면 좋아집니다." if result.error > 0.16 else
                                 "'보는 곳을 화면에 표시'를 켜면 잘 맞는지 볼 수 있습니다."))
        elif error:
            messagebox.showwarning("GazeCam", error)

    # ---- 업데이트 ----
    def update_loop(self):
        while True:
            if self.s.auto_update:
                try:
                    up = updater.check(__version__)
                    if up:
                        self.update_text = f"새 버전 {up.version} 받는 중…"
                        updater.download(up)
                        self.update_info = up
                    self.update_text = "" if up else "최신 버전입니다"
                except Exception as e:  # 네트워크 문제로 앱이 멈추면 안 된다
                    self.update_text = "업데이트를 확인하지 못했습니다"
                    log_error(type(e), e, e.__traceback__)
            time.sleep(6 * 3600)

    def install_update(self):
        self.engine.stop()
        if updater.install(self.update_info):
            self.quit()
        else:
            self.update_info, self.update_text = None, "받은 파일이 손상되어 지웠습니다. 다음에 다시 받습니다."

    # ---- 주기 갱신 ----
    def refresh(self):
        """한 부분이 실패해도 다음 갱신은 반드시 예약한다. 멈추면 단축키와 종료까지 함께 죽는다."""
        try:
            while self.events and not self.closed:
                self.actions[self.events.pop(0)]()
            if not self.closed:
                self.update()
        except Exception as e:
            log_error(type(e), e, e.__traceback__)
        finally:
            if not self.closed:
                self.root.after(16, self.refresh)

    def update(self):
        e = self.engine
        self.tick = getattr(self, "tick", 0) + 1
        if self.tick % 30 == 1:  # 이 줄이 HANG초 동안 다시 불리지 않으면 끝내고, 지킴이가 다시 켠다
            faulthandler.dump_traceback_later(guard.HANG, exit=True, file=self.hang_log)
        if self.tick % 120 == 2:
            self.watch_game()
        hidden = self.root.state() == "withdrawn"
        # 창도 없고 추적도 안 하면 웹캠을 끈다
        e.paused = hidden and not e.tracking and not self.s.show_gaze and not self.calibrating
        self.write_state({"hidden": hidden, "tracking": e.tracking})
        self.tray.tip("GazeCam - 추적 중" if e.tracking else "GazeCam")
        self.dot.update(e.uv if self.s.show_gaze and not self.calibrating else None)
        # 게임 중에는 창을 거의 그리지 않아 성능을 아낀다
        busy = e.tracking and games.foreground_pid() != os.getpid()
        if not self.calibrating and self.root.state() == "normal" and self.tick % (60 if busy else 2) == 0:
            if self.cam_win:
                self.draw_preview()
            if busy or self.tick % 4 == 0:
                self.draw()

    def write_state(self, state):
        if state != self.saved:
            self.saved = state
            try:
                STATE.write_text(json.dumps(state), "utf-8")
            except OSError:
                pass

    def draw_preview(self):
        frame, face, w, h = self.engine.frame, self.engine.face, px(640), px(360)
        self.preview.config(text=self.engine.error)
        if frame is None:
            self.preview.config(image="")
            return
        k = min(w / frame.shape[1], h / frame.shape[0])
        img = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        if face is not None:
            for i in (33, 133, 362, 263, 159, 145, 386, 374, 468, 473):
                q = face.points[i] * k
                color, r = ((96, 92, 255), 3) if i >= 468 else ((235, 235, 235), 2)
                cv2.circle(img, (int(q[0]), int(q[1])), px(r), color, -1, cv2.LINE_AA)
        self.image = ui.photo(np.ascontiguousarray(img[:, ::-1]))
        self.preview.config(image=self.image)

    def draw(self):
        e, on = self.engine, self.engine.tracking
        self.toggle_btn.set(f"{'추적 중지' if on else '추적 시작'}  {self.s.hotkey_toggle}")
        if e.error:
            state, color, text = "웹캠 확인 필요", RED, e.error
        elif e.map is None:
            state, color, text = "시선 보정이 필요합니다", AMBER, "[시선 보정]을 누르고 화면의 점을 따라 보세요. 약 30초 걸립니다."
        elif on:
            state, color, text = "추적 중", AMBER if self.problem else SIGN, (
                PROBLEM if self.problem else e.output.status if e.output else "")
        else:
            state, color, text = "준비됨", AMBER if self.problem else SIGN, PROBLEM if self.problem else f"초당 {e.fps:.0f}장으로 눈을 보고 있습니다."
        bad = e.output_error and not on
        if self.update_info and not on and not bad and not e.error:
            text = f"새 버전 {self.update_info.version}이 준비됐습니다. 아래 단추로 설치하세요."
        self.paint_sign(RED if bad else color)
        self.sign.itemconfig(self.state, text=state)
        self.sign.itemconfig(self.detail, text=e.output_error if bad else text)
        self.foot.config(text=f"GazeCam {__version__}   {self.update_text}")
        if self.update_info and not self.foot.button:
            self.foot.button = Button(self.foot.master, f"새 버전 {self.update_info.version} 설치", self.install_update,
                                      w=150, h=30, look="main", size=12)
            self.foot.button.pack(side="left", padx=px(10))

    def tray_menu(self):
        return [("open", "GazeCam 열기"),
                ("toggle", f"{'추적 중지' if self.engine.tracking else '추적 시작'}\t{self.s.hotkey_toggle}"),
                ("quit", "종료")]

    def open_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self):
        """닫기 단추. 앱은 숨겨진 아이콘에 남는다."""
        if not self.tray.ok:  # 아이콘이 없으면 다시 열 방법이 없으므로 최소화만 한다
            return self.root.iconify()
        if self.cam_win:
            self.toggle_preview()
        if self.guide_win:
            self.close_guide()
        self.root.withdraw()
        if not self.s.tray_told:
            self.tray.notify("GazeCam이 계속 켜져 있습니다", "끝내려면 이 아이콘을 우클릭하고 [종료]를 누르세요.")
            self.change("tray_told", True)

    def quit(self):
        """끝내는 도중 무엇이 막히더라도 8초 안에는 반드시 끝난다."""
        self.closed = True
        faulthandler.cancel_dump_traceback_later()
        end = threading.Timer(8, os._exit, (0,))
        end.daemon = True
        end.start()
        for step in (outputs.unregister, self.save, self.engine.close, self.hotkeys.close, self.tray.close, self.root.destroy):
            try:
                step()
            except Exception as e:
                log_error(type(e), e, e.__traceback__)


def read_state():
    try:
        d = json.loads(STATE.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def autostart(on=None):
    """Windows 시작 프로그램 등록. on이 없으면 지금 상태를 돌려준다."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, "GazeCam", 0, winreg.REG_SZ, f'"{sys.executable}" --hidden')
        try:
            if on is False:
                winreg.DeleteValue(k, "GazeCam")
            return bool(winreg.QueryValueEx(k, "GazeCam")[0])
        except OSError:
            return False


_logged = {}


def log_error(kind, value, tb):
    text, now = "".join(traceback.format_exception(kind, value, tb)), time.monotonic()
    if now - _logged.get(text, -60) < 60:  # 되풀이되는 오류로 기록이 넘치지 않게 한다
        return
    _logged[text] = now
    settings.DATA.mkdir(parents=True, exist_ok=True)
    path = settings.DATA / "error.log"
    if path.exists() and path.stat().st_size > 1_000_000:
        path.unlink()
    with open(path, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + text + "\n")


def selftest():
    """설치본에 필요한 파일이 다 있는지 확인. 웹캠과 화면은 쓰지 않는다."""
    from .tracker import Tracker
    assert Tracker(ASSETS / "models").process(np.zeros((480, 640, 3), np.uint8)) is None
    assert len(outputs.load_games(ASSETS / "trackir/games.csv")) > 500
    for name in ("NPClient.dll", "NPClient64.dll", "freetrackclient.dll", "freetrackclient64.dll", "TrackIR.exe"):
        assert (ASSETS / "trackir" / name).exists(), name
    tk.Tk().destroy()


def main():
    sys.excepthook = log_error
    threading.excepthook = lambda a: log_error(a.exc_type, a.exc_value, a.exc_traceback)
    updater.block_network()
    if "--cleanup" in sys.argv:
        autostart(False)
        return outputs.unregister()
    if "--selftest" in sys.argv:
        try:
            selftest()
        except BaseException as e:
            log_error(type(e), e, e.__traceback__)
            os._exit(1)
        return
    ctypes.WinDLL("kernel32", use_last_error=True).CreateMutexW(None, False, "GazeCam-single")
    if ctypes.get_last_error() == 183:
        if not show_running():
            user32.MessageBoxW(None, "GazeCam이 이미 실행 중입니다.", "GazeCam", 0x40)
        return
    recovered = "--recovered" in sys.argv
    if getattr(sys, "frozen", False) and not recovered and settings.load().auto_update:
        up = updater.ready(__version__, auto=True)
        if up and updater.install(up):
            return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except OSError:
        pass
    try:
        App("--hidden" in sys.argv, recovered).root.mainloop()
    except BaseException as e:
        log_error(type(e), e, e.__traceback__)
        os._exit(guard.CRASH)
    os._exit(0)  # 웹캠 드라이버가 붙잡고 있어도 기다리지 않는다
