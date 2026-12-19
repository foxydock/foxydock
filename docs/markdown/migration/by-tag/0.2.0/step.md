# 步骤

1. 拉取 0.2.0 版本代码。
2. 运行迁移脚本，将全局 env 迁移到 `env/default/global.env`，并将没有 namespace 层级的 `env/<app>/` 迁移到 `env/default/<app>/`：

   ```bash
   ./docs/markdown/migration/by-tag/0.2.0/migrate.sh
   ```

   可先加 `--dry-run` 查看将要执行的操作。
3. 运行统一身份初始化脚本，选择统一运行身份并生成身份配置：

   ```bash
   ./compose/user_init.sh
   ```
4. 重新创建需要更新的容器。
