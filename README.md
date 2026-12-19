# foxydock

高度可复用的 docker 配置，开源出来方便大家抄作业，同时制定虚空标准。

## WIP

⚠️⚠️⚠️

> WIP 即 "Work In Progress" 的首字母缩写。  
> 目前项目依然处于不稳定状态，路径结构即将发生重大调整。  
> 当前项目仅供参考，一键脚本是不可用的（borken），敬请期待新版本发布

### 计划内容

* [x] volume 目录结构加个 namespace 层级
* [ ] NGINX 的 "jquery-like" snippets 重命名
* [ ] 尝试使用 traefik 之类的根据取代现有 NGINX 部分套件
* [ ] 上线 foxydock WebUI
* [ ] 新版迁移助手及文档

## 重大破坏性更新

* 2025年3月31日 提交 HASH `b3825b27a720db408a1d681619424a7a8ef0788b` 为最后一版，以 `/media` 为默认持久化目录。
  * 迁移帮助文档见 [step.md](./docs/markdown/migration/by-commit-sha1/980d68c01d8fc2d18333d6aa97c86515e84629ca/step.md)

## Quick Start

* 首次使用需要运行一次 `./compose/user_init.sh`，按提示选择统一运行身份；脚本会准备好后续可修改的 `./env/default/global.env`、共享身份片段 `./compose/snippets/default/identity.yaml` 以及身份相关 APP 的 `docker-compose.override.yaml`，并修正相关卷目录属主。
* 需要重新选择身份时运行 `./compose/user_init.sh --reconfigure`；非交互环境可导出 `PUID`、`PGID` 跳过选择。
* 配合 `./compose/standalone` 各个 APP 目录里的 `README.MD` 使用。  
  （注意，这些 `README.MD` 不一定是最新的，不一定跟得上官方发布的新版本。如有过时内容，欢迎提交 PR 修正）

## 说明与约定

### 根目录与命名规则

* 所有 docker APP 相关的配置文件和持久化数据都应位于 `/mnt/justsave/docker` 目录之下，后文相对路径均以该目录为根目录。
* 目录名只使用小写字母、数字、下划线，不得包含中横线或其它特殊符号。
* APP 专属目录名必须与 APP 名称一致，所有 APP 专属的配置都必须放入各自的专属目录。
* `example`、`default`、`private` 是保留的通用命名空间名，不能用作 APP 名称。

### 通用命名空间

在需要按用途分类的位置，目录按「命名空间/APP」或「命名空间」组织；多 namespace 目录除 `example` 外均由 Git 忽略。

| 命名空间 | 用途 | Git |
|---|---|---|
| `example` | 可公开的示例、模板，不含真实密钥和运行状态 | 跟踪 |
| `default` | 多 namespace 设计下的默认 namespace，实际内容按 APP 组织（如 `env/default/<app>`、`volume/default/<app>`） | 忽略 |
| `private` | 仅用于单一 namespace 场景的私有配置区，不承载 `<app>` 分层 | 忽略 |

实际目录划分：

```mermaid
---
config:
  treeView:
    showIcons: true
---
treeView-beta
    compose/
        standalone/<app>/ ## 各 APP 的独立 compose
        all_in_one/ ## 生产聚合 compose
        snippets/
            example/ ## 公开示例片段
            default/ ## 默认命名空间片段（忽略）
        tool/ ## 维护工具与工具容器
        build_resource/ ## 公共构建资源
    env/
        example/ ## 公开示例环境变量（如 global.env）
        default/ ## 默认命名空间（忽略）
            global.env ## 跨 APP 共享的全局 env
            <app>/ ## APP 专属私有 env
    volume/
        example/<app>/ ## 公开示例数据/模板
        default/<app>/ ## APP 运行期持久化数据（忽略）
```

### 各目录职责

* `./compose/standalone/<app>/`：只存放该 APP 的 compose 配置；可以直接进入目录执行 `docker compose up -d`。
* `./compose/all_in_one/`：生产聚合配置，用于统一拉起已投产 APP 并管理启动顺序。
* `./compose/snippets/<namespace>/`：跨 APP 共享的 compose 片段；`example` 是公开示例片段，`default` 是默认命名空间片段，留给用户自定义和覆盖，Git 忽略。
* `./compose/tool/`：维护工具，包含容器化脚本的 compose 定义与测试用例。
* `./compose/build_resource/`：公共构建资源。
* `./compose` 中可被 Git 跟踪的文件不得包含敏感信息；`docker-compose.yaml` 推荐通过 `extends`/`include` 引用可公开模板或 `./compose/snippets/default` 中的片段。
* `./compose/standalone/<app>/` 下的 `*default*.env` 是项目维护的默认 env，不应自行修改。
* `./env/example/`：公开示例环境变量，由 Git 跟踪，例如 `global.env`。
* `./env/default/`：默认命名空间的实际环境变量目录，被 Git 忽略；`global.env` 以 `./env/example/global.env` 为模板，可按需修改，统一身份区块由项目维护；`<app>/` 下存放该 APP 专属的私有 env，与 `./volume/default/<app>/` 同构。
* `./volume/example/<app>/`：公开示例数据与配置模板，由 Git 跟踪。
* `./volume/default/<app>/`：APP 运行期持久化数据，被 Git 忽略。

