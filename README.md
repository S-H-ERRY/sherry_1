# S.H.E.R.R.Y

**Surrogate Home Engine Running Remote Yard**
> 원격으로 내 구역(집)을 굴리는 대리 홈 엔진

집을 비운 사이에도 나 대신 집을 보고, 판단하고, 반응하는 라즈베리 파이 기반 홈 피지컬 AI 프로젝트입니다.

## 이름의 의미

| 단어 | 의미 |
|---|---|
| **Surrogate** | 대리인. 내가 집에 없을 때 나 대신 일하는 존재 |
| **Home Engine** | 집을 돌아가게 하는 핵심 시스템 (Raspberry Pi + AI 모델) |
| **Running** | 손 하나 까딱 안 해도 24시간 알아서 돌아간다 |
| **Remote Yard** | 멀리 떨어져 있는 내 구역, 내 집. Yard는 슬랭으로 '내 나와바리' |

## 저장소 규칙

기능 단위로 `sherry_N` 저장소를 만듭니다. 번호는 만든 순서이며, 이름과 범위는 진행 중에 바뀔 수 있습니다.

| 저장소 | 내용 | 상태 |
|---|---|---|
| [sherry_1](https://github.com/S-H-ERRY/sherry_1) | 카메라 사람 감지(YOLOv8n) → USB 스피커 음성 인사 | 코드 선작성, 하드웨어 미검증 |
| sherry_2 | PIR·조도 센서 + 비전 조건 반응 | 예정 |
| sherry_3 | 서보 팬틸트, 물리적 반응 | 예정 |

## 하드웨어 기준

- Raspberry Pi 5 (4GB), 액티브 쿨러
- Raspberry Pi Camera Module 3 Wide
- USB 오디오 스피커
- Raspberry Pi OS Bookworm 64-bit Lite

## 스택

Python · Picamera2 · Ultralytics YOLOv8n · ALSA · systemd
