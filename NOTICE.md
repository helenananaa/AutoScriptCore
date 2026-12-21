# Source history

Copyright remains with the respective contributors. Distributed under GPL-3.0-only. See [LICENSE](LICENSE).

Extracted from [AzurLaneAutoScript-Headless](https://github.com/helenananaa/AzurLaneAutoScript-Headless), local commit `d6210e328e38efa72bdffdedce27518ef10285c2`, on 2026-12-21. The commit may be local only. The identical files in the local AzurPromiliaAutoScript development tree were compared before extraction.

The original `python/alas_headless/` modules `agent/{__init__,model,node,state,runtime,demo}.py`, `adb_device.py` and `runtime_command.py` are preserved under `src/autoscript_core/`. Their three test modules use the new import namespace. The package entry point, packaging, consumer integration checks and documentation are new. The v1 journal identifier is retained for compatibility.

The extraction commit keeps the original module bytes. Subsequent packaging changes tidy imports, annotations and formatting of the two device helpers and preserve the existing exceptions. The migration tool compares client files to the original hashes in `tools/baseline.json` even when the library subsequently evolves.

No game-specific client, credentials, Android build, UI or game assets are distributed here.
