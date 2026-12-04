<template>
  <view>
    <!-- ZM-1：三个分段共用一个选中块，平移过去；内容等数据到了从切换的同一侧进来 -->
    <view class="seg">
      <view class="seg-thumb" :class="{ moving: picked }" :style="{ transform: `translateX(${TYPES.indexOf(idx) * 100}%)` }" />
      <view v-for="t in TYPES" :key="t" :class="['seg-item', t === idx ? 'on' : '']" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="pick(t)">{{ LABEL[t] }}</view>
    </view>

    <!-- 美股行业：11 只行业 ETF，热力格子 -->
    <StateView v-if="idx === US" :state="us.state.value" :env="us.env.value" :saved-at="us.savedAt.value" @retry="us.load">
      <view :class="enter" @animationend="enter = ''">
      <view class="sec">
        <view class="sec-head"><text class="sec-title">美股行业</text><text class="sec-sub">{{ usDays }} · 行业 ETF 涨跌</text></view>
        <view class="heat">
          <view v-for="i in usRows" :key="i.code" :class="['hcell', 'wide', heat(i.change_pct)]">
            <view class="hname ellipsis">{{ i.name }}</view>
            <view class="hpct">{{ spct(i.change_pct) }}</view>
            <view class="hsub">{{ i.code.replace('.US', '') }} · 20日 {{ spct(i.change_20d_pct, 1) }}</view>
          </view>
        </view>
      </view>
      <Foot />
      </view>
    </StateView>

    <StateView v-else :state="state" :env="env" :saved-at="savedAt" @retry="load">
      <view :class="enter" @animationend="enter = ''">
      <!-- 概况：上涨、下跌板块数和比例条 -->
      <view class="sec">
        <view class="sum">
          <text class="rise">▲ {{ upN }}</text>
          <text class="muted">{{ env?.trade_date }} · 共 {{ items.length }} 个{{ LABEL[idx] }}板块</text>
          <text class="fall">▼ {{ downN }}</text>
        </view>
        <view class="bar"><view class="bar-up" :style="{ width: upW }" /></view>
      </view>

      <!-- 领涨、领跌并排，各 20 条，涨跌幅做成底部的长度条 -->
      <view class="sec">
        <view class="cols">
          <view class="col" v-for="c in COLS" :key="c.k">
            <view class="col-head" :class="c.k === 'top' ? 'rise' : 'fall'">{{ c.t }}</view>
            <view v-if="!(c.k === 'top' ? top : bottom).length" class="muted lname">今天没有{{ c.k === 'top' ? '上涨' : '下跌' }}的板块</view>
            <view class="lrow" v-for="(i, n) in (c.k === 'top' ? top : bottom)" :key="i.sector_code">
              <view class="lbar" :class="c.k === 'top' ? 'lbar-r' : 'lbar-f'" :style="{ width: barW(i.sector_return) }" />
              <text :class="['rank', n < 3 ? 'rank-hot ' + (c.k === 'top' ? 'rank-r' : 'rank-f') : '']">{{ n + 1 }}</text>
              <text class="lname ellipsis">{{ i.sector_name }}</text>
              <text class="lpct" :class="dir(i.sector_return)">{{ pct(i.sector_return) }}</text>
            </view>
          </view>
        </view>
      </view>

      <!-- 全部板块热力图（板块不多时）：按涨跌幅从高到低 -->
      <view class="sec" v-if="items.length && items.length <= HEAT_MAX">
        <view class="sec-head"><text class="sec-title">全部{{ LABEL[idx] }}</text><text class="sec-sub">颜色越深涨跌越大</text></view>
        <view class="heat">
          <view v-for="i in items" :key="i.sector_code" :class="['hcell', heat(i.sector_return * 100)]">
            <view class="hname ellipsis">{{ i.sector_name }}</view>
            <view class="hpct">{{ pct(i.sector_return) }}</view>
          </view>
        </view>
      </view>
      <Foot />
      </view>
    </StateView>
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import { onHide } from '@dcloudio/uni-app'
import StateView from '../../utils/StateView.vue'
import Foot from '../../utils/Foot.vue'
import { useData } from '../../utils/useData'
import { pct, dir, spct } from '../../utils/fmt'
import { heat } from '../../utils/spark'

const US = '美股行业'
const TYPES = ['行业板块', '概念板块', US]
const LABEL = { 行业板块: '行业', 概念板块: '概念', [US]: '美股' }
const COLS = [{ k: 'top', t: '领涨' }, { k: 'bottom', t: '领跌' }]
const N = 20
const HEAT_MAX = 120
const idx = ref(TYPES[0])
const { env, state, savedAt, load } = useData('industries', () => ({ idx_type: idx.value === US ? '行业板块' : idx.value }))
const us = useData('mp/us_sector_etf')
const usRows = computed(() => [...(us.env.value?.rows || [])].sort((a, b) => (b.change_pct ?? -1e9) - (a.change_pct ?? -1e9)))
const usDays = computed(() => { const d = [...new Set(usRows.value.map((r) => r.date))].sort(); return d.length ? `数据日期 ${d.join('、')}` : '' })
// sector_return 是小数（0.0123 = 1.23%）
const items = computed(() => (env.value?.data?.items || []).filter((i) => i.sector_return != null)
  .sort((a, b) => b.sector_return - a.sector_return))
