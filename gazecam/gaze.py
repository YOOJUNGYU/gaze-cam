"""보정: 눈·머리 특징값을 화면 좌표(u, v)로 바꾼다. 화면 끝이 ±1, 오른쪽과 위가 양수.

카메라 제어와 무관하게 쓸 수 있다(시선 점, 앞으로의 응시 클릭·확대).
"""
import math

import numpy as np

# 특징값이 거의 변하지 않았을 때 잡음을 키우지 않도록 하는 최소 폭
_FLOOR = np.array([0.01] * 4 + [2.0, 2.0] + [0.01] * 6)
_PAIRS = [(i, j) for i in range(4) for j in range(i, 4)]
SIZE = 12 + len(_PAIRS)
MAX_ERROR = 0.35


def _expand(z):
    """직선 값 12개에 눈동자 위치의 제곱항을 더한다. 화면 끝을 볼 때 눈동자가 덜 움직이는 만큼을 바로잡는다."""
    q = np.clip(z[..., :4], -3, 3)
    return np.concatenate([z, np.stack([q[..., i] * q[..., j] for i, j in _PAIRS], -1)], -1)


class GazeMap:
    def __init__(self, mean, scale, weights, bias, yaw0, pitch0, open_min, error=0.0):
        self.mean, self.scale = np.array(mean, float), np.array(scale, float)
        self.weights, self.bias = np.array(weights, float), np.array(bias, float)
        self.yaw0, self.pitch0, self.open_min, self.error = map(float, (yaw0, pitch0, open_min, error))
        ok = self.mean.shape == self.scale.shape == (12,) and self.weights.shape == (SIZE, 2) and self.bias.shape == (2,)
        if not ok or not all(np.isfinite(a).all() for a in (self.mean, self.scale, self.weights, self.bias)):
            raise ValueError("보정 값이 올바르지 않습니다")

    def apply(self, face):
        """(u, v). 눈을 감았으면 None."""
        if face.openness < self.open_min:
            return None
        u, v = _expand((face.features() - self.mean) / self.scale) @ self.weights + self.bias
        return float(np.clip(u, -1.5, 1.5)), float(np.clip(v, -1.5, 1.5))

    def recenter(self, face):
        """지금 보는 곳과 머리 방향을 정면으로 삼는다."""
        uv = self.apply(face)
        if uv:
            self.bias = self.bias - np.array(uv)
        self.yaw0, self.pitch0 = face.yaw, face.pitch

    def to_dict(self):
        return {k: v.tolist() if isinstance(v, np.ndarray) else v for k, v in vars(self).items()}


def _solve(a, y, terms, ridge):
    """앞의 terms개 항만 쓰는 회귀. 눈이 늦게 따라온 순간처럼 동떨어진 값은 비중을 낮춘다."""
    a, w = a[:, :terms], np.ones(len(a))
    for _ in range(4):
        am, ym = np.average(a, 0, w), np.average(y, 0, w)
        ac = (a - am) * w[:, None]
        k = np.linalg.solve(ac.T @ (a - am) + ridge * w.sum() * np.eye(terms), ac.T @ (y - ym))
        off = np.linalg.norm((a - am) @ k + ym - y, axis=1)
        w = np.minimum(1, 2 * np.median(off) / np.maximum(off, 1e-6) + 1e-6)
    return np.vstack([k, np.zeros((SIZE - terms, 2))]), ym - am @ k


def fit(faces, targets):
    """faces: Face 목록, targets: 그때 보고 있던 (u, v) 목록. 구분이 안 되면 ValueError.

    점 하나씩 빼고 맞춘 뒤 그 점을 얼마나 맞히는지로 이 사람에게 가장 잘 맞는 식을 고른다.
    """
    if len(faces) < 40:
        raise ValueError("얼굴이 충분히 잡히지 않았습니다. 조명을 밝게 하고 다시 해 주세요.")
    x = np.array([f.features() for f in faces])
    y = np.array(targets, float)
    opened = np.array([f.openness for f in faces])
    open_min = float(np.median(opened) * 0.55)
    keep = opened >= open_min
    x, y = x[keep], y[keep]
    if np.ptp(y[:, 0]) < 1:
        raise ValueError("시선이 구분되지 않았습니다. 화면의 점을 눈으로 따라가며 다시 해 주세요.")
    mean, scale = x.mean(0), np.maximum(x.std(0), _FLOOR)
    a = _expand((x - mean) / scale)
    points, group = np.unique(y, axis=0, return_inverse=True)
    group = group.ravel()

    def score(terms, ridge):
        errors = []
        for g in range(len(points)):
            if np.abs(points[g]).min() > 0.8:  # 모서리는 빼고 맞히면 바깥을 추측하는 셈이라 채점에 쓰지 않는다
                continue
            out = group == g
            w, bias = _solve(a[~out], y[~out], terms, ridge)
            errors.append(np.abs(a[out] @ w + bias - y[out]).mean(0))
        return np.mean(errors, 0)
    options = [(score(*o), o) for o in ((t, r) for t in (12, SIZE) for r in (0.01, 0.03, 0.1))]
    err, best = min(options, key=lambda o: o[0].sum())
    if err[0] > MAX_ERROR:
        raise ValueError("시선이 구분되지 않았습니다. 화면의 점을 눈으로 따라가며 다시 해 주세요.")
    w, bias = _solve(a, y, *best)
    center = np.abs(y).max(1) < 0.1
    ref = x[center] if center.any() else x
    return GazeMap(mean, scale, w, bias, np.median(ref[:, 4]), np.median(ref[:, 5]), open_min, err[0])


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
