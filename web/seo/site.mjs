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
