<template>
  <view class="page">
    <view v-if="gl.savedAt.value" class="note">网络不通，显示的是上次取到的数据。</view>

    <!-- 境外指数：美股、港股、日韩在最上面；每格只留涨跌幅、近 20 日走势和 20 日涨跌（用户 12-03：不显示点位） -->
    <view v-if="gl.state.value === 'loading' && !groups.length" class="state">加载中…</view>
    <view v-else-if="!groups.length" class="sec"><view class="sec-title">全球指数</view><view class="muted sub">数据准备中</view></view>
    <view class="sec" v-for="g in groups" :key="g.market">
      <view class="sec-head"><text class="sec-title">{{ g.market }}</text><text class="sec-sub">{{ g.days }}</text></view>
      <view class="tiles">
        <view class="tile" v-for="x in g.rows" :key="x.code">
          <view class="tile-name ellipsis">{{ SHORT[x.code] || x.name }}</view>
          <view class="tile-pct" :class="dir(x.change_pct)">{{ spct(x.change_pct) }}</view>
          <image v-if="spark[x.code]" class="spark" :src="spark[x.code]" mode="scaleToFill" />
          <view v-else class="spark" />
          <view class="tile-foot">20日 <text :class="dir(x.change_20d_pct)">{{ spct(x.change_20d_pct, 1) }}</text></view>
        </view>
      </view>
    </view>

    <!-- A 股：不显眼的一行，点开是抽屉（用户 12-03：A 股收进全球市场，不放最上面） -->
    <view class="cn-row" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="open = !open">
      <text class="cn-label">A 股</text>
      <view class="cn-brief ellipsis">
        <text v-for="x in cnBrief" :key="x.code" class="cn-item">{{ x.name }} <text :class="dir(x.change_pct)">{{ spct(x.change_pct) }}</text></text>
        <text v-if="!cnBrief.length" class="muted">21:30 后更新</text>
      </view>
      <text class="cn-arrow" :class="{ on: open }">›</text>
    </view>
    <view v-if="open" class="drawer">
      <view class="sec-sub">{{ cnDay }} · 收盘后更新，当天数据 21:30 后显示</view>
      <view class="cn-grid">
        <view class="cn-cell" v-for="x in cnList" :key="x.code">
          <view class="cn-cell-name">{{ x.name }}</view>
          <view class="cn-cell-pct" :class="dir(x.row && x.row.change_pct)">{{ x.row ? spct(x.row.change_pct) : '—' }}</view>
        </view>
      </view>
      <view v-if="ov">
        <view class="bar-head">
          <text class="rise">涨 {{ num(ov.up_count, 0) }}</text>
          <text class="muted">成交 {{ num(ov.turnover_yi, 0) }} 亿</text>
          <text class="fall">跌 {{ num(ov.down_count, 0) }}</text>
        </view>
        <view class="bar"><view class="bar-up" :style="{ width: upW }" /><view class="bar-down" /></view>
      </view>
      <view v-if="st" class="cn-grid three">
        <!-- 缺数据时显示「—」，不显示 0（ZS-156） -->
        <view class="cn-cell"><view class="cn-cell-name">涨停</view><view class="cn-cell-pct" :class="{ rise: st.limit_up_count != null }">{{ dash(st.limit_up_count) }}</view></view>
        <view class="cn-cell"><view class="cn-cell-name">跌停</view><view class="cn-cell-pct" :class="{ fall: st.limit_down_count != null }">{{ dash(st.limit_down_count) }}</view></view>
        <view class="cn-cell"><view class="cn-cell-name">炸板</view><view class="cn-cell-pct">{{ dash(st.broken_board_count) }}</view></view>
      </view>
      <!-- 涨跌停口径（用户 12-03 定，中台已重算历史）：不含 ST、*ST 和北交所；涨跌家数、成交额是全市场，不加这句 -->
      <view v-if="st" class="muted cn-note">涨停、跌停、炸板不含 ST、北交所</view>
      <view v-if="cn.state.value !== 'ready' && cn.state.value !== 'loading'" class="muted sub">A 股数据暂时取不到</view>
    </view>

    <!-- 商品和汇率：小图标 + 涨跌幅 + 20 日涨跌，四列 -->
    <view class="sec">
      <view class="sec-head"><text class="sec-title">商品 · 汇率</text><text class="sec-sub">各市场最近收盘</text></view>
      <view v-if="!cf.length" class="muted sub">数据准备中</view>
      <view class="goods">
        <view class="good" v-for="x in cf" :key="x.code">
          <view class="ico" :class="'ico-' + iconOf(x).c">{{ iconOf(x).t }}</view>
          <view class="good-name ellipsis">{{ iconOf(x).n || x.name }}</view>
          <view class="good-pct" :class="dir(x.change_pct)">{{ spct(x.change_pct) }}</view>
          <view class="tile-foot" v-if="x.change_20d_pct != null">20日 <text :class="dir(x.change_20d_pct)">{{ spct(x.change_20d_pct, 1) }}</text></view>
        </view>
      </view>
    </view>

    <!-- 宏观：中美两列，数值 + 比上期 ▲▼（宏观高低不分好坏，用中性色） -->
    <view class="sec">
      <view class="sec-head"><text class="sec-title">宏观</text><text class="sec-sub">最新一期 · 按官方发布更新</text></view>
      <view class="macro">
        <view class="macro-col" v-for="g in MACRO" :key="g.key">
          <view class="macro-head">{{ g.title }}</view>
          <view v-if="!rowsOf(g).length" class="muted sub">数据准备中</view>
          <view class="macro-row" v-for="x in rowsOf(g)" :key="x.code">
            <view class="macro-name ellipsis">{{ MNAME[x.code] || x.name }}<text class="macro-period">{{ shortPeriod(x.period || x.date) }}</text></view>
            <view class="macro-val">{{ num(x.value) }}<text class="macro-unit">{{ x.unit === '点' ? '' : x.unit }}</text><text class="trend">{{ arrow(x) }}</text></view>
          </view>
        </view>
      </view>
    </view>

    <Foot />
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import Foot from '../../utils/Foot.vue'
import { useData } from '../../utils/useData'
import { pubGet } from '../../utils/api'
import { num, dir, spct } from '../../utils/fmt'
import { sparkUri } from '../../utils/spark'

