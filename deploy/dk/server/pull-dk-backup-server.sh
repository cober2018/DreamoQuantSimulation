#!/bin/bash
# 在新服务器 personsever（Ubuntu）上以 root 运行（ZS-139）：每天从腾讯云 dk 服务器拉取用户库 SQLite 备份，
# 逐个做完整性检查，只保留最新 14 份，再把最新一份整份装进 postgres-db 的 dreamo_user_backup.dk_insight。
# 由 systemd 的 dk-backup-pull.timer 每天 04:30（上海时间）触发；输出进 journald，标签 dk-backup-pull。
# 只打印文件名、表名、行数，不打印用户数据。重复执行不报错。安装见 SETUP-ON-SERVER.md。
set -euo pipefail

SERVER="101.35.245.53"                          # 腾讯云 dk 服务器。迁移后只改这一处
KEY="/etc/dreamo/dk-backup/id_ed25519"          # 只读专用钥匙（服务器上生成，root 600）
KNOWN_HOSTS="/etc/dreamo/dk-backup/known_hosts"
KEEP=14                                         # 保留份数，和隐私政策「每日一份，保留 14 份」一致
MAX_AGE_HOURS=26                                # 服务器每天 03:30 备份；最新一份超过 26 小时算异常
DEST="${DK_BACKUP_DIR:-/var/lib/dk-backup/incoming}"
LOADER="${LOADER:-/opt/dreamo/backups/load_dk_backup_pg.py}"
PG_DB="${PG_DB:-dreamo_user_backup}"
PG_SCHEMA="${PG_SCHEMA:-dk_insight}"
DOCKER="/usr/bin/docker"
CONTAINER="postgres-db"
RSYNC="${RSYNC:-/usr/bin/rsync}"                # 自测时换成假命令
SQLITE="${SQLITE:-/usr/bin/sqlite3}"
PYTHON="${PYTHON:-/usr/bin/python3}"
LOCK="${LOCK:-/run/lock/dk-backup-pull.lock}"
NAME_RE='^insight-[0-9]{8}-[0-9]{6}\.sqlite3$'

failed=0
log() { echo "$*"; }
err() { echo "FAIL $*" >&2; failed=1; }

umask 077
mkdir -p "$DEST"
chmod 700 "$DEST"

# 同一时间只跑一份（手动跑和定时任务撞上时，后来的等前一个跑完）
if command -v flock >/dev/null 2>&1; then
  exec 9>"$LOCK"
  flock -w 1800 9 || { err "lock: 等了 30 分钟还没拿到 $LOCK"; exit 1; }
fi

# 1) 拉取：rrsync 只读，不能带 -a/-r，按文件名通配；-t 保留服务器上的修改时间，已拉过的不会重传
if ! "$RSYNC" -t -e "ssh -i $KEY -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$KNOWN_HOSTS" \
    "dk-backup@$SERVER:insight-*.sqlite3" "$DEST/"; then
  err "rsync"; exit 1
fi

# 2) 逐个检查：文件名不合法、完整性检查不过的都删掉并记失败
#    按 immutable 只读打开：备份是 WAL 模式，普通打开会在旁边留下 -shm/-wal（ZS-138）
shopt -s nullglob
for f in "$DEST"/insight-*.sqlite3; do
  b=$(basename "$f")
  if ! [[ "$b" =~ $NAME_RE ]]; then
    err "bad name, removed: $b"; rm -f -- "$f"; continue
  fi
  ok=$("$SQLITE" "file:$f?mode=ro&immutable=1" "PRAGMA integrity_check;" 2>&1 || true)
  if [ "$ok" != "ok" ]; then
    err "integrity, removed: $b"; rm -f -- "$f"
  fi
done

# 3) 只留最新 KEEP 份（文件名带时间，按文件名排序即时间顺序）
files=()
while IFS= read -r f; do files+=("$f"); done < <(printf '%s\n' "$DEST"/insight-*.sqlite3 | grep -E "/insight-[0-9]{8}-[0-9]{6}\.sqlite3$" | sort)
if [ "${#files[@]}" -eq 0 ]; then err "no valid backup in $DEST"; exit 1; fi
if [ "${#files[@]}" -gt "$KEEP" ]; then
  for f in "${files[@]:0:${#files[@]}-KEEP}"; do rm -f -- "$f"; log "removed old: $(basename "$f")"; done
  files=("${files[@]: -$KEEP}")
fi
latest="${files[${#files[@]}-1]}"
log "OK pull: latest $(basename "$latest"), ${#files[@]} files kept"

# 4) 最新一份太旧：告警（照样装库，最后退出码非 0）
age=$(( $(date +%s) - $(stat -c %Y "$latest" 2>/dev/null || stat -f %m "$latest") ))
if [ "$age" -gt $(( MAX_AGE_HOURS * 3600 )) ]; then
  err "latest backup is older than ${MAX_AGE_HOURS}h: $(basename "$latest") ($(( age / 3600 ))h)"
fi

# 5) 装库：调用现有的 load_dk_backup_pg.py（整份替换、事务内核对行数，只打印表名和行数）
if "$PYTHON" "$LOADER" "$latest" --db "$PG_DB" --schema "$PG_SCHEMA" --docker "$DOCKER" --container "$CONTAINER"; then
  log "OK load $PG_DB.$PG_SCHEMA"
else
  err "load $PG_DB.$PG_SCHEMA"
fi

exit "$failed"
