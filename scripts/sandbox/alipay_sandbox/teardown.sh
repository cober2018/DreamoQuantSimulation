#!/usr/bin/env bash
# 支付宝沙箱门槛测试 · 最后一步：停掉隧道、网关、前端，删除整个临时目录（库和沙箱密钥），确认没有残留。
# 用法：scripts/sandbox/alipay_sandbox/teardown.sh <临时目录>
# 删除前先运行 record.py 把记录导出到回执。
set -uo pipefail
W=${1:?用法: teardown.sh <临时目录>}
[[ "$W" == */dk-alipay-sandbox.* ]] || { echo "拒绝：$W 不是 prepare.sh 建的临时目录"; exit 1; }
if [[ -f "$W/pids" ]]; then
  while read -r name pid; do
    pkill -TERM -P "$pid" 2>/dev/null; kill "$pid" 2>/dev/null && echo "已停止 $name ($pid)"
  done < "$W/pids"
fi
sleep 2
rm -rf "$W" && echo "已删除 $W"
left=$(lsof -nP -iTCP:8090 -iTCP:5181 -sTCP:LISTEN 2>/dev/null; pgrep -fl "cloudflared tunnel" 2>/dev/null)
[[ -z "$left" ]] && echo "8090/5181 无监听，cloudflared 无残留" || { echo "仍有残留："; echo "$left"; exit 1; }
