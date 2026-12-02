<template>
  <view>
    <view class="card">
      <view class="card-title">商品和利率</view>
      <view class="card-sub">原油、黄金、美元兑人民币、国债收益率等：数据准备中</view>
    </view>
    <StateView :state="state" :env="env" :saved-at="savedAt" @retry="load">
      <view class="card">
        <view class="card-title">宏观数据发布日历</view>
        <view class="card-sub">{{ win.start_date || '—' }} 至 {{ win.end_date || '—' }}</view>
        <view v-if="!events.length" class="muted">这段时间没有登记的发布。</view>
        <view v-for="g in grouped" :key="g.day" style="margin-bottom:16rpx">
          <view class="day">{{ g.day }}</view>
          <view class="event" v-for="e in g.list" :key="e.event_id">
            <view class="event-head"><text class="muted">{{ e.event_time || '时间待定' }} · {{ e.country || '—' }}</text></view>
            <view class="event-title">{{ e.title || '—' }}</view>
            <view class="grid">
              <view class="cell" v-if="'previous_value' in e"><view class="muted sub">前值</view><view>{{ e.previous_value || '—' }}</view></view>
              <view class="cell" v-if="'actual_value' in e"><view class="muted sub">公布值</view><view class="strong">{{ e.actual_value || '未公布' }}</view></view>
            </view>
          </view>
        </view>
      </view>
      <Foot />
    </StateView>
  </view>
</template>

<script setup>
import { computed } from 'vue'
import StateView from '../../utils/StateView.vue'
import Foot from '../../utils/Foot.vue'
import { useData } from '../../utils/useData'

const { env, state, savedAt, load } = useData('calendar', { days: 14 })
const d = computed(() => env.value?.data || {})
const win = computed(() => d.value.window || {})
const events = computed(() => d.value.events || [])
const grouped = computed(() => {
  const m = {}
  for (const e of events.value) (m[e.event_date || '日期未定'] = m[e.event_date || '日期未定'] || []).push(e)
  return Object.keys(m).map((day) => ({ day, list: m[day] }))
})
</script>

<style>
.day { font-weight: 600; margin: 12rpx 0 8rpx; }
.event { border-top: 1rpx solid #eef0f3; padding: 14rpx 0; }
.event-head { font-size: 22rpx; }
.event-title { font-weight: 600; margin: 6rpx 0; }
.cell { width: 50%; padding-top: 8rpx; font-size: 24rpx; }
.strong { font-weight: 600; }
.sub { font-size: 22rpx; }
</style>
