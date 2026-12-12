#!/bin/sh
#
# Asks the CA for every certificate (in the container; the CA must be running: sh ca.sh serve):
#   sh certificates.sh                  the Authorities (from .env) and the readers (from roles.json)
#   sh certificates.sh --readers        only the readers, e.g. after sh ca.sh new-process
#   sh certificates.sh --authorities    only the Authorities
#
# Stops at the first certificate that is not issued.

cd "$(dirname "$0")"

if python3 ../src/users/request_all_certificates.py "$@"; then
    echo "✅ Certificates done"
else
    echo "❌ Certificates failed"
    exit 1
fi
