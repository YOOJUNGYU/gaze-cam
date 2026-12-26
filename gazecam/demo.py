"""설정이 게임 화면에 주는 영향을 보여주는 운전석 예시.

실제와 같은 Controller에 '눈이 바깥 풍경을 따라가는 사람'을 연결해 움직인다.
"""
import math

import cv2
import numpy as np

from .control import EDGE, Controller, Sample
from .marker import orb, paste

W, H, DEG = 640, 280, 640 / 90  # 화면 너비가 시야 90도
YAW, PITCH = 135, 50  # 풍경이 그려진 범위(도)
MIRROR = 58
ORB = orb(62)
TAIL = [orb(20 + 5 * i, 0.12 + 0.07 * i) for i in range(6)]

# (초, 보는 곳 가로, 세로, 머리 각도, 설명)
FRONT = (1.8, 0, 0, 0, "정면을 봅니다. 카메라는 가만히 있습니다.")
SCENES = {
    "tour": [FRONT, (3.2, 36, 0, 0, "코너 안쪽을 보면 카메라가 코너 쪽으로 돕니다."), FRONT,
             (3.2, MIRROR, -6, 0, "화면 끝을 보면 가려져 있던 오른쪽 미러가 나타납니다."), FRONT,
             (3.2, -MIRROR, -6, 0, "왼쪽도 똑같이 움직입니다.")],
    "corner": [(1.4, 0, 0, 0, "정면"), (3, 36, 0, 0, "코너 안쪽을 봅니다"), (1.4, 0, 0, 0, "정면"),
               (3, MIRROR, -6, 0, "오른쪽 미러를 봅니다")],
    "quick": [(1.1, 0, 0, 0, "시선을 빠르게 옮깁니다"), (1.1, 34, 0, 0, "시선을 빠르게 옮깁니다"),
              (1.1, -34, 0, 0, "시선을 빠르게 옮깁니다")],
    "near": [(1.0, 0, 0, 0, "정면 근처를 살짝 둘러봅니다"), (1.4, 5, 0, 0, "정면 근처를 살짝 둘러봅니다"),
             (1.4, -5, 0, 0, "정면 근처를 살짝 둘러봅니다"), (2.4, 30, 0, 0, "띠 밖을 봅니다")],
    "vertical": [(1.2, 0, 0, 0, "정면"), (2.6, 0, 27, 0, "위쪽 신호등을 봅니다"), (1.2, 0, 0, 0, "정면"),
                 (2.6, 0, -24, 0, "아래쪽 계기판을 봅니다")],
    "head": [(1.4, None, 0, 0, "눈은 화면 가운데, 고개는 정면"), (2.6, None, 0, 14, "눈은 그대로 두고 고개만 오른쪽으로"),
             (1.4, None, 0, 0, "고개를 다시 정면으로"), (2.6, None, 0, -14, "고개만 왼쪽으로")],
}


