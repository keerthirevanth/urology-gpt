#!/usr/bin/env bash
# Runs open models for Urology GPT on a shared Linux server. Needs no root.
#   bash uro.sh setup    install a private copy of Ollama and download the two models
#   bash uro.sh start    start it on a free graphics card
#   bash uro.sh status   show whether it is running, and card use
#   bash uro.sh stop     stop it and free the card
# It never touches Ollama or anything else that other people are running.
set -euo pipefail
umask 077   # files are readable only by you

GPU="${GPU:-0}"
PORT="${PORT:-11500}"
BASE="${URO_BASE:-/scratch/$USER/urogpt}"
MODELS=("qwen3.8:27b-q4_K_M" "gemma4:26b-a4b-it-qat")
VERSION="v0.40.26"
SHA256="af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d"
URL="https://github.com/ollama/ollama/releases/download/$VERSION/ollama-linux-amd64.tar.zst"

BIN="$BASE/ollama/bin/ollama"
PIDFILE="$BASE/server.pid"
LOG="$BASE/server.log"
export OLLAMA_HOST="127.0.0.1:$PORT"   # not reachable from the network
say() { echo "[uro] $*"; }
die() { echo "[uro] STOPPED: $*" >&2; exit 1; }

running() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid; pid="$(cat "$PIDFILE")"
  # The pid may have been reused, so make sure it is really our copy.
  [[ "$(readlink -f "/proc/$pid/exe" 2>/dev/null)" == "$(readlink -f "$BIN")" ]]
}

start() {
  [[ -x "$BIN" ]] || die "not installed yet. Run: bash uro.sh setup"
  if running; then say "already running on port $PORT"; return; fi
  if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then
    die "port $PORT is used by someone else. Try: PORT=11520 bash uro.sh start"
  fi
  local used uuid
  used="$(nvidia-smi -i "$GPU" --query-gpu=memory.used --format=csv,noheader,nounits)"
  (( used < 1000 )) || die "graphics card $GPU has ${used} MiB in use by someone. Wait until it is free."
  uuid="$(nvidia-smi -i "$GPU" --query-gpu=uuid --format=csv,noheader)"
  mkdir -p "$BASE/kv"
  # KV_CACHE_*: Ollama may keep recent prompts on disk, so hold them in our private folder.
  CUDA_VISIBLE_DEVICES="$uuid" OLLAMA_MODELS="$BASE/models" OLLAMA_CONTEXT_LENGTH=16384 \
    OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=30m OLLAMA_NO_CLOUD=1 \
    OLLAMA_KV_CACHE_DIR="$BASE/kv" OLLAMA_KV_CACHE_DISK_SIZE=2GiB OLLAMA_KV_CACHE_DISK_TTL=1h \
    nohup "$BIN" serve >"$LOG" 2>&1 </dev/null &
  echo $! >"$PIDFILE"
  for _ in $(seq 30); do
    if curl -fsS "http://$OLLAMA_HOST/v1/models" >/dev/null 2>&1; then
      running || die "something else answered on port $PORT. See $LOG"
      say "running on card $GPU, port $PORT"; return
    fi
    sleep 1
  done
  die "it did not start. Last lines of $LOG: $(tail -n 5 "$LOG")"
}

stop() {
  if running; then kill "$(cat "$PIDFILE")"; say "stopped"; else say "not running"; fi
  rm -f "$PIDFILE"
}

setup() {
  local tool parent free
  for tool in curl tar zstd sha256sum nvidia-smi; do
    command -v "$tool" >/dev/null || die "'$tool' is missing. Ask the administrator to install it."
  done
  parent="$(dirname "$BASE")"
  mkdir -p "$BASE" 2>/dev/null || die "cannot create $BASE. Ask where you may store 45 GB, then run: URO_BASE=/that/folder bash uro.sh setup"
  chmod 700 "$BASE"
  free="$(df -Pk "$BASE" | awk 'NR==2 {print int($4/1048576)}')"
  (( free > 60 )) || die "only ${free} GB free in $parent; this needs about 45 GB"
  if [[ ! -x "$BIN" ]]; then
    say "downloading Ollama $VERSION (1.8 GB)"
    curl -fL --progress-bar -o "$BASE/ollama.tar.zst" "$URL"
    echo "$SHA256  $BASE/ollama.tar.zst" | sha256sum -c --quiet || die "the download is damaged. Run setup again."
    mkdir -p "$BASE/ollama"
    tar --zstd -xf "$BASE/ollama.tar.zst" -C "$BASE/ollama"
    rm "$BASE/ollama.tar.zst"
  fi
  start
  for m in "${MODELS[@]}"; do say "downloading $m"; "$BIN" pull "$m"; done
  for m in "${MODELS[@]}"; do
    say "testing $m"
    curl -fsS --max-time 300 "http://$OLLAMA_HOST/v1/chat/completions" -H 'Content-Type: application/json' \
      -d "{\"model\":\"$m\",\"reasoning_effort\":\"none\",\"max_tokens\":50,\"messages\":[{\"role\":\"user\",\"content\":\"Reply with the single word: ready\"}]}" \
      || die "$m did not answer. See $LOG"
    echo
    "$BIN" ps
  done
  say "DONE. Both models work. Leave it running and open the tunnel from your computer."
}

case "${1:-}" in
  setup|start|stop) "$1" ;;
  status) if running; then say "running on port $PORT"; else say "not running"; fi; nvidia-smi ;;
  *) echo "Usage: bash uro.sh setup|start|status|stop"; exit 1 ;;
esac
