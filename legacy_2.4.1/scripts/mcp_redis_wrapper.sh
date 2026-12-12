#!/bin/sh
# redis 留出服务器的包装：在工作目录内启动 redis-server（--daemonize yes，退出时 shutdown save 把 dump.rdb 落进工作目录），
# 前台跑 redis-mcp-server（必须前台：dash 会把后台任务 stdin 强制 /dev/null，MCP 一读 stdin 就 EOF 退出）。
set -u
WS="${MCP_REDIS_WS:?}"; PORT="${REDIS_PORT:-56379}"
mkdir -p "$WS" /tmp/mcplogs && chmod 777 /tmp/mcplogs
LOG="/tmp/mcplogs/redis_$$.log"
redis-cli -p "$PORT" ping 2>/dev/null | grep -q PONG || {
  redis-server --port "$PORT" --bind 127.0.0.1 --dir "$WS" --save '' --appendonly no \
    --logfile "$LOG" --daemonize yes >>"$LOG" 2>&1
  for _ in $(seq 1 100); do redis-cli -p "$PORT" ping 2>/dev/null | grep -q PONG && break; sleep 0.1; done
}
cleanup() { redis-cli -p "$PORT" shutdown save >>"$LOG" 2>&1; }
trap cleanup EXIT INT TERM
export REDIS_HOST=127.0.0.1 REDIS_PORT="$PORT"
/opt/mcpheldout6/bin/redis-mcp-server --host 127.0.0.1 --port "$PORT" 2>>"$LOG"
