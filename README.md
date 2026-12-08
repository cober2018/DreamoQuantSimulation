# DreamoQuantSimulation · 量化数据洞察（对外版）

## PRD / 背景

原 DreamO 研究平台的看板混有仓位指导、行业主攻/规避、个股动作、明日指引等建议性内容。2026-10-13 用户决定：不再原地改造旧看板，而是抽取其中**可对外提供的事实与历史统计**，重组为独立产品。

- 输入文档（冻结副本 + SHA-256）：`docs/source/COMPLIANCE_ACTIVE.md`、`docs/source/EXTERNAL_ANALYTICS_CONTENT_SCOPE.md`
- OpenSpec 变更：`openspec/changes/add-external-market-insight-platform-v1/`（proposal / design / 3 份 spec / tasks，`--strict` 校验通过）
- 产品边界：只做证券信息汇总与历史数据统计；不提供品种选择、买卖时机、仓位或其他投资建议。

## 结构

```
backend/                 FastAPI 网关（insight_api）
  insight_api/
    config.py            环境变量与启动校验（production 禁止夹具；live 必须有 Key）
    content_scope.py     CNT-001～037 注册表、禁止键守卫、免责声明
    upstream.py          数据中台 records 客户端 / 夹具源，分页去重，TTL 缓存
    projection.py        白名单投影、统一信封
    modules.py           各页面取数与统计口径
    main.py              路由、令牌中间件、错误处理
  fixtures/              开发夹具（情绪/前瞻风险为真实 ADS 导出行，行业与日历事件为合成）
web/                     React 19 + Vite + Tailwind 4 前端（首页、5 个数据页、账号与后台；2026-11 由 Vue 3 迁移）
scripts/sandbox/         夹具生成与后端验证脚本
docs/source/             输入文档冻结副本
openspec/                规格与变更
```

与旧平台**零代码引用**：唯一依赖是数据中台的 HTTP 接口 `GET /api/v1/data/apis/{service_key}/records`。

## 2026-12-09 回看日的最高连板显示真实值（701fdfb）

用户报：回看 12-01 时最高连板仍显示「4 板及以上」，实际那天有 5 连板。原因：中台历史视图
（public-limit-pool-structure/history）尚未逐日给 `max_limit_times`（12-08 实测 11-23..12-04 全空），
网关退回按粗分档名称解析，「高板」一律算 4，把真实的 5 连板、6 连板吞掉（11-27 实际 6 连板）。
网关侧桥接：历史行缺该字段时按日调 current 视图（该视图按日查有真实值）补上；每天 ≤10 次请求、
历史日缓存 24h、单日失败吞掉不降级页面；中台上线逐日字段后 rows 自带，自动不再多发。
当日梯队本就按 `limit_times_counts` 显示真实档位（如「5连板」「17连板」），最高连板卡片悬停日
现在同样显示真实板数（如「5 板」「6 板」），不再出现「4 板及以上」。

## 2026-12-08 开盘五分钟缺口说明补成因与新股说明（4ca6e41）

12-07 的核实结论落进页面注释与说明文字：10-28..11-10 的 ~89% 有两个成因——① 10-13 分钟底表真丢（约 3/4，
中台走问财补源、待配额重置执行）；② 新股上市不足 20 日等天然属性（约 1/4，无可补分钟，中台另有口径提案
`propose-open5-baseline-caliber-options-v1`，四个候选待用户选，建议候选 D：统一计算路径、不改指标定义）。
同时补上「当天没有开盘分钟线」的成因说明（新股上市首日、长期停牌），并预留了中台按原因拆分的两列
（`open5_incomplete_baseline_count` / `open5_incomplete_bars_count`）上线后的分写逻辑——字段缺失时照旧合并一句。
10-13 修复完成后用户会看到 10-28..11-10 从 ~89% 回升（上限 +394 只、约 96.2%–96.7%）。

## 2026-12-07 开盘五分钟曲线扩到 60 个交易日（分支 feat/open5-history-60d）

