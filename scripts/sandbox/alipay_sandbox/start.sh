#!/usr/bin/env bash
# 支付宝沙箱门槛测试 · 第 3 步：开隧道（只转发网关 8090）、起临时网关和本机前端。
# 用法：scripts/sandbox/alipay_sandbox/start.sh <临时目录>          正式跑：开 cloudflared 快速隧道
#       scripts/sandbox/alipay_sandbox/start.sh <临时目录> --local  演练：不开隧道，回调地址用本机（收不到通知）
# 进程号记在 <临时目录>/pids，日志在 <临时目录>/*.log；结束用 teardown.sh。
set -euo pipefail
W=${1:?用法: start.sh <临时目录> [--local]}
MODE=${2:-tunnel}
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
"$(dirname "$0")/preflight.sh" "$W" >/dev/null || { echo "preflight 不通过，先运行 preflight.sh $W 查看"; exit 1; }
set -a; source "$W/sandbox.env"; set +a
: > "$W/pids"
if [[ "$MODE" == "--local" ]]; then
  BASE=http://127.0.0.1:8090
else
  cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8090 < /dev/null > "$W/cloudflared.log" 2>&1 &
  echo "cloudflared $!" >> "$W/pids"
  for _ in $(seq 60); do
    BASE=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$W/cloudflared.log" | head -1 || true)
    [[ -n "$BASE" ]] && break; sleep 1
  done
  [[ -n "${BASE:-}" ]] || { echo "60 秒内没拿到隧道地址，见 $W/cloudflared.log；运行 teardown.sh 清理"; exit 1; }
fi
ADMIN_PW="Sbx-$(openssl rand -hex 12)"
(
  cd "$ROOT/backend"
  env -i PATH="$PATH" HOME="$HOME" \
    INSIGHT_ENV=test INSIGHT_DATA_MODE=fixture \
    INSIGHT_DB_PATH="$W/paytest.sqlite3" \
    INSIGHT_JWT_SECRET="$(openssl rand -hex 32)" \
    INSIGHT_BOOTSTRAP_ADMIN_USER=sbxadmin INSIGHT_BOOTSTRAP_ADMIN_PASSWORD="$ADMIN_PW" \
    INSIGHT_PAYMENT_ENABLED=1 INSIGHT_PAY_CHANNELS=alipay INSIGHT_PAY_PUBLIC_BASE="$BASE" \
    INSIGHT_ALIPAY_APP_ID="$SANDBOX_APP_ID" INSIGHT_ALIPAY_SELLER_ID="$SANDBOX_SELLER_ID" \
    INSIGHT_ALIPAY_GATEWAY="$SANDBOX_GATEWAY" \
    INSIGHT_ALIPAY_PRIVATE_KEY_FILE="$W/app_private_key.pem" INSIGHT_ALIPAY_PUBLIC_KEY_FILE="$W/alipay_public_key.pem" \
    .venv/bin/uvicorn insight_api.main:app --host 127.0.0.1 --port 8090 < /dev/null > "$W/gateway.log" 2>&1 &
  echo "gateway $!" >> "$W/pids"
)
for _ in $(seq 30); do curl -sf http://127.0.0.1:8090/api/v1/health >/dev/null && break; sleep 1; done
curl -sf http://127.0.0.1:8090/api/v1/health >/dev/null || { echo "网关没起来，见 $W/gateway.log；运行 teardown.sh 清理"; exit 1; }
(
  cd "$ROOT/web"
  INSIGHT_API_TARGET=http://127.0.0.1:8090 node_modules/.bin/vite --port 5181 --strictPort --host 127.0.0.1 \
    < /dev/null > "$W/web.log" 2>&1 &
  echo "web $!" >> "$W/pids"
)
for _ in $(seq 30); do curl -sf -o /dev/null http://127.0.0.1:5181/ && break; sleep 1; done
date '+%F %T' > "$W/started_at"
echo "隧道地址（回调基址）：$BASE"
echo "本机操作页面：http://127.0.0.1:5181   （只在本机浏览器打开）"
echo "临时管理员：sbxadmin / $ADMIN_PW   （首次登录按提示改密码）"
echo "支付宝异步通知：$BASE/api/v1/pay/notify/alipay"
echo "结束：scripts/sandbox/alipay_sandbox/teardown.sh $W"
