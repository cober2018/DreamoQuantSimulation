# MB-001 会员总览导出接口：上线步骤（草稿）

> 状态：2026-12-07 上线（用户批准）。nginx 配置已落到 `nginx/dk-memberhub-tailscale.conf` 和 `nginx/dk.dreamotech.cn.conf`；腾讯云 Tailscale 地址 100.83.66.39。
> 接口约定：DreamoMemberHub 仓库 `docs/export-api.md` 第 1–5 节。代码：`backend/insight_api/memberhub_export.py`。

## 1. 接口和防线

| 接口 | 说明 |
|---|---|
| `GET /api/v1/internal/memberhub/v1/members?limit=&cursor=` | 名单，按 users.id 升序游标分页，limit 默认 500、最大 1000；注销墓碑不出现 |
| `GET /api/v1/internal/memberhub/v1/members/{id}/detail` | 近 90 天登录记录（最多 200 条，IP 只到前两段）、会员变动；`devices` 恒为 `[]` |

三道防线，任何一道单独都能挡住公网：
1. **公网 server 块**对 `/api/v1/internal/` 直接 `return 404`，并把入口标记头清空（见 §3）。
2. **网关**：`/api/v1/internal/` 下的请求，没有 `X-Insight-Entry: memberhub-tailscale`、或带了 `X-Forwarded-Proto`（公网块会设），一律 404，和不存在的路径一样。即使 nginx 还没改，公网也拿不到（公网块会带 `X-Forwarded-Proto`）。
3. **令牌**：只存 sha256（`MEMBERHUB_EXPORT_TOKEN_SHA256`）。没配 → 503 `export_off`；不对 → 401；同一来源一分钟失败满 5 次 → 429。
4. **Tailscale server 块**只 `allow 100.96.107.53`（personsever），其余 `deny`。

## 2. 新增 Tailscale server 块（草稿，未部署）

文件建议：`/etc/nginx/conf.d/dk-memberhub-tailscale.conf`。`<腾讯云 Tailscale 地址>` 上线时在服务器上用 `tailscale ip -4` 查，填进去。

```nginx
# MB-001：只给 personsever 上的会员总览后台用。只听 Tailscale 地址，不听公网网卡。
# 注意：nginx 启动时这个地址必须已存在（tailscaled 先于 nginx 启动），否则 nginx 起不来。
#       如果顺序无法保证，可设 sysctl net.ipv4.ip_nonlocal_bind=1，或改成 listen 80 + 下面的 allow/deny（不推荐）。
server {
    listen <腾讯云 Tailscale 地址>:80;
    server_name _;
    server_tokens off;
    client_max_body_size 1k;      # 只有 GET

    allow 100.96.107.53;          # personsever
    deny all;

    location ^~ /api/v1/internal/memberhub/ {
        limit_except GET { deny all; }
        proxy_pass http://127.0.0.1:8090;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;      # 网关按它算失败次数（--forwarded-allow-ips=127.0.0.1）
        proxy_set_header X-Insight-Entry memberhub-tailscale;
        # 不设 X-Forwarded-Proto：网关见到它就当公网请求，回 404
        proxy_read_timeout 30s;
        add_header Cache-Control "no-store" always;
    }
    location / { return 404; }
}
```

## 3. 公网 conf 的改动（草稿，未改 `nginx/dk.dreamotech.cn.conf`）

在 443 server 块里、`location /api/` 之前加：

```nginx
    # MB-001：内部接口不走公网
    location ^~ /api/v1/internal/ { return 404; }
```

并在 `location /api/` 和 `location = /mcp` 里各加一行，清掉客户端自己带的入口标记（值为空时 nginx 不转发这个头）：

```nginx
        proxy_set_header X-Insight-Entry "";
```

## 4. 令牌

1. 用户在 personsever 生成令牌（32 字节随机数，`mhx_` + base64url），只写进 MemberHub 的 env 文件。
2. 用户在 personsever 算 sha256（例：`printf %s "$TOKEN" | sha256sum`），把**哈希**交给知数星耀发布窗口。
3. 发布窗口经用户批准后，在 `/etc/dk-insight/insight.env` 加一行 `MEMBERHUB_EXPORT_TOKEN_SHA256=<哈希>`，重启 dk-insight-api。
   格式不对（不是 64 位十六进制、超过两个）网关启动即报错，报错信息不含值。
4. 轮换：先写成 `新哈希,旧哈希` 重启，MemberHub 换新令牌后再删掉旧哈希重启。

## 5. 数据库变化（启动时自动做）

- `users.last_login_at`：新列。第一次启动时回填一次 = max(该用户名 `audit_log` 里 `login` 的时间（不分大小写）, 该用户 `refresh_tokens.created_at`)；墓碑不回填。
  之后密码登录、微信登录成功时写；刷新会话不写。微信登录今后每次也记一条 `audit_log` 的 `login`（`{"client":"mp","method":"wechat"}`）。
- 新索引：`ix_refresh_user_created`、`ix_mcp_call_log_user`、`ix_audit_actor_at`（`actor COLLATE NOCASE, at`）。
  在生产库上第一次建索引会让启动多几秒（按库大小）；上线前在库副本上计时（发布流程里做，副本只在服务器本机，不拷出）。

## 6. 上线后验收（只读）

- 公网：`curl -s -o /dev/null -w '%{http_code}' https://dk.dreamotech.cn/api/v1/internal/memberhub/v1/members` → 404（带不带令牌都是 404）。
- 腾讯机本机：`curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/api/v1/internal/memberhub/v1/members` → 404（没有入口标记）。
- personsever：MemberHub `MEMBERHUB_SOURCE_MODE=live` 指向 `http://<腾讯云 Tailscale 地址>`，名单、详情能拉通；连生产接口前要总控确认。
- 审计：`audit_log` 里出现 `memberhub_export` 行（接口名、返回行数）。
