#!/usr/bin/env python3
"""Entry point: python main.py <command>  (try: python main.py demo)"""

import sys

from ad_spend_optimizer.cli import main

if __name__ == "__main__":
    sys.exit(main())
