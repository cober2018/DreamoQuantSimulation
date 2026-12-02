"""ZS-145 小程序免登录公开接口：public 等级（不能分配给账号；单独配置，没配置时照免费档裁剪，不会多出付费字段）、
只给最新可见日（不接受 trade_date、没有走势序列）、和网页免费档共有的指标数值逐个相等、按 IP 和全站限流、
整份响应短缓存、21:30 规则照旧；微信登录开关默认关闭。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_zs145_public.py   （临时 SQLite + 夹具，不连上游）
"""
import copy
import importlib.util
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)
make_app, Client, PW = suite.make_app, suite.Client, suite.PW
# ZS-147：公开接口改用小程序自己的账号、只要小程序显示的字段；夹具和 Key 用 zs147 检查里的同一套
_spec147 = importlib.util.spec_from_file_location("zs147", ROOT / "scripts/sandbox/2026-12-02_verify_zs147_mp_account.py")
zs147 = importlib.util.module_from_spec(_spec147)
_spec147.loader.exec_module(zs147)
ALL_PAGES = "overview,participation,industries,themes,history,calendar"
SHOWN_OVERVIEW = ("up_count", "down_count", "up_ratio", "turnover_yi")
RESULTS = []
META = {"restricted", "module_access", "restricted_modules", "module_counts", "entitlement", "trace"}


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


def strip(body):
    return {k: v for k, v in body.items() if k not in META} if isinstance(body, dict) else body


def ex(fn):
    try:
        fn()
    except Exception as e:     # noqa: BLE001
        return e
    return None


def verify_role_rules():
    """public 不能分配给账号；没单独配置时权限照免费档。"""
    from insight_api.access.service import AccessError, AccessService
    from insight_api.access.store import Store
    acc = AccessService(Store(str(Path(tempfile.mkdtemp()) / "t.db")), ["x" * 48])
    st = acc.store
    check("内置角色里有 public", st.q1("SELECT builtin FROM roles WHERE name='public'") is not None)
    check("public 没单独配置：权限照免费档（不会多出付费内容）", acc.role_permissions("public") == acc.role_permissions("free"),
          (acc.role_permissions("public"), acc.role_permissions("free")))
    uid = acc._create_user("pu", "Passw0rd-Test-1")
    bad = {
        "改账号基础等级": lambda: acc.update_user(uid, "root", base_role="public"),
        "改账号会员等级": lambda: acc.update_user(uid, "root", member_role="public", member_expires_at=4e9),
        "邀请码": lambda: acc.create_invites("public", 30, 1, 1, None, "", "root", None),
        "后台开通": lambda: acc.grant_membership(uid, "root", role="public", days=30),
        "套餐": lambda: acc.save_plan(None, {"name": "x", "role": "public", "duration_days": 30, "price_cents": 100}, "root"),
    }
    for name, fn in bad.items():
        e = ex(fn)
        check(f"public 不能分配：{name}", isinstance(e, AccessError) and e.status == 422, repr(e))
    check("最低可开通等级不会是 public", "public" not in set(acc.perm_min_role().values()), acc.perm_min_role())
    e = ex(lambda: acc.delete_role("public", "root"))
    check("public 是内置角色，不能删", isinstance(e, AccessError), repr(e))


def verify_voucher_and_trial():
    from insight_api.access.service import AccessService, AccessError
    from insight_api.access.store import Store
    from insight_api.payments.vouchers import Vouchers
    acc = AccessService(Store(str(Path(tempfile.mkdtemp()) / "t.db")), ["x" * 48])
    e = ex(lambda: Vouchers(acc).save(None, {"name": "x", "face_cents": 100, "valid_days": 3, "roles": "public"}, "root"))
    check("public 不能做代金券适用等级", isinstance(e, AccessError) and e.status == 422, repr(e))
    e = ex(lambda: make_app(INSIGHT_TRIAL_ROLE="public", INSIGHT_TRIAL_UNTIL="2099-01-01"))
    check("试用等级不能是 public（拒绝启动）", e is not None, repr(e))


def setup_client(tc):
    adm = Client(tc)
    adm.login("root", "Init-Passw0rd-1")
    adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
    adm.login("root", "Admin-Passw0rd-2")
    tc.post("/api/v1/auth/register", json={"username": "u_free", "password": PW, "accept_terms": True})
    free = Client(tc)
    free.login("u_free", PW)
    return adm, free


