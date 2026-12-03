<template>
  <StateView :state="state" :env="env" :saved-at="savedAt" @retry="load">
    <view class="card" v-if="d">
      <view class="card-title">涨跌和成交</view>
      <view class="card-sub">数据日期 {{ env.trade_date }}</view>
      <view class="grid">
        <view class="stat" v-if="d.up_count != null"><view class="label">上涨家数</view><view class="value rise">{{ num(d.up_count, 0) }}</view></view>
        <view class="stat" v-if="d.down_count != null"><view class="label">下跌家数</view><view class="value fall">{{ num(d.down_count, 0) }}</view></view>
        <view class="stat" v-if="d.up_ratio != null"><view class="label">上涨占比</view><view class="value">{{ ratio(d.up_ratio) }}</view></view>
        <view class="stat" v-if="d.turnover_yi != null"><view class="label">成交额</view><view class="value">{{ num(d.turnover_yi, 0) }} 亿</view></view>
      </view>
    </view>
    <view class="card" v-if="st">
      <view class="card-title">涨停跌停</view>
      <view class="grid">
        <!-- 缺数据时显示「—」，不显示 0，也不藏起来（ZS-156） -->
        <view class="stat"><view class="label">涨停</view><view class="value" :class="{ rise: st.limit_up_count != null }">{{ dash(st.limit_up_count) }}</view></view>
        <view class="stat"><view class="label">跌停</view><view class="value" :class="{ fall: st.limit_down_count != null }">{{ dash(st.limit_down_count) }}</view></view>
        <view class="stat"><view class="label">炸板</view><view class="value">{{ dash(st.broken_board_count) }}</view></view>
      </view>
    </view>
    <Foot />
  </StateView>
</template>

<script setup>
import { computed, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import StateView from '../../utils/StateView.vue'
import Foot from '../../utils/Foot.vue'
import { useData } from '../../utils/useData'
import { pubGet } from '../../utils/api'
import { num, ratio } from '../../utils/fmt'

const { env, state, savedAt, load } = useData('overview')
const d = computed(() => env.value?.data || null)
// 涨停跌停来自题材页的结构统计；后台没给小程序勾这一项时整块不显示
const themes = ref(null)
onShow(async () => { const r = await pubGet('themes'); themes.value = r.ok ? r.data : null })
const st = computed(() => themes.value?.data?.structure || null)
const dash = (v) => (v == null ? '—' : v)   // 缺数据显示「—」，不显示 0（ZS-156）
</script>