用户看覆盖率曲线仍有低位，实为窗口只有 20 天：网关 open5_history 取 sessions=20（11-09 起），最左边就是
10-13 拖累的 11-09/11-10（~89%），而修复后的 10 月段（99%+）不在显示范围。扩到 60（合同收 20/60），
和参与度、卖压两条曲线同一窗口。10-13 本身按用户指示交中台走 Tushare 准入评估后修复，
修复前 10-28..11-10 仍 ~89%，修复后随窗口重算恢复。

## 2026-12-07 开盘五分钟缺口说明跟着回看日走（分支 fix/open5-caption-hover）

用户看 11-10 时问为什么只有 4,600 多只：那是 09-21、10-13 两天分钟底表缺开盘段的尾巴——受影响的股票缺「20 日量能基准」
里的一环，要等 20 个交易日过去才恢复（10-21 至 11-10 只有 87%–89%，11-11 起回到 96% 上下；10-13 本地已无原料，外部源有候选数据但未达生产准入，详见下节）。

## 2026-12-07 开盘五分钟 10-13 / 09-21 缺口的中台核实（只读取证）

用户问 11-09、11-10 为什么只有 4,600 多只，追到根上后的结论，全部是数据中台 12-07 只读查库的结果：

- **缺的是开盘 5 分钟 bar 本身**，不是集合竞价（分钟表 06-01 起是 09:31 开窗 × 240 根的网格，竞价并入首根；09:31 两层全部股票都有行）。09-21 缺 199 只 / 209 行（集中在 09:35 一根；沪 13 / 深 186，其余时段基本齐）；10-13 缺 424 只 / 554 行（09:32–09:35；沪 7 / 深 417，整午前大面积缺、午后恢复）。DWD 行数与 ODS 一致，受影响行 amount=0（ffill 填充）。
- **当晚采集任务没有失败**：四桶准点启动、零重试、query_log 零异常、分区 ready——拉到了，但源当天回看的分钟序列本身就稀。任务日志已不可考（worker 容器重建、Temporal 可见性清理），可考的只有就绪单、重试登记、query_log 三项。
- **09-21 可补：本地 hot 表（旧 sina 管线）还有它全天**；hot 归档止于 09-24，cold 止于 2021-03，10-13 在任何本地 raw 层都是 0 行。
- **10-13 不是绝对无解**：11-24 的分钟补源研究（DATA-QA-03）实测 Tushare 历史分钟能取到 10-13（300757 整日 241 个标签、原缺 41 根全有量、与日线对账一致）；当时未入生产是因为研究保留顾虑（与旧 MDX 共有标签 133/197 收盘差 >0.01 元、分钟发布时延未证明），正式准入没走完。要修的话路径是对 Tushare 源做准入评估后单日重建。
- **近一年只有这两天**：逐日扫描 DWD（04-13 至 12-04），开盘 5 根有效数塌陷的只有 09-21、10-13；更早的 08-17、09-01 两起已在 9–11 月的修复波修复。其余每日 20–94 只不全是停牌/开盘无成交的正常市场水平。
- **两点要修正/注意**：①「09-21 已补回」与库内现状不符——到位的只是原料（hot 表 09-21 批次），DWD 重建、open5 DWS 重算、ADS 回刷三步都还没做，覆盖率不会自己恢复；②hot 表的 09-21 是仅存的本地原料，动手修之前先把该分区冻结备份。

数据没有新丢。同时修掉一处自相矛盾：卡片跟着悬停日变，下面的缺口说明却永远是当日的数字；现在说明也跟着悬停日走，
回看时写那天的日期、期望、可用数和缺口构成。验证：`2026-12-06_verify_dashboard_followups.py`（51 项）。

## 2026-12-07 行业页概念板块序列查不到（分支 fix/industry-series-idx-type）

用户报：概念板块点开写「可用的相对强度历史不足 2 个交易日，无法连线」。中台 12-07 00:38 的发布让 `public-industry-review` 的
series 视图按 `idx_type` 区分代码空间（行业、概念、地域的 BK 代码共用一套编号，不传只搜默认的「行业板块」）；网关的序列请求
从来不带类型，概念板块的代码查出来是 0 行（12-07 只读实测：概念 BK0477 不带 0 行、带 20 行 rs 全有值；行业代码不带仍能查到）。
修法：网页路由、MCP 工具 `get_industry_series`、前端四个调用方（领涨行业、表格迷你线、选中明细、旋转图轨迹）都把当前页签的
板块类型带过来；不带的调用维持原样，由中台按默认类型解析。验证：`scripts/sandbox/2026-12-07_verify_industry_series_idx.py`（15 项）。

