<template>
  <view>
    <StateView :state="state" :env="env" :saved-at="savedAt" @retry="load">
      <!-- 日期条：每天一格，带当天事件数；点一天只看那天，再点一次看全部 -->
      <scroll-view scroll-x class="days" :show-scrollbar="false">
        <view class="days-in">
          <view v-for="g in grouped" :key="g.day" :class="['dchip', g.day === pickDay ? 'on' : '']" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="pickDay = pickDay === g.day ? '' : g.day">
            <view class="dweek">{{ week(g.day) }}</view>
            <view class="dnum">{{ g.day.slice(8) || '—' }}</view>
            <view class="dcount">{{ g.list.length }} 项</view>
          </view>
        </view>
      </scroll-view>
      <view class="sec">
        <view class="sec-head">
          <text class="sec-title">宏观与行业日历</text>
          <text class="sec-sub">{{ win.start_date || '—' }} 至 {{ win.end_date || '—' }}</text>
        </view>
        <view v-if="!events.length" class="muted sub">这段时间没有登记的发布。</view>
        <view v-for="g in shown" :key="g.day" class="dgroup">
          <view class="dhead">{{ g.day.slice(5) }} {{ week(g.day) }}</view>
          <view class="ev" v-for="(e, n) in g.list" :key="n">
            <view class="ev-time">{{ e.event_time || '待定' }}</view>
            <view class="ev-main">
              <view class="ev-title">
                <text :class="['flag', FLAG[e.country] ? 'flag-' + FLAG[e.country] : '']">{{ e.country || '—' }}</text>
                <text :class="['kind', e.category === '行业事件' ? 'kind-ind' : '']">{{ e.category === '行业事件' ? '行业' : '宏观' }}</text>
                {{ e.title || '—' }}
              </view>
              <view class="ev-vals" v-if="e.category !== '行业事件' && ('previous_value' in e || 'actual_value' in e)">
                <text v-if="'previous_value' in e">前值 {{ e.previous_value || '—' }}</text>
                <text v-if="'actual_value' in e" class="ev-act">公布 <text class="strong">{{ e.actual_value || '未公布' }}</text></text>
              </view>
            </view>
          </view>
        </view>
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

// 从「宏观」页拆出来单独成页（用户 12-03）；取数和范围不变
const { env, state, savedAt, load } = useData('calendar', { days: 14 })
const d = computed(() => env.value?.data || {})
const win = computed(() => d.value.window || {})
const events = computed(() => d.value.events || [])
const grouped = computed(() => {
  const m = {}
  for (const e of events.value) (m[e.event_date || '日期未定'] = m[e.event_date || '日期未定'] || []).push(e)
  return Object.keys(m).map((day) => ({ day, list: m[day] }))
})
const pickDay = ref('')
const shown = computed(() => (pickDay.value ? grouped.value.filter((g) => g.day === pickDay.value) : grouped.value))
const FLAG = { 中国: 'cn', 美国: 'us' }
const W = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
const week = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ''); return m ? W[new Date(+m[1], +m[2] - 1, +m[3]).getDay()] : '' }
</script>

<style>
.sub { font-size: 22rpx; }
.days { white-space: nowrap; margin-top: 16rpx; }
.days-in { display: inline-flex; padding: 0 16rpx; }
.dchip { display: inline-block; width: 104rpx; margin-right: 12rpx; padding: 12rpx 0; text-align: center; background: #fff; border-radius: 14rpx; transition: background 200ms, color 200ms; }
.dchip.on { background: #2f5d9b; color: #fff; }
.dweek { font-size: 20rpx; opacity: 0.75; }
.dnum { font-size: 34rpx; font-weight: 700; line-height: 1.2; }
.dcount { font-size: 18rpx; opacity: 0.7; }
.dgroup + .dgroup { margin-top: 10rpx; }
.dhead { font-size: 24rpx; font-weight: 600; color: #2f5d9b; padding: 8rpx 0; }
.ev { display: flex; padding: 12rpx 0; border-top: 1rpx solid #f0f2f5; }
.ev-time { width: 76rpx; flex-shrink: 0; font-size: 20rpx; color: #9aa3b2; padding-top: 4rpx; font-variant-numeric: tabular-nums; }
.ev-main { flex: 1; min-width: 0; }
.ev-title { font-size: 25rpx; line-height: 1.45; color: #1c2330; }
.flag { font-size: 18rpx; padding: 2rpx 8rpx; border-radius: 6rpx; margin-right: 6rpx; background: #eef0f3; color: #6b7484; }
.flag-cn { background: #fdecea; color: #b52a22; }
.flag-us { background: #e7eef9; color: #2f5d9b; }
.kind { font-size: 18rpx; padding: 2rpx 8rpx; border-radius: 6rpx; margin-right: 8rpx; background: #f3f4f6; color: #6b7484; }
.kind-ind { background: #fff3dc; color: #8a5a00; }
.ev-vals { font-size: 20rpx; color: #6b7484; margin-top: 4rpx; }
.ev-act { margin-left: 20rpx; }
.strong { font-weight: 600; color: #1c2330; }
</style>
