# Master 与 Node 操作手册

[返回 README](../README.md) · [架构与故障模型](architecture.zh-CN.md) · [SDK v2](../SDK_V2.zh-CN.md) · [本机驱动授权](../LOCAL_HOST.zh-CN.md)

Master 负责分配与展示。Node 进程持有 LocalAgent、游戏驱动、原生配置、日志和执行锁。两者之间通过独立的双向 TLS 通道通信。已有的 `AutoScript.cmd` 和 `AutoScript-v2.cmd` 保留原本机模式。下文的 `cluster` 子命令启用新模式。

## Windows + WSL2 体验

本地验证环境使用 Windows 及 Ubuntu-22.04 WSL2，WSL 的 systemd 用户管理器已运行，Windows 可通过 localhost 转发访问 WSL。请先按 [README](../README.md) 准备 Windows Python。WSL 的 `/usr/bin/python3` 需要 FastAPI、Uvicorn，并需要系统 OpenSSL。Windows 可使用 PATH 中的 OpenSSL 或 Git for Windows 自带版本。推荐从仓库根目录启动。

```powershell
.\AutoScript-Cluster.cmd
# 只停止主控，两个节点继续运行
.\AutoScript-Cluster.cmd --stop-master
# 使用原来的身份与计划重启主控
.\AutoScript-Cluster.cmd
# 结束演示
.\AutoScript-Cluster.cmd --stop
```

