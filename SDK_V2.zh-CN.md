# AutoScriptCore 宿主插件 SDK 2.0.0

**冻结版本 2.0.0，API 2。** 以 [Python 接口](autoscript_host/sdk_v2.py)、[可执行示例](examples/orchard_v2/plugin.py) 和 [独立契约测试](integration/test_plugin_v2_contract.py) 为准。2.x 只增加有默认值的可选能力。删除字段、改变类型、权限语义或已有 ID 必须另升主版本。本协议属于 `autoscript_host`，不调整 `autoscript_core==0.1.0`、节点文件或执行器接口。

宿主负责节点、设备、游戏、账号切换，队列槽位、配置表单、资源卡、菜单、组件渲染和确认交互。游戏负责原生任务、配置校验、授权、快照、试算和脱敏。宿主按插件数据组织公共界面。客户端不交付 HTML、JS、CSS、iframe、专属路由或 Textual 应用。**协议冻结后，公共 Web 和 TUI 已接入新增组件，使用方法见 [工作台说明](README.md)。**

## 入口与兼容

| 游戏 ID | 默认 API 1，保留 | 显式 API 2，新增 |
| --- | --- | --- |
| `alas` | `alas_headless.core_plugin` | `python/alas_headless/core_plugin_v2.py` |
| `apas` | `apas.core_plugin` | `apas/core_plugin_v2.py` |

每个模块导出 `plugin`。仅在 v2 模块导入 `autoscript_host.sdk_v2`，保留独立客户端和旧宿主的导入路径。原生 hub 可在内部复用，不启动第二个调度器或监听器。外置扩展沿用 [安装流程](PLUGINS.zh-CN.md)，`plugin.json` 写 `"api":2`，入口为 `plugin.py`。插件在宿主进程里运行，只加载可信代码。

- `--demo --sdk-v2 alas` 仅切换 ALAS，其他插件保留默认版本。两边都完成后可用 `--demo --sdk-v2 alas --sdk-v2 apas`。选项仅对这次宿主进程生效，不改变注册表启停。已启用而缺少所选入口时启动失败。去掉选项即回到 v1。
- 显式选择的插件沿用原 ID、实例 ID 和队列。禁止以第二个游戏 ID 同时绑定同一设备。新入口不挂载原生网页或终端。宿主不会通过 v1 子服务转发 v2 控制请求。

## Python 生命周期

```python
from autoscript_host.sdk_v2 import Console, GamePlugin, Group, Page, Resource, Workspace
```

1. `GamePlugin(id, bind, demo, factory=None, observe=None, validate=...)` 自动设置 `version_api=2`。沿用 v1 的 `demo(clock) -> list[(Profile, GameDriver)]`、`validate(args, profiles)`、`factory(args) -> (profile, options) -> driver`、`observe(args, stack) -> views`。ALAS 与 APAS 都要保留原有启动预检、资源锁、托管、观测和清理。demo 使用传入时钟和模拟驱动，完全离线。
2. `bind(node, keys, views, demo, settings) -> Group(instances, native_hub=None)`。`instances` 是与 keys 同序同键的 dict。每个实例有独立 Console，闭包绑定正确的 key 或 index。`settings` 是可选的配置目录。`node is None` 表示观测，此时用 views。`native_hub` 仅供内部复用。`native_server` 和 `terminal` 固定为空。
3. `Console(label, read, settings=None, save=None, current=..., observed=None, device_label=..., *, workspace, preview=None, control=None)`。label 是实例公开名，最多 128 字符。device_label 必填，最多 64 字符，同一设备共用稳定公开别名，避免不同设备重名。`current() -> str` 返回当前任务，`observed() -> (status, detail)` 在观测模式必填。状态支持 running、starting、idle、stopping、stopped、failed，其他状态归入 blocked。
4. 所有读取均可并发重复调用。使用已有快照或缓存，禁止读取触发保存、求解、下载、游戏输入或抢占槽位。禁止持有节点全局锁等待游戏锁或求解器。所有公开文本、日志、报错和数据只包含允许展示的内容，禁止账号密钥、设备地址或序列号、绝对路径、原始响应和命令行。可预期的拒绝抛出 `autoscript_core.AgentError`，提供脱敏中文原因。

## 公共任务与配置

沿用 [v1 配置校验器](autoscript_host/sdk.py)。任务名、配置路径采用游戏原有大小写，不受下文组件 ID 正则限制。