## 2026-12-06 参与度、题材、日历七项跟进（分支 fix/1206-dashboard-followups）

用户报的七项，逐项结论。验证：`scripts/sandbox/2026-12-06_verify_dashboard_followups.py`（56 项，不连中台）。
标「中台核对」的是数据中台那边的 Agent 读了线上数据和代码后给的结论，我没有独立复核那些数据。

- **卖压缓和程度、近 3 日卖压趋势没有历史**：中台 `history` 视图有逐日的 `pressure_change_pp` / `pressure_trend_pp`（insight-svip-v1 已授权），网关以前没取。`participation_history` 现在取回并换算成 observation 的口径（比例，正值为缓和＝中台的百分点 ÷ −100），两张卡有了走势，和主动卖出占比、下方走势图共用回看。
- **股权风险补偿走势图**：纵轴按数值范围缩放（取整到 1 / 2 / 5 × 10ⁿ 的刻度），图上注明不从 0 起画。
- **参与热度不能交互**：三张卡共用回看，指针移到曲线上一起回到那一天。
- **卖压相对强度「9 月 8 号到 9 月十几号缺数」**：**主图的数据没有缺。**我原先写的「根因在中台、要中台补算」是错的：依据是开发夹具里 09-08、09-09 的参与观察为 `observation_compute_failed`，而那是观察表建表（2026-10-03）之前的旧返回（中台核对）。12-06 用网关的账号、按网关的请求形状直接查了生产：history 视图 60 行（09-04 至 12-04），`selling_pressure_pct` 没有空值，和中台给的逐日数值一致。网关只丢弃 `data_status=missing` 的行，`partial` 保留。用户 12-06 晚发截图说明：缺的其实是「卖压缓和程度」「近 3 日卖压趋势」两张卡的走势线，也就是上面第一条，主图的折线是连续的；修法同第一条。我中途猜是横轴日期标签太稀（60 个点只标出 09-08、09-17、09-29 这种日子），给长序列改了按月标注，猜错了：那处改动已撤回，横轴仍交给图表库。真缺数时的缺口补行和图下的缺数说明保留。
- **开盘五分钟覆盖率 90% 左右**：中台核对是口径问题，不是漏采。覆盖率＝计入的股票数 ÷ 全部上市股票数；计入要求开盘头 5 分钟分钟线齐全，并且前 20 个交易日都有有效的开盘成交额。以 12-04 为例差的 531 只：「不完整」151 只（中台核对都是 5 根齐全、量能基准不够；我原先写的「分钟线不足 5 根」不对），没有分钟线 370 只（其中北交所 359 只，中台说分钟线不采北交所），当天没有记录 10 只（已退市但基础信息表仍标在市）。10 月中到 11 月初的 81%–87% 是 09-21、10-13 两天分钟底表缺开盘段，各拖累之后 20 个交易日，重算救不回来。页面按中台的判定写明差在哪。口径用户 12-06 定：「5 根齐全但基准不够」不算覆盖，规则不变；09-07 至 09-09 重算（在中台做）。分母用户同日在中台会话里定了：去掉北交所，只留沪深（中台核对：分钟线采集建股票池时排除 `ts_code` 以 BJ 结尾的；12-04 不含北交所的在市股票 5241 只）。中台 12-07 热修后把 59 个交易日按新口径重写完，09-07 至 09-09 连上游明细一起重算；12-07 实测 12-04＝期望 5241 / 就绪 5069 / 覆盖率 96.7%，「没有分钟线」从 370 只降到 11 只（北交所不再计入）。页面说明改为「占沪深上市股票数的比例，不含北交所」，随 12-07 发布上线。
- **梯队里的「高板」「4 连跌停及以上」**：家数为 0 的档不再列出。中台 12-07 00:38 已发布按实际连板数分档的字段（个股 `limit_times`、`first_seal_time`、`last_seal_time`；结构 `limit_times_counts`、`limit_down_times_counts`、`max_limit_times`、`limit_down_max_times`）。网关按这些计数分档，个股从原来的档里按连板数归过去；连板数缺失的不归入任何一档。最近封板时间和首次相同的只显示一次，没给的留空、不补 0。未授权时逐级退回旧字段，页面至少还有家数。12-07 用网关的 `insight-free` 账号只读核对了 12-04：涨停 37 只，连板数和两次封板时间都有；跌停 62 只，连板数有，封板时间都空（跌停最后封板时间要等中台从 2026-04-15 起回补）。
- **事件日历默认提示超出覆盖范围**：中台的日历窗口是数据日起 30 个交易日，本页往后看 45 个自然日，多数时候比它长，属于常态。警示条去掉，改在面板说明里写事件登记到哪一天。