### 统一运行身份

所有容器共用同一个普通用户 UID/GID；该身份从宿主机现有普通用户/组中选择并应用到容器配置。

* 默认值为 `1000:1000`；实际值保存在 `./env/default/global.env` 的 `PUID`、`PGID` 中。
* 直接声明 `user:` 字段的服务，通过 `docker-compose.override.yaml` 里的 `extends` 与 `./compose/snippets/default/identity.yaml` 覆盖；其余身份相关服务统一注入 `PUID`、`PGID`。
* gitea 通过入口脚本将 `PUID`/`PGID` 映射为镜像内部使用的 `USER_UID`/`USER_GID`；ttyd 使用独立身份（PUID/PGID=33），不参与统一覆盖。

### WebAPP 端口号分配

Web APP 端口号固定。需要添加请开 Pull Request。

| 端口号 | 用途 |
|:-:|:-|
|28000|`reserved`|
|28001|clash web API|
|28002|clash web UI|
|28003~28008|`reserved`|
|28009|phpMyAdmin|
|28010|XFL的个人简历 Web APP|
|28011|Jenkins|
|28012|qBittorrent Web UI|
|28013|GitLab|
|28014|Gitea|
|28015|Headscale Web API|
|28016|Headscale ADMIN Web UI|
|28017|wg-easy|
|28018|HertzBeat|
|28019|Portainer|
|28020|Netmaker dashboard Web UI|
|28021|Netmaker Web API|
|28022|Netmaker broker|
|28023~28029|`reserved`|
|28030|Netmaker dashboard Web UI|
|28031|Netmaker Web API|
|28032|Netmaker broker|
|28033~28039|`reserved`|
|28040|Glances Web UI|
|28041|Netdata Web UI|
|28042|code-server|
|28043|BitComet WebVNC|
|28044|n.eko|
|28045|libreoffice|
|28046|mayfly-go|
|28047|kodbox|
|28048|PeerBanHelper|
|28049|frigate|
|28050|BitComet WebAPI|
|28051|v2raya|
|28052|jfrog Artifactory|
|28053|jfrog Router|
|28054~28099|`reserved`|

## Docker Tag 指定情况 （不含强依赖镜像）

* 所谓“强依赖”，指的是某些 APP 官方指定的版本，但不服务于全局环境使用的其它镜像。  

| 镜像名 | tag |
|-:|:-|
|`neilpang/acme.sh`|`latest`|
|`busybox`|`latest`|
|`metacubex/mihomo`|`v1.19.15`|
|`ghcr.io/metacubex/metacubexd`|`latest`|
|`codercom/code-server`|`latest`|
|`ghcr.io/curl/curl-container/curl`|`master`|
|`jeessy/ddns-go`|`latest`|
|`debian`|`bookworm`|
|`ghcr.io/blakeblackshear/frigate`|`stable`|
|`gitea/gitea`|`1.22`|
|`yrzr/gitlab-ce-arm64v8`|`16.10.1-ce.0`|
|`nicolargo/glances`|`latest-full`|
|`headscale/headscale`|`0.23.0`|
|`ifargle/headscale-webui`|`latest`|
|`tailscale/tailscale`|`latest`|
|`apache/hertzbeat`|`latest`|
|`purplei2p/i2pd`|`latest`|
|`linuxserver/libreoffice`|`latest`|
|`jenkins/jenkins`|`lts-jdk17`|
|`kodcloud/kodbox`|`latest`|
|`mariadb`|`11`|
|`https://gitee.com/dromara/mayfly-go.git`|`v1.8.8`|
|`irinesistiana/mosdns`|`v5.3.1`|
|`m1k1o/neko`|`chromium`|
|`netdata/netdata`|`latest`|
|`gravitl/netclient`|`v0.25.0`|
|`gravitl/netmaker`|`v0.25.0`|
|`gravitl/netmaker-ui`|`v0.25.0`|
|`eclipse-mosquitto`|`2.0.15-openssl`|
|`nginx`|`latest`|
|`ghostchu/peerbanhelper`|`latest`|
|`php`|`7.4-fpm-bullseye`|
|`phpmyadmin`|`latest`|
|`portainer/portainer-ce`|`latest`|
|`ghcr.io/heyputer/puter`|`sha-ec31007`|
|`linuxserver/qbittorrent`|`latest`|
|`redroid/redroid`|`13.0.0-latest`|
|`linuxserver/transmission`|`latest`|
|`tsl0922/ttyd`|`alpine`|
|`ubuntu`|`24.04`|
|`mzz2017/v2raya`|`latest`|
|`watchtower`|`latest`|
|`ghcr.io/wg-easy/wg-easy`|`latest`|
|`neilpang/wgcf-docker`|`latest`|
|`curriculum-vitae-web-server`|NULL|
|`teddysun/xray`|`latest`|
|`wxhere/bitcomet`|`latest`|
