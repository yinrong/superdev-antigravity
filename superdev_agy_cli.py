"""Top-level CLI shim calling superdev_agy.cli:main."""

from __future__ import annotations

import sys

from superdev_agy.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
