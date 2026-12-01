// 用户协议、隐私政策的正文数据结构，以及两份文档各自的生效日期（哪份正文改了就只改那份的日期）
export const TERMS_EFFECTIVE_DATE = '2026-11-27'
export const PRIVACY_EFFECTIVE_DATE = '2026-12-01'   // ZS-140：第 1、5 条改写

export type Block = string | { list: string[] } | { table: { head: string[]; rows: string[][] } }
export type LegalDoc = { title: string; meta: string; sections: { h: string; body: Block[] }[] }
