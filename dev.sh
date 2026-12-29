#!/usr/bin/env bash
# turbo-stock-panel — 一键启动前后端
#
# 用法:
#   ./dev.sh                          # 默认 backend:3018  frontend:3011
#   ./dev.sh --force                  # 仅重启本项目已有实例
#   ./dev.sh --no-reload              # 关闭 uvicorn --reload
#   BACKEND_PORT=8000 ./dev.sh        # 改后端端口
#   FRONTEND_PORT=5173 ./dev.sh       # 改前端端口
#
# Ctrl-C 同时关闭两端。

set -euo pipefail

FORCE="${FORCE:-0}"
NO_RELOAD="${NO_RELOAD:-0}"
while [ "$#" -gt 0 ]; do
  case "$1" in
    -f|--force)
      FORCE=1
      ;;
    --no-reload)
      NO_RELOAD=1
      ;;
    -h|--help)
      echo "用法: ./dev.sh [-f|--force] [--no-reload]"
      echo "环境变量: BACKEND_PORT, FRONTEND_PORT, HOST, PORT, BACKEND_EXTRAS, FORCE, NO_RELOAD"
      exit 0
      ;;
    *)
      echo "[dev] 未知参数: $1 (支持 --force, --no-reload, --help)" >&2
      exit 1
      ;;
  esac
  shift
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"

# Read only the launcher-owned keys from .env. Do not source the whole file:
# .env is data, not a shell script, and may contain values that are unsafe or
# invalid as Bash syntax. Exported environment variables keep highest priority.
read_dotenv_value() {
  local key="$1"
  if [[ ! -f "$ROOT/.env" ]]; then
    return 0
  fi
  awk -v wanted="$key" '
    $0 ~ "^[[:space:]]*" wanted "[[:space:]]*=" {
      sub(/^[^=]*=/, "")
      sub(/[[:space:]]+#.*$/, "")
      gsub(/^[[:space:]]+|[[:space:]]+$/, "")
      if (($0 ~ /^".*"$/) || ($0 ~ /^\047.*\047$/)) {
        $0 = substr($0, 2, length($0) - 2)
      }
      print
      exit
    }
  ' "$ROOT/.env"
}

ENV_HOST="$(read_dotenv_value HOST)"
ENV_PORT="$(read_dotenv_value PORT)"
BACKEND_HOST="${HOST:-${ENV_HOST:-0.0.0.0}}"
# Keep BACKEND_PORT as a backwards-compatible explicit override.
BACKEND_PORT="${BACKEND_PORT:-${PORT:-${ENV_PORT:-3018}}}"
FRONTEND_PORT="${FRONTEND_PORT:-3011}"
UVICORN_ENV_ARGS=()
if [[ -f "$ROOT/.env" ]]; then
  UVICORN_ENV_ARGS=(--env-file "$ROOT/.env")
fi
DISPLAY_HOST="$BACKEND_HOST"
if [[ "$DISPLAY_HOST" == "0.0.0.0" || "$DISPLAY_HOST" == "::" ]]; then
  DISPLAY_HOST="localhost"
fi

# Match Docker's BACKEND_EXTRAS behavior so old CPUs can select Polars'
# rtcompat runtime before the backend starts. An exported value wins over .env.
if [[ -z "${BACKEND_EXTRAS+x}" && -f "$ROOT/.env" ]]; then
  BACKEND_EXTRAS="$(read_dotenv_value BACKEND_EXTRAS)"
fi
BACKEND_EXTRAS="${BACKEND_EXTRAS:-}"
BACKEND_EXTRA_ARGS=()
if [[ -n "$BACKEND_EXTRAS" ]]; then
  read -r -a backend_extras <<< "$BACKEND_EXTRAS"
  for extra in "${backend_extras[@]}"; do
    BACKEND_EXTRA_ARGS+=(--extra "$extra")
  done
fi

BLUE='\033[0;34m'
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
GRAY='\033[0;90m'
NC='\033[0m'

info()  { echo -e "${GRAY}[dev]${NC} $*"; }
ok()    { echo -e "${GREEN}[dev]${NC} $*"; }
warn()  { echo -e "${YELLOW}[dev]${NC} $*"; }
err()   { echo -e "${RED}[dev]${NC} $*" >&2; }

# ===== 1. 依赖检查 =====
require_cmd() {
  local cmd="$1" hint="$2"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    err "$cmd 未安装"
    echo "       安装方式:$hint"
    exit 1
  fi
}

require_cmd uv   "curl -LsSf https://astral.sh/uv/install.sh | sh"
require_cmd pnpm "npm i -g pnpm   或   corepack enable && corepack prepare pnpm@9 --activate"

# ===== 2. 端口归属预检 —— 绝不终止外部进程 =====
list_port_pids() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u || true
  fi
}

