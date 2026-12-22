# SDK v3.1 游戏应用

[首页](README.md) · [可运行示例](examples/orchard_v3) · [Python 接口](autoscript_host/sdk_v3.py) · [浏览器接口](autoscript_host/public/bridge.js) · [集群部署](docs/cluster.zh-CN.md)

v3.1 支持直接安装 Vue、React 等前端的[构建目录](#静态资源目录)，并在执行端配置[计算并发和等待队列](#计算并发和等待队列)。清单保留 `"api": 3`，原有 v3.0 单文件应用不必改包。可通过 `AutoScript.version` 或 Python 的 `sdk_v3.VERSION` 检查宿主 SDK 版本。使用新目录格式时，Master 和 Node 都需要升级。

游戏项目负责界面和计算服务。Core 保留全局的节点、设备、游戏和账号选择、队列授权、设备锁和迁移。v2 可以继续单独使用。v3 仍然提供 v2 的结构化工作台，供公共总览和终端使用。

## 应用包

把构建产物放到一个目录中，运行 README 的[果园示例](README.md#自定义游戏应用)即可试用。以下是一份完整的 `plugin.json`。

```json
{
  "api": 3,
  "id": "orchard3",
  "name": "果园规划",
  "version": "1.0.0",
  "frontend": { "mode": "custom", "entry": "index.html" },
  "backend": {
    "mode": "process",
    "entry": "engine.py",
    "methods": ["harvest.plan"],
    "timeout": 30
  },
  "files": ["plugin.py", "index.html", "engine.py"]
}
```

- `files` 列出包顶层的 1–128 个文件，合计不超过 16 MiB。使用平铺的英文文件名。必须包含 `plugin.py`。单文件模式还须列出 HTML。清单和独立静态目录不列入此列表。不要打包账号资料、私钥、数据库、开发环境或本地配置。
- `plugin.py` 导出 `plugin`，类型为 `autoscript_host.sdk_v3.GamePlugin`。绑定、驱动、预检、模拟、配置、授权和快照沿用 [SDK v2](SDK_V2.zh-CN.md)。只需公共回退界面时可以返回空的 `Workspace()`。`Console.read()` 可以在公共字段之外给应用提供游戏自己的 JSON 数据。
- `frontend.mode` 选 `custom` 可控制整个内容区和内部导航。用左上角菜单重新展开 Core 侧栏。选 `components` 保留公共侧栏，自动载入 AP 调色板和基础组件样式。游戏页面通过 `#实例ID/app` 直接进入。
- `backend` 可以为 `null`。需要计算引擎时，声明 Python 入口、1–64 个方法和单次超时秒数（1–600）。方法名以小写字母开头，可以包含数字、点、连字符和下划线，最长 64 字符。`mode` 默认为 `process`，也可使用 `service` 复用同一实例的进程。

## 静态资源目录

把前端打包到单独的公开目录。例如，游戏仓库中有以下文件。

```text
plugin.json
plugin.py
engine.py
frontend/
  dist/
    index.html
    assets/
      main-Dp82.js
      map-Bx19.js
      main-Nk21.css
    portraits/
      001.webp
    tiles/
      legend.json
```

在上面的清单中替换以下两个字段。宿主自动收集 `root` 下的子目录，`entry` 相对于该目录，须为其顶层 HTML。

```json
{
  "frontend": { "mode": "custom", "root": "frontend/dist", "entry": "index.html" },
  "files": ["plugin.py", "engine.py"]
}
```

### Vue 与 React 构建

在 Vite 项目里保留已有的 Vue 或 React 插件，设置 `base: './'`，或者在前端项目目录执行 `npm run build -- --base=./`。Vue CLI 可设 `publicPath: './'`，其他构建工具同样使用相对资源路径。使用 hash 或内存路由。以 `/` 开头的站点绝对路径、开发服务器和外部 CDN 都不适用于应用沙箱。

按需加载用标准浏览器接口即可。组件可使用动态 `import()`，地图可按视野读取分块，头像列表可使用 `loading="lazy"`。例如下面的代码只在用户打开地图时加载地图逻辑与图例。

```js
async function openMap() {
  const { renderMap } = await import('./map.js')
  const response = await fetch('./tiles/legend.json')
  if (!response.ok) throw new Error('图例不可用')
  renderMap(await response.json())
}
```

### 安装与缓存

- 每个构建目录最多 1 GiB、32768 个文件和目录项，单文件最多 64 MiB。使用正斜线相对路径，可用中文文件名。目录深度和文件名合计最多 24 段，路径最多 512 个字符。大地图建议切块。
- 仅发布浏览器资源。可用 JS、MJS、CSS、JSON、WASM、Web Manifest、常见图片、字体及音视频。完整扩展名见 [TYPES](autoscript_host/assets.py)。禁止链接、隐藏目录、路径越界、大小写冲突和未支持的文件类型。关闭公开 sourcemap，避免把源码和配置放进构建目录。目录内的 JSON、文本等内容都应视为公开数据。
- 安装时流式复制资源并建立索引。包摘要覆盖清单、代码、资源路径和内容。浏览器只加载 HTML 及实际引用或请求的文件。应用的脚本、样式、图片、字体和数据请求限制在当前版本资源目录内。计算进程启动时无需读取全部静态文件。
- 资源按版本提供 ETag 和私有长期缓存。浏览器可能跳过沙箱页面的 HTTP 缓存。每个 Web 服务另有最多 64 MiB、4096 项的内存缓存，按最近使用顺序淘汰。命中时响应带 `X-AutoScript-Cache: HIT`。文件属性变化后会重新读取并校验内容。HTML 入口和 API 响应不缓存。
- 更新资源时重新构建并执行 `replace`、`enable`，再重启相应角色。内容变化会生成新版本 URL。直接修改注册表中的已安装文件可能导致校验失败。

## 复用现有适配器

例如 ALAS 应用包的 ID 仍为 `alas`，`plugin.py` 可以只写以下内容。

```python
from alas_headless.core_plugin_v2 import plugin as adapter
from autoscript_host.sdk_v3 import GamePlugin

plugin = GamePlugin.from_v2(adapter)
```

APAS 使用 `apas` 和 `from apas.core_plugin_v2 import plugin as adapter`。执行端需要能导入对应版本的客户端。主控只验证和读取前端包，不导入客户端。适配器复用原有账号绑定、资源、配置校验与控制权限。独立开发前端时，先用 `AutoScript.workspace()` 读取原有页面数据，再逐步在客户端扩充公开快照或计算方法。

同名 v3 应用优先于内置入口，不生成第二份队列。安装后默认禁用，同名内置入口也会被遮盖。只在准备好切换的注册表中安装。回退时运行 `plugins remove alas` 和 `plugins enable alas`，再用原来的 v2 启动参数重启。

## 浏览器接口

前端入口是 UTF-8 HTML。未指定 `frontend.root` 时沿用单文件模式，脚本、CSS、图标和字体需内联。Core 在应用脚本执行前注入 `window.AutoScript`。两种模式均使用仅允许脚本的沙箱 iframe，无法读取父页面 DOM、宿主会话或直接请求宿主 API。图片可用 data 或 blob，Web Worker 可用 blob。

```js
const app = window.AutoScript
const initial = await app.ready
const unsubscribe = app.subscribe(({ snapshot, phase, available }) => {
  render(snapshot, phase, available)
})
// 在组件卸载时调用 unsubscribe()
```

| 接口 | 行为 |
| --- | --- |
| `ready`、`context` | 初次连接的 Promise 和最近一次实例上下文。包含 id、game、name、node、theme、phase、simulation、methods、available、snapshot |
| `subscribe(callback)` | 订阅当前账号的公开快照、主题和状态变更，返回取消订阅函数。由宿主轮询驱动，可能合并短暂变化 |
| `workspace()`、`settings()` | 获取公共工作台和配置描述。配置可写性以当前文档为准 |
| `preview(revision, changes)` | 调用 v2 草稿试算，返回公共 Page |
| `save(revision, changes)` | 由 Core 弹窗确认后提交配置，仍受原有字段、版本和写权限检查 |
| `navigate(view)` | 进入当前实例的 overview、settings、queue、logs 或 history。队列操作仍需经过原有确认 |
| `start(method, params)`、`poll(job)`、`cancel(job)` | 创建、查询、取消当前实例的计算作业，均返回作业状态 |
| `ui.button(label, onClick)`、`ui.card(title, ...children)`、`ui.metric(label, value)` | 创建 DOM 元素。组件模式自带样式，自定义模式可自备样式 |

请求只绑定当前实例。Bridge 允许一次提交多个计算调用，最多 16 个尚未收到回执的请求，按顺序发送。计算作业收到启动回执后可并行运行。配置、保存和导航等其他操作请串行调用。切换实例会销毁原页面和通信端口，已接受的作业会继续。需要提前停止时请显式取消。`available` 反映能否提交计算，不代表拥有实机授权。

## 计算协议

```js
let task = await AutoScript.start('harvest.plan', { hours: 12, exclude: [2] })
while (task.state === 'running') {
  if (task.queued) showMessage(`等待计算，第 ${task.position} 位`)
  else updateProgress(task.progress, task.event)
  await new Promise(resolve => setTimeout(resolve, 500))
  task = await AutoScript.poll(task.job)
}
if (task.state === 'done') renderPlan(task.result)
```

[进程管理器](autoscript_host/computation.py)通过标准输入给引擎发送一行 JSON，字段为 `method`、`params` 和当前实例的公开 `snapshot`。标准输出专用于 JSON Lines。每行只能包含一个键，可依次输出 `{"progress":50}`、`{"event":{"phase":"候选筛选"}}` 和 `{"result":{...}}`。进度是 0–100 的整数，结果及事件可为任意合法 JSON。轮询只保留最近进度和事件。请求上限 64 KiB，每行响应上限 128 KiB，每次最多读取 1024 行。不要在标准输出中打印诊断信息。

- `process` 每次启动独立进程，发完输入后关闭 stdin。输出结果后需正常退出。参考[采摘求解器](examples/orchard_v3/engine.py)。
- `service` 按行持续读取 stdin，每个请求恰好输出一行最终结果并刷新缓冲区。可以缓存模型和数据。空闲 60 秒、容量不足、取消、超时、账号转交或宿主退出时，进程可能被结束。不要依赖退出回调保存关键数据。
- 终态为 `done`、`cancelled`、`timeout` 或 `failed`。执行端按请求清理已完成的作业，通常保留最近 128 条，最长约五分钟。进程崩溃不会自动重试。节点重启后需重新试算。
- 可选的独立虚拟环境放在注册表目录的 `envs/<游戏ID>`，不存在时使用宿主 Python。引擎按隔离模式启动，包内声明的 Python 模块可以导入。引擎工作目录位于 `data/<游戏ID>/<实例ID摘要>`，可存放本机数据库和缓存。候选目标不会自动收到这些数据。
- 计算不占游戏槽位。引擎可在自己的环境中导入本地扩展或求解库。设备操作、启动游戏和任务调度须经过驱动。仅安装可信包。调度适配器仍在宿主进程中执行，引擎具有当前操作系统账号的权限，独立进程和虚拟环境无法提供文件系统、网络或 CPU、内存的强制隔离。

## 计算并发和等待队列

在执行端的插件注册表目录创建可选文件 `compute.json`，重启后生效。使用 README 单机示例时路径为 `.venv/apps/compute.json`，集群使用各 Node 状态目录下的 `plugins/compute.json`。Master 不统一分配计算进程。各执行进程独立计数。

```json
{
  "max_parallel": 4,
  "per_instance": 1,
  "max_waiting": 64
}
```

| 字段 | 范围 | 含义 |
| --- | --- | --- |
| `max_parallel` | 1–64 | 宿主同时执行的计算作业数 |
| `per_instance` | 1 至 max_parallel | 每个实例的并发上限，调高前请确保缓存和数据库支持并发写入 |
| `max_waiting` | 0–256 | 宿主额外等待的作业数，填 0 可恢复满载时直接拒绝的行为 |

上例即默认值。队列选择最早提交且当前有额度的作业。假设实例 A 已有一个运行中的计算，A 的第二个请求排队时，实例 B 仍能使用空闲额度。等待队列已满时拒绝无法立即运行的新请求。排队使用提交时的公开快照，只有实际启动后才开始计算超时。

HTTP 端返回 `state: "queued"` 和从 1 开始的 `position`。为兼容 v3.0 的轮询循环，浏览器 Bridge 对等待中的作业返回 `state: "running"`、`queued: true` 和 `position`。可用同一 `cancel(job)` 取消等待或运行中的任务。排队顺序会随取消和资源释放变化，无需轮询也会自动启动。

计算等待队列仅保存在内存。节点进入维护状态、实例失去归属或执行端关闭时，会清理对应的等待和运行作业。游戏队列与计算队列分别管理，暂停游戏不会自动取消纯计算。

## 集群安装和更新

先按[独立配对步骤](docs/cluster.zh-CN.md#独立配对)初始化空目录，模拟节点在 `init-node` 时加 `--games orchard3`。启动服务前，分别在 Master 和 Node 所在机器执行以下命令。`$homeDir` 为该角色的状态目录，`$python` 为当地已配置的 Python。

```powershell
$registry = Join-Path $homeDir "plugins"
& $python -m autoscript_host plugins --plugins-dir $registry install examples/orchard_v3
& $python -m autoscript_host plugins --plugins-dir $registry enable orchard3
```

更换版本使用 `replace 目录`，再执行 `enable 游戏ID` 并重启相应角色。`remove 游戏ID` 仅移除 v3 注册记录，保留已安装的文件和数据。Web 不能安装、替换或删除可执行代码。

Master 与 Node 按清单及所有文件的字节摘要匹配，请分发同一份构建产物，避免跨系统换行转换。主控不从心跳下载或执行代码。计算请求沿配对后的双向 TLS 通道传递，会核对方法、进程启动标识、归属版本和应用版本。主控离线时不能发起新请求，已接受的计算在 Node 上运行。请求和回执可能写入两端的状态库，快照、参数和结果都必须经过脱敏。

## 验收

[应用契约测试](integration/test_apps.py)覆盖包完整性、隔离、版本、超时、取消、进程复用和主控转发。[v3.1 测试](integration/test_sdk31.py)覆盖静态目录、缓存失效、等待队列与并发限制。`ASC_UI_V2=1` 时还会加载两个生态客户端的本地 v2 适配器。

具备 ALAS Web 测试依赖和 Chrome 的环境可运行 [浏览器联调](integration/app_browser.py)，分别验证自定义与组件模式。将 `ASC_VUE_ROOT` 指向已安装 Vue 3 的前端项目目录后，运行 `python integration/app_browser.py bundle` 可验证 [Vite 构建、React、Vue、动态加载、缓存与跨节点排队](integration/bundle_browser.mjs)。测试使用模拟设备，不连接真实游戏。
