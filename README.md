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
