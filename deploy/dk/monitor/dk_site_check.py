#!/usr/bin/env python3
"""dk.dreamotech.cn 站点可用性检查（ZS-137）。只读、不登录、只用 Python 标准库。

每次运行检查一轮；由定时任务每 5 分钟调一次。某一项连续失败 2 次才算故障，
同一个故障只通知一次，恢复时再通知一次。状态记在 --state 指定的 JSON 文件里。

用法：
  python3 dk_site_check.py --state ~/dk-monitor/state.json [--webhook-file F] [--notify-cmd CMD]
        [--freshness-url URL] [--holidays market_holidays.txt]
自测：python3 test_dk_site_check.py
"""
import argparse
import json
import re
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

BASE = "https://dk.dreamotech.cn"
HOST = "dk.dreamotech.cn"
SHANGHAI = timezone(timedelta(hours=8))
VISIBLE_CUTOFF = dtime(21, 30)   # 和网关 upstream.VISIBLE_CUTOFF 一致
FRESH_AFTER = dtime(22, 0)       # 交易日这个时刻以后，最新数据日期应当是当天
FAILS_TO_ALERT = 2
CERT_MIN_DAYS = 14
TIMEOUT = 10
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------- 对外请求（自测里整个替换掉） ----------

def http_get(url):
    """返回 (状态码, 正文)；网络错误、超时抛异常。"""
    req = urllib.request.Request(url, headers={"User-Agent": "dk-site-check/1"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read(512 * 1024).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(4096).decode("utf-8", "replace")


def cert_days_left(now):
    ctx = ssl.create_default_context()
    with socket.create_connection((HOST, 443), timeout=TIMEOUT) as s, ctx.wrap_socket(s, server_hostname=HOST) as t:
        not_after = ssl.cert_time_to_seconds(t.getpeercert()["notAfter"])
    return (not_after - now.timestamp()) / 86400


# ---------- 交易日 ----------

def load_holidays(path):
    if not path or not Path(path).exists():
        return set()
    out = set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            out.add(date.fromisoformat(line))
    return out


def is_trading_day(d, holidays):
    # 交易所周末一律休市（调休上班的周六日也不开市），其余看节假日表
    return d.weekday() < 5 and d not in holidays


def prev_trading_day(d, holidays):
    d -= timedelta(days=1)
    while not is_trading_day(d, holidays):
        d -= timedelta(days=1)
    return d


# ---------- 各项检查：返回 None 表示正常，字符串是失败原因；("skip", 说明) 表示本轮不检查 ----------

def _json(get, path):
    code, body = get(BASE + path)
    if code != 200:
        raise CheckFail(f"HTTP {code}")
    try:
        return json.loads(body)
    except ValueError:
        raise CheckFail("返回的不是 JSON")


class CheckFail(Exception):
    pass


def check_home(get, now, opts):
    code, body = get(BASE + "/")
    if code != 200:
        return f"HTTP {code}"
    if "<title>知数星耀" not in body:
        return "返回的不是知数星耀的页面（标题不对）"


def check_health(get, now, opts):
    d = _json(get, "/api/v1/health")
    if d.get("status") != "ok":
        return f"status={d.get('status')!r}"
    if not (d.get("route_rule") or {}).get("ok"):
        return "route_rule.ok 不为真（路由规则没加载）"


def check_visible_date(get, now, opts):
    d = _json(get, "/api/v1/meta/visible-date")
    v = d.get("max_date")
    if not isinstance(v, str) or not DATE_RE.match(v):
        return f"max_date 格式不对：{v!r}"
    # 应当等于上海时间 21:30 规则算出的日子；21:30 前后 5 分钟内两种都算对（两边时钟可能差一点）
    ok = {_cap(now), _cap(now - timedelta(minutes=5)), _cap(now + timedelta(minutes=5))}
    if date.fromisoformat(v) not in ok:
        return f"max_date={v}，按 21:30 规则应为 {_cap(now)}"


def _cap(now):
    t = now.astimezone(SHANGHAI)
    return t.date() if t.time() >= VISIBLE_CUTOFF else t.date() - timedelta(days=1)


def check_cert(get, now, opts):
    days = opts["cert_days"](now)
    if days < CERT_MIN_DAYS:
        return f"HTTPS 证书还剩 {days:.1f} 天（少于 {CERT_MIN_DAYS} 天）"


def check_fresh(get, now, opts):
    url = opts.get("freshness_url")
    if not url:
        return ("skip", "未配置 --freshness-url（目前没有不需登录的数据日期接口）")
    code, body = get(url)
    if code != 200:
        return f"HTTP {code}"
    v = json.loads(body).get("latest_trade_date")
    if not isinstance(v, str) or not DATE_RE.match(v):
        return f"latest_trade_date 格式不对：{v!r}"
    latest, hol = date.fromisoformat(v), opts["holidays"]
    t = now.astimezone(SHANGHAI)
    today = t.date()
    # 交易日 22:00 以后应当是当天；其余时间至少是上一个交易日
    want = today if is_trading_day(today, hol) and t.time() >= FRESH_AFTER else prev_trading_day(today, hol)
    if latest < want:
        return f"最新数据日期 {latest}，应为 {want}"


CHECKS = [
    ("home", "首页", check_home),
    ("health", "健康检查接口", check_health),
    ("visible_date", "可见日期接口", check_visible_date),
    ("cert", "HTTPS 证书", check_cert),
    ("fresh", "数据按时更新", check_fresh),
]


# ---------- 一轮：检查 → 更新状态 → 需要时通知 ----------

def run_once(now, state, get, notify, opts):
    """返回 (新状态, 本轮结果列表)。notify(text) 成功返回 True；失败则不改通知标记，下一轮重试。"""
    results, down_msgs, up_msgs = [], [], []
    for key, name, fn in CHECKS:
        try:
            r = fn(get, now, opts)
        except CheckFail as e:
            r = str(e)
        except Exception as e:  # 超时、连不上、解析失败都算这一项失败
            r = f"{type(e).__name__}: {e}"
        s = state.setdefault(key, {"fails": 0, "down": False})
        if isinstance(r, tuple):
            results.append((name, "SKIP", r[1]))
            continue
        if r is None:
            results.append((name, "OK", ""))
            if s["down"]:
                up_msgs.append(f"{name}")
            s["fails"], s["last_error"] = 0, ""
        else:
            results.append((name, "FAIL", r))
            s["fails"] += 1
            s["last_error"] = r
            if s["fails"] >= FAILS_TO_ALERT and not s["down"]:
                down_msgs.append(f"{name}：{r}")
    stamp = now.astimezone(SHANGHAI).strftime("%Y-%m-%d %H:%M")
    if down_msgs and notify(f"【知数星耀故障】{stamp}\n" + "\n".join(down_msgs) + f"\n{BASE}"):
        for key, name, _ in CHECKS:
            if any(m.startswith(name + "：") for m in down_msgs):
                state[key]["down"] = True
    if up_msgs and notify(f"【知数星耀恢复】{stamp}\n" + "、".join(up_msgs) + " 已恢复正常"):
        for key, name, _ in CHECKS:
            if name in up_msgs:
                state[key]["down"] = False
    return state, results


# ---------- 通知渠道 ----------

def make_notify(webhook_file, notify_cmd):
    def notify(text):
        print(text)
        ok = True
        if webhook_file:
            url = Path(webhook_file).expanduser().read_text().strip()
            # 企业微信群机器人、飞书群机器人的文本消息格式
            if "feishu" in url or "larksuite" in url:
                payload = {"msg_type": "text", "content": {"text": text}}
            else:
                payload = {"msgtype": "text", "text": {"content": text}}
            try:
                req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    ok = ok and r.status == 200
            except Exception as e:
                print(f"webhook 发送失败：{e}", file=sys.stderr)
                ok = False
        if notify_cmd:
            p = subprocess.run(notify_cmd, shell=True, input=text.encode(), timeout=60)
            ok = ok and p.returncode == 0
        return ok
    return notify


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state", required=True, help="状态文件（JSON），记连续失败次数和是否已通知")
    ap.add_argument("--webhook-file", help="存企业微信/飞书群机器人地址的文件（地址本身不要写进命令行）")
    ap.add_argument("--notify-cmd", help="通知命令，消息从标准输入传入，例如发邮件的命令")
    ap.add_argument("--freshness-url", help="不需登录、返回 {\"latest_trade_date\": \"YYYY-MM-DD\"} 的接口")
    ap.add_argument("--holidays", default=str(Path(__file__).with_name("market_holidays.txt")))
    a = ap.parse_args(argv)
    state_path = Path(a.state).expanduser()
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    opts = {"cert_days": cert_days_left, "freshness_url": a.freshness_url, "holidays": load_holidays(a.holidays)}
    now = datetime.now(timezone.utc)
    state, results = run_once(now, state, http_get, make_notify(a.webhook_file, a.notify_cmd), opts)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    tmp.replace(state_path)
    for name, st, why in results:
        print(f"{now.astimezone(SHANGHAI):%F %T} {st:4} {name} {why}".rstrip())
    return 1 if any(v.get("down") for v in state.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
