"""ZS-155 发版后旧标签页打不开：旧分块继续可取 7 天 + 取不到时前端自动刷新一次。

- nginx：生产配置逐字使用（只换监听、证书、root、归档目录、日志、网关端口，同 verify_zs150）。造新旧两个 release（资源文件名不同），
  用 deploy/dk/web-archive-assets.sh 归档旧的、切到新的，模拟「旧 index + 新服务器」：旧分块仍 200，缓存头照旧；
  归档只在 /assets/ 下生效；超过 7 天的被清掉。
- 前端：用 vite 8 自带的 rolldown 把 web/src/lib/staleChunk.ts 转成 JS，在 node 里假造 sessionStorage、location：
  第一次失败刷新一次；60 秒内再失败不刷新、抛 StaleChunkError；成功清记号；60 秒后可再刷新；记不下记号不刷新。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-03_verify_zs155_stale_chunks.py
前提：web/dist 是 build:prod 的产物（有 web/node_modules 时会现场构建），本机有 nginx 和 node。
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("zs150", ROOT / "scripts/sandbox/2026-12-02_verify_zs150_dk_seo.py")
z = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(z)
RESULTS = z.RESULTS
check, hdr = z.check, z.hdr
DIST = ROOT / "web/dist"
SCRIPT = ROOT / "deploy/dk/web-archive-assets.sh"
HASHED = re.compile(r"^(.+)-([A-Za-z0-9_-]{8})(\.[a-z0-9]+)$")


def make_releases(tmp: Path):
    web = tmp / "web"
    a, b = web / "releases/A", web / "releases/B"
    shutil.copytree(DIST, a)
    shutil.copytree(DIST, b)
    renamed = {}
    for f in sorted((b / "assets").iterdir()):
        m = HASHED.match(f.name)
        h = m.group(2)
        # 换掉哈希首字符；新旧不区分大小写也要不同（macOS 文件系统不分大小写，z → Z 会撞成同一个文件）
        new = f"{m.group(1)}-{'Z' if h[0].upper() != 'Z' else 'Y'}{h[1:]}{m.group(3)}"
        f.rename(f.with_name(new))
        renamed[f.name] = new
    (b / "spa.html").write_text("".join(renamed.get(p, p) for p in re.split(r"(?<=/assets/)|(?=\")", (b / "spa.html").read_text())),
                                encoding="utf-8")
    return web, a, b, renamed


def all_headers(n, path, name):
    """同名头可能有多个（expires 也会写一个 Cache-Control，线上现在就是这样），全部取出来。"""
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", n.port, timeout=10)
    c.request("GET", path)
    r = c.getresponse()
    r.read()
    c.close()
    return [v for k, v in r.getheaders() if k.lower() == name]


def run_script(web, out, days=None):
    args = ["sh", str(SCRIPT), str(web), str(out)] + ([str(days)] if days else [])
    r = subprocess.run(args, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def switch(web, rel):
    cur = web / "current"
    if cur.is_symlink():
        cur.unlink()
    cur.symlink_to(f"releases/{rel}")


def verify_nginx():
    if not (DIST / "spa.html").exists():
        check("web/dist 是这次 build:prod 的产物", False, "先在 web 里 npm ci（verify_zs150 会构建），或 npm run build:prod")
        return
    tmp = Path(tempfile.mkdtemp(prefix="zs155-"))
    web, a, b, renamed = make_releases(tmp)
    old_assets = sorted(p.name for p in (a / "assets").iterdir())
    new_assets = sorted(p.name for p in (b / "assets").iterdir())
    check("（前提）新旧两个 release 的资源文件名完全不同", not set(old_assets) & set(new_assets) and len(old_assets) == len(new_assets) > 10,
          len(old_assets))
    old_refs = re.findall(r'/assets/([^"]+)"', (a / "spa.html").read_text())
    check("（前提）旧 index 引用的分块都在旧 release 里", old_refs and all(r in old_assets for r in old_refs), old_refs[:3])

    # 发版：先归档要被换下的 A，再切到 B
    switch(web, "A")
    rc, out = run_script(web, web / "releases/A")
    arch = web / "archive/assets"
    check("归档脚本：成功，旧 release 的带哈希文件全部进归档", rc == 0 and "ARCHIVE OK" in out
          and sorted(p.name for p in arch.iterdir()) == old_assets, out.strip())
    check("归档里只有带哈希的资源，没有 index.html、spa.html 之类", all(HASHED.match(p.name) for p in arch.iterdir())
          and not list(web.glob("archive/*.html")) and not list(arch.glob("*.html")))
    switch(web, "B")

    conf = z.PROD_CONF.read_text(encoding="utf-8")
    check("生产配置里归档目录是 /opt/dk-insight/web/archive，只用在 /assets/ 的命名 location 里",
          conf.count("/opt/dk-insight/web/archive") == 1 and "location @assets_archive" in conf
          and "try_files $uri @assets_archive;" in conf and conf.count("@assets_archive") == 2)
    conf = conf.replace("root /opt/dk-insight/web/archive;", f"root {web / 'archive'};")
    gw_port = z.free_port()       # 这项检查不经过网关；端口占位即可
    n = z.Nginx(conf, gw_port, web / "current", "zs155")
    check("生产配置 nginx -t 通过（本机）", n.test_ok, n.test_out[-300:])
    if not n.test_ok:
        return
    try:
        # 旧标签页：拿着旧 index，去取旧分块
        bad = []
        for name in old_assets:
            st, _, h, _ = n.raw(f"/assets/{name}")
            cc = all_headers(n, f"/assets/{name}", "cache-control")
            if st != 200 or "public, max-age=31536000, immutable" not in cc or not hdr(h, "Content-Security-Policy"):
                bad.append((name, st, cc))
        check(f"「旧 index + 新服务器」：旧版本 {len(old_assets)} 个分块全部 200，缓存头、安全头照旧", not bad, bad[:3])
        st, h, body = n.get(f"/assets/{old_refs[0]}")
        check("旧分块的内容就是旧 release 里那份", st == 200 and body == (a / "assets" / old_refs[0]).read_text(encoding="utf-8", errors="replace"))
        bad = [x for x in new_assets if n.get(f"/assets/{x}")[0] != 200]
        check("新版本分块照常 200（先从 current 取）", not bad, bad[:3])
        st, _, body = n.get("/")
        check("首页和路由照旧是新版本", st == 200 and n.get("/overview")[2] == (b / "spa.html").read_text(encoding="utf-8"))
        miss = {q: n.get(q)[0] for q in ("/assets/nope-12345678.js", f"/archive/assets/{old_assets[0]}", "/archive/",
                                          f"/{old_assets[0]}", "/assets/../spa.html")}
        check("两边都没有的 404；归档目录不在 /assets/ 以外露出", miss == {"/assets/nope-12345678.js": 404,
              f"/archive/assets/{old_assets[0]}": 404, "/archive/": 404, f"/{old_assets[0]}": 404, "/assets/../spa.html": 404}, miss)

        # 7 天：把归档时间改到 6 天前、8 天前
        six, eight = old_assets[0], old_assets[1:]
        now = time.time()
        os.utime(arch / six, (now - 6 * 86400, now - 6 * 86400))
        for x in eight:
            os.utime(arch / x, (now - 8 * 86400, now - 8 * 86400))
        (web / "releases/C").mkdir()           # 下一次发版：被换下的是 B
        rc, out = run_script(web, web / "releases/B")
        left = {p.name for p in arch.iterdir()}
        check("下一次发版跑脚本：被换下超过 7 天的清掉，6 天的留着，刚换下的 B 进归档",
              rc == 0 and six in left and not (set(eight) & left) and set(new_assets) <= left, out.strip())
        st8 = n.get(f"/assets/{eight[0]}")[0]
        st6 = n.get(f"/assets/{six}")[0]
        check("清掉以后：超过 7 天的旧分块 404，6 天的仍 200", (st8, st6) == (404, 200), (st8, st6))
        rc, out = run_script(web, web / "releases/B")
        check("脚本重复跑没有副作用（同名覆盖，时间更新）", rc == 0 and set(p.name for p in arch.iterdir()) == left, out.strip())
        rc, out = run_script(web, web / "releases/不存在")
        check("被换下的目录不存在：只做清理，不报错", rc == 0 and "归档 0 个文件" in out, out.strip())
    finally:
        n.stop()


NODE_TEST = r"""
const mod = (await import(process.argv[2] + '?' + Math.random()))
const T = []
const ok = (name, cond, detail='') => T.push([name, !!cond, String(detail)])
const env = (store = {}, t = 1_000_000) => { const e = { store, reloads: 0, t,
  storage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v) }, removeItem: (k) => { delete store[k] } },
  reload: () => { e.reloads++ }, go: (h) => { e.went.push(h) }, went: [], now: () => e.t }; return e }
