#!/bin/sh
#
# The Certification Authority (in the container):
#   sh ca.sh init          creates the CA, once (root key and certificate, TLS identity of the CA service)
#   sh ca.sh new-process   creates a new process instance id and writes it in src/.env as PROCESS_INSTANCE_ID
#   sh ca.sh serve         signs the certificate requests; keeps running (Ctrl+C to stop it)

cd "$(dirname "$0")"

case "$1" in
    init|new-process|serve) ;;
    *)
        echo "Usage: sh ca.sh init | new-process | serve"
        exit 1
        ;;
esac

if python3 ../src/certification_authority/ca.py "$1"; then
    echo "✅ ca.sh $1 done"
else
    echo "❌ ca.sh $1 failed"
    exit 1
fi
