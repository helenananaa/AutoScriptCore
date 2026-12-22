# SDK v3 游戏应用

[首页](README.md) · [可运行示例](examples/orchard_v3) · [Python 接口](autoscript_host/sdk_v3.py) · [浏览器接口](autoscript_host/public/bridge.js) · [集群部署](docs/cluster.zh-CN.md)

v3 把游戏界面和计算服务交给游戏项目。Core 保留全局的节点、设备、游戏和账号选择、队列授权、设备锁和迁移。v2 可以继续单独使用。v3 仍然提供 v2 的结构化工作台，供公共总览和终端使用。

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

- `files` 显式列出要发布的 2–128 个文件，合计不超过 16 MiB。使用平铺的英文文件名。清单不列入文件列表。不要打包账号资料、私钥、数据库、开发环境或本地配置。
- `plugin.py` 导出 `plugin`，类型为 `autoscript_host.sdk_v3.GamePlugin`。绑定、驱动、预检、模拟、配置、授权和快照沿用 [SDK v2](SDK_V2.zh-CN.md)。只需公共回退界面时可以返回空的 `Workspace()`。`Console.read()` 可以在公共字段之外给应用提供游戏自己的 JSON 数据。
- `frontend.mode` 选 `custom` 可控制整个内容区和内部导航。用左上角菜单重新展开 Core 侧栏。选 `components` 保留公共侧栏，自动载入 AP 调色板和基础组件样式。游戏页面通过 `#实例ID/app` 直接进入。
- `backend` 可以为 `null`。需要计算引擎时，声明 Python 入口、1–64 个方法和单次超时秒数（1–600）。方法名以小写字母开头，可以包含数字、点、连字符和下划线，最长 64 字符。`mode` 默认为 `process`，也可使用 `service` 复用同一实例的进程。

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

前端入口是一个 UTF-8 单文件 HTML。可用 Vue、React 或原生 JS，在构建时内联脚本、CSS、图标和字体，用 hash 或内存路由切换页面。在插件脚本执行前，Core 已注入 `window.AutoScript`。页面位于仅允许脚本的沙箱 iframe 中，无法读取父页面 DOM、宿主会话或直接请求 API。禁止外部脚本、网络连接和表单提交。图片可用 data 或 blob，Web Worker 可用 blob。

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

每个页面串行发出请求。请求只绑定当前实例，调用方不能指定其他账号。切换实例会销毁原页面和通信端口。运行中的计算可以继续到完成或超时，页面需要提前停止时请显式取消。`available` 反映能否提交计算，不代表拥有实机授权。

## 计算协议

```js
let task = await AutoScript.start('harvest.plan', { hours: 12, exclude: [2] })
while (task.state === 'running') {
  updateProgress(task.progress, task.event)
  await new Promise(resolve => setTimeout(resolve, 500))
  task = await AutoScript.poll(task.job)
}
if (task.state === 'done') renderPlan(task.result)
```

[进程管理器](autoscript_host/computation.py)通过标准输入给引擎发送一行 JSON，字段为 `method`、`params` 和当前实例的公开 `snapshot`。标准输出专用于 JSON Lines。每行只能包含一个键，可依次输出 `{"progress":50}`、`{"event":{"phase":"候选筛选"}}` 和 `{"result":{...}}`。进度是 0–100 的整数，结果及事件可为任意合法 JSON。轮询只保留最近进度和事件。请求上限 64 KiB，每行响应上限 128 KiB，每次最多读取 1024 行。不要在标准输出中打印诊断信息。

- `process` 每次启动独立进程，发完输入后关闭 stdin。输出结果后需正常退出。参考[采摘求解器](examples/orchard_v3/engine.py)。
- `service` 按行持续读取 stdin，每个请求恰好输出一行最终结果并刷新缓冲区。可以缓存模型和数据。空闲 60 秒、容量不足、取消、超时、账号转交或宿主退出时，进程可能被结束。不要依赖退出回调保存关键数据。
- 一个实例一次只能执行一个作业，每个宿主最多并行四个作业。终态为 `done`、`cancelled`、`timeout` 或 `failed`。内存中最多保留 128 个作业，结束约五分钟后可清除。进程崩溃不会自动重试。节点重启后需重新试算。
- 可选的独立虚拟环境放在注册表目录的 `envs/<游戏ID>`，不存在时使用宿主 Python。引擎按隔离模式启动，包内声明的 Python 模块可以导入。引擎工作目录位于 `data/<游戏ID>/<实例ID摘要>`，可存放本机数据库和缓存。候选目标不会自动收到这些数据。
- 计算不占游戏槽位。引擎可在自己的环境中导入本地扩展或求解库。设备操作、启动游戏和任务调度须经过驱动。仅安装可信包。调度适配器仍在宿主进程中执行，引擎具有当前操作系统账号的权限，独立进程和虚拟环境无法提供文件系统、网络或 CPU、内存的强制隔离。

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

[应用契约测试](integration/test_apps.py)覆盖包完整性、隔离、版本、超时、取消、进程复用和主控转发。`ASC_UI_V2=1` 时还会加载两个生态客户端的本地 v2 适配器。具备 ALAS Web 测试依赖和 Chrome 的环境可运行 [浏览器联调](integration/app_browser.py)，分别验证自定义与组件模式。测试使用模拟设备，不连接真实游戏。
