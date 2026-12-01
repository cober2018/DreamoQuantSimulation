## 修订记录

- **v1**，2026-12-01：初稿（`5216473`）。
- **v2**，2026-12-01：按总控审阅意见 e–j 和用户的四项决定修改。
  - **范围**：这一轮不做小程序 JSAPI 支付，总控已改派单范围。
  - **新增「已收款未开通」处理**：开通前检查账号状态；金额不符的订单也能退款。
  - **测试与门槛**：签名代码用官方文档的示例数据做测试向量，并定下打开付费开关前的门槛。
  - **微信验签**：只做「微信支付公钥」模式。
  - **退款**：按未使用天数比例计算，并给出定义。
  - **客服与发票**：客服写服务号加邮箱，服务号名称做成配置项；订单可标记「已开票」。
  - **订单记录**：长期保存。

## Context

- **会员数据**
  - `plans` 存套餐（角色、天数、价格、是否上架）。
  - `grant_membership` / `_grant_in_tx` 是统一的开通入口：同级顺延、升级从现在起算、写开通记录。
  - `membership_grants` 只追加不修改，每行都带 `days`、`expires_before`、`expires_after`。
- **网关**：单进程运行（不加 `--workers`，因为限流和防重放依赖进程内存），后台定时任务可以直接用进程内的 asyncio。
- **反向代理**：nginx 已经把 `/api/` 全部转给网关，回调地址放在 `/api/v1/pay/notify/...` 下，不需要改 nginx。
- **依赖**：现有依赖里没有能做 RSA 和 AES-GCM 的库，需要新增 `cryptography`。
- **分支顺序**：第一部分（`feat/zs-140-user-lifecycle`）先合并发布；本分支之后变基到新的 main 上。在那之前，只写不和第一部分冲突的代码：渠道适配、订单表、订单逻辑、测试。`routes.py`、`Account.tsx` 和协议文字等变基后再改。

## Goals / Non-Goals

**Goals**
- 用模拟渠道把下单、回调、重复回调、金额不符、已收款未开通、超时关单、迟到通知、退款全流程跑通，并有自动化测试。
- 支付宝（电脑网站、手机网站）和微信 Native 的适配代码写完：签名、验签、解密用官方文档的示例数据做测试向量；拿到商户参数后只改配置就能联调。
- 付费开关关闭时，线上行为和现在完全一样。

**Non-Goals**
- 不做充值、余额、积分、优惠券、自动续费、对账单下载。
- **不开具发票**：系统里只记「已开票」标记和备注，开票由运营在线下完成。
- **不做小程序支付（JSAPI）**：小程序还没上线，iOS 上的虚拟商品规则也可能让它用不上。小程序会员页显示「请到网页端购买」。渠道接口保留 `scene` 这个维度，以后要加时直接补。
- **不做微信 H5 支付**：手机浏览器只提供支付宝。
- **不做微信「平台证书」验签模式**：只做「微信支付公钥」模式。如果商户是平台证书模式，要另外开发。
- 不做多币种，只收人民币，金额以分为单位。

## Decisions

### 1. 数据表

```
orders(id, order_no UNIQUE, user_id, plan_id, plan_name, role, days, amount_cents,
       channel, scene, status, fulfillment, held_reason, refunded_cents DEFAULT 0, channel_trade_no, paid_cents,
       grant_id, created_at, expires_at, paid_at, closed_at, close_reason, last_query_at,
       invoiced_at, invoice_note)
payment_events(id, at, channel, kind, order_no, event_key, verified, outcome, body_sha256)
refunds(id, refund_no UNIQUE, order_id, amount_cents, deduct_days, reason, status,
        channel_refund_no, actor, created_at, finished_at, fail_reason, grant_id)
```

