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
from .avatar import Avatar
from .demo import H as DH, W as DW, Demo
from .engine import Engine
from .marker import GazeDot
from .tray import Tray, show_running
from .widgets import (AMBER, CARD, DEEP, EDGE, GREEN, INK, LAMP, ON_LAMP, PAPER, RAISED, RED, SOFT, Base, Button, Cards,
                      Slider, Toggle, font, icon_font, px)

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
        self.c.create_oval(x - r, y - r, x + r, y + r, outline=LAMP, width=3)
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


# 설정 설명: 이름 -> (아이콘, 제목, 설명, 예시 장면, 예시 위에 표시할 구간)
INFO = {
    "gaze_gain": ("\ue7b3", "시선 민감도", "높이면 눈을 조금만 돌려도 카메라가 많이 돕니다.", "corner", ""),
    "smooth": ("\ue9e9", "부드러움", "높이면 떨림이 줄고 천천히 돕니다. 화면이 출렁이면 높이세요.", "quick", ""),
    "lock_vertical": ("\ue8cb", "세로 고정", "켜면 위아래를 봐도 카메라는 좌우로만 움직입니다.", "vertical", ""),
    "head_on": ("\ue77b", "머리 움직임도 추적", "끄면 눈만 봅니다. 켜면 고개를 돌린 만큼 카메라가 더 돕니다.", "head", ""),
    "head_gain": ("\ue7ad", "머리 민감도", "2배면 고개를 10도 돌릴 때 카메라가 약 20도 돕니다.", "head", ""),
    "deadzone": ("\ue81e", "중앙 무반응 구간", "예시의 밝은 띠 안을 볼 때는 카메라가 움직이지 않습니다. 정면이 떨리면 넓히세요.", "near", "deadzone"),
    "max_angle": ("\ue740", "최대 각도", "카메라가 돌 수 있는 한계입니다. 미러가 안 보이면 높이세요.", "corner", ""),
    "curve": ("\ue9d2", "가장자리 가속", "높이면 가운데는 둔하고 화면 끝에서만 빠르게 돕니다.", "corner", ""),
    "step_angle": ("\ue8ab", "각도 전환의 각도", "'각도 전환' 방식일 때 한 번에 도는 각도입니다.", "corner", "edge"),
    "invert": ("\ue8ab", "좌우 반전", "게임 카메라가 반대로 돌 때만 켜세요.", "tour", ""),
}
MODE_CARDS = {
    "A": ("\ue7b3", "비례", "보는 만큼 부드럽게 돕니다. 코너와 미러에 모두 알맞습니다."),
    "B": ("\ue8ab", "각도 전환", "화면 끝을 보면 정해진 각도로 돕니다. 반대쪽 끝을 보면 돌아옵니다."),
    "C": ("\ue77b", "머리 위주", "고개로 돌리고 시선은 조금만 더합니다. 가장 안정적입니다."),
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
MODE_TEXT = {"A": "corner", "B": "corner", "C": "head"}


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
        ui.scale = min(root.winfo_fpixels("1i") / 96, (root.winfo_screenheight() - 90) / 742,
                       (root.winfo_screenwidth() - 20) / 996)
        self.style()
        self.events, self._save_job = [], None
        self.update_info, self.update_text = None, ""
        self.calibrating, self.hotkeys, self.page = False, None, ""
        self.demo, self.demo_at, self.demo_zone = Demo(), time.perf_counter(), ""
        on = wintypes.BOOL(True)
        user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # Windows의 애니메이션 끄기 설정을 따른다
        self.playing = bool(on.value)
        outputs.register(ASSETS / "trackir")
        self.engine = Engine(self.s, ASSETS, log_error)
        self.guide = None  # 안내 탭에서 고른 게임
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
                         darkcolor=RAISED, arrowcolor=LAMP, arrowsize=px(14), padding=px(5), insertcolor=INK,
                         selectbackground=RAISED, selectforeground=INK)
            st.map(w, bordercolor=[("focus", LAMP)], fieldbackground=[("readonly", RAISED)], background=[("active", EDGE)],
                   foreground=[("readonly", INK)])
        for opt, value in (("font", font(13)), ("background", RAISED), ("foreground", INK),
                           ("selectBackground", LAMP), ("selectForeground", ON_LAMP)):
            self.root.option_add(f"*TCombobox*Listbox.{opt}", value)
        self.root.update_idletasks()
        dark = ctypes.c_int(1)  # 제목 표시줄도 어둡게
        ctypes.windll.dwmapi.DwmSetWindowAttribute(user32.GetParent(self.root.winfo_id()), 20, ctypes.byref(dark), 4)

    # ---- 화면 ----
    def build(self):
        self.root.geometry(f"{px(996)}x{px(742)}")
        self.main = tk.Frame(self.root, bg=PAPER)
        self.main.place(x=px(16), y=px(16), width=px(964), height=px(710))
        self.build_demo()
        self.build_side()
        self.build_tabs()

    def build_demo(self):
        self.dw, self.dh = px(DW), px(DH)
        c = self.view = tk.Canvas(self.main, width=self.dw, height=self.dh + px(62), bg=DEEP, highlightthickness=0)
        c.place(x=0, y=0)
        self.view_img = c.create_image(0, 0, anchor="nw")
        self.view_title = c.create_text(px(16), self.dh + px(20), anchor="w", font=font(14, True), fill=INK)
        self.view_text = c.create_text(px(16), self.dh + px(43), anchor="w", font=font(13), fill=SOFT)
        self.view_angle = c.create_text(self.dw - px(16), self.dh + px(43), anchor="e", font=font(13, True), fill=INK)
        self.live_btn = Button(self.main, "내 시선으로 시험", self.toggle_live, w=150, h=30, icon="\ue7b3", size=12, bg=DEEP)
        self.live_btn.place(x=self.dw - px(162), y=self.dh + px(4))
        self.play_btn = Button(self.main, "멈춤", self.toggle_play, w=76, h=30, icon="\ue769", size=12, bg=DEEP)
        self.play_btn.place(x=self.dw - px(246), y=self.dh + px(4))
        self.show("tour")

    def build_side(self):
        f = tk.Frame(self.main, bg=PAPER)
        f.place(x=px(656), y=0, width=px(308), height=px(342))
        self.pw, self.ph = px(150), px(150)  # 왼쪽 웹캠, 오른쪽 아바타
        self.preview = tk.Canvas(f, width=self.pw, height=self.ph, bg=DEEP, highlightthickness=0)
        self.preview.place(x=0, y=0)
        self.preview_img = self.preview.create_image(0, 0, anchor="nw")
        self.preview_text = self.preview.create_text(self.pw / 2, self.ph / 2, fill=SOFT, font=font(13),
                                                     justify="center", width=self.pw - px(16))
        self.avatar, self.avatar_at = Avatar(), time.perf_counter()
        self.avatar_view = tk.Label(f, bg=DEEP, bd=0)
        self.avatar_view.place(x=px(158), y=0, width=px(150), height=px(150))
        self.state_dot = tk.Label(f, text="\ue91f", font=icon_font(12), bg=PAPER, fg=SOFT)
        self.state_dot.place(x=0, y=px(160))
        self.state = tk.Label(f, font=font(15, True), bg=PAPER, fg=INK, anchor="w")
        self.state.place(x=px(18), y=px(156))
        self.detail = tk.Label(f, font=font(12), bg=PAPER, fg=SOFT, anchor="nw", justify="left", wraplength=px(304))
        self.detail.place(x=0, y=px(182), width=px(308), height=px(36))
        self.toggle_btn = Button(f, "추적 시작", self.toggle, w=308, h=42, icon="\ue768", primary=True, bg=PAPER, size=15)
        self.toggle_btn.place(x=0, y=px(222))
        Button(f, "시선 보정", self.calibrate, w=112, h=34, icon="\ue81d", bg=PAPER).place(x=0, y=px(271))
        self.center_btn = Button(f, "", self.recenter, w=186, h=34, icon="\ue7c9", bg=PAPER)
        self.center_btn.place(x=px(122), y=px(271))
        tk.Label(f, text="보는 곳을 화면에 표시", font=font(13), bg=PAPER, fg=INK).place(x=0, y=px(315))
        self.gaze_toggle = Toggle(f, self.s.show_gaze, lambda v: self.change("show_gaze", v), bg=PAPER)
        self.gaze_toggle.place(x=px(232), y=px(314))

    def build_tabs(self):
        self.tabs = {}
        bar = tk.Frame(self.main, bg=PAPER)
        bar.place(x=0, y=px(356), width=px(964), height=px(40))
        for i, (key, icon, text) in enumerate((("gaze", "\ue7b3", "시선"), ("head", "\ue77b", "머리"),
                                               ("game", "\ue7fc", "게임 연동"),
                                               ("guide", "\ue897", "게임별 안내"), ("fine", "\ue9e9", "세부 조정"),
                                               ("app", "\ue713", "프로그램"))):
            t = Base(bar, px(124), px(40), PAPER)
            t.draw = lambda t=t, k=key, i=icon, x=text: self.paint_tab(t, k, i, x)
            for ev in ("<Button-1>", "<space>", "<Return>"):
                t.bind(ev, lambda _, k=key: self.open_page(k))
            t.place(x=px(124) * i, y=0)
            self.tabs[key] = t
        self.body = tk.Frame(self.main, bg=CARD)
        self.body.place(x=0, y=px(396), width=px(964), height=px(314))
        self.open_page("gaze")

    def paint_tab(self, t, key, icon, text):
        on = key == self.page
        t.delete("all")
        if on:
            t.create_rectangle(0, 0, t.w, t.h, fill=CARD, outline="")
            t.create_rectangle(0, 0, t.w, px(3), fill=LAMP, outline="")
        ink = LAMP if on or t.hover else SOFT
        t.create_text(px(16), t.h / 2, anchor="w", text=icon, font=icon_font(16), fill=ink)
        t.create_text(px(40), t.h / 2, anchor="w", text=text, font=font(14, on), fill=INK if on else ink)
        if t.focused:
            t.create_rectangle(1, 1, t.w - 2, t.h - 2, outline=INK)

    def open_page(self, key):
        self.page = key
        for t in self.tabs.values():
            t.draw()
        self.root.focus_set()
        for w in self.body.winfo_children():
            w.destroy()
        self.y = px(10)
        scene, name = {"head": ("head", "head_on"), "fine": ("near", "deadzone")}.get(key, ("tour", None))
        self.show(scene, INFO[name][1] if name else "", "deadzone" if key == "fine" else "")
        getattr(self, "page_" + key)()

    def page_gaze(self):
        self.cards("mode", MODE_CARDS, self.pick_mode)
        self.row("gaze_gain", 0.2, 5, ("둔하게", "예민하게"), "{:.1f}배")
        self.row("smooth", 0, 1, ("빠르게", "부드럽게"), "{:.0%}")
        self.row("lock_vertical")

    def page_head(self):
        self.row("head_on")
        self.row("head_gain", 0.2, 5, ("둔하게", "예민하게"), "{:.1f}배")
        self.note("\ue946", "고개를 돌릴 때 화면에서 눈을 떼지 않아도 됩니다. 시선과 머리는 따로 계산하므로, 머리 추적을 끄면 "
                  "고개가 흔들려도 카메라는 움직이지 않습니다. '머리 위주' 방식에서는 항상 머리를 추적합니다.")

    def page_game(self):
        def auto(p):
            f = tk.Frame(p, bg=CARD)
            Button(f, "게임 추가", self.add_game, w=110, h=32, icon="\ue710", size=12).pack(side="left", padx=px(14))
            Toggle(f, self.s.auto_game, lambda v: self.change("auto_game", v)).pack(side="left")
            return f
        self.field("\ue7fc", "연동 방식", "게임이 지원하는 방식을 직접 고르세요. 바꾸기 전까지 모든 게임에 이 방식을 씁니다.",
                   lambda p: self.combo(p, "output", settings.OUTPUTS, after=lambda: self.open_page("game")), h=50)
        self.field("\ue945", "게임을 켜면 자동으로 시작", "게임을 끄면 추적도 멈춥니다. 목록에 없는 게임은 켜 둔 채 [게임 추가]를 누르세요.",
                   auto, h=50)
        out = self.s.output
        self.note("\ue7ba" if self.problem else "\ue946", self.problem or OUTPUT_HELP[out], 74)
        keys = {k: k for k in outputs.KEYS}
        if out == "trackir":
            self.field("\ue9d9", "연결 진단", "운전석까지 들어간 채 누르세요. 상태가 복사됩니다. 어디로도 보내지 않습니다.",
                       lambda p: Button(p, "진단 복사", self.copy_report, w=110, h=32, size=12), h=50)
        elif out == "mouse":
            self.field("\ue962", "함께 누를 단추", "시점이 돌아가 있는 동안 누르고 있습니다.",
                       lambda p: self.combo(p, "mouse_button", settings.BUTTONS), h=50)
            self.row("mouse_ratio", 0.5, 60, ("조금", "많이"), "{:.1f}", h=50,
                     info=("\ue962", "마우스 이동량", "카메라 1도마다 마우스를 움직이는 거리입니다. 덜 돌면 높이세요.", "corner", ""))
        elif out == "keys":
            self.field("\ue765", "왼쪽 보기 키", "게임에서 왼쪽을 보는 키입니다.", lambda p: self.combo(p, "key_left", keys))
            self.field("\ue765", "오른쪽 보기 키", "게임에서 오른쪽을 보는 키입니다.", lambda p: self.combo(p, "key_right", keys))
        elif out == "udp":
            self.field("\ue968", "주소", "받는 PC의 IP입니다. 같은 공유기 안만 됩니다.", lambda p: self.entry(p, "udp_host", str))
            self.field("\ue968", "포트", "받는 프로그램과 같은 숫자를 쓰세요.", lambda p: self.entry(p, "udp_port", int))

    def page_guide(self):
        """게임마다 권하는 연동 방식과 게임 안에서 할 일. 방식은 단추를 눌러야만 바뀐다."""
        exe = self.guide = self.guide or (self.game[1] if self.game and self.game[1] in games.GUIDE else next(iter(games.GUIDE)))
        out, steps, tip = games.GUIDE[exe]
        names = [games.KNOWN[g] for g in games.GUIDE]

        def pick(p):
            cb = ttk.Combobox(p, values=names, state="readonly", width=26, font=font(13))
            cb.set(games.KNOWN[exe])

            def picked(_):
                self.guide = list(games.GUIDE)[cb.current()]
                self.root.after_idle(lambda: self.open_page("guide"))
            cb.bind("<<ComboboxSelected>>", picked)
            cb.bind("<MouseWheel>", lambda _: "break")
            return cb

        def use(p):
            if self.s.output == out:
                return tk.Label(p, text="지금 쓰는 방식입니다", font=font(13, True), bg=CARD, fg=GREEN)
            return Button(p, "이 방식 쓰기", lambda: (self.change("output", out), self.open_page("guide")), w=130, h=32, primary=True, size=12)
        self.field("\ue7fc", "게임", "할 게임을 고르면 설정 방법이 나옵니다.", pick, h=50)
        self.field("\ue945", f"연동 방식: {settings.OUTPUTS[out]}", "이 게임에 권하는 방식입니다. 단추를 누르기 전에는 바뀌지 않습니다.", use, h=50)
        lines = ["GazeCam을 켜 둔 채 게임을 실행합니다.", *steps, f"운전 중 정면을 보며 {self.s.hotkey_center}을 눌러 가운데를 맞춥니다."]
        self.note("\ue946", "\n".join(f"{i}. {x}" for i, x in enumerate(lines, 1)) + (f"\n\n{tip}" if tip else ""), 176)

    def page_fine(self):
        self.row("deadzone", 0, 0.6, ("좁게", "넓게"), "{:.0%}")
        self.row("max_angle", 10, 180, ("조금", "많이"), "{:.0f}도")
        self.row("curve", 0.5, 4, ("고르게", "끝에서만"), "{:.1f}")
        if self.s.mode == "B":
            self.row("step_angle", 10, 120, ("조금", "많이"), "{:.0f}도")
        self.row("invert")

    def page_app(self):
        self.field("\ue722", "웹캠", "노트북 내장과 USB 웹캠을 모두 쓸 수 있습니다.", self.camera_combo, h=50)
        fkeys = {k: k for k in [f"Ctrl+F{i}" for i in range(1, 13)] + [f"F{i}" for i in range(1, 13)]}
        self.field("\ue765", "추적 켜기/끄기 단축키", "게임 중에도 쓸 수 있습니다. 게임이 쓰는 키와 겹치지 않게 고르세요.", lambda p: self.combo(p, "hotkey_toggle", fkeys),
                   h=50)
        self.field("\ue765", "정면 맞추기 단축키", "카메라가 치우칠 때 정면을 보며 누르세요.",
                   lambda p: self.combo(p, "hotkey_center", fkeys), h=50)
        self.field("\ue7e8", "Windows를 켤 때 함께 시작", "숨겨진 아이콘으로 조용히 켜집니다. 게임만 실행하면 되게 하려면 켜세요.",
                   lambda p: Toggle(p, autostart(), autostart), h=50)
        self.field("\ue895", "자동 업데이트", "GitHub에서 새 버전만 확인합니다. 끄면 인터넷에 연결하지 않습니다.",
                   lambda p: Toggle(p, self.s.auto_update, lambda v: self.change("auto_update", v)), h=50)
        f = tk.Frame(self.body, bg=CARD)
        f.place(x=px(20), y=self.y + px(6), width=px(924), height=px(40))
        self.foot = tk.Label(f, bg=CARD, fg=SOFT, font=font(12))
        self.foot.pack(side="left")
        Button(f, "처음 설정으로", self.reset, w=130, h=32, icon="\ue7a7", size=12).pack(side="right")
        Button(f, "라이선스", lambda: os.startfile(ASSETS.parent / "licenses"), w=100, h=32, size=12).pack(side="right", padx=px(8))

    # ---- 화면 부품 ----
    def field(self, icon, title, text, make, enter=None, h=56):
        """왼쪽에 아이콘·제목·설명, 오른쪽에 조절 부품."""
        f = tk.Frame(self.body, bg=CARD)
        f.place(x=px(20), y=self.y, width=px(924), height=px(h))
        self.y += px(h)
        tk.Label(f, text=icon, font=icon_font(20), bg=CARD, fg=LAMP).place(x=0, y=px(h / 2), anchor="w")
        tk.Label(f, text=title, font=font(14, True), bg=CARD, fg=INK).place(x=px(36), y=px(h / 2 - 11), anchor="w")
        tk.Label(f, text=text, font=font(12), bg=CARD, fg=SOFT).place(x=px(36), y=px(h / 2 + 11), anchor="w")
        w = make(f)
        w.place(x=px(924), y=px(h / 2), anchor="e")
        if enter:
            f.bind("<Enter>", lambda _: enter())
            w.bind("<FocusIn>", lambda _: enter(), add="+")

    def row(self, name, lo=None, hi=None, ends=None, fmt="", info=None, h=56):
        icon, title, text, scene, zone = info or INFO[name]
        cur, enter = getattr(self.s, name), lambda: self.show(scene, title, zone)

        def put(v):
            self.change(name, v)
            enter()
        if lo is None:
            self.field(icon, title, text, lambda p: Toggle(p, cur, put), enter, h)
        else:
            default = getattr(settings.Settings(), name)
            self.field(icon, title, text, lambda p: Slider(p, cur, lo, hi, default, ends, fmt, put), enter, h)

    def cards(self, name, options, command):
        c = Cards(self.body, options, getattr(self.s, name), command, lambda k: None, w=301)
        c.place(x=px(20), y=self.y + px(6))
        self.y += px(92)

    def note(self, icon, text, h=66):
        f = tk.Frame(self.body, bg=RAISED)
        f.place(x=px(20), y=self.y + px(4), width=px(924), height=px(h))
        tk.Label(f, text=icon, font=icon_font(18), bg=RAISED, fg=LAMP).place(x=px(14), y=px(14))
        tk.Label(f, text=text, font=font(13), bg=RAISED, fg=INK, justify="left", wraplength=px(860)).place(
            x=px(44), y=px(h / 2), anchor="w")
        self.y += px(h + 10)

    def combo(self, parent, name, options, after=None):
        names, values = list(options.values()), list(options)
        cb = ttk.Combobox(parent, values=names, state="readonly", width=26, font=font(13))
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
        cb = ttk.Combobox(parent, state="readonly", width=26, font=font(13),
                          postcommand=lambda: cb.config(values=[first, *cameras.names()]))
        cb.set(self.s.camera or first)
        cb.bind("<<ComboboxSelected>>", lambda _: (self.change("camera", "" if cb.current() == 0 else cb.get()),
                                                   cb.selection_clear()))
        cb.bind("<MouseWheel>", lambda _: "break")
        return cb

    def entry(self, parent, name, kind):
        e = ttk.Entry(parent, width=28, font=font(13))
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

    # ---- 예시 화면 ----
    def show(self, scene, title="", zone=""):
        self.demo.play(scene)
        self.demo_zone = zone
        self.view.itemconfig(self.view_title, text=f"{title} 예시" if title else "이렇게 움직입니다")

    def toggle_live(self):
        d = self.demo
        d.live = not d.live
        d.scene, scene = "", d.scene
        d.play(scene)
        self.live_btn.set("예시로 돌아가기" if d.live else "내 시선으로 시험")
        if d.live and not self.playing:
            self.toggle_play()

    def toggle_play(self):
        self.playing = not self.playing
        self.play_btn.set("멈춤" if self.playing else "재생", "\ue769" if self.playing else "\ue768")

    def pick_mode(self, key):
        self.change("mode", key)
        self.show(MODE_TEXT[key], MODE_CARDS[key][1], "edge" if key == "B" else "")

    def draw_demo(self):
        now = time.perf_counter()
        dt, self.demo_at = min(now - self.demo_at, 0.1), now
        if not self.playing and self.view.itemcget(self.view_img, "image"):
            return
        d = self.demo
        text = d.step(dt, self.s, self.engine.sample)
        img = d.render(self.s, self.demo_zone)
        if (self.dw, self.dh) != (DW, DH):
            img = cv2.resize(img, (self.dw, self.dh), interpolation=cv2.INTER_LINEAR)
        self.view_photo = ui.photo(img)
        self.view.itemconfig(self.view_img, image=self.view_photo)
        self.view.itemconfig(self.view_text, text=text)
        self.view.itemconfig(self.view_angle, text=f"카메라 {d.cam[0]:+.0f}도")

    # ---- 동작 ----
    def change(self, name, value):
        setattr(self.s, name, value)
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
            self.demo.live, self.demo.scene = False, ""
            self.build()
            self.bind_hotkeys()

    def bind_hotkeys(self):
        if self.hotkeys:
            self.hotkeys.close()
        self.hotkeys = Hotkeys((self.s.hotkey_toggle, self.s.hotkey_center), self.events.append)
        if self.hotkeys.failed:
            self.engine.output_error = f"단축키 {', '.join(self.hotkeys.failed)} 를 다른 프로그램이 쓰고 있습니다. '프로그램' 탭에서 바꿔 주세요."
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
            f"\n이 게임에는 '{settings.OUTPUTS[best]}'을 권합니다. '게임별 안내' 탭을 보세요." if best != now else "")

    def copy_report(self):
        text = f"GazeCam {__version__}\n" + games.report(self.game, self.engine, ASSETS / "trackir")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        messagebox.showinfo("GazeCam 진단 (복사됨)", text)

    def check_game(self):
        old, self.problem = self.problem, games.problem(self.game[1], self.game[0], self.s.output) if self.game else ""
        if self.problem != old and self.page == "game":
            self.root.after_idle(lambda: self.page == "game" and self.open_page("game"))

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
            self.draw_demo()
            self.draw_avatar()
            if busy or self.tick % 4 == 0:
                self.draw()

    def write_state(self, state):
        if state != self.saved:
            self.saved = state
            try:
                STATE.write_text(json.dumps(state), "utf-8")
            except OSError:
                pass

    def draw_avatar(self):
        now = time.perf_counter()
        dt, self.avatar_at = min(now - self.avatar_at, 0.2), now
        m, face = self.engine.map, self.engine.face
        self.avatar.step(face, dt, m and m.yaw0, m and m.pitch0)
        self.avatar_photo = ui.photo(self.avatar.render(self.ph, face is not None))
        self.avatar_view.config(image=self.avatar_photo)

    def draw(self):
        e, frame, face, on = self.engine, self.engine.frame, self.engine.face, self.engine.tracking
        self.preview.itemconfig(self.preview_text, text="" if frame is not None and not e.error else e.error)
        if frame is None:
            self.preview.itemconfig(self.preview_img, image="")
        else:  # 미리보기 칸에 맞춰 얼굴을 가운데로 좌우를 자른다
            k = self.ph / frame.shape[0]
            img = cv2.resize(frame, (int(frame.shape[1] * k), self.ph), interpolation=cv2.INTER_AREA)
            left = max((img.shape[1] - self.pw) // 2, 0)
            if face is not None:
                left = int(min(max(face.points[168, 0] * k - self.pw / 2, 0), max(img.shape[1] - self.pw, 0)))
                for i in (33, 133, 362, 263, 159, 145, 386, 374, 468, 473):
                    q = face.points[i] * k
                    color, r = ((96, 92, 255), 3) if i >= 468 else ((235, 235, 235), 2)
                    cv2.circle(img, (int(q[0]), int(q[1])), px(r), color, -1, cv2.LINE_AA)
            self.image = ui.photo(np.ascontiguousarray(img[:, left:left + self.pw][:, ::-1]))
            self.preview.itemconfig(self.preview_img, image=self.image)
        self.toggle_btn.set(f"{'추적 중지' if on else '추적 시작'}  {self.s.hotkey_toggle}", "\ue71a" if on else "\ue768", not on)
        if e.error:
            state, color, text = "웹캠 확인 필요", RED, "" if frame is None else "카메라가 얼굴을 볼 수 있어야 합니다."
        elif e.map is None:
            state, color, text = "시선 보정이 필요합니다", AMBER, "[시선 보정]을 누르고 화면의 점을 따라 보세요. 약 30초 걸립니다."
        elif on:
            state, color, text = "추적 중", AMBER if self.problem else GREEN, (
                "이 연동 방식은 지금 게임에 듣지 않습니다. '게임 연동' 탭을 보세요." if self.problem else e.output.status if e.output else "")
        else:
            state, color, text = "준비됨", LAMP, f"초당 {e.fps:.0f}장으로 눈을 보고 있습니다."
        self.state.config(text=state)
        self.state_dot.config(fg=color)
        bad = e.output_error and not on
        if self.update_info and not on and not bad and not e.error:
            text = f"새 버전 {self.update_info.version}이 준비됐습니다. '프로그램' 탭에서 설치하세요."
        self.detail.config(text=e.output_error if bad else text, fg=RED if bad else SOFT)
        if self.page == "app":
            self.foot.config(text=f"GazeCam {__version__}   {self.update_text}")
            if self.update_info and not getattr(self.foot, "button", None):
                self.foot.button = Button(self.foot.master, f"새 버전 {self.update_info.version} 설치", self.install_update,
                                          w=170, h=32, icon="\ue896", primary=True, size=12)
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