const MARKETS = ['美股', '港股', '日韩']
const SHORT = { DJI: '道琼斯', SPX: '标普500', IXIC: '纳斯达克', NDX: '纳指100', SOX: '费城半导体', NBI: '纳指生物科技', HSI: '恒生指数', HSTECH: '恒生科技', HSCEI: '国企指数', N225: '日经225', KS11: '韩国综合' }
const gl = useData('mp/global_index')
const tr = useData('mp/global_trend')
const groups = computed(() => MARKETS.map((market) => {
  const rows = (gl.env.value?.rows || []).filter((r) => r.market === market)
  return { market, rows, days: dayOf(rows) }
}).filter((g) => g.rows.length))
const spark = computed(() => {
  const by = {}
  for (const r of tr.env.value?.rows || []) (by[r.code] = by[r.code] || []).push(r)
  const out = {}
  for (const k of Object.keys(by)) out[k] = sparkUri(by[k].sort((a, b) => (a.date < b.date ? -1 : 1)).map((r) => r.close))
  return out
})
function dayOf(rows) {
  const ds = [...new Set(rows.map((r) => r.date).filter(Boolean))].sort()
  return ds.length ? ds.map((d) => d.slice(5)).join('、') : ''
}

// A 股：一行摘要 + 抽屉
const CN = [['000001.SH', '上证'], ['399001.SZ', '深成'], ['399006.SZ', '创业板'], ['000688.SH', '科创50'], ['000300.SH', '沪深300']]
const open = ref(false)
const cn = useData('mp/cn_index')
const cnRows = computed(() => cn.env.value?.rows || [])
const cnList = computed(() => CN.map(([code, name]) => ({ code, name, row: cnRows.value.find((r) => r.code === code) })))
// 摘要一行放上证、深成、创业（用户 12-04 加创业板），用短名
const BRIEF = { '000001.SH': '上证', '399001.SZ': '深成', '399006.SZ': '创业' }
const cnBrief = computed(() => cnList.value.filter((x) => x.row && BRIEF[x.code]).map((x) => ({ code: x.code, name: BRIEF[x.code], change_pct: x.row.change_pct })))
const cnDay = computed(() => { const d = [...new Set(cnRows.value.map((r) => r.date))].sort(); return d.length ? `数据日期 ${d.join('、')}` : '' })
const overview = useData('overview')
const ov = computed(() => overview.env.value?.data || null)
const upW = computed(() => { const u = ov.value?.up_count || 0, d = ov.value?.down_count || 0; return u + d ? `${(u / (u + d)) * 100}%` : '50%' })
// 涨停跌停来自题材页的结构统计；后台没给小程序勾这一项时不显示
const themes = ref(null)
onShow(async () => { const r = await pubGet('themes'); themes.value = r.ok ? r.data : null })
const st = computed(() => themes.value?.data?.structure || null)
const dash = (v) => (v == null ? '—' : v)

