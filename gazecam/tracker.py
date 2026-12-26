"""얼굴과 눈동자 추적. MediaPipe 모델 파일을 OpenCV로 직접 실행한다(네트워크 없음)."""
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

# 특징점 번호. 화면(카메라 영상) 기준 왼쪽 눈 = 사용자의 오른쪽 눈.
EYES = (
    dict(outer=33, inner=133, top=159, bottom=145, iris=slice(468, 473)),
    dict(outer=263, inner=362, top=386, bottom=374, iris=slice(473, 478)),
)


@dataclass
class Face:
    """사용자 기준 값. 오른쪽과 위가 양수."""
    gx: float  # 눈 안에서 눈동자의 위치 (눈 너비 비율)
    gy: float
    yaw: float  # 머리 각도(도)
    pitch: float
    cx: float  # 화면 속 얼굴 위치 (영상 너비 비율)
    cy: float
    openness: float  # 눈을 뜬 정도
    points: np.ndarray  # 영상 좌표의 특징점 478x3

    def features(self):
        return np.array([self.gx, self.gy, self.yaw, self.pitch, self.cx, self.cy])


def _anchors():
    out = []
    for grid, count in ((16, 2), (8, 6)):
        for y in range(grid):
            for x in range(grid):
                out += [((x + 0.5) / grid, (y + 0.5) / grid)] * count
    return np.array(out, np.float32)


class Tracker:
    def __init__(self, model_dir):
        def load(name):
            return cv2.dnn.readNetFromTFLite(np.frombuffer((Path(model_dir) / name).read_bytes(), np.uint8))

        self._det = load("face_detector.tflite")
        self._lm = load("face_landmarks_detector.tflite")
        self._anchors = _anchors()
        self._roi = None  # (중심x, 중심y, 크기, 회전각)

    def _detect(self, img):
        h, w = img.shape[:2]
        side = max(h, w)
        pad = np.zeros((side, side, 3), np.uint8)
        ox, oy = (side - w) // 2, (side - h) // 2
        pad[oy:oy + h, ox:ox + w] = img
        self._det.setInput(cv2.dnn.blobFromImage(pad, 1 / 127.5, (128, 128), (127.5,) * 3, swapRB=True))
        boxes, scores = self._det.forward(("regressors", "classificators"))
        i = int(np.argmax(scores[0, :, 0]))
        if scores[0, i, 0] < 0.0:  # sigmoid 0.5
            return None
        r = boxes[0, i] / 128
        ax, ay = self._anchors[i]
        c = np.array([(r[0] + ax) * side - ox, (r[1] + ay) * side - oy])
        eyes = [(np.array([r[4 + 2 * k] + ax, r[5 + 2 * k] + ay]) * side) for k in (0, 1)]
        d = eyes[1] - eyes[0]
        return c[0], c[1], 1.5 * max(r[2], r[3]) * side, float(np.arctan2(d[1], d[0]))

    def _landmarks(self, img, roi):
        cx, cy, size, ang = roi
        s = size / 256
        cos, sin = np.cos(ang) * s, np.sin(ang) * s
        # 256 정사각형 -> 원본 영상
        m = np.array([[cos, -sin, cx - 128 * cos + 128 * sin], [sin, cos, cy - 128 * sin - 128 * cos]])
        crop = cv2.warpAffine(img, m, (256, 256), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        self._lm.setInput(cv2.dnn.blobFromImage(crop, 1 / 255, swapRB=True))
        pts, presence = self._lm.forward(("Identity", "Identity_1"))
        if float(presence.ravel()[0]) < 0.5:
            return None
        p = pts.reshape(478, 3).astype(np.float64)
        return np.column_stack([p[:, :2] @ m[:, :2].T + m[:, 2], p[:, 2] * s])

    def process(self, img):
        roi = self._roi or self._detect(img)
        pts = self._landmarks(img, roi) if roi else None
        if pts is None:
            self._roi = None
            return None
        lo, hi = pts[:, :2].min(0), pts[:, :2].max(0)
        d = pts[263, :2] - pts[33, :2]
        c = (lo + hi) / 2
        self._roi = c[0], c[1], 1.5 * float(max(hi - lo)), float(np.arctan2(d[1], d[0]))
        return measure(pts, img.shape[1], img.shape[0])


def _unit(v):
    return v / (np.linalg.norm(v) + 1e-9)


def measure(pts, w, h):
    """특징점에서 시선·머리 값을 구한다. 영상은 거울 반전되지 않은 카메라 원본."""
    # 얼굴 축. x: 영상 왼쪽 -> 오른쪽, y: 이마 -> 턱, z: 카메라 반대쪽
    x = _unit(pts[454] - pts[234] + pts[263] - pts[33])
    y = pts[152] - pts[10]
    y = _unit(y - x * (y @ x))
    # z축 부호: 얼굴이 영상 왼쪽(사용자의 오른쪽)을 보면 왼쪽 뺨이 멀어진다.
    yaw = np.degrees(np.arctan2(-x[2], x[0]))
    pitch = np.degrees(np.arctan2(-y[2], np.hypot(y[0], y[1])))
    gx = gy = opened = 0.0
    for e in EYES:
        a, b = pts[e["outer"]], pts[e["inner"]]
        width = np.linalg.norm(a - b) + 1e-9
        off = pts[e["iris"]].mean(0) - (a + b) / 2
        gx -= off @ x / width / 2  # 영상 왼쪽 = 사용자의 오른쪽
        gy -= off @ y / width / 2
        opened += np.linalg.norm(pts[e["top"]] - pts[e["bottom"]]) / width / 2
    c = pts[:468, :2].mean(0)
    return Face(gx, gy, yaw, pitch, 0.5 - c[0] / w, (h / 2 - c[1]) / w, opened, pts)
