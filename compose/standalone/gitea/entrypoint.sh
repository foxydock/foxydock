#!/bin/sh
# gitea 镜像内部用 USER_UID/USER_GID 调整 git 用户，这里把统一的 PUID/PGID 映射进去。
set -eu
export USER_UID="${PUID:-$(id -u git)}"
export USER_GID="${PGID:-$(id -g git)}"
exec /usr/bin/entrypoint "$@"
