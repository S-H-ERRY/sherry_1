#!/usr/bin/env bash
# S.H.E.R.R.Y 1주 차 설치 스크립트 (Raspberry Pi OS Bookworm 64-bit Lite, Pi 5)
# 사용: bash setup.sh 'plughw:CARD=Device,DEV=0'
# 재실행해도 안전(idempotent). 네트워크가 필요한 작업은 전부 여기서 끝내고, 서비스는 오프라인으로 돈다.
set -euo pipefail

AUDIO_DEVICE="${1:?사용법: bash setup.sh 'plughw:CARD=<카드이름>,DEV=0'  (aplay -l 로 확인)}"
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$APP_DIR/.venv"
SERVICE=/etc/systemd/system/sherry-greet.service
RUN_USER="$(id -un)"

echo "[1/6] apt 패키지"
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  rpicam-apps-lite python3-picamera2 python3-venv \
  alsa-utils ffmpeg libgl1 libglib2.0-0

echo "[2/6] 카메라 확인"
rpicam-hello --list-cameras | tee /dev/stderr | grep -q imx708 \
  || { echo "imx708 카메라 미검출. FPC 방향/잠금쇠 확인" >&2; exit 1; }

echo "[3/6] 권한 그룹(video/audio)"
for g in video audio; do id -nG "$RUN_USER" | grep -qw "$g" || sudo usermod -aG "$g" "$RUN_USER"; done

echo "[4/6] venv + Python 패키지"
[ -d "$VENV" ] || python3 -m venv --system-site-packages "$VENV"
SYS_NUMPY="$(/usr/bin/python3 -c 'import numpy; print(numpy.__version__)')"
if [ -f "$APP_DIR/requirements.lock" ]; then
  "$VENV/bin/pip" install -r "$APP_DIR/requirements.lock"
else
  "$VENV/bin/pip" install "numpy==$SYS_NUMPY" "opencv-python==4.11.0.86" "ultralytics==8.3.199" gTTS
  # 첫 성공 조합을 고정. 이후 재설치는 이 파일 기준(torch/torchvision 포함 전 의존성 고정).
  "$VENV/bin/pip" freeze --exclude-editable > "$APP_DIR/requirements.lock"
fi
"$VENV/bin/python" -c "import cv2, picamera2; from ultralytics import YOLO"

echo "[5/6] 모델·음성 파일 사전 준비"
cd "$APP_DIR"
[ -f yolov8n.pt ] || "$VENV/bin/python" -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"
if [ ! -f hello.wav ]; then
  "$VENV/bin/gtts-cli" '안녕하세요' --lang ko --output hello.mp3
  ffmpeg -loglevel error -y -i hello.mp3 -ac 1 -ar 44100 -c:a pcm_s16le hello.wav
fi
aplay -q -D "$AUDIO_DEVICE" hello.wav || { echo "재생 실패. aplay -l 로 장치 이름 확인" >&2; exit 1; }

echo "[6/6] systemd 서비스 설치"
sed -e "s#__USER__#$RUN_USER#g" -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__AUDIO__#$AUDIO_DEVICE#g" \
  "$APP_DIR/sherry-greet.service" | sudo tee "$SERVICE" >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now sherry-greet.service
echo "완료. 로그: journalctl -u sherry-greet -f"