- [节点与设备](http://127.0.0.1:25670/#windows.farm/devices) 显示两个节点，使用统一的 AP 主题。默认端口是 25670（本机界面）与 25671（节点通信）。终端可用 `.\AutoScript-v2.cmd --tui --port 25670` 连接。
- [启动脚本](../tools/cluster_demo.py) 首次配对并注册两个各占一个槽位的节点。Windows 运行果园和已安装的 ALAS、APAS 模拟插件。WSL 运行独立的同账号果园。两边均无实机授权。首次启动后插件清单保持固定。
- 在“节点与设备”里找到持有果园账号的一方，点击迁移。交接时两端都不能发起新会话。目标收到归属后保持暂停，操作员确认本地设置后可点击加入队列。迁移转移执行权，游戏安装、登录态、存档与本地配置仍属于各自的机器。
- Windows 数据位于 `%LOCALAPPDATA%\AutoScript\cluster-demo`。WSL 数据位于 `~/.local/state/autoscript-demo/{master,wsl}`。启动器在两项服务存活期间保持 WSL 客户端连接，以避免空闲回收。WSL 端使用临时用户服务 `autoscript-demo-master` 和 `autoscript-demo-node`。可用 `journalctl --user -u autoscript-demo-node` 查看运行日志。Windows 端写入 `service.log`。
- 启动脚本只运行用户会话演示，不注册 Windows 服务，不启用系统开机启动。WSL 和 Windows 共享硬件、电源及部分网络资源。关闭 Windows 或退出整个 WSL 会终止对应的执行环境。

## 独立部署

以下命令都在项目根目录执行，`python` 表示当前环境的解释器。首次初始化需要 OpenSSL。每个角色使用独立的、仅运行用户能写入的状态目录，放在仓库外。请勿复制正在使用的身份或把同一状态目录同时交给两台机器。

### 单机双进程

```powershell
$root = Join-Path $env:LOCALAPPDATA "AutoScript\standalone"
python -m autoscript_host.cluster standalone --home $root
# 在另一终端独立停止执行端
python -m autoscript_host.cluster stop --home "$root\node"
```

首次运行自动建立 Master 和本机 Node 身份，默认运行演示果园。可在首次启动时加 `--games orchard alas apas`。再次运行会复用现有 Node。Ctrl+C 只停止前台 Master。单机双进程快捷入口只用于模拟，实机需要下方独立的 Node 启动命令。

### 独立配对

以下例子使用同机的两个目录。跨机时，将 `identity.crt` **公开证书**通过可信途径送至对端，并比对初始化输出的 SHA-256 指纹。私钥 `identity.key` 仅留在生成它的机器。新节点名仅用小写英文字母、数字、下划线与连字符。

```powershell
$master = Join-Path $env:LOCALAPPDATA "AutoScript\controller"
$node = Join-Path $env:LOCALAPPDATA "AutoScript\worker"
python -m autoscript_host.cluster init-master --home $master --slots 2
python -m autoscript_host.cluster init-node --home $node --name worker --cert "$master\identity.crt" --slots 1 --account example --realm cn
python -m autoscript_host.cluster pair --home $master --name worker --cert "$node\identity.crt" --slots 1
# 分别在两个终端运行
python -m autoscript_host.cluster master --home $master
python -m autoscript_host.cluster node --home $node
```

Master 的 `--bind` 默认仅绑定 127.0.0.1。独立机器需要在可信私网中指定 Master 的 TLS 监听地址，并在 `init-node` 时设置对应的 `--address` 和 `--port`。Web 始终只监听回环地址。Master 无须安装任何游戏。不要把 Web 端口直接转发到网络。

`pair` 使用单独的公开证书和额度进行一次性登记，重复名称、重复证书、超过总额度或不兼容的协议会被拒绝。身份有效期两年。`revoke --home <主控目录> --name worker` 拒绝该节点的新连接。**撤销通信资格不能关闭离线任务**。撤销前先在本机暂停并迁出账号。失联和撤销都保留原先的归属与额度。当前未提供强制接管、自动证书轮换、在线调整配额或跨主控容灾。

### 本机实机驱动

先按[本机手册](../LOCAL_HOST.zh-CN.md)核验 SDK v2 插件、运行包和设备，退出旧宿主并确认无遗留占用。在节点机器上运行 `init-node` 时附加 `--config 本机节点.json`。`--name` 和 `--slots` 必须分别匹配节点文件的 node 与 policy.slots。APAS 仍需显式指定每一个 `--manage-mumu 编号`。`--repo`、`--manager`、`--adb` 和 `--null-render` 仅由节点本地初始化，设备路径使用绝对路径。实机启动需要 `node --home 节点目录 --allow-run`，缺少该参数会拒绝运行。

执行端从本机文件加载驱动与授权。首次纳管时新建的 enabled 队列收到归属后才会启动，原先手动暂停的账号需明确恢复。所有执行机必须使用相同的 game、realm 和稳定 account 别名标识同一账号。别名区分错误会使排他检查失效。别名不应包含密码、手机号等敏感信息。只有接入同一主控并受其管理的节点共享跨机排他规则。

## 故障与操作语义

| 情况 | 行为 |
| --- | --- |
| 心跳中断 | 约 6 秒后标为离线，保留最后快照、账号和槽位。已授权计划在本机继续，重连退避上限 5 秒。 |
| 离线暂停 | 可对最后已知仍在运行的账号发出暂停意图。待送达和已暂停分开显示，必须等节点证明会话退出。 |
| 本地紧急暂停 | 在 Node 上运行 `pause --home 节点目录`。本机进入维护状态并请求安全交接。`unlock` 解除维护，已暂停账号仍需人工恢复。 |
| 迁移 | 仅列出已配对、在线、同账号、同游戏插件版本、同运行模式且已暂停的候选目标。先持久化源端冻结，再核验退出、接收本次迁移的释放回执并提升归属版本。缺回执宁可等待。 |
| 远程保存或恢复 | 网络消息有命令 ID、分配版本、进程启动标识、配置或操作版本。恢复、配置与试算请求 60 秒过期。节点执行前记录 ID，结果不明时等待核实，禁止自动重复执行。 |
| 日志 | Node 与 Master 各保留最近 2000 条节点事件。按序号批量补传、去重和确认，超出保留窗口显示缺口。并非完整审计日志。 |
| 重启 | 启动时使用原状态库、设备锁、队列和本地绑定。遇到身份变化、原记录丢失或未证实退出，拒绝新分配或保留占用。不要删除数据库、锁和原生收据来绕过恢复。 |

用 `status --home 目录` 查询本地状态。Master 可以通过 `move --home 主控目录 --source windows.farm --target wsl.farm --epoch 1` 发起与界面相同的交接，版本需采用实际当前值。应用层传输协议为 v1，与插件 SDK v2 独立。请求和响应单包上限为 16 MiB。每个 Node 主动建立双向 TLS 连接。主控仅保存允许展示的快照、配置、归属和操作历史。插件的脱敏责任见 [SDK](../SDK_V2.zh-CN.md)。

## 服务部署

### systemd

[用户服务模板](../deploy/autoscript@.service) 使用 `~/AutoScriptCore/.venv/bin/python` 和 `~/.local/state/autoscript/<角色>`。先在该目录完成初始化与配对。按需调整路径，选择 master 或 node。下面的安装命令会在用户管理器启动时拉起 Node。

```bash
install -Dm644 deploy/autoscript@.service ~/.config/systemd/user/autoscript@.service
systemctl --user daemon-reload
systemctl --user enable --now autoscript@node.service
systemctl --user status autoscript@node.service
```

模板默认不授予实机执行权限。实机须在本机明确追加 `--allow-run`。用户服务在用户管理器运行期间可用，未登录时是否运行取决于系统的 linger 配置。WSL 还需要已启动的发行版。不要把 WSL 用户服务等同于 Windows 的开机服务。

### Windows 服务

[安装脚本](../deploy/install-service.ps1) 用 .NET Framework 编译 [ServiceBase 宿主](../deploy/AutoScriptService.cs)。默认仅构建并检查配置，不注册系统服务。以下示例假设状态已初始化，输出目录存在且有受限的写入权限。

```powershell
pwsh -File deploy/install-service.ps1 -Role node -Name AutoScriptNode -State C:\AutoScriptData\node -Python C:\AutoScriptEnv\Scripts\python.exe -OutputDirectory C:\AutoScriptService
```

在管理员终端首次运行时加 `-Install` 才注册服务并设置延迟自动启动和故障重启。构建后再次运行请使用空输出目录。脚本使用独立虚拟服务账号，须确保它能读项目和解释器、可写专用状态目录。仅明确托管时使用 `-AllowRun`。检查部署权限后通过 `Start-Service -Name AutoScriptNode` 启动。需要交互桌面的模拟器可能无法在 Session 0 工作，此时应使用用户会话 Node。服务账号不能与旧用户会话同时接管同一套设备。

## 验证范围

- [协议与故障测试](../integration/test_cluster.py) 覆盖身份、额度、过期版本、重复命令、回执、停机、交接与配置。
- [跨系统演练](../integration/cluster_wsl.py) 使用临时目录、WSL 用户服务和 Windows 子进程，实际停止并重启主控、强制结束测试 Node、迁移模拟账号、检查本地暂停与恢复。
- [浏览器测试](../integration/cluster_browser.py) 在本机两个模拟执行进程之间验证多节点交互，使用已安装的 ALAS、APAS v2 和原项目浏览器测试依赖。
- 当前验证不包含物理断电、真实账号跨机登录、两台独立物理机或 Windows 服务控制管理器下的开机运行。
