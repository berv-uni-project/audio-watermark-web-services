#!/bin/sh
# Entry script of the API and Worker images (Requirements 18.8, 18.20).
#
# Only when S3_INTERNAL_ENDPOINT is set (the Local_Stack and CI use the Local_Emulator), export
# AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY from the credential file in the read-only
# Emulator_State_Folder mount. In every other Environment the script changes nothing, and the
# AWS SDK uses the ECS task role. No key is stored in the image, compose files or .env.
#
# The credential file is written by the emulator on every start. Both layouts are accepted:
#   AWS_ACCESS_KEY_ID=...            (optionally prefixed with "export ")
#   aws_access_key_id = ...          (AWS shared credentials file)
# Override the location with EMULATOR_CREDENTIALS_FILE (default /emulator-state/credentials).
# The script never prints a key value.
set -eu

read_value() {
    # $1: variable name in upper case. Prints the value of the first matching line.
    tr -d '\r' <"$credentials_file" | awk -v want="$1" '
        {
            line = $0
            sub(/^[ \t]*(export[ \t]+)?/, "", line)
            pos = index(line, "=")
            if (pos == 0) next
            name = substr(line, 1, pos - 1)
            gsub(/[ \t]/, "", name)
            if (toupper(name) != want) next
            value = substr(line, pos + 1)
            sub(/^[ \t]+/, "", value)
            sub(/[ \t]+$/, "", value)
            if (value ~ /^".*"$/ || value ~ /^'"'"'.*'"'"'$/) value = substr(value, 2, length(value) - 2)
            print value
            exit
        }'
}

if [ -n "${S3_INTERNAL_ENDPOINT:-}" ]; then
    credentials_file="${EMULATOR_CREDENTIALS_FILE:-/emulator-state/credentials}"
    if [ ! -r "$credentials_file" ]; then
        echo "entrypoint: S3_INTERNAL_ENDPOINT is set but the emulator credential file" \
            "'$credentials_file' is not readable. Start the emulator and mount its state folder." >&2
        exit 1
    fi
    access_key="$(read_value AWS_ACCESS_KEY_ID)"
    secret_key="$(read_value AWS_SECRET_ACCESS_KEY)"
    if [ -z "$access_key" ] || [ -z "$secret_key" ]; then
        echo "entrypoint: '$credentials_file' has no AWS_ACCESS_KEY_ID or AWS_SECRET_ACCESS_KEY." >&2
        exit 1
    fi
    export AWS_ACCESS_KEY_ID="$access_key"
    export AWS_SECRET_ACCESS_KEY="$secret_key"
fi

exec "$@"
