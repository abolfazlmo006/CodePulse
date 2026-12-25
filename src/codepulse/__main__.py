"""Module entrypoint for `python -m codepulse`."""

from __future__ import annotations

import sys

from codepulse.cli import main

if __name__ == "__main__":
    sys.exit(main())
