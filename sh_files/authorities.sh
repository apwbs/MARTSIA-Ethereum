#!/bin/sh
#
# Starts every Authority (as many as AUTHORITYn_NAME in src/.env), each in its own macOS Terminal window,
# where authority.sh runs its setup and then its key server inside the container.
#
# Run it on the Mac (not in the container):
#   sh authorities.sh
#
# Before: the container is running (sh container.sh), the CA has created the process instance
#         (sh ca.sh new-process) and every Authority has its certificate (sh certificates.sh).
# A failure in one Authority is shown in its own window.

set -e
cd "$(dirname "$0")"

CONTAINER="martsia_ethereum_article_container"
ENV_FILE="../src/.env"

if [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" != "true" ]; then
    echo "❌ The container $CONTAINER is not running: start it with sh container.sh"
    exit 1
fi

# Count Authorities based on NAME="AUTH lines in the file
count=$(grep -c '^[^#]*NAME="AUTH' "$ENV_FILE" || true)
if [ "$count" -eq 0 ]; then
    echo "❌ No AUTHORITYn_NAME in $ENV_FILE"
    exit 1
fi

# The readers reach the Authorities at SERVER_ADDRESS: the servers run in the container, with the host network
sed -i '' '/^SERVER_ADDRESS=/d' "$ENV_FILE"
echo "SERVER_ADDRESS=127.0.0.1" >> "$ENV_FILE"

# One Terminal window per Authority; the window stays open, also to show an error
i=1
while [ "$i" -le "$count" ]; do
    cmd="docker exec -it $CONTAINER sh -c 'cd /MARTSIA-Ethereum/sh_files && sh authority.sh $i; exec bash'"
    osascript -e "tell application \"Terminal\" to do script \"$cmd\"" >/dev/null
    i=$((i + 1))
done

echo "✅ Opened $count Terminal windows, one per Authority"
