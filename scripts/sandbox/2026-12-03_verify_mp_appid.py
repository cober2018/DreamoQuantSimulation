"""小程序提审前的构建核对：AppID、正式网关地址。

- manifest.json：mp-weixin.appid 是用户给的正式 AppID（wx6ae8b1944a43d566，公开标识，不是密钥）；不再有 touristappid；
  顶层 appid（DCloud 的应用标识，只给 App 和 uniCloud 用）删掉了。
- 现场构建 mp-weixin：产物 project.config.json 的 appid 正确；网关地址默认是 https://dk.dreamotech.cn（不靠 .env，仓库忽略 .env.*）。
- H5 预览构建不带这个默认地址（走同源代理）。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-03_verify_mp_appid.py（需要 miniprogram/node_modules）
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MP = ROOT / "miniprogram"
APPID = "wx6ae8b1944a43d566"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


def main():
    m = json.loads((MP / "src/manifest.json").read_text(encoding="utf-8"))
    check("manifest：mp-weixin.appid 是正式 AppID", m.get("mp-weixin", {}).get("appid") == APPID, m.get("mp-weixin", {}).get("appid"))
    check("manifest：没有 touristappid，顶层空的 appid 已删", "touristappid" not in json.dumps(m) and "appid" not in m, list(m))
    src = (MP / "src/utils/config.js").read_text(encoding="utf-8")
    check("config.js：微信构建默认正式网关，VITE_API_BASE 可覆盖；H5 默认空", "// #ifdef MP-WEIXIN" in src
          and "|| 'https://dk.dreamotech.cn'" in src and "// #ifndef MP-WEIXIN" in src)
    if not (MP / "node_modules").exists():
        check("现场构建：需要 miniprogram/node_modules", False, "导出目录里把依赖目录链接过来")
        return finish()
    b = subprocess.run(["npm", "run", "build:mp-weixin"], cwd=MP, capture_output=True, text=True)
    out = MP / "dist/build/mp-weixin"
    check("现场构建 mp-weixin 成功", b.returncode == 0 and out.exists(), (b.stdout + b.stderr)[-200:])
    pc = json.loads((out / "project.config.json").read_text(encoding="utf-8"))
    check("产物 project.config.json：appid 是正式 AppID", pc.get("appid") == APPID, pc.get("appid"))
    cfg = (out / "utils/config.js").read_text(encoding="utf-8")
    check("产物网关地址：https://dk.dreamotech.cn", "https://dk.dreamotech.cn" in cfg, cfg[:120])
    hosts = sorted({h for p in out.rglob("*.js") for h in re.findall(r"https?://[A-Za-z0-9.-]+", p.read_text(encoding="utf-8", errors="replace"))})
    check("产物里请求的域名只有 dk.dreamotech.cn（提审前要配的 request 合法域名就这一个）",
          [h for h in hosts if "dreamotech" in h or "api" in h] == ["https://dk.dreamotech.cn"], hosts)
    check("产物里没有 touristappid", not any("touristappid" in p.read_text(encoding="utf-8", errors="replace")
                                           for p in out.rglob("*.json")))
    h = subprocess.run(["npm", "run", "build:h5"], cwd=MP, capture_output=True, text=True)
    h5 = MP / "dist/build/h5"
    # 只认带协议的网关地址：关于页有一行纯文字「dk.dreamotech.cn」（网页版入口，用户 12-04），不算请求地址
    check("H5 预览构建不带正式网关默认值（走同源代理）", h.returncode == 0 and not any(
        "https://dk.dreamotech.cn" in p.read_text(encoding="utf-8", errors="replace") for p in h5.rglob("*.js")))
    finish()


def finish():
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) and RESULTS else 1)


if __name__ == "__main__":
    main()
