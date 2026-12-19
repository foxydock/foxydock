#!/usr/bin/env bash
set -e

just_log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')][fdn_init] $1"
}

# 打印 CMD[...] 日志后再执行。参数以数组传递，不使用 eval 二次解析：
# 路径里含空格、引号或 $() 时不会拆词，也不会被当成代码执行。
# 日志里对含空格的参数加单引号显示，方便人眼区分“一个带空格的参数”和“两个参数”。
just_exec_cmd() {
    local rendered_arg=""
    local rendered_cmd=""
    for rendered_arg in "$@"; do
        case "${rendered_arg}" in
            *[[:space:]]*) rendered_cmd="${rendered_cmd} '${rendered_arg}'" ;;
            *)             rendered_cmd="${rendered_cmd} ${rendered_arg}" ;;
        esac
    done
    just_log "CMD: [${rendered_cmd# }]"
    "$@"
}

just_exec_cmd find /var/run/nginx -maxdepth 1 -name '*.sock' -delete
just_exec_cmd chown www-data:www-data -R /var/log/nginx/

if [ ! -e /usr/share/nginx/html ]; then
    just_log "dir[/usr/share/nginx/html] is not found. Will create it..."
    just_exec_cmd mkdir -p /usr/share/nginx/html
    just_log "dir[/usr/share/nginx/html] is created."
fi

if [ ! -e /etc/nginx/html ]; then
    just_log "dir[/etc/nginx/html] is not found. Will create it..."
    just_exec_cmd mkdir -p /etc/nginx/html
    just_log "dir[/etc/nginx/html] is created."
fi

################################################################################
# FDN 初始化
#
# current 软链接是“当前启用版本”的唯一真相来源：
#   - readlink 得到的目标名就是版本号，运行时全部由它推导
#   - 它同时是初始化完成的提交点：前置校验不通过就不建链
#   - 升级由用户在宿主机手动改这个链接完成，本脚本从不跟随 latest 自动切换
#
# 只有同时满足下面两条才判定为“零配置”，才复制模板：
#   1. current 不存在（既非软链接，也无同名普通文件/目录）
#   2. current 将要指向的版本目录不存在
# 其余情况一律视为用户已经在表达意图，脚本不复制、不覆盖任何配置。
################################################################################

fdn_example_by_version="/etc/nginx/snippets/example/by_version"
fdn_private_by_version="/etc/nginx/snippets/private/by_version"
fdn_current_link="${fdn_private_by_version}/current"

if [ -e "${fdn_current_link}" ] || [ -L "${fdn_current_link}" ]; then
    # current 已存在（含悬空链接）→ 用户意图，不复制任何文件。
    # 非软链接违反 FDN 的版本切换前提，必须交还给人处理，不能覆盖或删除。
    if [ ! -L "${fdn_current_link}" ]; then
        just_log "错误：current 必须是软链接[${fdn_current_link}]，当前是普通文件或目录。"
        just_log "FDN 依赖软链接完成版本切换，请确认该位置内容的去留后手工处理。"
        exit 1
    fi