is_repo_owned_cmd() {
  local role="$1" cmd="$2"
  if [ "$role" = "backend" ]; then
    [[ "$cmd" == *"uvicorn"* && "$cmd" == *"app.main:app"* && "$cmd" == *"$BACKEND_DIR"* ]]
    return $?
  fi
  if [ "$role" = "frontend" ]; then
    [[ "$cmd" == *"$FRONTEND_DIR"* && ( "$cmd" == *"vite"* || "$cmd" == *"pnpm"* ) ]]
    return $?
  fi
  return 1
}

find_repo_owner_pid() {
  local cur="$1" role="$2" owner="" hop=0 cmd ppid
  while [ "$hop" -le 6 ] && [ -n "$cur" ] && [ "$cur" -gt 1 ] 2>/dev/null; do
    cmd=$(ps -o command= -p "$cur" 2>/dev/null || true)
    if [ -n "$cmd" ] && is_repo_owned_cmd "$role" "$cmd"; then
      owner="$cur"
    fi
    ppid=$(ps -o ppid= -p "$cur" 2>/dev/null | tr -d ' ' || true)
    if [ -z "$ppid" ] || [ "$ppid" = "$cur" ]; then
      break
    fi
    cur="$ppid"
    hop=$((hop + 1))
  done
  if [ -n "$owner" ]; then
    echo "$owner"
  fi
}

find_free_port() {
  local start="$1" exclude="$2" candidate=$((start + 1)) limit=$((start + 100))
  if [ "$limit" -gt 65535 ]; then
    limit=65535
  fi
  while [ "$candidate" -le "$limit" ]; do
    if [ "$candidate" != "$exclude" ] && [ -z "$(list_port_pids "$candidate")" ]; then
      echo "$candidate"
      return 0
    fi
    candidate=$((candidate + 1))
  done
  echo ""
}

wait_port_released() {
  local name="$1" port="$2" i=0 left=""
  while [ "$i" -lt 10 ]; do
    left=$(list_port_pids "$port")
    if [ -z "$left" ]; then
      ok "端口 $port($name) 已释放"
      return 0
    fi
    sleep 0.5
    i=$((i + 1))
  done
  err "端口 $port($name) 仍被占用: $(echo "$left" | xargs)"
  return 1
}

hash_file() {
  local file="$1"
  if [ ! -f "$file" ]; then
    echo "missing"
    return 0
  fi
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print $1}'
  else
    cksum "$file" | awk '{print $1 ":" $2}'
  fi
}

kill_pid_list() {
  local pids="$1" left=""
  if [ -z "$pids" ]; then
    return 0
  fi
  echo "$pids" | xargs kill 2>/dev/null || true
  sleep 1
  left=$(echo "$pids" | xargs -n1 sh -c 'kill -0 "$0" 2>/dev/null && echo "$0"' || true)
  if [ -n "$left" ]; then
    echo "$left" | xargs kill -9 2>/dev/null || true
    sleep 0.5
  fi
}

