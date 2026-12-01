<template>
  <view>
    <view style="padding:24rpx 24rpx 0;display:flex;align-items:center"><image src="/static/zhishu-favicon.png" style="width:56rpx;height:56rpx;margin-right:12rpx" /><text style="font-size:34rpx;font-weight:600">知数星耀</text></view>
    <view class="card" v-if="!session.user">
      <view class="card-title">登录</view>
      <view class="card-sub">使用微信登录；首次登录需同意用户协议与隐私政策。</view>
      <view class="muted" style="font-size:24rpx">本平台提供市场数据与历史统计，仅供研究和学习参考，不构成任何投资建议、证券推荐或交易指令。数据可能存在延迟、缺失或误差，请以交易所及上市公司的官方披露为准。投资有风险，决策请独立判断。<text v-if="payOn()">会员可通过邀请码或联系客服线下开通。</text></view>
      <label style="display:flex;align-items:center;margin-top:16rpx" @click="terms = !terms">
        <checkbox :checked="terms" /> <text style="font-size:24rpx">我已阅读并同意用户协议与隐私政策</text>
      </label>
      <view class="btn" @click="login">微信登录</view>
      <view v-if="msg" class="note">{{ msg }}</view>
    </view>

    <view v-else>
      <view class="card">
        <view class="card-title">{{ session.user.username }}</view>
        <view class="card-sub">当前等级：{{ session.user.role_label }}
          <text v-if="trialText()"> · {{ trialText() }}</text>
          <text v-if="session.user.member_expires_at"> · 到期 {{ date(session.user.member_expires_at) }}（剩 {{ leftDays }} 天）</text></view>
        <view class="card-sub">可查看历史 {{ session.user.history_days }} 个交易日</view>
      </view>
      <view v-if="leftDays !== null && leftDays <= 7" class="note">会员将于 {{ leftDays }} 天后到期<text v-if="payOn()">，续期方式见下方会员套餐</text>。</view>
      <view v-if="payOn()" class="card">
        <view class="card-title">会员套餐</view>
        <view v-if="!plans.length" class="card-sub">暂未开放购买，如需开通请联系管理员。</view>
        <view class="row" v-for="p in plans" :key="p.id">
          <text>{{ p.name }}（{{ p.duration_days }} 天）</text><text>¥{{ (p.price_cents / 100).toFixed(2) }}</text>
        </view>
        <view class="card-sub" style="white-space:pre-wrap;margin-top:12rpx">{{ contact || '请联系管理员开通。' }}</view>
        <view class="muted" style="font-size:22rpx;margin-top:8rpx">付款后由管理员为您的账号（{{ session.user.username }}）开通，同等级续期从原到期日顺延。</view>
      </view>
      <view class="card">
        <view class="card-title">邀请码兑换</view>
        <input class="input" v-model="code" placeholder="XXXX-XXXX-XXXX" />
        <view class="btn" @click="redeem">兑换</view>
      </view>
      <view class="card">
        <view class="card-title">绑定网页账号</view>
        <view class="card-sub">绑定后与网页端共用等级与会员期限。</view>
        <input class="input" v-model="bindUser" placeholder="网页用户名" />
        <input class="input" v-model="bindPw" password placeholder="网页密码" />
        <view class="btn ghost" @click="bind">绑定</view>
      </view>
      <MorePages all />
      <view v-if="msg" class="note">{{ msg }}</view>
      <view class="btn ghost" style="margin:20rpx" @click="out">退出登录</view>
      <view class="btn ghost" style="margin:20rpx" @click="outAll">退出所有设备</view>
      <view class="muted" style="font-size:22rpx;margin:0 24rpx">退出所有设备会让所有网页、小程序上的登录失效，大模型客户端令牌也会一起失效。</view>
      <view v-if="session.user.role !== 'admin'" class="card">
        <view class="card-title">注销账号</view>
        <view class="card-sub">注销立即生效，不可恢复；所有设备的登录失效，剩余会员时长作废、不予退款。我们会删除用户名、微信绑定和匿名编号的对应关系，开通记录因记账需要保留但不再对应到你。</view>
        <view class="btn ghost" @click="removeAccount">注销账号</view>
      </view>
    </view>
    <view class="foot">{{ DISCLAIMER }}</view>
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { payOn, session, trialText, wechatLogin, signedRequest, logout, wxCode } from '../../utils/auth'
import { DISCLAIMER } from '../../utils/config'
import MorePages from '../../utils/MorePages.vue'

const terms = ref(false)
const msg = ref('')
const code = ref('')
const bindUser = ref('')
const bindPw = ref('')
const date = (t) => new Date(t * 1000).toLocaleDateString('zh-CN')
const plans = ref([])
const contact = ref('')
const leftDays = computed(() => (session.user?.member_expires_at
  ? Math.max(0, Math.ceil((session.user.member_expires_at * 1000 - Date.now()) / 86400000)) : null))
async function loadPlans() {
  if (!session.user) return
  // 管理员开通后无需重新登录: 进入"我的"即刷新等级与到期时间
  const me = await signedRequest('GET', '/api/v1/auth/me')
  if (me.ok) session.user = me.data
  if (!session.user?.payment_enabled) return
  const r = await signedRequest('GET', '/api/v1/plans')
  if (r.ok) { plans.value = r.data.items; contact.value = r.data.contact_text }
}
onShow(loadPlans)

async function login() {
  msg.value = ''
  const r = await wechatLogin(terms.value)
  if (!r.ok) msg.value = r.data.detail || (r.status === 503 ? '微信登录尚未开通' : '登录失败')
  else loadPlans()
}
async function redeem() {
  const r = await signedRequest('POST', '/api/v1/invite/redeem', {}, { code: code.value })
  if (r.ok) {
    msg.value = `兑换成功：${r.data.role_label}`
    const me = await signedRequest('GET', '/api/v1/auth/me')
    if (me.ok) session.user = me.data
  } else msg.value = r.data.detail || '兑换失败'
}
async function bind() {
  const r = await signedRequest('POST', '/api/v1/auth/wechat/bind', {}, { username: bindUser.value, password: bindPw.value })
  if (r.ok) { session.token = r.data.access_token; session.signKey = r.data.sign_key; session.user = r.data.user; msg.value = '绑定成功' }
  else msg.value = r.data.detail || '绑定失败'
}
async function out() { await logout() }
function removeAccount() {
  uni.showModal({
    title: '确定注销账号？',
    content: '注销立即生效，不可恢复。剩余会员时长作废，不予退款。确认后将用微信确认是本人。',
    confirmText: '注销',
    confirmColor: '#c0392b',
    success: async (m) => {
      if (!m.confirm) return
      let code
      try { code = await wxCode() } catch { msg.value = '微信确认失败，请重试'; return }
      const r = await signedRequest('POST', '/api/v1/account/delete', {}, { confirm: '注销', wx_code: code })
      if (!r.ok) { msg.value = r.data.detail || '注销失败'; return }
      uni.removeStorageSync('insight_rt')
      session.user = null; session.token = ''; session.signKey = ''
      msg.value = '账号已注销'
    },
  })
}
function outAll() {
  uni.showModal({
    title: '退出所有设备？',
    content: '本账号在所有网页、小程序上的登录都会失效，已生成的大模型客户端令牌也会失效。',
    confirmText: '全部退出',
    success: async (m) => {
      if (!m.confirm) return
      const r = await signedRequest('POST', '/api/v1/auth/logout-all')
      if (!r.ok) { msg.value = r.data.detail || '操作失败，请稍后再试'; return }
      await logout()
    },
  })
}
</script>