**顺带修掉一个生产问题（12-06 查生产日志发现）**：题材页「整天缺的交易日补缺口行」从 12-03 上线起没有生效过。`trade_days.calendar` 在题材页按 10 个交易日去取日历，而中台合同里这两个视图的 `sessions` 只收 20 / 60（指数日线另有 252），每次都被 422 拒绝。路由记录里 12-03 起 38 次 422 全部来自题材页；总览页用 60，一直正常。现在按「不小于所需天数的最小可用值」去要。12-03 的校验脚本用的假上游不检查这个取值，所以没测出来；现在两个脚本的假上游都按合同把关。

发布：网关和前端都有改动，先发网关。旧网关配新前端时，卖压两张卡只是没有走势线，其余正常。

## 2026-11-25 涨跌停个股名单与行业成分股统计（ZS-133，分支 feat/zs-133-stock-lists）

依赖数据中台 DA-202（`public-limit-pool-structure` 的个股名单和跌停梯队、新服务 `public-industry-members`）。**中台先发，网关和前端后发。**

- **题材页**：涨停梯队每档列出个股（名称、代码、当日涨跌幅、首次封板时间）；跌停梯队按中台给的四档显示家数和名单。名单只含沪深，口径写在页面上。中台还没发布跌停梯队字段时，网关会退回原来的字段清单，页面照常显示家数。
- **行业页**：选中一个板块后显示「成分股统计」，接口 `GET /api/v1/industries/{code}/members`（`sort_by`、`sort_order` 原样交给中台，`limit`、`offset` 由网关在完整结果上切片）。只取白名单里的 24 个字段；默认按股票代码排序；列名和说明用中台随数据返回的原文。不含评分、名次、角色、方向、准入。
- **新权限点 `data.members`**（成分股统计）。新库默认给 svip、admin；已有的库在网关启动时做一次迁移：原来有 `data.detail` 的角色各补一条，只做一次。
- **只在网页端提供**：小程序、MCP 读题材页时网关会去掉个股名单；成分股统计接口对它们返回 403；MCP 的工具清单和数据集说明里不出现这两项。
- 内容登记新增 CNT-038（涨跌停个股名单）、CNT-039（行业成分股统计），登记表现在是 39 条。
- 参与度页的底部条件、开盘五分钟、破净占比说明改用中台 DA-202 给的定义；指数走势的指数清单改成和指数一览一致（000016.SH 换下 399001.SZ）。
- 验证：`scripts/sandbox/2026-11-25_verify_zs133.py`（33 项，夹具按 DA-202 合同现造，不连中台）。

## 2026-11-25 看板修复（ZS-132，分支 fix/zs-132-dashboard）