def _panorama():
    k = 2
    w, h = int(YAW * 2 * DEG) * k, int(H + PITCH * 2 * DEG) * k
    img = np.zeros((h, w, 3), np.uint8)
    X = lambda a: int((a + YAW) * DEG * k)
    Y = lambda a: int(h / 2 - a * DEG * k)
    P = lambda pts: np.array([[X(a), Y(b)] for a, b in pts], np.int32)
    poly = lambda pts, c: cv2.fillPoly(img, [P(pts)], c, cv2.LINE_AA)

    def box(a0, b0, a1, b1, r, c):  # 둥근 사각형
        r = int(r * DEG * k)
        x0, y0, x1, y1 = X(a0), Y(b1), X(a1), Y(b0)
        cv2.rectangle(img, (x0 + r, y0), (x1 - r, y1), c, -1)
        cv2.rectangle(img, (x0, y0 + r), (x1, y1 - r), c, -1)
        for x in (x0 + r, x1 - r):
            for y in (y0 + r, y1 - r):
                cv2.circle(img, (x, y), r, c, -1, cv2.LINE_AA)

    # 하늘, 산, 들
    t = np.clip(np.arange(h) / Y(0), 0, 1)
    stops = np.array([[92, 50, 42], [128, 72, 74], [140, 104, 176], [122, 148, 238], [130, 196, 252]], float)
    sky = np.stack([np.interp(t, (0, 0.45, 0.72, 0.9, 1), stops[:, i]) for i in range(3)], 1)
    img[:] = sky[:, None].astype(np.uint8)
    cv2.circle(img, (X(20), Y(6)), int(3.4 * DEG * k), (176, 226, 255), -1, cv2.LINE_AA)
    a = np.linspace(-YAW, YAW, 500)
    for base, amp, c in ((6, 3, (134, 92, 112)), (3, 2, (104, 66, 72))):
        poly([(-YAW, -5), *((x, base + amp * math.sin(x / 9 + base) * math.cos(x / 23)) for x in a), (YAW, -5)], c)
    poly([(-YAW, 0), (YAW, 0), (YAW, -60), (-YAW, -60)], (82, 58, 52))
    # 오른쪽으로 굽은 도로. t=0 발밑, t=1 먼 곳
    ts = np.linspace(0, 1, 90)
    mid = lambda t: 62 * t ** 3.2
    dep = lambda t: -34 * (1 - t) ** 1.7 - 0.6
    half = lambda t: 36 * (1 - t) ** 1.7 + 1.2
    edge = lambda s, o=0.0: [(mid(t) + s * half(t) * (1 + o), dep(t)) for t in ts]
    poly(edge(-1) + edge(1)[::-1], (72, 48, 44))
    for s in (-1, 1):  # 빨강·흰색 연석
        a, b = edge(s), edge(s, 0.09)
        for i in range(len(ts) - 1):
            poly([a[i], a[i + 1], b[i + 1], b[i]], (88, 90, 232) if i // 4 % 2 else (222, 214, 220))
    c0, c1 = edge(-0.012 / 1), edge(0.012 / 1)
    for i in range(0, len(ts) - 3, 6):
        poly([c0[i], c0[i + 3], c1[i + 3], c1[i]], (150, 190, 236))
    # 신호등과 나무
    box(-1.6, 21, 1.6, 31, 1.2, (52, 44, 38))
    for b, c in ((29, (60, 60, 214)), (26, (60, 176, 226)), (23, (110, 190, 80))):
        cv2.circle(img, (X(0), Y(b)), int(1.0 * DEG * k), c, -1, cv2.LINE_AA)
    cv2.line(img, (X(1.6), Y(28)), (X(80), Y(28)), (72, 62, 54), 6 * k // 2, cv2.LINE_AA)
    for x, s in ((-74, 5), (-52, 4), (-33, 3), (78, 5), (92, 6), (-96, 6)):
        cv2.line(img, (X(x), Y(-2)), (X(x), Y(s)), (56, 38, 40), 3 * k, cv2.LINE_AA)
        cv2.circle(img, (X(x), Y(s + 1)), int(s * 0.8 * DEG * k), (92, 60, 58), -1, cv2.LINE_AA)
    # 차 안: 기둥, 계기판, 운전대
    dark, trim = (40, 24, 20), (92, 60, 50)
    for s in (-1, 1):
        poly([(s * 50, -20), (s * 38, 60), (s * 44, 60), (s * 57, -20)], dark)
        poly([(s * 76, -20), (s * 120, -20), (s * 120, 60), (s * 96, 60)], dark)
        poly([(s * 48, -60), (s * YAW, -60), (s * YAW, -17), (s * 48, -17)], dark)
    dash = [(x, -15.5 - 3 * (x / 60) ** 2) for x in np.linspace(-60, 60, 80)]
    poly(dash + [(60, -70), (-60, -70)], dark)
    poly(dash + [(x, y - 0.8) for x, y in dash[::-1]], trim)
    box(-10, -31, 10, -19, 2, (30, 25, 21))
    for x in (-5, 5):
        cv2.circle(img, (X(x), Y(-25)), int(3.6 * DEG * k), (214, 214, 214), k, cv2.LINE_AA)
        cv2.line(img, (X(x), Y(-25)), (X(x + 2), Y(-22.6)), (52, 54, 206), k * 2, cv2.LINE_AA)
    cv2.ellipse(img, (X(0), Y(-41)), (int(20 * DEG * k), int(19 * DEG * k)), 0, 0, 360, (26, 21, 18), 13 * k, cv2.LINE_AA)
    # 사이드미러: 뒤따라오는 차가 비친다
    for s in (-1, 1):
        a, b = sorted((s * (MIRROR - 9), s * (MIRROR + 9)))
        box(a, -14, b, 3, 2.2, (32, 26, 22))
        box(a + 1.2, -12.8, b - 1.2, 1.8, 1.6, (150, 160, 236))
        poly([(a + 1.2, -6), (b - 1.2, -6), (b - 1.2, -11.6), (a + 1.2, -11.6)], (82, 58, 56))
        m = s * MIRROR
        body = (52, 54, 206) if s > 0 else (176, 120, 48)
        box(m - 4, -10.4, m + 4, -6.4, 1, body)
        box(m - 2.8, -7.4, m + 2.8, -4, 1, body)
        box(m - 2.2, -6.8, m + 2.2, -4.7, 0.6, (90, 76, 64))
        for x in (-3, 3):
            cv2.circle(img, (X(m + x), Y(-8)), int(0.7 * DEG * k), (190, 246, 255), -1, cv2.LINE_AA)
    return cv2.resize(img, (w // k, h // k), interpolation=cv2.INTER_AREA)


class Demo:
    def __init__(self):
        self.world = _panorama()
        self.c = Controller()
        self.scene = ""
        self.live = False
        self.play("tour")

    def play(self, scene):
        if scene != self.scene:
            self.scene, self.i, self.t = scene, 0, 0.0
            self.c.reset()
            self.eye = [0.0, 0.0]  # 화면 위 시선
            self.head = 0.0
            self.trail = []
            self.cam = (0.0, 0.0)

    def step(self, dt, s, sample=None):
        """한 장면을 진행하고 설명 글을 돌려준다. live면 sample(내 시선)을 쓴다."""
        if self.live:
            self.cam = self.c.step(dt, sample, s)
            if sample is None:
                return "얼굴을 비추고 시선 보정을 마치면 여기서 내 시선으로 시험할 수 있습니다."
            self.eye, self.head = [sample.u, sample.v], sample.yaw
            return "내 시선으로 움직이는 중입니다. 빛이 지금 보는 곳입니다."
        steps = SCENES[self.scene]
        self.t += dt
        if self.t > steps[self.i][0]:
            self.i, self.t = (self.i + 1) % len(steps), 0.0
        _, yaw, pitch, head, text = steps[self.i]
        k = 1 - math.exp(-dt / 0.06)  # 눈이 옮겨 가는 속도
        h = 1 - math.exp(-dt / 0.25)
        goal = (0.0, 0.0) if yaw is None else ((yaw - self.cam[0]) / 45, (pitch - self.cam[1]) / (H / DEG / 2))
        for j in (0, 1):
            self.eye[j] += (min(max(goal[j], -1), 1) - self.eye[j]) * k
        self.head += (head - self.head) * h
        self.cam = self.c.step(dt, Sample(*self.eye, self.head, 0.0), s)
        return text

    def render(self, s, zone=""):
        yaw = min(max(self.cam[0], -(YAW - 46)), YAW - 46)
        pitch = min(max(self.cam[1], -PITCH), PITCH)
        cx = (yaw + YAW) * DEG
        cy = self.world.shape[0] / 2 - pitch * DEG
        img = cv2.getRectSubPix(self.world, (W, H), (cx, cy))
        if zone:  # 무반응 구간 / 가장자리 구간 표시
            a, b = (0, s.deadzone) if zone == "deadzone" else (EDGE, 1.0)
            for side in (-1, 1):
                x0, x1 = sorted(int(W / 2 * (1 + side * v)) for v in (a, b))
                part = img[:, x0:x1]
                part[:] = cv2.addWeighted(part, 0.62, np.full_like(part, (136, 201, 255)), 0.3, 0)
                x = int(W / 2 * (1 + side * (b if zone == "deadzone" else a)))
                cv2.line(img, (x, 0), (x, H), (101, 178, 245), 2, cv2.LINE_AA)
        x, y = W / 2 * (1 + self.eye[0]), H / 2 * (1 - self.eye[1])
        self.trail = [*self.trail[-5:], (min(max(x, 14), W - 14), min(max(y, 14), H - 14))]
        for i, (x, y) in enumerate(self.trail):  # 지나온 자리에 옅은 잔상
            last = i == len(self.trail) - 1
            if last or math.dist((x, y), self.trail[-1]) > 8:
                paste(img, ORB if last else TAIL[i], x, y)
        if self.scene == "head" and not self.live:
            self._head(img)
        return img

    def _head(self, img):
        """위에서 본 머리. 코가 고개 방향, 밝은 선이 시선."""
        c, r = (62, H - 58), 30
        cv2.circle(img, c, 50, (96, 57, 48), -1, cv2.LINE_AA)
        a = math.radians(self.head * 2)  # 잘 보이도록 두 배로 과장
        d, n = np.array([math.sin(a), -math.cos(a)]), np.array([math.cos(a), math.sin(a)])
        nose = np.array([c + d * (r + 11), c + d * (r - 4) + n * 8, c + d * (r - 4) - n * 8], np.int32)
        cv2.fillPoly(img, [nose], (150, 176, 214), cv2.LINE_AA)
        for s in (-1, 1):
            cv2.circle(img, tuple(int(v) for v in c + n * s * r), 6, (150, 176, 214), -1, cv2.LINE_AA)
        cv2.circle(img, c, r, (42, 22, 18), -1, cv2.LINE_AA)
        cv2.line(img, (c[0], c[1] - r - 6), (c[0], c[1] - 48), (140, 200, 255), 3, cv2.LINE_AA)
