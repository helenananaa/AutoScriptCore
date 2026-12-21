"""Host-only capacity counters. No process or network inventory is exported."""

import os
import shutil
from pathlib import Path


def counters():
    if os.name == "nt":
        import ctypes as c

        values = [c.c_uint64() for _ in range(3)]
        stats = (c.c_uint64 * 8)()
        stats[0] = c.sizeof(stats)
        kernel = c.windll.kernel32
        if not kernel.GetSystemTimes(*(c.byref(v) for v in values)) or not kernel.GlobalMemoryStatusEx(
            c.byref(stats)
        ):
            raise OSError
        idle, system, user = [v.value for v in values]
        return idle, system + user, stats[2]
    cpu = Path("/proc/stat").read_text().splitlines()[0].split()[1:9]
    available = next(
        line.split()[1]
        for line in Path("/proc/meminfo").read_text().splitlines()
        if line.startswith("MemAvailable:")
    )
    return int(cpu[3]) + int(cpu[4]), sum(map(int, cpu)), int(available) * 1024


class Metrics:
    def __init__(self):
        self.previous = None

    def sample(self, path):
        data = dict(cpu_count=os.cpu_count(), disk_free=shutil.disk_usage(path).free)
        try:
            idle, total, data["memory_free"] = counters()
            if self.previous and total > self.previous[1]:
                data["cpu"] = max(
                    0, min(100, round(100 - 100 * (idle - self.previous[0]) / (total - self.previous[1])))
                )
            self.previous = idle, total
        except (OSError, ValueError, IndexError, StopIteration):
            pass
        return data
