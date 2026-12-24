"""Invite once per member in a synthetic study. CPU only. No notifications."""

import argparse
import sys
from pathlib import Path

from threadpoolctl import threadpool_limits

from .run import execute


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"):
        raise PermissionError("合成询问实验禁止联网")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seal", "dev", "lock", "plan", "evaluate", "verify", "all"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pilot", action="store_true")
    opts = parser.parse_args()
    sys.addaudithook(offline)
    with threadpool_limits(limits=1):
        execute(opts.action, opts.root, opts.pilot)


if __name__ == "__main__":
    main()
