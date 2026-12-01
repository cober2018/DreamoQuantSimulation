"""支付宝沙箱门槛测试 · 导出记录：把临时库里的订单、退款、通知事件整理成 Markdown，贴进回执。

用法：backend/.venv/bin/python scripts/sandbox/alipay_sandbox/record.py <临时目录>
只读临时库；payment_events 只有正文的 sha256，没有原文；不输出任何密钥。
"""
import sqlite3
import sys
import time
from pathlib import Path


def ts(v):
    return time.strftime("%H:%M:%S", time.localtime(v)) if v else ""


def table(rows, cols):
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append("| " + " | ".join("" if r[c] is None else str(ts(r[c]) if c.endswith("_at") or c == "at" else r[c]) for c in cols) + " |")
    return "\n".join(out)


def main():
    w = Path(sys.argv[1])
    db = sqlite3.connect(f"file:{w / 'paytest.sqlite3'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    started = (w / "started_at").read_text().strip() if (w / "started_at").exists() else "?"
    print(f"### 支付宝沙箱门槛记录（开始 {started}，导出 {time.strftime('%F %T')}）\n")
    o_cols = [c for c in ("order_no", "channel", "status", "fulfillment", "amount_cents", "paid_cents", "refunded_cents",
                          "held_reason", "close_reason", "created_at", "paid_at", "closed_at") if c in
              {r[1] for r in db.execute("PRAGMA table_info(orders)")}]
    print("**订单**\n\n" + table(db.execute("SELECT * FROM orders ORDER BY id").fetchall(), o_cols) + "\n")
    r_cols = ["refund_no", "order_id", "status", "amount_cents", "deduct_days", "fail_reason", "created_at", "finished_at"]
    print("**退款**\n\n" + table(db.execute("SELECT * FROM refunds ORDER BY id").fetchall(), r_cols) + "\n")
    e_cols = ["at", "channel", "kind", "order_no", "verified", "outcome", "body_sha256"]
    print("**通知与事件（payment_events）**\n\n" + table(db.execute("SELECT * FROM payment_events ORDER BY id").fetchall(), e_cols) + "\n")
    acts = db.execute("SELECT at, actor, action, target FROM audit_log WHERE action LIKE 'order%' OR action LIKE 'refund%' "
                      "OR action LIKE 'pay%' ORDER BY id").fetchall()
    print("**相关审计**\n\n" + table(acts, ["at", "actor", "action", "target"]))


if __name__ == "__main__":
    main()
