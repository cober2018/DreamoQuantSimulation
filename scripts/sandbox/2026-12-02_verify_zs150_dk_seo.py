"""ZS-150 知数产品站能被搜索引擎读到：用本机 nginx 跑生产配置的路由规则，实际请求每一类地址。

- 生产配置 deploy/dk/nginx/dk.dreamotech.cn.conf 的 443 server 块和 map 逐字使用，只替换：监听（443 ssl → 本机 http 端口）、
  去掉证书四行和 http2、root 指向这次构建的 web/dist、日志写到临时目录、网关端口 8090 → 测试网关端口。
- 对照：同样的方法跑改之前的配置（默认是发布前从线上只读拿下来的 fixtures/dk.dreamotech.cn.conf.before-zs150，缺 /mcp 段；
  --old 可另指定），
  比较登录后页面、/api、/mcp 的状态码和返回内容。
- 网关是本机起的测试网关（夹具数据，临时 SQLite），不连上游。
- ZS-151 加的：百度验证文件（只放行这一个文件名、内容和 sha256 一致）、/index.html 301 到 /、直接访问 /spa.html 404。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_zs150_dk_seo.py [--old 旧配置文件]
前提：web/dist 是这次 npm run build:prod 的产物（有 web/node_modules 时脚本会现场构建）；本机有 nginx。
"""
import hashlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS, SKIPPED = [], []
PROD_CONF = ROOT / "deploy/dk/nginx/dk.dreamotech.cn.conf"
DIST = ROOT / "web/dist"
# ZS-151：用户在百度搜索资源平台拿到的验证文件（32 字节），原样放在 web/public
BAIDU = "/baidu_verify_codeva-jVPYa6zS6z.html"
BAIDU_SHA256 = "dc40a11d05d86a93524e4dceecfc08f7e1712de7c8244381c9ad2f646eacb961"


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ------------------------------------------------------------------ 构建与站点源
def build():
    if not (ROOT / "web/node_modules").exists():
        SKIPPED.append("网页现场构建：web/node_modules 不存在，用现有 web/dist（导出目录里先 npm ci）")
        return
    b = subprocess.run(["npm", "run", "build:prod"], cwd=ROOT / "web", capture_output=True, text=True)
    check("网页现场构建（build:prod：预渲染、混淆、产物扫描）", b.returncode == 0 and "PRERENDER OK" in b.stdout
          and "SCAN OK" in b.stdout, b.stdout[-200:] + b.stderr[-200:])


