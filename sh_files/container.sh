#!/bin/sh
#
# Opens a shell in the MARTSIA container, in sh_files/. Run it on the Mac (not in the container):
#   sh container.sh
#
# The first time it creates the container from the image on Docker Hub, with this repository mounted
# at /MARTSIA-Ethereum; if the container exists but is stopped, it starts it.
# Run it again to open more shells in the same container.

set -e
cd "$(dirname "$0")"

IMAGE="apwbs/martsia:martsia_ethereum_py310"
CONTAINER="martsia_ethereum_article_container"
REPO=$(cd .. && pwd)

if ! docker info >/dev/null 2>&1; then
    echo "❌ Docker is not running: open Docker Desktop"
    exit 1
fi

if ! docker inspect "$CONTAINER" >/dev/null 2>&1; then
    echo "Creating $CONTAINER from $IMAGE (repository: $REPO)"
    docker run -dit --name "$CONTAINER" --network host -v "$REPO/:/MARTSIA-Ethereum" "$IMAGE" >/dev/null
elif [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER")" != "true" ]; then
    echo "Starting $CONTAINER"
    docker start "$CONTAINER" >/dev/null
fi

exec docker exec -it -w /MARTSIA-Ethereum/sh_files "$CONTAINER" bash
