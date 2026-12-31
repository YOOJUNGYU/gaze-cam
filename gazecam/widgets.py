"""화면 부품: 색, 글꼴, 단추, 확인란, 슬라이더, 추천 설정 단추."""
import tkinter as tk

import cv2
import numpy as np

# 밤의 고속도로: 아스팔트 회색 바탕에 표지판. 표지판 색은 상태를, 밝은 초록은 켜진 것과 값을 나타낸다
DEEP, PAPER, PANEL, RAISED, HOVER, EDGE = "#121615", "#1c2120", "#272d2b", "#363e3b", "#46504c", "#59645f"  # 바탕에서 앞쪽 순서
INK, SOFT = "#eef2f0", "#a7b2ad"
SIGN, AMBER, RED, ON_SIGN = "#006b4f", "#80560a", "#98281f", "#ffffff"
LIT = "#45b98f"

scale = 1.0


def px(n):
    return int(round(n * scale))


def font(size, bold=False):
    return ("맑은 고딕", -px(size), "bold" if bold else "normal")


def digits(size):
    """값에 쓰는 글꼴. 도로 표지판에 쓰는 DIN 계열이고 Windows 10부터 들어 있다."""
    return ("Bahnschrift", -px(size))


def photo(img):
    return tk.PhotoImage(data=cv2.imencode(".ppm", img)[1].tobytes())


def plate(w, h, r, fill, bg, line=None):
    """모서리가 둥근 판. line을 주면 표지판처럼 안쪽에 테두리를 두른다."""
    k, bgr = 4, lambda c: tuple(int(c[i:i + 2], 16) for i in (5, 3, 1))
    img = np.full((h * k, w * k, 3), bgr(bg), np.uint8)

    def draw(inset, color):
        a, q = inset * k, max(r - inset, 1) * k
        x, y = w * k - 1 - a, h * k - 1 - a
        cv2.rectangle(img, (a + q, a), (x - q, y), bgr(color), -1)
        cv2.rectangle(img, (a, a + q), (x, y - q), bgr(color), -1)
        for cx in (a + q, x - q):
            for cy in (a + q, y - q):
                cv2.circle(img, (cx, cy), q, bgr(color), -1)
    draw(0, fill)
    if line:
        draw(px(4), line)
        draw(px(4) + max(px(2), 1), fill)
    return photo(cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA))


class Base(tk.Canvas):
    """키보드로도 쓸 수 있는 그리기 부품."""

    def __init__(self, parent, w, h):
        super().__init__(parent, width=w, height=h, bg=parent["bg"], highlightthickness=0, takefocus=1, cursor="hand2")
        self.w, self.h, self.hover, self.focused = w, h, False, False
        for ev, attr, val in (("<Enter>", "hover", True), ("<Leave>", "hover", False),
                              ("<FocusIn>", "focused", True), ("<FocusOut>", "focused", False)):
            self.bind(ev, lambda _e, a=attr, v=val: (setattr(self, a, v), self.draw()), add="+")

    def draw(self):
        raise NotImplementedError

    def box(self, fill, line, ink):
        self.delete("all")
        self.create_rectangle(0, 0, self.w - 1, self.h - 1, fill=fill, outline=line)
        if self.focused:
            self.create_rectangle(px(3), px(3), self.w - 1 - px(3), self.h - 1 - px(3), outline=ink)


class Button(Base):
    """look: key 보통, main 가장 중요한 것, sign 표지판 위, lit 표지판 위에서 가장 중요한 것."""

    def __init__(self, parent, text, command, w=120, h=34, look="key", size=13):
        super().__init__(parent, px(w), px(h))
        self.text, self.command, self.look, self.size = text, command, look, size
        self.bind("<ButtonRelease-1>", lambda e: 0 <= e.x <= self.w and 0 <= e.y <= self.h and self.command())
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda _: self.command())
        self.draw()

    def set(self, text):
        if text != self.text:
            self.text = text
            self.draw()

    def draw(self):
        bg = self["bg"]
        fill, line, ink = {
            "key": (HOVER if self.hover else RAISED, HOVER, INK),
            "main": (SIGN, INK if self.hover else SIGN, ON_SIGN),
            "sign": (ON_SIGN if self.hover else bg, ON_SIGN, bg if self.hover else ON_SIGN),
            "lit": (bg if self.hover else ON_SIGN, ON_SIGN, ON_SIGN if self.hover else bg),
        }[self.look]
        self.box(fill, line, ink)
        self.create_text(self.w / 2, self.h / 2, text=self.text, font=font(self.size, self.look in ("main", "lit")), fill=ink)


