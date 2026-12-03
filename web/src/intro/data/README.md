# 首页演示数据 sample.json

首页第二屏的历史演示读静态文件 `web/src/intro/data/sample.json`（60 个交易日），不走接口（首页给未登录访客看，公开等级只给最新一天，所以不改成读接口），会随时间变旧：

- 导出：在有中台地址和 Key 的环境里跑 `INSIGHT_UPSTREAM_BASE_URL=… INSIGHT_UPSTREAM_API_KEY=… node web/scripts/export-intro-sample.mjs`。脚本取最近 60 个交易日（交易日 = 成交额、涨跌家数、股票池三个序列日期的并集），**任何一天任何一项是空值就拒绝写入**并列出缺的日期和字段（缺数不补 0，等中台补齐再导出）。涨停数 = `tier_counts` 前四档之和；上涨占比、封板率由页面计算，不写进文件。
- 发版前检查：`npm run build:prod` 第一步跑 `scripts/check-intro-sample.mjs`，`note` 里的导出日期超过 30 天就报错，先重新导出再发。
- 导出后挑 3 天和中台 `current` 视图核对，`npm run build:prod` 后看首页演示。
