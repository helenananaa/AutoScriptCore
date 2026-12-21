# AutoScriptCore

供 ALAS Headless 和 AzurPromiliaAutoScript 共用的本机执行库。Python 3.10 及以上，无第三方运行依赖。只导入库不会启动服务、连接设备或分配槽位。

## 维护边界

| 公共库 | 各游戏仓库 |
| --- | --- |
| 节点容量、优先级、交接、预热、进程锁、状态恢复 | 账号核验、设备生命周期、具体任务及其成功条件 |
| `GameDriver`、`Observation`、`Profile` | ALAS 原生调度、APAS 家园巡检与 MuMu 驱动 |
| ADB 设备选择和受限命令执行 | WebUI、TUI、Hub、HTTP 接口、权限和表单 |

一个 Python 包可以供多个程序使用。只有同一个 `LocalAgent` 上注册的实例才会共用容量。两个程序分别启动自己的 Agent 时，仍然各自调度。保留已有的 `alas-headless.node-state/v1` 状态格式。不同节点不要混用同名状态文件。

## 无设备示例

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from autoscript_core.agent.demo import timeline

with TemporaryDirectory() as folder:
    for frame in timeline(Path(folder), slots=1, seconds=230):
        states = [(p["id"], p["phase"]) for p in frame["profiles"]]
        print(frame["elapsed"], frame["used"], states)
```

## 本机构建

用 `uv build --wheel --no-index` 构建纯 Python wheel。Windows 上用项目 Python 执行 `python "$HOME\.codex\run-pytest.py" -q tests`。来源与许可证见 [NOTICE](NOTICE.md)。

## 从两个独立项目迁移

第一版用于本地验证。两个客户端各自保留仓库和启动入口。公共库在本地构建并通过离线 wheel 交付，无需远端服务。不要从公共索引安装同名包。

1. ALAS 以 `codex/alas-agent-queue` 的 `d6210e3` 为提取基线，已包含 TUI、WebUI 和排队功能。APAS 以本地已完成的核心副本为基线。两边先分别保存可回退版本。
2. 在各自的集成分支验证导入兼容性。迁移工具仅校验 8 个原始文件并生成补丁。7 个实现文件会改成兼容导入，原有包入口文件不变。若客户端修改过这些实现，工具会中止，先对照源码审查差异。
3. 每个实际使用这组模块的 Python 环境都需要安装相同的本地 wheel，包括独立启动的 ALAS 运行器环境。ALAS 子进程会清理继承的 `PYTHONPATH`，只配置控制台的搜索路径无法覆盖它。部署时把 wheel 文件和校验值一起固定，并用环境对应的 Python 执行 `python -m pip install --no-index --no-deps <wheel路径>`。
4. 两端都安装好依赖后再分别审查、应用对应补丁，独立测试并合并。回滚时先恢复各自原实现，再处理不再使用的包。保留原状态目录、账号绑定、锁和收据。

### 在临时目录验证

下面的变量分别指向本机可信的 ALAS 队列工作树、APAS 工作树和 ALAS 原生上游仓库。使用装有两边测试依赖的 Python。验证工具只在临时副本应用补丁，使用模拟设备和任务数据。省略 `--upstream` 时跳过原生等待方法测试。

```powershell
uv build --wheel --no-index --out-dir dist
$wheel = (Resolve-Path dist/autoscript_core-0.1.0-py3-none-any.whl).Path
python tools/client_patches.py --alas $alas --apas $apas --out dist
python tools/verify_clients.py --alas $alas --apas $apas --wheel $wheel --upstream $upstream
```

验证包括两个项目对核心类的身份一致性、迁移前的队列恢复和同一个槽位从 ALAS 测试子进程交给 APAS 模拟巡检。混合测试沿用 APAS 的实例注册检查。真实 MuMu 驱动当前绑定单次生命周期，不能视作已支持反复换号。两个项目单独启动依然会创建各自的节点。

### 后续集成

多游戏实机共用容量时，由本机宿主创建一个节点、一个状态目录和一组经过核验的游戏驱动。先补齐 MuMu 的重复启动、身份复核和退出证明，再连接各游戏的状态与操作入口。ALAS 的游戏控制授权与 APAS 的观测偏好保持独立。远端接入和统一界面可等这条本机路径稳定后再做。
