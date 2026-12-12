#!/bin/sh
#
# Deletes and recreates every database, empty (in the container):
#   data_owner, reader, and one per Authority (as many as AUTHORITYn_NAME in src/.env)
#   sh reset_db.sh
# The settings file is src/.env, or the one in MARTSIA_ENV (an absolute path).

set -e
cd "$(dirname "$0")/../databases"
ENV_FILE="${MARTSIA_ENV:-../src/.env}"

# Count the number of Authorities in the settings file
count=$(grep -c '^[^#]*NAME="AUTH' "$ENV_FILE" || true)
if [ "$count" -eq 0 ]; then
    echo "❌ No AUTHORITYn_NAME in $ENV_FILE"
    exit 1
fi

# Delete and recreate the data_owner and reader databases
for name in data_owner reader; do
    rm -f "$name/$name.db"
    (cd "$name" && sqlite3 -bail "$name.db" < ../commands.sql)
done

# Remove existing Authorities except for authority1, and authority1's database
find . -type d -name 'authority*' ! -name 'authority1' -exec rm -rf {} +
rm -f "authority1/authority1.db"

# Create copies of authority1 for additional Authorities
for i in $(seq 2 "$count"); do
    cp -r authority1 "authority$i"
done

# Initialize databases for each Authority
for i in $(seq 1 "$count"); do
    (cd "authority$i" && sqlite3 -bail "authority$i.db" < ../commands.sql)
done

echo "✅ Database done"
