#!/usr/bin/env python3
"""Absolute-path entry point: run the Skill from ANY working directory.

The evaluator installs this package under /skills/weekly-skill and the agent's
cwd is usually /app/work, where ``python3 -m slidefit.run`` cannot find the
package.  Always call this file by absolute path instead:

    python3 /skills/weekly-skill/run.py --input /input --task /input/task.md \
        --work /app/work --out /app/output

Optional pre-flight (2 s, no model budget beyond the call itself):

    python3 /skills/weekly-skill/run.py --selfcheck

Both forms are equivalent to ``python3 -m slidefit.run`` executed inside the
install directory.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slidefit.run import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
