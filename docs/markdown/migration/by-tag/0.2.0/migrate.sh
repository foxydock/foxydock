#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOL_COMPOSE_FILE="${SCRIPT_DIR}/docker-compose.yaml"

my_file_name="$(basename "${0}")"

just_log() {
    echo "[$(date +'%Y-%m-%d %H:%M:%S')][${my_file_name}] ${1}"
}

run_migration_container() {
    if [ ! -f "${TOOL_COMPOSE_FILE}" ]; then
        just_log "错误：找不到迁移容器定义[${TOOL_COMPOSE_FILE}]。"
        exit 1
    fi

    local cmd=( docker compose -f "${TOOL_COMPOSE_FILE}" run --rm -T migration python3 main.py )
    cmd+=( "$@" )
    "${cmd[@]}"
}

run_migration_container "$@"
