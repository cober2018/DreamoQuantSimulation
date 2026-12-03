# 首页演示数据 sample.json

首页第二屏的历史演示读静态文件 `web/src/intro/data/sample.json`（60 个交易日），不走接口（首页给未登录访客看，公开等级只给最新一天，所以不改成读接口），会随时间变旧：

- 导出：在有中台地址和 Key 的环境里跑 `INSIGHT_UPSTREAM_BASE_URL=… INSIGHT_UPSTREAM_API_KEY_FREE=… node web/scripts/export-intro-sample.mjs`。脚本取最近 60 个交易日（交易日 = 成交额、涨跌家数、股票池三个序列日期的并集），**任何一天任何一项是空值就拒绝写入**并列出缺的日期和字段（缺数不补 0，等中台补齐再导出）。涨停数 = `tier_counts` 前四档之和；上涨占比、封板率由页面计算，不写进文件。
- 发版前检查：`npm run build:prod` 第一步跑 `scripts/check-intro-sample.mjs`，`note` 里的导出日期超过 30 天就报错，先重新导出再发。
- 导出后挑 3 天和中台 `current` 视图核对，`npm run build:prod` 后看首页演示。

## 在服务器上导出（密钥不经过任何人和任何会话）

用服务自己的用户和环境文件跑，脚本从本地经标准输入传过去，结果从标准输出拿回本地；谁都不打开、不打印 `/etc/dk-insight/insight.env`：

```sh
# 在仓库根目录执行
ssh mshengran@101.35.245.53 'sudo systemd-run --quiet --wait --pipe --collect \
  --uid=dk-insight --gid=dk-insight \
  --property=EnvironmentFile=/etc/dk-insight/insight.env \
  /usr/local/bin/node --input-type=module - --stdout' \
  < web/scripts/export-intro-sample.mjs > /tmp/intro-sample.json.new
```

- 成功：标准错误一行 `EXPORT OK: 60 个交易日（… 至 …），无空值`，退出码 0；把 `/tmp/intro-sample.json.new` 核对后换成 `web/src/intro/data/sample.json`，按网页发版流程发。
- 有空值：标准错误列出缺的日期和字段，退出码 1，标准输出为空，不要替换文件。
- 脚本只读 `INSIGHT_UPSTREAM_BASE_URL`、`INSIGHT_UPSTREAM_API_KEY_FREE`（insight-free 账号，生产四个等级都走它）两个变量；输出里没有环境变量、请求地址和请求头，出错只写服务名和 HTTP 状态或错误类型。systemd 只记录这次运行的命令行，不记录环境。
