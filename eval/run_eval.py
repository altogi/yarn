"""Same as `pin eval`. The logic lives in yarn/evaluation/ so the CLI and CI share it."""

import sys

from yarn.cli import main

if __name__ == "__main__":
    sys.exit(main(["eval", *sys.argv[1:]]))
