# Host source history

The optional application is distributed under GPL-3.0-only. See [LICENSE](../LICENSE). Copyright remains with the respective contributors.

The host extends the local integration in AutoScriptCore 548fd37. The LocalOnly middleware, loopback client, confirmation dialogs and node format are adapted from AzurLaneAutoScript-Headless 951a8f4, under python/alas_headless/webui/server.py, console/client.py, tui/dialogs.py and agent/config.py. The common Textual task editor adapts AzurPromiliaAutoScript 30c4a31 apas/tui/widgets/config_modal.py and autoscript/client.py. The new editor supports both native stores and adds text and integer input. Those interfaces in turn draw from [AzurPilot](https://github.com/wess09/AzurPilot/tree/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/module/tui), GPL v3, and the ALAS Headless and APAS contributors.

The common browser workspace uses AzurPilot frontend source under GPL v3. See [upstream attribution, modifications and build instructions](../frontend/UPSTREAM.md). Static assets include the compiled components, [React licenses](public/react.LICENSE) and [Lucide licenses](public/lucide.LICENSE). Native application bundles and game implementations stay in their respective client repositories. The separate core wheel retains its original notice.
