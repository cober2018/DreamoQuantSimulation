<template>
  <view class="card" v-if="doc">
    <view class="card-title">{{ doc.title }}</view>
    <view v-if="doc.meta" class="card-sub">{{ doc.meta }}</view>
    <view v-if="doc.intro" class="para">{{ doc.intro }}</view>
    <view v-for="(it, i) in doc.items" :key="i" class="para"><text class="strong">{{ i + 1 }}. {{ it[0] }}：</text>{{ it[1] }}</view>
    <view v-if="doc.outro" class="para">{{ doc.outro }}</view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { DOCS } from '../../utils/docs'

const doc = ref(null)
onLoad((q) => {
  doc.value = DOCS[q.k] || DOCS.data
  uni.setNavigationBarTitle({ title: doc.value.title })
})
</script>

<style>
.para { line-height: 1.7; margin: 12rpx 0; }
.strong { font-weight: 600; }
</style>
