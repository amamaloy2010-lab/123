#!/usr/bin/env bash
set -euo pipefail

# Установщик My FunPay Target Worker (Ubuntu/Debian)
INSTALL_DIR="/opt/funpay-target/worker"
CONTROL_URL="${CONTROL_URL:-https://funpay-target-api.onrender.com}"
SERVICE_NAME="funpay-worker"
INSTALL_CODE=""
CURRENT_STEP="Инициализация"
HAS_NAT_WARNING=0
NAT_LOCAL_IPS=""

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

fail_with_help() {
  local title="$1"
  local details="${2:-}"
  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "❌ УСТАНОВКА НЕ ВЫПОЛНЕНА (${CURRENT_STEP})"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "Причина: ${title}"
  if [ -n "${details}" ]; then
    echo ""
    echo "Что нужно сделать для успешной установки:"
    echo "${details}"
  fi
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  exit 1
}

on_unexpected_err() {
  local exit_code=$?
  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "❌ СБОЙ НА ЭТАПЕ: ${CURRENT_STEP} (код выхода: ${exit_code})"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "Что можно проверить и сделать:"
  echo "  1. Свободную память (free -m) и место на диске (df -h)."
  echo "  2. Доступ в интернет с сервера: curl -I ${CONTROL_URL}/health"
  echo "  3. Если до этого падал apt: dpkg --configure -a && apt-get update"
  echo "  4. Если установка оборвалась из-за истечения кода — возьмите новый код"
  echo "     в @target_funpaybot (/vps) или в приложении и запустите команду заново."
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  exit "${exit_code}"
}
trap on_unexpected_err ERR

extract_json_field() {
  local json_str="$1"
  local field_name="$2"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import json,sys
try:
    d=json.loads(sys.argv[1])
    v=d.get(sys.argv[2],"")
    print("" if v is None else v)
except Exception:
    print("")' "${json_str}" "${field_name}" 2>/dev/null || true
  else
    echo "${json_str}" | sed -n "s/.*\"${field_name}\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" | head -n 1
  fi
}

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "   My FunPay Target Worker — Установка на VPS"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# ------------------------------------------------------------------
# Шаг 1/6: Проверка прав, системы и ресурсов
# ------------------------------------------------------------------
CURRENT_STEP="Шаг 1/6 — Проверка системы и ресурсов"
echo ""
echo "==> [1/6] Проверка прав, системы и ресурсов сервера..."

if [ "$(id -u)" -ne 0 ]; then
  fail_with_help \
    "Скрипт запущен не от имени root." \
    "  • Запустите команду с sudo или от root:
    curl -fsSL ${CONTROL_URL%/}/install.sh | sudo bash -s -- --code ВАШ_КОД"
fi

if ! command -v systemctl >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
  fail_with_help \
    "На этом сервере не работает systemd (возможно, контейнер без init/systemd)." \
    "  • Нужен полноценный VPS на Ubuntu 20.04+ / Debian 11+ (KVM) с поддержкой systemd."
fi

if ! command -v apt-get >/dev/null 2>&1; then
  fail_with_help \
    "Не найден пакетный менеджер apt-get (неподдерживаемый дистрибутив Linux)." \
    "  • Используйте Ubuntu 20.04 / 22.04 / 24.04 или Debian 11 / 12."
fi

FREE_DISK_MB=$(df -Pm / 2>/dev/null | awk 'NR==2 {print $4}' || echo 0)
if [ "${FREE_DISK_MB:-0}" -gt 0 ] && [ "${FREE_DISK_MB:-0}" -lt 600 ]; then
  fail_with_help \
    "Недостаточно свободного места на диске: доступно ${FREE_DISK_MB} МБ (нужно минимум 600 МБ)." \
    "  • Проверьте, чем занят диск: df -h
  • Очистите кэш пакетов и старые логи:
    apt-get clean && journalctl --vacuum-time=2d
  • После освобождения места повторите установку."
fi

