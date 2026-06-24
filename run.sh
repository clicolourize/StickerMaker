#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$APP_DIR/.venv"
REQS="$APP_DIR/requirements.txt"
PYTHON="${PYTHON:-python3}"
SERVER_PORT="${PORT:-5000}"
SERVER_PID=""
SERVER_LOG="/tmp/sticker-maker-server.log"
PIDFILE="/tmp/sticker-maker.pid"

# ── Colours ──
BOLD='\033[1m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
PURPLE='\033[0;35m'
DIM='\033[2m'
NC='\033[0m'

# ── Help (non-interactive) ──
show_help() {
  echo
  echo -e "  ${BOLD}Sticker Maker${NC} — Convert any image to a WhatsApp sticker (512×512 WebP)"
  echo
  echo -e "  ${BOLD}Usage:${NC}"
  echo -e "    ./run.sh                    ${DIM}Interactive menu${NC}"
  echo -e "    ./run.sh web                ${DIM}Start web UI (foreground)${NC}"
  echo -e "    ./run.sh cli <image> [...]  ${DIM}Convert a single image${NC}"
  echo -e "    ./run.sh list-fonts         ${DIM}List available fonts${NC}"
  echo -e "    ./run.sh help               ${DIM}This message${NC}"
  echo
  echo -e "  ${BOLD}CLI options:${NC}"
  echo -e "    --text \"Hello\"    --font \"Arial\"  --color \"#FFD700\""
  echo -e "    --size 52          --position top"
  echo -e "    --format webp      --signal-mode   --emoji 😀"
  echo -e "    --output out.webp"
  echo
  exit 0
}

# ── Virtual environment ──
setup_venv() {
  if [ ! -d "$VENV_DIR" ]; then
    echo -e "  ${DIM}Setting up virtual environment...${NC}"
    "$PYTHON" -m venv "$VENV_DIR"
  fi

  source "$VENV_DIR/bin/activate"

  if [ -f "$REQS" ]; then
    "$VENV_DIR/bin/pip" install --quiet --upgrade pip 2>/dev/null || true
    if ! "$VENV_DIR/bin/pip" install --quiet -r "$REQS" 2>/dev/null; then
      echo -e "  ${DIM}Installing dependencies...${NC}"
      "$VENV_DIR/bin/pip" install -r "$REQS"
    fi
  fi
}

# ── Helper: find PID listening on a port ──
find_pid_on_port() {
  local port="${1:-$SERVER_PORT}"
  ss -tlnp "sport = :$port" 2>/dev/null | sed -n 's/.*pid=\([0-9]\+\).*/\1/p' | head -1
}

# ── Start server in background ──
start_server() {
  setup_venv

  # Kill any existing process on our port
  fuser -k "$SERVER_PORT/tcp" 2>/dev/null || true
  sleep 1

  # Start server in background
  > "$SERVER_LOG"
  python "$APP_DIR/sticker_maker.py" --port "$SERVER_PORT" > "$SERVER_LOG" 2>&1 &
  local bg_pid=$!

  # Wait for it to start listening (up to 20 seconds)
  for i in $(seq 1 20); do
    sleep 1
    SERVER_PID=$(find_pid_on_port "$SERVER_PORT")
    if [ -n "$SERVER_PID" ]; then
      echo -e "  ${GREEN}Server started on http://127.0.0.1:$SERVER_PORT${NC}"
      return
    fi
  done

  echo -e "  ${BOLD}Failed to start server. Log:${NC}"
  cat "$SERVER_LOG"
  SERVER_PID=""
}

# ── Stop server ──
stop_server() {
  if [ -z "$SERVER_PID" ]; then
    SERVER_PID=$(find_pid_on_port "$SERVER_PORT")
  fi
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  SERVER_PID=""
  echo -e "  ${DIM}Server stopped${NC}"
}

# ── Get local network URL ──
get_network_url() {
  local ip
  ip=$(python3 -c "
import socket
try:
  s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
  s.connect(('10.255.255.255', 1))
  print(s.getsockname()[0])
except:
  print('127.0.0.1')
finally:
  s.close()
" 2>/dev/null || echo "127.0.0.1")
  echo "http://$ip:$SERVER_PORT"
}

# ── Open browser ──
open_browser() {
  local url="$1"
  case "$(uname -s)" in
    Linux)   xdg-open "$url" 2>/dev/null || sensible-browser "$url" 2>/dev/null || echo -e "  ${DIM}Open manually: $url${NC}" ;;
    Darwin)  open "$url" ;;
    CYGWIN*|MINGW*|MSYS*) start "$url" ;;
    *)       echo -e "  ${DIM}Open manually: $url${NC}" ;;
  esac
}

