<template>
  <view>
    <view v-if="savedAt" class="note">网络不通，显示的是 {{ time(savedAt) }} 取到的数据。</view>
    <view v-if="state === 'loading'" class="state">加载中…</view>
    <view v-else-if="state === 'closed'" class="state">这部分数据暂未开放</view>
    <view v-else-if="state === 'busy'" class="state">
      <view>访问的人有点多，请稍后再试</view>
      <view class="btn ghost" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="$emit('retry')">重试</view>
    </view>
    <view v-else-if="state === 'empty'" class="state">今天的数据还没更新，晚上 21:30 以后再来看</view>
    <view v-else-if="state === 'error'" class="state">
      <view>数据暂时取不到，请稍后再试</view>
      <view class="btn ghost" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="$emit('retry')">重试</view>
    </view>
    <template v-else>
      <view v-if="gapItems.length" class="note">部分内容暂缺：{{ gapItems.join('、') }}。</view>
      <slot />
    </template>
  </view>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ state: String, env: Object, savedAt: Number })
defineEmits(['retry'])
const gapItems = computed(() => (props.env?.status === 'partial'
  ? [...new Set((props.env.gaps || []).map((g) => g.item).filter(Boolean))] : []))
const time = (t) => { const d = new Date(t); return `${d.getMonth() + 1}月${d.getDate()}日 ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` }
</script>
