"""清除「结束全员试用」标记（ZS-143 二期，回滚用；后台没有这个按钮）。

只在用户批准后、在服务器上执行；之后要把 INSIGHT_TRIAL_UNTIL 设到未来并重启网关，试用才会恢复。
用法：sudo -u dk-insight /opt/dk-insight/venv/bin/python trial_reopen.py /var/lib/dk-insight/insight.sqlite3 --yes
"""
import sqlite3
import sys
import time


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    db = sys.argv[1]
    con = sqlite3.connect(db)
    row = con.execute("SELECT value FROM meta WHERE key='trial_ended_at'").fetchone()
    if not row:
        print("没有「结束全员试用」标记，无需处理")
        return 0
    print(f"试用在 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(float(row[0])))} 被结束")
    if "--yes" not in sys.argv:
        print("确认要清除请加 --yes")
        return 1
    with con:
        con.execute("DELETE FROM meta WHERE key='trial_ended_at'")
        con.execute("INSERT INTO audit_log(at,actor,action,target,detail,ip) VALUES(?,?,?,?,?,?)",
                    (time.time(), "cli", "trial_reopen", None, "{}", None))
    print("已清除。请把 INSIGHT_TRIAL_UNTIL 设到未来并重启网关")
    return 0


if __name__ == "__main__":
    sys.exit(main())