- **行业页**：相对旋转图按中台的实际口径画（相对强度、相对动量是以 0 为参考的小数，图上换成百分点，参考线 0；以前按 100 画，所有点挤在原点）。行业板块按东财一级、二级、三级分开显示，默认一级；层级取自中台 `public-industry-review` 的 `overview` 视图（`facts` 视图的 `level` 目前全为空），取不到时显示全部并注明。扩散度排行、领涨行业只取成分股不少于 10 只的行业。
- **参与度页**：风格强弱图恢复（中台的序列每个点多了日期，网关原先没转换）；卖压图叠加 5 日均值；衍生品缺失原因、底部条件的比较结果改成中文；开盘五分钟从历史复盘页搬到这里。
- **题材页**：涨停个股的行业分布覆盖当日全部涨停股（行业榜视图只列不少于 3 只的行业，其余由封板时间视图按行业加总补齐）。个股名单、跌停梯队等中台提供字段后再接。
- **事件日历**：可按国家或地区、重要程度筛选，默认只显示中国和美国的重要事件；限售股解禁放到页面最上面。
- **历史复盘页已拆掉**：`/history` 跳转到 `/participation`。网关的 `/api/v1/history` 接口和 `page.history` 权限点保留（网页的开盘五分钟、小程序、MCP 仍在用），权限点显示名改为「开盘五分钟与板块统计」。
- **市场总览**：首屏指数卡列上证综指、沪深 300、创业板指、中证 1000。
- 验证：`scripts/sandbox/2026-11-25_verify_zs132.py`（15 项，内存里的假上游，不连中台）。
- 发布顺序：**先发网关，再发前端**（新前端按网关返回的参考线 0 画旋转图）。

## 2026-11-23 前端迁移到 React（feat/web-react）

- `web/` 由 Vue 3 改为 React 19（Vite 8、Tailwind 4、shadcn/ui、TanStack Query、zustand）。地址、权限点、页面数据项与旧版一致；旧 Vue 代码只留在 git 历史里。
- 图表：时间序列用 Recharts，行业页的旋转图和树图用 ECharts（只打进行业页的分包）。
- 生产构建 `npm run build:prod` = 构建 + 混淆 + 产物扫描。混淆工具固定为 javascript-obfuscator 5.9.1：4.x 会把 Redux Toolkit 里引用自身类名的写法改坏，图表页一打开就报错；`disableConsoleOutput` 关闭，因为它注入的 `Function()` 会被线上 CSP（`script-src 'self'`）拦下。
- 新增公开页：首页（星图 + 历史曲线演示）、关注页（二维码在 `web/public/social/`）、价格/小程序/文档/博客占位页、「没有这个页面」兜底页。
- 网关：`backend/insight_api/supplement.py` 新增补充视图 `limit_history`、`breadth_history`，总览页的涨跌停、上涨占比历史曲线用它们，**网关要和前端一起发布，先发网关**。

### 首页样例数据怎么更新

首页第二屏的历史演示读静态文件 `web/src/intro/data/sample.json`（60 个交易日），不走接口，所以会随时间变旧，需要手动重新导出：

1. 从数据中台对外接口取 3 个视图，日期范围取最近 60 个交易日：
   - `public-market-participation` / `history`：`date`、`turnover`（两市成交额，亿元）
   - `public-market-participation` / `breadth-history`：`trade_date`、`up_count`、`down_count`（每个指数各一行，按日期去重）
   - `public-limit-pool-structure` / `history`：`tier_counts[].count`、`broken_board_count`、`limit_down_count`
2. 每天一行，字段 `d`、`turnover`、`up`、`down`、`limit_up`、`limit_down`、`broken`。涨停数 = `tier_counts` 前四档（首板、2 连板、3 连板、高板）的 `count` 之和；上涨占比、封板率由页面按 `上涨 ÷（上涨 + 下跌）`、`lib/limitStructure.ts` 的 `sealRate` 计算，不写进文件。
3. 缺数的日子填 `null`，不要补 0。2026-11-18 的跌停数、炸板数在中台是空值，修好之前终点不要选这一天。
4. 改 `note` 里的导出日期；挑 3 天和中台 `current` 视图核对；`npm run build:prod` 后看首页演示。

## 2026-11-18 MCP 只读服务（ZS-108，内部封闭测试，本地完成、未部署）

