"""Smoke-test the interactive launcher with a disposable browser, no login recording."""

import contextlib
import json
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples/first_room"))
from open_air import launch

seen = []


def visit(url):
    try:
        subprocess.run(
            [
                "node.exe",
                "-e",
                """
const path=require("node:path");
const {chromium}=require(require.resolve("playwright",{paths:[process.cwd(),
  path.join(process.env.USERPROFILE,".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules")]}));
(async()=>{
  const b=await chromium.launch({executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH||
    path.join(process.env.LOCALAPPDATA,"ms-playwright/chromium-1248/chrome-win64/chrome.exe")});
  try{
    const p=await b.newPage();
    await p.goto(process.argv[1]);
    await p.locator("input[type=password]").first().waitFor();
  }finally{await b.close()}
})().catch(()=>process.exit(1));
""",
                url,
            ],
            check=True,
            timeout=45,
        )
    except subprocess.SubprocessError as exc:
        raise AssertionError("Browser failed") from exc
    seen.append(url)
    raise KeyboardInterrupt


with open("/dev/null", "w") as sink, contextlib.redirect_stdout(sink):
    try:
        launch(visit)
    except KeyboardInterrupt:
        pass
assert len(seen) == 1
with socket.socket() as sock:
    assert sock.connect_ex(("127.0.0.1", urlparse(seen[0]).port)) != 0
print(json.dumps(dict(url=seen[0], login=True, closed=True)))
