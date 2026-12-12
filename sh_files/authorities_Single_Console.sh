#!/bin/sh
#
# Starts every Authority in this console (in the container): first all the setups, then all the key servers.
#   sh authorities_Single_Console.sh
#
# If a setup fails, no server starts; if a server stops, the others are stopped too.

set -e
cd "$(dirname "$0")"

# The readers reach the Authorities at SERVER_ADDRESS: this container's address
IP_ADDRESS=$(python3 -c "import socket; print(socket.gethostbyname(socket.gethostname()))")
ENV_FILE="${MARTSIA_ENV:-../src/.env}"   # the settings file
sed -i '/^SERVER_ADDRESS=/d' "$ENV_FILE"
echo "SERVER_ADDRESS=$IP_ADDRESS" >> "$ENV_FILE"

if python3 ../src/authorities/authorities_single_console.py; then
    echo "✅ Authorities stopped"
else
    echo "❌ Authorities failed"
    exit 1
fi