inspect_port_conflicts() {
  local role="$1" port="$2" pids pid owner cmd
  pids=$(list_port_pids "$port")
  if [ -z "$pids" ]; then
    return 0
  fi
  for pid in $pids; do
    owner=$(find_repo_owner_pid "$pid" "$role")
    if [ -n "$owner" ]; then
      if [ "$role" = "backend" ]; then
        REPO_BACKEND_OWNERS="$REPO_BACKEND_OWNERS $owner"
      else
        REPO_FRONTEND_OWNERS="$REPO_FRONTEND_OWNERS $owner"
      fi
    else
      cmd=$(ps -o comm= -p "$pid" 2>/dev/null || echo "unknown")
      err "端口 $port($role) 正被外部进程 $cmd (PID: $pid) 占用, 拒绝终止"
      HAS_EXTERNAL_CONFLICT=1
      if [ "$role" = "backend" ]; then
        BACKEND_EXT_CONFLICT=1
      else
        FRONTEND_EXT_CONFLICT=1
      fi
    fi
  done
}

# 按本仓库 venv 的绝对路径识别同端口后端进程组。
find_repo_backend_pids() {
  local pattern="$BACKEND_DIR/.venv/bin/python -m uvicorn app.main:app"
  local pids="" others="" pid cmd
  pids=$(pgrep -f "$pattern" 2>/dev/null || true)
  if [ -z "$pids" ]; then
    return 0
  fi
  for pid in $pids; do
    cmd=$(ps -o command= -p "$pid" 2>/dev/null || true)
    if [[ "$cmd" == *"--port $BACKEND_PORT"* ]]; then
      REPO_BACKEND_OWNERS="$REPO_BACKEND_OWNERS $pid"
    else
      others="$others $pid"
    fi
  done
  if [ -n "$others" ]; then
    warn "检测到其他端口上的本项目后端实例 (PID:$others), 未处理。"
  fi
}

HAS_EXTERNAL_CONFLICT=0
BACKEND_EXT_CONFLICT=0
FRONTEND_EXT_CONFLICT=0
REPO_BACKEND_OWNERS=""
REPO_FRONTEND_OWNERS=""

inspect_port_conflicts backend  "$BACKEND_PORT"
inspect_port_conflicts frontend "$FRONTEND_PORT"

if [ "$HAS_EXTERNAL_CONFLICT" -eq 1 ]; then
  SUG_BACKEND="$BACKEND_PORT"
  SUG_FRONTEND="$FRONTEND_PORT"
  if [ "$BACKEND_EXT_CONFLICT" -eq 1 ]; then
    SUG_BACKEND=$(find_free_port "$BACKEND_PORT" "$FRONTEND_PORT")
  fi
  if [ "$FRONTEND_EXT_CONFLICT" -eq 1 ]; then
    SUG_FRONTEND=$(find_free_port "$FRONTEND_PORT" "$SUG_BACKEND")
  fi
  if [ -n "$SUG_BACKEND" ] && [ -n "$SUG_FRONTEND" ]; then
    warn "请改用空闲端口启动: BACKEND_PORT=$SUG_BACKEND FRONTEND_PORT=$SUG_FRONTEND ./dev.sh"
  else
    warn "请指定空闲端口启动: BACKEND_PORT=<port> FRONTEND_PORT=<port> ./dev.sh"
  fi
  exit 1
fi

find_repo_backend_pids
ALL_REPO_OWNERS=$(echo "$REPO_BACKEND_OWNERS $REPO_FRONTEND_OWNERS" | tr ' ' '\n' | awk 'NF && !seen[$0]++' | xargs || true)
if [ -n "$ALL_REPO_OWNERS" ]; then
  if [ "$FORCE" != "1" ]; then
    warn "检测到本项目已有实例 (PID: $ALL_REPO_OWNERS), 本次启动取消"
    SUG_BACKEND=$(find_free_port "$BACKEND_PORT" "$FRONTEND_PORT")
    SUG_FRONTEND=$(find_free_port "$FRONTEND_PORT" "$BACKEND_PORT")
    warn "如需重启本项目实例请加 --force; 或换端口: BACKEND_PORT=$SUG_BACKEND FRONTEND_PORT=$SUG_FRONTEND ./dev.sh"
    exit 1
  fi
  warn "结束本项目同端口实例 PID: $ALL_REPO_OWNERS"
  kill_pid_list "$ALL_REPO_OWNERS"
  if [ -n "$REPO_BACKEND_OWNERS" ]; then
    wait_port_released backend "$BACKEND_PORT"
  fi
  if [ -n "$REPO_FRONTEND_OWNERS" ]; then
    wait_port_released frontend "$FRONTEND_PORT"
  fi
