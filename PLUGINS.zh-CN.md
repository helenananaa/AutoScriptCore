# AutoScript 插件使用与开发

复用公共页面可选 [SDK 2.0.0](SDK_V2.zh-CN.md) 和 [v2 示例](examples/orchard_v2/plugin.py)。自定义游戏界面、计算方法或后台服务请看 [SDK v3.1 应用协议](SDK_V3.zh-CN.md) 和 [v3 单文件示例](examples/orchard_v3)。下文保留默认 v1 入口及兼容说明。

v3.1 保留清单中的 `"api": 3`。前端可以通过 [frontend.root](SDK_V3.zh-CN.md#静态资源目录) 指定 Vue 或 React 的构建目录。运行方通过 [compute.json](SDK_V3.zh-CN.md#计算并发和等待队列) 设置本机计算并发和等待容量，这份配置不随插件发布。

## 本地安装

建议在专用父目录内放置 AutoScriptCore 与所需游戏仓库，避免覆盖其他开发环境。Windows 使用 PowerShell 7、Python 3.11 和 uv。项目脚本创建父目录的专用 `.venv`，安装公共控制台依赖，校验所选客户端固定的离线核心库。公共前端随宿主提供，不需要 Node.js。

| 客户端仓库 | v2 联调版本 | v2 入口 |
| --- | --- | --- |
| [AzurLaneAutoScript-Headless](https://github.com/helenananaa/AzurLaneAutoScript-Headless) | 本地 `44dd9f3`，公开 `main` 的 `570eb74` 尚未包含入口 | `python/alas_headless/core_plugin_v2.py` |
| [AzurPromiliaAutoScript](https://github.com/helenananaa/AzurPromiliaAutoScript) | [`279f9c4`](https://github.com/helenananaa/AzurPromiliaAutoScript/commit/279f9c40a82cb3e9276751bb6272cf59cb3bb29f) | `apas/core_plugin_v2.py` |

### 仅安装 APAS

在新的专用工作目录内执行以下命令。先从本仓库构建 wheel，安装脚本会核对客户端要求的哈希。若哈希不同，核对客户端要求的 Core 版本，不要跳过校验。

```powershell
git clone https://github.com/helenananaa/AutoScriptCore.git
git clone https://github.com/helenananaa/AzurPromiliaAutoScript.git
cd AutoScriptCore
uv build --wheel --out-dir dist
pwsh -File tools/setup-local.ps1 -Games apas
.\AutoScript.cmd --demo --sdk-v2 apas --open
```

### 其他安装方式

在 AutoScriptCore 目录按需运行一种安装方式。双游戏默认使用 `pwsh -File tools/setup-local.ps1`。只安装一个游戏可加 `-Games alas` 或 `-Games apas`。只使用本地扩展可加 `-Games none`。如需原游戏的专属网页，加 `-NativeWeb` 并安装 Node.js 22.12 以上。已有环境可在忽略提交的 `AutoScript.python.local` 中用一行指定专用 Python 的绝对路径。

## 插件管理

双击 AutoScript.cmd 或执行下面的演示命令。需要网页切换已安装插件时才传入 `--manage-plugins`。保持后台运行，在另一个窗口启动终端。

```powershell
.\AutoScript.cmd --demo --manage-plugins --open
.\AutoScript-TUI.cmd
```

点击“插件管理”查看版本、接口版本、当前加载状态和计划状态。**启停需在服务重启后生效**，避免中断占用槽位的会话。请在原窗口按 Ctrl+C 并等到退出再重启。实机节点引用缺少或禁用的插件时会拒绝启动，请核对原节点的配置和占用记录。终端在总览按 Enter 进入公共工作台，按 E 打开配置，Ctrl+S 后按 Y 确认。按 N 可选择进入专属终端。

下面是示例插件的完整生命周期。注册只在本机命令行进行。安装后的初始状态为禁用。不要在实机环境加载未经审查的代码。

```powershell
.\AutoScript.cmd plugins list
.\AutoScript.cmd plugins install .\examples\orchard
.\AutoScript.cmd plugins enable orchard
.\AutoScript.cmd --demo --open
# 停止上面的服务后再禁用示例
.\AutoScript.cmd plugins disable orchard
```

默认注册表位于 `%LOCALAPPDATA%\AutoScript\plugins`。可通过 `plugins --plugins-dir <目录> list` 指定另一份，服务启动时也要传入 `--plugins-dir <目录>`。安装不会执行入口，也不会自动安装依赖。外部插件为可信本地 Python 代码，载入后具有当前用户的权限，没有沙箱。SHA-256 只校验安装时保存的副本，不能证明作者身份。同名安装拒绝覆盖。v1 没有在线商店、自动升级、卸载或热替换。

## 编写插件

从 [示例](examples/orchard/) 开始。插件目录的安装输入为 `plugin.json` 和一个 UTF-8 `plugin.py`，每个文件不超过 256 KiB。额外依赖须预先装入宿主环境。清单包含四个必填字段。

```json
{"id":"orchard","name":"果园演示","version":"1.0.0","api":1}
```

ID 以小写英文字母开头，长度 2–32，只能含小写英文字母、数字、下划线和连字符。保留 api、plugins、assets 和 all。版本采用 x.y.z。兼容性按清单的 api 和入口的 version_api 严格匹配，宿主支持 1 和 2。此处示例为 v1。安装时检查清单与脚本语法，加载时复核入口类型、插件 ID 和协议版本。

入口导出 [GamePlugin](autoscript_host/sdk.py) 实例 `plugin`。普通游戏不需要写 HTML、JS 或 Textual 组件。

| 接口 | 约定 |
| --- | --- |
| `demo(clock)` | 返回模拟的 (Profile, GameDriver) 列表。实例 ID 在整个节点中唯一，Profile.game 要等于插件 ID。不得访问设备。 |
| `validate(args, profiles)` | 本机节点预检时核对插件所有实例的启动条件和授权。 |
| `factory(args)` | 返回 (profile, options) 到驱动的工厂。不提供时无法接入托管节点。启动游戏只能在驱动取得槽位后进行。 |
| `bind(node, keys, views, demo, settings)` | 按 keys 顺序返回 Group，每个实例对应一个 Console。观测模式 node 为空。 |
| `Console.read()` | 输出允许展示的 note、metrics、tasks、logs、history、tiles、sections。字段示例见果园插件。不得携带凭据、私有路径或设备标识。 |
| `Console.settings()` | 返回 revision、writable、note 和 panels，按任务、分组、字段组织。 |
| `Console.save(revision, changes)` | 在插件自己的锁内重验版本、权限和整批变更，成功后更新版本并返回提示。可用 Settings 类保存会话内配置。 |
| `Group.native_server`、`GamePlugin.terminal` | 可选专属入口，现有两款游戏保留兼容页面。 |

字段支持 checkbox、select、integer、text。select 使用字符串键与标题的二元组，integer 需提供 min、max，text 的 maxLength 默认 256。只读字段不生成编辑控件。一次保存上限为 32 项，服务端拒绝重复路径、越界、类型不符、旧版本或未经确认的变更。不同插件自行决定设置是否持久化。

ALAS 的原生调度器保留任务、预算和控制权，托管设置须暂停后才可编辑。APAS 使用家园快照与检查计划，统一入口的种地只预演。网页不能授权管理模拟器，也不能安装可执行代码。

## SDK v2 双游戏验收

在已装好两个客户端和宿主测试依赖的环境中设置 `ASC_UI_V2=1`。该开关只启用可选的集成测试。测试用本地模拟实例和临时注册表，要求两个游戏的 v2 模块均可导入。已联调 ALAS `44dd9f3` 与 APAS `279f9c4`。

- [工作台测试](integration/test_workspace.py) 覆盖终端试算、失败后保留修改、观测权限、双游戏及单边 v2 加载。
- [托管混跑](integration/test_live_contract.py) 用模拟驱动验证单槽交接、双槽并发和释放。运行时要让 ALAS 的 tests 包优先于 APAS 的同名包。
- [浏览器回归](integration/browser.py) 同时检查 v1 和双游戏 v2，包含已构建的旧版原生页。需要既有的 ALAS Web 测试依赖及 Chrome。设置 PREVIEW 可指定截图目录。

## 验证

安装时加 `-TestDependencies`。核心测试和宿主测试用项目 Python 运行，Windows 上按本机约定使用独立临时目录。浏览器联调还需要两个可选原生前端和 Chrome。

```powershell
$py = '..\.venv\Scripts\python.exe'
$env:PYTHONPATH = "$PWD;..\AzurLaneAutoScript-Headless;..\AzurLaneAutoScript-Headless\python"
& $py "$HOME\.codex\run-pytest.py" -q -p no:cacheprovider tests integration/test_host.py integration/test_plugins.py integration/test_live_contract.py
```

[浏览器检查](integration/browser.py) 在两个临时端口上测试混合队列与只含果园的节点。[客户端回归](tools/verify_clients.py) 在临时副本上验证离线 wheel 与迁移前状态。所有这些验证都不代表实机长期轮换已完成。
