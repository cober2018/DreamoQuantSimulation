import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { pubGet } from './api'

// 页面通用取数：返回信封；暂未开放、无数据、繁忙、不可用由 StateView 渲染对应提示
export function useData(path, params = {}) {
  const env = ref(null)
  const state = ref('loading') // loading | closed | busy | error | empty | ready
  const savedAt = ref(null)
  async function load() {
    state.value = 'loading'
    const r = await pubGet(path, typeof params === 'function' ? params() : params)
    savedAt.value = r.savedAt || null
    if (r.status === 403 || r.status === 404) { state.value = 'closed'; return }
    if (r.status === 429) { state.value = 'busy'; return }
    if (!r.ok || r.data.status === 'upstream_error') { state.value = 'error'; return }
    env.value = r.data
    state.value = r.data.status === 'empty' ? 'empty' : 'ready'
  }
  onShow(load)
  return { env, state, savedAt, load }
}
