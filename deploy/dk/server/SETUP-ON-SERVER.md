# 在新服务器 personsever 上安装：dk 用户库每日备份拉取（ZS-139）

新服务器（Ubuntu 24.04）每天上海时间 04:30 以 root 做四件事：

1. 从腾讯云 dk 服务器（`101.35.245.53`）拉取用户库 SQLite 备份，放到 `/var/lib/dk-backup/incoming/`。腾讯云那边每天 03:30 生成备份。
2. 逐个检查：文件名不合法、完整性检查不过的，删掉并记失败。
3. 只保留最新 14 份（和隐私政策「每日一份，保留 14 份」一致）。最新一份超过 26 小时就告警。
4. 把最新一份整份装进 `postgres-db` 容器的 `dreamo_user_backup.dk_insight`，调用现有的 `load_dk_backup_pg.py`。

日志进 journald，标签 `dk-backup-pull`，只有文件名、表名、行数。

- 这个库是公司境内产品的用户数据备份库，每个产品一个 schema，知数星耀是 `dk_insight`。
- **恢复用 `incoming/` 里的 SQLite 文件。** PostgreSQL 里那份只是方便查看的副本，每天整份替换，只有最新一天。
- Mac mini 那套（`deploy/dk/macmini/`）在本流程跑稳后退役，步骤见文末。

## 文件

| 仓库里的文件 | 装到哪里 | 作用 |
|---|---|---|
| `deploy/dk/server/pull-dk-backup-server.sh` | `/opt/dreamo/backups/pull-dk-backup-server.sh`（root，755） | 拉取、检查、保留 14 份、告警、装库。服务器地址、钥匙路径、保留份数都在脚本顶部的变量里 |
| `deploy/dk/macmini/load_dk_backup_pg.py` | `/opt/dreamo/backups/load_dk_backup_pg.py`（已经在了） | 装库，只用标准库。和仓库里的版本一致就不用动 |
| `deploy/dk/server/dk-backup-pull.service` | `/etc/systemd/system/` | oneshot，root，日志标签 `dk-backup-pull` |
| `deploy/dk/server/dk-backup-pull.timer` | `/etc/systemd/system/` | `OnCalendar=*-*-* 04:30:00 Asia/Shanghai`，`Persistent=true`（04:30 那时关机的话，开机后补跑） |

## 前提（总控已备好）

- 只读专用钥匙 `/etc/dreamo/dk-backup/id_ed25519`：root，600，在服务器上生成。
- `/etc/dreamo/dk-backup/known_hosts`：腾讯云主机指纹。
- 腾讯云 `dk-backup` 的 `authorized_keys` 已有这把公钥（注释 `personsever-dk-backup`），限制和 Mac mini 那把相同：`command="/usr/local/bin/rrsync -ro /var/lib/dk-insight/backups/",restrict`。
- `rsync`、`sqlite3`、`python3`、`/usr/bin/docker`、`postgres-db` 容器都在。

## 第 1 步：装文件（从开发机的仓库根目录推过去，再在服务器上 sudo 安装）

```bash
scp deploy/dk/server/pull-dk-backup-server.sh deploy/dk/server/dk-backup-pull.service deploy/dk/server/dk-backup-pull.timer \
    deploy/dk/macmini/load_dk_backup_pg.py <服务器>:/tmp/zs139/
# 以下在服务器上执行
sudo install -o root -g root -m 0755 /tmp/zs139/pull-dk-backup-server.sh /opt/dreamo/backups/pull-dk-backup-server.sh
sha256sum /tmp/zs139/load_dk_backup_pg.py /opt/dreamo/backups/load_dk_backup_pg.py   # 两行一致就不用换；不一致先停下来对一下
sudo install -o root -g root -m 0644 /tmp/zs139/dk-backup-pull.service /tmp/zs139/dk-backup-pull.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/dk-backup-pull.service /etc/systemd/system/dk-backup-pull.timer
systemd-analyze calendar --iterations=2 '*-*-* 04:30:00 Asia/Shanghai'               # 应显示下两次是上海时间 04:30
sudo systemctl daemon-reload
```

## 第 2 步：并行期间先防撞车（Mac mini 那套还在跑时必须做）

Mac mini 每天 04:30 也会把备份经 `/usr/local/bin/load-dk-backup` 写进同一个 `incoming/`，再装同一个 schema。两边同时跑可能出两种问题：

