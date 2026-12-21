# AutoScriptCore

让多个游戏账号共用一台机器的运行资源。AutoScriptCore 负责排队、分配槽位和安全交接，游戏插件负责判断任务、操作设备和核验结果。WebUI 与 TUI 共用同一份运行状态和配置。

[快速体验](#快速体验) · [生态项目](#生态项目) · [插件开发](SDK_V2.zh-CN.md) · [Master 与自治节点设计](docs/architecture.zh-CN.md) · [GPL-3.0-only](LICENSE)

**当前支持单机多游戏调度。** 关闭浏览器或终端不会停止后台宿主。跨机管理、断线自治和账号迁移处于设计阶段。

![AutoScriptCore 公共工作台，展示两款游戏、多个模拟账号、任务队列、资源及运行日志](docs/overview.png)

*图中为安装 ALAS 与 APAS 适配器后的模拟环境。下方快速体验使用仓库自带的果园插件。*

## 生态项目

| 项目 | 游戏 | 插件提供的能力 |
| --- | --- | --- |
| [ALAS · AzurLaneAutoScript-Headless](https://github.com/helenananaa/AzurLaneAutoScript-Headless) | 碧蓝航线 | 日用调度、出击额度、执行记录、实例状态和原生配置 |
| [APAS · AzurPromiliaAutoScript](https://github.com/helenananaa/AzurPromiliaAutoScript) | 蓝色星原 | 家园农田、库存与生产、联合规划试算、设备观测和任务配置 |

两个项目都可独立使用。接入统一队列时，请先确认客户端包含对应的 `core_plugin_v2.py` 和 `requirements-core.txt`。APAS 的 [v2 入口](https://github.com/helenananaa/AzurPromiliaAutoScript/blob/279f9c40a82cb3e9276751bb6272cf59cb3bb29f/apas/core_plugin_v2.py) 已公开。ALAS 联调使用的适配器位于 `python/alas_headless/core_plugin_v2.py`，公开的 `main` 在 `570eb74` 时尚未包含它。详见[接入与版本说明](PLUGINS.zh-CN.md)。

## 快速体验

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

## 接入游戏

- **安装与版本**　按[插件指南](PLUGINS.zh-CN.md)准备相邻的客户端仓库和共享环境。上面的果园示例使用独立环境。游戏端还需要各自的依赖与已核验的核心库。
- **选择实例**　顶部按设备、游戏和账号切换。侧栏显示当前插件的页面和任务配置。总览展示资源、任务与日志，统计页可查看完整资源列表。
- **运行与授权**　两款 v2 插件均已安装时，双击 [AutoScript-v2.cmd](AutoScript-v2.cmd) 启动模拟服务。只安装 APAS 时可运行 `.\AutoScript.cmd --demo --sdk-v2 apas --open`。实机运行前请阅读[本机操作与恢复手册](LOCAL_HOST.zh-CN.md)，先预检，再按需授权。请勿直接公开本机端口。
- **编写插件**　从[果园 v2 示例](examples/orchard_v2/plugin.py)和 [SDK v2 协议](SDK_V2.zh-CN.md)开始。插件返回配置、资源和结构化页面，公共界面负责渲染。插件在宿主进程中运行，仅安装可信代码。

## 调度架构

当前 [LocalAgent](src/autoscript_core/agent/node.py) 在一台机器上维护共享队列。只有注册到同一节点的实例才共享槽位。释放槽位前必须核验上一个会话已经退出。遇到无法确认的占用，节点会保留记录，等待核对。

[Master 与自治执行节点提案](docs/architecture.zh-CN.md) 规划了三个层级。Master 管理跨机分配和账号归属，Node 持有本地队列与设备，游戏插件执行具体任务。设计优先保证断线期间既有计划可以继续，并避免失联账号在另一台机器上重复启动。文档包含拓扑图、故障处理、重连顺序和六阶段验收条件。

## 开发与许可

- [执行库](CORE.md) · [本机宿主](autoscript_host/) · [前端来源和构建](frontend/UPSTREAM.md) · [集成测试](integration/)
- 项目按 **[GNU GPL v3.0 only](LICENSE)** 发布。来源与修改记录见[核心声明](NOTICE.md)和[宿主声明](autoscript_host/NOTICE.md)。
- 公共界面复用了 [AzurPilot](https://github.com/wess09/AzurPilot) 的部分源码。随附的 [React](autoscript_host/public/react.LICENSE)、[Lucide](autoscript_host/public/lucide.LICENSE) 和 [JetBrains Mono](autoscript_host/public/JetBrainsMono-OFL-LICENSE) 保留各自的许可声明。
