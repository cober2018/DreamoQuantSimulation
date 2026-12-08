// 复盘工作台（ZS-172）的入口开关。12-09 总控定「隐藏发布」：页面先上线，只能直接输入 /review 打开；
// 用户在普通大模型里试过、验收通过后，改成 true 再发一版，侧栏和价格页那一行一起放出来
// （同时把价格页那一行加进 web/scripts/prerender-pages.mjs，检查脚本 5b 会核对两边一致）。
export const REVIEW_ENTRY_OPEN = false