// 商品和汇率
const ICON = {
  GC: { t: 'Au', c: 'au', n: '黄金' }, SI: { t: 'Ag', c: 'ag', n: '白银' }, SGE_GOLD: { t: 'Au', c: 'au', n: '上海金' },
  HG: { t: 'Cu', c: 'cu', n: 'COMEX铜' }, CAD: { t: 'Cu', c: 'cu', n: 'LME铜' }, AHD: { t: 'Al', c: 'al', n: 'LME铝' },
  CL: { t: '油', c: 'oil', n: 'WTI原油' }, USDCNY: { t: '$¥', c: 'fx', n: '美元人民币' },
}
const iconOf = (x) => ICON[x.code] || { t: '•', c: 'x' }
const ORDER = ['GC', 'SI', 'SGE_GOLD', 'CL', 'HG', 'CAD', 'AHD', 'USDCNY']
const idxOf = (c) => { const i = ORDER.indexOf(c); return i < 0 ? 99 : i }
const cfD = useData('mp/commodity_fx')
const cf = computed(() => [...(cfD.env.value?.rows || [])].sort((a, b) => idxOf(a.code) - idxOf(b.code)))

// 宏观
const cnM = useData('mp/cn_macro')
const usM = useData('mp/us_macro')
const MACRO = [{ key: 'cn', title: '中国', d: cnM }, { key: 'us', title: '美国', d: usM }]
const MNAME = {
  CN_CPI_YOY: 'CPI', CN_PPI_YOY: 'PPI', CN_PMI_MFG: '制造业PMI', CN_PMI_NONMFG: '非制造PMI', CN_GDP_YOY: 'GDP', CN_M2_YOY: 'M2', CN_TSF: '社融增量',
  US_CPI_YOY: 'CPI', US_UNEMPLOYMENT: '失业率', US_NFP: '非农', US_10Y: '10年美债', US_2Y: '2年美债', US_FED_TARGET_HIGH: '联储利率',
}
const rowsOf = (g) => g.d.env.value?.rows || []
const shortPeriod = (p) => (p ? String(p).replace(/^\d{2}(\d{2})-/, '$1-') : '')
const arrow = (x) => (x.prev == null || x.value == null || Number(x.value) === Number(x.prev) ? '' : Number(x.value) > Number(x.prev) ? '▲' : '▼')
</script>

