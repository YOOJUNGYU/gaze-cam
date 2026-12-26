"""화면 부품: 색, 글꼴, 단추, 스위치, 슬라이더. 둥근 모양은 OpenCV로 매끄럽게 그린다."""
import tkinter as tk
from functools import lru_cache
from tkinter import font as tkfont

import cv2
import numpy as np

# 해 질 녘 드라이브: 남색 어둠, 가로등 호박색, 노을
DEEP, PAPER, CARD, RAISED, EDGE = "#12162a", "#1a1f38", "#232a49", "#303960", "#4d5887"  # 바탕에서 앞쪽 순서
INK, SOFT = "#f3f1ee", "#a9b1d0"
LAMP, LAMP_LIGHT, ON_LAMP = "#f5b265", "#ffc988", "#2a1a0c"
RED, GREEN, AMBER = "#ff7d72", "#7fd6ae", "#f5b265"

scale = 1.0


def px(n):
    return int(round(n * scale))


def font(size, bold=False):
    return ("맑은 고딕", -px(size), "bold" if bold else "normal")


@lru_cache
def _icon_family():
    return "Segoe Fluent Icons" if "Segoe Fluent Icons" in tkfont.families() else "Segoe MDL2 Assets"


def icon_font(size):
    return (_icon_family(), -px(size))


def _bgr(color):
    return tuple(int(color[i:i + 2], 16) for i in (5, 3, 1))


def photo(img):
    return tk.PhotoImage(data=cv2.imencode(".ppm", img)[1].tobytes())


@lru_cache(256)
def pill(w, h, r, fill, bg, border=None):
    """모서리가 둥근 사각형 그림."""
    k = 4
    img = np.full((h * k, w * k, 3), _bgr(bg), np.uint8)

    def draw(inset, color):
        a, b, c, d = inset, inset, w * k - 1 - inset, h * k - 1 - inset
        q = max(min(r * k, (d - b) // 2) - inset, 1)
        cv2.rectangle(img, (a + q, b), (c - q, d), color, -1)
        cv2.rectangle(img, (a, b + q), (c, d - q), color, -1)
        for x in (a + q, c - q):
            for y in (b + q, d - q):
                cv2.circle(img, (x, y), q, color, -1)
    draw(0, _bgr(border or fill))
    if border:
        draw(max(int(1.3 * k * scale), k), _bgr(fill))
    return photo(cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA))


class Base(tk.Canvas):
    """키보드로도 쓸 수 있는 그리기 부품."""

    def __init__(self, parent, w, h, bg):
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0, takefocus=1, cursor="hand2")
        self.w, self.h, self.bg, self.hover, self.focused = w, h, bg, False, False
        for ev, attr, val in (("<Enter>", "hover", True), ("<Leave>", "hover", False),
                              ("<FocusIn>", "focused", True), ("<FocusOut>", "focused", False)):
            self.bind(ev, lambda _e, a=attr, v=val: (setattr(self, a, v), self.draw()), add="+")

    def draw(self):
        raise NotImplementedError


class Button(Base):
    def __init__(self, parent, text, command, w=120, h=34, icon="", primary=False, bg=CARD, size=13):
        super().__init__(parent, px(w), px(h), bg)
        self.text, self.icon, self.command, self.primary, self.size = text, icon, command, primary, size
        self.bind("<ButtonRelease-1>", lambda e: 0 <= e.x <= self.w and 0 <= e.y <= self.h and self.command())
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda _: self.command())
        self.draw()

    def set(self, text, icon=None, primary=None):
        new = (text, self.icon if icon is None else icon, self.primary if primary is None else primary)
        if new != (self.text, self.icon, self.primary):
            self.text, self.icon, self.primary = new
            self.draw()

    def draw(self):
        self.delete("all")
        if self.primary:
            fill, ink, edge = LAMP_LIGHT if self.hover else LAMP, ON_LAMP, INK if self.focused else None
        else:
            fill, ink, edge = EDGE if self.hover else RAISED, INK, LAMP if self.focused else None
        self.create_image(0, 0, anchor="nw", image=pill(self.w, self.h, px(7), fill, self.bg, edge))
        f = tkfont.Font(font=font(self.size, True))
        gap = px(self.size + 8) if self.icon else 0
        x = (self.w - f.measure(self.text) - gap) / 2
        if self.icon:
            self.create_text(x, self.h / 2, text=self.icon, anchor="w", font=icon_font(self.size + 2), fill=ink)
        self.create_text(x + gap, self.h / 2, text=self.text, anchor="w", font=font(self.size, True), fill=ink)


