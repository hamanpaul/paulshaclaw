#!/usr/bin/env bash
set -euo pipefail

start_bot_supervised() {
  local delay="${PSC_BOT_BACKOFF_BASE:-5}"
  if [[ ! "$delay" =~ ^[0-9]+$ ]]; then
    delay=5
  fi
  if (( delay > 120 )); then delay=120; fi  # 初值也套 120s 上限（誤設 PSC_BOT_BACKOFF_BASE 防護，review nitpick）
  local -a cmd=("$@")
  if [[ "${#cmd[@]}" -eq 0 ]]; then
    echo "start_bot_supervised requires a command" >&2
    return 1
  fi
  (
    if [[ -n "${PSC_BOT_SUPERVISOR_LOG:-}" ]]; then
      exec >>"$PSC_BOT_SUPERVISOR_LOG" 2>&1
    fi
    local child_pid="" respawn_count=0 status=0
    trap 'if [[ -n "${child_pid:-}" ]]; then kill -TERM "$child_pid" 2>/dev/null || true; wait "$child_pid" 2>/dev/null || true; fi; exit 0' INT TERM
    while true; do
      "${cmd[@]}" &
      child_pid=$!
      if wait "$child_pid"; then
        child_pid=""
        break
      fi
      status=$?
      child_pid=""
      respawn_count=$((respawn_count + 1))
      echo "bot exited unexpectedly (status=$status); respawn #$respawn_count in ${delay}s" >&2
      sleep "$delay"
      if (( delay > 0 )); then
        delay=$((delay * 6))
        if (( delay > 120 )); then
          delay=120
        fi
      fi
    done
  ) 200>&- &
  # supervisor subshell 必須關掉 fd 200：否則它繼承 start lock fd，start.sh 主
  # 程序死亡而 supervisor 孤兒化時鎖被永久持有，接管只能 fail-closed（#288）。
  TELEGRAM_PID=$!
}

operator_python_has_runtime() {
  local python="${1:-}"
  local repo="${2:?repo root is required}"
  local probe=$'import paulshaclaw.cost.config\nimport paulshaclaw.cockpit.app\nimport textual'
  [[ -n "$python" && -x "$python" ]] || return 1
  PYTHONPATH="$repo" "$python" -c "$probe" >/dev/null 2>&1
}

