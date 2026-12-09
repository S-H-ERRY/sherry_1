#!/usr/bin/env python3
"""Raspberry Pi 카메라로 사람을 감지하고 USB 스피커로 인사한다 (상시 구동판).

원본 대비 변경점
- 오디오 재생을 비동기(Popen)로 전환: 재생 중에도 감지 루프가 멈추지 않는다.
- 오디오 장치 오류는 경고 후 계속 동작: 스피커 분리/부팅 직후 미인식으로 프로세스가 죽지 않는다.
- 카메라/모델 오류는 종료 코드 1로 종료하고 systemd Restart=on-failure에 복구를 맡긴다.
- SIGTERM 처리: systemctl stop 시 카메라를 정상 해제한다.
- 쿨다운 중 재입장한 방문은 '소모'된 것으로 처리: 머무는 도중 뒤늦게 인사하는 문제 제거.
- 센서 전체 화각(2304x1296 binned 모드) + 16:9 출력: Wide 렌즈 화각 손실 방지.
- 최대 FPS 제한: CPU 100% 상시 점유와 발열 억제.
- 모델 경로를 스크립트 기준 절대 경로로 고정: 서비스 실행 시 작업 폴더/네트워크 의존 제거.
"""

from __future__ import annotations

import argparse
import logging
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
PERSON_CLASS = 0  # COCO person
PLAYBACK_TIMEOUT_S = 15.0

log = logging.getLogger("greet")


# ---------------------------------------------------------------------------
# 인사 판단 로직 (카메라/모델과 분리해 단위 테스트 가능)
# ---------------------------------------------------------------------------
@dataclass
class GreetingPolicy:
    detection_frames: int = 2
    absence_s: float = 2.0
    cooldown_s: float = 15.0

    consecutive: int = 0
    last_seen: float | None = None
    visit_handled: bool = False      # 이번 방문에 대해 판단 완료(인사했거나 쿨다운으로 건너뜀)
    next_allowed_at: float = 0.0     # 직전 재생 종료 + cooldown
    playing: bool = False

    def update(self, person: bool, now: float) -> bool:
        """프레임 1장의 감지 결과를 반영하고, 지금 인사를 시작해야 하면 True."""
        if not person:
            self.consecutive = 0
            if self.last_seen is not None and now - self.last_seen >= self.absence_s:
                self.visit_handled = False  # 방문 종료
            return False

        self.last_seen = now
        self.consecutive += 1
        if self.visit_handled or self.consecutive < self.detection_frames:
            return False

        # 새 방문 확정
        self.visit_handled = True
        if self.playing or now < self.next_allowed_at:
            log.info("사람 감지 · 쿨다운 중이라 인사 생략")
            return False
        self.playing = True
        return True

    def playback_finished(self, now: float) -> None:
        self.playing = False
        self.next_allowed_at = now + self.cooldown_s


