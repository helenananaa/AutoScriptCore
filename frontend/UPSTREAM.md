# AutoScript 公共工作台源码

本项目使用 [wess09/AzurPilot 前端](https://github.com/wess09/AzurPilot/tree/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/frontend/src) 的部分源码。版权归 AzurPilot、AzurLaneAutoScript 及相应贡献者，按 [GNU GPL v3](../LICENSE) 提供。2026-12-21 从本机 AzurPilot 安装目录的 frontend/src 取材。下表的直接复用文件与 ALAS 记录的上游基准 c8ddc0c6f 一致，比较时忽略 ALAS 添加的来源头和换行差异。未将整个本机安装包声明为该提交。

| 位置 | 处理方式 |
| --- | --- |
| ap/app/layout.ts、prefStore.ts、schedulerPositionPrefs.ts、motionPrefs.ts、marquee.ts | 原样复用布局存储、偏好订阅、调度器左右停靠和长标题滚动逻辑 |
| ap/app/SidebarResizeHandle.tsx、ap/components/ModernRailResizeHandle.tsx | 原样复用侧栏、调度器的拖拽、双击和键盘调整 |
| ap/components/MarqueeText.tsx、SegmentedControl.tsx | 原样复用标题组件与带键盘导航的分段选择器 |
| ../autoscript_host/public/ap-palette.css | 原样复用 styles/modern-palette.css 的明暗主题变量 |
| ../autoscript_host/public/host.css | 2026-12-21 对齐 styles/tokens.css 和 modern-fonts.css 的字体声明与渲染设置，日志从本机加载 JetBrains Mono NL |
| ../autoscript_host/public/JetBrainsMonoNL-Regular.woff2 | 原样沿用 AP 前端 public 目录提供的字体，随附 [SIL OFL 1.1](../autoscript_host/public/JetBrainsMono-OFL-LICENSE) |
| ../autoscript_host/public/ap-layout.css | 从 styles/layout.css 与 layout-modern-desktop.css 抽取任务树、长标题和两个调整把手的规则 |
| ap/components/InstanceTabs.tsx | 保留 AP 状态图标，结合 ALAS 98a92fe 的可见区定位方式，改用共享队列状态和宿主回调。去掉 AP 账号增删及独立启动请求 |
| ap/components/TaskNavTree.tsx | 沿用 AP 的搜索、任务分组和展开状态，读取插件面板和字段 |
| ap/components/TaskQueue.tsx | 复用 AP 的位置测量与队列过渡，改接插件配置入口和公开任务状态。移除强制执行与重写 NextRun 等操作 |

[bridge.tsx](bridge.tsx) 管理 React 组件挂载和卸载。共享框架继续处理节点、设备、游戏筛选、实例路由、设置确认和本机权限。游戏逻辑与账号数据留在插件端。没有带入上游的桌面启动器、游戏素材、访问凭据或远端控制服务。

## 构建

仓库包含构建后的静态模块，用户启动服务无需 Node.js。修改 React 源码时，从项目根目录执行以下命令。

```powershell
npm ci --prefix frontend --ignore-scripts
npm run build --prefix frontend
```

构建先做 TypeScript 检查，再使用 esbuild 打包到 [ap.js](../autoscript_host/public/ap.js)。外层布局仍使用宿主提供的原生 JavaScript 和 CSS。静态图标取自 lucide-react 1.45.0。React、React DOM、Scheduler 和 Lucide 的许可分别见 [react.LICENSE](../autoscript_host/public/react.LICENSE) 与 [lucide.LICENSE](../autoscript_host/public/lucide.LICENSE)。分发构建产物时请随附对应源码、构建脚本、依赖锁和许可。

[integration/browser.mjs](../integration/browser.mjs) 检查侧栏拖动、布局保存、键盘切换、任务树、未保存配置、两款游戏和独立插件。浏览器测试使用模拟实例。
