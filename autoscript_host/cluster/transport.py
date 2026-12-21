"""Short, agent-initiated mTLS exchanges. Pair by transferring public certificates offline."""

import hashlib
import json
import logging
import os
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path

from autoscript_core.agent.model import require
from autoscript_host.plugins import unique

from .storage import encode

PROTOCOL = 1
LIMIT = 16 * 1024 * 1024


def certificate(folder, master):
    binary = shutil.which("openssl")
    if not binary and os.name == "nt":
        binary = Path(os.environ["ProgramFiles"]) / "Git" / "usr" / "bin" / "openssl.exe"
    require(binary and Path(binary).is_file(), "需要 OpenSSL 或 Git for Windows")
    name = "autoscript-master" if master else "autoscript-agent"
    subprocess.run(
        [
            str(binary),
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-sha256",
            "-nodes",
            "-days",
            "730",
            "-subj",
            "/CN=" + name,
            "-addext",
            "subjectAltName=DNS:" + name,
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=" + ("serverAuth" if master else "clientAuth"),
            "-keyout",
            str(folder / "identity.key"),
            "-out",
            str(folder / "identity.crt"),
        ],
        check=True,
    )
    (folder / "identity.key").chmod(0o600)


def digest(pem):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def context(folder, server, trust):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(folder / "identity.crt", folder / "identity.key")
    ctx.load_verify_locations(cadata=trust)
    return ctx


def send(stream, packet):
    body = encode(packet).encode()
    require(len(body) <= LIMIT, "同步包过大")
    stream.sendall(struct.pack("!I", len(body)) + body)


def receive(stream):
    with stream.makefile("rb") as reader:
        header = reader.read(4)
        require(len(header) == 4, "消息头不完整")
        size = struct.unpack("!I", header)[0]
        require(0 < size <= LIMIT, "同步包过大")
        data = reader.read(size)
        require(len(data) == size, "同步包被截断")
        obj = json.loads(data, object_pairs_hook=unique)
        require(
            type(obj) is dict and type(obj.get("protocol")) is int and obj["protocol"] == PROTOCOL,
            "节点协议不兼容",
        )
        return obj


class Link:
    def __init__(self, folder, address, port):
        self.address = (address, port)
        pem = (folder / "master.crt").read_text(encoding="ascii")
        self.context = context(folder, False, pem)
        self.pin = digest(pem)

    def exchange(self, packet):
        with (
            socket.create_connection(self.address, timeout=5) as conn,
            self.context.wrap_socket(conn, server_hostname="autoscript-master") as tls,
        ):
            require(hashlib.sha256(tls.getpeercert(True)).hexdigest() == self.pin, "主控身份变更")
            send(tls, packet)
            return receive(tls)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(5)
            master = self.server.master
            allowed = master.trusted()
            if not allowed:
                return
            ctx = context(master.store.root, True, "\n".join(allowed))
            with ctx.wrap_socket(self.request, server_side=True) as stream:
                pin = hashlib.sha256(stream.getpeercert(True)).hexdigest()
                packet = receive(stream)
                send(stream, master.exchange(pin, packet))
        except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError):
            logging.warning("拒绝未配对、无效或中断的节点连接")


class Listener(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    # Bound concurrent handshakes before spawning a handler.
    def process_request(self, request, client_address):
        if not self.gate.acquire(False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.gate.release()


@contextmanager
def listen(master, bind, port):
    with Listener((bind, port), Handler) as server:
        server.master = master
        server.gate = threading.BoundedSemaphore(24)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            worker.join()
