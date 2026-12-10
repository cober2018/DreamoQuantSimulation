"""ZS-160（总控 12-05 上线检查）：网页版上线前的文案和隐私政策。只改文字，不动功能。
- 首页「六个数据页」改「五个」（历史回看页已拆，PAGES 里只有 5 个），清掉 intro/content.ts 里没用的 history 条目。
- 关于页去掉内部备注和开发术语（数据中台、上游、白名单、单位待确认）；行业表脚注、数据暂缺提示同样处理。
- /docs、/blog、/mp、/forgot-password：nginx 已经对它们发 X-Robots-Tag: noindex（ZS-150 的 map），这里核对配置没被改掉。
- 隐私政策：收集表加微信标识（openid）；写明可以复制个人信息、怎么撤回同意；订单与付款记录至少保存 3 年。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-05_verify_zs160_copy_privacy.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web/src"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)))


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


def verify_five_pages():
    catalog = read("web/src/lib/pageCatalog.ts")
    keys = re.findall(r"\{ key: '(\w+)'", catalog)
    check("PAGES 里是 5 个数据页，没有 history", len(keys) == 5 and "history" not in keys, keys)
    content = read("web/src/intro/content.ts")
    landing = read("web/src/pages/Landing.tsx")
    check("首页说明和小标题都写「五个数据页」，不再有「六个」",
          "五个数据页按交易日更新" in content and "五个数据页，按交易日更新" in landing
          and "六个" not in content and "六个" not in landing)
    for name in ("PAGE_TEXT", "AT", "INDICATORS", "EXTRA"):
        m = re.search(rf"export const {name}\b[^=]*= \{{(.*?)\n?\}}\n", content, re.S)
        got = re.findall(r"(?:^|[\s,{])(\w+): ", m.group(1)) if m else None
        check(f"content.ts 的 {name} 只有 PAGES 里的页（没有 history）",
              got is not None and "history" not in got and set(got) <= set(keys)
              and (name == "EXTRA" or set(got) == set(keys)), got)


def verify_about():
    about = read("web/src/pages/About.tsx")
    shown = "\n".join(l for l in about.splitlines() if not l.strip().startswith("//"))
    bad = [w for w in ("数据中台", "上游", "白名单", "单位待", "0.015") if w in shown]
    check("关于页没有内部备注和开发术语（数据中台、上游、白名单、单位待确认、小数口径例子）", not bad, bad)
    check("首板溢价只写「历史观察值，不代表未来收益」", "['首板溢价', '历史观察值，不代表未来收益']" in about)
    table = read("web/src/components/industries/IndustryTable.tsx")
    frame = read("web/src/components/shell/PageFrame.tsx")
    check("（范围外两处，总控 12-05 同意一起改）行业表脚注、数据暂缺提示不再有数据中台、上游、小数口径",
          not any(w in t for t in (table, frame) for w in ("以数据中台定义", "小数口径换算", "上游数据维护中"))
          and "（数据整理中）" in frame)   # 行业表脚注 12-06 起（ZS-161 第 2 点）连「数据提供方」也不写
    check("平台定位第二段改成用户角度，并保留「个别交易日可能暂缺，会如实标注」",
          "数据由梦氧科技的数据平台每个交易日整理" in about and "个别交易日可能暂缺" in about and "数据暂缺" in about)


def verify_noindex():
    conf = read("deploy/dk/nginx/dk.dreamotech.cn.conf")
    m = re.search(r"map \$request_uri \$dk_robots \{(.*?)\}", conf, re.S)
    body = m.group(1) if m else ""
    check("nginx：默认 noindex，只有价格、关注、协议、隐私和文档（12-11，只认已知篇名）例外",
          '"noindex"' in body and "~^/(pricing|terms|privacy|follow|docs(/(" in body
          and not re.search(r"blog|\bmp\b|forgot", body), body.strip())
    spa = re.search(r"location ~ \^/\(pricing\|terms\|privacy\|follow\|mp\|docs\|blog\|login\|forgot-password\|[^)]*\)/\?\$ \{(.*?)\n    \}", conf, re.S)
    check("nginx：/mp、/docs、/blog、/forgot-password 走带 X-Robots-Tag 的前端路由",
          bool(spa) and "add_header X-Robots-Tag $dk_robots always;" in spa.group(1))
    site = read("web/seo/site.mjs")
    pub = re.findall(r"\{ path: '([^']+)'", site)
    check("sitemap 公开页里没有 /blog、/mp、/forgot-password（文档 12-11 放行）", not {"/blog", "/mp", "/forgot-password"} & set(pub), pub)


def verify_privacy():
    p = read("web/src/legal/privacy.ts")
    check("收集表有微信标识（openid）一行：什么时候收集、用来识别账号和绑定会员",
          "['微信标识（openid）', '用微信登录小程序时', '识别账号、绑定会员" in p)
    store = read("backend/insight_api/access/store.py") + read("backend/insight_api/access/routes.py")
    check("（自检）后端只存 openid，没有 unionid、昵称、头像（隐私政策据此只写 openid）",
          "wechat_openid" in store and not re.search(r"unionid|nickname|avatar", store, re.I))
    check("第 5 条写明可以复制个人信息（个保法第四十五条）", "查阅、复制、更正" in p and "个人信息副本" in p)
    check("第 5 条写明怎么撤回同意（个保法第十五条）：注销账号或发邮件", "撤回同意" in p and "注销账号即撤回" in p)
    check("订单与付款记录改为至少保存 3 年，不再写「长期保存」", "至少保存 3 年" in p and "长期保存" not in p)


def main():
    verify_five_pages()
    verify_about()
    verify_noindex()
    verify_privacy()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    raise SystemExit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
