#!/usr/bin/env bash
set -euo pipefail

# 路径由脚本自身位置推导，仓库搬到哪里都不需要改常量。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
COMPOSE_DIR="${PROJECT_ROOT}/compose"
TOOL_COMPOSE_FILE="${COMPOSE_DIR}/tool/user_init/docker-compose.yaml"
ENV_CONTRACT_FILE="${COMPOSE_DIR}/tool/user_init/foxydock_env.py"

my_file_name="$(basename "${0}")"

just_log() {
    echo "[$(date +'%Y-%m-%d %H:%M:%S')][${my_file_name}] ${1}"
}

# 打印 CMD[...] 日志后再执行。参数以数组传递，不使用 eval 二次解析：
# 路径里含空格、引号或 $() 时不会拆词，也不会被当成代码执行。
# 日志里对含空格的参数加单引号显示，方便人眼区分“一个带空格的参数”和“两个参数”。
exec_cmd() {
    local __rendered_arg=""
    local __rendered_cmd=""
    for __rendered_arg in "$@"; do
        case "${__rendered_arg}" in
            *[[:space:]]*) __rendered_cmd="${__rendered_cmd} '${__rendered_arg}'" ;;
            *)             __rendered_cmd="${__rendered_cmd} ${__rendered_arg}" ;;
        esac
    done
    just_log "CMD[${__rendered_cmd# }]"
    "$@"
}

run_tool_container() {
    if [ ! -f "${TOOL_COMPOSE_FILE}" ]; then
        just_log "错误：找不到工具容器定义[${TOOL_COMPOSE_FILE}]。"
        exit 1
    fi
    if [ ! -f "${ENV_CONTRACT_FILE}" ]; then
        just_log "错误：找不到环境变量约定[${ENV_CONTRACT_FILE}]。"
        exit 1
    fi

    local env_keys_output=""
    if ! env_keys_output="$(docker compose -f "${TOOL_COMPOSE_FILE}" run --rm --no-deps -T user_init --print-env-keys)"; then
        just_log "错误：读取环境变量约定失败[${ENV_CONTRACT_FILE}]。"
        exit 1
    fi

    local cmd=( docker compose -f "${TOOL_COMPOSE_FILE}" run --rm )
    if [ ! -t 0 ]; then
        cmd+=( -T )
    fi

    local env_key=""
    while IFS= read -r env_key; do
        if [ -z "${env_key}" ]; then
            continue
        fi
        if [ -n "${!env_key:-}" ]; then
            export "${env_key}"
            cmd+=( -e "${env_key}" )
        fi
    done <<< "${env_keys_output}"

    cmd+=( user_init )
    cmd+=( "$@" )
    exec_cmd "${cmd[@]}"
}

run_tool_container "$@"
