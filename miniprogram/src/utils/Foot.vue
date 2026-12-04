<template>
  <view class="foot">
    <view>数据仅供参考，不构成投资建议。</view>
    <view class="link" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="go">数据说明 ›</view>
    <view v-if="canOpen" class="link" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="openArt">看「知数Talk」公众号文章 ›</view>
    <view v-else>关注公众号「知数Talk」</view>
  </view>
</template>

<script setup>
import { MP_ARTICLE_URL } from './config'
import { canOpenArticle, openArticle } from './article'

// 只有微信小程序里才可能打开公众号文章；H5 预览一律是纯文字
let wxApi = null
// #ifdef MP-WEIXIN
wxApi = typeof wx !== 'undefined' ? wx : null
// #endif
const canOpen = canOpenArticle(MP_ARTICLE_URL, wxApi)
const openArt = () => openArticle(MP_ARTICLE_URL, wxApi)
const go = () => uni.navigateTo({ url: '/pages/doc/index?k=data' })
</script>

<style>
.link { color: #2f5d9b; padding: 8rpx 0; }
</style>