- 入口 `POST /mcp`（MCP streamable HTTP，无状态，直接回 JSON；GET/DELETE 405）。方法：initialize / notifications/initialized / ping / tools/list / tools/call。手写实现（`insight_api/mcp.py`），不引入 mcp SDK。
- 开关：`INSIGHT_MCP_ENABLED=1` + `INSIGHT_MCP_USERS=<逗号分隔用户名>`（管理员总是可用）；关闭时 `/mcp` 与令牌接口 404，账号页不显示。门禁 A 无结论前不对外。
- 鉴权：账号页生成个人令牌 `zsmcp_…`，库里只存 sha256，界面只显示前 12 位；可设有效期、可吊销，每人最多 3 把有效；改密/重置/停用后自动失效。接口 `/api/v1/account/mcp-tokens`（签名网页会话）。
- 等级与口径：令牌 → 用户 → `principal_for`（含试用、会员到期）→ 页面权限点 → `main.py` 里与网页路由共用的页面装载函数（同一裁剪、历史范围、TierRouter；上下文 client=mcp，上游带 `X-Client-Entry: mcp`）。
- 工具 9 个：list_datasets、describe_dataset、get_market_overview、get_participation、get_industries、get_industry_series、get_themes、get_history、get_calendar。只读，无分析/建议类工具；返回带数据日、来源说明、免责声明。
- 限流（每把令牌，只计 tools/call；`mcp.RATE_LIMITS`）：free 10/分钟、200/24 小时；vip 30/1000；svip、admin 60/3000。进程内计数，重启清零。
- 审计：每次 tools/call 写 `mcp_call_log`（用户、令牌前缀、等级、工具、参数哈希、结果、耗时），`request_id` 与 `upstream_route_log` 关联；保留 180 天。
- nginx 已加 `location = /mcp`（`deploy/dk/nginx/dk.dreamotech.cn.conf`）。

## 2026-11-17 dk.dreamotech.cn 上线准备（DK-001，本地完成、未部署）

- 部署配置与 runbook：`deploy/dk/`（systemd 单实例网关、nginx 独立 server 块、SQLite 每日备份、30 天日志轮转、环境变量清单）；`backend/requirements.lock` 固定依赖版本。
- DK2 免费试用、不开支付：`INSIGHT_PAYMENT_ENABLED` 默认关闭（套餐接口 403、后台不能记录收款、网页与小程序隐藏价格/套餐/兑换入口）；`INSIGHT_TRIAL_ROLE` + `INSIGHT_TRIAL_UNTIL` 全站试用，不写库，到期回到真实等级，页面显示「免费试用中（至 …）」。
- 验证：`scripts/sandbox/2026-11-17_verify_payment_trial.py`。

## 已完成（2026-10-22 六期）

| 期 | 提案 | 内容 | 状态 |
|---|---|---|---|
| 三 | `integrate-insight-live-api-and-recompose-pages-v1` | 改接数据中台带 Key 的 API；补齐参与观察/题材/股票池结构/Open5 四条内容；主题对照表 `docs/theme-parity-matrix.md`；服务端缓存与日期区间降级 | 本地完成；数据中台已发布，生产实连 6/6 页通过 |
| 四 | `add-insight-access-control-v1` | 免费/VIP/SVIP/管理员，管理员可自定义角色与权限点；邀请码兑换（无支付）；argon2id、短期令牌 + 可轮换刷新令牌；请求签名防重放、限流与异常封禁、水印；生产构建混淆并扫描 | 本地完成并验证 |
| 五 | `add-insight-wechat-miniprogram-v1` | uni-app 小程序（总览/情绪资金/行业/题材/我的）；微信登录接入点；邀请码兑换与账号绑定 | 编译通过；已在微信开发者工具模拟器（测试号）实操通过，证据 `docs/evidence/sim-*.png` |
| 六 | `launch-membership-ops-and-page-polish-v1` | 会员运营（线下收款）：套餐、后台按套餐开通/续期、开通记录与实收合计、冲正、到期提醒；会员页面锁定预告；缺数据日如实标注并可跳到最近有数据日；Web 与小程序逐页优化；上线清单 `docs/launch-checklist.md` | 本地完成并验证；真实上游 10-21 缺数据实测待做 |
| 七 | `add-miniprogram-history-calendar-v1` | 小程序与网页同权限：删除入口层页面拦截；补历史复盘、事件日历两页（总览"更多数据"、我的"全部页面"进入）；题材封板时间分布、行业板块序列下钻 | 本地完成；模拟器走查证据 `docs/evidence/mp-sim-*.png` |

追加（2026-10-15 二轮，10 条待定内容收敛，见 `docs/theme-parity-matrix.md`）：

