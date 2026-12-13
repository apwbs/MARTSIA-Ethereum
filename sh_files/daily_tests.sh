#!/bin/sh
#
# The whole MARTSIA flow on the public testnets, unattended, with the cost of every transaction (in the container,
# or on GitHub Actions: .github/workflows/daily-tests.yml runs it every day):
#
#   sh daily_tests.sh                          sepolia, arbitrum_sepolia and base_sepolia
#   sh daily_tests.sh hoodi                    other networks: hoodi, amoy (one or more)
#
# Settings: src/.env.tests (or the file in MARTSIA_ENV, as an absolute path).
# For every network: reset, funds check, deployment, CA, certificates, Authorities (setup and servers), then
# 4 messages from 4 senders; after each one, a reader who may decrypt it (must give the original file) and a reader
# who may not (must be refused):
#   1 INTERNATIONAL_SUPPLIER  the 4 slices, json_files/policies.json     MANUFACTURER: slice 1 yes, slice 2 no
#   2 MANUFACTURER            slice 2, json_files/tests/manufacturer.json           INTERNATIONAL_CARRIER yes, MANUFACTURER no
#   3 INTERNATIONAL_CUSTOMS   slice 3, json_files/tests/international_customs.json  INTERNATIONAL_SUPPLIER yes, NATIONAL_CUSTOMS no
#   4 INTERNATIONAL_CARRIER   slice 4, json_files/tests/international_carrier.json  NATIONAL_CUSTOMS yes, INTERNATIONAL_CUSTOMS no
#
# Results in test_results/<date and time>/:
#   costs.csv           one line per transaction (network, operation, sender, gas, gas price, cost)
#   transactions.jsonl  the signed transactions
#   mainnet_costs.csv   what each transaction would have cost on the mainnet at the same moment (if the
#                       mainnet RPC URLs are in the settings: ETHEREUM_MAINNET_RPC_URL, ...)
#   summary.md          pass/fail of every network, the costs per operation, and on the mainnets
#   <network>.log the full output of each network
# Exit code 0 only if every network passed.
#
# It stops the CA and the Authorities it starts: do not run it while you are using them in the same container.

cd "$(dirname "$0")"

NETWORKS=${*:-"sepolia arbitrum_sepolia base_sepolia"}
export MARTSIA_ENV="${MARTSIA_ENV:-$(cd ../src && pwd)/.env.tests}"
if [ ! -f "$MARTSIA_ENV" ]; then
    echo "❌ Missing the settings file $MARTSIA_ENV (see src/.env.tests)"
    exit 1
fi

RESULTS="$(cd .. && pwd)/test_results/$(date -u +%Y-%m-%dT%H-%M-%SZ)"
mkdir -p "$RESULTS"
export MARTSIA_COSTS_FILE="$RESULTS/costs.csv"


# Is something listening on this local port?
port_open() {
    python3 -c "import socket, sys; socket.create_connection(('127.0.0.1', int(sys.argv[1])), 2).close()" "$1" 2>/dev/null
}

# Wait until the port is open, while the process is alive, at most the given seconds
wait_ready() {  # pid port seconds
    waited=0
    while [ "$waited" -lt "$3" ]; do
        port_open "$2" && return 0
        kill -0 "$1" 2>/dev/null || return 1
        sleep 3
        waited=$((waited + 3))
    done
    return 1
}

# Stop the CA and the Authorities started by run_network (through /proc: the image has no pkill)
stop_services() {
    python3 - <<'EOF'
import os, signal
patterns = ("authorities_single_console.py", "authorities/authority.py", "authority_server.py",
            "certification_authority/ca.py serve")
for pid in os.listdir("/proc"):
    if not pid.isdigit() or int(pid) == os.getpid():
        continue
    try:
        command = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="ignore")
    except OSError:
        continue
    if any(pattern in command for pattern in patterns):
        try:
            os.kill(int(pid), signal.SIGTERM)
        except OSError:
            pass
EOF
    sleep 2
}

# A reader decrypts the last message sent (one slice of it, if given): must give the original file
decrypt_ok() {  # reader file [slice]
    echo "== $1 decrypts $2 (must succeed)"
    out=$(mktemp -d)
    slice_option=""
    if [ -n "$3" ]; then
        slice_option="--slice_id $3"
    fi
    sh decrypt.sh --requester_name "$1" --message_id last_message_id $slice_option --output_folder "$out" || return 1
    if ! cmp "../input_files/$2" "$out/$2"; then
        echo "❌ The file decrypted by $1 is not the original $2"
        return 1
    fi
    echo "✅ $1 decrypted $2: identical to the original"
    rm -rf "$out"
}

# A reader tries to decrypt the last message sent (one slice of it, if given): must be refused for its attributes
decrypt_refused() {  # reader file [slice]
    echo "== $1 decrypts $2 (must be refused)"
    out=$(mktemp -d)
    slice_option=""
    if [ -n "$3" ]; then
        slice_option="--slice_id $3"
    fi
    if sh decrypt.sh --requester_name "$1" --message_id last_message_id $slice_option --output_folder "$out" > "$out/refused.log" 2>&1; then
        echo "❌ $1 could decrypt $2"
        return 1
    fi
    if ! grep -q "required attributes" "$out/refused.log"; then
        echo "❌ $1 failed on $2 for another reason:"
        cat "$out/refused.log"
        return 1
    fi
    echo "✅ $1 refused: it does not have the required attributes for $2"
    rm -rf "$out"
}