- **订单号**：`DK` 加北京时间 14 位时间戳，再加 8 位随机数，共 24 位。同时满足支付宝（≤64 位）和微信（6–32 位）的要求。
- **套餐快照**：`plan_name`、`role`、`days`、`amount_cents` 在下单时从 `plans` 表拷一份。之后改价、下架都不影响已有订单。
- **`paid_cents`**：渠道通知里的实付金额。正常情况下等于 `amount_cents`；金额不符时两者不同，退款以它为准。
- **不存付款人信息**：不存支付宝买家账号或微信 openid，只存渠道交易号。所以注销时不需要再清理付款人标识（第一部分提案的那一行可以视为「本来就没有」）。
- **回调原文不落库**：`payment_events` 只存原文的 sha256 和处理结果，用于排查问题和保证幂等。
- **保存期限**：按用户决定长期保存，不设自动清理。注销后，订单保留，`user_id` 指向墓碑账号，不再能对应到用户名或邮箱。

### 2. 订单状态和开通状态

订单有两个维度：资金状态 `status`，和开通状态 `fulfillment`。

```
status:      pending ──付款成功──▶ paid ──部分退款──▶ partially_refunded ──…──▶ refunded
                │                   ▲
                └─超时/取消─▶ closed ─┘（关单前已扣款，通知迟到）

fulfillment: NULL（未付款） → granted（已开通）
                            → held（已收款未开通：开通被拒、账号已停用或已注销、金额不符）
```

**置为已支付**：用一条 `UPDATE orders SET status='paid', paid_cents=?, … WHERE id=? AND status IN ('pending','closed')`，和开通放在同一个事务里（`BEGIN IMMEDIATE`）。影响行数为 0，说明订单已经处理过，直接返回成功，不再开通。这就是幂等。

**开通失败不回滚收款**（总控意见 e、g）。钱已经收了，订单必须记为已支付，否则渠道会一直重发通知。以下几种情况都记 `status='paid'`、`fulfillment='held'`，并写下原因：

| 情况 | 原因（`held_reason`，写进审计和订单） |
|---|---|
| 付款前，管理员给这个用户开了更高的等级，现有开通规则拒绝降级 | `downgrade_rejected` |
| 付款时账号已注销（`deleted_at` 不为空） | `account_deleted` |
| 付款时账号已被停用 | `account_disabled` |
| 通知里的金额 ≠ 订单金额 | `amount_mismatch` |

做法：
- 开通放在一个 SAVEPOINT 里。开通出错就只回滚开通，订单仍然记为已支付和 `held`。
- 迟到通知（订单已关闭后才到）同样先检查账号状态。
- 后台订单页把 `held` 的订单标红，可以直接发起原路退款（见第 7 节），也可以在核实后点「补开通」（重新调用开通函数，规则照旧）。

**商户号或 AppID 不符的通知**：说明这笔钱不在我们的商户号上（或者是伪造的）。不建订单状态，只记录事件和审计 `payment_mismatch_merchant`，告警写日志。我们没有那个商户的凭据，也就无法退款，交给人工处理。

### 3. 下单

`POST /api/v1/orders`，参数 `{plan_id, channel, scene}`，`scene` 取 `pc`、`wap` 或 `native`。

- **校验**
  - 付费开关已打开，所选渠道已启用，`scene` 是这个渠道支持的。
  - 套餐已上架，价格大于 0。
  - 账号正常（未停用、未注销）。
  - 所选套餐不能低于当前真实等级，否则返回 409，提示文字和后台开通的一样。
  - 小程序会话返回 403「请到网页端购买」。
- **复用订单**：同一用户、同一套餐、同一渠道和场景，如果已有未过期的待支付订单，直接返回它。
- **数量上限**：每个用户最多 5 笔待支付订单。
- **有效期**：15 分钟，同时作为 `time_expire` 传给渠道。
- **返回**：`{order_no, amount_cents, expires_at, pay}`，其中 `pay` 是下面两种之一：
  - `{type:'redirect', url}`：支付宝电脑网站、手机网站。
  - `{type:'qrcode', code_url}`：微信 Native。

### 4. 渠道适配接口

