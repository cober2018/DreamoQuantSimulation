<template>
  <view>
    <view class="card">
      <view class="card-title">知数星耀</view>
      <view class="card-sub">免费的市场数据工具：指数、板块、宏观的整体数据，收盘后更新，只显示最新一天。不做个股，不提供投资建议。</view>
    </view>
    <view class="card">
      <view class="row" v-for="x in LINKS" :key="x.k" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="go(x.k)"><text>{{ x.t }}</text><text class="muted">›</text></view>
    </view>
    <view class="card">
      <view class="card-title">关注公众号</view>
      <view class="card-sub">微信搜索「知数Talk」</view>
      <view v-if="canOpen" class="card-sub art-link" hover-class="press" :hover-start-time="20" :hover-stay-time="70" @click="openArt">看「知数Talk」公众号文章 ›</view>
      <view class="card-sub">网页版有更多数据统计和分析工具：dk.dreamotech.cn</view>
    </view>
    <view class="foot">联系我们：business@dreamotech.cn</view>
  </view>
</template>

<script setup>
import { MP_ARTICLE_URL } from '../../utils/config'
import { canOpenArticle, openArticle } from '../../utils/article'

// 只有微信小程序里才可能打开公众号文章；H5 预览一律是纯文字
let wxApi = null
// #ifdef MP-WEIXIN
wxApi = typeof wx !== 'undefined' ? wx : null
// #endif
const canOpen = canOpenArticle(MP_ARTICLE_URL, wxApi)
const openArt = () => openArticle(MP_ARTICLE_URL, wxApi)
const LINKS = [{ k: 'data', t: '数据说明' }, { k: 'disclaimer', t: '免责声明' }, { k: 'terms', t: '用户协议' }, { k: 'privacy', t: '隐私政策' }]
const go = (k) => uni.navigateTo({ url: `/pages/doc/index?k=${k}` })
</script>

<style>
.art-link { color: #2f5d9b; }
</style>
