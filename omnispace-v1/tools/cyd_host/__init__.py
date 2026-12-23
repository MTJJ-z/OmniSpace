"""Local C++ firmware adapter. No MQTT client, network configuration or GPIO here."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import select
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIRMWARE = ROOT / "firmware/cyd/src"
COMPONENT = ROOT / "integrations/ha-quanyu-zhilian/custom_components/quanyu_zhilian"
SUBMODULE = "e9d22829e1cd1b2295ed0728ce77c0c4a4d4d3ae"
FIRMWARE_SHA = "ee23879e1d4a6bba04c263831ac1cd97def9470b76d42618ae627795769f9ac4"
COMPONENT_SHA = "b1bc58b4b1384a15016d28facd7dc46bcb21ad45a6595f0393964ec58ddbf9eb"
HEADERS_SHA = "c2e3df07279e737b4b9e532ec80294c4ce3f255ae8ad6fc2d16b1e79d65666c5"
SOURCES = (
    "protocol/session.cpp",
    "protocol/messages.cpp",
    "components/ir_model.cpp",
    "components/infrared.cpp",
    "components/indicator.cpp",
)


def check_sources(folder, expected):
    digest = hashlib.sha256()
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"缺少离线实验源文件目录 {folder.name}")
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("实验不使用符号链接")
        if "__pycache__" not in path.parts and path.is_file():
            digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
            with path.open("rb") as handle:
                digest.update(hashlib.file_digest(handle, "sha256").digest())
    if digest.hexdigest() != expected:
        raise ValueError(f"隔离实验源码与锁定版本不一致 {folder.name}")


@contextmanager
def build(headers):
    check_sources(headers, HEADERS_SHA)
    check_sources(FIRMWARE, FIRMWARE_SHA)
    with tempfile.TemporaryDirectory(prefix="omni-native-") as temp:
        binary = Path(temp, "driver")
        options = ["g++", "-std=c++17", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]
        subprocess.run(
            [
                *options,
                "-I",
                HERE,
                "-I",
                FIRMWARE,
                "-isystem",
                headers,
                HERE / "driver.cpp",
                *(FIRMWARE / name for name in SOURCES),
                "-o",
                binary,
            ],
            cwd=temp,
            check=True,
            timeout=90,
            env={"PATH": os.environ["PATH"], "HOME": temp},
        )
        yield binary


class Unit:
    """One boot of a disposable virtual CYD. Instance data never goes in the process arguments."""

    def __init__(self, binary):
        self.binary = binary
        self.gateway = "cyd_" + secrets.token_hex(6)
        self.controller = "lab-" + secrets.token_hex(6)
        self._token = secrets.token_hex(24)
        self.process = None
        self.restart()

    def restart(self):
        self.close()
        self.boot = secrets.token_hex(8)
        self.process = subprocess.Popen(
            [self.binary],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            cwd=self.binary.parent,
            env={},
            bufsize=0,
        )
        setup = f"{self.gateway} {self.boot} {self.controller} {self._token}\n"
        self._write(setup.encode())
        self.calls = (0, 0)
        self._buffer = b""

    def bind(self, area):
        return dict(
            gateway_id=self.gateway,
            controller_id=self.controller,
            binding_token=self._token,
            area_id=area,
        )

    def _write(self, body):
        if self.process.stdin.write(body) != len(body):
            raise RuntimeError("CYD 输入未完整写入")

    def exchange(self, channel, body=b""):
        if (
            channel not in {"state", "hello", "config", "controller", "cmd"}
            or ((channel in {"state", "hello"}) == bool(body))
            or b"\n" in body
            or len(body) > 4096
        ):
            raise ValueError("无效的模拟通道或消息")
        self._write(channel.encode() + (b"\t" + body if body else b"") + b"\n")
        replies = []
        deadline = time.monotonic() + 5
        while True:
            while b"\n" not in self._buffer:
                stream = self.process.stdout
                if not select.select([stream], [], [], max(deadline - time.monotonic(), 0))[0]:
                    raise TimeoutError("CYD 进程无响应")
                part = os.read(stream.fileno(), 8192)
                if not part or len(self._buffer) > 16384:
                    raise RuntimeError("CYD 模拟异常终止")
                self._buffer += part
            line, _, self._buffer = self._buffer.partition(b"\n")
            kind, _, data = line.partition(b"\t")
            if kind == b".":
                led, ir = data.split(b"\t")
                self.calls = (int(led), int(ir))
                return replies
            if kind not in {b"hello", b"state", b"ack", b"config_ack"}:
                raise RuntimeError("CYD 回报种类无效")
            payload = json.loads(data)
            if (
                payload["gateway_id"] != self.gateway
                or payload["boot_id"] != self.boot
                or b"binding_token" in data
                or self._token.encode() in data
            ):
                raise ValueError("CYD 回报身份不符或含有非公开字段")
            replies.append((kind.decode(), data))

    def close(self):
        if self.process is not None:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
                raise
            finally:
                self.process.stdout.close()
                self.process = None
