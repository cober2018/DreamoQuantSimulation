# 在线购买会员：联调与开启（ZS-140 第二部分）

本文写给负责申请商户、填写配置的人。代码已经写完，并用模拟渠道测过全流程（`scripts/sandbox/2026-12-01_verify_zs140_payment.py`）。

**付费开关 `INSIGHT_PAYMENT_ENABLED` 线上保持关闭。** 打开之前，必须先通过第 4 节的上线门槛。

## 1. 要准备什么

### 支付宝
1. 杭州梦氧科技有限公司的企业支付宝账号。
2. 在开放平台创建「网页/移动应用」，并提交上线。
3. 签约「电脑网站支付」「手机网站支付」。签约审核会看网站：dk.dreamotech.cn 要能访问，并且能看到套餐和价格。
4. 接口加签方式选「公钥」模式。
   - 应用密钥对在服务器上生成，私钥不要离开服务器。
   - 上传应用公钥，然后下载支付宝公钥。
5. 记下 APPID，以及 PID（商户号，填到 `SELLER_ID`）。
6. 联调先用支付宝沙箱：沙箱的 APPID 和密钥另配一套，`INSIGHT_ALIPAY_GATEWAY` 填沙箱网关地址。

### 微信支付
1. 企业主体的微信支付商户号。
   - **入驻表单里「客服电话」是必填项。** 这个号码会显示在用户的交易记录里，用户可能会打过来，申请时需要提供一个。
   - 这和协议里写不写电话是两件事。协议按用户决定，不写电话。
2. 在产品中心开通「Native 支付」。
3. 关联一个 AppID（服务号或小程序都可以）：在商户平台发起，到对应的后台确认。
4. 设置 APIv3 密钥（32 个字符）。
5. 申请商户 API 证书，得到私钥文件 `apiclient_key.pem` 和证书序列号。
6. 开通「微信支付公钥」，得到公钥文件和公钥 ID（形如 `PUB_KEY_ID_…`）。
   - **如果商户平台只显示「平台证书」，没有「微信支付公钥」，请先告诉开发。** 那是另一套验签方式，本实现不支持，需要补开发。
7. Native 支付不需要配置「JSAPI 支付授权目录」。
8. 小程序支付这一轮不做。小程序里只提示用户到网页端购买。

### 其他
- 微信服务号的名称，作为客服渠道显示在页面和协议里。
- 一个价格很低、**不上架**的测试套餐，比如 0.01 元，用于第 4 节的实付测试。

## 2. 回调地址

不需要在支付宝或微信后台固定配置，每笔订单都会带上。

| 用途 | 地址 |
|---|---|
| 支付宝异步通知 | `https://dk.dreamotech.cn/api/v1/pay/notify/alipay` |
| 支付宝支付后跳回 | `https://dk.dreamotech.cn/pay/result?order=…` |
| 微信支付通知 | `https://dk.dreamotech.cn/api/v1/pay/notify/wechat` |
| 微信退款通知 | `https://dk.dreamotech.cn/api/v1/pay/notify/wechat-refund` |

nginx 已经把 `/api/` 转给网关，不需要改。

## 3. 在服务器上填配置（只写变量名，值由用户填）

密钥只放在文件里，env 里只写文件路径：

```bash
sudo install -d -o root -g dk-insight -m 0750 /etc/dk-insight/pay
# 把下面几个文件放进去，再设权限（不能宽于 0640，否则网关拒绝启动）
sudo chown root:dk-insight /etc/dk-insight/pay/*
sudo chmod 0640 /etc/dk-insight/pay/*
```

| 变量 | 内容 |
|---|---|
| `INSIGHT_PAY_CHANNELS` | `alipay,wechat`（只开其中一个也可以）。production 不允许 `mock` |
| `INSIGHT_PAY_PUBLIC_BASE` | `https://dk.dreamotech.cn` |
| `INSIGHT_ALIPAY_APP_ID` / `INSIGHT_ALIPAY_SELLER_ID` | APPID / PID |
| `INSIGHT_ALIPAY_PRIVATE_KEY_FILE` | 应用私钥 PEM 文件的路径（PKCS#8 或 PKCS#1 均可，带 BEGIN/END 行） |
| `INSIGHT_ALIPAY_PUBLIC_KEY_FILE` | 支付宝公钥 PEM 文件的路径 |
| `INSIGHT_ALIPAY_GATEWAY` | 不填就是生产网关；联调时填沙箱网关 |
| `INSIGHT_WXPAY_MCHID` / `INSIGHT_WXPAY_APPID` | 商户号 / 关联的 AppID |
| `INSIGHT_WXPAY_CERT_SERIAL` / `INSIGHT_WXPAY_PRIVATE_KEY_FILE` | 商户证书序列号 / `apiclient_key.pem` 的路径 |
| `INSIGHT_WXPAY_APIV3_KEY_FILE` | 存放 APIv3 密钥的文件路径（文件里只有这 32 个字符） |
| `INSIGHT_WXPAY_PUBLIC_KEY_ID` / `INSIGHT_WXPAY_PUBLIC_KEY_FILE` | 微信支付公钥 ID / 公钥文件路径 |
| `INSIGHT_SERVICE_WECHAT` | 服务号名称。不填时页面上只显示邮箱 |

- 填完后重启：`systemctl restart dk-insight-api`。
- 配置不全、文件不存在、权限过宽，网关都会拒绝启动。看 `journalctl -u dk-insight-api -n 50`，报错里只有变量名，没有任何值。
- **这一步仍然不设置 `INSIGHT_PAYMENT_ENABLED`。** 渠道配置好、开关关着的时候：
  - 用户看不到购买入口，下单接口返回 403；
  - 回调接口可以工作；
  - 管理员可以在后台「订单」页签查看订单。

## 4. 上线门槛（打开付费开关之前必须完成）

| 渠道 | 要做的事 | 记录 |
|---|---|---|
| 支付宝沙箱 | 用沙箱网关、沙箱 APPID 和密钥，真实地下单、收到异步通知、发起退款，各至少一次 | 订单号、后台订单页截图、`payment_events` 里的记录 |
| 微信支付 | 用真实商户号，对测试套餐做一笔小额实付，然后在后台原路退款 | 同上 |

门槛期间怎么下单：
- 开关打开时普通用户也能看到入口。
- 所以门槛测试要么在测试环境做，要么在生产低峰期临时打开开关、只用测试套餐，做完立即关上。具体用哪种，由发布负责人定。

门槛通过后，再走正式开启的流程：
1. 确认协议文字已按用户确认的版本更新：退款条款、客服、发票、隐私政策里的支付机构和订单保存期限。
2. 套餐上架。
3. 设置 `INSIGHT_PAYMENT_ENABLED=1`，重启网关。

## 5. 日常处理

后台「订单」页签可以：
- 按状态、用户名筛选订单。
- 只看**已收款未开通**的订单（标红）。可能的原因有四种：降级被拒、账号已注销、账号已停用、金额不符。处理方式：
  - 核实后点「补开通」；金额不符的订单不能补开通。
  - 或者直接原路退款。
- 退款：对话框会给出建议金额，算法是 实付 × 未使用天数 ÷ 订单天数，向上取整；扣回的天数默认等于未使用天数。两个值都可以改。退款成功后才扣回会员时长。
- 已开票：标记，并写备注（发票号码、抬头）。开票本身在系统外完成。
- 「向渠道查询」：用户说付了款但订单还是待支付时，用它主动查单。

另外：
- 网关进程每 60 秒做一次超时关单（关单前先查单），并同步处理中的退款。
- 订单记录长期保存，不会自动清理。