AVAIL_MB=$(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)
SWAP_MB=$(awk '/SwapTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)
if [ "${AVAIL_MB:-0}" -gt 0 ] && [ "${AVAIL_MB:-0}" -lt 250 ] && [ "${SWAP_MB:-0}" -eq 0 ]; then
  echo "⚠️  Мало свободной RAM (${AVAIL_MB} МБ, Swap: 0 МБ)."
  echo "    Установка Python-пакетов может замедлиться или завершиться нехваткой памяти."
  echo "    Если упадёт с ошибкой памяти, создайте swap на 2 ГБ:"
  echo "    fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile"
else
  echo "✓ Ресурсы в норме: свободно RAM ${AVAIL_MB} МБ (Swap ${SWAP_MB} МБ), диск ${FREE_DISK_MB} МБ."
fi

# Предупреждение о NAT / сером IP (частая причина Network Error при подключении)
if command -v ip >/dev/null 2>&1; then
  ALL_V4=$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d'/' -f1 || true)
  HAS_PUBLIC_V4=0
  for ip_item in ${ALL_V4}; do
    if ! echo "${ip_item}" | grep -qE '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[0-1])\.|100\.(6[4-9]|[7-9][0-9]|1[0-2][0-9])\.)'; then
      HAS_PUBLIC_V4=1
    else
      NAT_LOCAL_IPS="${NAT_LOCAL_IPS} ${ip_item}"
    fi
  done
  if [ "${HAS_PUBLIC_V4}" -eq 0 ] && [ -n "${NAT_LOCAL_IPS}" ]; then
    HAS_NAT_WARNING=1
    echo "⚠️  На сетевом интерфейсе обнаружен серый IP за NAT:${NAT_LOCAL_IPS}"
    echo "    Если у тарифа VPS нет выделенного белого IPv4, после установки нужно"
    echo "    пробросить внешний порт на внутренний порт 8000 в панели хостинга."
  fi
fi

# ------------------------------------------------------------------
# Шаг 2/6: Строгая проверка кода установки (10 минут, одноразовый)
# ------------------------------------------------------------------
CURRENT_STEP="Шаг 2/6 — Проверка кода установки"
echo ""
echo "==> [2/6] Проверка кода установки на сервере управления..."

if [ -z "${INSTALL_CODE}" ] && [ -r /dev/tty ]; then
  read -r -p "Введите 6-значный код установки (из @target_funpaybot → /vps или приложения): " INSTALL_CODE </dev/tty || true
fi
INSTALL_CODE=$(echo "${INSTALL_CODE:-}" | tr -d '[:space:]' | tr '[:lower:]' '[:upper:]')

if [ -z "${INSTALL_CODE}" ]; then
  fail_with_help \
    "Не указан код установки." \
    "  • Получите актуальный 6-значный код в боте @target_funpaybot (команда /vps) или в ПК-приложении.
  • Запустите команду с флагом --code ВАШ_КОД (код действует 10 минут)."
fi

VAL_TMP=$(mktemp)
VAL_HTTP=$(curl -sS --connect-timeout 10 --max-time 20 -o "${VAL_TMP}" -w "%{http_code}" \
  -X POST "${CONTROL_URL%/}/api/vps/validate-code" \
  -H "Content-Type: application/json" \
  -d "{\"install_code\":\"${INSTALL_CODE}\"}" || echo "000")
VAL_BODY=$(cat "${VAL_TMP}" 2>/dev/null || true)
rm -f "${VAL_TMP}"

if [ "${VAL_HTTP}" = "000" ]; then
  fail_with_help \
    "Не удалось связаться с сервером управления (${CONTROL_URL})." \
    "  • Проверьте, работает ли интернет и DNS на VPS:
    curl -I ${CONTROL_URL%/}/health
  • Если curl не резолвит домен — проверьте /etc/resolv.conf (например, добавьте nameserver 1.1.1.1)."
elif [ "${VAL_HTTP}" -lt 200 ] || [ "${VAL_HTTP}" -ge 300 ]; then
  DETAIL_MSG=$(extract_json_field "${VAL_BODY}" "detail")
  fail_with_help \
    "${DETAIL_MSG:-Код установки «${INSTALL_CODE}» отклонён сервером (HTTP ${VAL_HTTP}).}" \
    "  • Одноразовый код установки действует ровно 10 минут.
  • Откройте @target_funpaybot (/vps) или ПК-приложение и получите НОВЫЙ код.
  • Повторите команду с новым кодом."
fi

REMAINING_SEC=$(extract_json_field "${VAL_BODY}" "expires_in")
if [ -n "${REMAINING_SEC}" ]; then
  echo "✓ Код ${INSTALL_CODE} подтверждён (действителен ещё ~$((REMAINING_SEC / 60)) мин $((REMAINING_SEC % 60)) сек)."
else
  echo "✓ Код ${INSTALL_CODE} подтверждён."
fi

