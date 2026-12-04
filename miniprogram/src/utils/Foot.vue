<template>
  <view class="foot">
    <view>数据仅供参考，不构成投资建议。</view>
    <view class="link" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="go">数据说明 ›</view>
    <view>关注公众号「知数Talk」，看每天的市场解读。</view>
  </view>
</template>

<script setup>
const go = () => uni.navigateTo({ url: '/pages/doc/index?k=data' })
</script>

<style>
.link { color: #2f5d9b; padding: 8rpx 0; }
</style>
