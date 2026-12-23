"""Run the hardware-independent CYD checks with the gateway's ArduinoJson version."""

import os
from pathlib import Path
import subprocess


def main():
    root = Path(__file__).resolve().parents[1]
    headers = root / ".pio/libdeps/cyd_gateway/ArduinoJson/src"
    if not (headers / "ArduinoJson.h").is_file():
        raise SystemExit("Build the gateway first with 'pio run -e cyd_gateway' in firmware/cyd.")

    binary = root / ".pio" / ("native-tests.exe" if os.name == "nt" else "native-tests")
    subprocess.run(
        [
            os.environ.get("CXX", "g++"),
            "-std=c++11", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
            "-I", "src", "-isystem", str(headers),
            "test/native.cpp", "test/session.cpp",
            "src/protocol/session.cpp", "src/components/ir_model.cpp",
            "-o", str(binary),
        ],
        cwd=root,
        check=True,
    )
    subprocess.run([str(binary)], cwd=root, check=True)


if __name__ == "__main__":
    main()
