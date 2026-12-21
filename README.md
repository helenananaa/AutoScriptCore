# AutoScriptCore

本机多游戏自动化框架。宿主管理一个共享队列，WebUI 和 TUI 共用实例、任务配置、日志和运行记录。游戏插件实现驱动、任务逻辑和展示数据。SDK v2 使用公共工作台，v1 保留兼容入口。

## 试用

配套环境已就绪时，双击 [AutoScript.cmd](AutoScript.cmd) 启动本机模拟服务。浏览器访问 [本机总览](http://127.0.0.1:25570/)，在顶部按设备、游戏和账号切换工作区。[AutoScript-TUI.cmd](AutoScript-TUI.cmd) 连接同一服务。未指定实机模式时，内置演示不启动游戏或访问设备。

- [AzurPilot 组件来源与构建](frontend/UPSTREAM.md) 记录直接复用的源码、适配范围与许可证。
- [宿主插件 SDK v2.0.0](SDK_V2.zh-CN.md) 定义工作台、组件、试算和权限，附[独立验收脚本](tools/test-plugin-v2.ps1)。
- [安装和编写插件](PLUGINS.zh-CN.md) 介绍游戏接入、配置协议和启停方式。
- [本机操作手册](LOCAL_HOST.zh-CN.md) 介绍观测、预检、托管授权和异常恢复。
- [果园示例](examples/orchard/plugin.py) 只提供 Python 和清单，可以独立试用。
- [底层库说明](CORE.md) 保留 v0.1.0 wheel 的提取、兼容性与迁移记录。当前宿主集成进度以本文和操作手册为准。

## 分层

| 模块 | 职责 |
| --- | --- |
| [autoscript_core](src/autoscript_core/) | 无第三方依赖的执行库，管理容量、优先级、交接、锁和状态恢复 |
| [autoscript_host](autoscript_host/) | 可选应用，加载插件并提供本机 API、公共网页和终端 |
| 游戏仓库 | 原生调度、账号核验、设备生命周期、任务结果和设置校验 |
| 本地扩展 | 通过 [API v1](autoscript_host/sdk.py) 接入，可复用全部公共界面 |

两个项目的独立入口仍可使用。只有在同一宿主注册的实例才共享槽位。实机操作依然受各游戏的原生授权和安全检查约束。混合队列的自动化测试使用模拟设备。

源代码和授权说明见 [LICENSE](LICENSE)、[核心来源](NOTICE.md) 和 [宿主来源](autoscript_host/NOTICE.md)。
