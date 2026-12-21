"""Open only the local URL emitted by the disposable lab, never its credentials."""

import re
import subprocess
import sys
from pathlib import Path


def open_local(url):
    subprocess.run(["rundll32.exe", "url.dll,FileProtocolHandler", url], check=True, timeout=12)


def launch(opener=open_local):
    entry = Path(__file__).with_name("air.sh")
    with subprocess.Popen(
        ["bash", str(entry)], stdout=subprocess.PIPE, encoding="utf-8"
    ) as lab:
        try:
            for line in lab.stdout:
                print(line, end="", flush=True)
                match = re.fullmatch(
                    r"隔离模拟客厅\s+(http://127\.0\.0\.1:[1-9]\d{3,4}/quanyu-devices)\s*",
                    line,
                )
                if match:
                    try:
                        opener(match[1])
                    except (OSError, subprocess.SubprocessError):
                        print("浏览器未自动打开，请手动访问上方地址。", flush=True)
            return lab.wait()
        finally:
            if lab.poll() is None:
                lab.send_signal(2)
                lab.wait(timeout=65)


if __name__ == "__main__":
    try:
        sys.exit(launch())
    except KeyboardInterrupt:
        pass
