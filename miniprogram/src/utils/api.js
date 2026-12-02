import { API_BASE } from './config'

// 小程序只读网关的公开接口（不登录、只有最新数据）。取到的数据存在手机里，网络不通时显示上次的数据并标明时间
const KEY = (path, params) => `pub:${path}?${Object.keys(params).sort().map((k) => `${k}=${params[k]}`).join('&')}`

export function pubGet(path, params = {}) {
  return new Promise((resolve) => {
    uni.request({
      url: `${API_BASE}/api/v1/public/${path}`, method: 'GET', data: params,
      success: (r) => {
        const ok = r.statusCode >= 200 && r.statusCode < 300
        if (ok) uni.setStorageSync(KEY(path, params), { at: Date.now(), data: r.data })
        resolve({ ok, status: r.statusCode, data: r.data || {} })
      },
      fail: () => {
        const saved = uni.getStorageSync(KEY(path, params))
        resolve(saved ? { ok: true, status: 200, data: saved.data, savedAt: saved.at } : { ok: false, status: 0, data: {} })
      },
    })
  })
}
