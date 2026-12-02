<template>
  <StateView :state="state" :env="env" :saved-at="savedAt" @retry="load">
    <view class="card">
      <view class="card-title">A 股主要指数</view>
      <view class="card-sub">{{ day ? `数据日期 ${day}` : '' }} · 收盘后更新</view>
      <view class="row muted sub"><text>指数</text><text>收盘 · 涨跌</text></view>
      <view class="row" v-for="x in list" :key="x.code">
        <text>{{ x.name }}</text>
        <text v-if="x.row">{{ num(x.row.close) }} · <text :class="dir(x.row.return_1d_pct)">{{ spct(x.row.return_1d_pct) }}</text></text>
        <text v-else class="muted">数据准备中</text>
      </view>
    </view>
    <view class="card">
      <view class="card-title">港股、美股、日韩指数</view>
      <view class="card-sub">数据准备中</view>
    </view>
    <Foot />
  </StateView>
</template>

<script setup>
import { computed } from 'vue'
import StateView from '../../utils/StateView.vue'
import Foot from '../../utils/Foot.vue'
import { useData } from '../../utils/useData'
import { num, dir } from '../../utils/fmt'

// 深证成指还不在数据中台的指数池里（DA-224 补），先显示「数据准备中」
const SHOW = [['000001.SH', '上证指数'], ['399001.SZ', '深证成指'], ['399006.SZ', '创业板指'], ['000688.SH', '科创 50'], ['000300.SH', '沪深 300']]
const { env, state, savedAt, load } = useData('supplement/index_overview')
const rows = computed(() => env.value?.rows || [])
const list = computed(() => SHOW.map(([code, name]) => ({ code, name, row: rows.value.find((r) => r.index_code === code) })))
const day = computed(() => rows.value.map((r) => r.date).filter(Boolean).sort().pop() || '')
const spct = (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`)
</script>

<style>
.sub { font-size: 22rpx; }
</style>
