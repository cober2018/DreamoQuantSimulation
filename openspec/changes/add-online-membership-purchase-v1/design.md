## Context

- **会员数据**：`plans` 存套餐（角色、天数、价格、是否上架）；`grant_membership` 和 `_grant_in_tx` 是统一的开通入口，负责同级顺延、升级从现在算、开通记录；`membership_grants` 只追加，不修改。
- **网关进程**：单进程运行（systemd 里不加 `--workers`，因为限流和防重放依赖进程内存），所以后台定时任务可以直接用进程内的 asyncio 任务。
- **反向代理**：nginx 已经把 `/api/` 全部转给网关，回调地址放在 `/api/v1/pay/notify/...` 下，不需要改 nginx。
- **依赖**：现有依赖里没有能做 RSA 和 AES-GCM 的库，需要新增 `cryptography`。

## Goals / Non-Goals

**Goals**
- 用模拟渠道把下单、回调、重复回调、金额不符、超时关单、退款全流程跑通，并有自动化测试。
- 支付宝和微信的适配代码写完：签名、验签和解密有往返测试；拿到商户参数后只改配置就能联调。
- 付费开关关闭时，线上行为和现在完全一样。

**Non-Goals**
- 不做充值、余额、积分、优惠券、自动续费、发票开具、对账单下载。
- 不做微信 H5 支付（手机浏览器里拉起微信），手机浏览器只提供支付宝。
- 不做多币种，只收人民币，金额以分为单位。

## Decisions

### 1. 数据表

```
orders(id, order_no UNIQUE, user_id, plan_id, plan_name, role, days, amount_cents,
       channel, scene, status, refunded_cents DEFAULT 0, channel_trade_no,
       grant_id, created_at, expires_at, paid_at, closed_at, close_reason, last_query_at)
payment_events(id, at, channel, kind, order_no, event_key, verified, outcome, body_sha256)
refunds(id, refund_no UNIQUE, order_id, amount_cents, deduct_days, reason, status,
        channel_refund_no, actor, created_at, finished_at, fail_reason, grant_id)
```

- **订单号**：格式为 `DK` 加北京时间 14 位时间戳，再加 8 位随机数，共 24 位。同时满足支付宝（≤64 位）和微信（6–32 位）的要求。
- **套餐快照**：`plan_name`、`role`、`days`、`amount_cents` 在下单时从 `plans` 表拷贝。之后改价、下架都不影响已有订单。
- **不存付款人信息**：支付宝的买家账号、微信的 openid 都不存，只存渠道交易号。
- **回调原文不落库**：`payment_events` 只存原文的 sha256 和处理结果，用来排查问题和保证幂等。`event_key` 取值：微信用通知 id，支付宝用 `notify_id`。

### 2. 订单状态

```
pending ──支付成功──▶ paid ──退款成功(部分)──▶ partially_refunded ──…──▶ refunded
   │                    ▲
   └──超时/用户取消──▶ closed ──(关单前已付款的迟到通知)──┘
```

- **置为已支付**：用一条 `UPDATE orders SET status='paid' … WHERE id=? AND status IN ('pending','closed')` 完成，并且和开通放在同一个事务里（`BEGIN IMMEDIATE`）。
  - 影响行数为 0，说明订单已经处理过，直接返回成功，不再开通。这就是幂等。
- **迟到通知**：订单已经关闭后才收到「已支付」通知（说明关单前钱已经扣了），照样开通，审计里记 `late_payment`。

### 3. 下单

`POST /api/v1/orders`，参数 `{plan_id, channel, scene}`。

- **校验**
  - 付费开关已打开，所选渠道已启用。
  - 套餐已上架，且价格大于 0。
  - 账号正常。
  - 所选套餐不能低于当前真实等级，否则返回 409，提示文字和后台开通的一样。
  - `scene` 和客户端要匹配：小程序会话只能用 `jsapi`，并且账号必须绑定了微信。
- **复用订单**：同一用户、同一套餐、同一渠道和场景，如果已有未过期的待支付订单，就直接返回它，不新建。
- **数量上限**：每个用户最多 5 笔待支付订单。
- **有效期**：15 分钟，同时作为 `time_expire` 传给渠道，到点后渠道那边也不能再付。
- **返回内容**：`{order_no, amount_cents, expires_at, pay}`，其中 `pay` 是下面三种之一：
  - `{type:'redirect', url}`：支付宝电脑网站、手机网站。
  - `{type:'qrcode', code_url}`：微信 Native。
  - `{type:'jsapi', params}`：微信小程序。

