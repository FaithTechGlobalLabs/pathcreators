"""``python -m pathcreators.jobs``: see ``cli.py``. With no arguments it runs the worker."""

import sys

from pathcreators.jobs.cli import main

if __name__ == "__main__":
    sys.exit(main())
