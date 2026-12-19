#!/usr/bin/env python3
"""0.2.0 迁移：处理 env 文件与目录布局变化。

- 把 compose/global_default.env 迁移为 env/default/global.env
- 把没有 namespace 层级的 env/<app> 迁移为 env/default/<app>
"""

from __future__ import annotations

import argparse
import os
import tempfile
from datetime import datetime
from pathlib import Path

LOG_NAME = "migrate_0.2.0"

PROJECT_ROOT = Path(__file__).resolve().parents[5]
COMPOSE_DIR = PROJECT_ROOT / "compose"
ENV_ROOT = PROJECT_ROOT / "env"
ENV_DEFAULT_DIR = ENV_ROOT / "default"
ENV_KNOWN_NAMESPACES = ("example", "default")
GLOBAL_ENV_EXAMPLE_PATH = PROJECT_ROOT / "env" / "example" / "global.env"
GLOBAL_ENV_PATH = ENV_DEFAULT_DIR / "global.env"
LEGACY_GLOBAL_ENV_PATH = COMPOSE_DIR / "global_default.env"

PROJECT_OWNER_UID = PROJECT_ROOT.stat().st_uid
PROJECT_OWNER_GID = PROJECT_ROOT.stat().st_gid


def log(message: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}][{LOG_NAME}] {message}", flush=True)


def die(message: str) -> None:
    log(message)
    raise SystemExit(1)


def ensure_dir(path: Path, dry_run: bool) -> None:
    if path.exists():
        return
    if dry_run:
        log(f"[dry-run] 创建目录[{path}]")
        return
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    path.mkdir(parents=True, exist_ok=True)
    if os.geteuid() == 0:
        for directory in reversed(missing):
            os.chown(directory, PROJECT_OWNER_UID, PROJECT_OWNER_GID)


