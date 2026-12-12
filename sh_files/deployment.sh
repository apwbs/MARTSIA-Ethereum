#!/bin/sh
#
# Compiles and deploys the MARTSIA contract on Ganache, and writes its address in src/.env (in the container):
#   sh deployment.sh

set -e
cd "$(dirname "$0")/../blockchain"

ENV_FILE="../src/.env"
log=$(mktemp)
status_file=$(mktemp)
trap 'rm -f "$log" "$status_file"' EXIT

# Migrate contracts: the output is shown and kept, and Truffle's own exit code is checked
{ if truffle migrate --network development; then echo 0 > "$status_file"; else echo 1 > "$status_file"; fi; } 2>&1 | tee "$log"
if [ "$(cat "$status_file")" != "0" ]; then
    echo "❌ Deployment failed: Truffle stopped with an error"
    exit 1
fi

# The contract address must be in Truffle's output
contract_address=$(grep "> contract address:" "$log" | tail -n 1 | awk '{print $NF}')
if ! echo "$contract_address" | grep -qE '^0x[0-9a-fA-F]{40}$'; then
    echo "❌ Deployment failed: no contract address in Truffle's output"
    exit 1
fi

# Write it in the .env file, replacing the old one
if grep -q '^CONTRACT_ADDRESS_MARTSIA=' "$ENV_FILE"; then
    sed -i 's/^CONTRACT_ADDRESS_MARTSIA=.*$/CONTRACT_ADDRESS_MARTSIA="'"$contract_address"'"/' "$ENV_FILE"
else
    echo "CONTRACT_ADDRESS_MARTSIA=\"$contract_address\"" >> "$ENV_FILE"
fi
if ! grep -q "^CONTRACT_ADDRESS_MARTSIA=\"$contract_address\"$" "$ENV_FILE"; then
    echo "❌ The contract address could not be written in $ENV_FILE"
    exit 1
fi

echo "✅ Contract deployed at $contract_address"