```python
class Channel(Protocol):
    name: str
    scenes: set[str]
    def create(self, order, scene, ctx) -> dict
    def parse_notify(self, headers, body) -> Notice          # 验签、解密；失败时抛 NotifyRejected
    def query(self, order) -> Notice | None
    def close(self, order) -> None
    def refund(self, order, refund) -> RefundResult          # success / pending / failed
    def query_refund(self, order, refund) -> RefundResult
    notify_ok: tuple[int, str, bytes]
```

| 渠道 | 下单 | 通知验签 | 查单、关单、退款 |
|---|---|---|---|
| `alipay` | `alipay.trade.page.pay`（电脑）、`alipay.trade.wap.pay`（手机），在服务端生成带 RSA2 签名的跳转 URL | 表单参数去掉 `sign`、`sign_type` 后按键名排序，用支付宝公钥验 RSA2；核对 `app_id`、`seller_id`、`total_amount`；`trade_status` 为 `TRADE_SUCCESS` 或 `TRADE_FINISHED` 才算支付成功 | `alipay.trade.query`、`.close`、`.refund`（同步返回结果）、`.fastpay.refund.query` |
| `wechat` | APIv3 `/v3/pay/transactions/native`，请求用商户私钥签名，应答用微信支付公钥验签 | 用微信支付公钥验 `Wechatpay-Signature`（`Wechatpay-Serial` 必须等于配置里的公钥 ID），时间戳在 5 分钟以内；用 APIv3 密钥做 AES-256-GCM 解密；核对 `mchid`、`appid`、`amount.total`；`trade_state` 为 `SUCCESS` | 按商户订单号查单、`/close`；`/v3/refund/domestic/refunds`（异步，另有退款通知） |
| `mock` | 本站 `/pay/mock?order=…` 页面，有「模拟支付成功」和「模拟金额不符」两个按钮 | 进程内随机密钥做 HMAC | 内存实现 |

- **出站请求**：用 httpx，超时 10 秒，不自动重试。失败时订单保持原状，等后台任务或用户刷新时再查。
- **金额换算**：支付宝金额是「元」的字符串，用 `Decimal` 精确换成分再比较，不用浮点。

### 4a. 测试向量和上线门槛（总控意见 h）

- **测试向量**：签名、验签、解密都用支付宝和微信官方文档里给出的示例数据（示例密钥、示例报文、期望的签名值）。
  - 文档里有的全部用上。
  - 文档没给完整向量的（比如只给了报文、没给对应的密钥），用本地生成的密钥对做「签名后验签」的往返测试，并在回执里逐项说明哪些用了官方向量、哪些是往返测试。
- **上线门槛**：打开付费开关之前必须完成下面两项，结果写进回执或运行手册，否则不能打开。
  1. **支付宝沙箱**：真实地下单、收到回调、发起退款，各至少一次，全程走真实的沙箱网关。
  2. **微信**：用真实商户号做一笔小额实付（比如 0.01 元的测试套餐），并原路退款。

### 5. 异步通知

路由：`POST /api/v1/pay/notify/{channel}`；微信退款通知走 `/api/v1/pay/notify/wechat-refund`。

处理顺序：
1. 渠道没有配置：返回 404。
2. 验签或解密失败：返回 4xx，记 `payment_events(verified=0)`，渠道会重发。
3. 订单不存在：记录事件，应答「已收到」，告警写日志。
4. 商户号或 AppID 不符：按第 2 节末尾处理，应答「已收到」。
5. 不是支付成功的通知（比如关闭通知）：只记录。
6. 支付成功：按第 2 节在一个事务里置为已支付；能开通就开通，不能开通就记 `held`。然后返回渠道要求的成功应答。

- **开关关闭时照常处理**：只要渠道配置还在，通知接口就工作。理由是关开关时可能还有在途订单，钱已经扣了。
- **浏览器跳转回来的参数一律不用**：支付结果页只调 `GET /orders/{no}`。

### 6. 超时关单和主动查单