const pending = (p) => Promise.race([p.then(() => 'resolved', () => 'rejected'), new Promise((r) => setTimeout(() => r('pending'), 50))])
const fresh = async () => import(process.argv[2] + '?' + Math.random())
const fail = () => Promise.reject(new TypeError('Failed to fetch dynamically imported module'))

let m = await fresh(); let e = env({ [m.RELOAD_KEY]: '5' })
let v = await m.loadChunk(() => Promise.resolve({ Component: 1 }), e)
ok('成功加载：返回模块，清掉记号，不刷新', v.Component === 1 && !(m.RELOAD_KEY in e.store) && e.reloads === 0)

m = await fresh(); e = env()
let st = await pending(m.loadChunk(fail, e))
ok('第一次失败：刷新一次，记下时间，期间不出错误页（一直等着）', e.reloads === 1 && e.store[m.RELOAD_KEY] === String(e.t) && st === 'pending', st)

m = await fresh(); e.t += 30_000; e.reloads = 0
let err = null; try { await m.loadChunk(fail, e) } catch (x) { err = x }
ok('刷新后 60 秒内又失败：不再刷新，抛 StaleChunkError（页面已更新，请刷新）', e.reloads === 0 && err && err.stale === true
   && err.message === '页面已更新，请刷新' && m.isStaleChunkError(err) && err.cause instanceof TypeError, err && err.message)

