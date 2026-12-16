#!/usr/bin/env python3
"""Historical RUNME stack command. Use ./dft for general DFT work."""

import sys

from dft_agent.project.stack import main

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