- **后台任务**：每 60 秒跑一次。找出 `pending` 且已过期 1 分钟以上的订单：先向渠道查单，已支付就按第 5 节处理；否则向渠道关单，本地改为 `closed`。同时查一次处理中超过 1 分钟的退款。
- **用户主动查单**：`GET /orders/{no}` 遇到待支付订单时，最多每 5 秒向渠道查一次。
- **用户取消**：`POST /orders/{no}/cancel`，先向渠道关单，再改为本地关闭。

### 7. 退款：按未使用天数比例（用户已定 B）

**发起**：只有管理员能发起，`POST /admin/orders/{no}/refund {amount_cents, deduct_days, reason}`。
- 能退的订单：`paid` 或 `partially_refunded`，包括 `held` 的订单。
- 每次生成一个 `refund_no`，可以分多次退。
- 金额不超过 `paid_cents - refunded_cents`。

**建议值**：后台打开退款对话框时，系统算出建议金额和建议扣回天数，管理员都可以改。

**「未使用天数」的定义**

1. 一笔已开通订单对应一条开通记录 `g`。它在用户会员时间线上的区间是 `[g.expires_after − g.days, g.expires_after)`，加入的是用户**当前等级**的那条「会员链」。
2. **会员链**：从最近一次「新起一段」的开通（`expires_before` 为空，或者开通前的角色不同，比如升级）开始，之后所有同角色的开通记录，不论来源（付费、后台免费开通、邀请码）。
3. **先用先到期**：同级续期时时间是往后顺延的，所以链里先买的那笔先被用掉，最后一笔最后用。
4. **计算方法**：链上剩余时间 `R = 当前到期时间 − 现在`。从链里最新的一条开通开始往前分配 R，每条能分到的上限是它的 `days`，减去它已经因退款被扣回的天数。分到这笔订单那条开通上的时长，就是它的未使用时长。
5. **不在当前链上的订单**（比如后来升级了、或者会员已经过期），未使用天数为 0。
   - 例：先买 VIP、后来升级 SVIP 的那笔 VIP 订单，剩余时间在升级时已按现有规则作废，所以建议金额为 0。管理员认为应当补偿时可以手工填金额。
   - 这一点在退款条款里写明。
6. **`held` 订单**：从没开通过，未使用天数等于订单天数，建议全额退款，扣回天数为 0。

**取整**（取对用户有利的方向）
- 未使用天数：按秒算出后**向上取整**到整天，不足一天按一天算。
- 建议金额：`实付金额 × 未使用天数 ÷ 订单天数`，**向上取整**到分；同时不超过「实付金额 − 已退金额」。
- 订单天数已经全部用完时，建议金额为 0。
- 部分退款过的订单：这一笔能分到的上限已经扣掉了退过的天数（见第 4 步），建议金额再按「实付金额 − 已退金额」封顶。

**扣回会员时长**
- 默认扣回天数等于未使用天数，管理员可以改为 0 到订单天数之间的任意值。
- **退款成功后才扣**：从当前到期时间往前减；减到不晚于现在，就清除会员。
- 扣回写一条开通记录：`source='refund'`，`days` 和 `amount_cents` 为负数，`ref_id` 指向原开通记录。
- 退款失败时会员不动，记录原因，管理员可以再次发起。

**测试至少覆盖**
- 同级续期叠加多笔订单时，先用哪一笔；
- 升级订单；
- 天数已用完，建议金额为 0；
- 部分退过款的订单；
- `held` 订单；
- 被升级覆盖的低等级订单。

### 8. 接口

| 接口 | 鉴权 | 开关关闭时 |
|---|---|---|
| `GET /plans` | 登录 | 403（已有行为） |
| `POST /orders`、`GET /orders`、`GET /orders/{no}`、`POST /orders/{no}/cancel` | 签名 | 403 |
| `GET /pay/channels` | 登录 | 403 |
| `POST /pay/notify/{channel}`、`/pay/notify/wechat-refund` | 渠道签名 | 渠道已配置就正常处理 |
| `GET /admin/orders`、`GET /admin/orders/{no}`（含建议退款值）、`POST /admin/orders/{no}/sync`、`/refund`、`/fulfill`（补开通）、`/invoice`（已开票标记和备注） | 管理员 | 可用 |
| `/pay/mock/*` | 只在 `INSIGHT_PAY_CHANNELS` 含 `mock` 时挂载 | — |

