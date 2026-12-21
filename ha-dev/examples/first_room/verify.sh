#!/usr/bin/env bash
# Use an activated venv or the isolated WSL lab prepared on the development machine.
set -euo pipefail
cd "$(dirname "$0")/../.."
lab="${QYZL_LAB:-$HOME/qyzl-core-1214}"
if [[ -z "${VIRTUAL_ENV:-}" && -x "$lab/env/bin/python" ]]; then
    export PATH="$lab/env/bin:$lab/broker/usr/sbin:$PATH"
    export LD_LIBRARY_PATH="$lab/broker/usr/lib/x86_64-linux-gnu:$lab/broker/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
export NO_PROXY=localhost,127.0.0.1
export no_proxy="$NO_PROXY"
command -v mosquitto >/dev/null
exec python examples/first_room/verify_core.py "$@"
