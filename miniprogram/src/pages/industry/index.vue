<template>
  <view>
    <view class="card tabs">
      <view v-for="t in TYPES" :key="t" :class="['tab', t === idx ? 'on' : '']" @click="pick(t)">{{ LABEL[t] }}</view>
    </view>
    <StateView v-if="idx === US" :state="us.state.value" :env="us.env.value" :saved-at="us.savedAt.value" @retry="us.load">
      <view class="card">
        <view class="card-title">美股行业</view>
        <view class="card-sub">{{ usDays }} · 用 11 只行业 ETF 的当日涨跌代表</view>
        <view class="row" v-for="i in usRows" :key="i.code"><text>{{ i.name }}<text class="muted sub tag">{{ i.code }}</text></text><text :class="dir(i.change_pct)">{{ spct(i.change_pct) }}</text></view>
      </view>
      <Foot />
    </StateView>
    <StateView v-else :state="state" :env="env" :saved-at="savedAt" @retry="load">
      <view class="card">
        <view class="card-title">涨幅居前</view>
        <view class="card-sub">数据日期 {{ env?.trade_date }} · 共 {{ items.length }} 个板块</view>
        <view class="row" v-for="i in top" :key="i.sector_code"><text>{{ i.sector_name }}</text><text :class="dir(i.sector_return)">{{ pct(i.sector_return) }}</text></view>
      </view>
      <view class="card">
        <view class="card-title">跌幅居前</view>
        <view class="row" v-for="i in bottom" :key="i.sector_code"><text>{{ i.sector_name }}</text><text :class="dir(i.sector_return)">{{ pct(i.sector_return) }}</text></view>
      </view>
      <Foot />
    </StateView>
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import StateView from '../../utils/StateView.vue'
import Foot from '../../utils/Foot.vue'
import { useData } from '../../utils/useData'
import { pct, dir } from '../../utils/fmt'

const US = '美股行业'
const TYPES = ['行业板块', '概念板块', US]
const LABEL = { 行业板块: '行业', 概念板块: '概念', [US]: '美股行业' }
const N = 10
const idx = ref(TYPES[0])
const { env, state, savedAt, load } = useData('industries', () => ({ idx_type: idx.value === US ? '行业板块' : idx.value }))
const us = useData('mp/us_sector_etf')
const usRows = computed(() => [...(us.env.value?.rows || [])].sort((a, b) => (b.change_pct ?? -1e9) - (a.change_pct ?? -1e9)))
const usDays = computed(() => { const d = [...new Set(usRows.value.map((r) => r.date))].sort(); return d.length ? `数据日期 ${d.join('、')}` : '' })
const spct = (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`)
const items = computed(() => (env.value?.data?.items || []).filter((i) => i.sector_return != null)
  .sort((a, b) => b.sector_return - a.sector_return))
const top = computed(() => items.value.slice(0, N))
const bottom = computed(() => items.value.slice(-N).reverse())
function pick(t) { idx.value = t; if (t === US) us.load(); else load() }
</script>

<style>
.tabs { display: flex; padding: 12rpx; }
.tab { flex: 1; text-align: center; padding: 14rpx 0; border-radius: 10rpx; color: #6b7484; }
.tab.on { background: #eaf1fb; color: #2f5d9b; font-weight: 600; }
</style>