class Check(Base):
    """확인란."""

    def __init__(self, parent, value, command):
        super().__init__(parent, px(24), px(22))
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
        a, b = 0, px(20)
        self.create_rectangle(a, a, b, b, fill=LIT if self.value else HOVER if self.hover else RAISED,
                              outline=LIT if self.value else EDGE)
        if self.value:
            u = b / 20
            self.create_line(5 * u, 10 * u, 8.5 * u, 14 * u, 15 * u, 6 * u, fill=DEEP, width=px(2))
        if self.focused:
            self.create_rectangle(1, 1, b, b, outline=INK, width=px(2))


class Slider(Base):
    """작은 눈금이 처음 값이고 두 번 누르면 돌아간다."""

    def __init__(self, parent, value, lo, hi, default, fmt, command, w=292):
        super().__init__(parent, px(w), px(28))
        self.value, self.lo, self.hi, self.default = value, lo, hi, default
        self.fmt, self.command = fmt, command
        self.x0, self.x1, self.y = px(5), self.w - px(58), self.h // 2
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
        x, y, t = self.at(self.value), self.y, max(px(1), 1)
        self.create_rectangle(self.x0, y - t, self.x1, y + t, fill=EDGE, outline="")
        self.create_rectangle(self.x0, y - t, x, y + t, fill=LIT, outline="")
        d = self.at(self.default)
        self.create_line(d, y + px(6), d, y + px(11), fill=SOFT)
        self.create_rectangle(x - px(4), y - px(9), x + px(4), y + px(9), fill=ON_SIGN if self.hover or self.focused else INK,
                              outline=LIT if self.focused else self["bg"], width=px(2) if self.focused else 1)
        self.create_text(self.w, y, anchor="e", text=self.fmt.format(self.value), font=digits(15), fill=INK)


class Presets(tk.Frame):
    """카오디오의 채널 단추처럼 한 줄로 붙은 단추. 느린 쪽부터 빠른 쪽 순서이고, 막대 수가 빠르기다."""

    def __init__(self, parent, names, command, hover, width, h=54):
        super().__init__(parent, bg=PAPER, width=width, height=px(h))
        self.value, self.command, self.items = None, command, {}
        gap = px(2)
        edges = [round(i * (width + gap) / len(names)) for i in range(len(names) + 1)]
        for i, (name, a, b) in enumerate(zip(names, edges, edges[1:])):
            c = self.items[name] = Base(self, b - a - gap, px(h))
            c.draw = lambda c=c, n=name, i=i: self.paint(c, n, i + 1)
            for ev in ("<Button-1>", "<space>", "<Return>"):
                c.bind(ev, lambda _, n=name: self.pick(n))
            for ev in ("<Enter>", "<FocusIn>"):
                c.bind(ev, lambda _, n=name: hover(n), add="+")
            c.place(x=a, y=0)
            c.draw()

    def paint(self, c, name, level):
        on = name == self.value
        fill, ink = (INK, DEEP) if on else (HOVER if c.hover else RAISED, INK)
        c.box(fill, fill, ink)
        c.create_text(px(16), c.h / 2, anchor="w", text=name, font=font(14, on), fill=ink)
        for k in range(5):
            x, top = c.w - px(16) - px(7) * (5 - k), c.h / 2 + px(10) - px(4) * (k + 1)
            c.create_rectangle(x, top, x + px(4), c.h / 2 + px(10), outline="",
                               fill=(SIGN if on else LIT) if k < level else (SOFT if on else EDGE))

    def mark(self, name):
        if name != self.value:
            self.value = name
            for c in self.items.values():
                c.draw()

    def pick(self, name):
        self.mark(name)
        self.command(name)