- `read()` 返回 JSON 字典。`note` 为提示，`metrics` 为 [名称, 值] 列表，`tasks` 为含 `name, title, enabled: bool, state, nextRun: str` 的列表，未知时间用空串。`logs` 每项至少有字符串 level 和 text。`history` 是字符串列表。无记录返回空列表。任务用 name 对应设置面板，不依赖标题或数组下标。保留 v1 兼容显示时可附加 sections、tiles。
- `settings()` 返回 `{revision, writable, note, panels}`。有配置时 revision 为非空、不透明的版本字符串。`panels[]` 含稳定唯一的 name、title、category、groups。每组含 group_name、group_title、items。字段含全实例唯一的 path、title、type、value、editable，可带 help 和 evidence。纯设置面板可以不对应任务。缺少配置时允许无回调或返回空面板、只读和原因。
- 可编辑类型为 checkbox 布尔值、select 字符串及 options 键标题对、integer 整数及闭区间 min/max、text 字符串及 maxLength（默认 256）。不支持的原生字段只读。字段可编辑与实例允许持久化分开判断。观测模式必须省略 save、control，writable 为 false。
- `save(revision, changes) -> str` 接受 1–32 个 `{"path": ..., "value": ...}`，整批验证，拒绝过期、重复、未知、只读、越界或类型错误。插件在自己的锁内复核版本、能力、实例归属和原生约束后一次提交，成功返回消息并更新 revision。写操作不自动重试。

## 工作台与组件

`workspace() -> Workspace(resources=(), pages=(), actions=(), preview=False)`。宿主增加 `api=2` 并按顺序输出。每个 Page 对应当前实例的菜单项。任务配置菜单另按 panels.category 分组。列表在 Python 端只接受 list 或 tuple，元素使用 SDK 数据类。HTTP 端转换为普通 JSON 对象和数组。

| 对象 | 字段与限制 |
| --- | --- |
| `Resource(id, label, value, unit="", icon="Activity", status="ok", hint="")` | 每组最多 64 项，unit 最长 32 字符。value 为 JSON 标量。 |
| `Page(id, title, components, icon="LayoutDashboard", status="ok", hint="")` | 最多 32 页，每页最多 32 个组件，ok 页至少一个组件。 |
| `Facts(id, title, items)` | kind 为 facts，items 是 Resource 列表。 |
| `Table(id, title, columns, rows)` | kind 为 table，1–32 个 Column(id, label)，最多 2000 行，行字典的键与列 ID 完全一致，值为标量。 |
| `Grid(id, title, cells, columns=6)` | kind 为 grid，1–24 列，最多 1000 个 Cell(id, label, detail="", tone="normal")。 |
| `Timeline(id, title, events)` | kind 为 timeline，最多 500 个 Event(at, text, tone="normal")，at 为 UTC Unix 整秒，按展示顺序返回。 |

组件、页面、资源、列、单元格的 ID 匹配 `[a-z][a-z0-9_-]{0,47}`，同一列表内唯一，跨刷新稳定。icon 只给英文字母开头的字母数字名称，最多 48 字符，宿主对未知图标使用默认值。tone 取 normal、ok、warn、error。标量限文本、布尔、绝对值不超过 2⁵³−1 的整数、有限浮点数和 null。一般文本最长 2048 字符，必填文本不可全为空白。工作台或单份试算结果的紧凑 UTF-8 JSON 上限为 1 MiB。

资源和页面支持 ok、stale、unavailable。后两者必须给 hint。资源只有 unavailable 时 value 才为 null，保留真实零值。缺快照或缺依赖时保留页面 ID，返回不可用原因。历史记录没有可靠时间时用 Table，禁止拼造时间或数值。

## 试算与操作

`Workspace.preview` 必须与 `Console.preview` 回调是否存在一致。有回调时必须提供 settings。`preview(revision, changes) -> Page` 用同一配置版本加 0–32 项草稿试算，空数组代表当前值。试算无需 writable，但仍检查每项 editable、类型及范围。宿主在调用前后复核版本，插件须在一致的快照上计算。不得改动配置、计划、队列、设备或游戏状态。缺少依赖用 unavailable 页面表示，非法输入或过期必须拒绝。只在显式试算时求解。

`Action(id, revision, confirmation, enabled=False, reason="")` 只允许 resume 和 pause 各一次。禁用必须给 reason。启用必须有非空确认文字、与原生控制状态绑定的版本（最多 128 字符）和 `control(operation, revision) -> str` 回调。版本须在操作时重新核对。操作版本与配置版本分别取自各自返回值。禁止自由命令、路径、参数或任意任务执行。