resolve_operator_python() {
  local repo="${1:?repo root is required}"
  local candidate
  local -a candidates=()

  candidates=(
    "$(command -v "${PSC_PYTHON:-}" 2>/dev/null || true)"
    "$repo/.venv/bin/python"
    "$(command -v python3 2>/dev/null || true)"
  )
  for candidate in "${candidates[@]}"; do
    if operator_python_has_runtime "$candidate" "$repo"; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

# preflight needs a Python that can execute the repository test suite, which
# imports the repo runtime (textual) on collection.  A system
# python3 that only provides pytest must be rejected here: accepting it turns a
# missing runtime into a wall of collection errors (#344).  The build frontend is
# checked and installed by scripts/preflight-tests.sh after this resolver
# selects the interpreter.
PREFLIGHT_RUNTIME_MODULES=(pytest textual)

preflight_python_has_runtime() {
  local python="${1:-}"
  local repo="${2:?repo root is required}"
  local probe
  [[ -n "$python" && -x "$python" ]] || return 1
  probe="$(printf '%s, ' "${PREFLIGHT_RUNTIME_MODULES[@]}")"
  probe="import ${probe%, }"
  PYTHONPATH="$repo" "$python" -c "$probe" >/dev/null 2>&1
}

# Report why one candidate was rejected: "缺 <modules>" or "不存在或不可執行".
preflight_python_reject_reason() {
  local python="${1:-}"
  local repo="${2:?repo root is required}"
  local module
  local -a missing=()
  [[ -n "$python" && -x "$python" ]] || { printf '不存在或不可執行'; return; }
  for module in "${PREFLIGHT_RUNTIME_MODULES[@]}"; do
    PYTHONPATH="$repo" "$python" -c "import $module" >/dev/null 2>&1 || missing+=("$module")
  done
  printf '缺 %s' "${missing[*]:-（probe 失敗）}"
}

resolve_preflight_python() {
  local repo="${1:?repo root is required}"
  local candidate label i
  local -a candidates=() labels=()

  # VIRTUAL_ENV sits before the repo .venv because governance engines run
  # preflight in a sanitized env that only forwards VIRTUAL_ENV (not PSC_PYTHON);
  # exporting it is how the manager points a bare worktree at its runtime.
  candidates=(
    "$(command -v "${PSC_PYTHON:-}" 2>/dev/null || true)"
    "${VIRTUAL_ENV:+$VIRTUAL_ENV/bin/python}"
    "$repo/.venv/bin/python"
    "$(command -v python3 2>/dev/null || true)"
  )
  labels=(PSC_PYTHON VIRTUAL_ENV "repo .venv" "PATH python3")
  for candidate in "${candidates[@]}"; do
    if preflight_python_has_runtime "$candidate" "$repo"; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  {
    printf 'preflight Python 需能 import %s；已試過的候選：\n' "${PREFLIGHT_RUNTIME_MODULES[*]}"
    for i in "${!candidates[@]}"; do
      label="${labels[$i]}"
      candidate="${candidates[$i]}"
      if [[ -z "$candidate" ]]; then
        printf '  %s：未設定\n' "$label"
      else
        printf '  %s：%s（%s）\n' "$label" "$candidate" "$(preflight_python_reject_reason "$candidate" "$repo")"
      fi
    done
    printf '請設 VIRTUAL_ENV 指向含上述模組的 venv，或設 PSC_PYTHON 指向可用的 Python 後重跑 preflight\n'
  } >&2
  return 1
}

ensure_xdg_runtime_dir() {
  # WSL 的非 login shell 常常沒有 XDG_RUNTIME_DIR，`systemctl --user` 因而
  # 「Failed to connect to bus」而被誤判成 systemd 不可用；start lock 的路徑也
  # 依賴它。目錄真的在就把預設值補回來。
  local candidate="${1:-/run/user/$(id -u)}"
  if [[ -n "${XDG_RUNTIME_DIR:-}" ]]; then
    return 0
  fi
  if [[ -d "$candidate" && -w "$candidate" ]]; then
    export XDG_RUNTIME_DIR="$candidate"
  fi
}

if [[ "${1:-}" == "--source-only" ]]; then
  return 0 2>/dev/null || exit 0
fi

# 必須早於 start_lock：它也吃 XDG_RUNTIME_DIR，晚補會讓同一台機器出現
# /tmp 與 /run/user/<uid> 兩個 lock 路徑，single-instance 保護就破了。
ensure_xdg_runtime_dir

# REPO/PY 解析必須在 lock 之前：接管 helper（launcher.lock takeover）需要 PY。
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$script_dir/.." && pwd)"
# The operator runtime needs the Textual cockpit and the paulshaclaw package.
# Prefer PSC_PYTHON, then the repo .venv, then system python3.  Thala M6: no
# orchestration-plane package is required; Thala is reached over its read-only
# consumer socket (PSC_THALA_CONSUMER_SOCKET).
if ! PY="$(resolve_operator_python "$REPO")"; then
  echo "找不到含完整 operator runtime（paulshaclaw、textual）的 python——請在 repo 執行 'python3 -m venv .venv && .venv/bin/python -m pip install --upgrade --force-reinstall -e .'（或設 PSC_PYTHON 指向具備完整 operator runtime 的 python）" >&2
  exit 1
fi

# #288：兩條啟動路徑（dev start.sh / release paulshaclaw）共用同一把 start lock，
# 「後起的為主」——先透過共用模組接管既有持有者（process 送 SIGTERM、systemd
# 持有者走 systemctl --user stop），停不掉即 fail-closed 不啟動。
start_lock="${PSC_START_LOCK:-${XDG_RUNTIME_DIR:-/tmp}/paulshaclaw-start.lock}"
if ! PYTHONPATH="$REPO" "$PY" -m paulshaclaw.launcher.lock takeover \
  --lock-file "$start_lock" --timeout "${PSC_TAKEOVER_TIMEOUT_SECONDS:-30}"; then
  echo "接管既有 operator shell 失敗（fail-closed，不啟動）" >&2
  exit 1
fi
# append 開檔：`>` 會在 flock 檢查前就截毀持有者 metadata。
exec 200>>"$start_lock"
flock -n 200 || { echo "接管後仍取不到 start lock（可能有並發啟動），fail-closed" >&2; exit 1; }
# flock 已在手上，write-holder 由路徑截斷重寫 metadata 是安全的。
PYTHONPATH="$REPO" "$PY" -m paulshaclaw.launcher.lock write-holder \
  --lock-file "$start_lock" --holder dev --pid $$ --source "$REPO"

# Load Telegram secrets and state config from well-known paths when not already
# set. Only fill in defaults if the files actually exist, so missing-config
# scenarios still fall through to the standard skip path.
_default_secret_env="$HOME/.config/paulshaclaw/paulshaclaw.telegram.secret.env"
_default_state_config="$HOME/.config/paulshaclaw/paulshaclaw.state.json"
if [[ -z "${PSC_TELEGRAM_BOT_TOKEN:-}" && -r "$_default_secret_env" ]]; then
  set -o allexport
  # shellcheck source=/dev/null
  source "$_default_secret_env"
  set +o allexport
fi
if [[ -z "${PSC_STAGE1_CONFIG:-}" && -r "$_default_state_config" ]]; then
  export PSC_STAGE1_CONFIG="$_default_state_config"
fi
unset _default_secret_env _default_state_config

mkdir -p ~/.agents/log
TELEGRAM_LOG=$HOME/.agents/log/telegram.log
TELEGRAM_READY_FILE=$HOME/.agents/run/telegram.ready
TELEGRAM_STARTUP_TIMEOUT=${PSC_TELEGRAM_STARTUP_TIMEOUT:-40}

# Extracted service entrypoints. Source-only mode loads function definitions
# without running their standalone main routines.
source "$script_dir/service-cost.sh" --source-only
source "$script_dir/service-dream.sh" --source-only
source "$script_dir/service-bot.sh" --source-only

cleanup() {
  if [[ "${CLEANED_UP:-0}" -eq 1 ]]; then
    return
  fi
  CLEANED_UP=1
  trap - EXIT INT TERM

  for pid in "${TELEGRAM_PID:-}" "${DREAM_PID:-}" "${COCKPIT_PID:-}" "${COST_REFRESH_PID:-}"; do
    if [[ -n "${pid}" ]]; then
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done

  for pid in "${TELEGRAM_PID:-}" "${DREAM_PID:-}" "${COCKPIT_PID:-}" "${COST_REFRESH_PID:-}"; do
    if [[ -n "${pid}" ]]; then
      wait "$pid" 2>/dev/null || true
    fi
  done
}

cleanup_term() {
  cleanup
  exit 143
}

cleanup_int() {
  cleanup
  exit 130
}

trap cleanup EXIT
trap cleanup_int INT
trap cleanup_term TERM

apply_stage8_footer() {
  if [[ -z "${TMUX:-}" ]]; then
    return 0
  fi
  if ! command -v tmux >/dev/null 2>&1; then
    return 0
  fi

  local footer_cmd
  local existing_right
  local footer_env
  local refresh_seconds
  footer_env=""
  if [[ -n "${PAULSHACLAW_CONFIG:-}" ]]; then
    printf -v footer_env 'PAULSHACLAW_CONFIG=%q ' "${PAULSHACLAW_CONFIG}"
  fi
  footer_cmd="#(PYTHONPATH=${REPO} ${footer_env}${PY} -m paulshaclaw.cost.status --no-refresh)"
  existing_right="$(tmux show-option -qv status-right 2>/dev/null || true)"
  refresh_seconds="$(load_stage8_tmux_refresh_seconds | tr -d '\r' | tail -n 1)"
  if [[ ! "${refresh_seconds}" =~ ^[0-9]+$ ]]; then
    refresh_seconds=30
  fi

  tmux set-option status-interval "${refresh_seconds}"
  # tmux defaults status-right-length to 40, which clips the footer mid-segment
  # (e.g. "cc~ 5h:82%"). Widen it so the full cdx/cc/cpt line is visible.
  tmux set-option status-right-length 200
  case "${existing_right}" in
    "${footer_cmd}"*)
      # 完全匹配當前 footer_cmd，無需更新
      return 0
      ;;
    *"paulshaclaw.cost.status"*)
      # 舊版本（路徑不同）：用 bash regex 切片替換，
      # 避免 sed 對 footer_cmd 內含的 / & 等特殊字元踩雷。
      local pattern updated_right
      pattern='^(.*)#\([^)]*paulshaclaw\.cost\.status[^)]*\)(.*)$'
      if [[ "${existing_right}" =~ $pattern ]]; then
        updated_right="${BASH_REMATCH[1]}${footer_cmd}${BASH_REMATCH[2]}"
      else
        updated_right="${footer_cmd}"
      fi
      tmux set-option status-right "${updated_right}"
      ;;
    "")
      tmux set-option status-right "${footer_cmd}"
      ;;
    *)
      tmux set-option status-right "${existing_right} ${footer_cmd}"
      ;;
  esac
}

