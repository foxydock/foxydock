#!/usr/bin/env python3
"""把宿主机上选定的普通用户身份投影到 Compose 配置，并整理相关宿主权限。

身份选择、全局 env 身份区块、override/snippet 生成、卷属主与 pptpd 权限
都在工具容器内完成；compose/user_init.sh 只负责调用容器。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NoReturn

from foxydock_env import (
    DEFAULT_HOST_GROUP,
    DEFAULT_HOST_PASSWD,
    ENV_PGID,
    ENV_PUID,
    ENV_SUDO_USER,
)

LOG_NAME = "main.py"
SEPARATOR = "-" * 90
PROJECT_ROOT = Path(__file__).resolve().parents[3]

IDENTITY_BEGIN_MARKER = "# >>> identity (managed by user_init.sh) >>>"
IDENTITY_END_MARKER = "# <<< identity (managed by user_init.sh) <<<"
IDENTITY_MARKER_PREFIXES = ("# >>> identity", "# <<< identity")
IDENTITY_KEY_PREFIXES = (
    f"{ENV_PUID}=",
    f"{ENV_PGID}=",
    "APP_UID=",
    "APP_GID=",
    "USER_UID=",
    "USER_GID=",
)

# APP 目录、服务名、注入方式、UID 变量名、GID 变量名。
IDENTITY_APPS = (
    ("clash", "metacubexd", "user", "", ""),
    ("code_server", "code_server", "user", "", ""),
    ("headscale", "headscale_webui", "user", "", ""),
    ("xfl_cv_javaweb", "xfl_cv_javaweb", "user", "", ""),
    ("qbittorrent_nox", "qbittorrent_nox", "env", "PUID", "PGID"),
    ("transmission", "transmission", "env", "PUID", "PGID"),
    ("libreoffice", "libreoffice", "env", "PUID", "PGID"),
    ("peer_ban_helper", "peerbanhelper", "env", "PUID", "PGID"),
    ("jenkins", "jenkins", "env", "PUID", "PGID"),
    ("gitea", "gitea", "env", "PUID", "PGID"),
    ("puter", "puter", "env", "PUID", "PGID"),
)

# 统一身份需要覆盖的卷目录（相对项目根）。只列身份相关服务的持久化路径，
# 不整目录递归，避免误改同一 APP 下以 root 运行的服务数据（例如 gitea_runner）。
# /mnt/justsave/BT、/mnt/justsave/PT 在项目外，这里不碰。
IDENTITY_VOLUME_PATHS = (
    "volume/default/clash/moved_root/config/caddy",
    "volume/default/code_server/moved_root/home/coder",
    "volume/default/xfl_cv_javaweb/moved_root/app/config",
    "volume/default/xfl_cv_javaweb/moved_root/home/xfl/logs",
    "volume/default/qbittorrent_nox/linuxserver/moved_root/config",
    "volume/default/qbittorrent_nox/moved_root/downloads",
    "volume/default/transmission/moved_root/config",
    "volume/default/transmission/moved_root/downloads",
    "volume/default/transmission/moved_root/watch",
    "volume/default/libreoffice/moved_root/config",
    "volume/default/peer_ban_helper/moved_root/app/data",
    "volume/default/jenkins/moved_root/var/jenkins_home",
    "volume/default/gitea/moved_root/data",
    "volume/default/puter/moved_root/etc/puter",
    "volume/default/puter/moved_root/var/puter",
)


def configure_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def log(message: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}][{LOG_NAME}] {message}", flush=True)


def die(message: str, code: int = 1) -> NoReturn:
    log(message)
    raise SystemExit(code)


@dataclass(frozen=True)
class InitPaths:
    project_root: Path
    compose_dir: Path
    env_private_dir: Path
    global_env: Path
    example_env: Path
    legacy_env: Path
    snippets_dir: Path
    owner_uid: int
    owner_gid: int

    @classmethod
    def from_root(cls, root: Path) -> "InitPaths":
        compose_dir = root / "compose"
        root_stat = root.stat()
        return cls(
            project_root=root,
            compose_dir=compose_dir,
            env_private_dir=root / "env" / "private",
            global_env=root / "env" / "private" / "global_default.env",
            example_env=root / "env" / "example" / "global_default.env",
            legacy_env=compose_dir / "global_default.env",
            snippets_dir=compose_dir / "snippets" / "private",
            owner_uid=root_stat.st_uid,
            owner_gid=root_stat.st_gid,
        )


@dataclass(frozen=True)
class HostUser:
    name: str
    uid: int
    gid: int
    home: str
    shell: str


@dataclass(frozen=True)
class HostGroup:
    name: str
    gid: int
    members: str


@dataclass(frozen=True)
class Identity:
    uid: int
    gid: int
    user_name: str
    group_name: str


def is_ordinary_uid(uid: int) -> bool:
    return 1000 <= uid < 60000


def is_usable_gid(gid: int) -> bool:
    return 1 <= gid < 60000


def read_passwd(path: Path) -> list[HostUser]:
    users: list[HostUser] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split(":")
        if len(fields) < 7:
            continue
        name, _, uid_text, gid_text, _, home, shell = fields[:7]
        try:
            uid = int(uid_text)
            gid = int(gid_text)
        except ValueError:
            continue
        users.append(HostUser(name=name, uid=uid, gid=gid, home=home, shell=shell))
    return users


def read_group(path: Path) -> list[HostGroup]:
    groups: list[HostGroup] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split(":")
        if len(fields) < 4:
            continue
        name, _, gid_text, members = fields[:4]
        try:
            gid = int(gid_text)
        except ValueError:
            continue
        groups.append(HostGroup(name=name, gid=gid, members=members))
    return groups


def find_user(query: str, users: list[HostUser]) -> HostUser | None:
    if query.isdigit():
        target_uid = int(query)
        for user in users:
            if user.uid == target_uid and is_ordinary_uid(user.uid):
                return user
        return None
    for user in users:
        if user.name == query and is_ordinary_uid(user.uid):
            return user
    return None


def find_group(query: str, groups: list[HostGroup]) -> HostGroup | None:
    if query.isdigit():
        target_gid = int(query)
        for group in groups:
            if group.gid == target_gid and is_usable_gid(group.gid):
                return group
        return None
    for group in groups:
        if group.name == query and is_usable_gid(group.gid):
            return group
    return None


def parse_id_in_range(text: str | None, lower: int, upper: int) -> int | None:
    if text is None:
        return None
    stripped = text.strip()
    if not stripped.isdigit():
        return None
    value = int(stripped)
    if lower <= value < upper:
        return value
    return None


def read_env_value(path: Path, key: str) -> str | None:
    value: str | None = None
    prefix = f"{key}="
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(prefix):
            value = line[len(prefix):]
    return value


def ensure_dir(path: Path, owner: tuple[int, int]) -> None:
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    path.mkdir(parents=True, exist_ok=True)
    for directory in reversed(missing):
        os.chown(directory, owner[0], owner[1])


def atomic_write_text(
    path: Path,
    content: str,
    mode: int = 0o644,
    owner: tuple[int, int] | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.chmod(temp_path, mode)
        if owner is not None:
            os.chown(temp_path, owner[0], owner[1])
        os.replace(temp_path, path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def write_if_changed(
    path: Path,
    content: str,
    mode: int = 0o644,
    owner: tuple[int, int] | None = None,
) -> bool:
    if path.is_file() and not path.is_symlink():
        try:
            if path.read_text(encoding="utf-8") == content:
                try:
                    os.chmod(path, mode)
                    if owner is not None:
                        os.chown(path, owner[0], owner[1])
                    return False
                except OSError:
                    pass
        except OSError:
            pass
    atomic_write_text(path, content, mode, owner)
    return True


def ensure_global_default_env(paths: InitPaths) -> None:
    owner = (paths.owner_uid, paths.owner_gid)
    ensure_dir(paths.env_private_dir, owner)

    if paths.global_env.is_symlink() and not paths.global_env.exists():
        paths.global_env.unlink()
        log(f"已清理悬空软链接[{paths.global_env}]。")

    if paths.global_env.exists():
        if paths.global_env.is_symlink():
            content = paths.global_env.read_text(encoding="utf-8")
            atomic_write_text(paths.global_env, content, owner=owner)
            log(f"已把软链接物化为普通文件[{paths.global_env}]。")
        if paths.legacy_env.exists() or paths.legacy_env.is_symlink():
            log("提示：compose/global_default.env 仍存在，可手工删除。")
        return

    if paths.legacy_env.is_symlink() and not paths.legacy_env.exists():
        paths.legacy_env.unlink()
        log(f"已清理悬空软链接[{paths.legacy_env}]。")

    if paths.legacy_env.exists():
        content = paths.legacy_env.read_text(encoding="utf-8")
        atomic_write_text(paths.global_env, content, owner=owner)
        paths.legacy_env.unlink()
        log(f"已把全局环境文件迁移到[{paths.global_env}]。")
        return

    if not paths.example_env.is_file():
        die(f"错误：找不到全局环境示例[{paths.example_env}]。")
    content = paths.example_env.read_text(encoding="utf-8")
    atomic_write_text(paths.global_env, content, owner=owner)
    log(f"已根据示例创建全局环境文件[{paths.global_env}]。")


def write_identity_block(paths: InitPaths, uid: int, gid: int) -> None:
    global_env = paths.global_env
    kept: list[str] = []
    for line in global_env.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped in (IDENTITY_BEGIN_MARKER, IDENTITY_END_MARKER):
            continue
        if stripped.startswith(IDENTITY_MARKER_PREFIXES):
            continue
        if stripped.startswith(IDENTITY_KEY_PREFIXES):
            continue
        kept.append(line)

    kept.extend(
        [
            IDENTITY_BEGIN_MARKER,
            f"{ENV_PUID}={uid}",
            f"{ENV_PGID}={gid}",
            IDENTITY_END_MARKER,
        ]
    )
    atomic_write_text(
        global_env,
        "\n".join(kept) + "\n",
        owner=(paths.owner_uid, paths.owner_gid),
    )


def column_widths(headers: list[str], rows: list[list[str]]) -> list[int]:
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    return widths


def format_row(cells: list[str], widths: list[int]) -> str:
    return " ".join(f"{cell:<{width}}" for cell, width in zip(cells, widths)).rstrip()


def page_through(title: str, headers: list[str], rows: list[list[str]]) -> None:
    if not rows:
        print(f"（没有可选的{title}）", flush=True)
        return

    widths = column_widths(headers, rows)
    terminal_lines = shutil.get_terminal_size(fallback=(80, 24)).lines
    # 表头、分隔线、翻页提示各占一行，再留一点余量。
    page_size = max(5, terminal_lines - 6)
    total_pages = (len(rows) + page_size - 1) // page_size

    page_index = 0
    while page_index < total_pages:
        print(format_row(headers, widths), flush=True)
        print(SEPARATOR, flush=True)
        start = page_index * page_size
        for row in rows[start:start + page_size]:
            print(format_row(row, widths), flush=True)

        if page_index + 1 < total_pages:
            prompt = f"-- 第 {page_index + 1}/{total_pages} 页：回车下一页，q 结束列表 -- "
            try:
                answer = input(prompt)
            except EOFError:
                print(flush=True)
                return
            if answer.strip().lower() == "q":
                return
        page_index += 1


def prompt_user(users: list[HostUser], default_user: HostUser | None) -> HostUser:
    candidates = sorted((user for user in users if is_ordinary_uid(user.uid)), key=lambda user: user.uid)
    if not candidates:
        die("错误：宿主机没有 UID 在 1000-59999 范围内的普通用户。")
    rows = [
        [user.name, str(user.uid), str(user.gid), user.home, user.shell]
        for user in candidates
    ]
    headers = ["USER", "UID", "GID", "HOME", "SHELL"]

    while True:
        page_through("普通用户", headers, rows)
        print(flush=True)
        print(SEPARATOR, flush=True)
        if default_user is not None:
            prompt = f"请输入用户名或 UID [默认: {default_user.name}({default_user.uid})]: "
        else:
            prompt = "请输入用户名或 UID: "
        try:
            raw = input(prompt).strip()
        except EOFError:
            die("错误：读取输入失败，标准输入可能已关闭。")
        if not raw and default_user is not None:
            raw = str(default_user.uid)
        if not raw:
            log("输入不能为空，请重试。")
            continue
        user = find_user(raw, users)
        if user is not None:
            return user
        log(f"用户[{raw}]不存在，或其 UID 不在普通用户范围 1000-59999 内，请重试。")


def prompt_group(groups: list[HostGroup], default_group: HostGroup | None) -> HostGroup:
    candidates = sorted((group for group in groups if is_usable_gid(group.gid)), key=lambda group: group.gid)
    if not candidates:
        die("错误：宿主机没有 GID 在 1-59999 范围内的组。")
    rows = [[group.name, str(group.gid), group.members] for group in candidates]
    headers = ["GROUP", "GID", "MEMBERS"]

    while True:
        page_through("组", headers, rows)
        print(flush=True)
        print(SEPARATOR, flush=True)
        if default_group is not None:
            prompt = f"请输入组名或 GID [默认: {default_group.name}({default_group.gid})]: "
        else:
            prompt = "请输入组名或 GID: "
        try:
            raw = input(prompt).strip()
        except EOFError:
            die("错误：读取输入失败，标准输入可能已关闭。")
        if not raw and default_group is not None:
            raw = str(default_group.gid)
        if not raw:
            log("输入不能为空，请重试。")
            continue
        group = find_group(raw, groups)
        if group is not None:
            return group
        log(f"组[{raw}]不存在，或其 GID 不在 1-59999 内，请重试。")


def resolve_identity(
    *,
    existing_puid: str | None,
    existing_pgid: str | None,
    env_puid: str,
    env_pgid: str,
    reconfigure: bool,
    sudo_user: str,
    users: list[HostUser],
    groups: list[HostGroup],
) -> Identity:
    existing_uid = parse_id_in_range(existing_puid, 1000, 60000)
    existing_gid = parse_id_in_range(existing_pgid, 1, 60000)

    if not reconfigure and existing_uid is not None and existing_gid is not None:
        user = find_user(str(existing_uid), users)
        group = find_group(str(existing_gid), groups)
        log(f"沿用已保存的统一身份 UID[{existing_uid}] GID[{existing_gid}]。")
        return Identity(
            uid=existing_uid,
            gid=existing_gid,
            user_name=user.name if user is not None else str(existing_uid),
            group_name=group.name if group is not None else str(existing_gid),
        )

    if sys.stdin.isatty():
        default_user: HostUser | None = None
        if existing_uid is not None:
            default_user = find_user(str(existing_uid), users)
        if default_user is None and sudo_user:
            default_user = find_user(sudo_user, users)
        if default_user is None:
            default_user = find_user("1000", users)

        selected_user = prompt_user(users, default_user)

        default_group: HostGroup | None = None
        if existing_gid is not None and selected_user.uid == existing_uid:
            default_group = find_group(str(existing_gid), groups)
        if default_group is None:
            default_group = find_group(str(selected_user.gid), groups)

        selected_group = prompt_group(groups, default_group)
        return Identity(
            uid=selected_user.uid,
            gid=selected_group.gid,
            user_name=selected_user.name,
            group_name=selected_group.name,
        )

    if not env_puid or not env_pgid:
        if reconfigure:
            die(f"错误：已指定 --reconfigure，但当前不是交互终端。请改用交互终端运行，或同时导出 {ENV_PUID} 与 {ENV_PGID}。")
        die(f"错误：当前不是交互终端，且没有保存过统一身份。请先在交互终端运行本脚本，或同时导出 {ENV_PUID} 与 {ENV_PGID} 后重试。")

    selected_user = find_user(env_puid, users)
    if selected_user is None:
        die(f"错误：{ENV_PUID}[{env_puid}]不是有效普通用户（UID 需在 1000-59999 内）。")
    selected_group = find_group(env_pgid, groups)
    if selected_group is None:
        die(f"错误：{ENV_PGID}[{env_pgid}]不是有效组（GID 需在 1-59999 内）。")
    return Identity(
        uid=selected_user.uid,
        gid=selected_group.gid,
        user_name=selected_user.name,
        group_name=selected_group.name,
    )


def build_snippet(app: tuple[str, str, str, str, str], uid: int, gid: int) -> str:
    app_dir, service_name, mode, uid_env_name, gid_env_name = app
    lines = ["services:", f"  {service_name}:"]
    if mode == "user":
        lines.append(f'    user: "{uid}:{gid}"')
    elif mode == "env":
        if not uid_env_name or not gid_env_name:
            die(f"错误：env 型身份缺少变量名（APP[{app_dir}]）。")
        lines.append("    environment:")
        lines.append(f'      {uid_env_name}: "{uid}"')
        lines.append(f'      {gid_env_name}: "{gid}"')
    else:
        die(f"错误：未知身份模式[{mode}]（APP[{app_dir}]）。")
    return "\n".join(lines) + "\n"


def write_projection(paths: InitPaths, uid: int, gid: int) -> None:
    owner = (paths.owner_uid, paths.owner_gid)
    ensure_dir(paths.snippets_dir, owner)
    changed_count = 0

    for app in IDENTITY_APPS:
        app_dir = app[0]
        service_dir = paths.compose_dir / "standalone" / app_dir
        if not service_dir.is_dir():
            die(f"错误：找不到 APP 目录[{service_dir}]。")

        snippet_path = paths.snippets_dir / f"{app_dir}.yaml"
        if write_if_changed(snippet_path, build_snippet(app, uid, gid), owner=owner):
            changed_count += 1
            log(f"已生成[{snippet_path}]")

        override_path = service_dir / "docker-compose.override.yaml"
        override_content = (
            "include:\n"
            f"  - path: ../../snippets/private/{app_dir}.yaml\n"
        )
        if write_if_changed(override_path, override_content, owner=owner):
            changed_count += 1
            log(f"已生成[{override_path}]")

    if changed_count == 0:
        log("身份投影文件已是最新。")


def migrate_volume_ownership(paths: InitPaths, uid: int, gid: int, skip_ownership: bool) -> None:
    if skip_ownership:
        log("已跳过卷属主修正（--skip-ownership）。")
        return

    has_any_path = any(
        (paths.project_root / rel_path).exists()
        for rel_path in IDENTITY_VOLUME_PATHS
    )
    if not has_any_path:
        log("没有找到需要修正属主的卷目录，跳过。")
        return

    if os.geteuid() != 0:
        die("错误：修正卷属主需要 root 权限。")

    for rel_path in IDENTITY_VOLUME_PATHS:
        abs_path = paths.project_root / rel_path
        if not abs_path.exists():
            log(f"跳过不存在的路径[{abs_path}]")
            continue
        log(f"修正卷属主[{abs_path}] -> {uid}:{gid}")
        result = subprocess.run(
            ["chown", "-R", "-h", f"{uid}:{gid}", str(abs_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            die(f"错误：修正卷属主失败[{abs_path}]：{result.stderr.strip()}")

    log("提示：/mnt/justsave/BT、/mnt/justsave/PT、/var/run/ttyd 在项目目录之外，未改动其属主。")


def fix_pptpd_secret_permissions(paths: InitPaths) -> None:
    secrets = sorted(
        paths.project_root.glob("volume/example/pptpd/moved_root/etc/ppp/*-secrets")
    )
    if not secrets:
        log("跳过 pptpd secrets 权限修正：没有匹配的文件")
        return
    for secret in secrets:
        os.chmod(secret, 0o600)
        log(f"已收紧权限[{secret}] -> 600")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="user_init.sh",
        description="把宿主机上选定的普通用户身份投影到 Compose 配置。",
        epilog="非交互运行时可导出 PUID 与 PGID 跳过选择，但两者必须同时存在。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="help", help="显示本帮助")
    parser.add_argument("--reconfigure", action="store_true", help="重新交互选择普通用户与组，即使已经保存过身份")
    parser.add_argument("--skip-ownership", action="store_true", help="只更新身份配置，不修正卷目录属主")
    parser.add_argument("--project-root", default=str(PROJECT_ROOT), help=argparse.SUPPRESS)
    parser.add_argument("--host-passwd", default=DEFAULT_HOST_PASSWD, help=argparse.SUPPRESS)
    parser.add_argument("--host-group", default=DEFAULT_HOST_GROUP, help=argparse.SUPPRESS)
    return parser


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()
    paths = InitPaths.from_root(Path(args.project_root))

    try:
        users = read_passwd(Path(args.host_passwd))
        groups = read_group(Path(args.host_group))
    except OSError as exc:
        die(f"错误：无法读取宿主账户文件：{exc}")

    ensure_global_default_env(paths)
    existing_puid = read_env_value(paths.global_env, ENV_PUID)
    existing_pgid = read_env_value(paths.global_env, ENV_PGID)
    env_puid = os.environ.get(ENV_PUID, "")
    env_pgid = os.environ.get(ENV_PGID, "")
    sudo_user = os.environ.get(ENV_SUDO_USER, "")

    identity = resolve_identity(
        existing_puid=existing_puid,
        existing_pgid=existing_pgid,
        env_puid=env_puid,
        env_pgid=env_pgid,
        reconfigure=args.reconfigure,
        sudo_user=sudo_user,
        users=users,
        groups=groups,
    )

    log(
        f"统一身份：user[{identity.user_name}] uid[{identity.uid}] "
        f"group[{identity.group_name}] gid[{identity.gid}]"
    )
    write_identity_block(paths, identity.uid, identity.gid)
    write_projection(paths, identity.uid, identity.gid)
    migrate_volume_ownership(paths, identity.uid, identity.gid, args.skip_ownership)
    fix_pptpd_secret_permissions(paths)
    log("ALL DONE.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print(flush=True)
        log("已取消。")
        raise SystemExit(130)
    except OSError as exc:
        log(f"错误：{exc}")
        raise SystemExit(1)
