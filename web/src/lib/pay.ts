// 在线购买（ZS-140 第二部分）的公共文案。浏览器跳转回来的参数从不作为支付成功的依据：结果一律以服务端订单状态为准
export const ORDER_STATUS: Record<string, string> = {
  pending: '待支付', paid: '已支付', closed: '已关闭', partially_refunded: '部分退款', refunded: '已退款',
}
export const HELD_REASON: Record<string, string> = {
  downgrade_rejected: '当前等级更高，未开通', account_deleted: '账号已注销', account_disabled: '账号已停用', amount_mismatch: '金额不符',
  amount_unknown: '实付金额未核实', amount_verified: '金额已核实，待补开通', grant_error: '开通出错，待人工处理',
  credit_unavailable: '升级抵扣已失效（原订单已退款、正在退款或天数不够；迟到付款跨过一天也会这样），只能退款',
  requote_needed: '付款时等级已变化（原价未折抵），请原路退款后让用户重新下单',
  voucher_unavailable: '代金券已不可用（过期、作废或被别的订单用掉），只能退款',
}
export const CHANNEL_LABEL: Record<string, string> = { alipay: '支付宝', wechat: '微信支付', mock: '模拟支付（开发）', none: '无需付款（抵扣后 0 元）' }
export const isMobile = () => /Mobi|Android|iPhone|iPad/i.test(navigator.userAgent)

export function statusText(o: { status: string; fulfillment?: string | null }) {
  if (o.status === 'paid' && o.fulfillment === 'held') return '已支付，待人工处理'
  return ORDER_STATUS[o.status] || o.status
}
