"""Entry point of `python -m kit`."""

import os
import sys

from kit.cli import main

sys.exit(main(sys.argv[1:], os.environ))
