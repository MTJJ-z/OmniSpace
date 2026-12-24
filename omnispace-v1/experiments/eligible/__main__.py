"""Run the fixed-policy sensitivity study without using an old test log."""

import argparse
from pathlib import Path

from .run import STAGES, Study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=(*STAGES, "verify", "all"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    study = Study(args.out, args.pilot)
    stages = (*STAGES, "verify") if args.stage == "all" else (args.stage,)
    for stage in stages:
        print(stage, getattr(study, stage)(), flush=True)


if __name__ == "__main__":
    main()