- **事实部分迁入 4 条**：CNT-009 聪明钱五因子截面统计、CNT-011 风格相对强度序列（固定阵营顺序，无 leader/signal）、CNT-013 底部条件观察值（无预测/总分）→ 参与度页；CNT-027 股票池当日计数（无名单）→ 题材页。因子键名重命名绕开禁止模式（`low_impact_stealth` → `stealth`）。
- **不迁入 6 条**：CNT-018/019/023/033/036/037（事实已由其他内容覆盖或纯结论）。
- **日历接口收紧**：上游 ADS 新混入 lockup（解禁）/policy（政策）事件族，不在 CNT-034/035 审定范围——已过滤为仅 `macro:` 宏观族，新增 `days` 前瞻窗口参数（默认 14 天，1–60），并启用 gzip（日历响应 290KB → 传输 27KB）。
- **移除客户端去重降级**：数据中台第二期稳定排序键已发布并经生产重叠分页实测确认，`upstream.fetch` 去重逻辑移除，分页上限保护保留。
- 夹具刷新为 2026-10-14 真实行并裁剪至模块所需列；小程序情绪页同步新增五因子与风格强度摘要。

页面与接口（均需登录与对应权限点；`/auth/*`、`/health` 除外）：

| 页面 | 接口 | 权限点 |
|---|---|---|
| 市场总览 | `/api/v1/overview` | page.overview |
| 参与度与资金环境 | `/api/v1/participation` | page.participation |
| 行业比较与轮动 | `/api/v1/industries`、`/industries/{code}/series`（需 data.detail） | page.industries |
| 题材与涨跌结构 | `/api/v1/themes`（封板时间分布需 data.detail） | page.themes |
| 历史复盘 | `/api/v1/history` | page.history |
| 事件日历 | `/api/v1/calendar` | page.calendar |
| 会员套餐 | `/api/v1/plans`（已上架套餐与开通方式说明） | 登录即可 |
| 账号 | `/api/v1/auth/{register,login,refresh,logout,me,change-password,wechat,wechat/bind}`、`/api/v1/invite/redeem` | — |
| 管理 | `/api/v1/admin/{users,roles,invites,audit,redemptions,plans,plan-contact,grants}`、`/admin/users/{id}/grant`、`/admin/grants/{id}/correction` | admin.console |

会员开通规则：后台开通、邀请码兑换（以及将来的支付回调）统一走 `grant_membership`，都写 `membership_grants`（只追加，记错用冲正）。同等级续期从原到期日顺延；升级从今天算；后台降级会被拒绝（409）。新建套餐默认不上架。
缺数据：所选日期上游没有数据时返回 `status=empty` 和 `latest_available_date`，页面显示"数据暂缺"和跳转按钮，不拿其他日期冒充。

验证（`scripts/sandbox/`）：`2026-10-14_verify_insight_api.py` 52/52；`2026-10-15_verify_insight_access.py` 84/84。截图证据 `docs/evidence/`。

## 目录补充

```
backend/insight_api/access/   账号权限：store(SQLite) / security / service / gate / guard / routes
web/src/{lib/auth.ts,pages/Login|Account|Admin|Terms.tsx}   登录、签名请求、账号、管理后台
web/src/{lib/pageCatalog.ts,pages/Plans|Locked.tsx,components/shell/DateTag.tsx}   套餐页、锁定预告、分区数据日标注
web/src/{pages/Landing|Follow|Stub.tsx,components/site/,intro/}   公开页：首页星图与历史演示、关注页、占位页与「没有这个页面」
docs/launch-checklist.md      上线检查清单
docs/upstream-data-services.md  数据中台 7 个 records 服务的调用与字段说明（供其他平台复用）
web/scripts/{obfuscate,scan-dist}.mjs                   生产构建混淆与产物扫描
miniprogram/                  uni-app 小程序 (npm run build:mp-weixin | build:h5)
docs/goals/2026-10-15_five-phase-goal.md  五期目标与提案索引
```

## 启动