def atomic_write_text(
    path: Path,
    content: str,
    mode: int,
    uid: int,
    gid: int,
    dry_run: bool,
) -> None:
    if dry_run:
        log(f"[dry-run] 写入[{path}]")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.chmod(temp_path, mode)
        if os.geteuid() == 0:
            os.chown(temp_path, uid, gid)
        os.replace(temp_path, path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def remove_path(path: Path, dry_run: bool) -> None:
    if dry_run:
        log(f"[dry-run] 删除[{path}]")
        return
    path.unlink()


def migrate_global_env(dry_run: bool) -> None:
    old = LEGACY_GLOBAL_ENV_PATH
    new = GLOBAL_ENV_PATH

    if old.is_dir():
        die(f"错误：旧全局 env 路径是目录[{old}]，请先手工处理。")

    ensure_dir(ENV_DEFAULT_DIR, dry_run)

    if new.is_symlink():
        if new.exists():
            content = new.read_text(encoding="utf-8")
            atomic_write_text(new, content, 0o644, PROJECT_OWNER_UID, PROJECT_OWNER_GID, dry_run)
            log(f"已把软链接物化为普通文件[{new}]。")
        else:
            remove_path(new, dry_run)
            log(f"已清理悬空软链接[{new}]。")

    legacy_content: str | None = None
    legacy_available = False
    if old.is_file():
        legacy_content = old.read_text(encoding="utf-8")
        legacy_available = True
    elif old.is_symlink():
        log(f"旧全局 env 是悬空软链接[{old}]。")

    if new.exists():
        if old.exists() or old.is_symlink():
            if old.is_symlink() and not old.exists():
                remove_path(old, dry_run)
                log(f"已清理悬空旧链接[{old}]。")
            elif old.is_file():
                new_content = new.read_text(encoding="utf-8")
                if legacy_content == new_content:
                    remove_path(old, dry_run)
                    log(f"新旧全局 env 内容一致，已删除旧文件[{old}]。")
                else:
                    log(f"提示：新旧全局 env 同时存在且内容不同，保留[{old}]供手工核对。")
        else:
            log(f"全局 env 已位于[{new}]。")
        return

    if legacy_available and legacy_content is not None:
        content = legacy_content
        source_desc = f"旧文件[{old}]"
    elif GLOBAL_ENV_EXAMPLE_PATH.is_file():
        content = GLOBAL_ENV_EXAMPLE_PATH.read_text(encoding="utf-8")
        source_desc = f"示例[{GLOBAL_ENV_EXAMPLE_PATH}]"
    else:
        die(f"错误：找不到可用的全局 env 来源[{old}] / [{GLOBAL_ENV_EXAMPLE_PATH}]。")

    atomic_write_text(new, content, 0o644, PROJECT_OWNER_UID, PROJECT_OWNER_GID, dry_run)
    log(f"已从{source_desc}创建[{new}]。")

    if old.exists() or old.is_symlink():
        remove_path(old, dry_run)
        log(f"已移除旧路径[{old}]。")


def same_file_content(left: Path, right: Path) -> bool:
    if left.is_symlink() or right.is_symlink():
        if not (left.is_symlink() and right.is_symlink()):
            return False
        return os.readlink(left) == os.readlink(right)
    if left.is_dir() or right.is_dir():
        return False
    try:
        return left.read_bytes() == right.read_bytes()
    except OSError:
        return False


def migrate_entry(src: Path, dst: Path, dry_run: bool, state: dict[str, int]) -> None:
    if src.is_dir() and not src.is_symlink():
        if not dst.exists() and not dst.is_symlink():
            if dry_run:
                log(f"[dry-run] 移动目录[{src}] -> [{dst}]")
            else:
                ensure_dir(dst.parent, dry_run)
                os.rename(src, dst)
                log(f"已移动目录[{src}] -> [{dst}]")
            state["moved"] += 1
            return
        if dst.is_dir() and not dst.is_symlink():
            for child in sorted(src.iterdir()):
                migrate_entry(child, dst / child.name, dry_run, state)
            if not dry_run and not any(src.iterdir()):
                src.rmdir()
            return
        log(f"提示：目标路径已存在且类型不同，保留[{src}]供手工处理。")
        state["conflict"] += 1
        return

    if not dst.exists() and not dst.is_symlink():
        if dry_run:
            log(f"[dry-run] 移动文件[{src}] -> [{dst}]")
        else:
            ensure_dir(dst.parent, dry_run)
            os.rename(src, dst)
            log(f"已移动文件[{src}] -> [{dst}]")
        state["moved"] += 1
        return

    if same_file_content(src, dst):
        if dry_run:
            log(f"[dry-run] 删除重复文件[{src}]")
        else:
            src.unlink()
            log(f"目标已存在相同内容，已删除源文件[{src}]。")
        state["duplicate"] += 1
        return

    log(f"提示：目标已存在且内容不同，保留[{src}]供手工核对。")
    state["conflict"] += 1


def migrate_legacy_env_dirs(dry_run: bool) -> None:
    if not ENV_ROOT.is_dir():
        log(f"未发现 env 目录[{ENV_ROOT}]，跳过旧 env 布局迁移。")
        return

    legacy_entries = [
        child
        for child in sorted(ENV_ROOT.iterdir())
        if child.name not in ENV_KNOWN_NAMESPACES
    ]
    if not legacy_entries:
        log("未发现无 namespace 层级的旧 env 目录，无需迁移。")
        return

    ensure_dir(ENV_DEFAULT_DIR, dry_run)
    state = {"moved": 0, "duplicate": 0, "conflict": 0}
    for child in legacy_entries:
        migrate_entry(child, ENV_DEFAULT_DIR / child.name, dry_run, state)

    if dry_run:
        log(
            f"[dry-run] 旧 env 迁移计划移动 {state['moved']} 项，"
            f"去重 {state['duplicate']} 项，冲突 {state['conflict']} 项。"
        )
        return

    log(
        f"旧 env 迁移完成：移动 {state['moved']} 项，"
        f"去重 {state['duplicate']} 项，冲突 {state['conflict']} 项。"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migrate.sh",
        description="迁移 0.2.0 compose 区的全局 env 文件与旧 env 目录布局。",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印将执行的操作，不修改文件")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    log("开始迁移 compose 区全局 env 文件与旧 env 目录布局。")
    migrate_global_env(args.dry_run)
    migrate_legacy_env_dirs(args.dry_run)
    log("ALL DONE.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OSError as exc:
        log(f"错误：{exc}")
        raise SystemExit(1)
