"""Bounded, per-instance JSON-lines workers. Only trusted local package code is executable."""

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import suppress
from uuid import uuid4

from autoscript_core.agent.model import require


class Job:
    def __init__(self, key, package, registry, payload):
        self.id = uuid4().hex
        self.key = key
        self.package = package
        self.registry = registry
        self.payload = payload
        self.lock = threading.Lock()
        self.process = None
        self.service = package.meta["backend"].get("mode") == "service"
        self.idle = None
        self.status = dict(job=self.id, state="running", progress=0)
        self.ended = None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def read(self):
        with self.lock:
            return self.status.copy()

    def finish(self, state, **values):
        with self.lock:
            if self.ended is None:
                self.ended = time.monotonic()
                self.status = dict(job=self.id, state=state, **values)
                if state == "done" and self.service:
                    self.idle = threading.Timer(60, self.retire)
                    self.idle.daemon = True
                    self.idle.start()
                elif self.process and self.process.poll() is None:
                    with suppress(OSError):
                        self.process.kill()

    def take(self):
        """Transfer exclusive ownership of an idle service to its next call."""
        with self.lock:
            if self.idle:
                self.idle.cancel()
                self.idle = None
                proc, self.process = self.process, None
                return proc

    def retire(self):
        proc = self.take()
        if proc:
            with suppress(OSError):
                proc.kill()
            proc.stdin.close()
            proc.stdout.close()
            proc.wait()

    def run(self):
        meta = self.package.meta
        config = meta["backend"]
        timer = threading.Timer(config["timeout"], self.finish, args=("timeout",))
        timer.daemon = True
        timer.start()
        try:
            self.package.verify()
            # Interpreter selection is local to the operator. Never accept a command from the network.
            venv = self.registry / "envs" / meta["id"]
            executable = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python = str(executable) if venv.exists() else sys.executable
            entry = self.package.root / config["entry"]
            cwd = self.registry / "data" / meta["id"] / hashlib.sha256(self.key.encode()).hexdigest()
            cwd.mkdir(parents=True, exist_ok=True)
            env = {
                k: os.environ[k]
                for k in ("PATH", "SystemRoot", "TMP", "TEMP", "TMPDIR", "LANG")
                if k in os.environ
            }
            with self.lock:
                if self.ended is not None:
                    return
                if self.process is not None and self.process.poll() is not None:
                    self.process.stdin.close()
                    self.process.stdout.close()
                    self.process = None
                self.process = self.process or subprocess.Popen(
                    [
                        python,
                        "-I",
                        "-B",
                        "-u",
                        "-X",
                        "utf8",
                        "-c",
                        "import runpy,sys;sys.path.append(sys.argv[1]);runpy.run_path(sys.argv[2],run_name='__main__')",
                        str(self.package.root),
                        str(entry),
                    ],
                    cwd=cwd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            proc = self.process
            proc.stdin.write(json.dumps(self.payload, allow_nan=False).encode() + b"\n")
            proc.stdin.flush()
            if not self.service:
                proc.stdin.close()
            for _ in range(1024):
                line = proc.stdout.readline(131073)
                if not line or len(line) > 131072:
                    break
                msg = json.loads(line)
                checked = json.dumps(msg, ensure_ascii=False, allow_nan=False).encode()
                if type(msg) is not dict or len(checked) > 131072:
                    break
                if set(msg) == {"result"}:
                    if self.service or proc.wait() == 0:
                        self.finish("done", result=msg["result"])
                    break
                if set(msg) == {"event"}:
                    with self.lock:
                        if self.ended is None:
                            self.status["event"] = msg["event"]
                    continue
                if (
                    set(msg) != {"progress"}
                    or type(msg["progress"]) is not int
                    or not 0 <= msg["progress"] <= 100
                ):
                    break
                with self.lock:
                    if self.ended is None:
                        self.status["progress"] = msg["progress"]
        except (OSError, ValueError, RecursionError, OverflowError):
            pass
        finally:
            timer.cancel()
            self.finish("failed")
            self.payload = None
            if self.process and not (self.service and self.read()["state"] == "done"):
                with suppress(OSError):
                    self.process.stdin.close()
                self.process.stdout.close()
                self.process.wait()


class Workers:
    def __init__(self, root):
        self.root = root
        self.jobs = {}
        self.lock = threading.Lock()
        self.closed = False

    def request(self, key, package, request, snapshot=None):
        with self.lock:
            require(not self.closed, "计算服务已关闭")
            self.jobs = {
                k: j for k, j in self.jobs.items() if j.ended is None or time.monotonic() - j.ended < 300
            }
            if request["op"] == "start":
                active = [j for j in self.jobs.values() if j.thread.is_alive()]
                require(len(active) < 4 and all(j.key != key for j in active), "计算进程繁忙")
                job = Job(
                    key,
                    package,
                    self.root,
                    dict(method=request["method"], params=request["params"], snapshot=snapshot),
                )
                idle = [j for j in self.jobs.values() if j not in active and j.idle]
                for previous in idle:
                    if previous.key == key and previous.package == package:
                        job.process = previous.take()
                        break
                if not job.process and len(active) + len(idle) >= 4:
                    idle[0].retire()
                if len(self.jobs) >= 128:
                    oldest = next(j for j in self.jobs.values() if not j.thread.is_alive())
                    oldest.retire()
                    del self.jobs[oldest.id]
                self.jobs[job.id] = job
                job.thread.start()
            else:
                job = self.jobs.get(request["job"])
                require(job and job.key == key and job.package == package, "计算任务不存在或已过期")
                if request["op"] == "cancel":
                    job.finish("cancelled")
            return job.read()

    def close(self):
        self.discard()

    def discard(self, key=None):
        with self.lock:
            if key is None:
                self.closed = True
            jobs = [j for j in self.jobs.values() if key is None or j.key == key]
            for job in jobs:
                job.finish("cancelled")
                job.retire()
                del self.jobs[job.id]
        if key is None:
            for job in jobs:
                job.thread.join(2)
