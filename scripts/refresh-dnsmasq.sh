#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIGURE_SCRIPT="${SCRIPT_DIR}/configure-dnsmasq.sh"

LISTEN_IP="10.0.0.1"
NXDOMAIN=0
NO_START=0
TARGET_IP=""

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS] [TARGET_IP]

Reset Homebrew dnsmasq to a clean state, invoke configure-dnsmasq.sh (expected
in the same directory), flush macOS DNS cache, and start dnsmasq in the foreground.

Options:
  --listen <ip>       Loopback/listen IP for dnsmasq (default: 10.0.0.1)
  --nxdomain          Pass --nxdomain to configure-dnsmasq.sh
  --no-start          Configure and flush DNS without starting dnsmasq
  -h, --help          Show this help message

Arguments:
  TARGET_IP           Optional target IP for pod.bpe.ott.alticeusa.net
                      (auto-detects bridge100 IP, falling back to 192.168.234.1)

Examples:
  $(basename "$0")
  $(basename "$0") 192.168.234.1
  $(basename "$0") --nxdomain
  $(basename "$0") --listen 10.0.0.1 192.168.234.1
  $(basename "$0") --no-start
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --listen)
            if [[ $# -lt 2 ]]; then
                echo "Error: --listen requires an IP address." >&2
                exit 1
            fi
            LISTEN_IP="$2"
            shift 2
            ;;
        --nxdomain)
            NXDOMAIN=1
            shift
            ;;
        --no-start)
            NO_START=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        -*)
            echo "Error: Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
        *)
            if [[ -n "$TARGET_IP" ]]; then
                echo "Error: Unexpected extra argument: $1" >&2
                usage >&2
                exit 1
            fi
            TARGET_IP="$1"
            shift
            ;;
    esac
done

if [[ ! -x "$CONFIGURE_SCRIPT" ]]; then
    if [[ -f "$CONFIGURE_SCRIPT" ]]; then
        chmod +x "$CONFIGURE_SCRIPT"
    else
        echo "Error: Expected configure-dnsmasq.sh next to this script at: ${CONFIGURE_SCRIPT}" >&2
        exit 1
    fi
fi

# Detect Homebrew prefix (prefers /usr/local/opt/dnsmasq on Intel Mac Pro)
if [[ -d /usr/local/opt/dnsmasq ]]; then
    PREFIX="/usr/local"
elif [[ -d /opt/homebrew/opt/dnsmasq ]]; then
    PREFIX="/opt/homebrew"
elif command -v brew >/dev/null 2>&1; then
    PREFIX="$(brew --prefix)"
else
    PREFIX="/usr/local"
fi

DNSMASQ_CONF="${PREFIX}/etc/dnsmasq.conf"
DNSMASQ_DIR="${PREFIX}/etc/dnsmasq.d"
DNSMASQ_BIN="${PREFIX}/opt/dnsmasq/sbin/dnsmasq"
if [[ ! -x "$DNSMASQ_BIN" && -x "${PREFIX}/sbin/dnsmasq" ]]; then
    DNSMASQ_BIN="${PREFIX}/sbin/dnsmasq"
fi

echo "1. Stopping any running dnsmasq instance..."
if command -v brew >/dev/null 2>&1; then
    sudo brew services stop dnsmasq >/dev/null 2>&1 || true
fi
sudo killall dnsmasq >/dev/null 2>&1 || true

echo "2. Resetting ${DNSMASQ_CONF} to include ${DNSMASQ_DIR}/*.conf only..."
mkdir -p "$DNSMASQ_DIR"
if [[ -f "$DNSMASQ_CONF" && ! -f "${DNSMASQ_CONF}.bak" ]]; then
    cp "$DNSMASQ_CONF" "${DNSMASQ_CONF}.bak"
fi
cat <<EOF > "$DNSMASQ_CONF"
# Managed by refresh-dnsmasq.sh
conf-dir=${DNSMASQ_DIR}/,*.conf
EOF

if [[ "$LISTEN_IP" != "127.0.0.1" ]]; then
    echo "3. Ensuring loopback alias ${LISTEN_IP} exists on lo0..."
    sudo ifconfig lo0 alias "$LISTEN_IP"
else
    echo "3. Using 127.0.0.1 (no loopback alias needed)."
fi

echo "4. Running $(basename "$CONFIGURE_SCRIPT")..."
CFG_ARGS=(--listen "$LISTEN_IP")
if [[ "$NXDOMAIN" -eq 1 ]]; then
    CFG_ARGS+=(--nxdomain)
fi
if [[ -n "$TARGET_IP" ]]; then
    CFG_ARGS+=("$TARGET_IP")
fi
"$CONFIGURE_SCRIPT" "${CFG_ARGS[@]}"

echo "5. Flushing macOS DNS cache..."
sudo dscacheutil -flushcache
sudo killall -HUP mDNSResponder

if [[ "$NO_START" -eq 1 ]]; then
    echo "Done (--no-start). Start manually with:"
    echo "  sudo ${DNSMASQ_BIN} --keep-in-foreground -C ${DNSMASQ_CONF}"
    exit 0
fi

if [[ ! -x "$DNSMASQ_BIN" ]]; then
    echo "Error: dnsmasq binary not found at ${DNSMASQ_BIN}" >&2
    exit 1
fi

echo ""
echo "Remember: set your Mac Pro's main network DNS to ${LISTEN_IP} in System Settings -> Network,"
echo "and toggle Internet Sharing off/on if bridge100 still caches the old upstream DNS."
echo ""
echo "6. Starting dnsmasq in the foreground (Ctrl+C to stop)..."
exec sudo "$DNSMASQ_BIN" --keep-in-foreground -C "$DNSMASQ_CONF"
