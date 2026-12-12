#!/bin/sh
#
# The data owner encrypts the files of a folder, each one under its policy, and publishes the message (in the container):
#
#   sh encrypt.sh --sender_name INTERNATIONAL_SUPPLIER --input ../input_files/ --policies ../json_files/policies.json
#
# Prints the message id and the slice ids, also saved in src/.cache (decrypt.sh can use last_message_id, slice1...).

# Initialize variables for input, policies, and sender name
input=""
policies=""
sender_name=""

# Parse command-line arguments
while [ $# -gt 0 ]; do
  key="$1"
  case $key in
    -i|--input)       # Input directory
      input="$2"
      shift # past argument
      shift # past value
      ;;
    -p|--policies)    # Policies file
      policies="$2"
      shift # past argument
      shift # past value
      ;;
    -s|--sender_name) # Sender name, as in .env (e.g. INTERNATIONAL_SUPPLIER)
      sender_name="$2"
      shift # past argument
      shift # past value
      ;;
    *)
      echo "Unknown option $1"
      exit 1
      ;;
  esac
done

# Verify input directory exists
if [ -z "$input" ] || [ ! -d "$input" ]; then
  echo "You need to provide an existing directory for the input option: --input"
  exit 1
fi

# Verify policies file exists
if [ -z "$policies" ] || [ ! -f "$policies" ]; then
  echo "You need to provide an existing file for the policies option: --policies"
  exit 1
fi

# Check if sender name argument is provided
if [ -z "$sender_name" ]; then
  echo "You need to provide a value for the sender_name parameter: --sender_name"
  exit 1
fi

# The paths as absolute paths, so the script works from any folder
input=$(cd "$input" && pwd)
policies="$(cd "$(dirname "$policies")" && pwd)/$(basename "$policies")"
cd "$(dirname "$0")"

# Execute the data owner script with specified arguments
if python3 ../src/data_owner/data_owner.py -i "$input" -p "$policies" -s "$sender_name"; then
  echo "✅ Encryption done"
else
  echo "❌ Encryption failed"
  exit 1
fi
