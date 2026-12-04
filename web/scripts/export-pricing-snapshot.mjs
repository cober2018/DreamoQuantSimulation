// 价格页静态正文用的快照（SEO2）：GET 线上 /api/v1/meta/pricing（公开接口，不带登录），写到 seo/pricing.json。
// 构建只读这份快照，不联网；后台改价格或开通付费后，重跑本脚本、提交、发一次网页，静态正文才会跟上
// （React 挂载后页面上显示的始终是实时数据）。用法：node scripts/export-pricing-snapshot.mjs
import { writeFileSync } from 'node:fs'
import { ORIGIN } from '../seo/site.mjs'

const r = await fetch(`${ORIGIN}/api/v1/meta/pricing`)
if (!r.ok) throw new Error(`meta/pricing ${r.status}`)
const body = await r.json()
if (!Array.isArray(body.plans) || !Array.isArray(body.tiers)) throw new Error('meta/pricing 返回格式不对')
const out = { fetched_at: new Date().toISOString().slice(0, 10), source: `${ORIGIN}/api/v1/meta/pricing`, ...body }
writeFileSync(new URL('../seo/pricing.json', import.meta.url), JSON.stringify(out, null, 1) + '\n')
console.log(`seo/pricing.json：${body.plans.length} 个套餐，${body.tiers.length} 个等级，payment_enabled=${body.payment_enabled}`)
