# 给搜索引擎和大模型看的站点文件（ZS-150、SEO2）

- `site.mjs`：站名、说明、首页三段、`PUBLIC_PAGES`（sitemap 只列这些，nginx 对它们不加 noindex）。改公开页时这里、`deploy/dk/nginx/dk.dreamotech.cn.conf` 的 map 和 SEO 路由要一起改。
- `pricing.json`：价格页静态正文用的快照，`node scripts/export-pricing-snapshot.mjs` 从线上 `/api/v1/meta/pricing` 导出（公开 GET）。
  构建只读快照、不联网；React 挂载后页面显示的始终是实时数据。
  **后台改价格、上架套餐或打开付费开关以后**：重跑导出脚本、提交、发一次网页，静态正文才会跟上。
  `verify_zs150` 在有网时会提醒快照和线上是否一致（只提醒，不让检查失败）。
- 构建：`build:prod` 依次跑 `prerender-home.mjs`（首页、404、sitemap、robots、llms）和 `prerender-pages.mjs`
  （`dist/seo/` 下价格、关注、协议、隐私的静态正文，和登录页的独立 title + noindex）。
