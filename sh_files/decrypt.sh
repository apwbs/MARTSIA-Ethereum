#!/bin/sh
#
# A reader gets its part of the key from every Authority (mutual TLS, with its certificate) and decrypts a message
# (in the container):
#
#   sh decrypt.sh --requester_name MANUFACTURER --message_id last_message_id --slice_id slice1 --output_folder ../output_files/
#
# message_id and slice_id can be the numbers printed by encrypt.sh, or the names saved in src/.cache
# (last_message_id, slice1, slice2...).

# Initialize variables
requester_name=""
message_id=""
slice_id=""
output_folder=""

# Parse command-line arguments
while [ $# -gt 0 ]; do
    key="$1"
    case $key in
        --requester_name|-r) # Reader name, as in .env (e.g. MANUFACTURER)
            requester_name="$2"
            shift # past argument
            shift # past value
            ;;
        -m|--message_id) # Set message ID
            message_id="$2"
            shift # past argument
            shift # past value
            ;;
        -s|--slice_id) # Set slice ID
            slice_id="$2"
            shift # past argument
            shift # past value
            ;;
        -o|--output_folder) # Set output folder
            output_folder="$2"
            shift # past argument
            shift # past value
            ;;
        *) # Handle unknown options
            echo "Unknown option $1"
            exit 1
    esac
done

# Check if requester_name is provided
if [ -z "$requester_name" ]; then
    echo "You need to specify --requester_name!"
    exit 1
fi

# Check if message_id is provided
if [ -z "$message_id" ]; then
    echo "You need to specify --message_id!"
    exit 1
fi

# Check if output_folder exists
if [ -z "$output_folder" ] || [ ! -d "$output_folder" ]; then
    echo "You need to specify a directory for the --output_folder option!"
    exit 1
fi

# The output folder as an absolute path, so the script works from any folder
output_folder=$(cd "$output_folder" && pwd)
cd "$(dirname "$0")"

# A 20-digit id as it is, or the id saved in src/.cache under that name (e.g. last_message_id, slice1)
resolve_id() {
    if echo "$1" | grep -qE '^[0-9]{20}$'; then
        echo "$1"
        return 0
    fi
    lines=$(grep -E "\| $1\$" ../src/.cache 2>/dev/null || true)
    if [ -z "$lines" ] || [ "$(echo "$lines" | wc -l)" -ne 1 ]; then
        echo "❌ '$1' is not a 20-digit id and is not in src/.cache" >&2
        return 1
    fi
    echo "$lines" | sed -E 's/.*: ([0-9]{20}) \|.*/\1/'
}

message_id=$(resolve_id "$message_id") || exit 1

filename="${MARTSIA_ENV:-../src/.env}"   # the settings file
count=$(grep -c '^[^#]*NAME="AUTH' "$filename" || true)  # Count Authorities
if [ "$count" -eq 0 ]; then
    echo "❌ No AUTHORITYn_NAME in $filename"
    exit 1
fi

# Ask every Authority for its part of the key (already present keys are not asked again)
for i in $(seq 1 "$count"); do
    if ! python3 ../src/utils/client.py -a "$i" -r "$requester_name"; then
        echo "❌ Decryption failed: no key from Authority $i"
        exit 1
    fi
done

# Count the number of slices of the message
if ! ipfs_link=$(python3 -c "import sys; sys.path.append('../src'); from utils.block_int import retrieve_MessageIPFSLink; print(retrieve_MessageIPFSLink(int(sys.argv[1]))[0])" "$message_id"); then
    echo "❌ Decryption failed: message $message_id not found on the blockchain"
    exit 1
fi
if ! count_of_slices=$(ipfs cat "$ipfs_link" | python3 -c "import sys, json; print(len(json.loads(sys.stdin.read()).get('header', [])))"); then
    echo "❌ Decryption failed: message $message_id not readable from IPFS ($ipfs_link)"
    exit 1
fi

# Handle slice_id logic
if [ -z "$slice_id" ]; then
    if [ "$count_of_slices" -gt 1 ]; then
        echo "You need to specify the slice id (--slice_id) since the message_id has $count_of_slices slices!"
        exit 1
    fi
    set -- --message_id "$message_id"
else
    if [ "$count_of_slices" -eq 1 ]; then
        echo "You do not need to specify the slice id (--slice_id) since the message_id has $count_of_slices slice!"
        exit 1
    fi
    slice_id=$(resolve_id "$slice_id") || exit 1
    set -- --message_id "$message_id" --slice_id "$slice_id"
fi

# Decrypt
if python3 ../src/reader/reader.py "$@" --reader_name "$requester_name" --output_folder "$output_folder"; then
    echo "✅ Decryption done"
else
    echo "❌ Decryption failed"
    exit 1
fi