**发票**：每笔订单在后台有一个「已开票」开关和备注（比如发票号码、抬头），开和关都写审计。

保留这个标记的理由：用户已经确定可以提供发票。开票在系统外完成，但没有这个标记，就容易对同一笔订单重复开票，或者对已经退款的订单开出票去。后台订单列表可以按「已开票」筛选。

### 9. 配置项（只有名字，值由用户在服务器上填）

| 变量 | 说明 |
|---|---|
| `INSIGHT_PAYMENT_ENABLED` | 已有。`=1` 才开放用户侧。**打开前必须过 4a 的上线门槛** |
| `INSIGHT_PAY_CHANNELS` | 启用的渠道，如 `alipay,wechat`。production 环境下不允许 `mock` |
| `INSIGHT_PAY_PUBLIC_BASE` | 回调和跳转用的站点地址，如 `https://dk.dreamotech.cn` |
| `INSIGHT_ALIPAY_APP_ID` / `INSIGHT_ALIPAY_SELLER_ID` | 支付宝 APPID、商户 PID |
| `INSIGHT_ALIPAY_PRIVATE_KEY_FILE` / `INSIGHT_ALIPAY_PUBLIC_KEY_FILE` | 应用私钥、支付宝公钥的文件路径（PEM） |
| `INSIGHT_ALIPAY_GATEWAY` | 默认是生产网关；联调时填沙箱网关 |
| `INSIGHT_WXPAY_MCHID` / `INSIGHT_WXPAY_APPID` | 商户号、关联的 AppID |
| `INSIGHT_WXPAY_CERT_SERIAL` / `INSIGHT_WXPAY_PRIVATE_KEY_FILE` | 商户 API 证书序列号、私钥文件路径 |
| `INSIGHT_WXPAY_APIV3_KEY_FILE` | APIv3 密钥文件路径 |
| `INSIGHT_WXPAY_PUBLIC_KEY_ID` / `INSIGHT_WXPAY_PUBLIC_KEY_FILE` | 微信支付公钥 ID、公钥文件路径 |
| `INSIGHT_SERVICE_WECHAT` | 微信服务号名称。没填时页面和协议里只显示邮箱。通过 `GET /api/v1/meta/site` 提供给页面，和公安备案号一样 |

- **启动校验**：启用了某个渠道，它的配置就必须齐全，文件存在，且权限不宽于 0640；否则拒绝启动。
- **日志**：报错信息里不出现任何密钥内容。

### 10. 协议文字草稿（按用户 12-01 的决定写；全部文字仍待用户最终确认）

**用户协议新增一节「会员购买与退款」**：

> 1. 会员按「会员套餐」页公示的价格和时长购买，以下单时的价格为准。支付成功后自动开通；同等级续期从原到期日顺延，升级从支付成功时起算，升级前的剩余时长不再保留。
> 2. 支付通过支付宝或微信支付完成。我们不接触、不保存你的银行卡号和支付账号。
> 3. 退款：你可以随时申请退款，按该笔订单未使用的天数比例退还（不足一天按一天计）。同等级连续购买多笔时，先购买的先使用。已因升级不再生效的订单，其剩余时长不计入未使用天数。退款原路退回，到账时间以支付渠道为准；退款成功后，对应的会员时长相应扣减。
> 4. 申请退款、开具发票或咨询订单问题，请通过微信服务号「{服务号名称}」或发邮件到 business@dreamotech.cn 联系我们。我们可以为已支付的订单开具发票。
> 5. 注销账号前请先处理退款；注销后剩余会员时长作废，不予退款。

（「{服务号名称}」在页面上取自配置项；没填时这一句只写邮箱。）

