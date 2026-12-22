# AutoScriptCore

AutoScriptCore 是一个多游戏、多账号调度框架。你可以在同一个工作台里管理节点、设备、游戏和账号，查看各节点的队列与日志。游戏可以直接复用公共界面，也可以交付自己的前端和计算服务。

[快速体验](#快速体验) · [双节点演示](#双节点演示) · [生态项目](#生态项目) · [应用开发](SDK_V3.zh-CN.md) · [架构设计](docs/architecture.zh-CN.md) · [GPL-3.0-only](LICENSE)

**主控断线后，执行节点仍可继续已授权的计划。** 集群模式下，Master 分配账号和容量，Node 在本地运行队列并持有设备锁。重连后，节点补传保留的事件。失联期间账号仍归原节点，其他节点不会自动接管。

![AutoScriptCore 公共工作台，展示两款游戏、多个模拟账号、任务队列、资源及运行日志](docs/overview.png)

*图中为安装 ALAS 与 APAS 适配器后的模拟环境。下方快速体验使用仓库自带的果园插件。*

## 生态项目

| 项目 | 游戏 | 插件提供的能力 |
| --- | --- | --- |
| [ALAS · AzurLaneAutoScript-Headless](https://github.com/helenananaa/AzurLaneAutoScript-Headless) | 碧蓝航线 | 日用调度、出击额度、执行记录、实例状态和原生配置 |
| [APAS · AzurPromiliaAutoScript](https://github.com/helenananaa/AzurPromiliaAutoScript) | 蓝色星原 | 家园农田、库存与生产、联合规划试算、设备观测和任务配置 |

两个项目都可独立使用。接入统一队列时，请先确认客户端包含对应的 `core_plugin_v2.py` 和 `requirements-core.txt`。APAS 的 [v2 入口](https://github.com/helenananaa/AzurPromiliaAutoScript/blob/279f9c40a82cb3e9276751bb6272cf59cb3bb29f/apas/core_plugin_v2.py) 已公开。ALAS 联调使用的适配器位于 `python/alas_headless/core_plugin_v2.py`，公开的 `main` 在 `570eb74` 时尚未包含它。详见[接入与版本说明](PLUGINS.zh-CN.md)。

## 快速体验

| 想体验什么 | 启动方式 | 工作台 |
| --- | --- | --- |
| 单机管理、配置与试算 | 按下方步骤启动内置果园插件 | [单机工作台](http://127.0.0.1:25570/) |
| 在 Windows 上分开运行主控和执行端 | [单机双进程](#单机双进程)，需要 OpenSSL | [主控工作台](http://127.0.0.1:25670/) |
| 在 Windows 与 WSL2 之间迁移模拟账号 | [双节点演示](#双节点演示)，需要 WSL2 和 OpenSSL | [节点与设备](http://127.0.0.1:25670/#windows.farm/devices) |

后两种模式共用默认端口，请分开运行。

### 单机果园

只需本仓库、Git 和 [uv](https://github.com/astral-sh/uv)。以下命令适用于 Windows PowerShell，在仓库内创建独立的 Python 3.11 环境。首次安装需要下载依赖。演示不需要游戏账号、模拟器或 Node.js。

```powershell
git clone https://github.com/helenananaa/AutoScriptCore.git
cd AutoScriptCore
uv venv --python 3.11 .venv
$python = ".\.venv\Scripts\python.exe"
uv pip install --python $python -r requirements-host.txt .
& $python -m autoscript_host plugins --plugins-dir .venv/demo-plugins install examples/orchard_v2
& $python -m autoscript_host plugins --plugins-dir .venv/demo-plugins enable orchard2
& $python -m autoscript_host --plugins-dir .venv/demo-plugins --demo --open
```

打开[本机工作台](http://127.0.0.1:25570/)，选择“果园巡检”，将预计采摘数改为 7，点击“试算草稿”。应看到剩余 2 颗。关闭试算后，修改仍在草稿中。只有确认保存才会更新本次演示的配置。

同一终端再次启动时，直接运行最后一行。新开终端时，先在仓库根目录重新定义 `$python`。在另一个终端运行 `.\.venv\Scripts\python.exe -m autoscript_host --tui` 可连接同一服务。用 Ctrl+C 停止后台宿主。

### 双节点演示

先完成上面的 Windows Python 环境安装。默认使用 Ubuntu-22.04 WSL2，需启用 systemd 用户服务和 localhost 转发，且 WSL 的 `/usr/bin/python3` 能导入 FastAPI 和 Uvicorn。两端都需要 OpenSSL。详见[环境与部署手册](docs/cluster.zh-CN.md)。

在仓库根目录运行 `.\AutoScript-Cluster.cmd`，启动器会在 WSL2 中运行 Master 和一个 Node，在 Windows 中运行另一个 Node。每个节点有一个槽位。演示使用模拟账号，无需安装游戏，也不会注册 Windows 系统服务。

1. 打开[节点与设备](http://127.0.0.1:25670/#windows.farm/devices)，确认 `windows` 和 `wsl` 都在线。
2. 在持有果园账号的节点上点击迁移。源节点确认会话退出后，目标节点获得执行权并保持暂停。核对设置后，点击加入队列。迁移只转交执行权，登录态、存档和本地配置留在原机。
3. 在 PowerShell 中依次执行下面的命令，观察主控恢复后节点的状态和事件记录。

```powershell
.\AutoScript-Cluster.cmd --stop-master  # 工作台暂时不可用，两个节点继续运行
.\AutoScript-Cluster.cmd                # 重启主控，复用已有身份和计划
.\AutoScript-Cluster.cmd --stop         # 查看结果后，停止整个演示
```

## 自定义游戏应用

| 方式 | 游戏开发者提供 | Core 提供 |
| --- | --- | --- |
| [SDK v2 声明式页面](SDK_V2.zh-CN.md) | 配置、资源、任务和结构化页面 | 整套 WebUI 与 TUI |
| [SDK v3.1 组件模式](SDK_V3.zh-CN.md) | 自定义 HTML 应用和交互逻辑 | 公共侧栏、主题和可选基础组件 |
| [SDK v3.1 自定义模式](SDK_V3.zh-CN.md) | 整个游戏工作区，包括内部导航、布局和样式 | 全局切换栏、应用通信和队列管理 |

**SDK v3.1** 支持直接安装 Vue、React 等框架的[静态构建目录](SDK_V3.zh-CN.md#静态资源目录)。Vite 项目设置 `base: './'`，插件清单设置 `frontend.root` 指向构建产物。脚本、字体、头像和地图分块可按需加载，宿主按版本缓存。原有 v3.0 单文件应用仍可使用。

每个执行端默认同时运行 4 个计算作业，每实例 1 个，另有 64 个等待位置。可以在插件注册表目录的 [compute.json](SDK_V3.zh-CN.md#计算并发和等待队列) 调整并发和排队上限。试试[果园规划示例](examples/orchard_v3)，排除几块地，调整工时，计算可采摘的最大重量。这个计算不会启动游戏或占用游戏槽位。

在上面的 Windows 虚拟环境准备好后，停止单机演示，首次运行以下命令。再次启动只需执行最后一行。

```powershell
& .\.venv\Scripts\python.exe -m autoscript_host plugins --plugins-dir .venv/apps install examples/orchard_v3
& .\.venv\Scripts\python.exe -m autoscript_host plugins --plugins-dir .venv/apps enable orchard3
& .\.venv\Scripts\python.exe -m autoscript_host --plugins-dir .venv/apps --demo --open
```

如果同时装了其他插件，切换到“果园规划”即可。已有的 ALAS 和 APAS 可以用 [v2 适配器复用入口](SDK_V3.zh-CN.md#复用现有适配器)逐步接入，两个游戏的专属前端由各自仓库提供。

## 接入游戏

- **安装与版本**　按[插件指南](PLUGINS.zh-CN.md)准备相邻的客户端仓库和共享环境。上面的果园示例使用独立环境。游戏端还需要各自的依赖与已核验的核心库。
- **选择实例**　顶部按设备、游戏和账号切换。侧栏显示当前插件的页面和任务配置。总览展示资源、任务与日志，统计页可查看完整资源列表。
- **运行与授权**　两款 v2 插件均已安装时，双击 [AutoScript-v2.cmd](AutoScript-v2.cmd) 启动模拟服务。只安装 APAS 时可运行 `.\AutoScript.cmd --demo --sdk-v2 apas --open`。实机运行前请阅读[本机操作与恢复手册](LOCAL_HOST.zh-CN.md)，先预检，再按需授权。请勿直接公开本机端口。
- **编写插件**　从[果园 v2 示例](examples/orchard_v2/plugin.py)或 [v3.1 应用协议](SDK_V3.zh-CN.md)开始。调度适配器在宿主或执行节点内运行。v3 前端在沙箱中加载，计算进程使用当前系统账号的权限。仅安装可信代码。

## 调度架构

单机模式的 [LocalAgent](src/autoscript_core/agent/node.py) 在一台机器上维护共享队列。只有注册到同一节点的实例才共享槽位。释放槽位前必须核验上一个会话已经退出。遇到无法确认的占用，节点会保留记录，等待核对。

集群模式中，[Node](autoscript_host/cluster/agent.py) 主动通过双向 TLS 连接 [Master](autoscript_host/cluster/master.py)。用户在工作台发出暂停请求后，如果节点离线，主控会保留待送达的请求。只有节点确认会话已退出，才能确认暂停。紧急情况下，可在执行机上[直接暂停节点](docs/cluster.zh-CN.md#故障与操作语义)。

### 单机双进程

准备好上面的 Python 环境和 OpenSSL 后，可以在仓库根目录启动果园双进程演示。打开 [Master 工作台](http://127.0.0.1:25670/)，退出 Master 后再独立停止 Node。

```powershell
$root = Join-Path $env:LOCALAPPDATA "AutoScript\standalone"
& $python -m autoscript_host.cluster standalone --home $root
# Ctrl+C 只停止 Master
& $python -m autoscript_host.cluster stop --home "$root\node"
```

### 部署与验证范围

| 阶段 | 已实现 | 验证情况 |
| --- | --- | --- |
| P1–P3 | 进程拆分、证书配对、计划持久化、命令去重与事件补传 | [协议测试](integration/test_cluster.py)和[故障演练](integration/cluster_wsl.py)覆盖主控中断、节点重启和重连 |
| P4–P5 | 多节点工作台、远程配置、容量限制和账号交接 | [浏览器测试](integration/cluster_browser.py)覆盖工作台交互，已在 Windows 与 WSL2 间迁移模拟果园账号 |
| P6 | [systemd 模板](deploy/autoscript@.service)与 [Windows 服务安装脚本](deploy/install-service.ps1) | 已验证 WSL 用户服务故障重启，以及 Windows 服务宿主编译和配置检查 |

Windows 和 WSL2 共用一台物理机。当前尚未验证两台独立物理机之间的真实账号迁移、Windows 服务注册或整机重启恢复。部署前请阅读[服务部署步骤](docs/cluster.zh-CN.md#服务部署)和[架构验收说明](docs/architecture.zh-CN.md)。

## 开发与许可

- [执行库](CORE.md) · [本机宿主](autoscript_host/) · [前端来源和构建](frontend/UPSTREAM.md) · [集成测试](integration/)
- 项目按 **[GNU GPL v3.0 only](LICENSE)** 发布。来源与修改记录见[核心声明](NOTICE.md)和[宿主声明](autoscript_host/NOTICE.md)。
- 公共界面复用了 [AzurPilot](https://github.com/wess09/AzurPilot) 的部分源码。随附的 [React](autoscript_host/public/react.LICENSE)、[Lucide](autoscript_host/public/lucide.LICENSE) 和 [JetBrains Mono](autoscript_host/public/JetBrainsMono-OFL-LICENSE) 保留各自的许可声明。
