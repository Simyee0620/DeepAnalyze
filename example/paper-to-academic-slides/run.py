#!/usr/bin/env python3
"""Convenience entry point; works from any current directory."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIPELINE = HERE / "scripts" / "paper2slides.py"
COMMANDS = {"prepare", "validate", "build", "render", "finalize", "run", "history", "diff", "rollback"}


def main(argv: list[str]) -> int:
    args = list(argv)
    if not args:
        args = ["run"]
    elif args[0] not in COMMANDS and not args[0].startswith("-h"):
        args = ["run"] + args
    if "--input" in args and "--case" not in args:
        i = args.index("--input")
        if i + 1 < len(args):
            base = Path(args[i + 1])
            args[i:i + 2] = ["--case", str(base / "case.json")]
    return subprocess.call([sys.executable, "-B", str(PIPELINE), *args])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