class Toggle(Base):
    def __init__(self, parent, value, command, bg=CARD):
        super().__init__(parent, px(76), px(26), bg)
        self.value, self.command = value, command
        for ev in ("<Button-1>", "<space>", "<Return>"):
            self.bind(ev, lambda _: self.flip())
        self.draw()

    def flip(self):
        self.value = not self.value
        self.draw()
        self.command(self.value)

    def draw(self):
        self.delete("all")
        tw, x0 = px(44), px(32)
        fill = LAMP if self.value else EDGE
        self.create_text(0, self.h / 2, anchor="w", text="켬" if self.value else "끔", font=font(13, True),
                         fill=LAMP if self.value else SOFT)
        self.create_image(x0, 0, anchor="nw", image=pill(tw, self.h, self.h // 2, fill, self.bg,
                                                        INK if self.focused else None))
        d = self.h - px(8)
        x = x0 + (tw - d - px(4) if self.value else px(4))
        self.create_image(x, px(4), anchor="nw", image=pill(d, d, d // 2, ON_LAMP if self.value else INK, fill))


class Slider(Base):
    """양 끝의 뜻을 글로 보여주는 슬라이더. 작은 눈금이 처음 값이고 두 번 누르면 돌아간다."""

    def __init__(self, parent, value, lo, hi, default, ends, fmt, command, bg=CARD, w=330):
        super().__init__(parent, px(w), px(46), bg)
        self.value, self.lo, self.hi, self.default = value, lo, hi, default
        self.ends, self.fmt, self.command = ends, fmt, command
        self.x0, self.x1, self.y = px(10), self.w - px(66), px(15)
        self.bind("<Button-1>", lambda e: (self.focus_set(), self.drag(e)))
        self.bind("<B1-Motion>", self.drag)
        self.bind("<Double-Button-1>", lambda _: self.put(default))
        step = (hi - lo) / 40
        for key, d in (("<Left>", -step), ("<Down>", -step), ("<Right>", step), ("<Up>", step)):
            self.bind(key, lambda _, d=d: self.put(self.value + d))
        self.draw()

    def drag(self, e):
        self.put(self.lo + (e.x - self.x0) / (self.x1 - self.x0) * (self.hi - self.lo))

    def put(self, v):
        self.value = round(min(max(v, self.lo), self.hi), 3)
        self.draw()
        self.command(self.value)

    def at(self, v):
        return self.x0 + (v - self.lo) / (self.hi - self.lo) * (self.x1 - self.x0)

    def draw(self):
        self.delete("all")
        x, y, t = self.at(self.value), self.y, px(5)
        self.create_image(self.x0, y - t // 2, anchor="nw", image=pill(self.x1 - self.x0, t, t // 2, EDGE, self.bg))
        if x - self.x0 > t:
            self.create_image(self.x0, y - t // 2, anchor="nw", image=pill(int(x - self.x0), t, t // 2, LAMP, self.bg))
        d = self.at(self.default)
        self.create_line(d, y + px(6), d, y + px(11), fill=SOFT, width=px(2))
        r = px(18)
        self.create_image(x, y, image=pill(r, r, r // 2, LAMP_LIGHT if self.hover else LAMP, self.bg,
                                           INK if self.focused else None))
        self.create_text(self.w, y, anchor="e", text=self.fmt.format(self.value), font=font(14, True), fill=INK)
        self.create_text(self.x0, self.h, anchor="sw", text=self.ends[0], font=font(11), fill=SOFT)
        self.create_text(self.x1, self.h, anchor="se", text=self.ends[1], font=font(11), fill=SOFT)


class Cards(tk.Frame):
    """설명이 붙은 선택지 묶음."""

    def __init__(self, parent, options, value, command, hover, bg=CARD, w=286, h=74):
        super().__init__(parent, bg=bg)
        self.value, self.command, self.items = value, command, {}
        for i, (key, (icon, title, text)) in enumerate(options.items()):
            c = Base(self, px(w), px(h), bg)
            c.draw = lambda c=c, a=(key, icon, title, text): self.paint(c, *a)
            for ev in ("<Button-1>", "<space>", "<Return>"):
                c.bind(ev, lambda _, k=key: self.pick(k))
            c.bind("<Enter>", lambda _, k=key: hover(k), add="+")
            c.grid(row=0, column=i, padx=(0 if i == 0 else px(10), 0))
            self.items[key] = c
            c.draw()

    def pick(self, key):
        self.value = key
        for c in self.items.values():
            c.draw()
        self.command(key)

    def paint(self, c, key, icon, title, text):
        on = key == self.value
        fill = RAISED if on or c.hover else CARD
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=pill(c.w, c.h, px(8), fill, c.bg,
                                                    INK if c.focused else LAMP if on else EDGE))
        c.create_text(px(14), px(20), anchor="w", text=icon, font=icon_font(18), fill=LAMP if on else SOFT)
        c.create_text(px(42), px(20), anchor="w", text=title, font=font(14, True), fill=INK)
        if on:
            c.create_text(c.w - px(14), px(20), anchor="e", text="\ue73e", font=icon_font(14), fill=LAMP)
        c.create_text(px(14), px(36), anchor="nw", text=text, font=font(12), fill=SOFT, width=c.w - px(24))
