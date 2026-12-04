// ZM-4：打开公众号文章。小程序和公众号不是同一主体，关注组件、打开主页都用不了；
// wx.openOfficialAccountArticle（基础库 3.4.8 起，必须由点击触发）可以打开任意公众号文章。
// 两个函数都不依赖 uni / import.meta，检查脚本可以直接在 node 里调用。

/** 地址非空、并且当前基础库有这个接口，才显示可点的入口；否则退回纯文字 */
export function canOpenArticle(url, w) {
  return !!url && !!w && typeof w.openOfficialAccountArticle === 'function'
}

/** 打开文章；失败不弹窗，只在控制台留一条 */
export function openArticle(url, w) {
  if (!canOpenArticle(url, w)) return false
  w.openOfficialAccountArticle({ url, fail: (e) => console.warn('openOfficialAccountArticle 失败', e && e.errMsg) })
  return true
}
