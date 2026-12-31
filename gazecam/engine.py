"""카메라 스레드(추적)와 출력 스레드(120Hz)."""
import threading
import time
from collections import deque

import numpy as np

from . import cameras, games, outputs
from .control import Controller, Sample
from .gaze import GazeMap, OneEuro
from .tracker import Tracker

BLINK = 0.1  # 눈을 다시 뜬 뒤 기다리는 시간(초). 눈꺼풀이 눈동자를 가린 동안은 시선이 튄다


class Engine:
    def __init__(self, settings, assets, log=lambda *a: None):
        self.s, self.assets, self.log = settings, assets, log
        self.game_pid = None
        self.map = None
        if settings.calibration:
            try:
                self.map = GazeMap(**settings.calibration)
            except (TypeError, ValueError):
                settings.calibration = None
        self.face = self.frame = self.uv = self.sample = None
        self.sample_at = 0.0
        self.recent = deque(maxlen=15)  # 눈을 뜬 최근 약 0.5초. [정면 맞추기]에 쓴다
        self.fps = 0.0
        self.angle = 0.0
        self.error = "웹캠을 켜는 중…"
        self.paused = False  # 켜면 웹캠을 놓아 준다
        self.output_error = ""
        self.output = None
        self.collect = None  # 보정 중이면 [(Face, 목표)] 목록
        self.collect_target = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._controller = Controller()
        self._threads = [threading.Thread(target=self._keep, args=(t,), daemon=True) for t in (self._camera_loop, self._output_loop)]
        for t in self._threads:
            t.start()

    def _keep(self, loop):
        """오류가 나도 스레드를 살려 둔다. 죽으면 화면은 멀쩡한데 추적만 멈춘다."""
        while not self._stop.is_set():
            try:
                loop()
            except Exception as e:
                self.log(type(e), e, e.__traceback__)
                self._stop.wait(1.0)

    # ---- 카메라 ----
    def _camera_loop(self):
        tracker = Tracker(self.assets / "models")
        while not self._stop.is_set():
            if self.paused:
                self.error = "웹캠을 켜는 중…"
                self._stop.wait(0.1)
                continue
            wanted, found = self.s.camera, cameras.names()
            if not found or (wanted and wanted not in found):
                # USB를 다시 꽂으면 이어서 쓴다
                self.error = f"'{wanted}' 웹캠이 연결되어 있지 않습니다." if wanted else "연결된 웹캠이 없습니다."
                self._stop.wait(1.0)
                continue
            if not wanted and self.map:
                # 보정은 웹캠마다 다르다. USB를 꽂아 순서가 바뀌어도 보정한 웹캠을 계속 쓴다
                wanted = self.s.camera = found[0]
            cap = cameras.open_camera(found.index(wanted) if wanted else 0)
            try:
                self._read(cap, wanted, tracker)
            finally:
                cap.release()
                self.face = self.frame = self.uv = self.sample = None
                self.recent.clear()
                self.fps = 0.0
            self._stop.wait(0.1 if self.paused else 1.0)

    def _read(self, cap, wanted, tracker):
        gaze_filter, head_filter, last, misses = OneEuro(), OneEuro(1.0, 0.05), time.perf_counter(), 0
        period, closed = 1 / 30, 0.0
        while not self._stop.is_set() and self.s.camera == wanted and not self.paused:
            asked = time.perf_counter()
            ok, img = cap.read()
            if not ok:
                misses += 1
                if misses > 10 or time.perf_counter() - asked > 1:  # 뽑힌 USB는 한 번 읽는 데 10초씩 걸린다
                    self.error = "웹캠 영상을 받을 수 없습니다. 연결을 확인하거나 웹캠을 쓰는 다른 앱을 끄세요."
                    return
                time.sleep(0.05)
                continue
            misses = 0
            face = tracker.process(img)
            now = time.perf_counter()
            dt, last = now - last, now
            period += 0.05 * (dt - period)
            self.fps = 1 / period
            self.frame, self.face = img, face
            if face is None:
                self.error = ("영상이 검습니다. 웹캠 덮개나 노트북 덮개가 닫혀 있는지 확인하세요." if img.mean() < 4
                              else "얼굴이 보이지 않습니다. 조명과 카메라 방향을 확인하세요.")
                self.uv = self.sample = None
                self.recent.clear()
                continue
            self.error = ""
            target, collect = self.collect_target, self.collect
            if collect is not None and target is not None:
                collect.append((face, target))
            m = self.map
            if m is None:
                self.uv = self.sample = None
                continue
            uv = m.apply(face)
            if uv is None:
                closed = now
            elif now - closed > BLINK:  # 눈을 감은 동안과 막 뜬 동안은 직전 값을 유지
                self.uv = tuple(map(float, gaze_filter(uv, dt)))
                self.recent.append((*uv, face.yaw, face.pitch))
            yaw, pitch = head_filter((face.yaw - m.yaw0, face.pitch - m.pitch0), dt)
            u, v = self.uv or (0.0, 0.0)
            self.sample = Sample(u, v, float(yaw), float(pitch))
            self.sample_at = now

    # ---- 출력 ----
    def _output_loop(self):
        last = time.perf_counter()
        while not self._stop.is_set():
            time.sleep(1 / 120)
            now = time.perf_counter()
            dt, last = min(now - last, 0.1), now
            with self._lock:
                m = self.sample if now - self.sample_at < 0.3 else None  # 카메라가 멈춘 경우
                yaw, pitch = self._controller.step(dt, m, self.s)
                self.angle = yaw
                if self.output:
                    side = -self._controller.side if self.s.invert else self._controller.side
                    self.output.send(yaw, pitch, side)

    @property
    def tracking(self):
        return self.output is not None

    def start(self):
        self.stop()
        self.output_error = ""
        if self.map is None:
            self.output_error = "먼저 [시선 보정]을 해 주세요."
            return
        try:
            out = outputs.create(self.s, self.assets / "trackir", lambda: games.focused(self.game_pid))
        except (OSError, ValueError) as e:
            self.output_error = str(e)
            return
        with self._lock:
            self._controller.reset()
            self.output = out

    def stop(self):
        with self._lock:
            out, self.output = self.output, None
            if out:
                try:
                    out.close()
                except Exception as e:
                    self.log(type(e), e, e.__traceback__)

    def game_closed(self):
        with self._lock:
            if isinstance(self.output, outputs.TrackIR):
                self.output.forget()

    def recenter(self):
        """최근 0.5초의 가운데 값을 쓴다. 한 장만 쓰면 눈을 깜박이거나 떨린 순간이 그대로 저장된다."""
        recent = list(self.recent)
        if self.map and len(recent) >= 5:
            self.map.recenter(*np.median(recent, 0))
            self.recent.clear()
            self.s.calibration = self.map.to_dict()

    def close(self):
        self.stop()
        self._stop.set()
        for t in self._threads:
            t.join(3)