m = await fresh(); e.t += 31_000
st = await pending(m.loadChunk(fail, e))
ok('上次刷新超过 60 秒后再失败（又发了一次版）：可以再刷新一次', e.reloads === 1 && st === 'pending', e.reloads)

m = await fresh(); e = env(); e.storage.setItem = () => { throw new Error('quota') }
err = null; try { await m.loadChunk(fail, e) } catch (x) { err = x }
ok('记不下记号（隐私模式等）：不刷新，直接显示提示，避免死循环', e.reloads === 0 && m.isStaleChunkError(err))

m = await fresh(); e = env()
ok('vite:preloadError 走同一个函数：先触发时刷新一次', m.recoverStaleChunk(e) === true && e.reloads === 1)
st = await pending(m.loadChunk(fail, e))
ok('同一页已经在刷新：其他分块失败也只等着，不闪错误页、不重复刷新', st === 'pending' && e.reloads === 1, st)
m = await fresh(); e = env()
st = await pending(m.loadChunk(fail, e, () => '/terms?x=1#a'))
ok('点链接跳转时失败：直接整页打开要去的那一页（不停在原页），不另外刷新', e.went.join() === '/terms?x=1#a' && e.reloads === 0 && st === 'pending', e.went)
m = await fresh(); e = env()
st = await pending(m.loadChunk(fail, e, () => null))
ok('没有正在进行的跳转（直接打开的页面）：刷新当前页', e.reloads === 1 && e.went.length === 0, e.reloads)
// 线上真实顺序（本机浏览器走查时抓到的死循环）：分块 404 → vite 先发 vite:preloadError → 监听里刷新并 preventDefault →
// vite 让 import「成功」返回 undefined。这时不能当成功清记号，否则新页面看不到记号，会一直刷新
m = await fresh(); e = env()
st = await pending(m.loadChunk(async () => { m.recoverStaleChunk(e, '/terms'); return undefined }, e, () => '/terms'))
ok('preloadError 先刷新、import 返回 undefined：只等着，记号保留，只跳转一次（防死循环）',
   st === 'pending' && e.went.length === 1 && e.reloads === 0 && e.store[m.RELOAD_KEY] === String(e.t), JSON.stringify({ st, went: e.went, store: e.store }))
