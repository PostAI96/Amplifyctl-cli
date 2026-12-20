#!/usr/bin/env bash
set -euo pipefail

AMPLIFY_DOMAIN="pod.bpe.ott.alticeusa.net"
DEFAULT_BRIDGE_IP="192.168.234.1"
LISTEN_IP="127.0.0.1"
NXDOMAIN=0
REMOVE=0
TARGET_IP=""

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS] [TARGET_IP]

Configure Homebrew dnsmasq on macOS to override ${AMPLIFY_DOMAIN}.

Options:
  --nxdomain          Return NXDOMAIN for ${AMPLIFY_DOMAIN} instead of an IP
  --listen <ip>       Address dnsmasq listens on (default: 127.0.0.1)
                      Tip: Per Homebrew macOS caveats, use a loopback alias
                      (e.g., 10.0.0.1) if using /etc/resolver/<domain>
  --remove            Remove the Amplify dnsmasq override file
  -h, --help          Show this help message

Arguments:
  TARGET_IP           IP to return for ${AMPLIFY_DOMAIN}. If omitted, tries
                      'ipconfig getifaddr bridge100' and falls back to ${DEFAULT_BRIDGE_IP}.

Examples:
  $(basename "$0")
  $(basename "$0") 192.168.234.1
  $(basename "$0") --nxdomain
  $(basename "$0") --listen 10.0.0.1 192.168.234.1
  $(basename "$0") --remove
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --nxdomain)
            NXDOMAIN=1
            shift
            ;;
        --listen)
            if [[ $# -lt 2 ]]; then
                echo "Error: --listen requires an IP address." >&2
                exit 1
            fi
            LISTEN_IP="$2"
            shift 2
            ;;
        --remove)
            REMOVE=1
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
AMPLIFY_CONF="${DNSMASQ_DIR}/amplify.conf"
DNSMASQ_BIN="${PREFIX}/opt/dnsmasq/sbin/dnsmasq"
if [[ ! -x "$DNSMASQ_BIN" && -x "${PREFIX}/sbin/dnsmasq" ]]; then
    DNSMASQ_BIN="${PREFIX}/sbin/dnsmasq"
fi

if [[ "$REMOVE" -eq 1 ]]; then
    if [[ -f "$AMPLIFY_CONF" ]]; then
        rm -f "$AMPLIFY_CONF"
        echo "Removed ${AMPLIFY_CONF}"
    else
        echo "Nothing to remove (${AMPLIFY_CONF} not found)."
    fi
    exit 0
fi

if [[ "$NXDOMAIN" -eq 0 && -z "$TARGET_IP" ]]; then
    if command -v ipconfig >/dev/null 2>&1; then
        TARGET_IP="$(ipconfig getifaddr bridge100 2>/dev/null || true)"
    fi
    if [[ -z "$TARGET_IP" ]]; then
        TARGET_IP="$DEFAULT_BRIDGE_IP"
    fi
fi

mkdir -p "$DNSMASQ_DIR"

if [[ "$NXDOMAIN" -eq 1 ]]; then
    ADDRESS_LINE="address=/${AMPLIFY_DOMAIN}/"
    DESC="NXDOMAIN"
else
    ADDRESS_LINE="address=/${AMPLIFY_DOMAIN}/${TARGET_IP}"
    DESC="${TARGET_IP}"
fi

cat <<EOF > "$AMPLIFY_CONF"
# Managed by configure-dnsmasq.sh for Altice Amplify testing
# Override ${AMPLIFY_DOMAIN} -> ${DESC}
listen-address=${LISTEN_IP}
bind-interfaces

# Avoid forwarding loop when macOS DNS is pointed at ${LISTEN_IP}
no-resolv
server=1.1.1.1
server=8.8.8.8

${ADDRESS_LINE}
log-queries
EOF

echo "Wrote ${AMPLIFY_CONF} (${AMPLIFY_DOMAIN} -> ${DESC}, listen=${LISTEN_IP})"

CONF_DIR_LINE="conf-dir=${DNSMASQ_DIR}/,*.conf"
if [[ -f "$DNSMASQ_CONF" ]]; then
    if ! grep -Fqx "$CONF_DIR_LINE" "$DNSMASQ_CONF" && ! grep -Eq "^[[:space:]]*conf-dir=${DNSMASQ_DIR}/?" "$DNSMASQ_CONF"; then
        if [[ ! -f "${DNSMASQ_CONF}.bak" ]]; then
            cp "$DNSMASQ_CONF" "${DNSMASQ_CONF}.bak"
            echo "Backed up ${DNSMASQ_CONF} -> ${DNSMASQ_CONF}.bak"
        fi
        printf "\n# Load per-service configs from dnsmasq.d\n%s\n" "$CONF_DIR_LINE" >> "$DNSMASQ_CONF"
        echo "Added conf-dir directive to ${DNSMASQ_CONF}"
    fi
else
    cat <<EOF > "$DNSMASQ_CONF"
# Main Homebrew dnsmasq configuration
${CONF_DIR_LINE}
EOF
    echo "Created ${DNSMASQ_CONF}"
fi

if [[ -x "$DNSMASQ_BIN" ]]; then
    echo "Testing dnsmasq configuration..."
    "$DNSMASQ_BIN" --test -C "$DNSMASQ_CONF"
else
    echo "Note: dnsmasq binary not found at ${DNSMASQ_BIN}; skipping syntax test."
fi

cat <<EOF

Next steps:
  1. Start dnsmasq in the foreground (from Homebrew caveats):
     sudo ${DNSMASQ_BIN} --keep-in-foreground -C ${DNSMASQ_CONF} -7 ${DNSMASQ_DIR},\\*.conf

  2. Point your Mac Pro's main network interface DNS to ${LISTEN_IP}
     in System Settings -> Network -> Details -> DNS, then flush cache:
     sudo dscacheutil -flushcache && sudo killall -HUP mDNSResponder

  3. Verify resolution (and toggle Internet Sharing off/on if cached):
     dig @${LISTEN_IP} ${AMPLIFY_DOMAIN} +short
EOF
if [[ "$NXDOMAIN" -eq 0 ]]; then
    cat <<EOF
     dig @${TARGET_IP} ${AMPLIFY_DOMAIN} +short
EOF
fi
cat <<EOF

To remove the override later:
  $(basename "$0") --remove
EOF
