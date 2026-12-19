#!/usr/bin/env python3
"""user_init 宿主与工具容器之间的环境变量约定。"""

ENV_PUID = "PUID"
ENV_PGID = "PGID"
ENV_SUDO_USER = "SUDO_USER"
ENV_TZ = "TZ"

# 宿主环境里需要透传进工具容器的键。
FORWARD_ENV_KEYS = (
    ENV_PUID,
    ENV_PGID,
    ENV_SUDO_USER,
    ENV_TZ,
)

DEFAULT_HOST_PASSWD = "/host/etc/passwd"
DEFAULT_HOST_GROUP = "/host/etc/group"


if __name__ == "__main__":
    for key in FORWARD_ENV_KEYS:
        print(key)
