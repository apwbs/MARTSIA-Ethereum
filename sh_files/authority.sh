#!/bin/sh
#
# One Authority (in the container):
#   sh authority.sh 1
#
#   1. its setup for the current process instance (authority.py; skipped if already done)
#   2. if the setup succeeded, its key server for the readers (authority_server.py), which keeps running
#
# authorities.sh, on the Mac, runs it for every Authority, each in its own Terminal window.

cd "$(dirname "$0")"

if [ -z "$1" ]; then
    echo "Usage: sh authority.sh <authority number>"
    exit 1
fi

if ! python3 ../src/authorities/authority.py -a "$1"; then
    echo "❌ Setup of authority $1 failed: its server does not start"
    exit 1
fi
echo "✅ Setup of authority $1 done"

python3 ../src/authorities/authority_server.py -a "$1"
echo "❌ The server of authority $1 stopped"
exit 1
