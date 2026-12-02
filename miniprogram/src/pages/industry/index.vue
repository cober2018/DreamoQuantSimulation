<template>
  <view>
    <view class="card tabs">
      <view v-for="t in TYPES" :key="t" :class="['tab', t === idx ? 'on' : '']" @click="pick(t)">{{ t === '行业板块' ? '行业' : '概念' }}</view>
    </view>
    <StateView :state="state" :env="env" :saved-at="savedAt" @retry="load">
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

const TYPES = ['行业板块', '概念板块']
const N = 10
const idx = ref(TYPES[0])
const { env, state, savedAt, load } = useData('industries', () => ({ idx_type: idx.value }))
const items = computed(() => (env.value?.data?.items || []).filter((i) => i.sector_return != null)
  .sort((a, b) => b.sector_return - a.sector_return))
const top = computed(() => items.value.slice(0, N))
const bottom = computed(() => items.value.slice(-N).reverse())
function pick(t) { idx.value = t; load() }
</script>

<style>
.tabs { display: flex; padding: 12rpx; }
.tab { flex: 1; text-align: center; padding: 14rpx 0; border-radius: 10rpx; color: #6b7484; }
.tab.on { background: #eaf1fb; color: #2f5d9b; font-weight: 600; }
</style>