fi

# ===== 3. 依赖安装 (按 lockfile 摘要判断) =====
NORMALIZED_EXTRAS=""
if [ "${#BACKEND_EXTRA_ARGS[@]}" -gt 0 ]; then
  NORMALIZED_EXTRAS=$(printf '%s\n' "${BACKEND_EXTRAS}" | tr ' ' '\n' | awk 'NF' | sort -u | xargs || true)
fi

BACKEND_STAMP_FILE="$BACKEND_DIR/.venv/.tsp-deps-stamp"
BACKEND_STAMP="uv.lock:$(hash_file "$BACKEND_DIR/uv.lock")|pyproject.toml:$(hash_file "$BACKEND_DIR/pyproject.toml")|extras:$NORMALIZED_EXTRAS"
CURRENT_BACKEND_STAMP=""
if [ -f "$BACKEND_STAMP_FILE" ]; then
  CURRENT_BACKEND_STAMP=$(cat "$BACKEND_STAMP_FILE" 2>/dev/null || true)
fi

if [ ! -x "$BACKEND_DIR/.venv/bin/python" ] || [ "$CURRENT_BACKEND_STAMP" != "$BACKEND_STAMP" ]; then
  if [ ! -x "$BACKEND_DIR/.venv/bin/python" ]; then
    info "后端首次启动 — 安装 Python 依赖(约 1-2 分钟)..."
  elif [ -n "$NORMALIZED_EXTRAS" ]; then
    info "同步后端 Python 依赖 (lockfile/extras 变化), extras: $NORMALIZED_EXTRAS"
  else
    info "同步后端 Python 依赖 (uv.lock/pyproject.toml 变化)..."
  fi
  # macOS 自带 bash 3.2 在 set -u 下展开空数组会报 unbound variable,
  # ${arr[@]+"${arr[@]}"} 守卫:数组为空时展开为零个参数,非空时逐个带引号展开。
  ( cd "$BACKEND_DIR" && uv sync --frozen ${BACKEND_EXTRA_ARGS[@]+"${BACKEND_EXTRA_ARGS[@]}"} )
  printf '%s' "$BACKEND_STAMP" > "$BACKEND_STAMP_FILE"
  ok "后端依赖已同步"
fi

FRONTEND_STAMP_FILE="$FRONTEND_DIR/node_modules/.tsp-deps-stamp"
FRONTEND_STAMP="pnpm-lock.yaml:$(hash_file "$FRONTEND_DIR/pnpm-lock.yaml")|package.json:$(hash_file "$FRONTEND_DIR/package.json")"
CURRENT_FRONTEND_STAMP=""
if [ -f "$FRONTEND_STAMP_FILE" ]; then
  CURRENT_FRONTEND_STAMP=$(cat "$FRONTEND_STAMP_FILE" 2>/dev/null || true)
fi

if [ ! -d "$FRONTEND_DIR/node_modules" ] || [ "$CURRENT_FRONTEND_STAMP" != "$FRONTEND_STAMP" ]; then
  info "同步前端 Node 依赖 (lockfile/package.json 变化或缺少 node_modules)..."
  if [ -f "$FRONTEND_DIR/pnpm-lock.yaml" ]; then
    ( cd "$FRONTEND_DIR" && pnpm install --frozen-lockfile )
  else
    ( cd "$FRONTEND_DIR" && pnpm install )
  fi
  printf '%s' "$FRONTEND_STAMP" > "$FRONTEND_STAMP_FILE"
  ok "前端依赖已同步"
