#!/usr/bin/env bash
# 支付宝沙箱门槛测试 · 第 1 步：建临时目录、生成沙箱用的应用密钥对、写配置模板。
# 用法：scripts/sandbox/alipay_sandbox/prepare.sh
# 产物都在新建的临时目录里（0700），测完由 teardown.sh 整个删除。不碰生产库，也不碰任何生产密钥。
set -euo pipefail
W=$(mktemp -d "${TMPDIR:-/tmp}/dk-alipay-sandbox.XXXXXX")
chmod 700 "$W"
umask 077
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$W/app_private_key.pem" 2>/dev/null
openssl pkey -in "$W/app_private_key.pem" -pubout -out "$W/app_public_key.pem"
cat > "$W/sandbox.env" <<'ENV'
# 由用户在沙箱控制台取得后填写；这个文件只在临时目录里，测完删除
SANDBOX_APP_ID=
SANDBOX_SELLER_ID=
# 沙箱网关：以沙箱控制台显示的为准
SANDBOX_GATEWAY=https://openapi-sandbox.dl.alipaydev.com/gateway.do
ENV
: > "$W/alipay_public_key.pem"
chmod 600 "$W"/*
echo "临时目录：$W"
echo
echo "接下来（用户在沙箱控制台操作）："
echo "1. 沙箱应用 → 接口加签方式选「自定义密钥 / 公钥」，上传下面这段应用公钥（去掉头尾行、合成一行即可）："
grep -v -- '-----' "$W/app_public_key.pem" | tr -d '\n'; echo
echo "2. 把沙箱「支付宝公钥」粘贴进 $W/alipay_public_key.pem（一行 base64 或 PEM 都可以）"
echo "3. 在 $W/sandbox.env 填 SANDBOX_APP_ID、SANDBOX_SELLER_ID，核对 SANDBOX_GATEWAY"
echo "4. 运行 preflight.sh $W"
