## Context

- 用户库是单个 SQLite 文件（`access/store.py`），线上有 19 张表。
- 引用 `users.id` 的表：`refresh_tokens`、`redemptions`、`membership_grants`、`mcp_tokens`、`mcp_call_log`、`upstream_route_log`、`end_user_refs`，以及第二部分将要加的订单表。
- 以下几处会写用户名、邮箱或 IP：
  - `audit_log`：`actor` 和 `target` 存用户名（`register_code_sent` 这条存的是邮箱），另有 `ip` 字段。
  - `login_attempts`：`key` 是「用户名|IP」。
  - `redeem_attempts`：`key` 是 `u:<id>` 或 `ip:<IP>`。
- 数据库备份：腾讯云本机每天一份，保留 14 份；personsever 上的 PostgreSQL 每天整份替换。
- 发信：`SmtpMailer` 现在只在 `INSIGHT_EMAIL_VERIFY=1` 时才建。线上已开启，因此 SMTP 四项配置已经齐全；这是按配置校验规则推出来的，没有读配置值。

## Goals / Non-Goals

**Goals**
- 用户自己能注销；管理员能删除用户。
- 注销后做到隐私政策承诺的事：去掉用户名、邮箱、微信和匿名编号的对应关系，会话和 MCP 令牌全部失效。
- 已绑邮箱的用户能自己找回密码；所有用户都能绑定或更换邮箱。

**Non-Goals**
- 不做注销冷静期，也不做注销后恢复。
- 不做手机号、短信。
- 不改注册流程。
- 不做数据导出。

## Decisions

### 1. 注销后保留一行「墓碑」，不物理删除

`membership_grants`、`redemptions` 和将来的订单要留着记账。如果把用户行物理删掉，后台开通记录的列表和合计（`list_grants` 用 JOIN users 查）就会少掉这些行。

所以账号行保留，只改成：

| 字段 | 改成 |
|---|---|
| `username` | `deleted#<id>`（`#` 不在用户名允许的字符里，不会和真实用户冲突；原用户名可以被重新注册） |
| `email` | NULL |
| `wechat_openid` | NULL |
| `password_hash` | 一个随机值的哈希（任何密码都登不上） |
| `disabled` | 1 |
| `token_version` | 加 1 |
| `member_role`、`member_expires_at` | NULL |
| `deleted_at` | 当前时间 |

`terms_accepted_at`、`created_at` 保留，作为签署记录。

### 2. 各表的处理（自助注销和管理员删除做法相同，在一个事务里完成）

| 表 | 处理 | 理由 |
|---|---|---|
| `users` | 按上表改成墓碑 | 记账要能关联 |
| `refresh_tokens` | 删除该用户全部 | 会话失效 |
| `mcp_tokens` | 删除该用户全部 | MCP 令牌失效 |
| `end_user_refs` | 删除 | 匿名编号和账号脱钩，隐私政策的承诺 |
| `email_codes` | 删除该邮箱的 | 不留邮箱 |
| `login_attempts` | 删除 `用户名|%` | 不留用户名 |
| `redeem_attempts` | 删除 `u:<id>` | — |
| `membership_grants` | 保留 | 记账；本身没有用户名 |
| `redemptions` | 保留，`ip` 置空 | 记账；去掉 IP |
| `audit_log` | 保留；`actor` 或 `target` 等于原用户名、原邮箱、或 `str(id)` 的，改成 `deleted#<id>`；这些行的 `ip` 置空 | 安全审计要保留，但不能再指向本人 |
| `upstream_route_log`、`mcp_call_log` | 保留，到期按 180 天删 | 只有 `user_id` 和匿名编号，没有用户名或 IP；对应关系删掉后无法再关联到本人 |
| 订单（第二部分） | 保留；渠道返回的付款人标识（支付宝买家 ID、微信 openid）置空 | 记账 |

另外写一条审计，`action=account_delete`，`target=deleted#<id>`，`detail` 写明是本人注销还是管理员删除，以及删除原因。不写原用户名。

**备份**：14 天内会自然轮换掉。personsever 的 PostgreSQL 每天整份替换，第二天就没有了。隐私政策里写「残留在各自保存期限届满后删除」，这已经能覆盖。

### 3. 确认方式

