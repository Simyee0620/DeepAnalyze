#!/usr/bin/env python3
"""Root convenience entrypoint; delegates to the multistep ledger pipeline."""
from __future__ import annotations
import subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    raise SystemExit(subprocess.call([sys.executable, "-B", str(HERE / "scripts" / "run_multistep.py"), *sys.argv[1:]]))
