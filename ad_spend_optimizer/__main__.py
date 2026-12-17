"""Allow `python -m ad_spend_optimizer <command>`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
