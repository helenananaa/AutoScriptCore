# Source history

Copyright remains with the respective contributors. Distributed under GPL-3.0-only. See [LICENSE](LICENSE).

Extracted from [AzurLaneAutoScript-Headless](https://github.com/helenananaa/AzurLaneAutoScript-Headless), local commit `d6210e328e38efa72bdffdedce27518ef10285c2`, on 2026-12-21. The commit may be local only. The identical files in the local AzurPromiliaAutoScript development tree were compared before extraction.

The original `python/alas_headless/` modules `agent/{__init__,model,node,state,runtime,demo}.py`, `adb_device.py` and `runtime_command.py` are preserved under `src/autoscript_core/`. Their three test modules use the new import namespace. The package entry point, packaging, consumer integration checks and documentation are new. The v1 journal identifier is retained for compatibility.

No game-specific client, credentials, Android build, UI or game assets are distributed here.