# ------------------------------------------------------------------
# Шаг 3/6: Системные пакеты (Python 3, venv, curl, openssl, tar)
# ------------------------------------------------------------------
CURRENT_STEP="Шаг 3/6 — Подготовка системных пакетов"
echo ""
echo "==> [3/6] Проверка системных пакетов (Python 3, venv, curl, openssl, tar)..."

NEED_APT=0
MISSING_PKGS=""
for cmd in python3 curl openssl tar; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    NEED_APT=1
    MISSING_PKGS="${MISSING_PKGS} ${cmd}"
  fi
done
if ! python3 -m venv --help >/dev/null 2>&1; then
  NEED_APT=1
  MISSING_PKGS="${MISSING_PKGS} python3-venv"
fi

if [ "$NEED_APT" -eq 0 ]; then
  echo "✓ Все необходимые системные пакеты уже установлены — шаг apt-get пропущен."
else
  echo "  Требуется доустановить:${MISSING_PKGS}"
  LOCK_WAIT=0
  while fuser /var/lib/dpkg/lock-frontend /var/lib/apt/lists/lock /var/cache/apt/archives/lock >/dev/null 2>&1; do
    if [ "$LOCK_WAIT" -eq 0 ]; then
      echo "⏳ Ожидаем освобождения apt/dpkg (сейчас выполняется другое системное обновление)..."
    fi
    LOCK_WAIT=$((LOCK_WAIT + 5))
    if [ "$LOCK_WAIT" -ge 90 ]; then
      fail_with_help \
        "Пакетный менеджер apt/dpkg занят другим процессом более 90 секунд." \
        "  • Проверьте, какой процесс держит apt: ps aux | grep -E 'apt|dpkg|unattended'
  • Подождите завершения фонового обновления системы или перезапустите VPS и повторите команду."
    fi
    sleep 5
  done

  echo "  Обновление списка пакетов (apt-get update)..."
  if ! apt-get -o DPkg::Lock::Timeout=60 update; then
    fail_with_help \
      "Не удалось обновить списки пакетов (apt-get update)." \
      "  • Если прерывалось прошлое обновление, выполните: dpkg --configure -a
  • Проверьте интернет, DNS (/etc/resolv.conf) и место на диске (df -h)."
  fi

  echo "  Установка python3, python3-venv, python3-pip, curl, openssl, tar..."
  if ! DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=60 install -y python3 python3-venv python3-pip curl openssl tar; then
    fail_with_help \
      "Не удалось установить системные пакеты через apt-get." \
      "  • Выполните: dpkg --configure -a && apt-get -f install -y
  • Проверьте свободное место (df -h) и память (free -m)."
  fi
  echo "✓ Системные пакеты установлены."
fi

# ------------------------------------------------------------------
# Шаг 4/6: Загрузка и распаковка файлов Worker
# ------------------------------------------------------------------
CURRENT_STEP="Шаг 4/6 — Загрузка и распаковка файлов Worker"
echo ""
echo "==> [4/6] Скачивание и распаковка файлов Worker в ${INSTALL_DIR}..."
mkdir -p "${INSTALL_DIR}" "${INSTALL_DIR}/data" "${INSTALL_DIR}/plugins"

ARCHIVE_TMP="/tmp/funpay-target-worker.$$.tar.gz"
DL_HTTP=$(curl -sSL --connect-timeout 15 --max-time 120 -w "%{http_code}" \
  "${CONTROL_URL%/}/worker.tar.gz" -o "${ARCHIVE_TMP}" || echo "000")

if [ "${DL_HTTP}" != "200" ] || [ ! -s "${ARCHIVE_TMP}" ]; then
  rm -f "${ARCHIVE_TMP}"
  fail_with_help \
    "Не удалось скачать архив воркера с сервера (HTTP ${DL_HTTP})." \
    "  • Сервер управления может перезапускаться — подождите 30 секунд и повторите команду.
  • Проверьте доступность с VPS: curl -I ${CONTROL_URL%/}/worker.tar.gz"
fi

if ! tar -xzf "${ARCHIVE_TMP}" -C "${INSTALL_DIR}"; then
  rm -f "${ARCHIVE_TMP}"
  fail_with_help \
    "Ошибка распаковки архива ${ARCHIVE_TMP}." \
    "  • Проверьте свободное место на диске (df -h) и права записи в ${INSTALL_DIR}."
fi
rm -f "${ARCHIVE_TMP}"
echo "✓ Файлы Worker распакованы."

