#!/usr/bin/env bash
set -euo pipefail

# Zero-Touch установщик My FunPay Target Worker (Ubuntu/Debian)
INSTALL_DIR="/opt/funpay-target/worker"
CONTROL_URL="${CONTROL_URL:-https://funpay-target-api.onrender.com}"
SERVICE_NAME="funpay-worker"
INSTALL_CODE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --code)
      INSTALL_CODE="${2:-}"
      shift 2
      ;;
    *)
      shift
      ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "Запустите скрипт от root (sudo bash install.sh)"
  exit 1
fi

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "   My FunPay Target Worker — Установка на VPS"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

echo "==> Установка системных пакетов (Python 3, venv, curl, openssl)..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip curl openssl tar >/dev/null

echo "==> Загрузка файлов воркера..."
mkdir -p "${INSTALL_DIR}" "${INSTALL_DIR}/data" "${INSTALL_DIR}/plugins"
curl -fSL --connect-timeout 15 --max-time 120 "${CONTROL_URL%/}/worker.tar.gz" -o /tmp/funpay-target-worker.tar.gz
tar -xzf /tmp/funpay-target-worker.tar.gz -C "${INSTALL_DIR}"
rm -f /tmp/funpay-target-worker.tar.gz

cd "${INSTALL_DIR}"

echo "==> Создание виртуального окружения и установка зависимостей..."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q

SERVER_IP=$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')
OS_INFO=$(grep -E '^PRETTY_NAME=' /etc/os-release 2>/dev/null | cut -d'"' -f2 || uname -sr)
WORKER_TOKEN=""

if [ ! -f .env ]; then
  if [ -z "${INSTALL_CODE}" ]; then
    read -r -p "Введите 6-значный код установки из бота (@target_funpaybot → /vps): " INSTALL_CODE </dev/tty || true
  fi
  INSTALL_CODE=$(echo "${INSTALL_CODE:-}" | tr -d '[:space:]' | tr '[:lower:]' '[:upper:]')

  if [ -n "${INSTALL_CODE}" ]; then
    echo "==> Регистрация VPS на сервере управления..."
    REG_RESP=$(curl -fsSL -X POST "${CONTROL_URL%/}/api/vps/register" \
      -H "Content-Type: application/json" \
      -d "{\"install_code\":\"${INSTALL_CODE}\",\"ip\":\"${SERVER_IP}\",\"port\":8000,\"os_info\":\"${OS_INFO}\"}" || true)

    WORKER_TOKEN=$(.venv/bin/python -c "import json,sys; d=json.loads(sys.argv[1]); print(d.get('worker_token',''))" "${REG_RESP}" 2>/dev/null || true)
    if [ -n "${WORKER_TOKEN}" ]; then
      echo "  VPS зарегистрирован!"
    else
      echo "  Код не принят сервере, генерирую локальный токен..."
    fi
  fi

  if [ -z "${WORKER_TOKEN}" ]; then
    WORKER_TOKEN="ft_$(openssl rand -hex 16)"
  fi

  SECRET_KEY=$(openssl rand -hex 32)
  cat > .env <<EOF
HOST=0.0.0.0
PORT=8000
SECRET_KEY=${SECRET_KEY}
WORKER_KEY=${WORKER_TOKEN}
JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=1440
EOF
else
  WORKER_TOKEN=$(grep -E '^WORKER_KEY=' .env | cut -d'=' -f2-)
  INSTALL_CODE=$(echo "${INSTALL_CODE:-}" | tr -d '[:space:]' | tr '[:lower:]' '[:upper:]')
  if [ -n "${INSTALL_CODE}" ]; then
    echo "==> Привязка существующего VPS к коду ${INSTALL_CODE}..."
    curl -fsSL -X POST "${CONTROL_URL%/}/api/vps/register" \
      -H "Content-Type: application/json" \
      -d "{\"install_code\":\"${INSTALL_CODE}\",\"ip\":\"${SERVER_IP}\",\"port\":8000,\"os_info\":\"${OS_INFO}\",\"worker_token\":\"${WORKER_TOKEN}\"}" >/dev/null 2>&1 || true
  fi
fi

echo "==> Настройка systemd-сервиса ${SERVICE_NAME}..."
cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=My FunPay Target VPS Worker
After=network.target

[Service]
Type=simple
WorkingDirectory=${INSTALL_DIR}
ExecStart=${INSTALL_DIR}/.venv/bin/uvicorn app.main:socket_app --host 0.0.0.0 --port 8000
KillMode=process
TimeoutStopSec=15
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' | grep -qx "funpay-worker"; then
  echo "==> Освобождение порта 8000 (остановка старого контейнера funpay-worker)..."
  docker stop funpay-worker >/dev/null 2>&1 || true
fi

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  echo "==> Открытие порта 8000/tcp в ufw..."
  ufw allow 8000/tcp >/dev/null 2>&1 || true
fi

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "   My FunPay Target Worker успешно установлен!"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "   IP:     ${SERVER_IP}"
echo "   Порт:   8000"
echo "   Токен:  ${WORKER_TOKEN}"
echo ""
echo "   Скопируйте токен в приложение → Подключение Worker."
echo "   Логи:   journalctl -u ${SERVICE_NAME} -f"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