### 4. 渠道适配接口

```python
class Channel(Protocol):
    name: str
    scenes: set[str]
    def create(self, order, scene, ctx) -> dict                    # 生成上面的 pay
    def parse_notify(self, headers, body) -> Notice                # 验签、解密；失败时抛 NotifyRejected
    def query(self, order) -> Notice | None                        # 主动查单
    def close(self, order) -> None
    def refund(self, order, refund) -> RefundResult                # 返回 success / pending / failed
    def query_refund(self, order, refund) -> RefundResult
    notify_ok: tuple[int, str, bytes]                              # 处理成功后给渠道的应答
```

`Notice` 包含：`order_no`、`channel_trade_no`、`amount_cents`、`merchant`（商户号或 AppID）、`paid`、`event_key`。

| 渠道 | 下单 | 通知验签 | 主动查单、关单、退款 |
|---|---|---|---|
| `alipay` | `alipay.trade.page.pay`（电脑）、`alipay.trade.wap.pay`（手机）。在服务端生成带 RSA2 签名的跳转 URL，不经过前端拼接 | 表单参数去掉 `sign`、`sign_type`，按键名排序后用支付宝公钥验 RSA2；再核对 `app_id`、`seller_id`、`total_amount`，`trade_status` 为 `TRADE_SUCCESS` 或 `TRADE_FINISHED` 才算支付成功 | `alipay.trade.query`、`.close`、`.refund`（同步返回结果）、`.fastpay.refund.query` |
| `wechat` | APIv3 `/v3/pay/transactions/native` 和 `/jsapi`，请求用商户私钥签名；JSAPI 还要再签一次 `paySign` 给小程序 | 用微信支付公钥验 `Wechatpay-Signature`，时间戳在 5 分钟以内；用 APIv3 密钥做 AES-256-GCM 解密；核对 `mchid`、`appid`、`amount.total`，`trade_state` 为 `SUCCESS` | `/v3/pay/transactions/out-trade-no/{no}`、`/close`；`/v3/refund/domestic/refunds`（异步，另有退款通知） |
| `mock` | 返回本站的 `/pay/mock?order=…` 页面，页面上有「模拟支付成功」「模拟金额不符」按钮 | 进程内随机密钥做 HMAC 签名 | 内存实现 |

- **出站请求**：都用 httpx，超时 10 秒，不自动重试。失败时订单保持原状，由后台任务或用户刷新再查。
- **金额换算**：支付宝金额是字符串形式的元，用 `Decimal` 精确换算成分后再比较，不用浮点。

### 5. 异步通知

路由：`POST /api/v1/pay/notify/{channel}`；微信退款另走 `/api/v1/pay/notify/wechat-refund`。

处理顺序：
1. 渠道未配置：返回 404。
2. `parse_notify` 验签或解密失败：返回 4xx，记一条 `payment_events(verified=0)`，渠道会重发。
3. 订单不存在、商户号或 AppID 不符、金额不符：记录事件，审计记 `payment_mismatch`，告警写日志，**不开通**。
   - 给渠道的应答是「已收到」，避免它反复重发。
   - 这类订单要人工处理，后台订单页会标红。
4. 未支付状态（比如关闭通知）：只记录。
5. 已支付：按第 2 节在一个事务里置为已支付并开通，然后返回渠道要求的成功应答。支付宝是纯文本 `success`；微信是 200 加空体。

- **开关关闭时通知照常处理**：只要渠道配置还在，通知接口就工作。理由是关开关的时候可能还有在途订单，钱已经扣了，必须能开通。
- **前端拿不到「成功」结论**：支付结果页只调 `GET /orders/{no}`。浏览器跳回来时 URL 上带的参数一律不用。

### 6. 超时关单和主动查单

- **后台任务**：网关进程内每 60 秒跑一次。找出 `pending` 且已过期 1 分钟以上的订单：
  - 先向渠道查一次：已支付就按第 5 节开通；
  - 否则向渠道关单，本地改为 `closed`（原因 `timeout`）。
  - 也顺带查一次处理中超过 1 分钟的退款。
- **用户主动查单**：`GET /orders/{no}` 遇到待支付订单时，最多每 5 秒向渠道查一次（用 `last_query_at` 节流）。用户在结果页点「我已支付」也走这条路。
- **用户取消**：`POST /orders/{no}/cancel`，先向渠道关单，再改为本地关闭。

### 7. 退款规则（待用户确认）