| 模式 | 权限 |
| --- | --- |
| demo | 无 control，动作只能禁用。宿主自己的模拟队列使用 /api/demo。 |
| observe | 无 save、control。允许只读草稿计算，不得启停或改变托管。 |
| 托管 | 仅保留已有授权范围。ALAS 可声明受保护的队列回调。APAS 不声明动作。 |

**宿主托管控制扩展**沿用冻结的 2.0.0 Python 接口。最初的宿主只预留 control，新版宿主在本机 --node --run 模式下接通已授权的 v2 操作。ALAS 提交给原生 control 回调，APAS 的插件 actions 仍为空。对于命令行已明确授权的 MuMu 编号，宿主可通过自身 LocalAgent 管理该实例的槽位。设备和游戏输入授权不从网页获取。

## 本机 HTTP

所有请求沿用 127.0.0.1 同源检查和 `X-ALAS-Client: 1`。POST 还需 `Content-Type: application/json`、`X-ALAS-Session` 取自 overview.session 和正文 `confirmed: true`。settings 与 preview 正文上限 16 KiB，字段固定为 id、revision、changes、confirmed。

| 请求 | 返回 |
| --- | --- |
| GET /api/overview | 原 version 仍为 1，新增 plugin_api 按游戏 ID 映射到 1 或 2。 |
| GET /api/instance/{key}/state 或 /settings | 公共状态或设置字典，key 为 overview.profiles 中的 id。 |
| GET /api/instance/{key}/workspace | 完整 Workspace，v1 实例拒绝。 |
| GET /api/instance/{key}/control | 仅托管节点且对应概要行 queue_control 为 true 时可申请确认。返回 id、action、confirmation 和一次性 revision。 |
| POST /api/control | 提交 id、action、revision、confirmed。仅允许当前可用的 resume 或 pause。确认版本绑定实例、动作与队列状态，90 秒有效。提交时复核原生操作版本或 MuMu 计划版本，拒绝重复提交。 |
| POST /api/preview | 单个 Page，禁止写入。 |
| POST /api/settings | 保存成功返回包含 message 的字典。 |

无权限返回 403，未知操作 404，版本冲突、能力或字段校验失败 409，正文过大 413，媒体类型错误 415，确认缺失或正文格式错误 422。拒绝后刷新对应实例，再由用户决定是否重试。

## 两个客户端的交付范围

- **ALAS** 提供 `budgets`（额度和截止）、`records`（原生执行记录）、`instance`（实例状态与限制）。资源取自原生报告。保留任务分组、运行包复核、原生任务顺序与暂停后编辑限制。托管队列 resume 对应原生 start，pause 对应 stop，仅通过既有 QueuedInstance 和 channel.execute 处理。无授权时禁用并说明原因。demo 两项都返回且禁用。无需试算。
- **APAS** 提供 `home`（Grid 地块）、`inventory`（Table 库存）、`planner`（联合规划）、`device`（观测状态）。demo 包含 AutoFarm、HomeProduction 面板及 HomeProduction.Joint.Hours。`preview` 复用原生只读试算，输出 ID 为 planner 的 Page。保留整数和原生十进制串转换，布尔值保持原类型。demo 离线使用本地已验证数据，缺资源返回 unavailable，不自动下载或请求行情。无 actions 或 control。不得把独立客户端的实机授权带进共享宿主。

## 独立验收

从目标客户端仓库根目录调用本项目的 `tools/test-plugin-v2.ps1`，传 `-Game alas -ClientRoot .` 或 `-Game apas -ClientRoot .`。从本项目运行 `pwsh -File tools/test-plugin-v2.ps1` 即可验收果园示例。脚本读取 AutoScript.python.local 或父目录 .venv，可用 -Python 指定解释器。它检查实际导入文件，调用 Windows Codex 的隔离 pytest 启动器。其他开发环境使用项目 Python 设置导入路径、环境变量 ASC_V2_GAME 后运行 integration/test_plugin_v2_contract.py。

验收使用模拟时钟、独立注册表和单槽节点，仅加载选定插件，检查任务与配置映射、数据类型、页面、权限和试算不改动状态。各客户端另测真实业务数据的离线样本、缺数据、旧版本、越权、拒绝非法写入、实例隔离和 v1 回归。APAS 须有能返回有效计划的离线样本测试。双游戏联调和界面验证由 Core 负责，见 [验收说明](PLUGINS.zh-CN.md)。
