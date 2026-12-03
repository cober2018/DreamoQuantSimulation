// 网关地址。微信小程序构建默认用正式网关（公开地址，不是密钥）；要连别的网关时用 VITE_API_BASE 覆盖。
// H5 预览默认为空（走同源代理）。仓库的 .gitignore 忽略所有 .env.*，所以默认值写在这里，保证每次构建都一样。
// #ifdef MP-WEIXIN
export const API_BASE = import.meta.env.VITE_API_BASE || 'https://dk.dreamotech.cn'
// #endif
// #ifndef MP-WEIXIN
export const API_BASE = import.meta.env.VITE_API_BASE || ''
// #endif
