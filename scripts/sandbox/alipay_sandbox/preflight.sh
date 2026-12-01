#!/usr/bin/env bash
# 支付宝沙箱门槛测试 · 第 2 步：开隧道前逐项检查（PAYMENT-SETUP.md §4.1 执行前检查清单中能由机器检查的部分）。
# 用法：scripts/sandbox/alipay_sandbox/preflight.sh <临时目录>
set -uo pipefail
W=${1:?用法: preflight.sh <临时目录>}
fail=0
ok()  { echo "  [OK] $1"; }
bad() { echo "  [不通过] $1"; fail=1; }
perm() { stat -f '%Lp' "$1" 2>/dev/null || stat -c '%a' "$1"; }
echo "检查 $W"
[[ "$W" == */dk-alipay-sandbox.* && -d "$W" ]] && ok "是 prepare.sh 新建的临时目录" || bad "不是 prepare.sh 新建的临时目录"
[[ "$(perm "$W")" == 700 ]] && ok "目录权限 0700" || bad "目录权限应为 0700"
[[ ! -e "$W/paytest.sqlite3" ]] && ok "临时库还不存在（启动时新建空库，不是任何真实数据的拷贝）" || bad "临时库已存在：请换一个新的临时目录"
set -a; source "$W/sandbox.env"; set +a
[[ -n "${SANDBOX_APP_ID:-}" ]] && ok "已填沙箱 APPID" || bad "sandbox.env 缺 SANDBOX_APP_ID"
[[ "${SANDBOX_SELLER_ID:-}" =~ ^2088[0-9]{12}$ ]] && ok "沙箱 PID 格式正确" || bad "SANDBOX_SELLER_ID 应为 2088 开头 16 位数字"
[[ "${SANDBOX_GATEWAY:-}" == *sandbox* && "${SANDBOX_GATEWAY:-}" != *openapi.alipay.com* ]] && ok "网关是沙箱网关" || bad "SANDBOX_GATEWAY 必须是沙箱网关"
for f in app_private_key.pem alipay_public_key.pem; do
  [[ -s "$W/$f" ]] && ok "$f 已就位" || bad "$f 为空"
  [[ "$(perm "$W/$f")" == 600 ]] && ok "$f 权限 0600" || bad "$f 权限应为 0600"
done
for port in 8090 5181; do
  lsof -nP -iTCP:$port -sTCP:LISTEN >/dev/null 2>&1 && bad "端口 $port 已被占用" || ok "端口 $port 空闲"
done
command -v cloudflared >/dev/null && ok "cloudflared 已安装" || bad "未安装 cloudflared"
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
[[ -x "$ROOT/backend/.venv/bin/uvicorn" ]] && ok "后端 venv 可用" || bad "缺 $ROOT/backend/.venv"
"$ROOT/backend/.venv/bin/python" -c "import cryptography" 2>/dev/null && ok "venv 里有 cryptography" || bad "venv 缺 cryptography"
[[ -d "$ROOT/web/node_modules" ]] && ok "web/node_modules 可用" || bad "缺 web/node_modules"
echo
echo "需要人工确认（总控逐项打勾）："
echo "  [ ] 用户已提供沙箱应用，并同意这次用 cloudflared 快速隧道临时暴露本机 8090 端口"
echo "  [ ] 有人全程盯着，预计一小时内跑完；超时先拆除"
exit $fail
