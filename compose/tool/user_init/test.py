#!/usr/bin/env python3
"""user_init 工具容器的隔离实验。

宿主仓库以只读方式挂到 /src，所有写操作都发生在容器内的 /mnt/justsave/docker。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

SRC = Path("/src")
WORK = Path("/mnt/justsave/docker")
ENTRYPOINT = WORK / "compose/tool/user_init/entrypoint.sh"
HOST_PASSWD = Path("/host/etc/passwd")
HOST_GROUP = Path("/host/etc/group")

OWNER_UID = 1001
OWNER_GID = 1001
TARGET_UID = 1100
TARGET_GID = 1200
TARGET_UID_2 = 1101
TARGET_GID_2 = 1101
FORWARD_KEYS: list[str] = []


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
    st = os.lstat(path)
    return st.st_uid, st.st_gid


def chown_tree(root: Path, uid: int, gid: int) -> None:
    os.lchown(root, uid, gid)
    for current, dirs, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in dirs + files:
            os.lchown(current_path / name, uid, gid)


def generated_files() -> list[Path]:
    paths = list((WORK / "compose/snippets/private").glob("*.yaml"))
    paths += list((WORK / "compose/standalone").glob("*/docker-compose.override.yaml"))
    return sorted(paths)


def digest_files(paths: list[Path]) -> dict[Path, str]:
    return {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def load_forward_keys() -> list[str]:
    env_py = WORK / "compose/tool/user_init/foxydock_env.py"
    result = subprocess.run(
        [sys.executable, str(env_py)],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def run_tool(
    *args: str,
    env: dict[str, str] | None = None,
    expect_success: bool = True,
) -> subprocess.CompletedProcess[str]:
    process_env = os.environ.copy()
    for key in FORWARD_KEYS:
        process_env.pop(key, None)
    if env:
        process_env.update(env)
    result = subprocess.run(
        [str(ENTRYPOINT), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=process_env,
        check=False,
    )
    if expect_success and result.returncode != 0:
        fail(
            f"entrypoint 失败: args={args}, rc={result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def setup() -> None:
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    shutil.copytree(SRC / "compose", WORK / "compose", symlinks=True)
    shutil.copytree(SRC / "env/example", WORK / "env/example", symlinks=True)

    for override in (WORK / "compose/standalone").glob("*/docker-compose.override.yaml"):
        override.unlink()
    snippets_dir = WORK / "compose/snippets/private"
    if snippets_dir.exists():
        shutil.rmtree(snippets_dir)

    legacy = WORK / "compose/global_default.env"
    if legacy.exists() or legacy.is_symlink():
        legacy.unlink()
    legacy.symlink_to("global_default.example.env")

    HOST_PASSWD.parent.mkdir(parents=True, exist_ok=True)
    HOST_PASSWD.write_text(
        "root:x:0:0:root:/root:/bin/sh\n"
        "alice:x:1100:1100:Alice:/home/alice:/bin/sh\n"
        "bob:x:1101:1101:Bob:/home/bob:/bin/sh\n",
        encoding="utf-8",
    )
    HOST_GROUP.write_text(
        "root:x:0:\n"
        "alice:x:1100:\n"
        "bob:x:1101:\n"
        "shared:x:1200:\n",
        encoding="utf-8",
    )

    secrets_dir = WORK / "volume/example/pptpd/moved_root/etc/ppp"
    secrets_dir.mkdir(parents=True)
    secret = secrets_dir / "test-secrets"
    secret.write_text("secret\n", encoding="utf-8")
    os.chmod(secret, 0o644)

    code_dir = WORK / "volume/default/code_server/moved_root/home/coder/project"
    code_dir.mkdir(parents=True)
    (code_dir / "file.txt").write_text("x\n", encoding="utf-8")

    download_dir = WORK / "volume/default/transmission/moved_root/downloads"
    download_dir.mkdir(parents=True)
    (download_dir / "file.bin").write_text("y\n", encoding="utf-8")
    outside = WORK / "outside-file.txt"
    outside.write_text("outside\n", encoding="utf-8")
    (download_dir / "outside-link").symlink_to(outside)

    chown_tree(WORK, OWNER_UID, OWNER_GID)


def main() -> int:
    setup()
    FORWARD_KEYS.extend(load_forward_keys())
    assert_eq(
        set(FORWARD_KEYS),
        {"PUID", "PGID", "SUDO_USER", "TZ"},
        "foxydock_env.py 输出透传环境变量键",
    )
    keys_result = run_tool("--print-env-keys")
    assert_eq(
        set(keys_result.stdout.split()),
        set(FORWARD_KEYS),
        "entrypoint 支持 --print-env-keys",
    )

    help_result = run_tool("--help")
    assert_contains(help_result.stdout, "usage: user_init.sh", "帮助由 py3 输出")
    assert_contains(help_result.stdout, "--reconfigure", "帮助包含 --reconfigure")
    assert_contains(help_result.stdout, "--skip-ownership", "帮助包含 --skip-ownership")
    assert_eq("--puid" in help_result.stdout, False, "帮助不再暴露 --puid")
    assert_eq("ALL DONE." in help_result.stdout, False, "帮助模式不输出工作日志")

    run_tool(env={"PUID": str(TARGET_UID), "PGID": str(TARGET_GID)})

    legacy = WORK / "compose/global_default.env"
    assert_eq(legacy.is_symlink() or legacy.exists(), False, "遗留软链接已清理")

    env_path = WORK / "env/private/global_default.env"
    env_text = env_path.read_text(encoding="utf-8")
    assert_contains(env_text, f"PUID={TARGET_UID}\n", "全局 env 写入 PUID")
    assert_contains(env_text, f"PGID={TARGET_GID}\n", "全局 env 写入 PGID")
    assert_eq("APP_UID=" in env_text or "USER_UID=" in env_text, False, "全局 env 不含非约定别名")

    snippet_path = WORK / "compose/snippets/private/identity.yaml"
    snippet_text = snippet_path.read_text(encoding="utf-8")
    assert_contains(snippet_text, "identity_user:", "共享片段包含 user 模板")
    assert_contains(snippet_text, f'user: "{TARGET_UID}:{TARGET_GID}"', "user 型身份写入模板")
    assert_contains(snippet_text, "identity_env:", "共享片段包含 env 模板")
    assert_contains(snippet_text, f'PUID: "{TARGET_UID}"', "env 型身份写入 PUID")
    assert_contains(snippet_text, f'PGID: "{TARGET_GID}"', "env 型身份写入 PGID")
    assert_eq("USER_UID" in snippet_text or "USER_GID" in snippet_text, False, "共享片段不含 USER_UID/USER_GID")
    assert_eq(
        sorted(path.name for path in (WORK / "compose/snippets/private").glob("*.yaml")),
        ["identity.yaml"],
        "仅保留共享身份片段",
    )

    override = WORK / "compose/standalone/clash/docker-compose.override.yaml"
    override_text = override.read_text(encoding="utf-8")
    assert_contains(override_text, "    extends:", "override 使用 extends")
    assert_contains(override_text, "file: ../../snippets/private/identity.yaml", "override 引用共享片段")
    assert_contains(override_text, "service: identity_user", "override 引用 user 模板")
    gitea_override = WORK / "compose/standalone/gitea/docker-compose.override.yaml"
    assert_contains(
        gitea_override.read_text(encoding="utf-8"),
        "service: identity_env",
        "gitea override 引用 env 模板",
    )
    assert_eq(
        (WORK / "compose/standalone/ttyd/docker-compose.override.yaml").exists(),
        False,
        "ttyd 保持豁免",
    )

    assert_eq(owner(env_path), (OWNER_UID, OWNER_GID), "全局 env 归还项目属主")
    assert_eq(owner(snippet_path), (OWNER_UID, OWNER_GID), "snippet 归还项目属主")
    assert_eq(owner(override), (OWNER_UID, OWNER_GID), "override 归还项目属主")

    code_file = WORK / "volume/default/code_server/moved_root/home/coder/project/file.txt"
    assert_eq(owner(code_file), (TARGET_UID, TARGET_GID), "卷文件跟随统一身份")
    download_dir = WORK / "volume/default/transmission/moved_root/downloads"
    assert_eq(owner(download_dir / "file.bin"), (TARGET_UID, TARGET_GID), "下载文件跟随统一身份")
    assert_eq(owner(download_dir / "outside-link"), (TARGET_UID, TARGET_GID), "软链接自身跟随统一身份")
    assert_eq(owner(WORK / "outside-file.txt"), (OWNER_UID, OWNER_GID), "软链接目标不被修改")

    secret = WORK / "volume/example/pptpd/moved_root/etc/ppp/test-secrets"
    assert_eq(stat.S_IMODE(os.stat(secret).st_mode), 0o600, "pptpd secrets 权限收紧")
    assert_eq(
        any((WORK / "compose/tool/user_init").glob("__pycache__")),
        False,
        "仓库内不产生 __pycache__",
    )
    assert_eq(
        Path("/root/.cache/foxydock/user_init").exists(),
        False,
        "未生成字节码缓存",
    )

    snapshot = digest_files(generated_files())
    second = run_tool()
    assert_contains(second.stdout, "身份投影文件已是最新", "二次运行幂等")
    assert_eq(digest_files(generated_files()), snapshot, "二次运行生成内容不变")

    caddy_dir = WORK / "volume/default/clash/moved_root/config/caddy"
    caddy_dir.mkdir(parents=True)
    keep = caddy_dir / "keep.txt"
    keep.write_text("keep\n", encoding="utf-8")
    os.chown(caddy_dir, OWNER_UID, OWNER_GID)
    os.chown(keep, OWNER_UID, OWNER_GID)

    third = run_tool(
        "--reconfigure",
        "--skip-ownership",
        env={
            "PUID": str(TARGET_UID_2),
            "PGID": str(TARGET_GID_2),
        },
    )
    assert_contains(third.stdout, "已跳过卷属主修正", "--skip-ownership 生效")
    assert_eq(owner(keep), (OWNER_UID, OWNER_GID), "--skip-ownership 不改卷属主")
    assert_contains(
        (WORK / "env/private/global_default.env").read_text(encoding="utf-8"),
        f"PUID={TARGET_UID_2}\n",
        "--reconfigure 更新 PUID",
    )

    bad = run_tool(
        "--reconfigure",
        env={"PUID": "999999", "PGID": str(TARGET_GID)},
        expect_success=False,
    )
    assert_eq(bad.returncode != 0, True, "非法 PUID 非零退出")

    print("ALL TESTS PASSED", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print(flush=True)
        raise SystemExit(130)