def pub(tc, url, **kw):
    return tc.get(url, **kw)


def verify_http_legacy():
    from fastapi.testclient import TestClient
    app = make_app(INSIGHT_FIXTURE_DIR=str(zs147.mp_fixture_dir()), INSIGHT_PUBLIC_PAGES=ALL_PAGES,
                   INSIGHT_MP_UPSTREAM_API_KEY=zs147.MP_KEY)
    main = sys.modules["insight_api.main"]
    with TestClient(app, base_url="http://testserver") as tc:
        adm, free = setup_client(tc)
        a = "insight-svip"
        enable_policy(adm, {"routes": {"free": a, "vip": a, "svip": a, "admin": a}}, "路由")
        r = pub(tc, "/api/v1/public/overview")
        check("公开总览：不登录 200，标记为 public，没有用户溯源", r.status_code == 200
              and r.json().get("entitlement", {}).get("role") == "public" and "trace" not in r.json(), r.text[:200])
        check("public 只看最新一天（历史天数 1）", r.json().get("entitlement", {}).get("history_days") == 1, r.json().get("entitlement"))
        w = free.get("/api/v1/overview")
        rd, wd = r.json().get("data") or {}, w.json().get("data") or {}
        check("公开总览显示的数值 = 网页免费档总览的最新日（ZS-147 起取数分开，只比小程序显示的几项）",
              all(rd.get(k) == wd.get(k) for k in SHOWN_OVERVIEW) and rd.get("up_count") is not None
              and r.json().get("trade_date") == w.json().get("trade_date"), (rd, wd))
        check("响应带 Cache-Control", "max-age" in r.headers.get("cache-control", ""), r.headers.get("cache-control"))
        check("公开日历 200", pub(tc, "/api/v1/public/calendar").status_code == 200)
        for u in ("/api/v1/public/overview?trade_date=2026-09-08", "/api/v1/public/calendar?trade_date=2026-12-01"):
            check(f"不接受日期参数：{u.split('/public/')[1]} → 400", pub(tc, u).status_code == 400)
        check("参与度小程序不用：公开接口 404（ZS-147）", pub(tc, "/api/v1/public/participation").status_code == 404)
        check("开盘五分钟页永远不公开（404）", pub(tc, "/api/v1/public/history").status_code == 404)
        for name in ("index_overview", "pool_counts"):
            check(f"补充数据小程序不用，不再公开（ZS-147）：{name} → 404", pub(tc, f"/api/v1/public/supplement/{name}").status_code == 404)
        for name in ("index_history", "limit_history", "breadth_history", "participation_history", "open5_history"):
            check(f"走势序列不公开：{name} → 404", pub(tc, f"/api/v1/public/supplement/{name}").status_code == 404)
        for u in ("/api/v1/public/industries/BK1000/members", "/api/v1/public/industries/BK1000/series",
                  "/api/v1/public/export/overview"):
            check(f"下钻和导出没有公开接口：{u.split('/public/')[1]}", pub(tc, u).status_code == 404)
        check("网页接口不登录仍然 401", tc.get("/api/v1/overview").status_code == 401)

        # 整份响应短缓存：同一请求第二次不再取数（路由日志不增加）
        db = sqlite3.connect(os.environ["INSIGHT_DB_PATH"])
        n0 = db.execute("SELECT COUNT(*) FROM upstream_route_log").fetchone()[0]
        pub(tc, "/api/v1/public/calendar")
        n1 = db.execute("SELECT COUNT(*) FROM upstream_route_log").fetchone()[0]
        check("整份响应缓存：同一请求第二次不再取数", n1 == n0, (n0, n1))

        # 限流：每 IP 每分钟 60 次；全站总上限（测试客户端的来源地址都一样，先清掉前面的计数）
        app.state.gate.limiter._hits.clear()
        codes = [pub(tc, "/api/v1/public/calendar").status_code for _ in range(61)]
        check("每 IP 每分钟 60 次，第 61 次 429", codes[:60].count(200) == 60 and codes[60] == 429, codes[-3:])
        main.PUBLIC_GLOBAL_PER_MIN, main.PUBLIC_PER_IP_MIN = 3, 1000
        app.state.gate.limiter._hits.clear()
        codes = [pub(tc, "/api/v1/public/calendar").status_code for _ in range(6)]
        check("全站公开接口有总上限", codes[:3] == [200, 200, 200] and 429 in codes, codes)
        # ZS-149：全站超限走 limiter.undo 撤回单 IP 计数（ZS-141 加的方法）；超限时一律 429，不能是 500
        r = pub(tc, "/api/v1/public/calendar")
        ip_hits = [len(v) for k, v in app.state.gate.limiter._hits.items() if str(k).startswith("pub:") and k != "pub:all"]
        check("全站超限时公开接口返回 429（带 Retry-After），不是 500；被拒的请求不占单 IP 额度",
              r.status_code == 429 and r.headers.get("Retry-After") and 500 not in codes and ip_hits == [3],
              (r.status_code, codes, ip_hits))
        main.PUBLIC_GLOBAL_PER_MIN, main.PUBLIC_PER_IP_MIN = 1200, 60


