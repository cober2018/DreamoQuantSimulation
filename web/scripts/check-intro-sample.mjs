// 发版前检查（12-03）：首页演示数据 sample.json 导出超过 30 天就报错，提醒重新导出（scripts/export-intro-sample.mjs）
import { readFileSync } from 'node:fs'

const f = new URL('../src/intro/data/sample.json', import.meta.url).pathname
const { note } = JSON.parse(readFileSync(f, 'utf8'))
const m = /导出日期 (\d{4}-\d{2}-\d{2})/.exec(note || '')
if (!m) { console.error('sample.json 的 note 里找不到「导出日期 YYYY-MM-DD」'); process.exit(1) }
const age = Math.floor((Date.now() - Date.parse(m[1])) / 86400000)
if (age > 30) { console.error(`首页演示数据是 ${m[1]} 导出的，已经 ${age} 天，超过 30 天。请先跑 scripts/export-intro-sample.mjs 重新导出`); process.exit(1) }
console.log(`INTRO SAMPLE OK: ${m[1]} 导出，${age} 天`)