apply_stage8_footer
# TMUX guard 在呼叫端（保 main 行為：tmux 外的 dev 啟動不跑 cost loop）；
# systemd 路徑由 service-cost.sh 直跑、不受此限（#219 F2）。
if [[ -n "${TMUX:-}" ]]; then
  start_cost_refresh_loop
fi

# Telegram listener (background when config is present)
telegram_token_present=0
telegram_config_present=0
telegram_config_readable=0
if [[ -n "${PSC_TELEGRAM_BOT_TOKEN:-}" ]]; then
  telegram_token_present=1
fi
if [[ -n "${PSC_STAGE1_CONFIG:-}" ]]; then
  telegram_config_present=1
  if [[ -r "${PSC_STAGE1_CONFIG}" ]]; then
    telegram_config_readable=1
  fi
fi

if [[ "$telegram_token_present" -eq 0 && "$telegram_config_present" -eq 0 ]]; then
  echo "telegram skipped: missing PSC_TELEGRAM_BOT_TOKEN or PSC_STAGE1_CONFIG"
elif [[ "$telegram_token_present" -eq 1 && "$telegram_config_present" -eq 1 && "$telegram_config_readable" -eq 1 ]]; then
  :
else
  echo "telegram startup requires both PSC_TELEGRAM_BOT_TOKEN and readable PSC_STAGE1_CONFIG" >&2
  exit 1
