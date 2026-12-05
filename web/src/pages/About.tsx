import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { PageHead } from '@/components/shell/PageHead'
import { Panel } from '@/components/shell/Panel'
import { Disclaimer } from '@/components/shell/Disclaimer'
import { HaloSegmented } from '@/components/fx/halo-segmented'
import { TrendTile } from '@/components/charts/TrendTile'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { getModule } from '@/lib/api'
import { useCan } from '@/lib/auth'

const SEL: Record<string, string> = { keep: '保留设计', exclude: '不迁入', pending: '待定' }
const V1: Record<string, string> = { delivered: '已交付', not_connected: '待接入', pending: '待审', excluded: '不提供' }
const FILTERS = [{ value: '', label: '全部' }, ...Object.entries(V1).map(([value, label]) => ({ value, label }))]
// 指标说明（ZS-161 第 2 点，用户 12-06）：只讲怎么读，加单位和范围；不写公式、表名、数据商
const DEFS: [string, string][] = [
  ['上涨占比', '越高表示当天上涨的股票越多，50% 左右为涨跌各半'],
  ['板块涨跌幅', '板块当天的涨跌，红涨绿跌'],
  ['成交额 / 资金净流入', '单位亿元；净流入为正表示流入多于流出'],
  ['上涨板块占比', '越高表示上涨的板块越多，用来看普涨还是分化'],
  ['成交额前十集中度', '越高表示成交越集中在少数板块'],
  ['资金与价格方向背离比例', '越高表示资金流向和涨跌方向不一致的板块越多'],
  ['相对旋转图坐标', '右上：相对强且在走强；右下：相对强但在走弱；左下：相对弱且在走弱；左上：相对弱但在走强'],
  ['行业级别', '行业板块分一级、二级、三级分开显示；概念、地域板块没有级别'],
  ['卖压相对强度', '0–100，越高表示卖压相对近期越大；单日跳动大，看粗线的趋势'],
  ['涨停、跌停的统计范围', '涨停、跌停个股名单以及涨停数、跌停数、炸板数、各梯队家数，都只统计沪深 A 股，不含 ST、*ST 股票和北交所'],
  ['涨停个股的行业分布', '按涨停个股所属行业归类，不是概念题材'],
  ['股债收益差', '越高表示股票相对国债的收益补偿越高；分位缺失表示历史样本不足'],
  ['首板溢价', '历史观察值，不代表未来收益'],
  ['市场预期', '第三方发布的经济数据预期值，非本平台预测'],
]

export function Component() {
  const isAdmin = useCan()('admin.console')
  const [filter, setFilter] = useState('')
  const q = useQuery({ queryKey: ['content-scope'], queryFn: () => getModule('meta/content-scope') })
  const items: any[] = useMemo(() => q.data?.items || [], [q.data])
  const shown = filter ? items.filter((i) => i.v1 === filter) : items
  return (
    <section>
      <PageHead title="数据与内容说明" />
      <div className="grid grid-cols-1 gap-4">
        <Panel title="平台定位">
          <p className="mb-2 text-sm leading-relaxed">本平台只提供证券信息汇总与历史数据统计：已发生的行情、成交、资金、估值、衍生品指标及事件日历事实。不提供证券品种选择、买卖时机、仓位配置或其他投资分析预测建议。</p>
          <p className="text-sm leading-relaxed text-ink-3">数据由梦氧科技的数据平台每个交易日整理。个别交易日可能暂缺，页面会如实标注“数据暂缺”，不会用其他日期的数据替代。</p>
        </Panel>

        {isAdmin && (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {Object.entries(V1).map(([k, l]) => <TrendTile key={k} label={l} value={items.filter((i) => i.v1 === k).length} format={{ maximumFractionDigits: 0 }} />)}
            </div>
            <Panel title={<>内容范围（CNT-001～039）<small className="ml-2 text-xs font-normal text-ink-3">仅管理员可见</small></>}
              action={<HaloSegmented items={FILTERS} value={filter} onValueChange={setFilter} translucent={false} className="[&_button]:whitespace-nowrap" />}>
              {q.isPending ? <p className="text-sm text-ink-3">加载中…</p> : (
                <Table>
                  <TableHeader><TableRow>{['编号', '原位置', '内容', '去留', '首版状态', '新页面', '说明'].map((h) => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader>
                  <TableBody>
                    {shown.map((i) => (
                      <TableRow key={i.id}>
                        <TableCell className="tnum">{i.id}</TableCell><TableCell>{i.source}</TableCell><TableCell className="whitespace-normal">{i.item}</TableCell>
                        <TableCell>{SEL[i.selection]}</TableCell><TableCell>{V1[i.v1]}</TableCell><TableCell>{i.page}</TableCell>
                        <TableCell className="min-w-56 whitespace-normal text-ink-3">{i.reason}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </Panel>
          </>
        )}

        <Panel title="指标说明">
          <Table>
            <TableHeader><TableRow>{['指标', '怎么读'].map((h) => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader>
            <TableBody>
              {DEFS.map((d) => <TableRow key={d[0]}><TableCell className="whitespace-nowrap">{d[0]}</TableCell><TableCell className="min-w-64 whitespace-normal">{d[1]}</TableCell></TableRow>)}
            </TableBody>
          </Table>
        </Panel>
      </div>
      <Disclaimer text={q.data?.disclaimer} />
    </section>
  )
}
