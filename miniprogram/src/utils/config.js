// 网关地址。微信小程序构建默认用正式网关（公开地址，不是密钥）；要连别的网关时用 VITE_API_BASE 覆盖。
// H5 预览默认为空（走同源代理）。仓库的 .gitignore 忽略所有 .env.*，所以默认值写在这里，保证每次构建都一样。
// #ifdef MP-WEIXIN
export const API_BASE = import.meta.env.VITE_API_BASE || 'https://dk.dreamotech.cn'
// #endif
// #ifndef MP-WEIXIN
export const API_BASE = import.meta.env.VITE_API_BASE || ''
// #endif

// 「知数Talk」公众号文章地址（ZM-4，用户 12-04）：页脚和关于页点了用 wx.openOfficialAccountArticle 打开。
// 地址由用户提供（12-04），写死在这里、不走后台配置。留空时两处都只显示纯文字。
// VITE_MP_ARTICLE_URL 只给检查脚本用：带一个测试地址构建，确认可点入口确实接上了。
// 分享链接里的 ?click_id= 是转发追踪参数，去掉
export const MP_ARTICLE_URL = import.meta.env.VITE_MP_ARTICLE_URL || 'https://mp.weixin.qq.com/s/0ztLkcfw7PefuSGGXzyN7A'
