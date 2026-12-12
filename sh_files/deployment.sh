#!/bin/sh
#
# Compiles MARTSIA's contract and deploys it, then writes its address in the settings file (in the container):
#   sh deployment.sh
#
# The network is NETWORK in the settings (src/.env, or the file in MARTSIA_ENV): ganache by default,
# or sepolia, amoy, arbitrum_sepolia. Truffle only compiles; the deployment is done in Python (utils/deploy.py),
# with the same code as every other transaction, so its cost is recorded too.

cd "$(dirname "$0")/../blockchain"

if ! truffle compile; then
    echo "❌ Deployment failed: the contract does not compile"
    exit 1
fi

cd ../sh_files
if python3 ../src/utils/deploy.py; then
    echo "✅ Deployment done"
else
    echo "❌ Deployment failed"
    exit 1
fi