def site():
    out = subprocess.run(["node", "--input-type=module", "-e",
                          f"import * as s from '{ROOT / 'web/seo/site.mjs'}'; console.log(JSON.stringify(s))"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def router_routes():
    """web/src/router.tsx 里的全部路由：(路径, 是否 public)。"""
    src = (ROOT / "web/src/router.tsx").read_text(encoding="utf-8")
    out = []
    for line in src.splitlines():
        for m in re.finditer(r"(?:path: '([^']+)'|dataPage\('([^']+)'\)|stub\('([^']+)')", line):
            path = next(g for g in m.groups() if g)
            if path == "*":
                continue
            public = "public: true" in line or m.group(3) is not None
            out.append((path, public))
    return out


# ------------------------------------------------------------------ 测试网关与 nginx
def start_gateway(port):
    _s = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
    suite = importlib.util.module_from_spec(_s)
    _s.loader.exec_module(suite)
    app = suite.make_app()
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=1)
            return server
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("测试网关没起来")


def local_conf(conf_text, port, gw_port, dist, tmp):
    """生产配置 → 本机配置：只换监听、证书、root、日志、网关端口，路由规则逐字保留。"""
    maps = re.findall(r"^map .*?^}\n", conf_text, flags=re.S | re.M)
    blocks = re.findall(r"^server \{.*?^}\n", conf_text, flags=re.S | re.M)
    srv = next(b for b in blocks if "listen 443" in b)
    srv = re.sub(r"^\s*listen \[::\]:443 ssl;\n", "", srv, flags=re.M)
    srv = re.sub(r"^\s*listen 443 ssl;", f"    listen 127.0.0.1:{port};", srv, flags=re.M)
    srv = re.sub(r"^\s*(http2 on|ssl_certificate|ssl_certificate_key|include /etc/letsencrypt|ssl_dhparam)[^\n]*\n", "", srv, flags=re.M)
    srv = srv.replace("root /opt/dk-insight/web/current;", f"root {dist};")
    srv = re.sub(r"access_log [^;]+;", f"access_log {tmp}/access.log;", srv)
    srv = re.sub(r"error_log [^;]+;", f"error_log {tmp}/error.log warn;", srv)
    srv = srv.replace("127.0.0.1:8090", f"127.0.0.1:{gw_port}")
    mime = next(p for p in ("/opt/homebrew/etc/nginx/mime.types", "/usr/local/etc/nginx/mime.types", "/etc/nginx/mime.types")
                if Path(p).exists())
    return f"""pid {tmp}/nginx.pid;
error_log {tmp}/error.log warn;
events {{ worker_connections 64; }}
http {{
    include {mime};
    default_type application/octet-stream;
    client_body_temp_path {tmp}/body; proxy_temp_path {tmp}/proxy; fastcgi_temp_path {tmp}/fcgi;
    uwsgi_temp_path {tmp}/uwsgi; scgi_temp_path {tmp}/scgi;
{''.join(maps)}
{srv}
}}
"""


class Nginx:
    def __init__(self, conf_text, gw_port, dist, label):
        self.tmp = Path(tempfile.mkdtemp(prefix=f"nginx-{label}-"))
        self.port = free_port()
        (self.tmp / "nginx.conf").write_text(local_conf(conf_text, self.port, gw_port, dist, self.tmp), encoding="utf-8")
        t = subprocess.run(["nginx", "-t", "-p", str(self.tmp), "-c", str(self.tmp / "nginx.conf")], capture_output=True, text=True)
        self.test_ok = t.returncode == 0
        self.test_out = t.stderr
        if self.test_ok:
            subprocess.run(["nginx", "-p", str(self.tmp), "-c", str(self.tmp / "nginx.conf")], check=True)
            time.sleep(0.3)

    def get(self, path, method="GET"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=b"{}" if method == "POST" else None,
                                     headers={"Content-Type": "application/json"} if method == "POST" else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode("utf-8", "replace")

    def raw(self, path):
        """不跟随跳转，返回 (状态码, Location, 头, 原始字节)。"""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        out = (r.status, r.getheader("Location"), dict(r.getheaders()), r.read())
        c.close()
        return out

    def stop(self):
        if self.test_ok:
            subprocess.run(["nginx", "-s", "stop", "-p", str(self.tmp), "-c", str(self.tmp / "nginx.conf")], capture_output=True)


def hdr(h, name):
    return next((v for k, v in h.items() if k.lower() == name.lower()), None)


# ------------------------------------------------------------------ 检查
def main():
    old_path = sys.argv[sys.argv.index("--old") + 1] if "--old" in sys.argv else None
    build()
    if shutil.which("nginx") is None:
        check("本机有 nginx（Homebrew）", False, "找不到 nginx")
        return finish()
    if not (DIST / "spa.html").exists():
        check("web/dist 是这次 build:prod 的产物", False,
              "web/dist/spa.html 不存在：先在 web 里 npm ci（有了 node_modules 脚本会自己构建），或者手动 npm run build:prod")
        return finish()
    S = site()
    spa = (DIST / "spa.html").read_text(encoding="utf-8")
    home_file = (DIST / "index.html").read_text(encoding="utf-8")
    nf = (DIST / "404.html").read_text(encoding="utf-8")
    routes = router_routes()
    SEO_FILES = {f"/{n}": (DIST / "seo" / f"{n}.html").read_text(encoding="utf-8")
                 for n in ("pricing", "follow", "terms", "privacy", "login", "docs") if (DIST / "seo" / f"{n}.html").exists()}
    check("（SEO2 + 12-11 文档）构建产出 6 个预渲染页（dist/seo/，含文档首页 /docs）", len(SEO_FILES) == 6, sorted(SEO_FILES))
    public = {p for p, pub in routes if pub}

    check("spa.html 是 vite 原样产物（没有首页静态正文、没有 canonical），给其他路由回退",
          '<div id="root"></div>' in spa and "canonical" not in spa and "<h1" not in spa)
    check("站点源：sitemap 里的公开页都是前端的公开路由", {p["path"] for p in S["PUBLIC_PAGES"]} <= public | {"/"},
          sorted({p["path"] for p in S["PUBLIC_PAGES"]} - public))

    gw_port = free_port()
    start_gateway(gw_port)
    new = Nginx(PROD_CONF.read_text(encoding="utf-8"), gw_port, DIST, "new")
    check("生产配置的路由规则 nginx -t 通过（本机）", new.test_ok, new.test_out[-300:])
    # 改之前：默认用发布前从线上只读拿下来的那份（scripts/sandbox/fixtures/dk.dreamotech.cn.conf.before-zs150，缺 /mcp 段）
    old_text = Path(old_path or ROOT / "scripts/sandbox/fixtures/dk.dreamotech.cn.conf.before-zs150").read_text(encoding="utf-8")
    # 改之前：root 下只有 vite 原样的 index.html（= spa.html）
    old_dist = Path(tempfile.mkdtemp(prefix="dist-old-"))
    shutil.copytree(DIST, old_dist, dirs_exist_ok=True)
    for f in ("spa.html", "404.html", "sitemap.xml", "llms.txt"):
        (old_dist / f).unlink()
    shutil.rmtree(old_dist / "seo", ignore_errors=True)
    (old_dist / "index.html").write_text(spa, encoding="utf-8")
    (old_dist / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    old = Nginx(old_text, gw_port, old_dist, "old")
    if not (new.test_ok and old.test_ok):
        new.stop(), old.stop()
        return finish()
    try:
        # 首页
        st, h, body = new.get("/")
        check("首页：200，不执行 JS 的 HTML 里有 H1「知数星耀」", st == 200 and "<h1" in body and f">{S['NAME']}</h1>" in body, st)
        check("首页：是什么 / 给谁 / 不做什么三段都在，写明不构成投资建议",
              all(s["p"] in body for s in S["SECTIONS"]) and "不构成投资建议" in body)
        check("首页：canonical、OG（title、description、url、image）", all(x in body for x in (
            'rel="canonical" href="https://dk.dreamotech.cn/"', 'property="og:title"', 'property="og:description"',
            'property="og:url"', 'property="og:image"')))
        check("首页：回链公司介绍页、试用入口", S["COMPANY_PAGE"] in body and 'href="/login?mode=register"' in body)
        check("首页：没有 noindex", hdr(h, "X-Robots-Tag") is None)
        check("首页：React 挂载点照旧（createRoot 替换 #root 里的静态块），脚本引用和壳页一致",
              re.findall(r'<script[^>]+src="([^"]+)"', body) == re.findall(r'<script[^>]+src="([^"]+)"', spa)
              and '<div id="root">' in body)

        # ZS-151：/index.html 301 到 /；壳页 /spa.html 直接访问 404，内部回退照旧
        bad = {q: r[:2] for q in ("/index.html", "/index.html?x=1")
               if (r := new.raw(q))[:2] != (301, f"http://127.0.0.1:{new.port}/")}
        check("（ZS-151）直接访问 /index.html（含带参数）301 跳到 /", not bad, bad)
        st, h, body = new.get("/spa.html")
        check("（ZS-151）直接访问 /spa.html 404，返回 404 页（不再 200 空壳）", st == 404 and body == nf, st)

        # ZS-151：百度验证文件只放行这一个文件名
        st, _, h, raw = new.raw(BAIDU)
        src = (ROOT / "web/public" / BAIDU[1:]).read_bytes()
        check("（ZS-151）百度验证文件：200，内容和 sha256 与用户给的文件一致，没有 noindex",
              st == 200 and raw == src and hashlib.sha256(raw).hexdigest() == BAIDU_SHA256 and len(raw) == 32
              and hdr(h, "X-Robots-Tag") is None, (st, hashlib.sha256(raw).hexdigest(), hdr(h, "X-Robots-Tag")))
        bad = {q: r[0] for q in ("/baidu_verify_codeva-other.html", "/baidu_verify_x.html", BAIDU + "/",
                                 "/baidu_verify_codeva-jVPYa6zS6z.txt")
               if ((r := new.get(q))[0], r[2]) != (404, nf)}
        check("（ZS-151）其他 baidu_verify_* 路径照旧 404", not bad, bad)

        # sitemap、robots、llms
        st, h, body = new.get("/sitemap.xml")
        locs = [e.text for e in ET.fromstring(body).iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")] if st == 200 else []
        check("/sitemap.xml：200，Content-Type application/xml，真正的 urlset",
              st == 200 and hdr(h, "Content-Type", ).startswith("application/xml") and locs, (st, hdr(h, "Content-Type")))
        bad = []
        for u in locs:
            s2, h2, _ = new.get(u.replace("https://dk.dreamotech.cn", ""))
            if s2 != 200 or hdr(h2, "X-Robots-Tag"):
                bad.append((u, s2, hdr(h2, "X-Robots-Tag")))
        check("sitemap 里每个地址都 200，且没有 noindex", locs and not bad, bad)
        doc_paths = re.findall(r"\{ path: '(/docs[^']*)'", (ROOT / "web/seo/site.mjs").read_text(encoding="utf-8"))
        doc_paths = [d for d in doc_paths if d != "/docs/mcp"]  # 12-11：MCP 上线前不进 sitemap（site.mjs 的 indexable: false）
        check("sitemap 只列公开页：首页、价格、关注、协议、隐私，加上文档（12-11）",
              sorted(u.replace("https://dk.dreamotech.cn", "") for u in locs) == sorted(["/", "/pricing", "/follow", "/terms", "/privacy"] + doc_paths), locs)
        st, h, body = new.get("/robots.txt")
        check("/robots.txt：text/plain，允许抓取并声明 Sitemap",
              st == 200 and hdr(h, "Content-Type").startswith("text/plain") and "Allow: /" in body
              and "Sitemap: https://dk.dreamotech.cn/sitemap.xml" in body, (st, body[:80]))
        st, h, body = new.get("/llms.txt")
        check("/llms.txt：text/plain; charset=utf-8，纯文本说明（三段、入口、免责声明）",
              st == 200 and hdr(h, "Content-Type") == "text/plain; charset=utf-8" and S["NAME"] in body
              and all(s["p"] in body for s in S["SECTIONS"]) and S["COMPANY_PAGE"] in body and "<html" not in body,
              (st, hdr(h, "Content-Type")))

        # SEO2（12-04）：sitemap 里每个地址的初始 HTML（不执行 JS）都要有独立 title、指向自身的 canonical、一个 H1 和正文
        def root_text(html):
            m = re.search(r'<div id="root">(.*?)</div>\s*</body>', html, re.S)
            return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", m.group(1))) if m else ""
        titles, bad = {}, []
        for u in locs:
            path = u.replace("https://dk.dreamotech.cn", "")
            s2, h2, b2 = new.get(path)
            t = re.search(r"<title>([^<]*)</title>", b2)
            titles[path] = t.group(1) if t else None
            canon = re.search(r'<link rel="canonical" href="([^"]+)"', b2)
            h1s = re.findall(r"<h1[^>]*>([^<]+)</h1>", b2)
            if not (s2 == 200 and canon and canon.group(1) == u and len(h1s) == 1 and len(root_text(b2)) >= 60
                    and 'name="robots"' not in b2 and hdr(h2, "Cache-Control") == "no-cache"):
                bad.append((path, s2, canon and canon.group(1), h1s, len(root_text(b2)), hdr(h2, "Cache-Control")))
        check("（SEO2）sitemap 每个地址：200、canonical 指向自身、恰好一个 H1、正文不少于 60 字、no-cache、没有 noindex", locs and not bad, bad)
        check("（SEO2）sitemap 里每个地址的 title 都不一样", len(set(titles.values())) == len(titles) and None not in titles.values(), titles)
        # 挂载前后 H1 不跳字：静态 H1 和页面组件用的是同一份文字
        terms_src = (ROOT / "web/src/legal/terms.ts").read_text(encoding="utf-8")
        priv_src = (ROOT / "web/src/legal/privacy.ts").read_text(encoding="utf-8")
        types_src = (ROOT / "web/src/legal/types.ts").read_text(encoding="utf-8")
        content_src = (ROOT / "web/src/intro/content.ts").read_text(encoding="utf-8")
        want_h1 = {"/terms": re.search(r"title: '([^']+)'", terms_src).group(1),
                   "/privacy": re.search(r"title: '([^']+)'", priv_src).group(1),
                   "/follow": re.search(r"export const FOLLOW = \{[^}]*title: '([^']+)'", content_src, re.S).group(1),
                   # ZS-163 起价格页 H1 取自 intro/pricing.ts 的 PRICING_HERO.title，静态页同源
                   "/pricing": re.search(r"PRICING_HERO = \{.*?title: '([^']+)'", (ROOT / "web/src/intro/pricing.ts").read_text(encoding="utf-8"), re.S).group(1)}
        pricing_tsx = (ROOT / "web/src/pages/Pricing.tsx").read_text(encoding="utf-8")
        got_h1 = {k: (re.findall(r"<h1[^>]*>([^<]+)</h1>", new.get(k)[2]) or [None])[0] for k in want_h1}
        check("（SEO2）静态 H1 和挂载后页面的 H1 文字一致（协议、隐私、关注取同一份源，价格页对照 Pricing.tsx）",
              got_h1 == want_h1 and ">{PRICING_HERO.title}</h1>" in pricing_tsx, (got_h1, want_h1))
        eff = dict(re.findall(r"export const (TERMS|PRIVACY)_EFFECTIVE_DATE = '([^']+)'", types_src))
        tb, pb = new.get("/terms")[2], new.get("/privacy")[2]
        check("（SEO2）协议、隐私静态全文和页面同一版本（生效日期一致），各节标题齐全",
              f"生效日期：{eff['TERMS']}" in tb and f"生效日期：{eff['PRIVACY']}" in pb
              and all(f">{h}</h2>" in tb for h in re.findall(r"\{ h: '([^']+)'", terms_src))
              and all(f">{h}</h2>" in pb for h in re.findall(r"\{ h: '([^']+)'", priv_src)), eff)
        snap = json.loads((ROOT / "web/seo/pricing.json").read_text(encoding="utf-8"))
        pb2 = new.get("/pricing")[2]
        def yuan(c):
            return f"¥{c // 100:,}.{c % 100:02d}"
        check("（SEO2）价格页静态正文按快照：等级名、各等级历史范围都在；有套餐时每条名称和金额都在（12-04 公布价格），"
              "没有套餐时写「价格还没公布」；不写促销话术",
              all(t["label"] in pb2 and f"近 {t['history_days']} 个交易日" in pb2 for t in snap["tiers"])
              and (all(f"{p['name']}：{yuan(p['price_cents'])}" in pb2 for p in snap["plans"]) if snap["plans"] else "价格还没公布" in pb2)
              and (not snap["plans"] or "价格还没公布" not in pb2)
              and not any(w in pb2 for w in ("限时", "优惠", "抢购", "立即购买")), [p["name"] for p in snap["plans"]])
        # 快照和线上：只提醒，不算失败（离线构建不受影响）
        try:
            import urllib.request
            live = json.loads(urllib.request.urlopen("https://dk.dreamotech.cn/api/v1/meta/pricing", timeout=8).read())
            same = all(live.get(k) == snap.get(k) for k in ("plans", "tiers", "payment_enabled", "service_wechat"))
            print("提醒：价格快照和线上 /api/v1/meta/pricing " + ("一致" if same else "不一致，发网页前请重跑 node web/scripts/export-pricing-snapshot.mjs"))
        except Exception as e:  # noqa: BLE001
            print(f"提醒：没能读线上价格做对照（{type(e).__name__}），跳过")
        for q in ("/login", "/login?mode=register", "/login/"):
            s3, h3, b3 = new.get(q)
            t3 = re.search(r"<title>([^<]*)</title>", b3)
            if not (s3 == 200 and t3 and t3.group(1) == "登录 / 注册 · 知数星耀" and '<meta name="robots" content="noindex"' in b3
                    and hdr(h3, "X-Robots-Tag") == "noindex" and '<div id="root"></div>' in b3):
                bad.append(q)
        check("（SEO2）/login（含 ?mode=register）：独立 title「登录 / 注册 · 知数星耀」、meta 和响应头都 noindex、表单仍由 React 渲染", not bad, bad)
        bad = {q: new.get(q)[0] for q in ("/seo/pricing.html", "/seo/login.html", "/seo/") if new.get(q)[:3:2] != (404, nf)}
        check("（SEO2）预渲染文件不能直接访问：/seo/… 一律 404 页", not bad, bad)

        # 前端全部路由：仍 200、内容和改之前一样；公开页不加 noindex，其余加
        sample = {":key": "overview"}
        miss, wrong_robots, diff_body = [], [], []
        for path, pub in routes:
            if path == "/":
                continue
            p = re.sub(r":\w+", lambda m: sample.get(m.group(0), "x"), path)
            for q in (p, p + "/", p + "?next=%2Foverview"):
                st, h, body = new.get(q)
                ost, _, obody = old.get(q)
                if st != 200:
                    miss.append((q, st))
                # 对照：改之前的配置遇到 dist 里的同名目录（ZS-163 的 public/pricing/ 截图）会 403，不算这次改动的差异
                elif body != SEO_FILES.get(path, spa) or not ((ost == 200 and obody == spa) or (ost == 403 and (DIST / p.strip("/")).is_dir())):
                    diff_body.append(q)
                robots = hdr(h, "X-Robots-Tag")
                want = None if path in {pp["path"] for pp in S["PUBLIC_PAGES"]} | {"/docs"} else "noindex"
                if robots != want:
                    wrong_robots.append((q, robots))
        check(f"前端 {len(routes) - 1} 个路由（含末尾斜杠、带参数）仍 200（路由覆盖：router.tsx 的每个路由 nginx 都回退）", not miss, miss)
        shots = sorted((DIST / "pricing").glob("*.webp")) if (DIST / "pricing").is_dir() else []
        check("（ZS-163）价格页截图 /pricing/*.webp 照常 200（截图目录和 /pricing 路由不冲突）",
              shots and all(new.get(f"/pricing/{f.name}")[0] == 200 for f in shots), [f.name for f in shots])
        check("这些路由返回的页面和改之前一字不差（壳页）；只有价格、关注、协议、隐私、登录、文档首页 6 个换成预渲染页（SEO2、12-11），未登录时照旧由前端跳 /login?next=…",
              not diff_body, diff_body[:5])
        check("公开页（价格、关注、协议、隐私、文档首页）没有 noindex；登录后的页面、登录页、占位页都有 X-Robots-Tag: noindex",
              not wrong_robots, wrong_robots[:5])
        st, h, _ = new.get("/pay/result?order_no=X1&channel=alipay")
        check("支付回跳 /pay/result 带参数仍 200（支付宝、微信回跳地址）", st == 200)

        # 不存在的路径 404
        bad = {}
        for q in ("/nope", "/foo/bar", "/overview/x", "/locked/a/b", "/sitemap-index.xml", "/wp-login.php", "/index.php",
                  "/brand/missing.png", "/assets/missing.js", "/.env", "/mcp/x"):
            st, h, body = new.get(q)
            if st != 404 or (q not in ("/assets/missing.js",) and body != nf):
                bad[q] = (st, body[:40])
        check("不存在的路径一律 404，返回带 noindex 的 404 页（/mcp/x 也不例外）", not bad, bad)
        a, b = new.get("/api"), old.get("/api")
        check("/api（不带斜杠）和改之前一样：nginx 照旧 301 到 /api/，由网关回答", a[0] == b[0] and a[2] == b[2], (a[0], b[0]))
        check("404 页带 noindex，有回首页的链接", '<meta name="robots" content="noindex"' in nf and 'href="/"' in nf)
        ost, _, obody = old.get("/nope")
        check("（对照）改之前不存在的路径是 200 壳页", ost == 200 and obody == spa, ost)

        # 静态文件
        assets = sorted(p.name for p in (DIST / "assets").glob("*.js"))
        st1, _, _ = new.get("/assets/" + assets[0])
        st2, _, _ = new.get("/brand/zhishu-favicon.png")
        st3, _, _ = new.get("/social/wechat-qr.png")
        check("静态文件（/assets、/brand、/social）照常 200", (st1, st2, st3) == (200, 200, 200), (st1, st2, st3))

        # /api、/mcp：和直连网关一样，也和改之前一样
        gw = Nginx.__new__(Nginx)
        gw.port, gw.test_ok = gw_port, False
        diffs = {}
        for q, m in (("/api/v1/health", "GET"), ("/api/v1/auth/me", "GET"), ("/api/v1/nope", "GET"),
                     ("/api/v1/public/overview", "GET"), ("/api/v1/public/mp/global_index", "GET"),
                     ("/api/v1/public/participation", "GET"), ("/api/v1/meta/pricing", "GET"),
                     ("/api/v1/orders", "POST"), ("/api/v1/auth/login", "POST")):
            a, b, c = new.get(q, m), old.get(q, m), gw.get(q, m)
            if not (a[0] == b[0] == c[0] and a[2] == b[2] == c[2]):
                diffs[f"{m} {q}"] = (a[0], b[0], c[0])
        check("/api：状态码和返回内容和改之前一样、和直连网关一样（404 规则碰不到它）", not diffs, diffs)
        mdiff = {}
        for m in ("GET", "POST"):
            a, c = new.get("/mcp", m), gw.get("/mcp", m)
            if not (a[0] == c[0] and a[2] == c[2]):
                mdiff[m] = (a[0], c[0])
        check("/mcp：和直连网关一样（这次补上了仓库里的反代段）", not mdiff, mdiff)
        has_mcp = "location = /mcp" in old_text
        b = old.get("/mcp")
        check("（对照，写进回执）改之前的配置" + ("有" if has_mcp else "没有") + " /mcp 反代段：/mcp 当时是 "
              + ("网关回答" if has_mcp else "200 壳页（到不了网关）"),
              (b[2] == gw.get("/mcp")[2]) if has_mcp else (b[0] == 200 and b[2] == spa), b[0])
        st, h, body = new.get("/mcp")
        check("/mcp：INSIGHT_MCP_ENABLED 关着时是网关自己的 404（JSON），不是 nginx 的 404 页，也不是壳页",
              st == 404 and body.startswith("{") and body != nf and body != spa, (st, body[:60]))
        st, h, _ = new.get("/api/v1/health")
        check("/api 的安全头照旧（Cache-Control no-store、CSP），没有 X-Robots-Tag",
              hdr(h, "Cache-Control") == "no-store" and hdr(h, "Content-Security-Policy") and hdr(h, "X-Robots-Tag") is None)
        st, h, _ = new.get("/overview")
        check("页面的安全头照旧（CSP、X-Frame-Options、HSTS、no-cache）",
              hdr(h, "Content-Security-Policy") and hdr(h, "X-Frame-Options") == "DENY" and hdr(h, "Strict-Transport-Security")
              and hdr(h, "Cache-Control") == "no-cache")
    finally:
        new.stop()
        old.stop()
    finish()


def finish():
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    for s in SKIPPED:
        print(f"| ⚠️ 跳过：{s} | — |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过" + (f"（另有 {len(SKIPPED)} 项跳过）" if SKIPPED else ""))
    sys.exit(0 if passed == len(RESULTS) and RESULTS else 1)


if __name__ == "__main__":
    main()