- 只能由管理员在后台发起：`POST /admin/orders/{no}/refund {amount_cents, deduct_days, reason}`。
- **金额**：大于 0，且不超过已付金额减去已退金额。可以分多次退，每次生成一个 `refund_no`。
- **会员扣回**：
  - 默认天数：全额退款扣整单天数；部分退款按退款金额占订单金额的比例，向上取整。管理员可以改成 0 到整单天数之间的任意值。
  - **退款成功后**才扣回：从用户当前的会员到期时间往前减。减完不晚于现在，就清除会员。
  - 扣回写一条开通记录：`source='refund'`，`days` 和 `amount_cents` 都为负数，`ref_id` 指向原开通记录，管理员可以在开通记录页看到。
- **退款失败**：记录失败原因，会员不动，管理员可以再次发起。
- **已知取舍**：用户买这笔订单时如果是从 VIP 升到 SVIP，退款后不会恢复升级前剩余的 VIP 时长。这种情况少见，由管理员用后台的免费开通手动补。
- 这一节对应协议里的退款条款，草稿见第 10 节。

### 8. 接口一览

| 接口 | 鉴权 | 开关关闭时 |
|---|---|---|
| `GET /plans` | 登录 | 403（已有行为） |
| `POST /orders` | 签名 | 403 |
| `GET /orders`、`GET /orders/{no}`、`POST /orders/{no}/cancel` | 签名 | 403 |
| `GET /pay/channels` | 登录 | 403；开关打开时返回可用渠道和场景，用于前端显示哪些按钮 |
| `POST /pay/notify/{channel}`、`/pay/notify/wechat-refund` | 渠道签名 | 渠道已配置就正常处理 |
| `GET /admin/orders`、`POST /admin/orders/{no}/sync`、`POST /admin/orders/{no}/refund` | 管理员 | 可用（要能处理在途订单和退款） |
| `/pay/mock/*` | 只在 `INSIGHT_PAY_CHANNELS` 含 `mock` 时挂载 | — |

`/auth/me` 的 `payment_enabled` 字段保持不变。前端所有购买入口都只看这个字段，和现在一样。

### 9. 配置项（只有名字，值由用户在服务器上填）

| 变量 | 说明 |
|---|---|
| `INSIGHT_PAYMENT_ENABLED` | 已有。`=1` 才开放用户侧 |
| `INSIGHT_PAY_CHANNELS` | 启用的渠道，逗号分隔：`alipay,wechat`。`mock` 在 production 环境下拒绝启动 |
| `INSIGHT_PAY_PUBLIC_BASE` | 回调和跳转用的站点地址，如 `https://dk.dreamotech.cn` |
| `INSIGHT_ALIPAY_APP_ID` / `INSIGHT_ALIPAY_SELLER_ID` | 支付宝应用 APPID、商户 PID |
| `INSIGHT_ALIPAY_PRIVATE_KEY_FILE` / `INSIGHT_ALIPAY_PUBLIC_KEY_FILE` | 应用私钥、支付宝公钥的文件路径（PEM） |
| `INSIGHT_ALIPAY_GATEWAY` | 默认生产网关；联调时可以填沙箱网关 |
| `INSIGHT_WXPAY_MCHID` / `INSIGHT_WXPAY_APPID` | 商户号；关联的 AppID（不填时用 `INSIGHT_WECHAT_APPID`） |
| `INSIGHT_WXPAY_CERT_SERIAL` / `INSIGHT_WXPAY_PRIVATE_KEY_FILE` | 商户 API 证书序列号、私钥文件路径 |
| `INSIGHT_WXPAY_APIV3_KEY_FILE` | APIv3 密钥文件路径 |
| `INSIGHT_WXPAY_PUBLIC_KEY_ID` / `INSIGHT_WXPAY_PUBLIC_KEY_FILE` | 微信支付公钥 ID、公钥文件路径 |

- **启动校验**：启用了某个渠道，它的各项配置就必须齐全，文件存在且其他用户不可读（权限不宽于 0640），否则拒绝启动。
- **日志**：报错信息里不出现任何密钥内容。
- **密钥文件位置**：建议放在 `/etc/dk-insight/pay/`，属主 `root:dk-insight`，权限 0640。

### 10. 协议文字草稿（全部待用户确认）

**用户协议新增一节「会员购买与退款」**：