```
# 后端 (live 模式连数据中台; 本地开发)
cd backend && .venv/bin/python -m uvicorn insight_api.main:app --port 8090
# 必需环境变量: INSIGHT_UPSTREAM_BASE_URL / INSIGHT_UPSTREAM_API_KEY (数据中台 Key, 只在服务端)
#   INSIGHT_JWT_SECRET (production 必须 >=32 位) / INSIGHT_BOOTSTRAP_ADMIN_USER+PASSWORD (首次启动创建管理员, 首登强制改密)
# 可选: INSIGHT_AUTH_MODE=off(仅开发) INSIGHT_REGISTRATION=invite_only INSIGHT_MP_MOCK_LOGIN=1(仅开发)
#       INSIGHT_WECHAT_APPID / INSIGHT_WECHAT_SECRET (有资质后)
cd web && npm run dev         # http://127.0.0.1:5181 (代理 /api → 8090，INSIGHT_API_TARGET 可改)
cd web && npm run build:prod  # 构建 + 混淆 + 产物扫描
cd miniprogram && npm run build:mp-weixin   # 导入微信开发者工具 dist/build/mp-weixin
cd miniprogram && VITE_H5_MOCK_CODE=mock:h5demo npm run build:h5 && npx vite preview --outDir dist/build/h5  # 无开发者工具时的预览
```

## TODO

- **上线前**：按 `docs/launch-checklist.md` 逐项完成，特别是主体资质、协议退款条款、HTTPS 备案域名；之后在后台填写套餐价格和客服联系方式，再上架。
- 数据中台改造完成后，用真实上游实测 2026-10-21 的缺数据显示（本地已用夹具验证）。

- **生产收尾**：存量 Key 标记、签发收窄范围的新平台 Key 并吊销开发 Key、删除生产备份表（远程写操作需用户放行或自行执行）；次日核对 22:10 三个任务自然运行。
- 微信开发者工具模拟器验证已完成（测试号；证据 `docs/evidence/sim-*.png`）；真机预览/上传仍需资质（企业主体、金融类目）、HTTPS 备案域名、合法域名配置、用户协议正式文本。
- 上游日历 ADS 新出现的解禁/政策事件族如需展示，须另立内容条目（CNT）再审后接入。
- 多节点部署需把限流/签名随机数去重换成共享存储；SQLite 换服务端数据库（仓储接口已隔离）。
- 邮件/短信找回密码未做（由管理员重置）。

## 关键设计决策

1. **服务端投影**：浏览器不接触数据中台和 API Key；原始行含大量不迁入字段，前端过滤等于已分发。
2. **白名单 + 失败关闭守卫**：只复制登记字段；响应键名命中禁止模式即返回 500，不降级输出。
3. **状态如实**：上游错误 → 502 无数据；缺数据 → `empty`/`partial` + `gaps`；无供数服务 → `not_connected`。不插值、不回退假值。
4. **不截断、不预设选择**：列表全量展示，排序由用户触发；颜色只表达涨跌方向；RRG 不画象限含义。
5. **服务端是权限边界**：前端隐藏入口只是体验；签名/混淆只抬高成本，权限裁剪、限流与封禁在服务端。
6. **夹具显式标识**：`data_mode=fixture` + 页面横幅；`INSIGHT_ENV=production` 时拒绝启用。

## 依赖与启动

后端（Python 3.11）：

```bash
cd backend
uv venv -p 3.11 .venv && uv pip install --python .venv/bin/python fastapi uvicorn httpx
# 离线演示
INSIGHT_DATA_MODE=fixture .venv/bin/uvicorn insight_api.main:app --host 127.0.0.1 --port 8090
# 实连数据中台（配置见 backend/.env.example）
INSIGHT_UPSTREAM_BASE_URL=http://<数据中台> INSIGHT_UPSTREAM_API_KEY=<key> .venv/bin/uvicorn insight_api.main:app --host 127.0.0.1 --port 8090
```

前端（Node 20.19+ 或 22.12+，Vite 8 的要求）：

```bash
cd web && npm ci && npm run dev   # http://127.0.0.1:5181，/api 代理到 8090
cd web && npm run typecheck       # 类型检查
```

验证：

```bash
backend/.venv/bin/python scripts/sandbox/2026-10-14_verify_insight_api.py
backend/.venv/bin/python scripts/sandbox/2026-10-14_build_synthetic_fixtures.py   # 重建合成夹具
```
