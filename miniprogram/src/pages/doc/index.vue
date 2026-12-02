<template>
  <view class="card" v-if="doc">
    <view class="card-title">{{ doc.title }}</view>
    <view v-if="doc.meta" class="card-sub">{{ doc.meta }}</view>
    <view v-if="doc.intro" class="para">{{ doc.intro }}</view>
    <view v-for="(it, i) in doc.items" :key="i" class="para"><text class="strong">{{ i + 1 }}. {{ it[0] }}：</text>{{ it[1] }}</view>
    <view v-if="doc.table" class="tbl">
      <view class="row muted sub"><text class="c1">数据</text><text class="c2">来源</text><text class="c3">更新</text></view>
      <view v-for="r in doc.table" :key="r[0]" class="row sub"><text class="c1">{{ r[0] }}</text><text class="c2">{{ r[1] }}</text><text class="c3">{{ r[2] }}</text></view>
    </view>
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
.tbl { margin: 16rpx 0; }
.c1 { width: 42%; } .c2 { width: 30%; } .c3 { width: 28%; text-align: right; }
.sub { font-size: 24rpx; }
</style>
