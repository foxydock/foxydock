#!/bin/sh
set -eu
script_dir=$(CDPATH= cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = "--print-env-keys" ]; then
    exec python3 "${script_dir}/foxydock_env.py"
fi
exec python3 "${script_dir}/main.py" "$@"
