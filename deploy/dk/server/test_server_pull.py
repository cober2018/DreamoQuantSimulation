#!/usr/bin/env python3
"""ZS-139 自测：用假的 rsync 和假的装库脚本跑 pull-dk-backup-server.sh，不连任何服务器。
运行：python3 deploy/dk/server/test_server_pull.py
本机有几种 bash（macOS 自带 3.2、Homebrew 的 5.x）就各跑一遍；Ubuntu 上是 bash 5。
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "macmini"))
from test_macmini_backup import make_db  # noqa: E402  WAL 模式、旁边没有 -wal/-shm，和真实备份一致

SCRIPT = HERE / "pull-dk-backup-server.sh"
BASHES = [b for b in ["/bin/bash", "/opt/homebrew/bin/bash", "/usr/local/bin/bash", "/usr/bin/bash"] if os.path.exists(b)]
BASHES = list(dict.fromkeys(os.path.realpath(b) for b in BASHES))


class Pull(unittest.TestCase):
    bash = BASHES[0]

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.src, self.dest, self.bin = self.d / "tencent", self.d / "incoming", self.d / "bin"
        for x in (self.src, self.bin):
            x.mkdir(parents=True)
        now = time.time()
        for i in range(1, 17):   # 腾讯云上有 16 份；最新一份是「现在」生成的
            p = self.src / f"insight-202611{i:02d}-033000.sqlite3"
            make_db(str(p), drop_extra=True)
            os.utime(p, (now - (16 - i) * 86400, now - (16 - i) * 86400))
        # 假 rsync：记录参数，把源目录里的 insight-*.sqlite3 带修改时间拷到目标（相当于 -t）
        (self.bin / "rsync").write_text('#!/bin/bash\necho "$@" >> "$FAKE_ARGS"\n[ -n "$FAKE_RSYNC_FAIL" ] && exit 23\n'
                                        'cp -p "$FAKE_SRC"/insight-*.sqlite3 "${@: -1}"\n')
        # 假装库脚本：记录参数，按 FAKE_LOAD_RC 退出；输出像真的一样只有表名和行数
        (self.bin / "loader.py").write_text('import os, sys\nopen(os.environ["FAKE_LOADED"], "a").write(" ".join(sys.argv[1:]) + "\\n")\n'
                                            'print("OK load (fake)\\n  users: 2")\nsys.exit(int(os.environ.get("FAKE_LOAD_RC", "0")))\n')
        for f in ("rsync",):
            (self.bin / f).chmod(0o755)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_pull(self, path_extra=None, **extra):
        env = dict(os.environ, DK_BACKUP_DIR=str(self.dest), RSYNC=str(self.bin / "rsync"), LOADER=str(self.bin / "loader.py"),
                   PYTHON=sys.executable, SQLITE="/usr/bin/sqlite3", LOCK=str(self.d / "lock"),
                   FAKE_SRC=str(self.src), FAKE_ARGS=str(self.d / "args"), FAKE_LOADED=str(self.d / "loaded"), **extra)
        # 去掉 PATH 里的 flock，除非测试专门放了假的
        env["PATH"] = (f"{path_extra}:" if path_extra else "") + "/usr/bin:/bin"
        r = subprocess.run([self.bash, str(SCRIPT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return r.returncode, r.stdout.decode() + r.stderr.decode()

    def names(self):
        return sorted(p.name for p in self.dest.iterdir())

    def loaded(self):
        p = self.d / "loaded"
        return p.read_text().splitlines() if p.exists() else []

    def test_ok_keeps_14_loads_latest(self):
        rc, out = self.run_pull()
        self.assertEqual(rc, 0, out)
        n = self.names()
        self.assertEqual(len(n), 14)
        self.assertEqual((n[0], n[-1]), ("insight-20261103-033000.sqlite3", "insight-20261116-033000.sqlite3"))
        self.assertTrue(all(x.endswith(".sqlite3") for x in n), n)            # 没有 -shm/-wal 残留
        self.assertEqual(self.loaded(), [f"{self.dest}/insight-20261116-033000.sqlite3 --db dreamo_user_backup --schema dk_insight "
                                         "--docker /usr/bin/docker --container postgres-db"])
        args = (self.d / "args").read_text()
        for want in ["-t -e ssh -i /etc/dreamo/dk-backup/id_ed25519 -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=15 "
                     "-o StrictHostKeyChecking=yes -o UserKnownHostsFile=/etc/dreamo/dk-backup/known_hosts",
                     "dk-backup@101.35.245.53:insight-*.sqlite3"]:
            self.assertIn(want, args)
        self.assertNotIn(" -a", args)
        self.assertIn("OK pull: latest insight-20261116-033000.sqlite3, 14 files kept", out)
        self.assertIn("removed old: insight-20261101-033000.sqlite3", out)
        self.assertIn("OK load dreamo_user_backup.dk_insight", out)
        self.assertEqual(oct(self.dest.stat().st_mode & 0o777), "0o700")

    def test_repeat_run(self):
        self.assertEqual(self.run_pull()[0], 0)
        rc, out = self.run_pull()                                              # 当天再跑一次
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.names()), 14)
        self.assertEqual(len(self.loaded()), 2)

    def test_bad_name(self):
        make_db(str(self.src / "insight-latest.sqlite3"))                     # 不合规的名字，排序上还在最后
        rc, out = self.run_pull()
        self.assertEqual(rc, 1)
        self.assertIn("FAIL bad name, removed: insight-latest.sqlite3", out)
        self.assertNotIn("insight-latest.sqlite3", self.names())
        self.assertTrue(self.loaded()[0].startswith(f"{self.dest}/insight-20261116-033000.sqlite3"))  # 仍装最新的合规文件

    def test_integrity_failure(self):
        bad = self.src / "insight-20261117-033000.sqlite3"
        bad.write_bytes(b"not a sqlite file" * 200)
        rc, out = self.run_pull()
        self.assertEqual(rc, 1)
        self.assertIn("FAIL integrity, removed: insight-20261117-033000.sqlite3", out)
        self.assertNotIn(bad.name, self.names())
        self.assertEqual(len(self.names()), 14)
        self.assertTrue(self.loaded()[0].startswith(f"{self.dest}/insight-20261116-033000.sqlite3"))

    def test_stale(self):
        old = time.time() - 27 * 3600
        os.utime(self.src / "insight-20261116-033000.sqlite3", (old, old))
        rc, out = self.run_pull()
        self.assertEqual(rc, 1)
        self.assertIn("FAIL latest backup is older than 26h: insight-20261116-033000.sqlite3 (27h)", out)
        self.assertEqual(len(self.loaded()), 1)                                # 照样装库

    def test_not_stale_at_25h(self):
        t = time.time() - 25 * 3600
        os.utime(self.src / "insight-20261116-033000.sqlite3", (t, t))
        self.assertEqual(self.run_pull()[0], 0)

    def test_rsync_failure(self):
        rc, out = self.run_pull(FAKE_RSYNC_FAIL="1")
        self.assertEqual(rc, 1); self.assertIn("FAIL rsync", out)
        self.assertEqual(self.loaded(), [])

    def test_load_failure_keeps_files(self):
        rc, out = self.run_pull(FAKE_LOAD_RC="1")
        self.assertEqual(rc, 1); self.assertIn("FAIL load dreamo_user_backup.dk_insight", out)
        self.assertEqual(len(self.names()), 14)

    def test_nothing_valid(self):
        for f in self.src.iterdir():
            f.write_bytes(b"x" * 100)
        rc, out = self.run_pull()
        self.assertEqual(rc, 1); self.assertIn("FAIL no valid backup", out)
        self.assertEqual(self.names(), []); self.assertEqual(self.loaded(), [])

    def test_lock_path_with_fake_flock(self):
        # 本机没有 flock；放一个假的进 PATH，确认加锁那段语法能走通、参数对
        (self.bin / "flock").write_text('#!/bin/bash\necho "$@" > "$FAKE_FLOCK"\n')
        (self.bin / "flock").chmod(0o755)
        rc, out = self.run_pull(path_extra=str(self.bin), FAKE_FLOCK=str(self.d / "flock.args"))
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.d / "flock.args").read_text().strip(), "-w 1800 9")
        self.assertTrue((self.d / "lock").exists())

    def test_output_has_no_user_data(self):
        rc, out = self.run_pull()
        for s in ["alice", "张三", "a@example.com"]:   # make_db 里的用户数据
            self.assertNotIn(s, out)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for b in BASHES:
        cls = type(f"Pull_{Path(b).parent.name}_{Path(b).name}", (Pull,), {"bash": b})
        suite.addTests(loader.loadTestsFromTestCase(cls))
    return suite


if __name__ == "__main__":
    print("bash:", ", ".join(f"{b} ({subprocess.run([b, '-c', 'echo $BASH_VERSION'], stdout=subprocess.PIPE).stdout.decode().strip()})" for b in BASHES))
    unittest.main(verbosity=2)
