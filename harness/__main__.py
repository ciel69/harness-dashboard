"""`py -3 -m harness` is the same entry point as `py -3 serve.py`."""
import sys

from harness.app.cli import main

if __name__ == "__main__":
    sys.exit(main())
