#!/bin/sh
#
# Deletes EVERY certificate and key of the MARTSIA PKI and recreates the databases:
#   - the CA:          src/certification_authority/init/, tls/ and issued/  (root key, root certificate,
#                      the CA service's TLS key and certificate, copies of the issued certificates)
#   - the authorities: src/authorities/<name>/  (privKey/, pubKey/, cert/)
#   - the users:       src/users/<name>/        (privKey/, pubKey/, cert/)
#   - the databases:   through reset_db.sh
#
# Afterwards everything has to be created again: ca.py init, ca.py serve, request_certificate.py for everyone.
#
# Usage (from sh_files/, like the other scripts):
#   sh reset_pki.sh          asks for confirmation
#   sh reset_pki.sh --yes    no question (for automated runs)

set -e
cd "$(dirname "$0")"          # sh_files/, whatever folder it is launched from

SRC=../src
CA_DIR=$SRC/certification_authority

# The folders to delete, one per line
list_targets() {
    for d in "$CA_DIR/init" "$CA_DIR/tls" "$CA_DIR/issued"; do
        if [ -e "$d" ]; then echo "$d"; fi
    done
    # An identity folder is <name>/ containing privKey/ or cert/: the scripts and other files are never touched
    for base in "$SRC/authorities" "$SRC/users"; do
        for d in "$base"/*/; do
            d=${d%/}
            if [ -d "$d/privKey" ] || [ -d "$d/cert" ]; then echo "$d"; fi
        done
    done
}

# 1. What will be deleted
targets=$(list_targets)
if [ -z "$targets" ]; then
    echo "No certificates or keys found."
else
    echo "These folders will be deleted, with every key and certificate inside:"
    echo "$targets" | sed 's/^/  /'
fi
echo "The databases will be recreated empty (reset_db.sh)."

# 2. Confirmation: the private keys cannot be recovered
if [ "$1" != "--yes" ]; then
    printf "Type yes to continue: "
    read -r answer
    if [ "$answer" != "yes" ]; then
        echo "Nothing deleted."
        exit 1
    fi
fi

# 3. Delete keys and certificates (the names contain no spaces: request_certificate.py allows only letters, digits, _ and -)
for t in $targets; do
    rm -rf -- "$t"
done
echo "✅ Certificates and keys deleted"

# 4. Databases
sh reset_db.sh
