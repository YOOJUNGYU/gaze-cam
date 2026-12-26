"""보정: 눈·머리 특징값을 화면 좌표(u, v)로 바꾼다. 화면 끝이 ±1, 오른쪽과 위가 양수.

카메라 제어와 무관하게 쓸 수 있다(시선 점, 앞으로의 응시 클릭·확대).
"""
import math

import numpy as np

# 특징값이 거의 변하지 않았을 때 잡음을 키우지 않도록 하는 최소 폭
_FLOOR = np.array([0.01, 0.01, 2.0, 2.0, 0.01, 0.01])
MAX_ERROR = 0.35


class GazeMap:
    def __init__(self, mean, scale, weights, bias, yaw0, pitch0, open_min, error=0.0):
        self.mean, self.scale = np.array(mean, float), np.array(scale, float)
        self.weights, self.bias = np.array(weights, float), np.array(bias, float)
        self.yaw0, self.pitch0, self.open_min, self.error = map(float, (yaw0, pitch0, open_min, error))
        ok = self.mean.shape == self.scale.shape == (6,) and self.weights.shape == (6, 2) and self.bias.shape == (2,)
        if not ok or not all(np.isfinite(a).all() for a in (self.mean, self.scale, self.weights, self.bias)):
            raise ValueError("보정 값이 올바르지 않습니다")

    def apply(self, face):
        """(u, v). 눈을 감았으면 None."""
        if face.openness < self.open_min:
            return None
        u, v = (face.features() - self.mean) / self.scale @ self.weights + self.bias
        return float(np.clip(u, -1.5, 1.5)), float(np.clip(v, -1.5, 1.5))

    def recenter(self, face):
        """지금 보는 곳과 머리 방향을 정면으로 삼는다."""
        uv = self.apply(face)
        if uv:
            self.bias = self.bias - np.array(uv)
        self.yaw0, self.pitch0 = face.yaw, face.pitch

    def to_dict(self):
        return {k: v.tolist() if isinstance(v, np.ndarray) else v for k, v in vars(self).items()}


def fit(faces, targets):
    """faces: Face 목록, targets: 그때 보고 있던 (u, v) 목록. 구분이 안 되면 ValueError."""
    if len(faces) < 40:
        raise ValueError("얼굴이 충분히 잡히지 않았습니다. 조명을 밝게 하고 다시 해 주세요.")
    x = np.array([f.features() for f in faces])
    y = np.array(targets, float)
    opened = np.array([f.openness for f in faces])
    open_min = float(np.median(opened) * 0.55)
    keep = opened >= open_min
    x, y = x[keep], y[keep]
    mean, scale = x.mean(0), np.maximum(x.std(0), _FLOOR)
    a, bias = (x - mean) / scale, y.mean(0)
    w = np.linalg.solve(a.T @ a + 0.01 * len(a) * np.eye(6), a.T @ (y - bias))
    err = np.sqrt((((a @ w + bias) - y) ** 2).mean(0))
    if err[0] > MAX_ERROR or np.ptp(y[:, 0]) < 1:
        raise ValueError("시선이 구분되지 않았습니다. 화면의 점을 눈으로 따라가며 다시 해 주세요.")
    center = np.abs(y).max(1) < 0.1
    ref = x[center] if center.any() else x
    return GazeMap(mean, scale, w, bias, np.median(ref[:, 2]), np.median(ref[:, 3]), open_min, err[0])


class OneEuro:
    """가만히 있을 때는 떨림을 줄이고 빨리 움직일 때는 바로 따라가는 필터."""

    def __init__(self, cutoff=1.0, beta=1.5):
        self.cutoff, self.beta = cutoff, beta
        self.x = self.dx = None

    def __call__(self, x, dt):
        x = np.asarray(x, float)
        if self.x is None:
            self.x, self.dx = x, np.zeros_like(x)
            return x
        dt = max(dt, 1e-3)
        a = lambda fc: 1 / (1 + 1 / (2 * math.pi * fc * dt))
        self.dx = self.dx + a(1.0) * ((x - self.x) / dt - self.dx)
        k = np.vectorize(a)(self.cutoff + self.beta * np.abs(self.dx))
        self.x = self.x + k * (x - self.x)
        return self.x
