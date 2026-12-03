"""涨停、跌停口径「不含 ST」的说明文字（用户 12-03 定口径；中台口径 C 重算历史已完成，总控 12-03 要求上线）。

方案见 AiBrain 12_执行回执/涨跌停口径-不含ST-文案方案.md。总览原「涨跌停与炸板」面板已并进「近 60 日回看」，口径写在回看页脚。
涨跌家数、上涨占比、成交额是全市场口径，不加这句。小程序那部分在改版分支（feat/mp-redesign），不在这里查。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


def main():
    pm = (ROOT / "backend/insight_api/public_modules.py").read_text()
    th = (ROOT / "web/src/pages/Themes.tsx").read_text()
    ab = (ROOT / "web/src/pages/About.tsx").read_text()
    rb = (ROOT / "web/src/components/charts/ReviewBoard.tsx").read_text()
    hd = (ROOT / "web/src/components/site/HistoryDemo.tsx").read_text()
    LONG = "都只统计沪深 A 股，不含 ST、*ST 股票和北交所"
    check("网关名单口径 stock_list_scope", LONG in pm)
    check("题材页名单口径兜底文字", "只统计沪深 A 股，不含 ST、*ST 股票和北交所" in th)
    check("题材页三个数下面的小字", "单位：只；不含 ST、北交所。" in th)
    check("题材页涨停梯队、跌停梯队标题提示", th.count("（不含 ST、北交所）") == 4, th.count("（不含 ST、北交所）"))
    check("数据与内容说明页口径表", LONG in ab)
    check("总览回看页脚（原涨跌停面板）", "涨停、跌停、炸板不含 ST、北交所。" in rb)
    check("首页演示用自己的页脚（样例待重导），不受影响", "footer={" in hd)
    old = [p for p in (ROOT / "web/src").rglob("*.ts*") if "不含北交所" in p.read_text() and "ST" not in p.read_text()]
    check("网页里没有只写「不含北交所」的旧口径", not old, old)
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")


if __name__ == "__main__":
    main()