fi

# ===== 4. 启动 + 日志前缀 =====
PIDS=()

# 结束整棵子树: 只 kill 子 shell 自己会把 uvicorn/vite 留在原地变成孤儿
# (实测存在存活数天的残留 vite)。递归先杀后代再杀父进程。
kill_tree() {
  local pid="$1" child
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    kill_tree "$child"
  done
  kill "$pid" 2>/dev/null || true
}

cleanup() {
  echo
  info "关闭服务..."
  for pid in "${PIDS[@]:-}"; do
    if [ -n "$pid" ]; then
      kill_tree "$pid"
    fi
  done
  # 等子进程退出,避免孤儿
  wait 2>/dev/null || true
  ok "已退出"
  exit 0
}
trap cleanup INT TERM

# 用 awk 加前缀(macOS sed 没有 -u line-buffered,改用 awk + fflush 兼容)
prefix_awk() {
  awk -v p="$1" '{ print p $0; fflush() }'
}

echo
echo -e "${BLUE}╭──────────────────────────────────────────────╮${NC}"
echo -e "${BLUE}│${NC}  ${GREEN}turbo-stock-panel${NC}                           ${BLUE}│${NC}"
echo -e "${BLUE}│${NC}                                              ${BLUE}│${NC}"
echo -e "${BLUE}│${NC}  backend   ${YELLOW}http://$DISPLAY_HOST:$BACKEND_PORT${NC}          ${BLUE}│${NC}"
echo -e "${BLUE}│${NC}  frontend  ${YELLOW}http://$DISPLAY_HOST:$FRONTEND_PORT${NC}          ${BLUE}│${NC}"
echo -e "${BLUE}│${NC}                                              ${BLUE}│${NC}"
echo -e "${BLUE}│${NC}  Ctrl-C 同时关闭两端                          ${BLUE}│${NC}"
echo -e "${BLUE}╰──────────────────────────────────────────────╯${NC}"
echo

UVICORN_RELOAD_ARGS=()
if [ "$NO_RELOAD" != "1" ]; then
  UVICORN_RELOAD_ARGS=(--reload)
fi

(
  cd "$BACKEND_DIR"
  # --no-sync: 跳过依赖解析, 直接用已安装的 .venv。
  # 比 --frozen 更彻底: 不校验 lockfile, 避免镜像源 403/网络抖动导致后端起不来。
  # python -m uvicorn: 强制用 venv 的解释器和 uvicorn 模块, 防止 PATH 里
  # 其他 Python(如 /usr/local/bin/uvicorn) 抢先, 导致用错误版本启动后端。
  uv run --no-sync python -m uvicorn app.main:app ${UVICORN_ENV_ARGS[@]+"${UVICORN_ENV_ARGS[@]}"} ${UVICORN_RELOAD_ARGS[@]+"${UVICORN_RELOAD_ARGS[@]}"} \
    --host "$BACKEND_HOST" --port "$BACKEND_PORT" 2>&1 \
    | prefix_awk "$(printf "${BLUE}[backend ]${NC} ")"
) &
PIDS+=("$!")

(
  cd "$FRONTEND_DIR"
  BACKEND_HOST="$BACKEND_HOST" BACKEND_PORT="$BACKEND_PORT" \
    pnpm dev --host "$BACKEND_HOST" --port "$FRONTEND_PORT" 2>&1 \
    | prefix_awk "$(printf "${GREEN}[frontend]${NC} ")"
) &
PIDS+=("$!")

# 等任一退出(bash 4.3+)或全部退出(老 bash)
if wait -n 2>/dev/null; then
  warn "其中一个进程退出,正在关闭另一个..."
  cleanup
else
  # 老 bash 没有 wait -n,退化为 wait 全部
  wait
fi
