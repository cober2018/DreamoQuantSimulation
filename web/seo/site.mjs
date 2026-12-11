// 给搜索引擎和不执行 JS 的读取方看的站点说明（ZS-150）。首页静态块、/llms.txt、/sitemap.xml、/robots.txt 都从这一份生成，
// 由 scripts/prerender-home.mjs 在构建时写进 dist。措辞只用公司知数页（https://www.dreamotech.cn/products/zhishu/）已有的说法。
// 「已上线，目前免费试用」：开通收费那天和公司站一起改（见 ZS-143-开通当天清单）。
export const ORIGIN = 'https://dk.dreamotech.cn'
export const COMPANY_PAGE = 'https://www.dreamotech.cn/products/zhishu/'
export const NAME = '知数星耀'
export const FULL_NAME = '知数星耀量化平台'
export const DESCRIPTION =
  '知数星耀：A 股盘后数据平台。指数与涨跌家数、成交与参与度、行业板块、涨停题材、事件日程，按交易日更新，每个数字标明数据日期与口径。只给数据，不构成投资建议。'

// 是什么 / 给谁 / 不做什么
export const SECTIONS = [
  { h: '是什么', p: '知数星耀量化平台整理 A 股盘后的市场事实与历史统计：指数与涨跌家数、成交与参与度、行业板块、涨停题材、事件日历，按交易日更新，每个数据页标注数据日期。已上线，目前免费试用。' },
  { h: '给谁', p: '适合自己做 A 股盘后复盘的个人研究者：想在一个地方看清今天市场发生了什么，而不是被告诉该买什么。' },
  { h: '不做什么', p: '只提供数据，不能下单，不替你做交易决策，不给收益承诺、荐股或交易指令；内容不构成投资建议。数据可能存在延迟、缺失或误差，请以交易所及上市公司的官方披露为准。' },
]

export const ENTRY = { text: '免费注册试用', href: '/login?mode=register' }

// 公开、有实际内容、愿意被收录的页面：sitemap 只列这些；nginx 对它们不加 noindex。
// 除首页外每页的初始 HTML 由 scripts/prerender-pages.mjs 生成（SEO2）；desc 同时用作页面 description 和 llms.txt 的说明
export const PUBLIC_PAGES = [
  { path: '/', title: '知数星耀' },
  { path: '/pricing', title: '会员与价格', desc: '各会员等级能看的看板、历史范围、明细和导出，以及价格' },
  { path: '/follow', title: '关注知数Talk 主理人', desc: '公众号、抖音、小红书账号，分享市场数据的口径和读法' },
  { path: '/terms', title: '用户协议', desc: '服务内容、账号、免费试用、会员购买与退款、数据使用、免责声明的全文' },
  { path: '/privacy', title: '隐私政策', desc: '收集哪些信息、怎么使用和保存、你的权利的全文' },
]

// 公开文档页（12-11）：每篇由 scripts/prerender-docs.mjs 生成静态正文，sitemap 和 llms.txt 都列这里。
// 增删文档时这里要一起改；prerender-docs.mjs 会检查两边一致，对不上构建失败。
export const DOCS_PAGES = [
  { path: '/docs', title: '知数星耀文档' },
  { path: '/docs/account', title: '注册与登录' },
  { path: '/docs/basics', title: '页面通用说明' },
  { path: '/docs/calendar', title: '事件日历' },
  { path: '/docs/export', title: '数据导出' },
  { path: '/docs/faq', title: '常见问题' },
  { path: '/docs/indicators', title: '指标手册' },
  { path: '/docs/indicators-calendar', title: '日历字段' },
  { path: '/docs/indicators-industries', title: '行业指标' },
  { path: '/docs/indicators-overview', title: '市场总览指标' },
  { path: '/docs/indicators-participation', title: '参与度指标' },
  { path: '/docs/indicators-themes', title: '涨跌结构指标' },
  { path: '/docs/industries', title: '行业比较与轮动' },
  { path: '/docs/intro', title: '产品介绍' },
  // 12-11：MCP 服务上线前不进 sitemap 和 llms.txt，页面加 noindex（能打开）。上线时把 indexable: false 去掉，并把 mcp 放回 deploy/dk/nginx 的 docs 列表
  { path: '/docs/mcp', title: '大模型客户端接入（即将上线）', indexable: false },
  { path: '/docs/membership', title: '会员等级' },
  { path: '/docs/overview', title: '市场总览' },
  { path: '/docs/participation', title: '参与度与资金环境' },
  { path: '/docs/quickstart', title: '快速开始' },
  { path: '/docs/themes', title: '题材与涨跌结构' },
]

// sitemap 和 llms.txt 只列这些（indexable 为 false 的不列）
export const DOCS_INDEXABLE = DOCS_PAGES.filter((p) => p.indexable !== false)
