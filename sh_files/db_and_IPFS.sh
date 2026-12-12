#!/bin/sh
#
# Recreates every database, empty, and starts the IPFS daemon, which keeps running (in the container):
#   sh db_and_IPFS.sh

set -e
cd "$(dirname "$0")"

sh reset_db.sh

# Start IPFS daemon (it stops with an error if another daemon is already running)
exec ipfs daemon
