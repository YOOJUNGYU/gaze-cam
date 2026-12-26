"""실시간으로 따라 움직이는 얼굴. 추적이 잘 되는지 한눈에 보여준다. 거울처럼 움직인다."""
import math

import cv2
import numpy as np

BG, SKIN, SHADE, HAIR = (42, 22, 18), (150, 186, 232), (122, 156, 208), (64, 40, 36)
WHITE, IRIS, PUPIL, LIP = (246, 242, 240), (150, 96, 60), (30, 18, 14), (104, 104, 190)


class Avatar:
    def __init__(self):
        self.yaw = self.pitch = self.gx = self.gy = 0.0
        self.open = 1.0
        self.open_max = 0.25
        self.neutral = None

    def step(self, face, dt, yaw0=None, pitch0=None):
        if face is None:
            goal = (0.0, 0.0, 0.0, 0.0, 0.0)
        else:
            if self.neutral is None:
                self.neutral = [face.yaw, face.pitch, face.gx, face.gy]
            # 앉은 자세마다 다른 기준을 천천히 배운다. 보정했으면 보정한 정면을 쓴다.
            slow = 1 - math.exp(-dt / 20)
            now = (face.yaw, face.pitch, face.gx, face.gy)
            self.neutral = [n + (v - n) * slow for n, v in zip(self.neutral, now)]
            n = self.neutral
            self.open_max = max(self.open_max * math.exp(-dt / 60), face.openness, 0.15)
            goal = (face.yaw - (n[0] if yaw0 is None else yaw0), face.pitch - (n[1] if pitch0 is None else pitch0),
                    (face.gx - n[2]) / 0.10, (face.gy - n[3]) / 0.06,
                    min(max((face.openness / self.open_max - 0.35) / 0.45, 0), 1))
        k = 1 - math.exp(-dt / 0.04)
        self.yaw, self.pitch, self.gx, self.gy, self.open = (
            a + (b - a) * k for a, b in zip((self.yaw, self.pitch, self.gx, self.gy, self.open), goal))

    def render(self, size, found=True):
        k = 3
        n = size * k
        img = np.full((n, n, 3), BG, np.uint8)
        yaw, pitch = (math.radians(min(max(v, -45), 45)) for v in (self.yaw, self.pitch))
        cx, cy, R = n / 2, n * 0.53, n * 0.33
        sy, cyaw, sp, cp = math.sin(yaw), math.cos(yaw), math.sin(pitch), math.cos(pitch)

        def at(x, y, z=1.0):
            """얼굴 위의 점(오른쪽, 위, 앞)을 화면으로."""
            x, z = x * cyaw + z * sy, z * cyaw - x * sy
            y = y * cp + z * sp
            return int(cx + x * R), int(cy - y * R)

        def oval(p, a, b, color, target=img):
            cv2.ellipse(target, p, (max(int(a * R), 1), max(int(b * R), 1)), 0, 0, 360, color, -1, cv2.LINE_AA)
        oval(at(0, -1.25, 0), 0.42, 0.5, SHADE)  # 목
        for s in (-1, 1):
            oval(at(s * 0.93, 0.0, 0), 0.15, 0.24, SHADE)
        oval(at(0, 0.24, -0.16), 1.0, 1.06, HAIR)
        oval(at(0, -0.06, 0.06), 0.88, 1.08, SKIN)
        fringe = [at(x, 0.62 + 0.10 * math.cos(x * 3), 0.62) for x in np.linspace(-0.74, 0.74, 24)]
        crown = [at(x, 0.62 + 0.62 * math.sqrt(max(1 - (x / 0.95) ** 2, 0)), 0.1) for x in np.linspace(0.92, -0.92, 24)]
        cv2.fillPoly(img, [np.array(fringe + crown, np.int32)], HAIR, cv2.LINE_AA)
        for s in (-1, 1):
            # 옆으로 돌면 먼 쪽 눈이 좁아진다
            wide = 0.25 * max(cyaw - 0.35 * s * sy, 0.35)
            p = at(s * 0.37, 0.10, 0.86)
            high = 0.17 * self.open
            if high > 0.025:
                mask = np.zeros((n, n), np.uint8)
                oval(p, wide, high, 255, mask)
                eye = np.full_like(img, WHITE)
                i = (int(p[0] + min(max(self.gx, -1.2), 1.2) * wide * 0.55 * R),
                     int(p[1] - min(max(self.gy, -1.2), 1.2) * 0.075 * R))
                oval(i, 0.125, 0.125, IRIS, eye)
                oval(i, 0.062, 0.062, PUPIL, eye)
                oval((int(i[0] + 0.04 * R), int(i[1] - 0.045 * R)), 0.03, 0.03, (255, 255, 255), eye)
                y0, y1, x0, x1 = (max(int(v), 0) for v in (p[1] - high * R - 3, p[1] + high * R + 4,
                                                           p[0] - wide * R - 3, p[0] + wide * R + 4))
                box = np.s_[y0:y1, x0:x1]
                a = mask[box][..., None] / 255
                img[box] = (img[box] * (1 - a) + eye[box] * a).astype(np.uint8)
            cv2.ellipse(img, p, (int(wide * R), max(int(high * R), 1)), 0, 180, 360, HAIR, 2 * k, cv2.LINE_AA)
            b = [at(s * x, y, 0.84) for x, y in ((0.17, 0.36), (0.38, 0.42), (0.58, 0.35))]
            cv2.polylines(img, [np.array(b, np.int32)], False, HAIR, 3 * k, cv2.LINE_AA)
        nose = [at(0.0, 0.02, 1.0), at(0.09, -0.24, 1.10), at(-0.03, -0.27, 1.08)]
        cv2.polylines(img, [np.array(nose, np.int32)], False, SHADE, 2 * k, cv2.LINE_AA)
        mouth = [at(x, -0.58 - 0.07 * math.cos(x * 6), 0.82) for x in np.linspace(-0.24, 0.24, 12)]
        cv2.polylines(img, [np.array(mouth, np.int32)], False, LIP, 2 * k, cv2.LINE_AA)
        if not found:
            img = cv2.addWeighted(img, 0.3, np.full_like(img, BG), 0.7, 0)
        return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
