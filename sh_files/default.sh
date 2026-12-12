#!/bin/sh
#
# Points Truffle and the Python code to the Ganache to use (in the container):
#   sh default.sh [ip] [port] [network_id]
#
# Defaults: 192.168.65.254 (the Mac as seen from a Docker Desktop container; Truffle cannot use the
# IPv6 address of host.docker.internal), port 7545 and network id 5777 (Ganache's defaults).
# Changes the active (not commented) lines of blockchain/truffle-config.js and src/utils/block_int.py.

set -e
cd "$(dirname "$0")"

IP=${1:-192.168.65.254}
PORT=${2:-7545}
NETWORK_ID=${3:-5777}
NEW_URL="http://$IP:$PORT"

BLOCK_INT="../src/utils/block_int.py"
TRUFFLE_CONFIG="../blockchain/truffle-config.js"

# block_int.py: the line ganache_url = "..." (not the commented ones)
sed -i "s#^ganache_url = \".*\"#ganache_url = \"$NEW_URL\"#" "$BLOCK_INT"
if ! grep -q "^ganache_url = \"$NEW_URL\"$" "$BLOCK_INT"; then
    echo "❌ ganache_url not updated in $BLOCK_INT"
    exit 1
fi
echo "Updated ganache_url in $BLOCK_INT"

# truffle-config.js: the active host, port and network_id lines (lines starting with // are left alone)
sed -i -E "s#^([[:space:]]*)host: \"[^\"]*\"#\1host: \"$IP\"#" "$TRUFFLE_CONFIG"
sed -i -E "s#^([[:space:]]*)port: [0-9]+#\1port: $PORT#" "$TRUFFLE_CONFIG"
sed -i -E "s#^([[:space:]]*)network_id: [0-9\"*]+#\1network_id: $NETWORK_ID#" "$TRUFFLE_CONFIG"
for expected in "host: \"$IP\"" "port: $PORT" "network_id: $NETWORK_ID"; do
    if ! grep -E "^[[:space:]]*$expected" "$TRUFFLE_CONFIG" >/dev/null; then
        echo "❌ $expected not set in $TRUFFLE_CONFIG"
        exit 1
    fi
done
echo "Updated host, port and network_id in $TRUFFLE_CONFIG"

echo "✅ Ganache: $NEW_URL, network id $NETWORK_ID"