- 本脚本检查时，碰上 `load-dk-backup` 写到一半的文件，会把它当成坏文件删掉。
- 两边同时装库，互相等锁或报错。

**推荐**：在 `/usr/local/bin/load-dk-backup` 开头加两行，让它和本脚本用同一把锁，排队执行。`/run/lock/dk-backup-pull.lock` 就是本脚本用的锁文件。

```bash
exec 9>/run/lock/dk-backup-pull.lock
flock -w 1800 9 || { echo "lock timeout" >&2; exit 1; }
```

**不想改 `load-dk-backup` 的话**，并行期间把本流程挪到 05:00，退役 Mac mini 后删掉这个覆盖：

```bash
sudo mkdir -p /etc/systemd/system/dk-backup-pull.timer.d
printf '[Timer]\nOnCalendar=\nOnCalendar=*-*-* 05:00:00 Asia/Shanghai\n' | sudo tee /etc/systemd/system/dk-backup-pull.timer.d/parallel.conf
sudo systemctl daemon-reload
```

## 第 3 步：手动跑一次、看结果

```bash
sudo systemctl start dk-backup-pull.service; echo "exit=$?"     # oneshot：跑完才返回；失败时 exit 非 0
journalctl -t dk-backup-pull --since -10min --no-pager
sudo ls -l /var/lib/dk-backup/incoming/                          # 最多 14 个 insight-YYYYMMDD-HHMMSS.sqlite3，没有 -shm/-wal
sudo docker exec -i postgres-db sh -c 'psql -X -U "$POSTGRES_USER" -d dreamo_user_backup -c "SELECT table_name, row_count, source_file, loaded_at FROM dk_insight._backup_meta ORDER BY 1"'
```

预期结果：

- `exit=0`。
- 日志依次有：`OK pull: latest insight-…, 14 files kept`；装库脚本输出的 `OK load … 19 张表，N 行` 和各表行数；最后一行 `OK load dreamo_user_backup.dk_insight`。
- `_backup_meta` 里的 `source_file` 是最新一份，`loaded_at` 是刚才的时间。

## 第 4 步：打开定时任务

```bash
sudo systemctl enable --now dk-backup-pull.timer
systemctl list-timers dk-backup-pull.timer --no-pager              # NEXT 应是下一个上海时间 04:30（或并行期间的 05:00）
```

## 日常

- 看结果：`systemctl status dk-backup-pull.service`，和 `journalctl -t dk-backup-pull --since today`。
- 出现以下日志时要查：
  - `FAIL rsync`：连不上腾讯云，或者钥匙、指纹有问题。
  - `FAIL bad name` 或 `FAIL integrity`：腾讯云上有不合规或损坏的文件。已经删掉，但腾讯云那边还在，每天会再报，要去腾讯云上查。
  - `FAIL latest backup is older than 26h`：腾讯云当天没生成备份，查那边的 `systemctl status dk-insight-backup.timer`。
  - `FAIL load`：装库失败。SQLite 文件保留，PostgreSQL 里仍是上一次的内容。
- 服务器迁移后：只改脚本顶部的 `SERVER=`，在新的 dk 服务器上配好 `dk-backup` 账号、rrsync 限制和这把公钥，并更新 `known_hosts`。
- 停用：`sudo systemctl disable --now dk-backup-pull.timer`。

## 恢复（用 incoming/ 里的 SQLite 文件，不用 PostgreSQL 那份）

```bash
# 1) 在新服务器上挑一份（一般是最新的），确认完整。immutable 只读打开，不在旁边留 -shm/-wal
f=$(sudo ls -1 /var/lib/dk-backup/incoming/insight-*.sqlite3 | sort | tail -1); sudo sqlite3 "file:$f?mode=ro&immutable=1" "PRAGMA integrity_check;"   # 应输出 ok
# 2) 拷到 dk 服务器的临时目录（用 dk 服务器上有 sudo 的运维账号；dk-backup 是只读的，不能用来上传）
sudo cat "$f" | ssh <运维账号>@<dk 服务器> 'cat > /tmp/insight-restore.sqlite3'
# 3) 在 dk 服务器上：停服务 → 旧库留底 → 删掉旧库的 -wal/-shm → 放回备份并恢复属主和权限 → 启服务
sudo systemctl stop dk-insight-api
sudo mv /var/lib/dk-insight/insight.sqlite3 /var/lib/dk-insight/insight.sqlite3.before-restore
sudo rm -f /var/lib/dk-insight/insight.sqlite3-wal /var/lib/dk-insight/insight.sqlite3-shm
sudo install -o dk-insight -g dk-insight -m 0600 /tmp/insight-restore.sqlite3 /var/lib/dk-insight/insight.sqlite3
sudo systemctl start dk-insight-api && curl -s https://dk.dreamotech.cn/api/v1/health
```

