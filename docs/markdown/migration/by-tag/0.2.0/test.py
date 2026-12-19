#!/usr/bin/env python3
"""0.2.0 compose 区迁移的隔离实验。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path("/src")
WORK = Path("/mnt/justsave/docker")
MAIN_SCRIPT = WORK / "docs/markdown/migration/by-tag/0.2.0/main.py"
OLD_ENV_PATH = WORK / "compose/global_default.env"
NEW_ENV_PATH = WORK / "env/default/global.env"
EXAMPLE_ENV_PATH = WORK / "env/example/global.env"

OWNER_UID = 1001
OWNER_GID = 1001


def fail(message: str) -> None:
    print(f"[FAIL] {message}", flush=True)
    raise SystemExit(1)


def ok(message: str) -> None:
    print(f"[ OK ] {message}", flush=True)


def assert_eq(actual: object, expected: object, message: str) -> None:
    if actual != expected:
        fail(f"{message}: expected {expected!r}, got {actual!r}")
    ok(message)


def assert_contains(text: str, needle: str, message: str) -> None:
    if needle not in text:
        fail(f"{message}: missing {needle!r}")
    ok(message)


def owner(path: Path) -> tuple[int, int]:
    file_stat = os.lstat(path)
    return file_stat.st_uid, file_stat.st_gid


def chown_tree(root: Path, uid: int, gid: int) -> None:
    os.lchown(root, uid, gid)
    for current, dirs, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in dirs + files:
            os.lchown(current_path / name, uid, gid)


def setup(legacy_kind: str = "dangling", with_ancient_env: bool = False) -> None:
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    shutil.copytree(SRC / "compose", WORK / "compose", symlinks=True)
    shutil.copytree(SRC / "env/example", WORK / "env/example", symlinks=True)
    shutil.copytree(
        SRC / "docs/markdown/migration/by-tag/0.2.0",
        WORK / "docs/markdown/migration/by-tag/0.2.0",
        symlinks=True,
    )

    for override in (WORK / "compose/standalone").glob("*/docker-compose.override.yaml"):
        override.unlink()
    snippets_dir = WORK / "compose/snippets/default"
    if snippets_dir.exists():
        shutil.rmtree(snippets_dir)

    if OLD_ENV_PATH.exists() or OLD_ENV_PATH.is_symlink():
        OLD_ENV_PATH.unlink()
    if legacy_kind == "dangling":
        OLD_ENV_PATH.symlink_to("global_default.example.env")
    elif legacy_kind == "file":
        OLD_ENV_PATH.write_text("CUSTOM_FROM_OLD=1\n", encoding="utf-8")

    if with_ancient_env:
        code_env = WORK / "env/code_server/docker.env"
        code_env.parent.mkdir(parents=True, exist_ok=True)
        code_env.write_text("CODE_SERVER_SECRET=1\n", encoding="utf-8")
        os.chmod(code_env, 0o600)
        runner_env = WORK / "env/gitea/runner/docker.env"
        runner_env.parent.mkdir(parents=True, exist_ok=True)
        runner_env.write_text("GITEA_RUNNER_SECRET=1\n", encoding="utf-8")

    chown_tree(WORK, OWNER_UID, OWNER_GID)


def run_migration(*args: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [sys.executable, str(MAIN_SCRIPT), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        fail(
            f"迁移失败: args={args}, rc={result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def main() -> int:
    setup("dangling")
    result = run_migration()
    assert_contains(result.stdout, "ALL DONE.", "迁移正常结束")
    assert_eq(NEW_ENV_PATH.is_file(), True, "新全局 env 已创建")
    assert_eq(
        NEW_ENV_PATH.read_text(encoding="utf-8"),
        EXAMPLE_ENV_PATH.read_text(encoding="utf-8"),
        "悬空旧链接时从示例创建全局 env",
    )
    assert_eq(owner(NEW_ENV_PATH), (OWNER_UID, OWNER_GID), "新全局 env 归属项目属主")
    assert_eq(OLD_ENV_PATH.is_symlink() or OLD_ENV_PATH.exists(), False, "旧全局 env 已移除")

    new_before = NEW_ENV_PATH.read_bytes()
    second = run_migration()
    assert_contains(second.stdout, "全局 env 已位于", "二次运行幂等")
    assert_eq(NEW_ENV_PATH.read_bytes(), new_before, "二次运行文件内容不变")

    setup("file")
    run_migration()
    assert_eq(
        NEW_ENV_PATH.read_text(encoding="utf-8"),
        "CUSTOM_FROM_OLD=1\n",
        "旧全局 env 内容迁移到新路径",
    )
    assert_eq(OLD_ENV_PATH.exists() or OLD_ENV_PATH.is_symlink(), False, "旧全局 env 文件已移除")

    setup("dangling", with_ancient_env=True)
    dry = run_migration("--dry-run")
    assert_contains(dry.stdout, "[dry-run]", "dry-run 输出可识别")
    assert_eq(NEW_ENV_PATH.exists(), False, "dry-run 不创建新全局 env")
    assert_eq(OLD_ENV_PATH.is_symlink(), True, "dry-run 保留旧软链接")
    assert_eq(
        (WORK / "env/code_server/docker.env").is_file(),
        True,
        "dry-run 保留旧 env 布局",
    )
    assert_eq((WORK / "env/default/code_server").exists(), False, "dry-run 不迁移旧 env 目录")

    setup("dangling")
    NEW_ENV_PATH.parent.mkdir(parents=True)
    NEW_ENV_PATH.write_text("EXISTING_NEW=1\n", encoding="utf-8")
    os.chown(NEW_ENV_PATH.parent, OWNER_UID, OWNER_GID)
    os.chown(NEW_ENV_PATH, OWNER_UID, OWNER_GID)
    run_migration()
    assert_eq(
        NEW_ENV_PATH.read_text(encoding="utf-8"),
        "EXISTING_NEW=1\n",
        "已存在的新全局 env 不被覆盖",
    )
    assert_eq(OLD_ENV_PATH.is_symlink() or OLD_ENV_PATH.exists(), False, "已存在新 env 时清理悬空旧链接")

    setup("file", with_ancient_env=True)
    ancient = run_migration()
    assert_contains(ancient.stdout, "旧 env 迁移完成", "旧 env 布局迁移完成")
    assert_eq((WORK / "env/code_server").exists(), False, "旧 env APP 目录已移除")
    moved_code_env = WORK / "env/default/code_server/docker.env"
    assert_eq(
        moved_code_env.read_text(encoding="utf-8"),
        "CODE_SERVER_SECRET=1\n",
        "旧 env 文件迁移到 default namespace",
    )
    assert_eq(owner(moved_code_env), (OWNER_UID, OWNER_GID), "旧 env 文件属主保留")
    assert_eq(os.stat(moved_code_env).st_mode & 0o777, 0o600, "旧 env 文件权限保留")
    assert_eq(
        (WORK / "env/default/gitea/runner/docker.env").read_text(encoding="utf-8"),
        "GITEA_RUNNER_SECRET=1\n",
        "旧 env 嵌套目录一并迁移",
    )
    second = run_migration()
    assert_contains(second.stdout, "未发现无 namespace 层级的旧 env 目录", "旧 env 迁移幂等")

    print("ALL TESTS PASSED", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print(flush=True)
        raise SystemExit(130)