# ── Menu ──
menu() {
  setup_venv

  local local_url="http://127.0.0.1:$SERVER_PORT"
  local network_url

  while true; do
    echo
    echo -e "  ${BOLD}╭──────────────────────────────╮${NC}"
    echo -e "  ${BOLD}│      ${PURPLE}Sticker Maker${NC}${BOLD}           │${NC}"
    echo -e "  ${BOLD}╰──────────────────────────────╯${NC}"
    echo

    # Refresh PID from port detection
    if [ -z "$SERVER_PID" ] || ! kill -0 "$SERVER_PID" 2>/dev/null; then
      SERVER_PID=$(find_pid_on_port "$SERVER_PORT")
    fi
    if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
      network_url=$(get_network_url)
      echo -e "  ${GREEN}●${NC} Server running on ${CYAN}$local_url${NC}"
      echo -e "  ${DIM}  Phone: $network_url${NC}"
    else
      echo -e "  ${DIM}○ Server not running${NC}"
    fi
    echo
    echo -e "  ${BOLD}1${NC}  Start Web UI"
    echo -e "  ${BOLD}2${NC}  Process Image (CLI)"
    echo -e "  ${BOLD}3${NC}  Open Web UI in Browser"
    echo -e "  ${BOLD}4${NC}  List Available Fonts"
    echo -e "  ${BOLD}5${NC}  Exit"
    echo
    read -r -p "  Choice [1-5]: " choice

    case "$choice" in
      1)
        start_server
        ;;
      2)
        cli_prompt
        ;;
       3)
         if [ -z "$SERVER_PID" ] || ! kill -0 "$SERVER_PID" 2>/dev/null; then
           SERVER_PID=$(find_pid_on_port "$SERVER_PORT")
         fi
         if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
           network_url=$(get_network_url)
           echo -e "  Opening ${CYAN}$local_url${NC}..."
           open_browser "$local_url"
           echo -e "  ${DIM}On your phone, open: $network_url${NC}"
         else
           echo -e "  ${BOLD}Server is not running. Start it first (option 1).${NC}"
         fi
        ;;
      4)
        list_fonts_menu
        ;;
      5)
        stop_server
        echo -e "  ${GREEN}Bye!${NC}"
        exit 0
        ;;
      *)
        echo -e "  ${BOLD}Invalid choice${NC}"
        ;;
    esac
  done
}

# ── CLI prompt within menu ──
cli_prompt() {
  echo
  echo -e "  ${BOLD}Process Image${NC}"
  echo -e "  ${DIM}────────────${NC}"
  read -r -p "  Image path: " img_path

  if [ ! -f "$img_path" ]; then
    echo -e "  ${BOLD}File not found:${NC} $img_path"
    read -r -p "  Press Enter to continue..."
    return
  fi

  read -r -p "  Top caption (optional): " text_top
  read -r -p "  Center caption (optional): " text_middle
  read -r -p "  Bottom caption (optional): " text_bottom
  read -r -p "  Font name (optional): " font_name
  read -r -p "  Text colour [default #ffffff]: " color
  color="${color:-#ffffff}"
  read -r -p "  Font size [default 48]: " size
  size="${size:-48}"
  echo -e "  Position: ${DIM}1) top  2) middle  3) bottom${NC}"
  read -r -p "  [default bottom]: " pos_choice
  case "$pos_choice" in
    1) pos="top" ;;
    2) pos="middle" ;;
    *) pos="bottom" ;;
  esac
  echo -e "  Format: ${DIM}1) WebP (WhatsApp)  2) PNG (Telegram/Signal)${NC}"
  read -r -p "  [default webp]: " fmt_choice
  case "$fmt_choice" in
    2) fmt="png" ;;
    *) fmt="webp" ;;
  esac
  echo -e "  Signal mode: ${DIM}y) Yes (16px margin, forced outline, PNG)  n) No${NC}"
  read -r -p "  [default n]: " sig_choice
  sig_flag=""
  emoji=""
  if [[ "$sig_choice" == "y" || "$sig_choice" == "Y" ]]; then
    sig_flag="--signal-mode"
    read -r -p "  Emoji for Signal sticker: " emoji
  fi

  local outfile="sticker_$(basename "${img_path%.*}").$fmt"

  echo
  echo -e "  ${DIM}Creating sticker...${NC}"

  local extra=()
  if [ -n "$text_top" ]; then extra+=(--text-top "$text_top"); fi
  if [ -n "$text_middle" ]; then extra+=(--text-middle "$text_middle"); fi
  if [ -n "$text_bottom" ]; then extra+=(--text-bottom "$text_bottom"); fi
  if [ -n "$font_name" ]; then extra+=(--font "$font_name"); fi
  extra+=(--color "$color" --size "$size" --position "$pos" --format "$fmt" "$sig_flag")
  if [ -n "$emoji" ]; then extra+=(--emoji "$emoji"); fi
  extra+=(--output "$outfile")

  python "$APP_DIR/sticker_maker.py" --cli "$img_path" "${extra[@]}" 2>&1 || {
    echo -e "  ${BOLD}Failed to create sticker${NC}"
  }

  echo
  read -r -p "  Press Enter to continue..."
}

# ── List fonts within menu ──
list_fonts_menu() {
  echo
  echo -e "  ${BOLD}Available Fonts${NC}"
  echo -e "  ${DIM}───────────────${NC}"
  python "$APP_DIR/sticker_maker.py" --list-fonts 2>&1 || true
  echo
  read -r -p "  Press Enter to continue..."
}

# ── Trap cleanup ──
cleanup() {
  stop_server
}
trap cleanup EXIT

# ── Route commands (non-interactive) ──
case "${1:-}" in
  help|--help|-h)  show_help ;;
  web)
    setup_venv
    exec python "$APP_DIR/sticker_maker.py" --port "$SERVER_PORT"
    ;;
  list-fonts|fonts)
    setup_venv
    python "$APP_DIR/sticker_maker.py" --list-fonts
    ;;
  cli)
    shift
    setup_venv
    exec python "$APP_DIR/sticker_maker.py" --cli "$@"
    ;;
  "")
    menu
    ;;
  *)
    echo -e "  ${BOLD}Unknown command:${NC} $1"
    show_help
    exit 1
    ;;
esac
