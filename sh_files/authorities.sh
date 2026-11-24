#!/bin/bash

# Function to open a terminal and run commands for each Authority
# (macOS: Terminal.app via osascript instead of gnome-terminal)
run_commands() {
    local authority=$1
    local cmd="docker exec -it martsia_ethereum_container bash -c 'sleep 0.3 && cd MARTSIA-Demo/sh_files && sleep 0.3 && sh old/authority.sh --authority $authority; sleep 10 && sh old/server_authority.sh --authority $authority; bash'"
    osascript -e "tell application \"Terminal\" to do script \"$cmd\"" >/dev/null
}

filename="../src/.env"
# Count Authorities based on NAME="AUTH lines in the file
count=$(grep -c '^[^#]*''NAME="AUTH' "$filename")
# Run commands for each Authority found
for ((i=1; i<=$count; i++)); do
    run_commands $i
done

# Set SERVER_ADDRESS in the .env file
# (macOS: the authority servers run inside the container, so the Mac's IP would be wrong; use localhost)
IP_ADDRESS="127.0.0.1"
ENV_FILE="../src/.env"
sed -i '' '/^SERVER_ADDRESS=/d' "$ENV_FILE"
echo "SERVER_ADDRESS=$IP_ADDRESS" >> "$ENV_FILE"