# ------------------------------------------------------------------
# Шаг 5/6: Python-окружение (.venv) и зависимости
# ------------------------------------------------------------------
CURRENT_STEP="Шаг 5/6 — Установка Python-зависимостей (.venv)"
echo ""
echo "==> [5/6] Подготовка Python-окружения (.venv) и библиотек из requirements.txt..."
cd "${INSTALL_DIR}"

if [ ! -d .venv ] || [ ! -x .venv/bin/pip ]; then
  echo "  Создание изолированного окружения .venv..."
  if ! python3 -m venv .venv; then
    fail_with_help \
      "Не удалось создать виртуальное окружение Python (.venv)." \
      "  • Доустановите пакет вручную: apt-get install -y python3-venv
  • И повторите установку."
  fi
fi

echo "  Обновление pip и установка библиотек (FastAPI, Uvicorn, aiohttp и др.)..."
if ! .venv/bin/pip install --upgrade pip -q; then
  fail_with_help \
    "Не удалось обновить pip внутри .venv." \
    "  • Проверьте сеть до pypi.org и память (free -m)."
fi

if ! .venv/bin/pip install -r requirements.txt -q; then
  fail_with_help \
    "Не удалось установить Python-зависимости из requirements.txt." \
    "  • Если процесс убило из-за нехватки RAM (OOM) — добавьте swap 2 ГБ:
    fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  • Проверьте свободное место (df -h) и доступ к PyPI: curl -I https://pypi.org"
fi
echo "✓ Зависимости Python готовы."

# ------------------------------------------------------------------
# Шаг 6/6: Регистрация VPS, настройка службы и проверка запуска
# ------------------------------------------------------------------
CURRENT_STEP="Шаг 6/6 — Регистрация VPS и запуск сервиса"
echo ""
echo "==> [6/6] Регистрация VPS по коду ${INSTALL_CODE} и запуск сервиса..."

