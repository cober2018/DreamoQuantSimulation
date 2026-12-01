## Why

ZS-140 第二部分。用户要求「从注册到注销整个环节都要有，包括买会员」。

现在会员只能线下收款，再由管理员在后台开通。`membership_grants` 表里留了 `source='payment'` 这个来源，但代码里没有订单，没有支付渠道，也没有回调和退款。

这一单把在线购买会员开发到可以联调为止。线上保持付费开关 `INSIGHT_PAYMENT_ENABLED` 关闭。商户号和密钥由用户申请、填写，开发方不接触。

## What Changes

- **订单**
  - 下单、订单状态、15 分钟超时关单、「我的订单」、管理员订单列表。
  - 金额只取下单时服务端的套餐价格，并保存套餐快照；不接受前端传来的金额。
- **渠道适配层**
  - 一个统一接口，背后有三个实现：
    - 支付宝：电脑网站支付、手机网站支付。
    - 微信支付 APIv3：Native 扫码；小程序 JSAPI。
    - 模拟渠道：只用于开发和测试，生产环境配置不允许开启。
  - 商户参数全部走配置；私钥和密钥只通过文件路径读取，仓库里不出现任何真实值。
- **回调**
  - 收到异步通知时：先验签，再核对商户号或 AppID、订单号和金额，最后幂等处理（同一通知重复到达只开通一次）。
  - 浏览器跳回来的参数一律不当作支付成功的依据。支付结果页靠轮询订单状态，必要时由服务端向渠道主动查单。
- **自动开通**
  - 支付成功后，在同一个事务里把订单置为已支付，并调用现有的开通逻辑（`source='payment'`，记录实收金额和渠道）。
  - 续期和升级规则沿用现有规则：同级顺延，升级从现在算。
  - 下单时拒绝「买比当前等级低的套餐」。
- **退款**
  - 管理员在后台对已支付订单发起退款，原路退回。可以部分退款。
  - 会员时长按规则扣回（见 design.md 第 7 节），扣回本身也写一条开通记录。
- **用户侧**
  - 套餐页有购买按钮。
  - 电脑上：支付宝跳转支付，微信显示二维码。手机浏览器：支付宝。小程序：微信 JSAPI。
  - 新增支付结果页和「我的订单」。
- **协议文字**：补退款条款、客服联系方式、付款信息的收集与第三方。全部标「待用户确认」，草稿见 design.md 第 10 节。
- **开关**
  - 沿用 `INSIGHT_PAYMENT_ENABLED`。关闭时，用户侧看不到任何购买入口，下单、订单、支付相关接口返回 403。
  - 例外：已配置渠道的异步通知接口照常处理，防止开关在有在途订单时被关掉，导致已扣款却没开通。
- **不做**：充值、余额、积分、优惠券、自动续费、发票开具。
- **新增依赖**
  - 后端：`cryptography`，用于 RSA2 签名和验签、AES-256-GCM 解密。不用第三方支付 SDK。
  - 网页：`qrcode`，用于在浏览器里把微信 Native 的 `code_url` 画成二维码，不把支付链接发给任何外部服务。

## Capabilities

### New Capabilities
- `membership-orders`：订单、状态机、超时关单、我的订单、管理员订单列表。
- `payment-channels`：渠道适配接口，支付宝、微信、模拟三个实现，配置项。
- `payment-notify-and-fulfillment`：回调验签、核对、幂等、自动开通、主动查单。
- `payment-refunds`：后台退款、会员扣回、退款状态同步。

### Modified Capabilities
- `membership-plans-and-grants`：
  - 套餐页由「联系客服开通」改为「在线购买」。开通说明文字保留，作为没有可用渠道时的退路。
  - 开通记录新增来源 `refund`（负金额、负天数）。

## Impact

- **后端**
  - 新目录 `backend/insight_api/payments/`，含 `channels/`、`orders.py`、`routes.py`。
  - `access/store.py` 新增三张表：`orders`、`payment_events`、`refunds`。
  - `access/service.py` 抽出可在外部事务里调用的开通函数；`config.py` 新增支付配置项和启动校验；`main.py` 挂路由，加超时关单的后台任务。
  - `requirements.lock` 和 `pyproject.toml` 新增 `cryptography`。
- **网页**
  - `pages/Plans.tsx`：购买按钮。
  - 新页面：`pages/PayResult.tsx`、`pages/Orders.tsx`。
  - 后台新增「订单」页签。
  - `package.json` 新增 `qrcode`。
- **小程序**：`pages/mine/index.vue` 的套餐卡片加购买按钮（`uni.requestPayment`）。
- **协议**：`terms.ts`、`privacy.ts`，用户确认草稿后再改。
- **部署**：
  - `deploy/dk/insight.env.example` 增加支付配置项名称（没有值）。
  - 新增 `deploy/dk/PAYMENT-SETUP.md`：用户在联调前要准备的事项清单。
- **测试**：新增 `scripts/sandbox/2026-12-xx_verify_zs140_payment.py`，用模拟渠道覆盖全流程。支付宝和微信的签名和验签用本地生成的测试密钥对做「签名后再验签」的往返测试，不连真实网关。
