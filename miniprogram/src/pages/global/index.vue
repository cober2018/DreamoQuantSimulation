<template>
  <view>
    <StateView :state="cn.state.value" :env="cn.env.value" :saved-at="cn.savedAt.value" @retry="cn.load">
      <view class="card">
        <view class="card-title">A 股</view>
        <view class="card-sub">{{ dayOf(cnRows) }} · 收盘后更新，当天数据 21:30 后显示</view>
        <view class="row" v-for="x in cnList" :key="x.code">
          <text>{{ x.name }}</text>
          <text v-if="x.row">{{ num(x.row.close) }} · <text :class="dir(x.row.change_pct)">{{ spct(x.row.change_pct) }}</text></text>
          <text v-else class="muted">数据准备中</text>
        </view>
      </view>
    </StateView>
    <view class="card" v-for="g in groups" :key="g.market">
      <view class="card-title">{{ g.market }}</view>
      <view class="card-sub">{{ g.days }}</view>
      <view class="row" v-for="x in g.rows" :key="x.code">
        <text>{{ x.name }}</text>
        <text>{{ num(x.close) }} · <text :class="dir(x.change_pct)">{{ spct(x.change_pct) }}</text></text>
      </view>
    </view>
    <view v-if="gl.state.value === 'loading'" class="state">加载中…</view>
    <view v-else-if="!groups.length" class="card"><view class="card-title">港股、美股、日韩</view><view class="card-sub">数据准备中</view></view>
    <Foot />
  </view>
</template>

<script setup>
import { computed } from 'vue'
import StateView from '../../utils/StateView.vue'
import Foot from '../../utils/Foot.vue'
import { useData } from '../../utils/useData'
import { num, dir } from '../../utils/fmt'

// 深证成指等 DA-224 进指数池；没有数据的位置显示「数据准备中」
const CN = [['000001.SH', '上证指数'], ['399001.SZ', '深证成指'], ['399006.SZ', '创业板指'], ['000688.SH', '科创 50'], ['000300.SH', '沪深 300']]
const MARKETS = ['港股', '美股', '日韩']
const cn = useData('mp/cn_index')
const gl = useData('mp/global_index')
const cnRows = computed(() => cn.env.value?.rows || [])
const cnList = computed(() => CN.map(([code, name]) => ({ code, name, row: cnRows.value.find((r) => r.code === code) })))
// 境外各按自己市场的收盘日：一组里日期不同时逐个写出
const groups = computed(() => MARKETS.map((market) => {
  const rows = (gl.env.value?.rows || []).filter((r) => r.market === market)
  return { market, rows, days: dayOf(rows) }
}).filter((g) => g.rows.length))
function dayOf(rows) {
  const ds = [...new Set(rows.map((r) => r.date).filter(Boolean))].sort()
  return ds.length ? `数据日期 ${ds.join('、')}` : ''
}
const spct = (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`)
</script>