<style>
.page { padding-bottom: 8rpx; }
.sub { font-size: 22rpx; }
.tiles { display: flex; flex-wrap: wrap; gap: 12rpx; }
.tile { flex: 1 0 calc((100% - 24rpx) / 3); min-width: 0; box-sizing: border-box; background: #f8f9fb; border-radius: 12rpx; padding: 14rpx 14rpx 10rpx; }
.tile-name { font-size: 22rpx; color: #4a5263; }
.tile-pct { font-size: 34rpx; font-weight: 700; margin: 4rpx 0 6rpx; font-variant-numeric: tabular-nums; }
.spark { display: block; width: 100%; height: 56rpx; }
.tile-foot { font-size: 20rpx; color: #9aa3b2; margin-top: 4rpx; font-variant-numeric: tabular-nums; }

.cn-row { display: flex; align-items: center; margin: 16rpx 16rpx 0; padding: 14rpx 18rpx; border-radius: 12rpx; background: #fff; font-size: 22rpx; color: #6b7484; }
.cn-label { font-weight: 600; color: #4a5263; margin-right: 14rpx; }
.cn-brief { flex: 1; min-width: 0; }
.cn-item { margin-right: 18rpx; }
.cn-arrow { color: #9aa3b2; font-size: 30rpx; transition: transform 200ms cubic-bezier(.32, .72, 0, 1); }
.cn-arrow.on { transform: rotate(90deg); }
.drawer { margin: 0 16rpx; padding: 6rpx 18rpx 18rpx; background: #fff; border-radius: 0 0 12rpx 12rpx; border-top: 1rpx solid #eef0f3; animation: drawer-in 220ms cubic-bezier(.32, .72, 0, 1); }
@keyframes drawer-in { from { opacity: 0; transform: translateY(-12rpx); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .drawer { animation: none; } .cn-arrow { transition: none; } }
.cn-grid { display: flex; flex-wrap: wrap; margin-top: 10rpx; }
.cn-cell { width: 20%; text-align: center; padding: 8rpx 0; }
.cn-grid.three .cn-cell { width: 33.33%; }
.cn-cell-name { font-size: 20rpx; color: #6b7484; }
.cn-note { font-size: 18rpx; margin-top: 4rpx; }
.cn-cell-pct { font-size: 26rpx; font-weight: 600; font-variant-numeric: tabular-nums; }
.bar-head { display: flex; justify-content: space-between; font-size: 20rpx; margin-top: 10rpx; }
.bar { display: flex; height: 10rpx; border-radius: 5rpx; overflow: hidden; margin-top: 6rpx; background: #1a8f4c; }
.bar-up { background: #d0342c; }
.bar-down { flex: 1; }

.goods { display: flex; flex-wrap: wrap; margin: 0 -6rpx; }
.good { width: 25%; padding: 8rpx 6rpx 10rpx; box-sizing: border-box; text-align: center; }
.ico { width: 56rpx; height: 56rpx; line-height: 56rpx; border-radius: 50%; margin: 0 auto 6rpx; font-size: 22rpx; font-weight: 700; }
.ico-au { background: linear-gradient(135deg, #f8e08e, #d9a82b); color: #6b4a00; }
.ico-ag { background: linear-gradient(135deg, #eef1f4, #aeb7c2); color: #3e4652; }
.ico-cu { background: linear-gradient(135deg, #f3c3a0, #c06a3a); color: #fff; }
.ico-al { background: linear-gradient(135deg, #e3e8ee, #8d99a8); color: #fff; }
.ico-oil { background: linear-gradient(135deg, #5a5f6b, #22252b); color: #fff; }
.ico-fx { background: linear-gradient(135deg, #cfe0f6, #2f5d9b); color: #fff; font-size: 20rpx; }
.ico-x { background: #eef0f3; color: #6b7484; }
.good-name { font-size: 20rpx; color: #4a5263; }
.good-pct { font-size: 26rpx; font-weight: 600; font-variant-numeric: tabular-nums; }

.macro { display: flex; gap: 16rpx; }
.macro-col { flex: 1; min-width: 0; }
.macro-head { font-size: 22rpx; font-weight: 600; color: #2f5d9b; padding-bottom: 6rpx; border-bottom: 2rpx solid #eaf1fb; }
.macro-row { display: flex; justify-content: space-between; align-items: baseline; padding: 9rpx 0; border-bottom: 1rpx solid #f3f4f6; }
.macro-name { font-size: 22rpx; color: #4a5263; flex: 1; min-width: 0; }
.macro-period { font-size: 18rpx; color: #b0b7c3; margin-left: 6rpx; }
.macro-val { font-size: 24rpx; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
.macro-unit { font-size: 18rpx; color: #9aa3b2; font-weight: 400; margin-left: 2rpx; }
.trend { font-size: 16rpx; color: #6b7484; margin-left: 4rpx; }
</style>
