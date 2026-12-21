# AutoScript 本机控制台

一个本机服务管理 ALAS 和 APAS，共用同一个 `LocalAgent`、容量策略和交接记录。WebUI 与 TUI 都连接同一个端口。独立启动两个游戏的旧控制台时，它们仍各自管理自己的会话。

## 先体验

已按[插件指南](PLUGINS.zh-CN.md)配置好两个客户端时，在本目录双击 [AutoScript.cmd](AutoScript.cmd)，会启动模拟服务并打开 [本机总览](http://127.0.0.1:25570/)。保持窗口打开，再双击 [AutoScript-TUI.cmd](AutoScript-TUI.cmd)。演示包含两个星原实例和一个碧蓝航线实例。默认共用一个槽位，不读取实际设备、游戏配置或登录信息。

- 网页打开后直接显示运行总览。第一行按设备筛选游戏，第二行切换账号。当前服务只有一个本机节点，点击节点名称可查看容量策略和设备列表。“账号队列”提供跨游戏排位及模拟启停。插件可用 `Console.device_label` 声明公开的设备别名，未声明时按实例分配显示名称，不展示 ADB 地址。显示名称仅用于筛选。
- 侧栏搜索支持任务和字段名，任务计划中的条目可直达配置。拖动侧栏或调度器分隔线改变宽度，双击恢复。右上角布局按钮切换调度器停靠方向。窄屏用左上角按钮打开侧栏。构建了原生网页时，可从“游戏专属页面”跳转。
- 日志区可搜索、暂停刷新、调整时间顺序和导出筛选结果。运行记录和插件详情共用该区域。切换账号会核对未保存的草稿。
- 终端使用上下键和 Enter 打开公共工作台，1 / 2 / 3 查看总览、日志、记录，E 编辑配置，Ctrl+S 后按 Y 确认。Q 返回。总览按 N 可进入插件专属终端。
- 演示中可在总览确认暂停或加入队列。终端对应 X 和 S，按 Y 确认。可在另一端观察排位与交接。
- 关闭浏览器或终端不会停止后台。在服务窗口按 Ctrl+C 请求协作退出。实机下须等待原生会话完成清理。

```powershell
.\AutoScript.cmd --demo --slots 2 --open
.\AutoScript-TUI.cmd --snapshot
```

用 `--api-only` 可以省去 Web 前端，保留终端和本机 API。指定其他端口时，服务和终端都要带相同的 `--port`。

## 查看已有实例

```powershell
.\AutoScript.cmd --observe --bundle "日用=D:\GameNodes\blue-a\bundle" --file D:\GameNodes\home.json --open
```

可以只指定一个游戏。ALAS 可重复使用 `--bundle`，只提供状态、日志和配置查看。APAS 可以用 `--serial "星原=127.0.0.1:16480"` 代替 `--file`，只连接已运行且具备观测能力的设备。APAS 的显示偏好和检查计划保存在本次服务的内存中。观测模式不启动游戏、不关机、不分配槽位。

## v2 公共队列授权

双击 `AutoScript-v2.cmd` 会启动两款游戏的模拟服务，并允许切换已安装插件，重启后生效。设备菜单使用主题色，可用方向键、Home、End 定位，Enter 选择，Esc 取消。每次切换仍保留未保存配置的离开提示。

使用本机已核验的节点配置时，以下示例假设配置只包含一个 MuMu，编号为 3。按实际配置逐一指定设备。第一行预检，第二行启动托管，第三行可在另一窗口连接可操作终端。

```powershell
.\AutoScript-v2.cmd --node D:\GameNodes\node.json --manage-mumu 3
.\AutoScript-v2.cmd --node D:\GameNodes\node.json --manage-mumu 3 --run --open
.\AutoScript-v2.cmd --tui
```

- v2 启动器用第一个参数区分 --node 与 --tui，自动选择两款 v2 插件。终端入口等效于 `AutoScript-TUI.cmd --control`，需要只读终端时仍可使用原终端启动器。
- --run 会运行节点已启用的计划。运行总览或账号队列可操作已授权实例。终端 S 入队，X 暂停。每次确认前核对实例、设备和提示。队列变化或确认过期后需重新发起。
- ALAS 使用原生运行包校验与交接机制。APAS 对 --manage-mumu 指定的槽位执行调度，可能启动游戏或关闭本轮托管的 MuMu。共享宿主不下发种地、加工或买卖指令。仅观测时不提供实机队列控制。

## 托管两个游戏

把 [示例节点](examples/local-node.json) 放到仓库外。填入已核验的 ALAS 托管包绝对路径、MuMu 设备编号和非敏感账号别名。示例全部默认暂停。ALAS 仍需独立运行目录与用户数据，MuMu 须事先准备、已登录并关机。每个 APAS 实例的 ID 必须是 `mumu-编号`。请先确认账号、区服、设备、任务、额度与现场没有其他运行者。不要让其他会话同时控制这些设备。

**先预检**。下面的命令读取配置、查询 MuMu 管理器并核对启动条件。不会启动游戏。

```powershell
.\AutoScript.cmd --node D:\GameNodes\node.json --manage-mumu 3
```

**正式运行**。下例显式允许两个账号分别启动。执行前请先核对预检结果。

```powershell
.\AutoScript.cmd --node D:\GameNodes\node.json --manage-mumu 3 --run --resume Blue-A --resume mumu-3 --open
```

- `--manage-mumu` 仅接受主机命令行授权。每个托管编号需明确指定一次。允许节点启动该已关机实例、启动游戏、交接时正常关闭本轮独占的模拟器，并在需要时新建下一轮会话。不会接管已经运行的模拟器。普通模式核验游戏前台，不提供家园采样。
- 仅在已部署 APAS 指定版本的空渲染构建且明确允许家园导航时添加 `--null-render`。该选项作用于本次命令列出的所有 MuMu 实例。保留原 APAS 的观察器、连续状态检查和清理逻辑。检查计划初次默认暂停。用 `--settings-dir` 指定仓库外的 APAS 设置目录可以保留偏好与检查记录。修改检查计划与启动模拟器是两项独立操作。
- 真实 ALAS 操作在实例详情页确认，终端需显式加 `--control`。原有非日用额度、独立购买计划和不兼容的原生版本仍会被拦截。需要用另一个已核验的适配版本时，传入 `--repo` 指向它的仓库根目录。
- `slots` 限制启动、占用、交接、待核实的总数。短时间出让、预热和最长会话沿用原有队列策略。排队器不会替 ALAS 或 APAS 选择任务。未取得完整退出回执或无法核实设备状态时保留槽位。
- `enabled: true` 用于初次入队和恢复未结束的计划。手动暂停、失败或到达截止时间后需显式恢复。`--resume` 可在本次启动时指定需要恢复的实例。已暂停且未指定恢复的实例不会被自动启动。

## 异常恢复

统一队列沿用 Windows 的 `%LOCALAPPDATA%\ALAS-Headless\agent`。APAS 同时在原 `%LOCALAPPDATA%\APAS\lifecycle` 保留本轮身份，独立入口也会核对它。请勿删除锁、状态或收据。

1. 服务意外中断后先核对设备、PID 和原生回执。ALAS 可重新识别仍在运行的同一会话。
2. MuMu 有空渲染恢复记录时先按 APAS 的恢复说明核实和还原。若仍有 APAS 原生占用记录，先在 APAS 工具中核实已停机的同一代实例。不要强制清理其他会话。
3. 在原服务退出后，使用同一节点、同一组设备编号与 `--reconcile 实例ID` 清理已证明停止的统一占用。它不与 `--run` 同用，核验失败时不会释放。

## 代码与安装

三个独立 Git 工作树放在同一父目录下，分别命名为 `AutoScriptCore`、`AzurLaneAutoScript-Headless`、`AzurPromiliaAutoScript`。使用三边包含插件适配器的配套版本，见 [插件说明](PLUGINS.zh-CN.md)。请为这组工作树使用独立的父目录和虚拟环境。

```powershell
pwsh -File .\tools\setup-local.ps1 -TestDependencies
```

需要 Python 3.11、uv 和 PowerShell 7。公共网页无需 Node.js。可选的两个原生网页用 `-NativeWeb` 构建，需要 Node.js 22.12 以上。脚本使用父目录的专用 `.venv`，校验两端固定的 wheel 哈希，在控制台环境和 ALAS 工作树的 Python 模块目录安装同一离线包。ALAS 启动器不会依赖继承的 PYTHONPATH。构建 wheel 使用 uv 0.13.12，或将已核验的 `autoscript_core-0.1.0-py3-none-any.whl` 放到本目录的 `dist`。脚本不修改游戏 Python、账号配置或模拟器。

公共 wheel 保持无第三方依赖。可选宿主 [autoscript_host](autoscript_host/) 随本工作树提供，按游戏挂载两套本机接口，沿用原窗口的验证、表单和 WebSocket。公共工作台在 `/console.html`，统一概览在 `/api/overview`，可选的原生页面在 `/alas/` 和 `/apas/`。APAS CLI 可加 `--shared --connect 25570`。服务只监听回环地址，不提供远端设备接入。

验证使用模拟命令、原生调度入口、APAS 生命周期代码、Chrome 与 Textual。测试没有连接真实游戏，不代表实机长时间轮换已验证。
