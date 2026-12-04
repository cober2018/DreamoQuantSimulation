"""ZM-4（用户 12-04）：小程序页脚和关于页可以打开「知数Talk」公众号文章。
- 地址写在 utils/config.js 的 MP_ARTICLE_URL；为空、或基础库没有 wx.openOfficialAccountArticle 时退回纯文字，不报错、不弹窗。
- 不加复制链接、web-view，不收集信息，隐私声明不动。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-04_verify_zm4_article.py（构建检查需要 miniprogram/node_modules）
"""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MP = ROOT / "miniprogram"
SRC = MP / "src"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)))


NODE_TEST = r"""
import { canOpenArticle, openArticle } from '%s';
const calls = [];
const wx = { openOfficialAccountArticle: (o) => { calls.push(o.url); o.fail && o.fail({ errMsg: 'x' }); } };
const out = {
  empty: canOpenArticle('', wx),
  noApi: canOpenArticle('https://mp.weixin.qq.com/s/abc', {}),
  noWx: canOpenArticle('https://mp.weixin.qq.com/s/abc', null),
  ok: canOpenArticle('https://mp.weixin.qq.com/s/abc', wx),
  openEmpty: openArticle('', wx),
  openOk: openArticle('https://mp.weixin.qq.com/s/abc', wx),
  calls,
};
console.log(JSON.stringify(out));
"""


def main():
    cfg = (SRC / "utils/config.js").read_text(encoding="utf-8")
    m = re.search(r"export const MP_ARTICLE_URL = import\.meta\.env\.VITE_MP_ARTICLE_URL \|\| '([^']*)'", cfg)
    check("config.js 有 MP_ARTICLE_URL 常量（不走后台配置）", m is not None)
    url = m.group(1) if m else None
    check("文章地址为空，或是公众号文章地址 https://mp.weixin.qq.com/",
          url == "" or (url or "").startswith("https://mp.weixin.qq.com/"), url)

    r = subprocess.run(["node", "--input-type=module", "-e", NODE_TEST % (SRC / "utils/article.js").as_posix()],
                       capture_output=True, text=True)
    try:
        t = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        t = {}
    check("地址为空：不显示可点入口（纯文字），点了也不调接口", t.get("empty") is False and t.get("openEmpty") is False, t or r.stderr[-300:])
    check("基础库没有 openOfficialAccountArticle、或不在微信里：退回纯文字", t.get("noApi") is False and t.get("noWx") is False, t)
    check("有地址且有接口：显示入口，点击时用这个地址调 openOfficialAccountArticle；失败只记控制台、不抛错",
          t.get("ok") is True and t.get("openOk") is True and t.get("calls") == ["https://mp.weixin.qq.com/s/abc"], t)

    for rel in ("utils/Foot.vue", "pages/about/index.vue"):
        s = (SRC / rel).read_text(encoding="utf-8")
        check(f"{rel}：可点入口只在 canOpen 时出现，并绑定点击和按压态",
              re.search(r'v-if="canOpen"[^>]*hover-class="press"[^>]*@click="openArt"', s) is not None)
        check(f"{rel}：wx 只在 #ifdef MP-WEIXIN 里取（H5 不碰 wx）",
              re.search(r"// #ifdef MP-WEIXIN\s*\nwxApi = typeof wx !== 'undefined' \? wx : null\s*\n// #endif", s) is not None)
    foot = (SRC / "utils/Foot.vue").read_text(encoding="utf-8")
    check("页脚：没有地址时还是原来的纯文字「关注公众号「知数Talk」」", '<view v-else>关注公众号「知数Talk」</view>' in foot)
    allsrc = "\n".join(p.read_text(encoding="utf-8") for p in SRC.rglob("*.vue")) + "\n".join(p.read_text(encoding="utf-8") for p in SRC.rglob("*.js"))
    check("没有加复制链接、web-view、uni.showModal/showToast 一类弹窗",
          not any(k in allsrc for k in ("setClipboardData", "<web-view", "showModal", "showToast")))

    if (MP / "node_modules").exists():
        b = subprocess.run(["npm", "run", "build:mp-weixin"], cwd=MP, capture_output=True, text=True)
        out = MP / "dist/build/mp-weixin"
        app = json.loads((out / "app.json").read_text(encoding="utf-8")) if (out / "app.json").exists() else {}
        cfgj = json.loads((out / "project.config.json").read_text(encoding="utf-8")) if (out / "project.config.json").exists() else {}
        js = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in out.rglob("*.js"))
        hosts = sorted(set(re.findall(r"https://[a-z0-9.-]+\.[a-z]{2,}", js)))
        check("构建通过；app.json 5 个页面，标签栏 全球/板块/日历/关于", b.returncode == 0 and app.get("pages") == [
            "pages/global/index", "pages/industry/index", "pages/calendar/index", "pages/about/index", "pages/doc/index"]
              and [x["text"] for x in app.get("tabBar", {}).get("list", [])] == ["全球", "板块", "日历", "关于"], b.stderr[-300:])
        check("appid 是 wx6ae8b1944a43d566", cfgj.get("appid") == "wx6ae8b1944a43d566", cfgj.get("appid"))
        check("产物里请求的域名只有 https://dk.dreamotech.cn",
              [h for h in hosts if "dreamotech" in h or "api" in h] == ["https://dk.dreamotech.cn"], hosts)
        if url == "":
            built_cfg = (out / "utils/config.js").read_text(encoding="utf-8") if (out / "utils/config.js").exists() else ""
            check("地址为空的正式包：文章地址编译为空串，入口走纯文字（canOpenArticle 为假）",
                  re.search(r'VITE_MP_ARTICLE_URL\|\|""', built_cfg) is not None, built_cfg[:160])
        # 带测试地址再构建一次：可点入口要接到 openOfficialAccountArticle；构建完恢复成正式包
        test_url = "https://mp.weixin.qq.com/s/zm4-test"
        t2 = subprocess.run(["npm", "run", "build:mp-weixin"], cwd=MP, capture_output=True, text=True,
                            env={**__import__("os").environ, "VITE_MP_ARTICLE_URL": test_url})
        js2 = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in out.rglob("*.js"))
        foot2 = (out / "utils/Foot.wxml").read_text(encoding="utf-8") if (out / "utils/Foot.wxml").exists() else ""
        check("有地址时：产物带着 openOfficialAccountArticle 和这个地址，页脚入口绑定了点击",
              t2.returncode == 0 and "openOfficialAccountArticle" in js2 and test_url in js2 and "bindtap" in foot2 and "公众号文章" in foot2,
              t2.stderr[-200:])
        subprocess.run(["npm", "run", "build:mp-weixin"], cwd=MP, capture_output=True, text=True)
    else:
        check("小程序构建检查（跳过：没有 miniprogram/node_modules）", False, "跳过")

    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    raise SystemExit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
