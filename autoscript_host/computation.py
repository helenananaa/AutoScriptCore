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

from .plugins import document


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
        self.status = dict(job=self.id, state="queued", progress=0)
        self.ended = None
        self.thread = None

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
    """The operator owns the limits. Dispatch the oldest eligible request, even without pollers."""

    def __init__(self, root):
        self.root = root
        self.jobs = {}
        self.running = {}
        self.waiting = {}
        self.lock = threading.Lock()
        self.closed = False
        path = root / "compute.json"
        config = document(path) if path.exists() else {}
        require(
            type(config) is dict and set(config) <= {"max_parallel", "per_instance", "max_waiting"},
            "计算队列配置无效",
        )
        self.limit = config.get("max_parallel", 4)
        self.per_instance = config.get("per_instance", 1)
        self.capacity = config.get("max_waiting", 64)
        require(
            type(self.limit) is int
            and 1 <= self.limit <= 64
            and type(self.per_instance) is int
            and 1 <= self.per_instance <= self.limit
            and type(self.capacity) is int
            and 0 <= self.capacity <= 256,
            "计算并发或队列上限无效",
        )

    def _eligible(self, key):
        return (
            len(self.running) < self.limit
            and sum(j.key == key for j in self.running.values()) < self.per_instance
        )

    def _dispatch(self):
        for job in list(self.waiting.values()):
            if self.closed or len(self.running) >= self.limit:
                break
            if not self._eligible(job.key):
                continue
            del self.waiting[job.id]
            idle = [j for j in self.jobs.values() if j.id not in self.running and j.idle]
            for previous in idle:
                if previous.key == job.key and previous.package == job.package:
                    job.process = previous.take()
                    break
            if not job.process and len(self.running) + len(idle) >= self.limit:
                idle[0].retire()
            self.running[job.id] = job
            job.status = dict(job=job.id, state="running", progress=0)
            job.thread = threading.Thread(target=self._run, args=(job,), daemon=True)
            job.thread.start()

    def _run(self, job):
        try:
            job.run()
        finally:
            with self.lock:
                self.running.pop(job.id)
                self._dispatch()

    def request(self, key, package, request, snapshot=None):
        with self.lock:
            require(not self.closed, "计算服务已关闭")
            finished = [j for j in self.jobs.values() if j.id not in self.running and j.ended is not None]
            for i, old in enumerate(finished):
                if time.monotonic() - old.ended >= 300 or len(finished) - i > 128:
                    old.retire()
                    del self.jobs[old.id]
            if request["op"] == "start":
                require(self._eligible(key) or len(self.waiting) < self.capacity, "计算等待队列已满")
                job = Job(
                    key,
                    package,
                    self.root,
                    dict(method=request["method"], params=request["params"], snapshot=snapshot),
                )
                self.jobs[job.id] = self.waiting[job.id] = job
                self._dispatch()
            else:
                job = self.jobs.get(request["job"])
                require(job and job.key == key and job.package == package, "计算任务不存在或已过期")
                if request["op"] == "cancel":
                    if self.waiting.pop(job.id, None):
                        job.payload = None
                    job.finish("cancelled")
            status = job.read()
            if job.id in self.waiting:
                status["position"] = list(self.waiting).index(job.id) + 1
            return status

    def close(self):
        self.discard()

    def discard(self, key=None):
        self.discard_keys(None if key is None else {key})

    def discard_keys(self, keys):
        with self.lock:
            if keys is None:
                self.closed = True
            for job in list(self.jobs.values()):
                if keys is None or job.key in keys:
                    self.waiting.pop(job.id, None)
                    job.finish("cancelled")
                    job.retire()
                    del self.jobs[job.id]
            active = list(self.running.values())
        if keys is None:
            for job in active:
                job.thread.join(2)