// 领涨只放上涨的、领跌只放下跌的，板块少时两列不重复
const top = computed(() => items.value.filter((i) => i.sector_return > 0).slice(0, N))
const bottom = computed(() => items.value.filter((i) => i.sector_return < 0).reverse().slice(0, N))
const upN = computed(() => items.value.filter((i) => i.sector_return > 0).length)
const downN = computed(() => items.value.filter((i) => i.sector_return < 0).length)
const upW = computed(() => (upN.value + downN.value ? `${(upN.value / (upN.value + downN.value)) * 100}%` : '50%'))
const maxAbs = computed(() => Math.max(1e-9, ...[...top.value, ...bottom.value].map((i) => Math.abs(i.sector_return))))
const barW = (v) => `${Math.max(4, (Math.abs(v) / maxAbs.value) * 100)}%`
// 第一次进入、从别的页返回都不出动画：只在点了分段之后才挂进场类，播完或离开页面就清掉
const picked = ref(false)
const enter = ref('')
onHide(() => { enter.value = '' })
function pick(t) {
  if (t === idx.value) return
  const from = TYPES.indexOf(idx.value)
  picked.value = true
  enter.value = TYPES.indexOf(t) > from ? 'enter enter-r' : 'enter enter-l'
  idx.value = t
  if (t === US) us.load(); else load()
}
</script>

<style>
.seg { position: relative; display: flex; margin: 16rpx 16rpx 0; padding: 6rpx; background: #e9ecf1; border-radius: 14rpx; }
.seg-thumb { position: absolute; top: 6rpx; bottom: 6rpx; left: 6rpx; width: calc((100% - 12rpx) / 3); background: #fff; border-radius: 10rpx; box-shadow: 0 2rpx 6rpx rgba(28, 35, 48, 0.08); }
/* 动画中途再点，transition 会从当前位置接着走 */
.seg-thumb.moving { transition: transform 400ms cubic-bezier(.32, .72, 0, 1); }
.seg-item { position: relative; flex: 1; text-align: center; padding: 12rpx 0; border-radius: 10rpx; color: #6b7484; font-size: 26rpx; transition: color 200ms; }
.seg-item.on { color: #2f5d9b; font-weight: 600; }
.enter { animation: 300ms cubic-bezier(.32, .72, 0, 1) both; }
.enter-r { animation-name: enter-r; }
.enter-l { animation-name: enter-l; }
@keyframes enter-r { from { opacity: 0; transform: translateX(16px); } to { opacity: 1; transform: none; } }
@keyframes enter-l { from { opacity: 0; transform: translateX(-16px); } to { opacity: 1; transform: none; } }
@keyframes enter-fade { from { opacity: 0; } to { opacity: 1; } }
/* 减弱动态效果：选中块直接落位，内容只留约 150ms 淡入 */
@media (prefers-reduced-motion: reduce) {
  .seg-thumb.moving { transition: none; }
  .enter-r, .enter-l { animation-name: enter-fade; animation-duration: 150ms; }
}
.sum { display: flex; justify-content: space-between; font-size: 22rpx; }
.bar { height: 10rpx; border-radius: 5rpx; overflow: hidden; margin-top: 8rpx; background: #1a8f4c; }
.bar-up { height: 100%; background: #d0342c; }
.cols { display: flex; gap: 16rpx; }
.col { flex: 1; min-width: 0; }
.col-head { font-size: 24rpx; font-weight: 600; padding-bottom: 6rpx; }
.lrow { position: relative; display: flex; align-items: center; height: 44rpx; font-size: 22rpx; }
.lbar { position: absolute; left: 0; bottom: 4rpx; height: 4rpx; border-radius: 2rpx; opacity: 0.55; }
.lbar-r { background: #d0342c; }
.lbar-f { background: #1a8f4c; }
.rank { width: 30rpx; height: 30rpx; line-height: 30rpx; text-align: center; font-size: 18rpx; color: #9aa3b2; border-radius: 6rpx; margin-right: 8rpx; flex-shrink: 0; }
.rank-hot { color: #fff; font-weight: 700; }
.rank-r { background: #d0342c; }
.rank-f { background: #1a8f4c; }
.lname { flex: 1; min-width: 0; color: #2b3240; }
.lpct { font-size: 22rpx; font-weight: 600; margin-left: 6rpx; font-variant-numeric: tabular-nums; }
.heat { display: flex; flex-wrap: wrap; margin: 0 -4rpx; }
.hcell { width: calc(25% - 8rpx); margin: 4rpx; border-radius: 8rpx; padding: 8rpx 8rpx 6rpx; box-sizing: border-box; }
.hcell.wide { width: calc(33.33% - 8rpx); padding: 12rpx 10rpx; }
.hname { font-size: 20rpx; }
.hpct { font-size: 24rpx; font-weight: 700; font-variant-numeric: tabular-nums; }
.hsub { font-size: 18rpx; opacity: 0.8; }
</style>