else
    # current 不存在，读 latest_version 路标决定首次要指向哪个版本。
    fdn_latest_version_file="${fdn_example_by_version}/latest_version"
    if [ ! -f "${fdn_latest_version_file}" ]; then
        just_log "错误：找不到版本路标[${fdn_latest_version_file}]。"
        just_log "请确认 volume/example 数据完整。"
        exit 1
    fi

    fdn_target_version="$(cat "${fdn_latest_version_file}")" || {
        just_log "错误：读取版本路标失败[${fdn_latest_version_file}]。"
        exit 1
    }
    # 只裁首尾空白：把中间空白也删掉会让 "v 3" 这类损坏内容蒙混过关。
    fdn_target_version="${fdn_target_version#"${fdn_target_version%%[![:space:]]*}"}"
    fdn_target_version="${fdn_target_version%"${fdn_target_version##*[![:space:]]}"}"

    if [[ ! "${fdn_target_version}" =~ ^v[1-9][0-9]{0,8}$ ]]; then
        just_log "错误：版本路标内容非法[${fdn_target_version}]。"
        just_log "版本号应写成字母 v 加数字，从 v1 开始，例如 v1、v3、v12。"
        exit 1
    fi

    fdn_target_dir="${fdn_private_by_version}/${fdn_target_version}"
    fdn_target_example_dir="${fdn_example_by_version}/${fdn_target_version}"

    if [ ! -d "${fdn_target_dir}" ]; then
        # 零配置：目标版本目录还不存在，用 example 的同版本内容做起点。
        # 清单统一写成“相对版本目录的路径”，校验、建目录、复制都从它推导，
        # 避免清单与实际写入的目录各维护一份，日后改一处漏一处。
        fdn_bootstrap_rel_paths=(
            'nginx.conf'
            'config/by_context/http/map_sni___preset_ssl_domain.conf'
            'config/by_app/by_name/fdn/app/ingress/inject_default_server.conf'
        )

        # 先全量校验，确认一件不缺再动磁盘，避免写一半才发现缺料。
        for fdn_rel_path in "${fdn_bootstrap_rel_paths[@]}"; do
            fdn_bootstrap_source="${fdn_target_example_dir}/${fdn_rel_path}"
            if [ ! -f "${fdn_bootstrap_source}" ]; then
                just_log "错误：缺少初始化模板[${fdn_bootstrap_source}]。"
                just_log "请确认 volume/example 数据完整。"
                exit 1
            fi
        done

        # 目标目录按每个文件的相对路径推导：dirname 出父目录，mkdir -p 幂等创建，
        # 随后复制。这样清单增减文件时不需要同步修改任何目录列表。
        for fdn_rel_path in "${fdn_bootstrap_rel_paths[@]}"; do
            fdn_bootstrap_dest="${fdn_target_dir}/${fdn_rel_path}"
            just_exec_cmd mkdir -p -- "$(dirname "${fdn_bootstrap_dest}")"
            just_exec_cmd cp --update=none -p -- \
                "${fdn_target_example_dir}/${fdn_rel_path}" \
                "${fdn_bootstrap_dest}"
        done
    fi

    # 提交前校验：无论目标目录是刚刚零配置复制出来的，还是原本就已存在（用户意图），
    # 都必须有入口文件；否则一旦建链就留下一个不可用的 current。
    if [ ! -f "${fdn_target_dir}/nginx.conf" ]; then
        just_log "错误：FDN 目标版本目录缺少入口文件[${fdn_target_dir}/nginx.conf]。"
        just_log "该目录已存在，脚本不会覆盖其内容；请补齐入口文件后重启容器。"
        exit 1
    fi

    just_exec_cmd ln -sfn -- "${fdn_target_version}" "${fdn_current_link}"
fi

# 唯一硬校验：FDN 的启动入口就是 current 的 nginx.conf。
# 其余文件状态一律视为用户意图，不做强制失败。
if [ ! -f "${fdn_current_link}/nginx.conf" ]; then
    just_log "错误：FDN 入口文件不可用[${fdn_current_link}/nginx.conf]。"
    if [ -L "${fdn_current_link}" ] && [ ! -e "${fdn_current_link}" ]; then
        just_log "current -> $(readlink "${fdn_current_link}")，但目标目录不存在。"
        just_log "请恢复该版本目录，或删除 current 链接后重启容器重新初始化。"
    else
        fdn_broken_version="$(basename "$(readlink "${fdn_current_link}")")"
        fdn_example_version_dir="${fdn_example_by_version}/${fdn_broken_version}"
        just_log "current -> ${fdn_broken_version}"
        just_log "该版本内容应来自[${fdn_example_version_dir}/nginx.conf]。"
        # 直接判断到底是哪种缺失，给出确定结论而不是“二选一”的猜测。
        if [ ! -d "${fdn_example_version_dir}" ]; then
            just_log "example 中不存在版本目录[${fdn_example_version_dir}]，说明该版本未被提供。"
            just_log "请把 current 改回 example 已提供的版本，或补齐 example 数据后重启容器。"
        elif [ ! -f "${fdn_example_version_dir}/nginx.conf" ]; then
            just_log "example 版本目录[${fdn_example_version_dir}]存在，但缺少文件[${fdn_example_version_dir}/nginx.conf]，说明模板数据不完整。"
            just_log "请补齐该文件后重启容器。"
        else
            just_log "example 版本目录[${fdn_example_version_dir}]中已有 nginx.conf，请将它复制到 current 指向的版本目录[${fdn_current_link}]后重启容器。"
        fi
    fi
    exit 1
fi

# version 文件已废弃：版本号只从 current 软链接的名字取。
# 遗留的软链接或 0KB 空文件是历史产物，直接清掉；非空普通文件可能是用户内容，保留。
fdn_legacy_version_file="${fdn_current_link}/version"
if [ -L "${fdn_legacy_version_file}" ] \
   || { [ -f "${fdn_legacy_version_file}" ] && [ ! -s "${fdn_legacy_version_file}" ]; }; then
    just_log "清理已废弃的 version 文件[${fdn_legacy_version_file}]"
    just_exec_cmd rm -f -- "${fdn_legacy_version_file}"
fi

# 版本号从软链接目标名解析，它是运行期唯一的版本来源。
fdn_current_version="$(basename "$(readlink "${fdn_current_link}")")"

just_log "Current ID[$(id)] user_current_version[${fdn_current_version}]"

# 递归地把 source_dir 下的文件软链到 target_dir，目录则逐层 mkdir -p。
# 目标目录是 tmpfs 上的 snippets/config，每次容器启动都是空的，
# 所以这里只负责“建出这一轮的视图”，不需要清理旧内容。
link_items() {
    # item/basename_item/target_path 声明为 local，避免递归调用时互相污染。
    local item basename_item target_path
    local source_dir="$1"
    local target_dir="$2"

    for item in "${source_dir}"/*; do
        # 过滤掉空目录的情况。因为一旦 $source_dir 是空目录， $item 会变成 $source_dir/*
        # 这是一个无效路径，所以要跳过
        [ -e "${item}" ] || continue

        basename_item="$(basename "${item}")"
        target_path="${target_dir}/${basename_item}"

        if [ -d "${item}" ]; then
            # 目录：先建出同名目录，再递归把它的内容链进去
            just_exec_cmd mkdir -p -- "${target_path}"
            link_items "${item}" "${target_path}"
        else
            # 文件：建软链
            # 必须用 argv 形式 + -- + 引号：这个目录允许用户放任意配置文件名，
            # 直接拼接命令字符串会在文件名含空格或多个 '-' 开头时拆词/误判成选项，
            # 含 $() 时甚至会执行注入内容。
            # -n 确保目标是目录时也原地替换，而不是把链接建进目录内部。
            just_exec_cmd ln -sfn -- "${item}" "${target_path}"
        fi
    done
}

# current 的链接名不是 v<N> 形式时只警告并跳过 config 链接，不中断：
# 唯一硬校验是 nginx.conf 存在，版本名异常属于用户自定义，交给 nginx 自己校验。
if [[ "${fdn_current_version}" =~ ^v[1-9][0-9]{0,8}$ ]]; then
    # 前缀 10# 不能省：bash 算术把前导 0 当八进制，
    # v09 会在展开时报 "value too great for base" 并落到 false 分支。
    fdn_current_version_num="${fdn_current_version#v}"
    if (( 10#${fdn_current_version_num} > 2 )); then
        current_user_config_directory="${fdn_current_link}/config"
        current_example_config_directory="${fdn_example_by_version}/${fdn_current_version}/config"
        mixins_config_directory="/etc/nginx/snippets/config/by_version/${fdn_current_version}"
        just_exec_cmd mkdir -p "${mixins_config_directory}"

        # 把 example 的 config 模板链进 tmpfs
        just_log "Link example config files..."
        link_items "${current_example_config_directory}" "${mixins_config_directory}"
        # 用户在 private 里的 config 覆盖 example 的同名项
        if [ -e "${current_user_config_directory}" ]; then
            just_log "Link user config files..."
            link_items "${current_user_config_directory}" "${mixins_config_directory}"
        fi
    fi
else
    just_log "警告：current 软链接目标不是 v<N> 形式[${fdn_current_version}]，跳过 config 模板链接。"
fi

if [ ! -e /etc/ssl/dhparam/dhe4096.pem ]; then
    just_log "file[/etc/ssl/dhparam/dhe4096.pem] is not found. Generating..."
    openssl dhparam -out /etc/ssl/dhparam/dhe4096.pem 4096
    just_log "file[/etc/ssl/dhparam/dhe4096.pem] is generated."
fi

# 示例：需要内置 GeoIP 库时，把预置的 mmdb 复制到实际路径。
# 取消注释即可启用；保留原样是为了让这一段可直接照搬使用。
# if [ ! -e /etc/nginx/geoip/geoip.mmdb ]; then
#     just_log "file[/etc/nginx/geoip/geoip.mmdb] is not found. Will use the default one..."
#     cp /etc/nginx/geoip/example/geoip.mmdb /etc/nginx/geoip/geoip.mmdb
# fi

just_log "All done!"