> 1. 会员按「会员套餐」页公示的价格和时长购买，以下单时的价格为准。支付成功后自动开通；同等级续期从原到期日顺延，升级从支付成功时起算。
> 2. 支付通过支付宝或微信支付完成。我们不接触、不保存你的银行卡号和支付账号。
> 3. 退款：【待用户二选一】
>    A. 支付后 7 日内可申请全额退款；超过 7 日不予退款。
>    B. 按未使用天数比例退款。
>    退款原路退回，到账时间以支付渠道为准；退款成功后，对应的会员时长相应扣减。
> 4. 申请退款、开具发票或咨询订单问题，请联系客服：邮箱 business@dreamotech.cn【待补：客服电话或微信、服务时间】。【待用户确认：是否提供发票、提供哪种发票】
> 5. 注销账号前请先处理退款；注销后剩余会员时长作废，不予退款。

**用户协议第 4 节「免费试用」**：开放付费时，删去「也不提供任何付款入口」，改为「试用结束后按本协议『会员购买与退款』一节执行」。

**隐私政策**：
- 第 1 条：删去「本平台目前没有付款功能，不收集任何付款信息」，改为「付款在支付宝或微信支付完成，我们只保存订单号、套餐、金额、支付方式和支付渠道的交易号，不保存你的银行卡号和支付账号」。表格加一行：
  - 订单信息 | 购买会员时 | 开通会员、对账、退款
- 第 2 条：加一行「订单与付款记录 | 【待用户确认：按会计档案的保存要求】」。
- 第 3 条表格加两行：
  - 支付宝（中国）网络技术有限公司 | 订单号、金额、商品名称 | 完成支付和退款
  - 财付通支付科技有限公司（微信支付） | 订单号、金额、商品名称；小程序支付时还有你在本小程序的微信标识 | 完成支付和退款

### 11. 联调前用户要准备的事（同步写进 `deploy/dk/PAYMENT-SETUP.md`）

**支付宝**
1. 准备杭州梦氧科技有限公司的企业支付宝账号。
2. 在开放平台创建「网页/移动应用」，提交上线。
3. 签约「电脑网站支付」「手机网站支付」。签约审核会看网站：dk.dreamotech.cn 要能访问，并能看到套餐和价格。
4. 接口加签方式选「公钥」：
   - 在服务器上用支付宝密钥工具或 openssl 生成应用密钥对，私钥不离开服务器；
   - 上传应用公钥，下载支付宝公钥。
5. 提供 APPID、PID（商户号）。把两个密钥文件放到服务器上，填 §9 的配置项。
6. 回调地址不用在支付宝后台固定配置，每笔订单会带上：
   - 异步通知：`https://dk.dreamotech.cn/api/v1/pay/notify/alipay`
   - 支付后跳转：`https://dk.dreamotech.cn/pay/result`

**微信支付**
1. 准备企业主体的微信支付商户号。
2. 在产品中心开通「Native 支付」「JSAPI 支付」。
3. 关联 AppID：
   - 小程序 AppID 与商户号互相绑定，在商户平台发起，小程序后台确认。
   - 小程序的 AppID 现在还是占位值，要先换成正式的。
4. 设置 APIv3 密钥。
5. 申请商户 API 证书，得到私钥文件和证书序列号。
6. 开通「微信支付公钥」，得到公钥文件和公钥 ID。
7. 填 §9 的配置项。回调地址同样每笔订单自带：
   - 支付通知：`https://dk.dreamotech.cn/api/v1/pay/notify/wechat`
   - 退款通知：`https://dk.dreamotech.cn/api/v1/pay/notify/wechat-refund`
8. Native 支付和小程序支付都不需要配置「JSAPI 支付授权目录」，那个只用于公众号网页。

**用户还需要决定**
- 协议里的退款规则选 A 还是 B。
- 客服电话或微信。
- 是否提供发票。
- 订单记录保存多久。

## Risks / Trade-offs

- **小程序卖会员可能过不了审核。** 微信对小程序销售虚拟商品有专门规则，iOS 上通常不允许直接支付，可能要求接入「虚拟支付」。会员属于虚拟服务。
  - 小程序 JSAPI 的代码照做。
  - 能否上线，要等用户在小程序后台确认类目和规则；如果不行，小程序里只显示「请到网页端购买」。
- **支付宝或微信签约时可能按网站内容归类，要求额外的行业材料。** 本平台是证券数据统计类网站。这是签约审核的问题，不在代码范围内，要等用户申请时才知道结果。
- **单进程内的后台任务：** 网关重启期间不关单。重启后下一轮会补上，订单晚几分钟关闭不影响资金。
- **新增依赖 `cryptography`：** 有二进制 wheel，Ubuntu 和 Python 3.11 都有现成包。部署时 `pip install -r requirements.lock` 会多装这一个。