**用户协议第 4 节「免费试用」**：开放付费时，删去「也不提供任何付款入口」，改为「试用结束后按本协议『会员购买与退款』一节执行」。

**隐私政策**
- **第 1 条**：删去「本平台目前没有付款功能，不收集任何付款信息」，改为「付款在支付宝或微信支付完成，我们只保存订单号、套餐、金额、支付方式和支付渠道的交易号，不保存你的银行卡号和支付账号」。
  - 表格加一行：订单信息 | 购买会员时 | 开通会员、对账、退款、开具发票。
- **第 2 条**：加一行：订单与付款记录 | 长期保存。注销后保留，但不再对应到你的用户名或邮箱。
- **第 3 条**：表格加两行：
  - 支付宝（中国）网络技术有限公司 | 订单号、金额、商品名称 | 完成支付和退款
  - 财付通支付科技有限公司（微信支付） | 订单号、金额、商品名称 | 完成支付和退款

### 11. 联调前用户要准备的事（同步写进 `deploy/dk/PAYMENT-SETUP.md`）

**支付宝**
1. 杭州梦氧科技有限公司的企业支付宝账号。
2. 在开放平台创建「网页/移动应用」并提交上线。
3. 签约「电脑网站支付」「手机网站支付」。审核会看网站：dk.dreamotech.cn 要能访问，并能看到套餐和价格。
4. 接口加签方式选「公钥」模式。
   - 应用密钥对在服务器上生成，私钥不离开服务器。
   - 上传应用公钥，下载支付宝公钥。
5. 提供 APPID 和 PID。把两个密钥文件放到服务器上，填 §9 的配置项。
6. 联调先用支付宝沙箱：`INSIGHT_ALIPAY_GATEWAY` 填沙箱网关，沙箱的 APPID 和密钥另外配一套。
7. 回调地址每笔订单自带，不用在后台配置：
   - 异步通知：`https://dk.dreamotech.cn/api/v1/pay/notify/alipay`
   - 支付后跳回：`https://dk.dreamotech.cn/pay/result`

**微信支付**
1. 企业主体的微信支付商户号。
   - **入驻表单里「客服电话」是必填项。** 这个号码会显示在用户的微信支付交易记录里，用户可能会打过来。申请时要提供一个号码。
   - 这和协议里写不写电话是两件事：协议按用户决定不写电话。
2. 在产品中心开通「Native 支付」。
3. 关联一个 AppID（服务号或小程序的都可以），在商户平台发起，在对应后台确认。
4. 设置 APIv3 密钥。
5. 申请商户 API 证书，得到私钥文件和证书序列号。
6. 开通「微信支付公钥」，得到公钥文件和公钥 ID。
   - **如果商户平台显示的是「平台证书」模式（老商户），要先告诉我们**。那是另一套验签方式，需要补开发。
7. 填 §9 的配置项。回调地址每笔订单自带：
   - 支付通知：`https://dk.dreamotech.cn/api/v1/pay/notify/wechat`
   - 退款通知：`https://dk.dreamotech.cn/api/v1/pay/notify/wechat-refund`
8. Native 支付不需要配置「JSAPI 支付授权目录」。

**其他**
- 微信服务号名称：填 `INSIGHT_SERVICE_WECHAT`。
- 准备一个价格很低的测试套餐（不上架），用于第 4a 节的上线门槛测试。

## Risks / Trade-offs

- **签约类目**：支付宝或微信签约时，可能按网站内容归类，要求证券数据类的额外材料。要等用户申请时才知道结果，不影响开发。
- **单进程后台任务**：网关重启期间不关单，重启后下一轮会补上。订单晚几分钟关闭不影响资金。
- **自己实现签名和验签**：靠官方测试向量和 4a 的上线门槛来兜底。
- **被升级覆盖的低等级订单**：这类订单的建议退款金额为 0。这条写进了退款条款；管理员可以手工补偿。
- **新增依赖 `cryptography`**：有二进制 wheel，Ubuntu 上的 Python 3.11 有现成包。
