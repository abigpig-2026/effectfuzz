#!/bin/sh
# postgres 留出服务器的包装：集群模板在镜像里预先 initdb+createdb（/opt/pgtpl，含 app 库），
# 每次调用把模板拷进工作目录 pgdata/、启动 postmaster、前台跑 postgresql-mcp（必须前台：dash 会把后台任务 stdin 强制 /dev/null），
# MCP 进程一退出就 stop -m fast 落盘。运行噪声文件（WAL/pg_control/postmaster.* 等）由配置 snap_exclude 从语义快照排除。
set -u
WS="${MCP_PG_WS:?}"; PORT="${PGPORT:-55432}"
mkdir -p "$WS" /tmp/mcplogs && chmod 777 /tmp/mcplogs
PGBIN=$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1)
[ -n "$PGBIN" ] || { echo "no postgresql binaries" >&2; exit 1; }
[ -d /opt/pgtpl ] || { echo "no /opt/pgtpl template" >&2; exit 1; }
LOG="/tmp/mcplogs/pg_$$.log"
chown -R postgres:postgres "$WS"   # root 先改归属，su 里才能拷模板/启动
su postgres -s /bin/sh -c '
  WS="$1"; PORT="$2"; PGBIN="$3"; LOG="$4"
  if [ ! -s "$WS/pgdata/PG_VERSION" ]; then
    rm -rf "$WS/pgdata"
    cp -a /opt/pgtpl "$WS/pgdata"
  fi
  HOME=/tmp "$PGBIN/pg_ctl" -D "$WS/pgdata" -o "-p $PORT -c listen_addresses=127.0.0.1" \
    -l "$LOG" -w -t 60 start >>"$LOG" 2>&1
' _ "$WS" "$PORT" "$PGBIN" "$LOG" || { echo "pg start failed" >&2; exit 1; }
cleanup() { su postgres -s /bin/sh -c '"$1/pg_ctl" -D "$2/pgdata" -m fast stop' _ "$PGBIN" "$WS" >>"$LOG" 2>&1; }
trap cleanup EXIT INT TERM
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT="$PORT" POSTGRES_USER=postgres POSTGRES_PASSWORD=postgres \
       POSTGRES_DB=app POSTGRES_SSLMODE=disable ALLOW_WRITE_OPERATIONS=true
/opt/mcpheldout5/bin/postgresql-mcp 2>>"$LOG"
