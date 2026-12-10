"""ST 涨跌幅规则更正（12-09 总控派）：沪深主板 ST、*ST 自 2026-07-06 起与主板一致为 10%（上证发〔2026〕41 号 3.3.13 条）。
复盘方法论包不能再写 5%，也不能再有「ST 股的 5% 涨停占比」这句。中台 methods_v1.py 那段由 c3 另改，两边要一字不差，这里只查本仓库。
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
pack_text = (ROOT / "web/src/review/pack.v1.json").read_text(encoding="utf-8")
pack = json.loads(pack_text)
rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


check("1a 方法论包版本 1.1.2", pack["pack_version"] == "1.1.2", pack["pack_version"])
check("1b 不再写「ST、*ST）为 5%」", "（ST、*ST）为 5%" not in pack_text)
check("1c 写明 2026-07-06 起与主板一致为 10%，并注明此前为 5%",
      "（ST、*ST）自 2026-07-06 起与主板一致为 10%（此前为 5%）" in pack_text)
check("1d 不再有「ST 股的 5% 涨停占比」", "ST 股的 5%" not in pack_text)
check("1e 全包不再出现 ST 与 5% 同句（除注明「此前为 5%」）",
      not any("ST" in s and "5%" in s and "此前为 5%" not in s for s in pack_text.split("。")))

ok_all = all(ok for _, ok, _ in rows)
for name, ok, detail in rows:
    print(f"| {name} | {'✅' if ok else '❌ ' + str(detail)} |")
print(f"{sum(ok for _, ok, _ in rows)}/{len(rows)} 通过")
sys.exit(0 if ok_all else 1)
