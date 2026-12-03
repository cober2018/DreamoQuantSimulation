#!/bin/sh
# 网页发版时保留旧版本的资源文件（ZS-155）：发版前打开的标签页还会去取旧的分块，取不到页面就打不开。
# 在切 web/current 之前运行：把即将被换下的 release 的 assets 复制进共享归档，再删掉归档里超过保留期的文件。
#   sudo sh deploy/dk/web-archive-assets.sh /opt/dk-insight/web /opt/dk-insight/web/releases/<被换下的 ts> [保留天数，默认 7]
# - 只复制带哈希的文件（名字形如 xxx-AbCd1234.js）；index.html、spa.html 之类不进归档。
# - cp 不保留原时间：归档里文件的修改时间 = 它被换下的时间，保留期从这一刻算起。
# - nginx 的 /assets/ 先找 web/current，找不到才找归档（location @assets_archive）；所以清掉归档里的文件不影响当前版本。
# - 手动清理：sudo find /opt/dk-insight/web/archive/assets -type f -mmin +$((7*1440)) -delete
set -eu
WEB=${1:?用法：web-archive-assets.sh <web 根目录> <被换下的 release 目录> [保留天数]}
OUT=${2:?缺少被换下的 release 目录}
DAYS=${3:-7}
ARCH="$WEB/archive/assets"
install -d -m 0755 "$ARCH"
n=0
if [ -d "$OUT/assets" ]; then
  for f in "$OUT"/assets/*; do
    [ -f "$f" ] || continue
    case "$(basename "$f")" in
      *-????????.*) cp -f "$f" "$ARCH/" && chmod 0644 "$ARCH/$(basename "$f")" && n=$((n + 1)) ;;
    esac
  done
fi
old=$(find "$ARCH" -maxdepth 1 -type f -mmin +$((DAYS * 1440)) | wc -l | tr -d ' ')
find "$ARCH" -maxdepth 1 -type f -mmin +$((DAYS * 1440)) -delete
echo "ARCHIVE OK: 归档 $n 个文件，清掉超过 $DAYS 天的 $old 个，归档现有 $(find "$ARCH" -maxdepth 1 -type f | wc -l | tr -d ' ') 个"