恢复后，备份生成时间之后的新注册、改密码、开通记录都会丢失，要另行补录。确认无误后再删 `.before-restore`。

## Mac mini 退役（由总控执行；不是本流程自动做的）

**前提**：本流程的定时任务已经**自己**在 04:30（或 05:00）跑成功至少一次，并且确认了以下三点：

- 日志最后是 `OK load dreamo_user_backup.dk_insight`。
- `incoming/` 里有 14 份。
- `_backup_meta.source_file` 是当天那份。

在此之前两套并行，Mac mini 不关。

1. **停掉 Mac mini 的定时任务**（在 Mac mini 上执行）：

   ```bash
   launchctl bootout gui/$(id -u)/cn.dreamotech.dk-backup-pull
   rm -f ~/Library/LaunchAgents/cn.dreamotech.dk-backup-pull.plist
   launchctl print gui/$(id -u)/cn.dreamotech.dk-backup-pull 2>&1 | head -1    # 应提示找不到这个服务
   ```

2. **删钥匙**：第 1 步做完当天就删，不需要再等。两把钥匙都只给旧流程用，留着只是多一个入口。
   - 腾讯云 `dk-backup` 的 `authorized_keys`：删掉注释为 `mac-mini-dk-backup` 的那一行，保留 `personsever-dk-backup`。

     ```bash
     sudo cp -a /home/dk-backup/.ssh/authorized_keys /home/dk-backup/.ssh/authorized_keys.bak-zs139
     sudo sed -i '/ mac-mini-dk-backup$/d' /home/dk-backup/.ssh/authorized_keys
     sudo grep -c 'personsever-dk-backup' /home/dk-backup/.ssh/authorized_keys   # 应为 1
     sudo grep -c 'mac-mini-dk-backup' /home/dk-backup/.ssh/authorized_keys      # 应为 0
     ```

   - 新服务器上 dev 账号里那把只能执行 `sudo /usr/local/bin/load-dk-backup` 的公钥：从 `~dev/.ssh/authorized_keys` 删掉那一行，同时删掉 sudoers 里允许执行 `load-dk-backup` 的规则（用 `visudo -f` 编辑，改完 `visudo -c`）。
   - 之后 `/usr/local/bin/load-dk-backup` 不再有人调用，可以删掉。删之前先确认第 2 步加的锁、或 05:00 的覆盖不再需要。05:00 的覆盖用 `sudo rm /etc/systemd/system/dk-backup-pull.timer.d/parallel.conf && sudo systemctl daemon-reload` 去掉。
   - 确认新流程不受影响：`sudo systemctl start dk-backup-pull.service` 仍然 `exit=0`。

3. **清理 Mac mini 上的用户数据**：快照里有用户的邮箱、密码哈希、访问记录。新服务器已有 14 份，Mac mini 上的都是重复的；任务停了以后也不会再按 14 份轮换，留着会越来越旧，超出「保留 14 份」。所以全部删掉：

   ```bash
   rm -rf ~/dk-backup/snapshots
   rm -f ~/.ssh/dk_backup_ed25519 ~/.ssh/dk_backup_ed25519.pub   # 拉腾讯云的私钥（第 2 步已在腾讯云撤销）
   # 推送到新服务器 load-dk-backup 用的那把私钥，也一并删掉（文件名按实际）
   ```

   - 如果 Mac mini 的 `postgres-db` 里还留着 ZS-138 装的 `dreamo_user_backup.dk_insight`，也删掉：`DROP SCHEMA dk_insight CASCADE`。整个库里没有别的 schema 的话，也可以删库。
   - `~/dk-backup/` 下的脚本和 `pull.log` 不含用户数据，可以一起删。