def enable_policy(adm, policy, reason):
    r = adm.post("/api/v1/admin/policy/drafts", json={"policy": policy, "reason": reason})
    assert r.status_code == 200, r.text
    return adm.post(f"/api/v1/admin/policy/versions/{r.json()['version']}/confirm")


def verify_http_policy():
    from fastapi.testclient import TestClient
    from insight_api.indicator_catalog import by_page
    from insight_api.tier_routing import RequestContext
    fx = zs147.mp_fixture_dir()          # 夹具拷贝；免费档账号的上游上限照 svip
    app = make_app(INSIGHT_FIXTURE_DIR=str(fx), INSIGHT_UPSTREAM_API_KEY_FREE="k-free", INSIGHT_PUBLIC_PAGES=ALL_PAGES,
                   INSIGHT_MP_UPSTREAM_API_KEY=zs147.MP_KEY)
    with TestClient(app, base_url="http://testserver") as tc:
        adm, free = setup_client(tc)
        acct, facct = "insight-svip", "insight-free"
        enable_policy(adm, {"routes": {"free": facct, "vip": acct, "svip": acct, "admin": acct}}, "路由")
        r = adm.post("/api/v1/admin/policy/drafts/from-legacy", json={"reason": "迁移"})
        assert r.status_code == 200, r.text
        adm.post(f"/api/v1/admin/policy/versions/{r.json()['version']}/confirm")
        current = adm.get("/api/v1/admin/policy/catalog").json()["active"]["policy"]
        check("（前提）完整策略已生效，且里面没有 public", "roles" in current and "public" not in current["roles"])
        r = pub(tc, "/api/v1/public/overview")
        w = free.get("/api/v1/overview")
        check("策略里没有 public：公开接口照免费档裁剪（裁掉的指标相同，显示值相同）", r.status_code == 200
              and r.json().get("restricted") == w.json().get("restricted")
              and all((r.json().get("data") or {}).get(k) == (w.json().get("data") or {}).get(k) for k in SHOWN_OVERVIEW))

        res = app.state.upstream._router.resolve(
            "public-x", RequestContext(request_id="t", user_id=0, end_user_ref="a", role="public", client="public"))
        check("策略里没有 public 的路由：取数走小程序自己的账号 miniprogram，不走免费档（ZS-147）", res[1] == "miniprogram", res)

        # public 单独配置：总览只勾一部分；开行业（只勾当日涨跌幅）；即使配了历史 30 天，公开接口仍只给最新一天
        ov = [i.id for i in by_page("overview")]
        keep = ov[: max(1, len(ov) // 2)]
        pol = copy.deepcopy(current)
        pol["routes"]["public"] = "miniprogram"
        pol["roles"]["public"] = {**pol["roles"]["free"], "history_days": 30, "entries": [],
                                  "pages": {"overview": keep, "calendar": pol["roles"]["free"]["pages"].get("calendar", []),
                                            "industries": ["industries.list.sector_return"]}}
        r = enable_policy(adm, pol, "小程序 public")
        check("（前提）public 加入策略生效", r.json().get("status") == "active", r.text[:200])
        body = pub(tc, "/api/v1/public/overview").json()
        not_ticked = sorted(set(ov) - set(keep))
        check("public 没勾的指标一律不出现（restricted 正好是没勾的那些）", sorted(body.get("restricted", [])) == not_ticked,
              (body.get("restricted"), not_ticked))
        svip_all = set(sum(current["roles"]["svip"]["pages"].values(), []))
        leaked = [i for i in svip_all - set(keep) if i.startswith("overview.") and i not in body.get("restricted", [])]
        check("VIP/SVIP 才有的总览指标，公开接口里一个都没有", not leaked, leaked)
        w = free.get("/api/v1/overview").json()
        common = set(keep) & set(current["roles"]["free"]["pages"].get("overview", []))
        shown = [i.split(".")[-1] for i in common if i.split(".")[-1] in (body.get("data") or {})]
        check("同一可见日：公开接口和网页免费档共有的指标，数值逐个相等",
              shown and all(body["data"][k] == (w.get("data") or {}).get(k) for k in shown), (len(common), shown))
        r = pub(tc, "/api/v1/public/industries")
        ind = [i.id for i in by_page("industries") if i.module != "series" and not i.perm]
        check("给 public 勾了行业：公开接口能取到（网页免费档仍然没有）", r.status_code == 200
              and free.get("/api/v1/industries").status_code == 403, r.status_code)
        check("行业只出当日涨跌幅，其他行业指标都不出现",
              sorted(r.json().get("restricted", [])) == sorted(set(ind) - {"industries.list.sector_return"}),
              r.json().get("restricted"))
        check("策略里配了 30 天，公开接口仍只给最新一天", r.json().get("entitlement", {}).get("history_days") == 1,
              r.json().get("entitlement"))
        check("策略生效后：补充数据仍不公开（ZS-147）", pub(tc, "/api/v1/public/supplement/index_overview").status_code == 404)
        check("public 勾了行业也取不到成分股和序列", pub(tc, "/api/v1/public/industries/BK1000/members").status_code == 404)

        bad = copy.deepcopy(pol)
        bad["routes"]["public"] = acct
        r = adm.post("/api/v1/admin/policy/drafts", json={"policy": bad, "reason": "x"})
        check("策略里 public 的路由账号只能是 miniprogram（填等级账号 422，ZS-147）", r.status_code == 422, r.text[:200])
        res = app.state.upstream._router.resolve(
            "public-x", RequestContext(request_id="t", user_id=0, end_user_ref="a", role="public", client="public"))
        check("取数路由：public 走 miniprogram，不走免费档的账号（ZS-147）", res[1] == "miniprogram" and res[1] != facct, res)


def verify_wechat_switch():
    from fastapi.testclient import TestClient
    app = make_app(INSIGHT_WECHAT_APPID="wx123", INSIGHT_WECHAT_SECRET="s" * 32, INSIGHT_MP_MOCK_LOGIN="1")
    with TestClient(app, base_url="http://testserver") as tc:
        r1 = tc.post("/api/v1/auth/wechat", json={"code": "mock:abc", "accept_terms": True})
        r2 = tc.post("/api/v1/auth/wechat/bind", json={"username": "x", "password": "y"})
        check("微信登录开关默认关闭：APPID 配了也返回 503「微信登录尚未开通」",
              r1.status_code == 503 and "尚未开通" in r1.text and r2.status_code == 503 and "尚未开通" in r2.text,
              (r1.status_code, r1.text[:80], r2.status_code))
    app = make_app(INSIGHT_MP_LOGIN_ENABLED="1", INSIGHT_MP_MOCK_LOGIN="1")
    with TestClient(app, base_url="http://testserver") as tc:
        r = tc.post("/api/v1/auth/wechat", json={"code": "mock:abc", "accept_terms": True})
        check("开关打开后照旧可用（模拟登录，非生产）", r.status_code == 200, r.text[:120])


def verify_unit_file():
    unit = (ROOT / "deploy/dk/systemd/dk-insight-api.service").read_text(encoding="utf-8")
    exec_lines = [l for l in unit.splitlines() if l.startswith("ExecStart=") and "uvicorn" in l]
    check("网关 systemd 单元：uvicorn 带 --no-access-log（访问日志只留 nginx 的 30 天）",
          len(exec_lines) == 1 and "--no-access-log" in exec_lines[0].split(), exec_lines)


def main():
    verify_unit_file()
    verify_role_rules()
    verify_voucher_and_trial()
    verify_http_legacy()
    verify_http_policy()
    verify_wechat_switch()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
