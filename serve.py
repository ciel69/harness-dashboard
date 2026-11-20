"""Entry point. The dashboard itself lives in harness/ (docs/backend-architecture.md)."""
import sys

from harness.app.cli import main

if __name__ == "__main__":
    sys.exit(main())
