"""Ephemeral loopback-only CPU server. No chat history, tools, plugins or external endpoint."""

import json
import os
import socket
import subprocess
import time
from contextlib import contextmanager
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

import psutil

from homelearn.agent.assets import QWEN, engine
from homelearn.runtime import RUNS, encode


class Local:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.client = build_opener(ProxyHandler({}))

    def health(self):
        try:
            with self.client.open(self.base + "/health", timeout=2) as reply:
                return reply.status == 200
        except (URLError, TimeoutError):
            return False

    def propose(self, prompt, schema, seed):
        payload = {
            "model": "feature-proposer",
            "messages": [
                {
                    "role": "system",
                    "content": "You propose testable, observable smart-home features. Return only valid JSON.",
                },
                {"role": "user", "content": prompt},
            ],
            "chat_template_kwargs": {"enable_thinking": False},
            "seed": seed,
            "temperature": 0.0,
            "max_tokens": 480,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "candidate", "strict": True, "schema": schema},
            },
        }
        req = Request(
            self.base + "/v1/chat/completions",
            data=encode(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        then = time.monotonic()
        with self.client.open(req, timeout=240) as answer:
            raw = json.load(answer)
        choice = raw["choices"][0]
        if choice["finish_reason"] != "stop":
            raise RuntimeError("truncated feature response")
        return {
            "payload": payload,
            "response": json.loads(choice["message"]["content"]),
            "tokens": raw["usage"],
            "elapsed_s": time.monotonic() - then,
            "api_spend": 0,
        }


@contextmanager
def offline_engine(threads=3):
    if not 1 <= threads <= 8:
        raise ValueError("outside CPU thread budget")
    binary = engine()
    weights = QWEN.checked()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = Local(port)
    args = [
        str(binary),
        "--model",
        str(weights),
        "--alias",
        "feature-proposer",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--threads",
        str(threads),
        "--threads-batch",
        str(threads),
        "--ctx-size",
        "4096",
        "--parallel",
        "1",
        "--n-gpu-layers",
        "0",
        "--no-webui",
        "--no-ui-mcp-proxy",
        "--reasoning",
        "off",
        "--jinja",
    ]
    log = RUNS / "agent" / "local.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with log.open("wb") as out:
        proc = subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        try:
            if os.name == "nt":
                psutil.Process(proc.pid).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            deadline = time.monotonic() + 120
            while not client.health():
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"local inference engine unavailable, see {log}")
                time.sleep(0.25)
            yield client
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