m = await fresh(); e.t += 1000
const r2 = m.recoverStaleChunk(e, '/terms')
err = null; try { await m.loadChunk(async () => undefined, e, () => '/terms') } catch (x) { err = x }
ok('接着新页面上同一个分块还取不到：监听不再刷新，loadChunk 抛 StaleChunkError（显示提示页）',
   r2 === false && e.went.length === 1 && m.isStaleChunkError(err), JSON.stringify({ r2, went: e.went }))
ok('其他错误不算「页面已更新」', !m.isStaleChunkError(new Error('x')) && !m.isStaleChunkError(null))
console.log(JSON.stringify(T))
"""


def verify_frontend():
    rd = ROOT / "web/node_modules/.bin/rolldown"
    if not rd.exists():
        check("前端逻辑检查：需要 web/node_modules（rolldown，vite 8 自带）", False, "先在 web 里 npm ci")
        return
    tmp = Path(tempfile.mkdtemp(prefix="zs155-js-"))
    out = tmp / "staleChunk.mjs"
    b = subprocess.run([str(rd), str(ROOT / "web/src/lib/staleChunk.ts"), "--format", "esm", "--file", str(out)],
                       capture_output=True, text=True)
    check("staleChunk.ts 能转成 JS（vite 8 自带的 rolldown）", b.returncode == 0 and out.exists(), (b.stdout + b.stderr)[-200:])
    test = tmp / "t.mjs"
    test.write_text(NODE_TEST, encoding="utf-8")
    r = subprocess.run(["node", str(test), out.as_uri()], capture_output=True, text=True)
    try:
        for name, ok, detail in json.loads(r.stdout.strip().splitlines()[-1]):
            check(f"前端：{name}", ok, detail)
    except Exception:
        check("前端逻辑检查跑起来", False, (r.stdout + r.stderr)[-300:])

    router = (ROOT / "web/src/router.tsx").read_text(encoding="utf-8")
    main = (ROOT / "web/src/main.tsx").read_text(encoding="utf-8")
    err = (ROOT / "web/src/components/shell/RouteError.tsx").read_text(encoding="utf-8")
    lazy = re.findall(r"lazyPage\(\(\) => import\(", router)
    check(f"所有按需加载的页面（{len(lazy)} 个）都经过 lazyPage，lazyPage 包了 loadChunk",
          "(await loadChunk(load, undefined, pendingHref)).Component" in router and "router.state.navigation.location" in router and len(lazy) >= 20 and router.count("import('./pages/") == len(lazy))
    check("根路由有 errorElement（不再出现框架自带的英文报错页）", "errorElement: <RouteError />" in router)
    check("main.tsx 监听 vite:preloadError，走同一个恢复函数", "addEventListener('vite:preloadError'" in main and "recoverStaleChunk(undefined, pendingHref())" in main)
    check("错误页文字：「页面已更新，请刷新」和刷新按钮；其他错误「页面出错了」", "页面已更新，请刷新" in err and "页面出错了" in err
          and "window.location.reload()" in err)
    built = "".join(p.read_text(encoding="utf-8", errors="replace") for p in (DIST / "assets").glob("*.js")) if DIST.exists() else ""
    check("构建产物里有 vite:preloadError 监听（进了主包）", "vite:preloadError" in built)


def main():
    if (ROOT / "web/node_modules").exists() and not (DIST / "spa.html").exists():
        z.build()
    verify_nginx()
    verify_frontend()
    z.finish()


if __name__ == "__main__":
    main()