SERVER_IP=$(curl -fsS --max-time 8 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')
OS_INFO=$(grep -E '^PRETTY_NAME=' /etc/os-release 2>/dev/null | cut -d'"' -f2 || uname -sr)

EXISTING_WORKER_TOKEN=""
if [ -f .env ]; then
  EXISTING_WORKER_TOKEN=$(grep -E '^WORKER_KEY=' .env | cut -d'=' -f2- | tr -d '[:space:]' || true)
fi

REG_PAYLOAD="{\"install_code\":\"${INSTALL_CODE}\",\"ip\":\"${SERVER_IP}\",\"port\":8000,\"os_info\":\"${OS_INFO}\"}"
if [ -n "${EXISTING_WORKER_TOKEN}" ]; then
  REG_PAYLOAD="{\"install_code\":\"${INSTALL_CODE}\",\"ip\":\"${SERVER_IP}\",\"port\":8000,\"os_info\":\"${OS_INFO}\",\"worker_token\":\"${EXISTING_WORKER_TOKEN}\"}"
fi

REG_TMP=$(mktemp)
REG_HTTP=$(curl -sS --connect-timeout 15 --max-time 25 -o "${REG_TMP}" -w "%{http_code}" \
  -X POST "${CONTROL_URL%/}/api/vps/register" \
  -H "Content-Type: application/json" \
  -d "${REG_PAYLOAD}" || echo "000")
REG_BODY=$(cat "${REG_TMP}" 2>/dev/null || true)
rm -f "${REG_TMP}"

if [ "${REG_HTTP}" = "000" ]; then
  fail_with_help \
    "Не удалось зарегистрировать VPS на сервере управления (нет ответа от ${CONTROL_URL})." \
    "  • Проверьте интернет с VPS и повторите команду с актуальным кодом."
elif [ "${REG_HTTP}" -lt 200 ] || [ "${REG_HTTP}" -ge 300 ]; then
  DETAIL_MSG=$(extract_json_field "${REG_BODY}" "detail")
  fail_with_help \
    "${DETAIL_MSG:-Сервер отклонил регистрацию по коду «${INSTALL_CODE}» (HTTP ${REG_HTTP}).}" \
    "  • Возможно, за время установки (10 минут) код успел истечь или был использован.
  • Пакеты и .venv уже установлены — просто получите новый код в @target_funpaybot (/vps)
    или в приложении и запустите команду заново (это займёт ~5 секунд)."
fi

WORKER_TOKEN=$(extract_json_field "${REG_BODY}" "worker_token")
if [ -z "${WORKER_TOKEN}" ]; then
  fail_with_help \
    "Сервер не вернул токен подключения (worker_token)." \
    "  • Получите новый код в боте/приложении и повторите установку."
fi
echo "✓ VPS зарегистрирован и привязан к аккаунту."

if [ ! -f .env ]; then
  SECRET_KEY=$(openssl rand -hex 32)
  cat > .env <<EOF
HOST=0.0.0.0
PORT=8000
SECRET_KEY=${SECRET_KEY}
WORKER_KEY=${WORKER_TOKEN}
JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=1440
EOF
  echo "✓ Конфигурация .env создана."
else
  # Обновляем WORKER_KEY только если он пустой или отличается от выданного сервером
  if grep -qE '^WORKER_KEY=' .env; then
    sed -i "s|^WORKER_KEY=.*|WORKER_KEY=${WORKER_TOKEN}|" .env
  else
    echo "WORKER_KEY=${WORKER_TOKEN}" >> .env
  fi
  echo "✓ Существующая конфигурация .env обновлена."
fi

echo "  Создание systemd-службы ${SERVICE_NAME}..."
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

# Останавливаем возможный старый контейнер на порту 8000 (тихо, без ошибки если Docker выключен)
if command -v docker >/dev/null 2>&1; then
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "funpay-worker"; then
    echo "  Освобождение порта 8000 (остановка старого контейнера funpay-worker)..."
    docker stop funpay-worker >/dev/null 2>&1 || true
  fi
fi

# Проверка: не занят ли порт 8000 посторонней программой
if command -v ss >/dev/null 2>&1; then
  PORT_BUSY=$(ss -tulpn 2>/dev/null | grep -E ':8000[[:space:]]' | grep -v "${INSTALL_DIR}" || true)
  if [ -n "${PORT_BUSY}" ] && ! systemctl is-active --quiet "${SERVICE_NAME}" 2>/dev/null; then
    echo "⚠️  Порт 8000 сейчас занят другим процессом:"
    echo "    ${PORT_BUSY}"
  fi
fi

if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  echo "  Открытие порта 8000/tcp в ufw..."
  ufw allow 8000/tcp >/dev/null 2>&1 || true
fi

echo "  Запуск службы ${SERVICE_NAME} и проверка /health..."
if ! systemctl daemon-reload || ! systemctl enable "${SERVICE_NAME}" >/dev/null 2>&1 || ! systemctl restart "${SERVICE_NAME}"; then
  fail_with_help \
    "Не удалось запустить systemd-сервис ${SERVICE_NAME}." \
    "  • Проверьте состояние службы: systemctl status ${SERVICE_NAME} --no-pager -l
  • Проверьте логи: journalctl -u ${SERVICE_NAME} -n 30 --no-pager"
fi

HEALTH_OK=0
for i in 1 2 3 4 5 6; do
  sleep 2
  if systemctl is-active --quiet "${SERVICE_NAME}" && curl -fsS --max-time 3 "http://127.0.0.1:8000/health" >/dev/null 2>&1; then
    HEALTH_OK=1
    break
  fi
done

if [ "${HEALTH_OK}" -ne 1 ]; then
  echo ""
  echo "Последние строки лога ${SERVICE_NAME}:"
  journalctl -u "${SERVICE_NAME}" -n 25 --no-pager 2>/dev/null || true
  fail_with_help \
    "Служба ${SERVICE_NAME} не смогла запуститься или не отвечает на порту 8000." \
    "  • Проверьте, не занят ли порт 8000 другим сервисом: ss -tulpn | grep 8000
  • Посмотрите полный лог ошибок: journalctl -u ${SERVICE_NAME} -n 50 --no-pager
  • Если ошибка связана с модулями Python — удалите .venv (rm -rf ${INSTALL_DIR}/.venv) и повторите установку."
fi

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "✅ My FunPay Target Worker успешно установлен и запущен!"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "   IP:     ${SERVER_IP}"
echo "   Порт:   8000"
echo "   Статус: http://127.0.0.1:8000/health — OK"
echo "   Токен:  ${WORKER_TOKEN}"
echo ""
if [ "${HAS_NAT_WARNING}" -eq 1 ]; then
  echo "   ⚠️ ВАЖНО (NAT): у сервера серый локальный IP (${NAT_LOCAL_IPS})."
  echo "   Чтобы ПК-приложение подключилось без ошибки Network Error,"
  echo "   пробросьте порт 8000 в панели хостинга или используйте VPS с белым IPv4."
  echo ""
fi
echo "   Подключение: вставьте IP и токен в приложение → Подключение Worker"
echo "   (если окно установки открыто — оно подключится автоматически)."
echo "   Логи работы: journalctl -u ${SERVICE_NAME} -f"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