| 入口 | 确认方式 |
|---|---|
| 网页自助注销 | 当前密码，加输入「注销」两字。密码错误计入登录失败锁定（复用 `_check_lockout`） |
| 小程序自助注销 | 新的 `wx.login` code，换到的 openid 必须等于当前账号的绑定 |
| 管理员删除 | 输入对方用户名，加原因（必填，最多 200 字）。不能删除自己，不能删除 `base_role=admin` 的账号 |

注销前若有未支付的订单（第二部分），一并关闭。

### 4. 验证码按用途区分

- 现有 `email_codes` 表以邮箱为主键，不改表。
- 哈希改为 `sha256(用途|邮箱|验证码)`，用途有三种：`register`、`bind`、`reset`。这样注册验证码不能拿去重置密码。
- 「60 秒间隔、10 分钟有效、错 5 次作废、全站每日上限」这几条规则抽成一个函数，三种用途共用。
- 旧的 `register` 验证码哈希没有前缀，上线那一刻在途的验证码会失效（最多 10 分钟），重新获取即可。

### 5. 接口

| 方法和路径 | 鉴权 | 说明 |
|---|---|---|
| `GET /auth/me` | 已有 | 新增字段：`email`（打码，例如 `ab***@qq.com`）、`email_bound`、`mail_available` |
| `POST /account/email/code` | 签名 | `{email}`；该邮箱已被别的账号占用返回 409 |
| `POST /account/email` | 签名 | `{email, code, password}`；绑定或更换；有旧邮箱时发一封通知到旧邮箱 |
| `POST /auth/password/forgot` | 无 | `{email}`；校验来源；按 IP 每小时最多 10 次；无论邮箱有没有绑定都返回 `{sent: true}` |
| `POST /auth/password/reset` | 无 | `{email, code, new_password}`；改密码，`token_version` 加 1，吊销全部会话，清掉登录失败锁定 |
| `POST /account/delete` | 签名 | 网页：`{password, confirm: "注销"}`；小程序：`{wx_code, confirm: "注销"}` |
| `DELETE /admin/users/{id}` | 管理员 | `{confirm_username, reason}` |

- 后台用户列表默认不显示已注销的账号，新增 `has_email` 字段。
- 没有配置 SMTP 时，三个发信接口返回 404，找回页显示人工方式。

### 6. 隐私政策第 5 条改写草稿（待用户确认，确认前不改）

现文：

> 你可以在「我的账号」查看账号信息、修改密码。
> 查阅、更正其他信息，或注销账号，请用注册邮箱发邮件到 business@dreamotech.cn。我们核实身份后在 15 个工作日内处理。
> 注销后，我们停用账号并删除你的邮箱、用户名和匿名编号的对应关系；日志和备份中的残留在各自保存期限届满后删除。

改为：

> 你可以在「我的账号」查看账号信息、修改密码、绑定或更换邮箱；绑定了邮箱的，忘记密码时可以在登录页自助重置。
> 你可以在「我的账号」自助注销账号（网页需再次输入密码，小程序需微信确认）；也可以用注册邮箱发邮件到 business@dreamotech.cn，我们核实身份后在 15 个工作日内处理。查阅、更正其他信息，也请发邮件。
> 注销立即生效，不可恢复，剩余会员时长随之作废。注销后，账号无法再登录，所有登录状态和大模型客户端令牌失效；我们删除你的用户名、邮箱、微信绑定和匿名编号的对应关系，以及安全记录中的 IP 地址。开通记录因记账需要保留，但不再对应到你的用户名或邮箱。日志和备份中的残留在各自保存期限届满后删除。

第 1 条表格「邮箱」一行的「什么时候收集」：「注册时」改为「注册或绑定时」。

## Risks / Trade-offs

- **注销不可恢复，误操作也恢复不了。** 用双重确认降低风险；管理员可以在 14 天内从备份查到原始记录，但不做恢复功能。
- **剩余会员时长作废不退款。** 第二部分上线后，这和退款规则有关：已付费的用户应先申请退款再注销。这条写进协议草稿，待用户确认。
- **找回密码接口的响应时间可能暴露邮箱是否存在。** 实际发信时会多出 SMTP 往返时间。量级很小，接受；按 IP 的频率限制兜底。
- **审计记录里早于本次改动的自由文本**（比如开通记录的 `note`）可能写了用户名，不做模糊匹配清洗，只按完全相等替换。
