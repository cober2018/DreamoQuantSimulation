// 用户协议、隐私政策的正文数据结构，以及两份文档各自的生效日期（哪份正文改了就只改那份的日期）
// ZS-149：随整条发布统一改成发布日（暂定 2026-12-03，推迟就一起改，同时改 backend access/service.py 的 TERMS_VERSION 和小程序 docs.js 的 EFFECTIVE）
export const TERMS_EFFECTIVE_DATE = '2026-12-03'
export const PRIVACY_EFFECTIVE_DATE = '2026-12-05'

export type Block = string | { list: string[] } | { table: { head: string[]; rows: string[][] } }
export type LegalDoc = { title: string; meta: string; sections: { h: string; body: Block[] }[] }