# ---------------------------------------------------------------------------
# 오디오 (비차단)
# ---------------------------------------------------------------------------
@dataclass
class Player:
    device: str
    sound: Path
    proc: subprocess.Popen | None = field(default=None, repr=False)
    started_at: float = 0.0

    def start(self, now: float) -> bool:
        try:
            self.proc = subprocess.Popen(
                ["aplay", "-q", "-D", self.device, str(self.sound)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            log.warning("aplay 실행 실패: %s", exc)
            self.proc = None
            return False
        self.started_at = now
        return True

    def poll(self, now: float) -> bool | None:
        """재생 중이면 None, 끝났으면 성공 여부."""
        if self.proc is None:
            return None
        rc = self.proc.poll()
        if rc is None:
            if now - self.started_at > PLAYBACK_TIMEOUT_S:
                log.warning("재생 시간 초과, aplay 강제 종료")
                self.proc.kill()
                self.proc.wait()
                rc = -9
            else:
                return None
        err = (self.proc.stderr.read() or b"").decode(errors="replace").strip() if self.proc.stderr else ""
        self.proc = None
        if rc != 0:
            log.warning("재생 실패(rc=%s): %s", rc, err or "-")
            return False
        return True

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------
_stop = False


def _on_signal(signum, _frame):
    global _stop
    _stop = True
    log.info("종료 신호 수신(%s)", signal.Signals(signum).name)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--audio-device", required=True, help="aplay ALSA 장치, 예: plughw:CARD=Device,DEV=0")
    p.add_argument("--sound", type=Path, default=HERE / "hello.wav", help="인사 WAV 파일")
    p.add_argument("--model", default=str(HERE / "yolov8n.pt"),
                   help="모델 경로 (.pt 또는 NCNN export 폴더)")
    p.add_argument("--conf", type=float, default=0.50)
    p.add_argument("--imgsz", type=int, default=320)
    p.add_argument("--frames", type=int, default=2, help="연속 감지 프레임 수")
    p.add_argument("--absence", type=float, default=2.0, help="방문 종료로 보는 미감지 시간(초)")
    p.add_argument("--cooldown", type=float, default=15.0, help="재생 종료 후 재인사 금지 시간(초)")
    p.add_argument("--max-fps", type=float, default=5.0, help="추론 상한 FPS (0=무제한)")
    p.add_argument("--size", default="640x360", help="카메라 출력 해상도 WxH")
    p.add_argument("--sensor-mode", default="2304x1296",
                   help="센서 모드 WxH (Camera Module 3 전체 화각 binned 모드). 'auto'면 지정 안 함")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args(argv)


def wh(text: str) -> tuple[int, int]:
    w, h = text.lower().split("x")
    return int(w), int(h)


def main(argv=None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    sound = args.sound.resolve()
    if not sound.is_file():
        log.error("음성 파일 없음: %s", sound)
        return 2
    model_path = Path(args.model)
    if not model_path.exists():
        log.error("모델 없음: %s (setup.sh로 미리 받아두십시오. 서비스는 네트워크에 의존하지 않습니다)", model_path)
        return 2

    from picamera2 import Picamera2
    from ultralytics import YOLO

    model = YOLO(str(model_path), task="detect")
    policy = GreetingPolicy(args.frames, args.absence, args.cooldown)
    player = Player(args.audio_device, sound)
    min_dt = 1.0 / args.max_fps if args.max_fps > 0 else 0.0

    camera = Picamera2()
    try:
        cfg_kwargs = dict(
            # Picamera2 'RGB888' = 메모리상 B,G,R 순서 → Ultralytics가 기대하는 BGR과 일치. 변환 불필요.
            main={"size": wh(args.size), "format": "RGB888"},
            queue=False,
            buffer_count=2,
        )
        if args.sensor_mode != "auto":
            cfg_kwargs["sensor"] = {"output_size": wh(args.sensor_mode)}
        camera.configure(camera.create_preview_configuration(**cfg_kwargs))
        camera.start()

        # 워밍업: 첫 추론 지연을 감지 루프 밖으로
        model.predict(camera.capture_array(), classes=[PERSON_CLASS], conf=args.conf,
                      imgsz=args.imgsz, device="cpu", verbose=False)
        log.info("사람 감지 시작 (model=%s, size=%s, max_fps=%s)", model_path.name, args.size, args.max_fps)

        frames, stat_t = 0, time.monotonic()
        while not _stop:
            t0 = time.monotonic()
            frame = camera.capture_array()
            result = model.predict(frame, classes=[PERSON_CLASS], conf=args.conf,
                                   imgsz=args.imgsz, device="cpu", verbose=False)[0]
            now = time.monotonic()

            done = player.poll(now)
            if done is not None:
                policy.playback_finished(now)
                if done:
                    log.info("인사 재생 완료")

            if policy.update(len(result.boxes) > 0, now):
                if player.start(now):
                    log.info("사람 감지 · 인사 재생 시작")
                else:
                    policy.playback_finished(now)  # 실패해도 쿨다운 적용(재시도 폭주 방지)

            frames += 1
            if now - stat_t >= 60:
                log.info("상태: %.1f FPS", frames / (now - stat_t))
                frames, stat_t = 0, now

            if min_dt:
                rest = min_dt - (time.monotonic() - t0)
                if rest > 0:
                    time.sleep(rest)
    finally:
        player.stop()
        try:
            camera.stop()
        finally:
            camera.close()
        log.info("사람 감지를 종료했습니다.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # 카메라/모델 치명 오류 → 비정상 종료, systemd가 재시작
        log.exception("치명 오류로 종료")
        sys.exit(1)