fi

# Thala M6（WP-C9）：start.sh 不安裝、偵測或啟動任何編排平面服務；cockpit 與
# bot 只經 Thala 的唯讀 consumer socket 查詢狀態。

# Stagger heavy service startups so their interpreter/import bursts do not all
# land on the same second and recreate the boot-time memory spike.
sleep 2

# Stage 2: memory dream loop (bound to this start.sh lifecycle)
start_dream_loop

if [[ "$telegram_token_present" -eq 1 && "$telegram_config_present" -eq 1 && "$telegram_config_readable" -eq 1 ]]; then
  mkdir -p "$(dirname "$TELEGRAM_READY_FILE")"
  : > "$TELEGRAM_READY_FILE"
  export PSC_TELEGRAM_READY_FILE="$TELEGRAM_READY_FILE"
  export PSC_BOT_SUPERVISOR_LOG="$TELEGRAM_LOG"
  start_bot_supervised run_telegram_listener_once
  telegram_ready_deadline=$((SECONDS + TELEGRAM_STARTUP_TIMEOUT))
  while true; do
    if [[ -s "$TELEGRAM_READY_FILE" ]]; then
      break
    fi
    if ! kill -0 "$TELEGRAM_PID" 2>/dev/null; then
      wait "$TELEGRAM_PID" 2>/dev/null || true
      echo "telegram listener exited before ready" >&2
      exit 1
    fi
    if (( SECONDS >= telegram_ready_deadline )); then
      echo "telegram listener readiness timeout" >&2
      exit 1
    fi
    sleep 0.05
  done
  if ! kill -0 "$TELEGRAM_PID" 2>/dev/null; then
    wait "$TELEGRAM_PID" 2>/dev/null || true
    echo "telegram listener exited after ready" >&2
    exit 1
  fi
  telegram_ready_stabilize_deadline=$((SECONDS + 1))
  while true; do
    telegram_state=$(ps -o stat= -p "$TELEGRAM_PID" 2>/dev/null | tr -d '[:space:]')
    if [[ -z "$telegram_state" || "$telegram_state" == *Z* ]]; then
      wait "$TELEGRAM_PID" 2>/dev/null || true
      echo "telegram listener not healthy after ready" >&2
      exit 1
    fi
    if (( SECONDS >= telegram_ready_stabilize_deadline )); then
      break
    fi
    sleep 0.05
  done
  echo "telegram pid=$TELEGRAM_PID"
fi

# Keep the cockpit launch off the prior startup second as well so the last
# large TUI process does not stack onto the same burst.
sleep 2

# Stage 11: cockpit TUI (background with real stdin so Textual gets a TTY)
# Background processes default to /dev/null stdin; Textual raises
# ParseError("end of file reached") immediately. Probe /dev/tty in a subshell
# (avoids "No such device or address" when there is no controlling terminal,
# e.g. in CI or the test harness). Use /dev/null as fallback.
_cockpit_stdin=/dev/null
if (exec </dev/tty) 2>/dev/null; then
  _cockpit_stdin=/dev/tty
fi
PYTHONPATH="$REPO" "$PY" -m paulshaclaw.cockpit --cockpit-pane "${TMUX_PANE:?must run inside tmux}" < "$_cockpit_stdin" 200>&- &
COCKPIT_PID=$!
if wait "$COCKPIT_PID"; then
  exit 0
else
  cockpit_status=$?
  exit "$cockpit_status"
fi
