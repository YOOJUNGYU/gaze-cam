"""시선·머리 값을 게임 카메라 각도로 바꾼다. 각도는 도 단위, 오른쪽과 위가 양수."""
import math
from dataclasses import dataclass

EDGE = 0.8  # 가장자리 구간의 시작
DWELL = 0.15  # 전환에 필요한 머무는 시간(초)
LOST_HOLD = 0.5  # 얼굴을 놓쳐도 기다리는 시간(초)
RETURN_TAU = 0.25  # 정면 복귀 속도. 최대 회전 속도를 넘지는 않는다.
RAMP = 0.15  # 최대 회전 속도에 이르는 시간(초). 홱 출발하지 않게 한다
HEAD_DEAD = 1.5  # 머리의 작은 흔들림 무시(도)
PITCH_RATIO = 0.5  # 세로 최대각도 = 가로 최대각도의 절반


@dataclass
class Sample:
    u: float
    v: float
    yaw: float  # 정면 기준 머리 각도
    pitch: float


class Latch:
    """화면 끝에 머물면 그쪽으로 전환, 반대쪽 끝에 머물면 복귀.

    카메라가 돌면 보던 대상이 중앙을 지나 반대쪽에 놓일 수 있으므로 중앙이나
    반대쪽 절반을 보는 것만으로는 복귀하지 않는다.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.state = 0
        self.t = 0.0
        self.armed = True

    def step(self, dt, u):
        side = (u >= EDGE) - (u <= -EDGE)
        if side == 0:
            self.t = 0.0
            if abs(u) < 0.5:
                self.armed = True
        elif self.armed and side != self.state:
            self.t += dt
            if self.t >= DWELL:
                # 복귀 직후에는 중앙을 한 번 봐야 다시 전환된다.
                self.armed = self.state == 0
                self.state = side if self.state == 0 else 0
                self.t = 0.0
        return self.state


def curve(u, s, limit):
    x = (abs(u) - s.deadzone) / (1 - s.deadzone)
    angle = limit * min(max(x, 0.0), 1.0) ** s.curve * s.gaze_gain
    return math.copysign(min(angle, limit), u)


def head(angle, s):
    return math.copysign(max(abs(angle) - HEAD_DEAD, 0.0), angle) * s.head_gain


def _turn(pos, vel, target, tau, top, dt):
    """목표 쪽으로 부드럽게 출발해 부드럽게 멈춘다. (새 각도, 새 속도).

    지연 필터를 하나 더 두면 눈과 카메라의 되먹임이 출렁이므로, 작은 움직임에는 영향이 없는 속도·가속 제한을 쓴다.
    """
    want = (target - pos) * (1 - math.exp(-dt / tau)) / dt
    want = max(-top, min(top, want))
    change = top / min(RAMP, tau / 2) * dt
    vel += max(-change, min(change, want - vel))
    return pos + vel * dt, vel


class Controller:
    def __init__(self):
        self.latch = Latch()
        self.reset()

    def reset(self):
        self.yaw = self.pitch = self.yaw_speed = self.pitch_speed = 0.0
        self.target = (0.0, 0.0)
        self.lost = 0.0
        self.side = 0
        self.latch.reset()

    def _target(self, m, s):
        yaw = self.side * s.step_angle if s.mode == "B" else curve(m.u, s, s.max_angle)
        pitch = curve(m.v, s, s.max_angle * PITCH_RATIO)
        if s.mode == "C":
            yaw, pitch = 0.3 * yaw, 0.3 * pitch
        if s.head_on or s.mode == "C":
            yaw += head(m.yaw, s)
            pitch += head(m.pitch, s)
        lim = s.max_angle
        return max(-lim, min(lim, yaw)), max(-lim * PITCH_RATIO, min(lim * PITCH_RATIO, pitch))

    def step(self, dt, m, s):
        tau = 0.03 + 0.57 * s.smooth
        if m is not None:
            self.lost = 0.0
            self.side = self.latch.step(dt, m.u)
            self.target = self._target(m, s)
        else:
            self.lost += dt
            if self.lost > LOST_HOLD:
                self.target = (0.0, 0.0)
                self.side = 0
                self.latch.reset()
                tau = RETURN_TAU
        if dt > 0:
            self.yaw, self.yaw_speed = _turn(self.yaw, self.yaw_speed, self.target[0], tau, s.max_speed, dt)
            self.pitch, self.pitch_speed = _turn(self.pitch, self.pitch_speed, self.target[1], tau, s.max_speed, dt)
        sign = -1 if s.invert else 1
        return sign * self.yaw, 0.0 if s.lock_vertical else self.pitch