# A sender encrypts the files listed in a policies file and sends the message
send_message() {  # sender policies-file
    echo "== $1 sends a message ($2)"
    sh encrypt.sh --sender_name "$1" --input ../input_files/ --policies "$2"
}

# The whole flow on one network (NETWORK is exported); stops at the first failure
run_network() {
    echo "== Reset"
    sh reset_pki.sh --yes || return 1

    echo "== Funds"
    python3 ../src/utils/check_funds.py || return 1

    echo "== Deployment"
    sh deployment.sh || return 1

    echo "== Certification Authority"
    sh ca.sh init || return 1
    sh ca.sh new-process || return 1
    sh ca.sh serve > "$RESULTS/$NETWORK-ca.log" 2>&1 &
    if ! wait_ready $! 5080 60; then
        echo "❌ The CA did not start (see $NETWORK-ca.log)"
        return 1
    fi

    echo "== Certificates"
    sh certificates.sh || return 1

    echo "== Authorities (setup, then servers)"
    sh authorities_Single_Console.sh > "$RESULTS/$NETWORK-authorities.log" 2>&1 &
    authorities_pid=$!
    count=$(grep -c '^[^#]*NAME="AUTH' "$MARTSIA_ENV")
    i=1
    while [ "$i" -le "$count" ]; do
        if ! wait_ready "$authorities_pid" $((5060 + i - 1)) 1200; then
            echo "❌ The Authorities did not start (see $NETWORK-authorities.log):"
            tail -n 20 "$RESULTS/$NETWORK-authorities.log"
            return 1
        fi
        i=$((i + 1))
    done

    # Each message is decrypted before the next one is sent: encrypt.sh rewrites src/.cache (last_message_id)
    send_message INTERNATIONAL_SUPPLIER ../json_files/policies.json || return 1
    decrypt_ok MANUFACTURER export_document_slice1.pdf slice1 || return 1
    decrypt_refused MANUFACTURER export_document_slice2.pdf slice2 || return 1

    send_message MANUFACTURER ../json_files/tests/manufacturer.json || return 1
    decrypt_ok INTERNATIONAL_CARRIER export_document_slice2.pdf || return 1
    decrypt_refused MANUFACTURER export_document_slice2.pdf || return 1

    send_message INTERNATIONAL_CUSTOMS ../json_files/tests/international_customs.json || return 1
    decrypt_ok INTERNATIONAL_SUPPLIER export_document_slice3.pdf || return 1
    decrypt_refused NATIONAL_CUSTOMS export_document_slice3.pdf || return 1

    send_message INTERNATIONAL_CARRIER ../json_files/tests/international_carrier.json || return 1
    decrypt_ok NATIONAL_CUSTOMS export_document_slice4.pdf || return 1
    decrypt_refused INTERNATIONAL_CUSTOMS export_document_slice4.pdf || return 1
}

# IPFS: started here if it is not already running
ipfs_started=""
if ! port_open 5001; then
    [ -d "${IPFS_PATH:-$HOME/.ipfs}" ] || ipfs init > /dev/null
    ipfs daemon > "$RESULTS/ipfs.log" 2>&1 &
    ipfs_started=$!
    if ! wait_ready "$ipfs_started" 5001 60; then
        echo "❌ IPFS did not start (see $RESULTS/ipfs.log)"
        exit 1
    fi
fi

status=0
summary=""
for NETWORK in $NETWORKS; do
    export NETWORK
    echo "===== $NETWORK ($(date -u +%H:%M:%S) UTC)"
    if run_network > "$RESULTS/$NETWORK.log" 2>&1; then
        echo "✅ $NETWORK passed"
        summary="$summary- ✅ $NETWORK passed\n"
    else
        echo "❌ $NETWORK failed, last lines of $NETWORK.log:"
        tail -n 25 "$RESULTS/$NETWORK.log"
        summary="$summary- ❌ $NETWORK failed (see $NETWORK.log)\n"
        status=1
    fi
    stop_services
done

[ -n "$ipfs_started" ] && kill "$ipfs_started" 2>/dev/null

# The same transactions on the mainnets, at the same moments (only reads)
mainnet=""
if [ ! -f "$MARTSIA_COSTS_FILE" ]; then
    mainnet="No transactions, no mainnet comparison."
elif ! grep -q '^ETHEREUM_MAINNET_RPC_URL *= *"*[a-z]' "$MARTSIA_ENV"; then
    mainnet="Mainnet comparison skipped: no ETHEREUM_MAINNET_RPC_URL in $(basename "$MARTSIA_ENV")."
else
    echo "===== Mainnet costs at the same moments"
    if python3 ../src/utils/mainnet_costs.py "$RESULTS" > "$RESULTS/mainnet.md" 2> "$RESULTS/mainnet.log"; then
        echo "✅ Mainnet costs computed"
        mainnet=$(cat "$RESULTS/mainnet.md")
    else
        echo "❌ Mainnet costs failed:"
        tail -n 15 "$RESULTS/mainnet.log"
        mainnet="❌ Mainnet costs failed (see mainnet.log)"
        status=1
    fi
fi

{
    echo "# MARTSIA tests, $(basename "$RESULTS")"
    echo
    printf '%b' "$summary"
    echo
    python3 ../src/utils/costs_report.py "$MARTSIA_COSTS_FILE"
    echo "# On the mainnets"
    echo
    printf '%s\n' "$mainnet"
} > "$RESULTS/summary.md"
cat "$RESULTS/summary.md"
echo "Results in $RESULTS"

exit $status
