"""Offline simulated D2 trial. Synthetic records only. No network, HA or sender."""

import argparse
import sys
from pathlib import Path

from threadpoolctl import threadpool_limits

from .ledger import STAGES
from .run import execute


def offline(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.bind", "socket.getaddrinfo"):
        raise PermissionError("模拟 D2 对照禁止访问网络")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seal", *STAGES, "verify", "all"))
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    sys.addaudithook(offline)
    with threadpool_limits(limits=1):
        execute(args.action, args.root, args.pilot)


if __name__ == "__main__":
    main()
